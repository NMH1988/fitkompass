"""The source manifest, the licence check on article XML and the attribution file.

The manifest (`data/sources.json`) lists the approved articles of `docs/SOURCES.md`. Downloaded
article XML is used only if its own licence block says CC BY or CC0 and matches the manifest
(copyright policy, `.claude/rules/copyright.md`), and its DOI and authors match the manifest's
(the authors since T9.21, so the attribution credits the right people).
"""

import json
import re
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from src import config

if TYPE_CHECKING:
    from src.tools.energy import FormulaSource

# The change made to every article, stated in the attribution as CC BY requires.
CHANGES_MADE = "text extracted, split into chunks and embedded as vectors for search"
# The change made and the no-endorsement note for every article, in ATTRIBUTION.md and in the app.
ARTICLE_CHANGES_NOTE = (
    f"Changes made to every article: {CHANGES_MADE}. No endorsement by the authors, the "
    "journals or the publishers is implied."
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
# A Creative Commons URL anywhere in the licence block, as a link or as plain text.
_CC_URL_IN_TEXT = re.compile(r"(?:https?://)?(?:www\.)?creativecommons\.org/[^\s<>\"')]+", re.I)
_CC_BY = re.compile(r"creativecommons\.org/licenses/by/(\d+\.\d+)")
_CC0 = re.compile(r"creativecommons\.org/publicdomain/zero/1\.0")
# Licence wording that contradicts CC BY or CC0, e.g. a CC BY link next to "NonCommercial" or
# "CC BY-NC" text. `\W?` accepts any separator or none: a hyphen (also Unicode ones such as U+2010,
# which Wiley uses), a space or nothing.
_RESTRICTIVE_WORDING = re.compile(
    r"\bnon\W?commercial|\bno\W?deriv\w*|\bshare\W?alike|\ball\W+rights\W+reserved"
    r"|\bby\W?(?:nc|nd|sa)\b",
    re.IGNORECASE,
)


class ManifestError(ValueError):
    """Raised when the source manifest is missing, malformed or inconsistent."""


class Source(BaseModel):
    """One approved article, as listed in the manifest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Annotated[str, StringConstraints(pattern=r"^\d+[a-z]?$")]
    title: Text
    authors: list[Text] = Field(min_length=1)
    year: int = Field(ge=1900, le=2100)
    journal: Text
    doi: Annotated[str, StringConstraints(pattern=r"^10\.\d{4,9}/\S+$")]
    pmcid: Annotated[str, StringConstraints(pattern=r"^PMC\d+$")]
    url: Text
    license: Annotated[str, StringConstraints(pattern=r"^(CC BY \d+\.\d+|CC0 1\.0)$")]
    license_url: Text
    copyright_notice: Text
    evidence_tier: int
    topics: list[Text] = Field(min_length=1)
    # For a correction notice: the ID of the article it corrects, which must be read with it.
    corrects: Annotated[str, StringConstraints(pattern=r"^\d+[a-z]?$")] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Source:
        """Check URL vs DOI, licence URL vs name, tier, topics, and no self-correction."""
        if self.corrects == self.id:
            raise ValueError("a source cannot correct itself")
        if self.url != f"https://doi.org/{self.doi}":
            raise ValueError("url must be https://doi.org/<doi>")
        if self.license_url != license_url_for(self.license):
            raise ValueError("license_url does not match license")
        if self.evidence_tier not in config.EVIDENCE_TIERS:
            raise ValueError(f"evidence_tier must be one of {config.EVIDENCE_TIERS}")
        unknown = set(self.topics) - set(config.TOPICS)
        if unknown:
            raise ValueError(f"unknown topics {sorted(unknown)}; allowed: {config.TOPICS}")
        if len(set(self.topics)) != len(self.topics):
            raise ValueError("topics must not repeat")
        return self


def license_url_for(name: str) -> str:
    """Return the canonical Creative Commons URL for "CC BY <version>" or "CC0 1.0"."""
    if name == "CC0 1.0":
        return "https://creativecommons.org/publicdomain/zero/1.0/"
    version = name.removeprefix("CC BY ")
    return f"https://creativecommons.org/licenses/by/{version}/"


def load_manifest(path: Path | None = None) -> list[Source]:
    """Read and validate the manifest (default: config's path); raise ManifestError if wrong."""
    path = path or config.SOURCES_MANIFEST_PATH
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"Cannot read the source manifest {path.name}: {exc}") from exc
    if not isinstance(raw, list) or not raw:
        raise ManifestError("The source manifest must be a non-empty JSON list.")
    sources = []
    for index, entry in enumerate(raw):
        try:
            sources.append(Source.model_validate(entry))
        except ValidationError as exc:
            raise ManifestError(f"Manifest entry {index} is invalid: {exc}") from exc
    for field in ("id", "pmcid", "doi"):
        # DOIs are case-insensitive, so "10.1/A" and "10.1/a" are the same article.
        values = [str(getattr(source, field)).casefold() for source in sources]
        if len(set(values)) != len(values):
            raise ManifestError(f"Manifest entries must have distinct values for {field!r}.")
    ids = {source.id for source in sources}
    for source in sources:
        if source.corrects is not None and source.corrects not in ids:
            raise ManifestError(
                f"Source {source.id} corrects {source.corrects}, which is not listed."
            )
    return sources


@dataclass(frozen=True)
class License:
    """A licence found in an article: its name and canonical URL."""

    name: str
    url: str


class LicenseRefused(ValueError):
    """Raised when an article's licence block does not allow us to use it."""


def _normalise_cc_url(url: str) -> str:
    """Reduce a Creative Commons URL to host and path: no scheme, `www.`, query or deed suffix."""
    value = url.strip().casefold().rstrip(".,;")
    value = re.sub(r"[?#].*$", "", value)  # e.g. "?ref=chooser-v1" from CC's licence chooser
    value = re.sub(r"^https?://", "", value).removeprefix("www.")
    value = value.rstrip("/")
    value = re.sub(r"/(legalcode|deed)(\.[a-z_-]+)?$", "", value)  # also "deed.en_US"
    return value.rstrip("/")


def _license_identifiers(license_el: ET.Element) -> list[str]:
    """Return the machine-readable licence IDs of a <license>: its href and any ali:license_ref."""
    found = [license_el.get(_XLINK_HREF, "")]
    found += [
        el.text or ""
        for el in license_el.iter()
        if isinstance(el.tag, str) and el.tag.endswith("license_ref")
    ]
    return [value.strip() for value in found if value.strip()]


def _license_urls(license_el: ET.Element) -> set[str]:
    """Collect the Creative Commons URLs a JATS <license> element names, in any markup."""
    found = _license_identifiers(license_el)
    found += [el.get(_XLINK_HREF) for el in license_el.iter() if el.get(_XLINK_HREF)]
    found += _CC_URL_IN_TEXT.findall(" ".join(license_el.itertext()))
    return {_normalise_cc_url(url) for url in found if "creativecommons.org" in url.casefold()}


# CC BY wins over CC0 when both appear: BioMed Central articles waive copyright on their data with
# CC0 while the text is CC BY. Any other Creative Commons licence (NC, ND, SA), a machine-readable
# licence ID that is not Creative Commons, restrictive wording, or no CC BY or CC0 licence at all
# refuses the whole article ("unknown licence = excluded", copyright policy rule 2).
def read_license(article: ET.Element) -> License:
    """Return the article's licence from its JATS front matter, or raise LicenseRefused."""
    elements = article.findall("front/article-meta/permissions/license")
    if not elements:
        raise LicenseRefused("no <license> element in the article's front matter")
    for el in elements:
        for value in _license_identifiers(el):
            if "creativecommons.org" not in value.casefold():
                raise LicenseRefused(f"the licence is not a Creative Commons licence ({value})")
        # The license-type attribute counts too (e.g. "cc-by-nc").
        text = " ".join([el.get("license-type", ""), *el.itertext()])
        if words := _RESTRICTIVE_WORDING.search(text):
            raise LicenseRefused(f"the licence text says {words.group(0)!r}")
    urls = set().union(*(_license_urls(el) for el in elements))
    by_versions = {m.group(1) for url in urls if (m := _CC_BY.fullmatch(url))}
    cc0 = {url for url in urls if _CC0.fullmatch(url)}
    others = urls - cc0 - {url for url in urls if _CC_BY.fullmatch(url)}
    if others:
        raise LicenseRefused(f"the licence is not CC BY or CC0 ({', '.join(sorted(others))})")
    if len(by_versions) > 1:
        raise LicenseRefused(f"the licence names several CC BY versions ({sorted(by_versions)})")
    if by_versions:
        name = f"CC BY {by_versions.pop()}"
    elif cc0:
        name = "CC0 1.0"
    else:
        raise LicenseRefused("the licence block names no CC BY or CC0 licence")
    return License(name=name, url=license_url_for(name))


def read_doi(article: ET.Element) -> str | None:
    """Return the article's DOI from its JATS front matter, or None if it has none."""
    doi = article.findtext("front/article-meta/article-id[@pub-id-type='doi']")
    return doi.strip() if doi and doi.strip() else None


# A contributor whose <role> names an editor is not an author: MDPI lists its academic editors
# in the front matter with the role "Academic Editor", which put two editors into the manifest as
# authors in T9.19. A CRediT role such as "Writing – review & editing" names no editor.
_EDITOR_ROLE = re.compile(r"\beditors?\b", re.IGNORECASE)


def _text(element: ET.Element | None) -> str:
    """Return an element's text with whitespace runs made single spaces ("" for no element)."""
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def _contributor_name(contrib: ET.Element) -> str:
    """Return a contributor's name as "given-names surname", a group's <collab> text, or ""."""
    name = contrib.find("name")
    if name is None:
        name = contrib.find("name-alternatives/name")
    if name is not None:
        parts = (_text(name.find("given-names")), _text(name.find("surname")))
        return " ".join(part for part in parts if part)
    return _collab_name(contrib.find("collab")) or _text(contrib.find("string-name"))


def _collab_name(collab: ET.Element | None) -> str:
    """Return a group author's own name, without the member list JATS may nest inside it."""
    if collab is None:
        return ""
    parts = [collab.text or ""]
    for child in collab:
        if child.tag != "contrib-group":
            parts.append("".join(child.itertext()))
        parts.append(child.tail or "")
    return " ".join("".join(parts).split())


def read_authors(article: ET.Element) -> list[str]:
    """Return the article's authors in order from its JATS front matter, editors left out."""
    authors = []
    for group in article.findall("front/article-meta/contrib-group"):
        if group.get("content-type") == "editor":
            continue
        for contrib in group.findall("contrib"):
            if contrib.get("contrib-type", "author") != "author":
                continue
            if any(_EDITOR_ROLE.search(_text(role)) for role in contrib.findall("role")):
                continue
            authors.append(_contributor_name(contrib))
    return authors


def _name_key(name: str) -> str:
    """Return a name for comparing: Unicode NFC, no case, dots as spaces, single spaces."""
    text = unicodedata.normalize("NFC", name).casefold().replace(".", " ")
    return " ".join(text.split())


def _shown(name: str) -> str:
    """Return a name as a refusal shows it: printable characters only, or a placeholder."""
    return "".join(char for char in name if char.isprintable()) or "(a contributor with no name)"


def _unmatched(names: Sequence[str], others: Sequence[str]) -> list[str]:
    """Return the names that have no match left among the others (a repeated name counts twice)."""
    left = Counter(_name_key(name) for name in others)
    unmatched = []
    for name in names:
        if left[_name_key(name)] > 0:
            left[_name_key(name)] -= 1
        else:
            unmatched.append(name)
    return unmatched


def authors_mismatch(found: Sequence[str], listed: Sequence[str]) -> str | None:
    """Return how the article's authors differ from the manifest's, or None if they match."""
    if not found:
        return "the article names no author"
    if [_name_key(name) for name in found] == [_name_key(name) for name in listed]:
        return None
    missing, extra = _unmatched(listed, found), _unmatched(found, listed)
    if not missing and not extra:
        return "the article lists the manifest's authors in another order"
    parts = []
    if missing:
        parts.append("not in the article: " + ", ".join(_shown(name) for name in missing))
    if extra:
        parts.append("not in the manifest: " + ", ".join(_shown(name) for name in extra))
    return "the article's authors are not the manifest's (" + "; ".join(parts) + ")"


def check_article(xml: bytes, source: Source) -> str | None:
    """Return why this article XML may not be used for the source, or None if it may."""
    try:
        article = ET.fromstring(xml)
    except ET.ParseError:
        return "the file is not valid XML"
    try:
        found = read_license(article)
    except LicenseRefused as exc:
        return str(exc)
    if found.url != source.license_url:
        return f"the article says {found.name} but the manifest says {source.license}"
    doi = read_doi(article)
    if doi is None or doi.casefold() != source.doi.casefold():
        return f"the article's DOI ({doi}) is not the manifest's ({source.doi})"
    return authors_mismatch(read_authors(article), source.authors)


def _md(text: str) -> str:
    """Escape the characters Markdown would read as formatting or HTML."""
    return re.sub(r"([\\`*_\[\]<>])", r"\\\1", text)


def _url(url: str) -> str:
    """Percent-encode a URL so no character in it can be read as Markdown or HTML."""
    return urllib.parse.quote(url, safe=":/%")


def _sentence(text: str) -> str:
    """End the text with a full stop unless it already ends with one."""
    return text if text.endswith(".") else f"{text}."


# The change made to the articles the energy tools take numbers from (T4.2).
FORMULA_CHANGES_MADE = "only the equation coefficients or factors are used, in the app's code"


def render_attribution(
    sources: list[Source],
    usda_citation: str | None = None,
    formula_sources: Sequence[FormulaSource] = (),
) -> str:
    """Return the text of ATTRIBUTION.md: the articles, the USDA data, then the formula sources."""
    lines = [
        "# Attribution",
        "",
        "The knowledge base of this app is built from the open access articles below. Each is "
        "used under its own licence, as stated in the article itself; the licence of this "
        "repository's code does not apply to them.",
        "",
        ARTICLE_CHANGES_NOTE,
        "",
        "Generated from `data/sources.json` by `python scripts/generate_attribution.py`; do not "
        "edit by hand.",
        "",
        "## Sources",
        "",
    ]
    for s in sources:
        lines.append(
            f"- **[{s.id}]** {_md(_sentence(', '.join(s.authors)))} *{_md(s.title)}*. "
            f"{_md(s.journal)}, {s.year}. DOI: {_md(s.doi)} ({_url(s.url)}). "
            f"{_md(_sentence(s.copyright_notice))} "
            f"Licensed under {s.license} ({_url(s.license_url)}). "
            f"Changes: {CHANGES_MADE}. "
            "No endorsement by the authors or publisher is implied."
        )
    if usda_citation is not None:
        # The food lookup tool's table (T4.3); USDA asks users to list FoodData Central as the
        # source, and CC0 needs no more, but the same credit elements are kept for consistency.
        lines += [
            "",
            "## Food data",
            "",
            "The app's food features (the food log, the drafts, meal plans, recipes, suggested "
            "foods and the food lookup) read a trimmed copy of this dataset "
            "(`data/usda_foods.csv`, made by `python scripts/prepare_usda.py`).",
            "",
            f"- **USDA FoodData Central.** {_md(usda_citation)}. "
            f"Licence: {config.USDA_LICENSE}, {_url(config.USDA_LICENSE_URL)}. "
            f"Changes: {_md(config.USDA_CHANGES)} No endorsement by USDA is implied.",
            "",
            "The drafts of log entries turn a food named by count into grams from USDA's portion "
            "weights of the same data types (`data/usda_portions.csv`, made by the same script; "
            f"T11.20). Changes: {_md(config.USDA_PORTIONS_CHANGES)}",
            "",
            "When a food is not in that table and the app has a FoodData Central API key, the "
            "food lookup tool searches the FoodData Central API at the time of the lookup (T9.9); "
            "nothing it returns is stored or committed.",
            "",
            f"- **USDA FoodData Central API.** {_md(config.FOOD_API_CITATION)} "
            f"Licence: {config.USDA_LICENSE}, {_url(config.USDA_LICENSE_URL)}. "
            f"Changes: {_md(config.FOOD_API_CHANGES)} No endorsement by USDA is implied.",
        ]
    if formula_sources:
        # The energy tools (T4.2) use numbers from these articles; none of their text is used.
        lines += [
            "",
            "## Formula sources",
            "",
            "The energy tools (`src/tools/energy.py`) use an equation or factors from these "
            "articles. They are not part of the knowledge base.",
            "",
        ]
        for f in formula_sources:
            lines.append(
                f"- **[{f.id}]** {_md(_sentence(', '.join(f.authors)))} *{_md(f.title)}*. "
                f"{_md(f.journal)}, {f.year}. DOI: {_md(f.doi)} "
                f"({_url('https://doi.org/' + f.doi)}). {_md(_sentence(f.copyright_notice))} "
                f"Licensed under {f.license} ({_url(f.license_url)}). "
                f"Used for {_md(f.used_for)}. Changes: {FORMULA_CHANGES_MADE}. "
                "No endorsement by the authors or publisher is implied."
            )
    return "\n".join(lines) + "\n"
