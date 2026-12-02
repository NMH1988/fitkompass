"""Turn three USDA FoodData Central CSV zips into data/usda_foods.csv.

Download these CSV zips by hand from https://fdc.nal.usda.gov/download-datasets/ into data/usda/
(gitignored): Foundation Foods (the release the table keeps, under "Historical Downloads" once a
newer one is out), SR Legacy and Survey (FNDDS). Then run from the repo root and commit the result:

    python scripts/prepare_usda.py [zip ...]

With no argument the script uses the one zip of each data type in data/usda/; with arguments, the
zips given, one of each type, told apart by their file names. It reads each zip as a stream
(nothing is unpacked to disk, no CSV is read whole into memory) and makes no network request.
"""

import csv
import io
import math
import re
import sys
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from src import config, observability
from src.tools.food import NUTRIENT_COLUMNS, TABLE_COLUMNS, usda_citation

# The start of each data type's zip name (and of the folder inside it), by data type.
ZIP_PREFIXES: dict[str, str] = {
    "foundation_food": "FoodData_Central_foundation_food_csv",
    "sr_legacy_food": "FoodData_Central_sr_legacy_food_csv",
    "survey_fndds_food": "FoodData_Central_survey_food_csv",
}
# A release: a date (2026-04-30) or, for SR Legacy, a year and month (2018-04).
RELEASE_SUFFIX = r"_(\d{4}-\d{2}(?:-\d{2})?)"

# Nutrient IDs (nutrient.csv) for each column, most preferred first. Energy: in Foundation release
# 2026-04-30, 312 foundation foods have both 2047 (Atwater general factors: 4, 9, 4 kcal per g) and
# 2048 (specific factors per food), 35 only 2047 and 31 only the older 1008, which mostly matches
# 2048 (within 1 kcal for 70 of the 98 foods with both). 2048 comes first (T4.3): it is more exact
# for each food (raw almonds 584 kcal instead of 626, creamy peanut butter 589 instead of 632) and
# closer to 1008, the energy SR Legacy and FNDDS report. Carbohydrate is "by difference" (1005).
# Total dietary fiber is 1079 or, for some foods, 2033 (AOAC 2011.25 method).
NUTRIENT_IDS: dict[str, tuple[str, ...]] = {
    "kcal": ("2048", "2047", "1008"),
    "protein_g": ("1003",),
    "carbohydrate_g": ("1005",),
    "fat_g": ("1004",),
    "fiber_g": ("1079", "2033"),
}
# The data types whose food_nutrient.csv names a nutrient by its number, not its ID (FNDDS).
NUTRIENT_NUMBER_TYPES = frozenset({"survey_fndds_food"})
# A word of two or more capitals (SR Legacy writes brands so: "Candies, NESTLE, BUTTERFINGER Bar").
CAPITALS = re.compile(r"(?<![A-Za-z])[A-Z][A-Z'&.-]*[A-Z](?![A-Za-z])")
# FNDDS names a brand in brackets: "Cheeseburger (McDonalds)", but "Milk (2%)" is no brand.
BRAND_IN_BRACKETS = re.compile(r"[(][A-Z]")
BRAND_NAMES = re.compile(
    r"(?<![A-Za-z])("
    + "|".join(re.escape(name) for name in config.USDA_BRAND_NAMES)
    + r")(?![A-Za-z])"
)
# A capitalised word in a portion's name (config.USDA_PORTION_GENERIC_CAPITALS), and "brand".
PORTION_CAPITALS = re.compile(r"(?<![A-Za-z])[A-Z][A-Za-z'&.-]*")
BRAND_WORD = re.compile(r"(?i)(?<![a-z])brand(?:s|ed)?(?![a-z])")
# A portion's name is lower case but for its capitals, so a brand is matched in any case there
# ("goldfish"); a food's name is matched as USDA writes it (BRAND_NAMES).
PORTION_BRAND_NAMES = re.compile(BRAND_NAMES.pattern, re.IGNORECASE)
# A food without one of these is left out; fiber may be missing (shown as "not reported").
REQUIRED_COLUMNS = ("kcal", "protein_g", "carbohydrate_g", "fat_g")

