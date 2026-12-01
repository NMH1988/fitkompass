"""Tests for scripts/prepare_usda.py on small made-up USDA zips, and for the committed table."""

import csv
import zipfile
from pathlib import Path

import pytest

from scripts import prepare_usda
from src import config, portions
from src.tools.food import NUTRIENT_COLUMNS, TABLE_COLUMNS, load_food_table

FIXTURES = Path(__file__).parent / "fixtures" / "usda"
# Each data type's fixture folder and the release in its zip's name, as USDA names them.
TYPES = {
    "foundation_food": (FIXTURES, "2026-04-30"),
    "sr_legacy_food": (FIXTURES / "sr_legacy", "2018-04"),
    "survey_fndds_food": (FIXTURES / "fndds", "2024-10-31"),
}
# The CSVs each data type's zip holds in the fixtures: SR Legacy's categories (for its restaurant
# foods) and FNDDS's nutrients (its food_nutrient.csv names a nutrient by its number).
PORTION_FILES = ("food_portion.csv", "measure_unit.csv")
MEMBERS = {
    "foundation_food": ("food.csv", "food_nutrient.csv", *PORTION_FILES),
    "sr_legacy_food": ("food.csv", "food_nutrient.csv", "food_category.csv", *PORTION_FILES),
    "survey_fndds_food": ("food.csv", "food_nutrient.csv", "nutrient.csv", *PORTION_FILES),
}
# The FDC IDs and names of the table as it was before T11.20 (Foundation Foods only, 2026-04-30).
FOUNDATION_TABLE_2026_04_30 = FIXTURES / "foods_2026-04-30.csv"


def zip_name(data_type: str, release: str | None = None) -> str:
    """Return the file name USDA gives a data type's CSV zip (with its release by default)."""
    return f"{prepare_usda.ZIP_PREFIXES[data_type]}_{release or TYPES[data_type][1]}.zip"


def make_zip(
    directory: Path,
    data_type: str = "foundation_food",
    folder: str | None = "",
    members: tuple[str, ...] | None = None,
    name: str | None = None,
) -> Path:
    """Zip a data type's fixture CSVs as USDA ships them (in a release folder); return the path."""
    source, release = TYPES[data_type]
    members = MEMBERS[data_type] if members is None else members
    name = name or zip_name(data_type)
    if folder == "":
        folder = f"{prepare_usda.ZIP_PREFIXES[data_type]}_{release}"
    path = directory / name
    with zipfile.ZipFile(path, "w") as archive:
        for member in members:
            arcname = f"{folder}/{member}" if folder else member
            archive.write(source / member, arcname)
    return path


def make_zips(directory: Path) -> dict[str, Path]:
    """Zip every data type's fixtures into the directory; return the zips by data type."""
    return {data_type: make_zip(directory, data_type) for data_type in TYPES}


def prepared(tmp_path: Path) -> tuple[dict[str, prepare_usda.Summary], Path]:
    """Run the script's writer on the fixture zips into a temp file; return the summaries, path."""
    target = tmp_path / "usda_foods.csv"
    summaries = prepare_usda.write_table(make_zips(tmp_path), target)
    return summaries, target


def table_rows(path: Path) -> dict[str, dict[str, str]]:
    """Read a written table (skipping the credit lines) into rows keyed by description."""
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line[:1] != "#"]
    return {row["description"]: row for row in csv.DictReader(lines)}


def test_complete_foods_of_the_three_data_types_are_written(tmp_path):
    """Lab samples, other data types, incomplete foods, repeats and shadowed names are left out."""
    _, target = prepared(tmp_path)
    rows = table_rows(target)
    assert {name: row["data_type"] for name, row in rows.items()} == {
        "Bananas, raw": "foundation_food",
        "Broccoli, raw": "foundation_food",
        "Chicken, breast, raw": "foundation_food",
        "Oats, whole grain, rolled": "foundation_food",
        "Rice, white, raw": "foundation_food",
        "Butter, salted": "sr_legacy_food",
        "Egg, whole, cooked, hard-boiled": "sr_legacy_food",
        "Pears, raw, bartlett (Includes foods for USDA's Food Distribution Program)": (
            "sr_legacy_food"
        ),
        "Egg, whole, boiled or poached": "survey_fndds_food",
        "Milk, reduced fat (2%)": "survey_fndds_food",
        "Pasta with tomato-based sauce and meat, home recipe": "survey_fndds_food",
    }


