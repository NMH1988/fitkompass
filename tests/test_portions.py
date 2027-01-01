"""Tests for the grams of a food named by count, from USDA's portion weights (src/portions.py)."""

import math
from datetime import date

import pytest

from src import config, drafting, portions
from src.portions import Portion
from src.tools.food import Food, FoodTableError, load_food_table

# Made-up foods and portions in the shape of USDA's; the grams are round numbers we chose.
EGG = Food(
    fdc_id=1,
    description="Egg, whole, cooked, hard-boiled",
    kcal=155,
    protein_g=12.6,
    carbohydrate_g=1.1,
    fat_g=10.6,
)
BANANA = Food(
    fdc_id=2, description="Banana, raw", kcal=89, protein_g=1.1, carbohydrate_g=23, fat_g=0.3
)
AVOCADO = Food(
    fdc_id=3, description="Avocado, raw", kcal=160, protein_g=2, carbohydrate_g=8.5, fat_g=14.7
)
BREAD = Food(
    fdc_id=4, description="Bread, white", kcal=266, protein_g=7.6, carbohydrate_g=49, fat_g=3.3
)
OATS = Food(
    fdc_id=5, description="Oats, rolled", kcal=380, protein_g=13, carbohydrate_g=68, fat_g=6.4
)
PEARS = Food(
    fdc_id=6, description="Pears, raw", kcal=57, protein_g=0.4, carbohydrate_g=15, fat_g=0.1
)
SOUP = Food(
    fdc_id=7, description="Soup, vegetable", kcal=40, protein_g=1, carbohydrate_g=7, fat_g=1
)
PORTIONS = {
    1: (Portion("cup, chopped", 136), Portion("tbsp", 8.5), Portion("large", 50)),
    2: (Portion("slice", 6), Portion("banana", 120), Portion("Quantity not specified", 120)),
    3: (Portion("slice", 15), Portion("fruit", 150), Portion("Quantity not specified", 30)),
    4: (Portion("slice", 28), Portion("large or thick slice", 40), Portion("extra large", 60)),
    6: (
        Portion("cup, sliced", 140),
        Portion("small", 150),
        Portion("medium", 180),
        Portion("large", 230),
    ),
    7: (Portion("cup", 245), Portion("Quantity not specified", 300)),
}


def counted(food, count, word=None):
    """Return the count in grams from the made-up portions."""
    return portions.counted_grams(food, count, word, PORTIONS)


# --- a portion the message names ---


@pytest.mark.parametrize(
    ("food", "count", "word", "portion", "grams"),
    [
        (EGG, 2, "large", "large", 100.0),
        (BREAD, 2, "slices", "slice", 56.0),  # the plural names the portion too
        (BREAD, 1, "Slice", "slice", 28.0),
        (PEARS, 1, "Large", "large", 230.0),
        (EGG, 1, "cup", "cup, chopped", 136.0),  # a name that starts with the word
        (SOUP, 1.5, "cup", "cup", 367.5),
    ],
)
def test_a_named_portion_gives_the_count_times_its_grams(food, count, word, portion, grams):
    """Two large eggs are 2 x large (50 g): the word picks the food's own portion."""
    result = counted(food, count, word)
    assert (result.count, result.portion.name, result.grams) == (count, portion, grams)


def test_the_same_name_comes_before_a_longer_one():
    """A word that is a portion's whole name wins over a longer name holding it."""
    assert counted(BREAD, 1, "slice").portion.name == "slice"
    assert counted(PEARS, 1, "large").portion.name == "large"


def test_a_measure_the_food_does_not_have_gives_no_grams():
    """A bowl of soup: no bowl among the soup's portions, so no grams rather than another one."""
    assert counted(SOUP, 1, "bowl") is None
    assert counted(EGG, 2, "slices") is None


def test_a_size_the_food_does_not_have_falls_back_to_its_default():
    """A small banana where USDA gives no sizes: one banana, the food's default."""
    assert counted(BANANA, 1, "small").portion.name == "banana"


@pytest.mark.parametrize(
    ("word", "portion"),
    [
        ("tbsp", "tablespoon"),
        ("tablespoons", "tablespoon"),
        ("teaspoon", "tsp"),
        ("ounces", "oz"),
        ("fluid ounces", "fl oz"),
    ],
)
def test_a_measure_is_found_in_either_spelling(word, portion):
    """SR Legacy writes "tbsp" and "oz", FNDDS "tablespoon": either word finds the other."""
    spelled = {8: (Portion("medium", 110), Portion(portion, 16))}
    food = Food(
        fdc_id=8, description="Peanut butter", kcal=588, protein_g=25, carbohydrate_g=20, fat_g=50
    )
    result = portions.counted_grams(food, 2, word, spelled)
    assert (result.portion.name, result.grams) == (portion, 32.0)


def test_a_word_held_by_several_portions_gives_no_grams():
    """Two sausage links among three kinds of link: no grams rather than a guess."""
    links = {
        7: (
            Portion("cocktail or miniature link", 10),
            Portion("breakfast size link", 20),
            Portion("bun-size or griller link", 75),
        )
    }
    assert portions.counted_grams(SOUP, 2, "links", links) is None