CREDIT_LINES = (
    "Source: {citation}.",
    f"Licence: {config.USDA_LICENSE}, {config.USDA_LICENSE_URL}. "
    "No endorsement by USDA is implied.",
    f"Changes: made by scripts/prepare_usda.py. {config.USDA_CHANGES}",
)
# The portions file's credit (T11.20): the same source and licence, its own changes.
PORTION_CREDIT_LINES = (
    *CREDIT_LINES[:2],
    f"Changes: made by scripts/prepare_usda.py. {config.USDA_PORTIONS_CHANGES}",
)
PORTION_COLUMNS = ("fdc_id", "portion", "grams")
# FNDDS writes a portion's amount at the start of its description: "1 egg", "1/2 cup".
LEADING_AMOUNT = re.compile(r"^(\d+(?:\.\d+)?)(?:/(\d+))?\s+(.+)$")


class PrepareError(RuntimeError):
    """A zip is missing, ambiguous or not one of the three CSV downloads."""


@dataclass(frozen=True)
class Summary:
    """What one data type gave the table and why the rest was left out."""

    release: str
    written: int
    incomplete: int
    repeated: int
    # Names already in a more preferred data type (config.USDA_DATA_TYPES), left out here.
    shadowed: int = 0
    # Foods named with a brand (config.USDA_BRAND_NAMES and the rules beside it).
    branded: int = 0
    # Foods for babies, toddlers or people with diabetes (config.USDA_OUT_OF_SCOPE_STARTS).
    out_of_scope: int = 0


@dataclass(frozen=True)
class _TypeRows:
    """One data type's complete foods, before names in a more preferred type are left out."""

    release: str
    rows: list[dict[str, object]]
    incomplete: int
    repeated: int
    branded: int
    # Each food's portions, by FDC ID, in USDA's order: (portion name, grams of one portion).
    portions: dict[str, list[tuple[str, float]]]
    out_of_scope: int = 0


def data_type_of(zip_path: Path) -> str:
    """Return the data type a zip holds, from its file name, or raise PrepareError."""
    for data_type, prefix in ZIP_PREFIXES.items():
        if zip_path.name.startswith(prefix):
            return data_type
    raise PrepareError(
        f"{zip_path.name} is not a Foundation Foods, SR Legacy or Survey (FNDDS) CSV zip."
    )


def find_zips(directory: Path | None = None) -> dict[str, Path]:
    """Return the one zip of each data type in the directory, or raise PrepareError."""
    directory = directory or config.USDA_RAW_DIR
    zips: dict[str, Path] = {}
    for data_type, prefix in ZIP_PREFIXES.items():
        found = sorted(directory.glob(f"{prefix}_*.zip"))
        label = config.USDA_DATA_TYPES[data_type]
        if not found:
            raise PrepareError(
                f"No {prefix}_*.zip in {directory}. Download the {label} CSV from "
                "https://fdc.nal.usda.gov/download-datasets/ into that folder."
            )
        if len(found) > 1:
            names = ", ".join(p.name for p in found)
            raise PrepareError(
                f"Several {label} zips in {directory} ({names}); pass the ones to use."
            )
        zips[data_type] = found[0]
    return zips


def zips_from_args(args: list[str]) -> dict[str, Path]:
    """Return the zips given on the command line by data type; one of each, or PrepareError."""
    zips: dict[str, Path] = {}
    for arg in args:
        path = Path(arg)
        data_type = data_type_of(path)
        if data_type in zips:
            raise PrepareError(f"Two {config.USDA_DATA_TYPES[data_type]} zips given.")
        zips[data_type] = path
    missing = [config.USDA_DATA_TYPES[t] for t in ZIP_PREFIXES if t not in zips]
    if missing:
        raise PrepareError(f"No zip given for {', '.join(missing)}.")
    return zips


def _member(archive: zipfile.ZipFile, name: str, data_type: str) -> zipfile.ZipInfo:
    """Return the one member of the archive with this file name, checking its unpacked size."""
    matches = [i for i in archive.infolist() if PurePosixPath(i.filename).name == name]
    if len(matches) != 1:
        raise PrepareError(f"Expected one {name} in the zip, found {len(matches)}.")
    info = matches[0]
    if info.file_size > config.USDA_MAX_MEMBER_BYTES[data_type]:
        raise PrepareError(f"{name} in the zip is too large ({info.file_size} bytes).")
    return info


