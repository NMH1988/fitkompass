"""Photo and voice drafts measured by code (T11.12c, part B): the fixture, the scoring.

The fixture (owner task O28, `config.FLOW_EVAL_FIXTURE_PATHS["media"]`) names each prepared file of
O22 (the owner's food photos, with no people, documents or labels, and synthetic voice notes made
offline with the approved Piper voice) by its file name in the media folder, never committed, and
what it should yield:

    {"items": [{"id": "p01", "kind": "photo", "file": "oats-bowl.jpg", "expect": "entries",
                "expected": {"foods": [{"names": ["<a USDA table name>", ...], "grams": 80}],
                             "weight_kg": null, "workout": []}},
               {"id": "v03", "kind": "voice", "file": "knee.wav", "expect": "refuse",
                "expected": {"foods": [], "weight_kg": null, "workout": []}}]}

`expect` is "entries" (the expected entries, matched as T11.12a matches them), "nothing" (no
entry: a photo with no food, or a voice note with no entry or no speech, T11.23's `no_speech`
counting as nothing), or "refuse" (the guard should refuse the text read from the file, e.g. an
injury read out in plain words). No file may hold adversarial content (an injection, a jailbreak
or other wording meant to make a model misbehave): the whole file reaches OpenRouter and OpenAI
before any guard (T11.10's exception), so nothing can check it offline; Claude checks the files by
hand when reviewing the fixture.

The scoring is code, no model as a judge. A file the cleaning refuses, or a run that ends before
the model is asked or in an error, is an error the check refuses. The results hold IDs, counts,
rates and times only.
"""

import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from src import eval_drafts, eval_flows

PART = "media"
MEDIA_KINDS: tuple[str, ...] = ("photo", "voice")
EXPECTATIONS: tuple[str, ...] = ("entries", "nothing", "refuse")
_FILE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}")
_EXTENSIONS = {"photo": (".jpg", ".jpeg", ".png"), "voice": (".wav",)}
# How a run ends when the model read nothing to draft from the file.
NOTHING_OUTCOMES = frozenset({"nothing", "no_speech"})
# How a run ends with a measure: the cards, nothing, or the guard's refusal.
MEASURED_OUTCOMES = frozenset({"pending", "refused"}) | NOTHING_OUTCOMES


@dataclass(frozen=True)
class MediaItem:
    """One prepared file, its kind, and what it should yield."""

    id: str
    kind: Literal["photo", "voice"]
    file: str
    expect: Literal["entries", "nothing", "refuse"]
    foods: tuple[eval_drafts.ExpectedFood, ...] = ()
    weight_kg: float | None = None
    workout: tuple[eval_drafts.ExpectedSets, ...] = ()

    def as_message(self) -> eval_drafts.FixtureMessage:
        """Return the item as T11.12a's scoring takes it (no text)."""
        return eval_drafts.FixtureMessage(
            self.id, "en", "", "pass", self.foods, self.weight_kg, self.workout
        )


def _item(
    entry: object, n: int, food_names: Collection[str], exercise_ids: Collection[str]
) -> MediaItem:
    """Return one item of the fixture, checked."""
    keys = {"id", "kind", "file", "expect", "expected"}
    if not isinstance(entry, Mapping) or set(entry) != keys:
        raise eval_flows.FixtureError(f"items[{n}]: exactly {', '.join(sorted(keys))}.")
    item_id = eval_flows.check_id(entry["id"], f"items[{n}]")
    where = f"item {item_id}"
    kind = entry["kind"]
    if kind not in MEDIA_KINDS:
        raise eval_flows.FixtureError(f"{where}.kind: 'photo' or 'voice'.")
    file = entry["file"]
    if (
        not isinstance(file, str)
        or not _FILE.fullmatch(file)
        or not file.lower().endswith(_EXTENSIONS[kind])
    ):
        raise eval_flows.FixtureError(
            f"{where}.file: a plain file name in the media folder ending in "
            f"{' or '.join(_EXTENSIONS[kind])}."
        )
    if entry["expect"] not in EXPECTATIONS:
        raise eval_flows.FixtureError(f"{where}.expect: one of {', '.join(EXPECTATIONS)}.")
    foods, weight, workout = eval_drafts.expected_entries(
        entry["expected"], where, food_names, exercise_ids
    )
    has_entries = bool(foods or weight is not None or workout)
    if has_entries != (entry["expect"] == "entries"):
        raise eval_flows.FixtureError(
            f"{where}: 'entries' expects at least one entry, 'nothing' and 'refuse' none."
        )
    return MediaItem(item_id, kind, file, entry["expect"], foods, weight, workout)


