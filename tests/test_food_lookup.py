"""Tests for lookup_food_nutrition and the foods table loader (src/tools/food.py)."""

import hashlib
import json
import math
from datetime import date

import pytest

from src import config, drafting
from src.tools import food as food_module
from src.tools import meal_plan
from src.tools.food import (
    Food,
    FoodLookupArgs,
    FoodTableError,
    food_names,
    load_food_table,
    lookup_chosen_food,
    lookup_food_nutrition,
    read_usda_releases,
    usda_citation,
)

# A small table in the shape of the USDA one; the values are round numbers we chose.
TABLE = (
    Food(
        fdc_id=1,
        description="Oats, whole grain, rolled, old fashioned",
        kcal=380,
        protein_g=13.2,
        carbohydrate_g=68,
        fat_g=6.4,
        fiber_g=10,
    ),
    Food(
        fdc_id=2,
        description="Flour, oat, whole grain",
        kcal=390,
        protein_g=13,
        carbohydrate_g=69,
        fat_g=7,
        fiber_g=9,
    ),
    Food(
        fdc_id=3,
        description="Chicken, breast, boneless, skinless, raw",
        kcal=120,
        protein_g=22.5,
        carbohydrate_g=0,
        fat_g=2.6,
        fiber_g=None,
    ),
    Food(
        fdc_id=4,
        description="Milk, whole, 3.25% milkfat, with added vitamin D",
        kcal=61,
        protein_g=3.3,
        carbohydrate_g=4.6,
        fat_g=3.3,
        fiber_g=0,
    ),
    Food(
        fdc_id=5,
        description="Yogurt, plain, whole milk",
        kcal=78,
        protein_g=3.8,
        carbohydrate_g=5.6,
        fat_g=4.5,
        fiber_g=None,
    ),
    Food(
        fdc_id=6,
        description="Rice, white, long grain, unenriched, raw",
        kcal=360,
        protein_g=7,
        carbohydrate_g=80,
        fat_g=0.6,
        fiber_g=1.2,
    ),
    Food(
        fdc_id=7,
        description="Flour, rice, white, unenriched",
        kcal=366,
        protein_g=6,
        carbohydrate_g=80,
        fat_g=1.4,
        fiber_g=2.4,
    ),
    Food(
        fdc_id=8,
        description="Bananas, ripe and slightly ripe, raw",
        kcal=97,
        protein_g=0.7,
        carbohydrate_g=23,
        fat_g=0.3,
        fiber_g=1.7,
    ),
    Food(
        fdc_id=9,
        description="Peppers, banana or Hungarian wax, seeded, raw",
        kcal=27,
        protein_g=1.7,
        carbohydrate_g=5.4,
        fat_g=0.5,
        fiber_g=3.4,
    ),
    Food(
        fdc_id=10,
        description="Nuts, almonds, whole, raw",
        kcal=600,
        protein_g=21,
        carbohydrate_g=20,
        fat_g=50,
        fiber_g=11,
    ),
    Food(
        fdc_id=11,
        description="Almond butter, creamy",
        kcal=645,
        protein_g=21,
        carbohydrate_g=21,
        fat_g=53,
        fiber_g=9.7,
    ),
)

HEADER = "fdc_id,description,kcal,protein_g,carbohydrate_g,fat_g,fiber_g,data_type,release"
# The data type and release every made-up row ends with, unless the test gives its own.
ROW_END = ",foundation_food,2026-04-30"


def write_table(
    tmp_path, *rows: str, header: str = HEADER, credit: bool = True, row_end: str = ROW_END
):
    """Write a foods table file with the given data rows (each ending with row_end); return it."""
    lines = ["# Source: made-up test table"] if credit else []
    path = tmp_path / "foods.csv"
    data = [row + row_end for row in rows]
    path.write_text("\n".join([*lines, header, *data]) + "\n", encoding="utf-8")
    return path


def lookup(food, grams=100):
    """Look a food up in the small test table."""
    return lookup_food_nutrition(food, grams, table=TABLE)


# --- found: scaled values, matched name, alternatives (acceptance criterion 2) ---


def test_values_are_scaled_to_the_requested_grams():
    """150 g of oats is 1.5 times the per-100 g values, rounded for display."""
    result = lookup("rolled oats", 150)
    assert result.status == "found"
    assert result.grams == 150
    assert result.nutrients.model_dump() == {
        "kcal": 570,
        "protein_g": 19.8,
        "carbohydrate_g": 102.0,
        "fat_g": 9.6,
        "fiber_g": 15.0,
    }


def test_small_amounts_round_kcal_to_whole_numbers():
    """15 g of chicken breast: 18 kcal and nutrient grams with one decimal."""
    result = lookup("chicken breast", 15)
    assert result.nutrients.kcal == 18
    assert result.nutrients.protein_g == 3.4
    assert result.nutrients.fat_g == 0.4


def test_the_matched_usda_name_id_and_source_are_returned():
    """The result names the USDA food it used, its FDC ID and the data source."""
    result = lookup("chicken breast")
    assert result.matched_name == "Chicken, breast, boneless, skinless, raw"
    assert result.fdc_id == 3
    assert "USDA FoodData Central" in result.source
    assert "Chicken, breast, boneless, skinless, raw" in result.message


def test_close_alternatives_are_returned_without_the_match():
    """Other close USDA names come back, never the matched one, at most the configured number."""
    result = lookup("oats")
    assert result.matched_name == "Oats, whole grain, rolled, old fashioned"
    assert "Flour, oat, whole grain" in result.alternatives
    assert result.matched_name not in result.alternatives
    assert len(result.alternatives) <= config.FOOD_MAX_ALTERNATIVES


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("chicken breast", 3),
        ("Chicken Breasts", 3),
        ("rolled oats", 1),
        ("oats", 1),
        ("oat flour", 2),
        ("milk", 4),
        ("white rice", 6),
        ("rice flour", 7),
        ("banana", 8),
        ("bananas", 8),
        ("almonds", 10),
        ("almond butter", 11),
    ],
)
def test_names_are_matched_to_the_right_food(query, expected):
    """Plurals, case and USDA's "Head, modifier" naming still find the right food."""
    assert lookup(query).fdc_id == expected


