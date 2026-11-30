"""Grams for a food named by count ("two eggs"), from USDA's portion weights (T11.20).

The drafting model names only how many (`count`) and, when the message says one, the word for the
portion (`portion`: "large", "slice", "cup"); it never gives grams for them. `counted_grams()`
looks the word up among the matched food's own portions in `data/usda_portions.csv` (made by
`scripts/prepare_usda.py` from the three USDA data types). With no word, or a size the food does
not have, it takes the food's default portion (`config.PORTION_PIECE_WORDS` and the settings
beside it); a measure the food has no portion for ("tbsp", "bowl") gives no grams. No portion is
borrowed from another food. The card shows how the grams were worked out
("2 × large (50 g)"), and the gymer approves or changes them.
"""

import csv
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from src import config
from src.tools.food import Food, FoodTableError, normalise_name

COLUMNS = ("fdc_id", "portion", "grams")


class Portion(NamedTuple):
    """One of a food's USDA portions: its name and the grams of one portion."""

    name: str
    grams: float


class Counted(NamedTuple):
    """A count turned into grams: how many, of which portion, and the grams in all."""

    count: float
    portion: Portion
    grams: float


def load_portions(path: Path | None = None) -> Mapping[int, tuple[Portion, ...]]:
    """Return each food's portions by FDC ID (read once per path, then cached)."""
    return _load_portions(path or config.USDA_PORTIONS_PATH)