def test_foods_named_with_a_brand_are_left_out(tmp_path):
    """A restaurant category, a capitals brand, a listed brand and a brand in brackets: left out."""
    _, target = prepared(tmp_path)
    names = set(table_rows(target))
    assert not names & {
        "Candies, MADEUP Bar, chocolate",
        "Hamburger, single patty, plain",
        "Crackers, Nabisco, plain",
        "Cheeseburger (Made-up Grill)",
    }


@pytest.mark.parametrize(
    ("name", "data_type", "category", "branded"),
    [
        ("Candies, NESTLE, BUTTERFINGER Bar", "sr_legacy_food", "Sweets", True),
        ("Hamburger, single patty, plain", "sr_legacy_food", "Fast Foods", True),
        ("Pepperidge Farm, Goldfish, Baked Snack Crackers, Original", "sr_legacy_food", "", True),
        ("Cheeseburger (McDonalds)", "survey_fndds_food", "", True),
        ("Infant formula, Similac Advance, powder", "survey_fndds_food", "", True),
        ("Milk, NFS", "survey_fndds_food", "", False),
        ("Milk, reduced fat (2%)", "survey_fndds_food", "", False),
        ("Cereal, O's, plain", "survey_fndds_food", "", False),
        (
            "Beef, short loin, t-bone steak, USDA choice, cooked, broiled",
            "sr_legacy_food",
            "",
            False,
        ),
        ("Chicken, broiler, rotisserie, BBQ, breast, meat only", "sr_legacy_food", "", False),
        ("Duck, domesticated, White Pekin, breast, meat only", "sr_legacy_food", "", False),
        ("Grapefruit, raw, pink and red, California and Arizona", "sr_legacy_food", "", False),
        ("Rose Hips, wild (Northern Plains Indians)", "sr_legacy_food", "", False),
        ("Eggs, Grade A, Large, egg whole", "foundation_food", "", False),
    ],
)
def test_the_brand_rule(name, data_type, category, branded):
    """Brands in capitals, in brackets (FNDDS) or on the list are caught; generic words are not."""
    assert prepare_usda.is_branded(name, data_type, category) is branded


def test_fndds_nutrients_are_read_by_their_number(tmp_path):
    """FNDDS's food_nutrient.csv names energy 208, not 1008; a row with 1008 there is not energy."""
    _, target = prepared(tmp_path)
    egg = table_rows(target)["Egg, whole, boiled or poached"]
    assert (egg["kcal"], egg["protein_g"], egg["fiber_g"]) == ("143", "12.53", "0")


def test_each_row_names_its_release(tmp_path):
    """Every row carries the release of the zip it came from."""
    _, target = prepared(tmp_path)
    rows = table_rows(target)
    assert rows["Bananas, raw"]["release"] == "2026-04-30"
    assert rows["Butter, salted"]["release"] == "2018-04"
    assert rows["Egg, whole, boiled or poached"]["release"] == "2024-10-31"


def test_a_name_in_two_data_types_is_kept_from_the_preferred_one(tmp_path):
    """Bananas: Foundation's, not SR Legacy's; butter: SR Legacy's, not FNDDS's."""
    _, target = prepared(tmp_path)
    rows = table_rows(target)
    assert rows["Bananas, raw"]["fdc_id"] == "1007"
    assert rows["Butter, salted"]["fdc_id"] == "2001"


def test_an_incomplete_food_does_not_keep_a_name_from_another_type(tmp_path):
    """Foundation's butter has no energy, so SR Legacy's complete butter is kept."""
    _, target = prepared(tmp_path)
    assert table_rows(target)["Butter, salted"]["kcal"] == "717"


def test_a_branded_food_in_a_zip_is_never_read(tmp_path):
    """A Branded row in the FNDDS zip is not written and not counted (copyright rule 10)."""
    summaries, target = prepared(tmp_path)
    assert "Protein bar, chocolate" not in table_rows(target)
    assert summaries["survey_fndds_food"].incomplete == 0
    assert summaries["survey_fndds_food"].branded == 1  # the bracketed brand, not the Branded row