def _rows(archive: zipfile.ZipFile, info: zipfile.ZipInfo):
    """Yield the rows of a CSV member as dicts, streaming it from the zip."""
    try:
        raw = archive.open(info)
    except RuntimeError, NotImplementedError:
        # zipfile raises these for an encrypted member or an unsupported compression method.
        raise PrepareError(
            f"{PurePosixPath(info.filename).name} in the zip is encrypted or uses an "
            "unsupported compression method."
        ) from None
    with raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))


def _release(archive: zipfile.ZipFile, zip_path: Path, data_type: str) -> str:
    """Return the release (a date, or a year and month) from the folder inside or the zip's name."""
    pattern = re.compile(re.escape(ZIP_PREFIXES[data_type]) + RELEASE_SUFFIX)
    for name in [*archive.namelist(), zip_path.name]:
        match = pattern.search(name)
        if match:
            return match.group(1)
    raise PrepareError("Cannot tell the release date from the zip.")


def _clean_name(text: str) -> str:
    """Normalise Unicode (e.g. no-break spaces) and collapse runs of whitespace."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _amount(text: str) -> float | None:
    """Parse a nutrient amount; None if it is not a finite number. Negatives become 0."""
    try:
        value = float(text)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    # Carbohydrate "by difference" can come out slightly below zero for meat and fish.
    return max(value, 0.0)


def _format(value: float | None) -> str:
    """Write a value with at most two decimals and no trailing zeros; empty if missing."""
    if value is None:
        return ""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def is_out_of_scope(name: str) -> bool:
    """Return whether a food is for babies, toddlers or people with diabetes, so left out."""
    folded = name.casefold()
    return any(folded.startswith(start.casefold()) for start in config.USDA_OUT_OF_SCOPE_STARTS)


def is_branded(name: str, data_type: str, category: str = "") -> bool:
    """Return whether a food is left out as named with a brand (config.USDA_BRAND_NAMES)."""
    if data_type not in config.USDA_BRAND_FILTERED_TYPES:
        return False
    if category in config.USDA_BRAND_CATEGORIES:
        return True
    if set(CAPITALS.findall(name)) - config.USDA_GENERIC_CAPITALS:
        return True
    if data_type == "survey_fndds_food" and BRAND_IN_BRACKETS.search(name):
        return True
    return BRAND_NAMES.search(name) is not None


def _categories(archive: zipfile.ZipFile, data_type: str) -> dict[str, str]:
    """Return the food categories' names by ID, where the zip has food_category.csv (SR Legacy)."""
    names = [i.filename for i in archive.infolist()]
    if not any(PurePosixPath(n).name == "food_category.csv" for n in names):
        return {}
    info = _member(archive, "food_category.csv", data_type)
    return {row.get("id") or "": row.get("description") or "" for row in _rows(archive, info)}


def _nutrient_keys(archive: zipfile.ZipFile, data_type: str) -> dict[str, str]:
    """Return the nutrient ID for each key food_nutrient.csv uses for a wanted nutrient."""
    wanted = {nid for ids in NUTRIENT_IDS.values() for nid in ids}
    if data_type not in NUTRIENT_NUMBER_TYPES:
        return {nid: nid for nid in wanted}
    # FNDDS gives the nutrient's number (nutrient.csv's nutrient_nbr, e.g. 208 for energy in kcal),
    # not its ID, in food_nutrient.csv's nutrient_id column.
    info = _member(archive, "nutrient.csv", data_type)
    return {
        (row.get("nutrient_nbr") or "").strip(): row.get("id") or ""
        for row in _rows(archive, info)
        if row.get("id") in wanted
    }


def is_branded_portion(name: str) -> bool:
    """Return whether a portion's name names a brand, so the portion is left out."""
    if PORTION_BRAND_NAMES.search(name) or BRAND_WORD.search(name):
        return True
    return bool(set(PORTION_CAPITALS.findall(name)) - config.USDA_PORTION_GENERIC_CAPITALS)