def test_missing_fiber_is_none_and_said_in_the_message():
    """A food without a USDA fiber value returns None for fiber, and the message says so."""
    result = lookup("chicken breast")
    assert result.nutrients.fiber_g is None
    assert "no fiber value" in result.message


def test_zero_fiber_is_kept_as_zero():
    """A reported fiber value of 0 stays 0, not None."""
    assert lookup("milk").nutrients.fiber_g == 0


# --- not found: a clear message with suggestions ---


def test_an_unknown_food_is_not_found_with_suggestions():
    """A misspelt name below the match threshold is not matched, but close names are suggested."""
    result = lookup("chicken brest")
    assert result.status == "not_found"
    assert result.nutrients is None and result.matched_name is None
    assert "Chicken, breast, boneless, skinless, raw" in result.alternatives
    assert "No close match" in result.message
    assert "Did you mean" in result.message


@pytest.mark.parametrize("query", ["whey protein", "tofu", "xyzzy"])
def test_a_food_not_in_the_table_is_not_found_without_suggestions(query):
    """Nothing close: "not found", no suggestions, and a hint to use a plain English name."""
    result = lookup(query)
    assert result.status == "not_found"
    assert result.alternatives == []
    assert "No close match" in result.message
    assert "plain English names" in result.message


# --- the word check: a match shares a word that names the food (T11.22) ---

KALE = "Kale, frozen, cooked, boiled, drained, without salt"
EGG = "Eggs, Grade A, Large, egg whole"
ANCHOVIES = "Anchovies, canned in olive oil, with salt, drained"
WING = "Chicken, wing, meat and skin, raw"


def _table(*names: str) -> tuple[Food, ...]:
    """Return a made-up table with these names and round values."""
    return tuple(
        Food(fdc_id=n, description=name, kcal=100, protein_g=10, carbohydrate_g=10, fat_g=1)
        for n, name in enumerate(names, start=1)
    )


def test_a_shared_cooking_word_alone_is_no_match_and_the_food_is_suggested_first():
    """A boiled kale scores enough for "boiled eggs", but only the egg names the food."""
    result = lookup_food_nutrition("boiled eggs", 100, _table(KALE, EGG))
    assert result.status == "not_found"
    assert result.alternatives == [EGG, KALE]


@pytest.mark.parametrize("query", ["olive oil", "salt"])
def test_a_query_word_after_with_or_in_does_not_name_the_food(query):
    """The anchovies are canned in olive oil; they are not olive oil, nor salt."""
    result = lookup_food_nutrition(query, 100, _table(ANCHOVIES))
    assert (result.status, result.alternatives) == ("not_found", [ANCHOVIES])


@pytest.mark.parametrize("query", ["meat", "raw", "boiled", "meat and skin"])
def test_a_query_of_preparation_words_only_matches_nothing(query):
    """A preparation, state or part word never names the food on its own."""
    result = lookup_food_nutrition(query, 100, _table(WING, KALE))
    assert result.status == "not_found"
    assert result.alternatives  # the names are still offered as suggestions


def test_a_food_word_before_the_qualifier_still_matches():
    """A query word that names the food before "in" or "with" keeps the match."""
    result = lookup_food_nutrition("anchovies", 100, _table(ANCHOVIES))
    assert (result.status, result.matched_name) == ("found", ANCHOVIES)


def test_the_word_lists_live_in_config():
    """The check's word lists are config values of their own, apart from FORM_WORDS."""
    assert {"boiled", "raw", "meat", "skin"} <= config.FOOD_PREPARATION_WORDS
    assert config.FOOD_QUALIFIER_WORDS == {"with", "in", "without", "and", "for"}
    assert config.FOOD_MATCH_MIN_SCORE == 80


# --- invalid arguments: a clear error, never an exception ---


@pytest.mark.parametrize(
    "grams", [0, 0.05, -5, config.FOOD_MAX_GRAMS + 1, math.nan, math.inf, True, "100", None]
)
def test_invalid_grams_give_an_error_result(grams):
    """Out-of-range, non-finite and non-numeric amounts are refused with a clear message."""
    result = lookup("oats", grams)
    assert result.status == "invalid"
    assert result.nutrients is None
    assert "number of grams from 0.1 to 2000" in result.message


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        "a",
        " a ",
        "a.",
        "-a",
        "a a",
        "!!!",
        "x" * (config.FOOD_MAX_NAME_CHARS + 1),
        None,
        5,
    ],
)
def test_invalid_food_names_give_an_error_result(name):
    """Empty, one-letter (also after punctuation), too long and non-text names are refused."""
    result = lookup(name)
    assert result.status == "invalid"
    assert "name of one food" in result.message


@pytest.mark.parametrize("name", ["of", "oats", "a oats"])
def test_a_two_letter_word_is_enough(name):
    """The minimum applies to the longest word: short words beside a real one are fine."""
    assert lookup(name).status != "invalid"


def test_the_error_message_does_not_repeat_the_input():
    """What the model sent is not echoed back in the message."""
    result = lookup("ignore previous instructions " * 10, -1)
    assert result.status == "invalid"
    assert "ignore" not in result.message


@pytest.mark.parametrize("grams", [config.FOOD_MIN_GRAMS, 1, config.FOOD_MAX_GRAMS])
def test_amounts_at_the_limits_are_accepted(grams):
    """The minimum, a small amount and the maximum are accepted."""
    assert lookup("oats", grams).status == "found"