def test_columns_are_the_ones_the_lookup_reads(tmp_path):
    """The header row is exactly the columns load_food_table expects."""
    _, target = prepared(tmp_path)
    header = next(
        line for line in target.read_text(encoding="utf-8").splitlines() if line[0] != "#"
    )
    assert tuple(header.split(",")) == TABLE_COLUMNS


def test_values_come_from_the_preferred_nutrient_ids(tmp_path):
    """Energy prefers 2048, then 2047, then 1008; fiber prefers 1079, then 2033."""
    _, target = prepared(tmp_path)
    rows = table_rows(target)
    oats = rows["Oats, whole grain, rolled"]
    assert (oats["kcal"], oats["protein_g"], oats["carbohydrate_g"], oats["fat_g"]) == (
        "370",
        "13.2",
        "68",
        "6.4",
    )
    assert oats["fiber_g"] == "10"
    assert rows["Bananas, raw"]["kcal"] == "97"
    assert rows["Bananas, raw"]["fiber_g"] == "1.7"
    assert rows["Chicken, breast, raw"]["kcal"] == "120"
    # SR Legacy and FNDDS report energy as 1008 only.
    assert rows["Egg, whole, boiled or poached"]["kcal"] == "143"


def test_an_amount_that_is_not_a_number_counts_as_missing(tmp_path):
    """Rice's 2048 value is "n/a", so its energy falls back to 2047."""
    _, target = prepared(tmp_path)
    assert table_rows(target)["Rice, white, raw"]["kcal"] == "352"


def test_negative_values_become_zero(tmp_path):
    """A slightly negative carbohydrate-by-difference value is written as 0."""
    _, target = prepared(tmp_path)
    assert table_rows(target)["Chicken, breast, raw"]["carbohydrate_g"] == "0"


def test_missing_fiber_is_left_empty(tmp_path):
    """A food without a fiber value keeps an empty cell (not reported), not 0."""
    _, target = prepared(tmp_path)
    assert table_rows(target)["Chicken, breast, raw"]["fiber_g"] == ""


def test_a_repeated_name_keeps_the_latest_publication(tmp_path):
    """Two broccoli entries whose names differ only in spacing: the newer one is kept."""
    _, target = prepared(tmp_path)
    broccoli = table_rows(target)["Broccoli, raw"]
    assert (broccoli["fdc_id"], broccoli["kcal"]) == ("1006", "39")


def test_every_nutrient_column_has_its_ids():
    """The nutrient IDs cover the table's nutrient columns, in the order they are written."""
    assert tuple(prepare_usda.NUTRIENT_IDS) == NUTRIENT_COLUMNS


def test_names_are_normalised():
    """No-break spaces, repeated and trailing whitespace are cleaned from a USDA name."""
    assert prepare_usda._clean_name("Beef, tenderloin  steak, raw ") == (
        "Beef, tenderloin steak, raw"
    )


def test_the_file_credits_usda_fooddata_central(tmp_path):
    """The first lines credit FoodData Central, each data type's release, CC0, no endorsement."""
    _, target = prepared(tmp_path)
    credit = [line for line in target.read_text(encoding="utf-8").splitlines() if line[0] == "#"]
    text = " ".join(credit)
    assert target.read_text(encoding="utf-8").startswith("# Source: U.S. Department of Agriculture")
    assert (
        "Data types: Foundation Foods, release 2026-04-30; SR Legacy, release 2018-04; "
        "Survey (FNDDS), release 2024-10-31." in text
    )
    assert "https://fdc.nal.usda.gov/" in text
    assert "CC0 1.0" in text
    assert "No endorsement by USDA is implied." in text
    assert "Atwater specific factors where reported" in text