def _portion(row: dict, units: dict[str, str], data_type: str) -> tuple[str, float] | None:
    """Return a portion's name and the grams of one portion, or None if it cannot be used."""
    grams = _amount(row.get("gram_weight") or "")
    if not grams:
        return None
    if data_type == "survey_fndds_food":
        # FNDDS's modifier column holds a code; the description names the portion.
        text = _clean_name(row.get("portion_description") or "")
        match = LEADING_AMOUNT.match(text)
        if match is None:
            amount, name = 1.0, text
        else:
            denominator = float(match.group(2) or 1)
            amount = float(match.group(1)) / denominator if denominator else 0.0
            name = match.group(3)
    else:
        amount = _amount(row.get("amount") or "") or 1.0
        unit = units.get(row.get("measure_unit_id") or "", "")
        parts = [unit if unit != "undetermined" else "", _clean_name(row.get("modifier") or "")]
        name = ", ".join(part for part in parts if part)
    each = round(grams / amount, 2) if amount > 0 else 0.0
    if not name or not 0 < each <= config.FOOD_MAX_GRAMS or is_branded_portion(name):
        return None
    return name, each


def _portions(
    archive: zipfile.ZipFile, data_type: str, fdc_ids: set[str]
) -> dict[str, list[tuple[str, float]]]:
    """Return the usable portions of these foods, by FDC ID, in USDA's order (seq_num)."""
    info = _member(archive, "food_portion.csv", data_type)
    units_info = _member(archive, "measure_unit.csv", data_type)
    units = {row.get("id") or "": row.get("name") or "" for row in _rows(archive, units_info)}
    found: dict[str, list[tuple[int, str, float]]] = {}
    for row in _rows(archive, info):
        fdc_id = row.get("fdc_id") or ""
        portion = _portion(row, units, data_type) if fdc_id in fdc_ids else None
        if portion is not None:
            seq = row.get("seq_num") or ""
            found.setdefault(fdc_id, []).append((int(seq) if seq.isdigit() else 0, *portion))
    portions: dict[str, list[tuple[str, float]]] = {}
    for fdc_id, rows in found.items():
        seen: set[str] = set()
        for _, name, grams in sorted(rows, key=lambda r: r[0]):
            if name.casefold() not in seen:
                seen.add(name.casefold())
                portions.setdefault(fdc_id, []).append((name, grams))
    return portions


def read_type(zip_path: Path, data_type: str) -> _TypeRows:
    """Read one data type's zip: its release, complete foods and the counts of those left out."""
    with zipfile.ZipFile(zip_path) as archive:
        release = _release(archive, zip_path, data_type)
        food_info = _member(archive, "food.csv", data_type)
        nutrient_info = _member(archive, "food_nutrient.csv", data_type)
        categories = _categories(archive, data_type)
        nutrient_keys = _nutrient_keys(archive, data_type)

        foods: dict[str, dict[str, object]] = {}
        branded, out_of_scope = 0, 0
        for row in _rows(archive, food_info):
            # The zips also hold other rows (e.g. Foundation's lab samples); only the type's own.
            if row.get("data_type") != data_type:
                continue
            name = _clean_name(row.get("description") or "")
            fdc_id = (row.get("fdc_id") or "").strip()
            if not (name and fdc_id.isdigit()):
                continue
            if is_out_of_scope(name):
                out_of_scope += 1
                continue
            if is_branded(name, data_type, categories.get(row.get("food_category_id") or "", "")):
                branded += 1
                continue
            foods[fdc_id] = {
                "fdc_id": fdc_id,
                "description": name,
                "published": row.get("publication_date") or "",
                "data_type": data_type,
                "release": release,
            }

        amounts: dict[str, dict[str, float]] = {}
        for row in _rows(archive, nutrient_info):
            fdc_id = row.get("fdc_id")
            nid = nutrient_keys.get((row.get("nutrient_id") or "").strip())
            if fdc_id in foods and nid:
                value = _amount(row.get("amount") or "")
                if value is not None:
                    amounts.setdefault(fdc_id, {})[nid] = value
        portions = _portions(archive, data_type, set(foods))

    complete: list[dict[str, object]] = []
    for fdc_id, food in foods.items():
        found = amounts.get(fdc_id, {})
        for column, ids in NUTRIENT_IDS.items():
            food[column] = next((found[nid] for nid in ids if nid in found), None)
        if all(food[column] is not None for column in REQUIRED_COLUMNS):
            complete.append(food)

    # The same food can appear in several publications; keep the latest of each name.
    latest: dict[str, dict[str, object]] = {}
    for food in complete:
        key = str(food["description"]).casefold()
        kept = latest.get(key)
        if kept is None or (food["published"], int(food["fdc_id"])) > (
            kept["published"],
            int(kept["fdc_id"]),
        ):
            latest[key] = food
    return _TypeRows(
        release,
        list(latest.values()),
        len(foods) - len(complete),
        len(complete) - len(latest),
        branded,
        portions,
        out_of_scope,
    )