def test_a_size_several_portions_hold_gives_no_grams():
    """Two large ones among two kinds of large: no grams, not the default's medium."""
    larges = {6: (Portion("large (4 in long)", 200), Portion("large, whole", 230))}
    larges[6] += (Portion("medium", 180),)
    assert portions.counted_grams(PEARS, 2, "large", larges) is None


def test_a_medium_word_several_portions_hold_gives_no_grams():
    """Two medium doughnuts among two kinds of medium: no grams rather than USDA's first."""
    doughnuts = {7: (Portion("doughnut medium", 64), Portion("doughnut, medium", 60))}
    assert portions.counted_grams(SOUP, 2, "medium", doughnuts) is None


def test_a_piece_word_takes_the_default():
    """Two pieces of banana are two bananas when USDA names no piece."""
    assert counted(BANANA, 2, "pieces").portion.name == "banana"


# --- a count with no portion word: the default, in turn ---


def test_a_piece_is_named_by_any_word_of_the_food_s_name():
    """A roasted chicken breast is the "breast" portion, not the yield of a pound of chicken."""
    food = Food(
        fdc_id=9,
        description="Chicken, broilers or fryers, breast, meat only, cooked, roasted",
        kcal=165,
        protein_g=31,
        carbohydrate_g=0,
        fat_g=3.6,
    )
    found = {
        9: (
            Portion("unit (yield from 1 lb ready-to-cook chicken)", 52),
            Portion("cup, chopped or diced", 140),
            Portion("breast, bone and skin removed", 172),
        )
    }
    assert portions.counted_grams(food, 2, None, found).grams == 344.0


def test_a_bare_count_takes_one_piece_of_the_food_first():
    """A banana is the portion named "banana"; half an avocado is the "fruit", not 30 g."""
    assert counted(BANANA, 1) == portions.Counted(1.0, Portion("banana", 120), 120.0)
    assert counted(AVOCADO, 0.5) == portions.Counted(0.5, Portion("fruit", 150), 75.0)


def test_then_medium():
    """Pears with small, medium and large: "two pears" are two medium ones."""
    assert counted(PEARS, 2) == portions.Counted(2.0, Portion("medium", 180), 360.0)


def test_then_the_only_size():
    """The hard-boiled egg's only size is large: "two boiled eggs" are 2 x large (50 g)."""
    assert counted(EGG, 2) == portions.Counted(2.0, Portion("large", 50), 100.0)


def test_fndds_takes_its_usual_amount_before_its_sizes():
    """A smoothie: FNDDS's usual 324 g, not its medium cup of 864 g; SR Legacy keeps medium."""
    sizes = (Portion("small", 532), Portion("medium", 864), Portion("Quantity not specified", 324))
    fndds = Food(
        fdc_id=10,
        description="Fruit smoothie, NFS",
        kcal=60,
        protein_g=1,
        carbohydrate_g=14,
        fat_g=0.3,
        data_type="survey_fndds_food",
    )
    sr_legacy = fndds.model_copy(update={"data_type": "sr_legacy_food"})
    assert portions.counted_grams(fndds, 1, None, {10: sizes}).grams == 324.0
    assert portions.counted_grams(sr_legacy, 1, None, {10: sizes}).grams == 864.0


def test_then_the_usual_amount_eaten():
    """Soup has no piece and no size: FNDDS's "Quantity not specified" is taken."""
    assert counted(SOUP, 1).portion.name == "Quantity not specified"


def test_no_portion_that_fits_leaves_no_grams():
    """Bread's sizes are two (large or thick slice, extra large) and no piece: no grams."""
    assert counted(BREAD, 2) is None


def test_a_food_without_portions_borrows_none():
    """Oats have no portions of their own: no grams, even with a portion word."""
    assert counted(OATS, 1, "cup") is None


@pytest.mark.parametrize("count", [None, 0, 0.1, 21, -2, math.nan, math.inf, True, "2"])
def test_a_count_out_of_range_or_not_a_number_gives_no_grams(count):
    """Only a number within config.DRAFT_COUNT_RANGE is turned into grams."""
    assert counted(EGG, count) is None


def test_the_count_range_s_ends_are_kept():
    """A quarter and twenty pieces are within the range."""
    low, high = config.DRAFT_COUNT_RANGE
    assert counted(EGG, low).grams == round(low * 50, 1)
    assert counted(EGG, high).grams == high * 50


def test_grams_above_the_food_log_s_limit_give_none():
    """Twenty large soups would be over the food log's grams: no grams."""
    assert counted(SOUP, 20, "Quantity not specified") is None


# --- the portions file ---


def write_portions(tmp_path, *rows, header="fdc_id,portion,grams"):
    """Write a portions file with a credit line and these rows; return its path."""
    path = tmp_path / "portions.csv"
    path.write_text("\n".join(["# made-up portions", header, *rows]) + "\n", encoding="utf-8")
    return path