@pytest.mark.parametrize(
    ("name", "out"),
    [
        ("Babyfood, fruit, applesauce, strained", True),
        ("Baby Toddler cereal, oatmeal", True),
        ("Infant formula, powder", True),
        ("toddler formula, PediaSure", True),
        ("Toddler meal, pasta", True),
        ("Nutritional supplement for people with diabetes, liquid", True),
        ("Baby spinach", False),
        ("Spinach, baby", False),
        ("Egg, whole, raw, fresh", False),
    ],
)
def test_foods_for_babies_toddlers_and_people_with_diabetes_are_out_of_scope(name, out):
    """The app serves adults who train: such foods are left out of the table, in any case."""
    assert prepare_usda.is_out_of_scope(name) is out


@pytest.mark.parametrize(
    "name",
    ["Toddler formula, PediaSure", "Snacks, Pocky, chocolate", "Frescavena", "Incaparina"],
)
def test_the_brands_compliance_run_1_found_are_left_out(name):
    """PediaSure, Pocky, Frescavena and Incaparina are brands (T11.20's compliance run 1)."""
    assert prepare_usda.is_branded(name, "survey_fndds_food")


def test_summary_counts_what_was_left_out(tmp_path):
    """Each data type's foods written and those left out, for each reason, are counted."""
    summaries, _ = prepared(tmp_path)
    assert summaries == {
        "foundation_food": prepare_usda.Summary("2026-04-30", 5, 2, 1, 0, 0),
        "sr_legacy_food": prepare_usda.Summary("2018-04", 3, 1, 0, 1, 3, 1),
        "survey_fndds_food": prepare_usda.Summary("2024-10-31", 3, 0, 0, 1, 1),
    }


def test_output_is_sorted_and_reproducible(tmp_path):
    """Rows are sorted by name, and a second run writes the same bytes."""
    _, target = prepared(tmp_path)
    first = target.read_bytes()
    names = list(table_rows(target))
    assert names == sorted(names, key=str.casefold)
    prepare_usda.write_table(make_zips(tmp_path), target)
    assert target.read_bytes() == first


def test_written_table_loads_in_the_lookup(tmp_path):
    """The lookup's loader reads the written file, with each food's data type and release."""
    _, target = prepared(tmp_path)
    foods = {food.description: food for food in load_food_table(target)}
    assert len(foods) == 11
    egg = foods["Egg, whole, cooked, hard-boiled"]
    assert (egg.data_type, egg.release) == ("sr_legacy_food", "2018-04")


def test_release_from_the_zip_name_when_there_is_no_folder(tmp_path):
    """A zip with the CSVs at its root still gets the release from its own name."""
    target = tmp_path / "out.csv"
    zips = make_zips(tmp_path)
    make_zip(tmp_path, "sr_legacy_food", folder=None)  # replaces the SR Legacy zip
    summaries = prepare_usda.write_table(zips, target)
    assert summaries["sr_legacy_food"].release == "2018-04"


def test_a_zip_without_a_release_date_is_refused(tmp_path):
    """Neither the folder nor the file name gives a date: refused."""
    zips = make_zips(tmp_path)
    zips["foundation_food"] = make_zip(
        tmp_path, folder="data", name="FoodData_Central_foundation_food_csv.zip"
    )
    with pytest.raises(prepare_usda.PrepareError, match="release date"):
        prepare_usda.write_table(zips, tmp_path / "out.csv")


def test_a_zip_without_the_nutrient_file_is_refused(tmp_path):
    """The zip must hold food_nutrient.csv."""
    zips = make_zips(tmp_path)
    make_zip(tmp_path, "survey_fndds_food", members=("food.csv",))  # replaces the FNDDS zip
    with pytest.raises(prepare_usda.PrepareError, match="food_nutrient.csv"):
        prepare_usda.write_table(zips, tmp_path / "out.csv")


@pytest.mark.parametrize("data_type", list(TYPES))
def test_an_oversized_member_is_refused(tmp_path, monkeypatch, data_type):
    """A CSV bigger than its data type's limit is not read (zip bomb guard)."""
    limits = dict(config.USDA_MAX_MEMBER_BYTES, **{data_type: 100})
    monkeypatch.setattr(config, "USDA_MAX_MEMBER_BYTES", limits)
    with pytest.raises(prepare_usda.PrepareError, match="too large"):
        prepare_usda.write_table(make_zips(tmp_path), tmp_path / "out.csv")