@lru_cache(maxsize=4)
def _load_portions(path: Path) -> Mapping[int, tuple[Portion, ...]]:
    """Read and check the portions file, skipping the '#' credit lines at the top."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FoodTableError(
            f"{path.name} is missing; run python scripts/prepare_usda.py to make it."
        ) from None
    reader = csv.DictReader(line for line in text.splitlines() if not line.startswith("#"))
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise FoodTableError(f"{path.name} does not have the columns {', '.join(COLUMNS)}.")
    found: dict[int, list[Portion]] = {}
    for number, row in enumerate(reader, start=1):
        try:
            fdc_id, name, grams = int(row["fdc_id"]), row["portion"].strip(), float(row["grams"])
        except TypeError, ValueError, AttributeError:
            raise FoodTableError(f"{path.name}: row {number} is not valid.") from None
        if fdc_id <= 0 or not name or not 0 < grams <= config.FOOD_MAX_GRAMS:
            raise FoodTableError(f"{path.name}: row {number} is not valid.")
        found.setdefault(fdc_id, []).append(Portion(name, grams))
    return {fdc_id: tuple(portions) for fdc_id, portions in found.items()}


def _words(text: str) -> list[str]:
    """Return the text's words as names are compared, each measure in USDA's short spelling."""
    # "2 tablespoons" finds SR Legacy's "tbsp", "2 tbsp" FNDDS's "tablespoon" (both become "tbsp").
    return [config.PORTION_SPELLINGS.get(word, word) for word in normalise_name(text).split()]


def _takes_default(words: Sequence[str]) -> bool:
    """Return whether the words are only a size or a piece ("large", "medium", "pieces")."""
    # "two pieces of banana" are two bananas when USDA names no "piece": the default's first
    # choice is a piece. A measure ("tbsp", "bowl") is not, and gives no grams instead.
    sizes = {word for size in config.PORTION_SIZE_WORDS for word in size.split()}
    allowed = sizes | config.PORTION_MEDIUM_WORDS | config.PORTION_PIECE_WORDS
    return bool(words) and set(words) <= allowed


def named_portion(portions: Sequence[Portion], word: str) -> Portion | None:
    """Return the portion the word names: the same name, a medium one, or the one that holds it."""
    # In turn: the same name; one holding the word and a medium word ("slice" is "medium or
    # regular slice", not "slice, crust not eaten"); the only one starting with it ("cup" is "cup,
    # chopped"); the only one holding it. Two or more of any kind but the first are a guess
    # ("link" among a cocktail link of 10 g, a breakfast link of 20 g and a bun-size one of 75 g):
    # None.
    wanted = _words(word)
    if not wanted:
        return None
    named = [(portion, _words(portion.name)) for portion in portions]
    for fits, only_one in (
        (lambda words: words == wanted, False),
        (
            lambda words: (
                set(wanted) <= set(words) and bool(set(words) & config.PORTION_MEDIUM_WORDS)
            ),
            True,
        ),
        (lambda words: words[: len(wanted)] == wanted, True),
        (lambda words: all(word in words for word in wanted), True),
    ):
        found = [portion for portion, words in named if fits(words)]
        if found:
            return found[0] if not only_one or len(found) == 1 else None
    return None


def _held_by_several(portions: Sequence[Portion], wanted: Sequence[str]) -> bool:
    """Return whether two or more portions hold the words; called once none is their name."""
    named = [_words(portion.name) for portion in portions]
    return sum(all(word in words for word in wanted) for words in named) > 1


def default_portion(food: Food, portions: Sequence[Portion]) -> Portion | None:
    """Return the portion a bare count means: a piece, medium, the only size, the usual amount."""
    # FNDDS's usual amount comes before its sizes (config.PORTION_USUAL_FIRST_TYPES).
    # One piece: first a portion named by a word of the food's name ("breast, bone and skin
    # removed" of a chicken breast, "banana" of a banana), then one named "piece", "fruit"... A
    # yield ("unit (yield from 1 lb ready-to-cook chicken)") is no piece.
    food_words = (
        set(_words(food.description)) - config.FOOD_PREPARATION_WORDS - config.FOOD_QUALIFIER_WORDS
    )
    named = [(portion, _words(portion.name)) for portion in portions]
    pieces = [(portion, words) for portion, words in named if words and "yield" not in words]
    for allowed in (food_words, config.PORTION_PIECE_WORDS):
        for portion, words in pieces:
            if words[0] in allowed:
                return portion
    usual_words = _words(config.PORTION_USUAL_AMOUNT)
    usual = next((portion for portion, words in named if words == usual_words), None)
    if usual is not None and food.data_type in config.PORTION_USUAL_FIRST_TYPES:
        return usual
    for portion, words in named:
        if words[:1] and words[0] in config.PORTION_MEDIUM_WORDS:
            return portion
    # A portion whose name starts with a size: "large", "extra large (9" or longer)".
    sizes = [
        portion
        for portion, words in named
        if any(words[: len(size.split())] == size.split() for size in config.PORTION_SIZE_WORDS)
    ]
    if len(sizes) == 1:
        return sizes[0]
    return usual


def counted_grams(
    food: Food,
    count: object,
    word: object,
    portions: Mapping[int, tuple[Portion, ...]] | None = None,
) -> Counted | None:
    """Return a count of the food in grams from its own portions, or None (no grams then)."""
    low, high = config.DRAFT_COUNT_RANGE
    if isinstance(count, bool) or not isinstance(count, int | float) or not low <= count <= high:
        return None  # NaN fails the range too
    try:
        by_id = load_portions() if portions is None else portions
    except FoodTableError, OSError, UnicodeDecodeError:
        return None
    own = by_id.get(food.fdc_id, ())
    wanted = _words(word) if isinstance(word, str) else []
    portion = named_portion(own, word) if wanted else None
    if portion is None and wanted and (not _takes_default(wanted) or _held_by_several(own, wanted)):
        # A measure the food has no portion for ("2 tbsp" of a food with only pieces), or a word
        # several of its portions hold ("large" among "large (4" long)" and "large, whole"): no
        # grams, rather than a guess. A size or piece the food does not have takes the default.
        return None
    portion = portion or default_portion(food, own)
    if portion is None:
        return None
    grams = round(float(count) * portion.grams, 1)
    if not config.FOOD_MIN_GRAMS <= grams <= config.FOOD_MAX_GRAMS:
        return None
    return Counted(float(count), portion, grams)