def test_the_file_is_read_by_food_in_its_order(tmp_path):
    """Credit lines are skipped; each food keeps its portions in the file's order."""
    path = write_portions(tmp_path, "1,large,50", "1,tbsp,8.5", "2,slice,28")
    assert portions.load_portions(path) == {
        1: (Portion("large", 50.0), Portion("tbsp", 8.5)),
        2: (Portion("slice", 28.0),),
    }


@pytest.mark.parametrize(
    ("rows", "header"),
    [
        (("1,large,50",), "fdc_id,name,grams"),
        (("x,large,50",), "fdc_id,portion,grams"),
        (("1,,50",), "fdc_id,portion,grams"),
        (("1,large,0",), "fdc_id,portion,grams"),
        (("1,large,2500",), "fdc_id,portion,grams"),
    ],
)
def test_a_malformed_file_is_refused(tmp_path, rows, header):
    """Wrong columns, a bad ID, no name, or grams of 0 or over the food log's limit: refused."""
    with pytest.raises(FoodTableError):
        portions.load_portions(write_portions(tmp_path, *rows, header=header))


def test_a_missing_file_gives_no_grams_not_an_error(tmp_path, monkeypatch):
    """Without the file a count gives no grams; the card is shown as before."""
    monkeypatch.setattr(config, "USDA_PORTIONS_PATH", tmp_path / "absent.csv")
    assert portions.counted_grams(EGG, 2, None) is None


# --- the draft cards (T11.5, T11.10) ---


def card(food="boiled eggs", grams=None, count=None, portion=None):
    """Return the one card of a reply with this food entry, on the committed tables."""
    entries = drafting.DraftEntries(
        foods=[
            drafting.FoodEntry(
                food=food, grams=grams, meal="breakfast", count=count, portion=portion
            )
        ],
        weight=None,
        workout=[],
    )
    cards, dropped = drafting.cards_from(entries, date(2026, 11, 28))
    assert dropped == 0
    return cards[0]


def test_the_live_check_s_two_boiled_eggs_get_100_g_from_the_built_table():
    """Two boiled eggs: SR Legacy's hard-boiled egg, 2 x large (50 g) = 100 g (T11.20)."""
    result = card(count=2)
    assert result["food_name"] == "Egg, whole, cooked, hard-boiled"
    assert result["grams"] == 100.0
    assert result["from_portion"] == {"count": 2.0, "portion": "large", "grams_each": 50.0}


def test_grams_in_the_message_win_over_a_count():
    """Two eggs of about 120 g: the card keeps 120 g and shows no portion."""
    result = card(grams=120.0, count=2)
    assert (result["grams"], result["from_portion"]) == (120.0, None)


def test_grams_past_the_limit_are_not_replaced_by_the_count():
    """Grams the message gives and the food log refuses stay empty: no portion takes their place."""
    result = card(grams=12000.0, count=3)
    assert (result["grams"], result["from_portion"]) == (None, None)


def test_a_named_portion_on_the_built_table():
    """Two slices of white bread: FNDDS's medium slice (28 g), not one without the crust."""
    result = card(food="white bread", count=2, portion="slices")
    assert result["food_name"] == "Bread, white"
    assert result["from_portion"] == {
        "count": 2.0,
        "portion": "medium or regular slice",
        "grams_each": 28.0,
    }
    assert result["grams"] == 56.0


def test_a_named_word_prefers_its_medium_portion():
    """A word among FNDDS-like sizes picks the medium one, not the slice with no crust."""
    sliced = (Portion("slice, crust not eaten", 13), Portion("medium or regular slice", 28))
    result = portions.counted_grams(BREAD, 1, "slice", {4: sliced})
    assert result.portion.name == "medium or regular slice"


def test_no_count_keeps_the_card_as_before():
    """A food with no amount at all: no grams and no portion, as before T11.20."""
    result = card()
    assert (result["grams"], result["from_portion"]) == (None, None)


def test_a_food_with_no_portion_that_fits_keeps_its_grams_empty():
    """A count of a food whose portions name no piece, size or usual amount: no grams."""
    food = next(
        f for f in load_food_table() if f.description == "Oats, whole grain, rolled, old fashioned"
    )
    assert portions.counted_grams(food, 1, None) is None
    result = card(food="rolled oats", count=1)
    assert (result["grams"], result["from_portion"]) == (None, None)


def test_the_schema_says_the_model_never_gives_grams_for_a_count():
    """The field descriptions the model reads state the rule (O26)."""
    schema = drafting.FoodEntry.model_json_schema()["properties"]
    assert "Never work out grams from a count" in schema["grams"]["description"]
    assert "'two eggs' is 2" in schema["count"]["description"]
    assert "Never a number of grams" in schema["portion"]["description"]


def test_a_reply_without_count_or_portion_still_reads():
    """Both are optional, so a reply written before T11.20 parses as before."""
    entry = drafting.FoodEntry.model_validate({"food": "oats", "grams": 80, "meal": None})
    assert (entry.count, entry.portion) == (None, None)