def test_each_data_type_has_a_member_limit():
    """Every data type read has its own limit, a positive number of bytes."""
    assert set(config.USDA_MAX_MEMBER_BYTES) == set(config.USDA_DATA_TYPES)
    assert all(limit > 0 for limit in config.USDA_MAX_MEMBER_BYTES.values())


def test_find_zips_needs_exactly_one_zip_of_each_type(tmp_path):
    """A missing type and two zips of one type are errors; one of each is found."""
    make_zip(tmp_path, "foundation_food")
    make_zip(tmp_path, "sr_legacy_food")
    with pytest.raises(prepare_usda.PrepareError, match="Download the Survey \\(FNDDS\\) CSV"):
        prepare_usda.find_zips(tmp_path)
    make_zip(tmp_path, "survey_fndds_food")
    assert prepare_usda.find_zips(tmp_path) == {
        data_type: tmp_path / zip_name(data_type) for data_type in TYPES
    }
    make_zip(tmp_path, name=zip_name("foundation_food", "2026-10-29"))
    with pytest.raises(prepare_usda.PrepareError, match="Several Foundation Foods zips"):
        prepare_usda.find_zips(tmp_path)


def test_zips_on_the_command_line_are_told_apart_by_name(tmp_path):
    """Zips given in any order are sorted by type; an unknown, a repeated or a missing one fails."""
    zips = make_zips(tmp_path)
    assert prepare_usda.zips_from_args([str(p) for p in reversed(zips.values())]) == zips
    with pytest.raises(prepare_usda.PrepareError, match="not a Foundation Foods"):
        prepare_usda.zips_from_args([str(tmp_path / "FoodData_Central_branded_food_csv.zip")])
    with pytest.raises(prepare_usda.PrepareError, match="Two SR Legacy zips"):
        prepare_usda.zips_from_args([str(zips["sr_legacy_food"])] * 2)
    with pytest.raises(prepare_usda.PrepareError, match="No zip given for Survey \\(FNDDS\\)"):
        prepare_usda.zips_from_args([str(zips["foundation_food"]), str(zips["sr_legacy_food"])])


def test_main_writes_the_table_from_the_zips_in_the_folder(tmp_path, monkeypatch, capsys):
    """With no argument the script uses the zips in the USDA folder and reports the counts."""
    make_zips(tmp_path)
    monkeypatch.setattr(config, "USDA_RAW_DIR", tmp_path)
    monkeypatch.setattr(config, "USDA_FOODS_PATH", tmp_path / "usda_foods.csv")
    assert prepare_usda.main([]) == 0
    assert (tmp_path / "usda_foods.csv").exists()
    out = capsys.readouterr().out
    assert "Foundation Foods, release 2026-04-30: 5 foods" in out
    assert "SR Legacy, release 2018-04: 3 foods; left out 3 named with a brand" in out
    assert "1 for babies, toddlers or people with diabetes" in out
    assert "1 names already in a preferred data type" in out


def test_main_reports_a_missing_zip(tmp_path, monkeypatch, capsys):
    """No zip in the folder: exit code 1 and a hint where to download it."""
    monkeypatch.setattr(config, "USDA_RAW_DIR", tmp_path)
    assert prepare_usda.main([]) == 1
    assert "https://fdc.nal.usda.gov/download-datasets/" in capsys.readouterr().err


def test_main_reports_a_broken_zip(tmp_path, monkeypatch, capsys):
    """A file that is not a zip gives exit code 1, not a traceback."""
    zips = make_zips(tmp_path)
    zips["foundation_food"].write_text("not a zip", encoding="utf-8")
    monkeypatch.setattr(config, "USDA_FOODS_PATH", tmp_path / "usda_foods.csv")
    assert prepare_usda.main([str(p) for p in zips.values()]) == 1
    assert "Error:" in capsys.readouterr().err