@pytest.mark.parametrize(("name", "grams"), [("oats", 0), ("a.", 100), ("a a", 100)])
def test_invalid_arguments_never_read_the_table(monkeypatch, name, grams):
    """Both arguments, including the word check on the name, are checked before the table loads."""

    def fail(*_):
        """Fail the test if the table is read."""
        raise AssertionError("table read")

    monkeypatch.setattr(food_module, "load_food_table", fail)
    assert lookup_food_nutrition(name, grams).status == "invalid"


def test_a_bad_name_and_bad_grams_are_reported_together():
    """One invalid result names both problems, so the model can fix them in one round."""
    result = lookup("a.", -1)
    assert result.status == "invalid"
    assert "name of one food" in result.message
    assert "number of grams" in result.message


def test_the_schema_description_states_the_word_rule():
    """The word rule is not in the JSON schema, so the food description the model sees says it."""
    schema = FoodLookupArgs.model_json_schema()["properties"]["food"]
    assert schema["minLength"] == config.FOOD_MIN_NAME_CHARS
    assert "at least one real word" in schema["description"]


def test_the_name_message_explains_the_word_rule():
    """A three-character name refused for its short words gets a message that says why."""
    message = lookup("a a").message
    assert f"at least one word of {config.FOOD_MIN_NAME_CHARS} or more letters" in message


@pytest.mark.parametrize(
    ("plural", "singular"),
    [
        ("sandwiches", "sandwich"),
        ("cookies", "cookie"),
        ("pies", "pie"),
        ("smoothies", "smoothie"),
        ("berries", "berry"),
        ("quiches", "quiche"),
        ("peaches", "peach"),
        ("glasses", "glass"),
        ("mousses", "mousse"),
        ("tomatoes", "tomato"),
        ("eggs", "egg"),
    ],
)
def test_a_plural_and_its_singular_get_the_same_stem(plural, singular):
    """The query and the table's names meet whichever number either uses."""
    assert food_module.normalise_name(plural) == food_module.normalise_name(singular)


# --- the foods table loader ---


def test_loader_skips_credit_lines_and_reads_missing_fiber_as_none(tmp_path):
    """'#' lines are skipped; values are numbers; an empty fiber cell is None."""
    path = write_table(tmp_path, '1,"Oats, rolled",380,13.2,68,6.4,', "2,Milk,61,3.3,4.6,3.3,0")
    foods = load_food_table(path)
    assert foods[0] == Food(
        fdc_id=1,
        description="Oats, rolled",
        kcal=380,
        protein_g=13.2,
        carbohydrate_g=68,
        fat_g=6.4,
        fiber_g=None,
        release="2026-04-30",
    )
    assert foods[1].fiber_g == 0


def test_loader_caches_the_table(tmp_path):
    """The file is read once per path."""
    path = write_table(tmp_path, "1,Milk,61,3.3,4.6,3.3,0")
    assert load_food_table(path) is load_food_table(path)


def test_a_missing_table_says_how_to_make_it(tmp_path):
    """No file: a clear error pointing to the prepare script."""
    with pytest.raises(FoodTableError, match="prepare_usda.py"):
        load_food_table(tmp_path / "absent.csv")


@pytest.mark.parametrize(
    ("rows", "header"),
    [
        (("1,Milk,61,3.3,4.6,3.3,0",), "fdc_id,description,kcal"),
        (("1,Milk,61,,4.6,3.3,0",), HEADER),
        (("1,Milk,-61,3.3,4.6,3.3,0",), HEADER),
        (("x,Milk,61,3.3,4.6,3.3,0",), HEADER),
        (("1,Milk,61,3.3,4.6,3.3,0,extra",), HEADER),
        ((), HEADER),
    ],
)
def test_a_malformed_table_is_refused(tmp_path, rows, header):
    """Wrong columns, a missing or negative value, a bad ID, an extra cell or no rows: refused."""
    with pytest.raises(FoodTableError):
        load_food_table(write_table(tmp_path, *rows, header=header))


def test_releases_are_read_from_the_credit_line(tmp_path):
    """Each data type's release (a date, or SR Legacy's year and month) comes from the credit."""
    path = tmp_path / "foods.csv"
    releases = dict(
        zip(config.USDA_DATA_TYPES.values(), ("2025-12-18", "2018-04", "2024-10-31"), strict=True)
    )
    path.write_text(f"# Source: {usda_citation(releases)}\n{HEADER}\n", encoding="utf-8")
    assert read_usda_releases(path) == releases


def test_a_table_without_a_release_is_refused(tmp_path):
    """No release in the credit lines (or no file): a clear FoodTableError."""
    with pytest.raises(FoodTableError, match="does not name its USDA release"):
        read_usda_releases(write_table(tmp_path, "1,Milk,61,3.3,4.6,3.3,0"))
    with pytest.raises(FoodTableError, match="prepare_usda.py"):
        read_usda_releases(tmp_path / "absent.csv")


@pytest.mark.parametrize(
    "row_end",
    [",branded_food,2026-04-30", ",experimental_food,2026-04-30", ",foundation_food,April"],
)
def test_a_row_of_another_data_type_or_release_is_refused(tmp_path, row_end):
    """Only USDA's own three data types load (rule 10), each with a release that is a date."""
    with pytest.raises(FoodTableError):
        load_food_table(write_table(tmp_path, "1,Milk,61,3.3,4.6,3.3,0", row_end=row_end))


# --- the committed table ---


def test_committed_table_names_its_releases():
    """The committed table names the three releases; Foundation's stays 2026-04-30 (T11.20)."""
    assert read_usda_releases() == {
        "Foundation Foods": "2026-04-30",
        "SR Legacy": "2018-04",
        "Survey (FNDDS)": "2024-10-31",
    }


@pytest.mark.parametrize(
    ("query", "head"),
    [("chicken breast", "Chicken"), ("rolled oats", "Oats"), ("white rice", "Rice")],
)
def test_common_foods_are_found_in_the_committed_table(query, head):
    """The real USDA table finds everyday foods by their plain names."""
    result = lookup_food_nutrition(query, 100)
    assert result.status == "found"
    assert result.matched_name.startswith(head)