def read_table(
    zips: dict[str, Path],
) -> tuple[
    dict[str, str], list[dict[str, object]], dict[str, Summary], dict[str, list[tuple[str, float]]]
]:
    """Read every zip: the releases by label, the rows, a summary per type and the portions."""
    names: set[str] = set()
    rows: list[dict[str, object]] = []
    portions: dict[str, list[tuple[str, float]]] = {}
    releases: dict[str, str] = {}
    summaries: dict[str, Summary] = {}
    # In the order of preference: a name already taken by a more preferred type is left out.
    for data_type, label in config.USDA_DATA_TYPES.items():
        typed = read_type(zips[data_type], data_type)
        kept = [f for f in typed.rows if str(f["description"]).casefold() not in names]
        names.update(str(f["description"]).casefold() for f in kept)
        rows.extend(kept)
        # Only a kept food's own portions: none is borrowed from a food of the same name.
        for food in kept:
            fdc_id = str(food["fdc_id"])
            if fdc_id in typed.portions:
                portions[fdc_id] = typed.portions[fdc_id]
        releases[label] = typed.release
        summaries[data_type] = Summary(
            typed.release,
            len(kept),
            typed.incomplete,
            typed.repeated,
            len(typed.rows) - len(kept),
            typed.branded,
            typed.out_of_scope,
        )
    rows.sort(key=lambda f: (str(f["description"]).casefold(), int(str(f["fdc_id"]))))
    return releases, rows, summaries, portions


def write_table(zips: dict[str, Path], target: Path | None = None) -> dict[str, Summary]:
    """Write the trimmed table and, beside it, its portions; return a summary per type."""
    target = target or config.USDA_FOODS_PATH
    releases, rows, summaries, portions = read_table(zips)
    if not rows:
        raise PrepareError("No food with energy and macronutrients in the zips.")
    out = io.StringIO()
    for line in CREDIT_LINES:
        out.write(f"# {line.format(citation=usda_citation(releases))}\n")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(TABLE_COLUMNS)
    for food in rows:
        writer.writerow(
            [food["fdc_id"], food["description"]]
            + [_format(food[column]) for column in NUTRIENT_COLUMNS]
            + [food["data_type"], food["release"]]
        )
    target.write_text(out.getvalue(), encoding="utf-8", newline="\n")
    portions_target = target.parent / config.USDA_PORTIONS_PATH.name
    write_portions(portions, usda_citation(releases), portions_target)
    return summaries


def write_portions(
    portions: dict[str, list[tuple[str, float]]], citation: str, target: Path
) -> None:
    """Write the foods' portions (FDC ID, portion, grams of one), with the USDA credit on top."""
    out = io.StringIO()
    for line in PORTION_CREDIT_LINES:
        out.write(f"# {line.format(citation=citation)}\n")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(PORTION_COLUMNS)
    for fdc_id in sorted(portions, key=int):
        for name, grams in portions[fdc_id]:
            writer.writerow([fdc_id, name, _format(grams)])
    target.write_text(out.getvalue(), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    """Write data/usda_foods.csv from the given zips or those in data/usda/; 0, or 1 on an error."""
    observability.configure_logging()
    args = sys.argv[1:] if argv is None else argv
    try:
        zips = zips_from_args(args) if args else find_zips()
        summaries = write_table(zips)
    except (PrepareError, zipfile.BadZipFile, OSError, UnicodeDecodeError, csv.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {config.USDA_FOODS_PATH.name}:")
    for data_type, summary in summaries.items():
        print(
            f"  {config.USDA_DATA_TYPES[data_type]}, release {summary.release}: "
            f"{summary.written} foods; left out {summary.branded} named with a brand, "
            f"{summary.out_of_scope} for babies, toddlers or people with diabetes, "
            f"{summary.incomplete} without energy or a macronutrient, {summary.repeated} "
            f"repeated names and {summary.shadowed} names already in a preferred data type."
        )
    print(f"Wrote {config.USDA_PORTIONS_PATH.name} beside it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