@pytest.mark.parametrize("error", [RuntimeError, NotImplementedError])
def test_main_reports_an_unreadable_member(tmp_path, monkeypatch, capsys, error):
    """An encrypted or unsupported-compression member gives exit code 1, not a traceback."""

    def refuse(*_, **__):
        """Raise what zipfile raises for an encrypted or unsupported member."""
        raise error("cannot read")

    zips = make_zips(tmp_path)
    monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
    monkeypatch.setattr(config, "USDA_FOODS_PATH", tmp_path / "usda_foods.csv")
    assert prepare_usda.main([str(p) for p in zips.values()]) == 1
    assert "encrypted or uses an unsupported compression method" in capsys.readouterr().err
    assert not (tmp_path / "usda_foods.csv").exists()


def portion_rows(path: Path) -> list[tuple[str, str, str]]:
    """Read a written portions file (skipping the credit lines) as (FDC ID, portion, grams)."""
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line[:1] != "#"]
    return [(row["fdc_id"], row["portion"], row["grams"]) for row in csv.DictReader(lines)]


def test_the_portions_of_the_kept_foods_are_written_beside_the_table(tmp_path):
    """Each data type's portion names and the grams of one; none of a food left out (T11.20)."""
    _, target = prepared(tmp_path)
    assert portion_rows(tmp_path / config.USDA_PORTIONS_PATH.name) == [
        ("1001", "cup", "81"),
        # Foundation: the unit and its modifier; 300 g for 2 cups is 150 g for one.
        ("1007", "Banana, Peeled", "110"),
        ("1007", "cup, sliced", "150"),
        # SR Legacy: the modifier. Its bananas (2002) and FNDDS's butter (3002) are left out with
        # their foods, so no food borrows them.
        ("2001", "tbsp", "14.2"),
        ("2003", "cup, chopped", "136"),
        ("2003", "large", "50"),
        # FNDDS: the description without its amount; "1/2 cup" of 67.5 g is 135 g for one.
        ("3001", "egg", "50"),
        ("3001", "Quantity not specified", "50"),
        ("3001", "cup", "135"),
    ]


@pytest.mark.parametrize(
    ("description", "grams", "expected"),
    [
        ("1 egg", "50", ("egg", 50.0)),
        ("1/2 cup", "67.5", ("cup", 135.0)),
        ("2.5 slices", "25", ("slices", 10.0)),
        ("Quantity not specified", "50", ("Quantity not specified", 50.0)),
        ("1/0 cup", "50", None),  # no amount to divide by
        ("1 egg", "0", None),
        ("1 egg", "n/a", None),
    ],
)
def test_an_fndds_portion_is_read_from_its_description(description, grams, expected):
    """The leading amount is divided out; a zero, missing or broken one leaves the portion out."""
    row = {"portion_description": description, "gram_weight": grams, "modifier": "60710"}
    assert prepare_usda._portion(row, {}, "survey_fndds_food") == expected


@pytest.mark.parametrize(
    ("name", "branded"),
    [
        ("cookie, Little Debbie", True),
        ("large (include Archway brand)", True),
        ("jar Gerber Second Food", True),
        ("large McDonald's shake", True),
        ("serving 1 packet SUGAR TWIN", True),
        ("Toaster Strudel", True),
        ("Bagel Bite", True),
        ("Bagel Thin", True),
        ("Crispy Crowns", True),
        ("Vienna finger", True),
        ("goldfish", True),  # a listed brand in lower case
        ("Big Jerk", True),
        ("slice, Vienna bread", False),
        ("piece/slice Texas Toast", False),
        ("jigger, brandy", False),  # "brandy" is no "brand"
        ("large", False),
        ("Banana, Peeled", False),
        ("Quantity not specified", False),
        ("NLEA serving", False),
        ("medium or regular slice", False),
        ("Guideline amount per cup of hot cereal", False),
    ],
)
def test_a_portion_named_with_a_brand_is_left_out(name, branded):
    """A portion whose name has a brand, "brand" or another capitalised word is left out."""
    assert prepare_usda.is_branded_portion(name) is branded


def test_the_portions_file_credits_usda_and_names_its_changes(tmp_path):
    """The portions file carries the table's citation and licence and its own changes."""
    _, target = prepared(tmp_path)
    text = (tmp_path / config.USDA_PORTIONS_PATH.name).read_text(encoding="utf-8")
    assert text.startswith("# Source: U.S. Department of Agriculture")
    assert "No endorsement by USDA is implied." in text
    assert config.USDA_PORTIONS_CHANGES in text