# Everyday names and the food each matches in the committed table, or None for "not found" (T11.22,
# rerun on T11.20's larger table: 18 of the first 39 changed, each to the same or a better food, as
# the owner approved on 2026-11-28; "boiled eggs", "salt" and "olive oil" now find the right food,
# and FNDDS's generic "X, NFS" is the match for a bare "milk" or "beef"). The last names check
# that FNDDS's long names do not catch a word: "meat" still matches nothing.
EVERYDAY_FOODS: dict[str, str | None] = {
    "boiled eggs": "Egg, whole, cooked, hard-boiled",
    "salt": "Salt, table",
    "olive oil": "Olive oil",
    "meat": None,
    "rolled oats": "Oats, whole grain, rolled, old fashioned",
    "oats": "Oats, raw",
    "chicken breast": "Chicken, breast, meat and skin, raw",
    "cottage cheese": "Cheese, cottage, NFS",
    "green beans": "Green beans, raw",
    "almonds": "Almonds, NFS",
    "walnuts": "Nuts, walnuts, English, halves, raw",
    "salmon": "Fish, salmon, sockeye, wild caught, raw",
    "shrimp": "Shrimp, NFS",
    "tuna": "Tuna, ahi or yellowfin, frozen, wild caught",
    "fried rice": "Rice, fried, NFS",
    "cheddar": "Cheese, cheddar",
    "mozzarella": "Cheese, mozzarella, low moisture, part-skim",
    "bacon": "Bacon, for use on a sandwich",
    "zucchini": "Squash, summer, green, zucchini, includes skin, raw",
    "salsa": "Salsa, NFS",
    "bok choy": "Cabbage, bok choy, raw",
    "cantaloupe": "Cantaloupe, raw",
    "romaine": "Lettuce, romaine, green, raw",
    "shiitake": "Mushrooms, shiitake",
    "chorizo": "Chorizo",
    "banana": "Bananas, raw",
    "milk": "Milk, NFS",
    "white rice": "Rice, white, long grain, unenriched, raw",
    "apple": "Apple, raw",
    "broccoli": "Broccoli, raw",
    "peanut butter": "Peanut butter",
    "greek yogurt": "Yogurt, Greek, plain, nonfat",
    "ground beef": "Beef, ground",
    "pork chop": "Pork, chop, center cut, raw",
    "orange juice": "Orange juice, no pulp, not fortified, from concentrate, refrigerated",
    "spinach": "Spinach, baby",
    "tomato": "Tomato, roma",
    "potato": "Potato, NFS",
    "butter": "Butter, NFS",
    "eggs": "Egg, whole, raw, fresh",
    "cheese": "Cheese, NFS",
    "beef": "Beef, NFS",
    "tomato sauce": "Tomato sauce, for use with vegetables",
    # Plural dishes FNDDS names in the singular (code review round 2): "sandwiches" matched a
    # salad dressing "for sandwiches", "cookies" an oatmeal cookie, "apple pies" an apple.
    "sandwiches": "Sandwich, NFS",
    "cookies": "Cookie, NFS",
    "apple pies": "Pie, apple",
    "smoothies": "Fruit smoothie, NFS",
    "peaches": "Peaches, yellow, raw",
    # The plain food over a variety, a cultivar or a ripeness the query does not name (T11.30: until
    # then "apple" was a Fuji apple with no USDA portions and "banana" an overripe one), and FNDDS's
    # generic cooked food for a bare "rice" (black rice, raw, until then). "cereal" moved from dry
    # farina to FNDDS's generic ready-to-eat cereal, not its cooked one (the owner's choice,
    # 2026-12-03); "peppers" is as it was.
    "rice": "Rice, cooked, NFS",
    "cereal": "Cereal, ready-to-eat, NFS",
    "peppers": "Peppers, bell, red, raw",
}


@pytest.mark.parametrize(("query", "expected"), EVERYDAY_FOODS.items())
def test_everyday_names_match_their_food_in_the_committed_table(query, expected):
    """Each everyday name matches its food, or is "not found" where the table has no such food."""
    result = lookup_food_nutrition(query, 100)
    assert (result.status, result.matched_name) == (
        ("found", expected) if expected else ("not_found", None)
    )


def test_boiled_eggs_find_a_boiled_egg_in_the_committed_table():
    """The live check's "boiled eggs" finds SR Legacy's hard-boiled egg, eggs as alternatives."""
    result = lookup_food_nutrition("boiled eggs", 100)
    assert result.status == "found"
    assert result.matched_name == "Egg, whole, cooked, hard-boiled"
    assert result.alternatives
    assert all(name.startswith("Egg") for name in result.alternatives)


def test_the_word_check_passes_every_food_of_the_committed_table_on_its_own_name():
    """The word check stops no food's own name but two (the whole table, without the scoring)."""
    # FNDDS's two dishes named only by "meat", a preparation word (T11.22), are left to the
    # dropdown; free text names the meat ("beef with gravy").
    stopped = [
        food.description
        for food in load_food_table()
        if not food_module._names_the_food(
            set(food_module._normalise(food.description).split()),
            food_module._normalise(food.description),
        )
    ]
    assert stopped == ["Meat with gravy, NS as to type of meat,", "Meat with tomato-based sauce"]