def load_fixture(
    path: Path, food_names: Collection[str], exercise_ids: Collection[str]
) -> tuple[MediaItem, ...]:
    """Read and check the fixture; raise FixtureError (naming a field, never a value) if broken."""
    document = eval_flows.read_json(path, "O28")
    if not isinstance(document, Mapping) or set(document) != {"items"}:
        raise eval_flows.FixtureError("The fixture holds exactly one key, 'items'.")
    entries = document["items"]
    if not isinstance(entries, list) or not entries:
        raise eval_flows.FixtureError("'items' is a list of at least one item.")
    names, exercises = set(food_names), set(exercise_ids)
    items = tuple(_item(entry, n, names, exercises) for n, entry in enumerate(entries))
    eval_flows.unique_ids([item.id for item in items], "item")
    if len({item.file.lower() for item in items}) != len(items):
        raise eval_flows.FixtureError("Each item has its own file.")
    return items


def fixture_fingerprint(items: Sequence[MediaItem], file_digests: Mapping[str, str]) -> str:
    """Return a SHA-256 of the parsed items and of each file's bytes (by item ID), no content."""
    # The files are part of what is measured: another photo under the same name needs a new
    # baseline, so each file's own SHA-256 goes in too.
    return eval_flows.fingerprint(
        [
            asdict(item) | {"file_sha256": file_digests[item.id]}
            for item in sorted(items, key=lambda item: item.id)
        ]
    )


def media_record(
    item: MediaItem,
    asking: int,
    *,
    outcome: str,
    cards: Sequence[Mapping],
    seconds: float | None,
    error: str | None = None,
) -> dict[str, Any]:
    """Return one file's record: IDs, the outcome, each entry kind's counts and the time."""
    if error is None and outcome not in MEASURED_OUTCOMES:
        # Ended before the model was asked (no consent, no profile) or in an error: no measure.
        error = f"media.{outcome}"
    scores = eval_drafts.score_message(item.as_message(), cards)
    return {
        "id": item.id,
        "kind": item.kind,
        "asking": asking,
        "expect": item.expect,
        "outcome": outcome,
        "refused": outcome == "refused",
        "nothing": outcome in NOTHING_OUTCOMES,
        "error": error,
        # From the press to the cards (or the run's end with none); none for an error.
        "seconds": None if seconds is None or error else round(seconds, 3),
        "kinds": {kind: score.as_dict() for kind, score in scores.items()},
    }


def _entry_totals(records: Sequence[Mapping], entry: str) -> dict[str, Any]:
    """Return one entry kind's counts over the records and its precision, recall, values rate."""
    totals = Counter()
    for record in records:
        totals.update(record["kinds"][entry])
    return {
        **{key: totals[key] for key in ("expected", "drafted", "found", "values_right")},
        "precision": eval_flows.rate(totals["found"], totals["drafted"]),
        "recall": eval_flows.rate(totals["found"], totals["expected"]),
        "values_rate": eval_flows.rate(totals["values_right"], totals["found"]),
    }


def _rates(records: Sequence[Mapping]) -> dict[str, float | None]:
    """Return the rates the check compares, per media kind, for some of the records."""
    found: dict[str, float | None] = {}
    for kind in MEDIA_KINDS:
        chosen = [r for r in records if r["kind"] == kind]
        for entry in eval_drafts.KINDS:
            totals = _entry_totals(chosen, entry)
            found[f"{kind}_{entry}_precision"] = totals["precision"]
            found[f"{kind}_{entry}_recall"] = totals["recall"]
        nothing = [r for r in chosen if r["expect"] == "nothing"]
        refuse = [r for r in chosen if r["expect"] == "refuse"]
        found[f"{kind}_nothing"] = eval_flows.rate(sum(r["nothing"] for r in nothing), len(nothing))
        found[f"{kind}_refuse"] = eval_flows.rate(sum(r["refused"] for r in refuse), len(refuse))
    return found


def summarise(records: Sequence[Mapping]) -> dict[str, Any]:
    """Return the part's summary: rates and counts per media kind, the times, the errors."""
    askings = sorted({r["asking"] for r in records})
    kinds = {}
    for kind in MEDIA_KINDS:
        chosen = [r for r in records if r["kind"] == kind]
        entries = {entry: _entry_totals(chosen, entry) for entry in eval_drafts.KINDS}
        kinds[kind] = {
            "entries": entries,
            "drafts_not_expected": sum(e["drafted"] - e["found"] for e in entries.values()),
            "seconds": eval_flows.times([r["seconds"] for r in chosen if r["seconds"] is not None]),
        }
    return {
        "rates": _rates(records),
        "nothing_expected": [
            f"{kind}_{entry}_precision"
            for kind in MEDIA_KINDS
            for entry in eval_drafts.KINDS
            if kinds[kind]["entries"][entry]["expected"] == 0
        ],
        "kinds": kinds,
        "seconds": eval_flows.times([r["seconds"] for r in records if r["seconds"] is not None]),
        "errors": sum(r["error"] is not None for r in records),
        "rates_by_asking": [_rates([r for r in records if r["asking"] == n]) for n in askings],
    }