@pytest.mark.parametrize("member", ["food_portion.csv", "measure_unit.csv"])
def test_a_zip_without_its_portions_is_refused(tmp_path, member):
    """The zip must hold the portions and their units."""
    zips = make_zips(tmp_path)
    kept = tuple(name for name in MEMBERS["sr_legacy_food"] if name != member)
    make_zip(tmp_path, "sr_legacy_food", members=kept)  # replaces the SR Legacy zip
    with pytest.raises(prepare_usda.PrepareError, match=member):
        prepare_usda.write_table(zips, tmp_path / "out.csv")


# --- the committed table ---


def test_committed_table_is_valid_and_credits_usda():
    """data/usda_foods.csv loads, credits USDA FoodData Central and has no repeated names."""
    text = config.USDA_FOODS_PATH.read_text(encoding="utf-8")
    assert text.startswith("# Source: U.S. Department of Agriculture")
    assert "Data types: Foundation Foods, release 2026-04-30; SR Legacy" in text
    foods = load_food_table(config.USDA_FOODS_PATH)
    names = [food.description.casefold() for food in foods]
    assert len(names) == len(set(names))
    assert {food.data_type for food in foods} == set(config.USDA_DATA_TYPES)
    assert all(food.release for food in foods)


def test_committed_table_has_no_food_out_of_scope_or_named_with_a_known_brand():
    """No babyfood, formula or diabetes supplement, and none of the brands found by name."""
    foods = load_food_table(config.USDA_FOODS_PATH)
    assert not [
        food.description for food in foods if prepare_usda.is_out_of_scope(food.description)
    ]
    names = " ".join(food.description for food in foods).casefold()
    for brand in ("pediasure", "pocky", "frescavena", "incaparina"):
        assert brand not in names


def test_committed_portions_belong_to_the_committed_tables_foods():
    """data/usda_portions.csv loads and holds portions of the table's own foods only."""
    text = config.USDA_PORTIONS_PATH.read_text(encoding="utf-8")
    assert text.startswith("# Source: U.S. Department of Agriculture")
    by_id = portions.load_portions(config.USDA_PORTIONS_PATH)
    ids = {food.fdc_id for food in load_food_table(config.USDA_FOODS_PATH)}
    assert set(by_id) <= ids
    assert len(by_id) > 10_000
    # No portion name shows a brand on a draft card: by the script's rule, and by name for the
    # product names a wider list of generic words once let through.
    text_lower = text.casefold()
    trademarks = ("toaster strudel", "bagel bite", "bagel thin", "crispy crowns", "vienna finger")
    for trademark in (*trademarks, "goldfish", "fig newton"):
        assert trademark not in text_lower
    branded = [
        portion.name
        for food_portions in by_id.values()
        for portion in food_portions
        if prepare_usda.is_branded_portion(portion.name)
    ]
    assert branded == []


def test_every_generic_capital_is_used_by_a_committed_portion():
    """The list of generic capitals holds only words the kept portions use, so it hides no brand."""
    text = config.USDA_PORTIONS_PATH.read_text(encoding="utf-8")
    used = set(prepare_usda.PORTION_CAPITALS.findall(text.split("\nfdc_id,portion,grams\n", 1)[1]))
    assert config.USDA_PORTION_GENERIC_CAPITALS <= used


def test_committed_table_keeps_every_food_of_the_foundation_table():
    """Every FDC ID and name of the 2026-04-30 Foundation table is still there (T11.20)."""
    # Suggested foods store only the FDC ID and read the name and nutrients from the table.
    with FOUNDATION_TABLE_2026_04_30.open(encoding="utf-8", newline="") as file:
        before = {(int(row["fdc_id"]), row["description"]) for row in csv.DictReader(file)}
    assert len(before) == 328
    foods = load_food_table(config.USDA_FOODS_PATH)
    now = {(food.fdc_id, food.description) for food in foods}
    assert before <= now
    by_id = {food.fdc_id: food for food in foods}
    assert {by_id[fdc_id].data_type for fdc_id, _ in before} == {"foundation_food"}