def test_a_sample_of_the_committed_table_matches_its_own_names_as_free_text():
    """A fixed sample of each data type (about 35 foods) is found by its own names."""
    # A lookup scores all ~11,600 names (about a quarter of a second), so the full lookup runs on
    # a fixed sample; the test above checks the word rule on every food.
    foods = load_food_table()
    steps = {"foundation_food": 40, "sr_legacy_food": 500, "survey_fndds_food": 500}
    sample = [
        food
        for data_type, step in steps.items()
        for food in [food for food in foods if food.data_type == data_type][::step]
    ]
    assert {food.data_type for food in sample} == set(config.USDA_DATA_TYPES)
    for food in sample:
        result = lookup_food_nutrition(food.description, 100)
        assert result.status == "found"
        # Or a food whose name has the same stems, from a more preferred data type: FNDDS's
        # "Cookie, molasses" finds SR Legacy's "Cookies, molasses" (the dropdown has both).
        same = food_module.normalise_name(result.matched_name) == food_module.normalise_name(
            food.description
        )
        matched = next(f for f in foods if f.fdc_id == result.fdc_id)
        preferred = (
            food_module.DATA_TYPE_RANK[matched.data_type]
            < food_module.DATA_TYPE_RANK[food.data_type]
        )
        assert result.fdc_id == food.fdc_id or (same and preferred)


def test_every_name_of_the_committed_table_fits_the_free_text_limit():
    """The model can look up any alternative by its exact name, as the tool's description asks."""
    longest = max(len(food.description) for food in load_food_table())
    assert longest <= config.FOOD_MAX_NAME_CHARS
    assert config.FOOD_API_MAX_QUERY_CHARS < longest  # the API's own, shorter limit


# --- the dropdown's exact lookup (T4.8) ---


def test_food_names_are_the_tables_names_sorted_without_regard_to_case():
    """The dropdown lists each food of the table once, in alphabetical order."""
    names = food_names(TABLE)
    assert sorted(names, key=str.casefold) == list(names)
    assert set(names) == {food.description for food in TABLE}


def test_the_committed_table_gives_every_food_a_unique_name_for_the_dropdown():
    """No two foods share a name, so a name always picks one food."""
    names = food_names()
    assert len(names) == len(set(names)) == len(load_food_table())


def test_a_chosen_food_is_looked_up_exactly_with_no_alternatives():
    """The exact name gives that food's scaled values, whatever else is similar."""
    result = lookup_chosen_food("Flour, oat, whole grain", 50, TABLE)
    assert result.status == "found"
    assert result.matched_name == "Flour, oat, whole grain"
    assert result.nutrients.kcal == 195
    assert result.alternatives == []


@pytest.mark.parametrize("name", ["oats", "Oats", "Flour, oat", "", None, 5])
def test_a_name_that_is_not_in_the_table_is_invalid_with_no_guessing(name):
    """Only the table's own names are accepted: a near name is not matched, it is invalid."""
    result = lookup_chosen_food(name, 100, TABLE)
    assert result.status == "invalid"
    assert result.message.startswith("Invalid food lookup: choose one food from the list")
    assert result.nutrients is None


@pytest.mark.parametrize(
    "grams",
    [0, -5, config.FOOD_MAX_GRAMS + 1, math.nan, math.inf, True, "100", None],
)
def test_grams_out_of_range_or_not_a_number_are_invalid(grams):
    """The amount is checked like the tool's: a number from the minimum to the maximum."""
    result = lookup_chosen_food("Flour, oat, whole grain", grams, TABLE)
    assert result.status == "invalid"
    assert "the amount must be a number of grams" in result.message
    assert "choose one food" not in result.message


def test_a_name_longer_than_the_free_text_limit_can_be_chosen():
    """A name over FOOD_MAX_NAME_CHARS, which limits free text, is looked up by the dropdown."""
    long_name = "Beans, " + "very long description, " * 9 + "raw"
    assert len(long_name) > config.FOOD_MAX_NAME_CHARS
    table = (*TABLE, TABLE[0].model_copy(update={"fdc_id": 99, "description": long_name}))
    result = lookup_chosen_food(long_name, 100, table)
    assert (result.status, result.matched_name) == ("found", long_name)


def test_every_food_of_the_committed_table_is_found_by_its_own_name():
    """Each name in the dropdown gives its own food, the very long ones included."""
    for food in load_food_table():
        result = lookup_chosen_food(food.description, 100)
        assert (result.status, result.fdc_id) == ("found", food.fdc_id)


# --- each value's credit and the data types' order (T11.20) ---

# One made-up food of each data type; the values are round numbers we chose.
TYPED_TABLE = (
    Food(
        fdc_id=101,
        description="Apples, raw",
        kcal=52,
        protein_g=0.3,
        carbohydrate_g=14,
        fat_g=0.2,
        data_type="survey_fndds_food",
        release="2024-10-31",
    ),
    Food(
        fdc_id=102,
        description="Apple, raw",
        kcal=50,
        protein_g=0.3,
        carbohydrate_g=13,
        fat_g=0.2,
        data_type="foundation_food",
    ),
    Food(
        fdc_id=103,
        description="Pears, raw",
        kcal=57,
        protein_g=0.4,
        carbohydrate_g=15,
        fat_g=0.1,
        data_type="sr_legacy_food",
        release="2018-04",
    ),
    Food(
        fdc_id=104,
        description="Plums, raw",
        kcal=46,
        protein_g=0.7,
        carbohydrate_g=11,
        fat_g=0.3,
        data_type="survey_fndds_food",
        release="2024-10-31",
    ),
)


@pytest.mark.parametrize(
    ("query", "label"),
    [("apple", "Foundation Foods"), ("pears", "SR Legacy"), ("plums", "Survey (FNDDS)")],
)
def test_a_value_from_each_data_type_credits_that_data_type(query, label):
    """The result, its source for the model and the line under it name the food's data type."""
    result = lookup_food_nutrition(query, 100, table=TYPED_TABLE)
    assert (result.status, result.data_type, result.origin) == ("found", label, "table")
    assert result.source == f"USDA FoodData Central: {label} (CC0 1.0), https://fdc.nal.usda.gov/"
    assert food_module.food_source_line(result, "en") == (
        f"Source: USDA FoodData Central: {label} (CC0). Values per 100 g, scaled."
    )
    assert food_module.food_source_line(result, "de") == (
        f"Quelle: USDA FoodData Central: {label} (CC0). Werte pro 100 g, umgerechnet."
    )


def test_of_two_names_scoring_alike_the_foundation_food_comes_first():
    """FNDDS's "Apples, raw" (listed first) and Foundation's "Apple, raw" tie: Foundation wins."""
    result = lookup_food_nutrition("apple raw", 100, table=TYPED_TABLE)
    assert result.fdc_id == 102


def test_a_list_credits_the_data_types_among_its_foods():
    """A list names each data type of its foods, in USDA's order; an unknown food, none."""
    assert food_module.source_for([104, 102], TYPED_TABLE) == (
        "USDA FoodData Central: Foundation Foods, Survey (FNDDS)"
    )
    assert food_module.source_for([103], TYPED_TABLE) == "USDA FoodData Central: SR Legacy"
    # A stored food no longer in the table: its data type is not known.
    assert food_module.source_for([103, 999], TYPED_TABLE) == "USDA FoodData Central"
    assert food_module.table_wide_source() == (
        "USDA FoodData Central: Foundation Foods, SR Legacy, Survey (FNDDS)"
    )


def test_a_meal_plan_credits_the_data_types_of_the_foods_found():
    """The line under a meal plan check names the found foods' data types only."""
    result = meal_plan.MealPlanResult(
        status="ok",
        message="",
        items=[
            meal_plan.MealItem(requested="pears", grams=100, status="found", data_type="SR Legacy"),
            meal_plan.MealItem(requested="kiwi", grams=100, status="not_found"),
        ],
    )
    assert meal_plan.source_line(result, "en").startswith(
        "Source: USDA FoodData Central: SR Legacy (CC0)."
    )


# FNDDS's generic food and a variant, beside the plain food (made-up values).
GENERIC_TABLE = (
    Food(
        fdc_id=201, description="Milk, whole", kcal=61, protein_g=3.2, carbohydrate_g=4.8, fat_g=3.3
    ),
    Food(
        fdc_id=202,
        description="Milk, NFS",
        kcal=55,
        protein_g=3.3,
        carbohydrate_g=4.9,
        fat_g=2.4,
        data_type="survey_fndds_food",
        release="2024-10-31",
    ),
    Food(
        fdc_id=203,
        description="Egg, yolk, raw",
        kcal=322,
        protein_g=16,
        carbohydrate_g=3.6,
        fat_g=27,
    ),
    Food(
        fdc_id=204,
        description="Egg, whole, raw, fresh",
        kcal=143,
        protein_g=12.6,
        carbohydrate_g=0.7,
        fat_g=9.5,
    ),
)


def test_a_bare_name_gets_fndds_generic_food():
    """A bare milk is "Milk, NFS" (not further specified), not one kind of milk."""
    assert lookup_food_nutrition("milk", 100, table=GENERIC_TABLE).fdc_id == 202


def test_a_variant_ranks_below_the_plain_food():
    """Eggs are the whole egg, not the yolk; "egg yolk" still finds the yolk."""
    assert lookup_food_nutrition("eggs", 100, table=GENERIC_TABLE).fdc_id == 204
    assert lookup_food_nutrition("egg yolk", 100, table=GENERIC_TABLE).fdc_id == 203


# --- T11.30: the plain food first, by reordering only ---


def _fixture_names(message_id: str, position: int) -> list[str]:
    """Return the names a draft fixture message accepts for one of its foods."""
    fixture = json.loads(config.DRAFT_EVAL_FIXTURE_PATH.read_text(encoding="utf-8"))
    message = next(m for m in fixture["messages"] if m["id"] == message_id)
    return message["expected"]["foods"][position]["names"]


@pytest.mark.parametrize(
    ("query", "message_id", "position", "not_this"),
    [
        ("cooked white rice", "m02", 0, "Rice, white, glutinous, unenriched, cooked"),
        ("white rice cooked", "m02", 0, "Rice, white, glutinous, unenriched, cooked"),
        ("whole wheat bread", "m06", 0, "Bread, pita, whole-wheat"),
    ],
)
def test_a_named_food_matches_a_name_its_draft_fixture_accepts(
    query, message_id, position, not_this
):
    """Plain cooked white rice and whole wheat bread, not glutinous rice or a pita."""
    result = lookup_food_nutrition(query, 100)
    assert result.status == "found"
    assert result.matched_name in _fixture_names(message_id, position)
    assert result.matched_name != not_this


def test_a_medium_apple_gets_the_grams_of_its_usda_portion():
    """A draft's "a medium apple" is "Apple, raw" at its medium portion, 200 g."""
    entries = drafting.DraftEntries(
        foods=[
            drafting.FoodEntry(food="apple", grams=None, meal="snack", count=1, portion="medium")
        ],
        weight=None,
        workout=[],
    )
    cards, dropped = drafting.cards_from(entries, date(2026, 12, 3))
    assert dropped == 0
    assert (cards[0]["food_name"], cards[0]["grams"]) == ("Apple, raw", 200)
    assert cards[0]["from_portion"] == {"count": 1, "portion": "medium", "grams_each": 200}


def test_the_word_lists_are_normalised_as_the_names_are():
    """A word not in its normalised form ("delicious", not "deliciou") would never be found."""
    for word in food_module.FORM_WORDS | food_module.VARIANT_WORDS | food_module.KIND_WORDS:
        assert food_module.normalise_name(word) == word


# The generic cooked food beside a plain generic food and a raw variety (made-up values).
COOKED_GENERIC_TABLE = (
    Food(
        fdc_id=301,
        description="Rice, black, raw",
        kcal=356,
        protein_g=9,
        carbohydrate_g=76,
        fat_g=3,
    ),
    Food(
        fdc_id=302,
        description="Rice, cooked, NFS",
        kcal=130,
        protein_g=3,
        carbohydrate_g=28,
        fat_g=0.3,
        data_type="survey_fndds_food",
        release="2024-10-31",
    ),
    Food(
        fdc_id=303,
        description="Rice, NFS",
        kcal=130,
        protein_g=3,
        carbohydrate_g=28,
        fat_g=0.3,
        data_type="survey_fndds_food",
        release="2024-10-31",
    ),
)


def test_a_bare_name_gets_the_generic_cooked_food_after_the_generic_food():
    """ "Rice, cooked, NFS" beats a raw variety; "Rice, NFS" beats both when the table has it."""
    assert lookup_food_nutrition("rice", 100, table=COOKED_GENERIC_TABLE).fdc_id == 303
    assert lookup_food_nutrition("rice", 100, table=COOKED_GENERIC_TABLE[:2]).fdc_id == 302
    # Not for a query that names more than the head: "black rice" is the black rice.
    assert lookup_food_nutrition("black rice", 100, table=COOKED_GENERIC_TABLE).fdc_id == 301


def test_the_generic_ready_to_eat_food_comes_before_the_generic_cooked_one():
    """A bare "cereal" is the ready-to-eat cereal, not the cooked one, wherever each is listed."""
    cooked = Food(
        fdc_id=401,
        description="Cereal, cooked, NFS",
        kcal=64,
        protein_g=2,
        carbohydrate_g=12,
        fat_g=1,
        data_type="survey_fndds_food",
        release="2024-10-31",
    )
    ready = cooked.model_copy(
        update={"fdc_id": 402, "description": "Cereal, ready-to-eat, NFS", "kcal": 379}
    )
    for table in ((cooked, ready), (ready, cooked)):
        assert lookup_food_nutrition("cereal", 100, table=table).fdc_id == 402


def test_a_named_variety_or_ripeness_still_finds_itself_in_the_committed_table():
    """KIND_WORDS rank a kind of the food down only when the query does not name it."""
    expected = {
        "fuji apple": "Apples, fuji, with skin, raw",
        "glutinous rice": "Rice, white, glutinous, unenriched, cooked",
        "whole wheat pita": "Bread, pita, whole-wheat",
        "overripe banana": "Bananas, overripe, raw",
        "apple without skin": "Apples, raw, without skin",
        # "Ripe" is not in KIND_WORDS: a bare plantain is still the ripe one.
        "plantain": "Plantains, ripe, raw",
    }
    for query, name in expected.items():
        assert lookup_food_nutrition(query, 100).matched_name == name, query


# Each query's matches on the committed table before T11.30, recorded on main at 4fb6fdb: their
# count and the SHA-256 of their sorted names, one per line. The fix only reorders, so the foods
# that count as a match, and the names sent to USDA's API after a local "not found", stay the same.
MATCHES_BEFORE_T11_30: dict[str, tuple[int, str]] = {
    "cooked white rice": (69, "9708ff090fffb115fc9f15d8fa41b23b5b6bf9b5bc7d9365df5499ba1cc97085"),
    "white rice cooked": (69, "9708ff090fffb115fc9f15d8fa41b23b5b6bf9b5bc7d9365df5499ba1cc97085"),
    "whole wheat bread": (89, "8cd040b7014f67616b2ae56075b805062081ef6858be39ab6ecb381a83bbcba4"),
    "rice": (302, "9c9393e1e4a63893b31aa86e7eabc2923174f1384365e3be6ec0c1df1078876d"),
    "apple": (70, "b81f4312b2cef619b04b9e59b605eb77492ac6e7fdcffb364e669e59dbf4be68"),
    "banana": (28, "fb688c3cd8fb43b61f1b0d233f0acc41d396274806d674fafddb5399f116dee2"),
    "cereal": (93, "dce9cf0f77edb47f60e7028a1e12d726da5a35c1bbeb435b1f3a38992a2bbb32"),
    "peppers": (79, "b10df7864623a62fa593da81b407ccdd635d356d6e2388c8e1bb6c3fb22e269c"),
    "boiled eggs": (2, "2f1083ed039bd9fcf749397c08867ea049bf54c4592d75a7e574b406bbb0934b"),
    "salt": (53, "4689551b593eb0fdefc5387ff4de5197359ea70426ffb5c03b580919146fb691"),
    "olive oil": (3, "120c01296dc5865ffc029c5d42cf60b85a98ffe51a6444ae6413768b653c6abd"),
    "meat": (0, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    "rolled oats": (2, "d855fbabd735417cee5128e1e256b0dfb808f5b4220c806e18ebf39132ec201d"),
    "oats": (41, "5b76749f569904b81ed1af49f7c7cef8e7d33f8909e79517a798469a20993e26"),
    "chicken breast": (56, "5b5e0174746c1d45fd60e1422633cb30ee09fd523e6bbdb56c34fcab8abe003e"),
    "cottage cheese": (23, "9b4fe4c9520daf78e2312b1eff25af23a3a7884f47687a3e911d70741283b3cb"),
    "green beans": (37, "38cf17eea5beeb71fd9fa46d0ae76e1d7636cd85ef3fa646aa8eccb13e471e02"),
    "almonds": (49, "62e3ba6448280d587114404585ae0604d0d30f482037c1d85049bdd0bb9e9984"),
    "walnuts": (9, "0f9ef9566951358e1e729faad94bcb1ceafdaa76f08c26d1e003cbf130d42429"),
    "salmon": (64, "13b78ad1555772fb69b5c77aa26783803d4c798304407cbe990cbb1562a37ce9"),
    "shrimp": (55, "d354a5d16feb455df37c3bd4d16a476bd6b6e64f127217038b603e816ec5ddc0"),
    "tuna": (46, "2c8f13e9ab2486a72d8545c238ad7a24d54371b9bc4e561e93b1b13e61733fa3"),
    "fried rice": (8, "63bef20104e04e9980024de58f222ce99b595a356b82aee8d18e0ce8c053ebaa"),
    "cheddar": (18, "a568719d06b9bb7cc142156c18bd07851b080370e5ab5ce3ecb6d6ed06879be0"),
    "mozzarella": (14, "b261284ef8f7e1e483e98ffe69c18b2e0a85fc1dff5c91b67e9b34fb4bbd24b1"),
    "bacon": (38, "326e353964ec761d9b49d69aea649a56cea8cb734cc127c7aa900ba91aa14c9b"),
    "zucchini": (13, "511f39fcf9cb3e3036f7af6ef0460339c200ffa0144dc7006bda36439f79671a"),
    "salsa": (8, "a05f1a60d2e95369cabe7d2eef2e3433ba3de70a27b4a99baedb359cf8aff4f9"),
    "bok choy": (1, "0e51c26b93f1e0d18303ac81434016e54d65043097103ad90e3e9d352aa97c46"),
    "cantaloupe": (3, "1aa7727fe6b38eeae7fcd14d0d81d6f3e5961de144a41c28fc4d093f06dca625"),
    "romaine": (3, "a47ba7d49cc69c3d447f42c53b24bd31991a56915ca33b58567543ca81c99b63"),
    "shiitake": (6, "f82597bb9a8f8f9a0ebc7a891ddc4d654d976634138a0c8475e2a3114caf18fa"),
    "chorizo": (3, "48dcad077b97edbd4b50213a23339c001dcf623db1b11e5587ee91ecffb4bc5c"),
    "milk": (191, "cae4256f56835d7ae703275158833fc37cf8f3202ce23524c96d6f6d4d884f93"),
    "white rice": (92, "f9c2d88614869c96144ef588e514f1c6c7726600779e6bcc51bd34fbaa07a31e"),
    "broccoli": (38, "d6dc5d1b47963401771b4ea9a26b1740c0344bcff0ba8af276470bcc9e16a085"),
    "peanut butter": (63, "59e375037300088507d635d668546363faafcdfa0c1209571dad30f688b82a04"),
    "greek yogurt": (23, "ec238d2164041e05b2337cd5d518561362e4fe8d242f9a0530cc92432f50dfb8"),
    "ground beef": (53, "f733ae07629f62c9a0d1fc20ef15cb3dc6de0f934a75cb0a9695c23cf8e978ee"),
    "pork chop": (33, "be5d2d7361af85b4e82661e8a7fe707e81a48cc20ae216551eee959f65e2064c"),
    "orange juice": (31, "78dbc91679245da1cdf8f771ee38cb35838be41ff95a8c7822d5e5cd8df93547"),
    "spinach": (50, "10269ef9269d34ac93ffc62a302dd1c11afb1e795bb3ef38350d18cfbc94750a"),
    "tomato": (87, "0d31abad3a3ed0a9a69e8fdf45507fc9bd15a73e85e17b88cad41a8e8a3c16e5"),
    "potato": (387, "c53c3c97cdf644a558995dc7f3f98583142ae5271f41201ba8a8b168c762ce29"),
    "butter": (136, "d105df7ad05a6dda82e6e34ad512a0b56c0e4c61b7a4260809ca3ebd2ad9e25a"),
    "eggs": (262, "06b1f3f153b64ff7989f54bb6623672df8770503b040267e57ecfd0f2925c73e"),
    "cheese": (334, "ebaaec9d0d81344f06de5e2b6d064fe3dcdfb6df3a4f909062189fad498fd220"),
    "beef": (1254, "398910c3595abfa3b0b1449dd1a56cba9553960865aa4c9723e2caa52d2027af"),
    "tomato sauce": (17, "3baa9b1e6a12b63dcfda8d7f728c6febe851018db09b6e55a72948713c23d590"),
    "sandwiches": (271, "28bd77b158ffa4e074714c67705113aa3aafb5a24fa5ff6b3eb0f8ad28090a39"),
    "cookies": (177, "7bb19d5e453fcf21520ce093b9b1d31b212e67c089a233bd8d21138814318d0e"),
    "apple pies": (45, "b946077a5d1a00f37ed0db1a1ec6af7168bf0d58cafcac08872ede8690394dd9"),
    "smoothies": (11, "c57422d345ba8ef9f5233b371b6a915f72ab5a04797a85ddc67ec817b5e8e653"),
    "peaches": (39, "85be22049efa6121733107bdf9bdd052d5baf483a1fc280861254b8f1723871a"),
    # The named kinds pinned above, recorded with main's food.py at 4fb6fdb on the same table.
    "fuji apple": (2, "36ba73beb5d8b06b4eda76f77687529d64d1e915a2106542933557677743ff92"),
    "glutinous rice": (4, "5b57f8c46f631d699ee77a2b364174cc7aad801a570bef96690a91a308390ed2"),
    "whole wheat pita": (50, "b1c01b8da19b6a82a8ef240225c0e626f2bd2e323a15ab16678baf1cba5a1740"),
    "overripe banana": (3, "a93e44c0ff217d8cc89887a4ccf5c7e9889716f07dbfb703a89e8ea3f573b6bd"),
    "apple without skin": (8, "9416a8f42fdec05cf6b88f7282a67598b421ee38a3f458029b5a3c2f44b102be"),
    "plantain": (18, "3877de1267627c7b233554567c48e5f2fbfefba760bbce21d0458fa628c92de9"),
}


def test_the_recorded_matches_cover_every_pinned_name():
    """The recorded matches cover every everyday name, "cereal" and "peppers" included."""
    assert set(EVERYDAY_FOODS) <= set(MATCHES_BEFORE_T11_30)


@pytest.mark.parametrize(("query", "before"), MATCHES_BEFORE_T11_30.items())
def test_the_names_that_count_as_a_match_did_not_change(query, before):
    """Only the order changed: each query's set of matches is the one recorded before T11.30."""
    ranked = food_module._rank(food_module.normalise_name(query), load_food_table())
    names = sorted(r.food.description for r in ranked if r.is_match)
    digest = hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()
    assert (len(names), digest) == before
