"""lookup_food_nutrition: nutrients of a food and amount, from the USDA FoodData Central table.

The table (`data/usda_foods.csv`) is made by `scripts/prepare_usda.py` from USDA FoodData Central's
Foundation Foods, SR Legacy and Survey (FNDDS) data (CC0 1.0; docs/SOURCES.md #21). The chat's
tool (`lookup_food_nutrition`) scores food names with rapidfuzz after folding case, punctuation
and simple plurals, and takes a name as the match only
when it also shares a word with the query that names the food (`_names_the_food()`); a misspelt
name is usually "not found", with the closest names as suggestions. The matched USDA name and close
alternatives are always returned, so the model and the user can see what was looked up. The Food
lookup tab's dropdown (`food_names`, `lookup_chosen_food`, T4.8) takes only the table's own names
and looks them up exactly, with no alternatives.
"""

import csv
import re
from collections.abc import Iterable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Literal, NamedTuple, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from rapidfuzz import fuzz, process, utils

from src import config, i18n
from src.i18n import Language

# The nutrient columns of data/usda_foods.csv, per 100 g of the food as described.
NUTRIENT_COLUMNS: tuple[str, ...] = ("kcal", "protein_g", "carbohydrate_g", "fat_g", "fiber_g")
# All its columns: the food, its nutrients, then the USDA data type and release it came from.
TABLE_COLUMNS: tuple[str, ...] = (
    "fdc_id",
    "description",
    *NUTRIENT_COLUMNS,
    "data_type",
    "release",
)
# What a result names as its source when no food was found (the table holds all three data types);
# a found food's result names its own data type (table_source()).
SOURCE = "USDA FoodData Central (CC0 1.0), https://fdc.nal.usda.gov/"
# A release: a date (YYYY-MM-DD), or a year and month (SR Legacy's final release, 2018-04).
RELEASE_PATTERN = r"\d{4}-\d{2}(?:-\d{2})?"
# Each data type and its release in the table's credit line (config.USDA_RELEASE_CREDIT).
RELEASE_IN_CREDIT = re.compile(
    "("
    + "|".join(re.escape(label) for label in config.USDA_DATA_TYPES.values())
    + f"), release ({RELEASE_PATTERN})"
)
# Each data type's place in the order of preference (config.USDA_DATA_TYPES), for ranking ties.
DATA_TYPE_RANK: dict[str, int] = {key: rank for rank, key in enumerate(config.USDA_DATA_TYPES)}
# Words that mark a processed form of a food ("Flour, almond", "Oat milk", "Egg, yolk, dried").
# A name with one the query does not ask for ranks below the plain food.
FORM_WORDS = frozenset({"flour", "oil", "juice", "dried", "powder", "milk", "butter"})
# Words that mark a variant of a food rather than the food itself, ranked like FORM_WORDS: on the
# larger table a bare "eggs" found "Egg, yolk", "bacon" a meatless bacon, "zucchini" a pickled one
# and "walnuts" honey roasted ones (T11.20). Normalised, as the names are.
VARIANT_WORDS = frozenset(
    {
        "yolk",
        "white",
        "meatless",
        "pickled",
        "canned",
        "smoked",
        "sheep",
        "goat",
        "honey",
        "imitation",
        "turkey",
    }
)
# Words that mark a kind of the food itself (a cultivar, a ripeness, a shape) or what was left out
# of it: "cooked white rice" found glutinous rice, "whole wheat bread" a pita, "apple" a Fuji apple
# (with no USDA portions) and "banana" an overripe one (T11.30). Unlike VARIANT_WORDS, they count
# only among the names of the food (after the head rule in _rank()), so the food's one kind still
# beats another food that names it: a table whose only banana is "Bananas, ripe and slightly ripe,
# raw" matches it for "banana", not "Peppers, banana ...". "Ripe" alone is not one, as a bare
# "plantain" means the ripe one. Normalised, as the names are (tests/test_food_lookup.py checks
# it): "glutinous" is "glutinou" and "delicious" (red or golden) "deliciou".
KIND_WORDS = frozenset(
    {
        "glutinou",
        "pita",
        "overripe",
        "underripe",
        "slightly",
        "fuji",
        "gala",
        "honeycrisp",
        "granny",
        "deliciou",
        "without",
    }
)
# The part of an FNDDS name, normalised, that marks its generic food ("Milk, NFS").
GENERIC_PART = "nfs"
# What follows the head of an FNDDS generic food, in the order preferred: "Milk, NFS", then the
# generic ready-to-eat food, then the generic cooked food, for a food FNDDS names only that way
# (T11.30). A bare "rice" is then cooked rice, as a gymer who writes "rice" ate it, not one variety
# of it raw; and a bare "cereal" the breakfast cereal eaten as it comes ("Cereal, ready-to-eat,
# NFS"), not FNDDS's cooked cereal, a porridge with a sixth of its energy.
GENERIC_TAILS: tuple[tuple[str, ...], ...] = (
    (GENERIC_PART,),
    ("ready to eat", GENERIC_PART),
    ("cooked", GENERIC_PART),
)


class FoodTableError(RuntimeError):
    """The foods table is missing or does not have the expected columns and values."""


class Food(BaseModel):
    """One row of the foods table: a USDA food and its nutrients per 100 g."""

    model_config = ConfigDict(frozen=True)

    fdc_id: int = Field(gt=0)
    description: str = Field(min_length=1)
    kcal: float = Field(ge=0)
    protein_g: float = Field(ge=0)
    carbohydrate_g: float = Field(ge=0)
    fat_g: float = Field(ge=0)
    # None when USDA reports no fiber value for the food ("not reported", not zero).
    fiber_g: float | None = Field(default=None, ge=0)
    # USDA's data type (a key of config.USDA_DATA_TYPES) and the release the row came from; the
    # committed table names both on every row (tests/test_prepare_usda.py). A food from the API
    # has no release; the data type's default serves the made-up tables of tests.
    data_type: str = "foundation_food"
    release: str | None = Field(default=None, pattern=f"^{RELEASE_PATTERN}$")

    @field_validator("data_type")
    @classmethod
    def _known_data_type(cls, value: str) -> str:
        """Refuse a data type the table is not made from (Branded and Experimental included)."""
        if value not in config.USDA_DATA_TYPES:
            raise ValueError("not one of USDA's own data types")
        return value


class FoodLookupArgs(BaseModel):
    """The tool's arguments, as the model sends them; checked before any lookup."""

    # extra="forbid": a call with any other field (e.g. `table`, the tests' hook) is refused.
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    food: str = Field(
        min_length=config.FOOD_MIN_NAME_CHARS,
        max_length=config.FOOD_MAX_NAME_CHARS,
        # A bare "chicken" or "rice" matches one variant chosen by name, not by nutrition. The word
        # rule below is not in the JSON schema the model sees, so the description states it.
        description=(
            "One food in plain English, with at least one real word (2 or more letters), as "
            "specific as possible (cut, form, raw or cooked), e.g. 'chicken breast skinless raw' "
            "or 'rolled oats'. Translate a food named in another language into English first "
            "(e.g. 'Hähnchenbrust' as 'chicken breast')."
        ),
    )
    # Strict: a JSON number only (no strings or booleans); an int is accepted.
    grams: float = Field(
        ge=config.FOOD_MIN_GRAMS,
        le=config.FOOD_MAX_GRAMS,
        allow_inf_nan=False,
        strict=True,
        description="Amount of the food in grams.",
    )

    @field_validator("food")
    @classmethod
    def _has_a_real_word(cls, value: str) -> str:
        """Refuse a name whose longest word, once punctuation is dropped, is too short."""
        # "a.", "-a" or "a a" would otherwise match "Eggs, Grade A" by chance. Checked here, not
        # after validation, so a bad name and bad grams are reported together.
        if max((len(word) for word in _normalise(value).split()), default=0) < (
            config.FOOD_MIN_NAME_CHARS
        ):
            raise ValueError("no word is long enough")
        return value


class Nutrients(BaseModel):
    """Nutrients in the requested amount of a food."""

    kcal: int
    protein_g: float
    carbohydrate_g: float
    fat_g: float
    # None when USDA reports no fiber value for the food.
    fiber_g: float | None


# What happened when the chat's food tool asked the USDA FoodData Central API (T9.9): it found the
# food, found no close match, did not send the name (not plain English words), had used up the
# turn's searches, or failed (the request timed out, the service was down, the key's quota was used
# up, the key was refused, or the answer could not be read).
ApiCode = Literal[
    "found",
    "no_match",
    "name_refused",
    "turn_limit",
    "timeout",
    "unavailable",
    "rate_limited",
    "key_rejected",
    "bad_response",
]


class FoodLookupResult(BaseModel):
    """What the tool returns: the scaled nutrients of the matched food, or why there are none."""

    status: Literal["found", "not_found", "invalid"]
    message: str
    grams: float | None = None
    matched_name: str | None = None
    fdc_id: int | None = None
    nutrients: Nutrients | None = None
    # Other close USDA names when found; "did you mean" suggestions when not found.
    alternatives: list[str] = Field(default_factory=list)
    source: str = SOURCE
    # Where the values came from (T9.9): the committed table, with the found food's data type (a
    # label of config.USDA_DATA_TYPES, T11.20), or the FoodData Central API, with the USDA data
    # type of the food it found (one of FOOD_API_DATA_TYPES).
    origin: Literal["table", "api"] = "table"
    data_type: str | None = None
    # None when the API was not asked (a match in the table, no key, or not the chat's tool).
    api_code: ApiCode | None = None


def usda_source(labels: Iterable[str | None]) -> str:
    """Return FoodData Central with the data types of these labels; alone if any is unknown."""
    # A label is a value of config.USDA_DATA_TYPES; None for a stored food no longer in the table.
    given = list(labels)
    if not given or None in given:
        return config.USDA_SOURCE
    known = [label for label in config.USDA_DATA_TYPES.values() if label in given]
    return config.USDA_SOURCE_TYPES.format(data_types=", ".join(known))


def table_source(labels: Iterable[str | None]) -> str:
    """Return the source a tool result names for values from the table (the model reads it)."""
    return f"{usda_source(labels)} (CC0 1.0), https://fdc.nal.usda.gov/"


def data_types_of(fdc_ids: Iterable[int], table: Sequence[Food] | None = None) -> list[str | None]:
    """Return the data type's label of each FDC ID in the table, None for one not in it."""
    try:
        foods = load_food_table() if table is None else table
    except FoodTableError, OSError, UnicodeDecodeError:
        foods = ()
    by_id = {food.fdc_id: food.data_type for food in foods}
    return [
        config.USDA_DATA_TYPES[by_id[fdc_id]] if fdc_id in by_id else None for fdc_id in fdc_ids
    ]


def source_for(fdc_ids: Iterable[int], table: Sequence[Food] | None = None) -> str:
    """Return the source of stored foods' values: FoodData Central and their data types."""
    return usda_source(data_types_of(fdc_ids, table))


def table_wide_source() -> str:
    """Return the source of the whole table (a picker that offers every food)."""
    return usda_source(config.USDA_DATA_TYPES.values())


def usda_source_line(labels: Iterable[str | None], lang: Language) -> str:
    """Return the line under values from the table, crediting each data type among them."""
    return i18n.t("usda.source_line", lang, source=usda_source(labels))


def food_source_line(result: FoodLookupResult, lang: Language) -> str:
    """Return the line under a found food's values: the table's source, or the API's (T9.9)."""
    # Shared by the tool results in the app and the summary PDF, so both credit the same data.
    if result.origin == "api":
        return i18n.t("usda.api_source_line", lang, data_type=result.data_type or "")
    return usda_source_line([result.data_type], lang)


def read_usda_releases(path: Path | None = None) -> dict[str, str]:
    """Return each USDA data type's label and release named in the foods table's credit line."""
    path = path or config.USDA_FOODS_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FoodTableError(
            f"{path.name} is missing; run python scripts/prepare_usda.py to make it."
        ) from None
    credit = " ".join(line for line in text.splitlines() if line.startswith("#"))
    found = dict(RELEASE_IN_CREDIT.findall(credit))
    if not found:
        raise FoodTableError(f"{path.name} does not name its USDA release.")
    # In the order of config.USDA_DATA_TYPES, whatever the order in the line.
    return {label: found[label] for label in config.USDA_DATA_TYPES.values() if label in found}


def usda_citation(releases: dict[str, str]) -> str:
    """Return the table's citation (config.USDA_CITATION) with each data type and its release."""
    return config.USDA_CITATION.format(
        releases="; ".join(
            config.USDA_RELEASE_CREDIT.format(label=label, release=release)
            for label, release in releases.items()
        )
    )


def load_food_table(path: Path | None = None) -> tuple[Food, ...]:
    """Return the foods in the table (read once per path, then cached)."""
    return _load_food_table(path or config.USDA_FOODS_PATH)


@lru_cache(maxsize=4)
def _load_food_table(path: Path) -> tuple[Food, ...]:
    """Read and validate the foods table, skipping the '#' credit lines at the top."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FoodTableError(
            f"{path.name} is missing; run python scripts/prepare_usda.py to make it."
        ) from None
    reader = csv.DictReader(line for line in text.splitlines() if not line.startswith("#"))
    if tuple(reader.fieldnames or ()) != TABLE_COLUMNS:
        raise FoodTableError(f"{path.name} does not have the columns {', '.join(TABLE_COLUMNS)}.")
    foods = []
    for number, row in enumerate(reader, start=1):
        try:
            foods.append(Food(**{key: (value or None) for key, value in row.items()}))
        except ValidationError, TypeError:
            raise FoodTableError(f"{path.name}: row {number} is not valid.") from None
    if not foods:
        raise FoodTableError(f"{path.name} has no foods.")
    return tuple(foods)


def normalise_name(text: str) -> str:
    """Return the text as names are compared: lower case, no punctuation, simple plurals reduced."""
    # Shared with the portion words of a food named by count (src/portions.py, T11.20).
    return _normalise(text)


def _normalise(text: str) -> str:
    """Lower-case the text, drop punctuation and reduce simple plurals, for name matching."""
    # The query and the names get the same stems, so the singular and the plural meet: "berries"
    # and "berry" are "berry"; "cookies", "cookie" and "pies", "pie" (FNDDS writes the singular)
    # are "cooky" and "py"; "sandwiches" is "sandwich"; "quiches", "quiche" are "quich" and
    # "mousses", "mousse" are "mouss".
    words = []
    for word in utils.default_process(text).split():
        if len(word) > 3 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 2 and word.endswith("ie"):
            word = word[:-2] + "y"
        elif len(word) > 3 and word.endswith("oes"):
            word = word[:-2]
        elif len(word) > 4 and word.endswith(("ches", "shes", "xes", "sses")):
            word = word[:-2]
        elif len(word) > 3 and word.endswith(("che", "sse")):
            word = word[:-1]
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.append(word)
    return " ".join(words)


def _score(query: str, choice: str, **_: object) -> float:
    """Score a name 0-100: the mean of overall similarity and "all query words are in it"."""
    # WRatio alone ranks "tuna" closer to "butter"; token_set_ratio alone gives "banana" a
    # perfect score for "Peppers, banana"; their mean worked best on the real table (T4.3).
    return (fuzz.WRatio(query, choice) + fuzz.token_set_ratio(query, choice)) / 2


def _names_the_food(query_words: set[str], name: str) -> bool:
    """Return whether a query word naming a food is among the name's words before a qualifier."""
    # `name` is normalised. Preparation words (config.FOOD_PREPARATION_WORDS) never name the food,
    # and what follows "with", "in", "without" or "and" is an ingredient or a note, not the food:
    # "olive oil" is not "Anchovies, canned in olive oil", "boiled eggs" not "Kale, ..., boiled".
    food_words = query_words - config.FOOD_PREPARATION_WORDS
    for word in name.split():
        if word in config.FOOD_QUALIFIER_WORDS:
            return False
        if word in food_words:
            return True
    return False


# The normalised names of the last few tables ranked, keyed by the table's identity. The committed
# table is loaded once per process (load_food_table's cache), so its ~11,600 names are normalised
# once instead of on every lookup; the table is kept beside its names so its ID is not reused.
_NAMES_CACHE: dict[int, tuple[Sequence[Food], list[str]]] = {}
_NAMES_CACHE_SIZE = 4


def _normalised_names(foods: Sequence[Food]) -> list[str]:
    """Return the table's names normalised for matching, worked out once per table."""
    cached = _NAMES_CACHE.get(id(foods))
    if cached is not None and cached[0] is foods:
        return cached[1]
    names = [_normalise(food.description) for food in foods]
    if len(_NAMES_CACHE) >= _NAMES_CACHE_SIZE:
        # Two sessions' threads may evict at once: a key already gone is no error.
        _NAMES_CACHE.pop(next(iter(_NAMES_CACHE), None), None)
    _NAMES_CACHE[id(foods)] = (foods, names)
    return names


class _Ranked(NamedTuple):
    """One food of a ranking, and whether it counts as the match (score and word check passed)."""

    food: Food
    is_match: bool


def _rank(query: str, foods: Sequence[Food]) -> list[_Ranked]:
    """Return the foods scoring at least the suggestion threshold, the matches first, best first."""
    # A match scores at least FOOD_MATCH_MIN_SCORE and names the food (_names_the_food()). The score
    # alone favours short names too much ("milk" scores higher on "Yogurt, plain, whole milk" than
    # on "Milk, whole, 3.25% milkfat"), so the foods are ordered by these, in turn:
    # 1. the matches first;
    # 2. a name that names the food before one that does not, so "boiled eggs", which matches
    #    nothing, suggests the egg names before the boiled kale;
    # 3. a name scoring at least the match threshold before one that does not;
    # 4. FNDDS's generic food ("Milk, NFS", not further specified) when the query is exactly its
    #    head, so a bare "milk" or "beef" gets the generic food, not one variant of it (T11.20),
    #    then its generic ready-to-eat and cooked foods ("Cereal, ready-to-eat, NFS" for "cereal",
    #    "Rice, cooked, NFS" for "rice", GENERIC_TAILS; T11.30);
    # 5. the plain food before a processed form or a variant the query does not name (FORM_WORDS,
    #    VARIANT_WORDS): "Nuts, almonds" before "Flour, almond" and "Almond butter" for
    #    "almonds", "Egg, whole" before "Egg, yolk" for "eggs";
    # 6. a name whose head (before the first comma) is made only of query words, since USDA names
    #    lead with the food itself: for "white rice", "Rice, white" is rice, "Flour, rice" flour;
    # 7. the plain food before a kind of it the query does not name (KIND_WORDS, T11.30): "Bananas,
    #    raw" before "Bananas, overripe, raw" and "Apple, raw" before "Apples, fuji, ..., raw";
    # 8. the higher token_set_ratio (how fully the query words appear in the name);
    # 9. the higher score, then the more preferred data type (Foundation Foods, SR Legacy, then
    #    Survey (FNDDS); config.USDA_DATA_TYPES), then the shorter, plainer name.
    names = _normalised_names(foods)
    hits = process.extract(
        query,
        names,
        scorer=_score,
        limit=None,
        score_cutoff=config.FOOD_SUGGESTION_MIN_SCORE,
    )
    query_words = set(query.split())
    checked = [(hit, _names_the_food(query_words, hit[0])) for hit in hits]

    def is_match(score: float, names_food: bool) -> bool:
        """Return whether a name with this score and word check counts as the match."""
        return names_food and score >= config.FOOD_MATCH_MIN_SCORE

    def order(
        item: tuple[tuple[str, float, int], bool],
    ) -> tuple[bool, bool, bool, int, bool, bool, bool, int, float, int, int]:
        """Sort key for one hit: the preferences listed above, in turn."""
        (name, score, index), names_food = item
        parts = [_normalise(part) for part in foods[index].description.split(",")]
        head = set(parts[0].split())
        tail = tuple(parts[1:])
        return (
            not is_match(score, names_food),
            not names_food,
            score < config.FOOD_MATCH_MIN_SCORE,
            GENERIC_TAILS.index(tail)
            if parts[0] == query and tail in GENERIC_TAILS
            else len(GENERIC_TAILS),
            bool((set(name.split()) & (FORM_WORDS | VARIANT_WORDS)) - query_words),
            not head <= query_words,
            bool((set(name.split()) & KIND_WORDS) - query_words),
            -round(fuzz.token_set_ratio(query, name)),
            -score,
            DATA_TYPE_RANK[foods[index].data_type],
            len(name),
        )

    return [
        _Ranked(foods[index], is_match(score, names_food))
        for (_, score, index), names_food in sorted(checked, key=order)
    ]


def _scale(food: Food, grams: float) -> Nutrients:
    """Scale the food's per-100 g values to the given amount, rounded for display."""
    factor = grams / 100
    digits = config.FOOD_DECIMALS
    return Nutrients(
        kcal=round(food.kcal * factor),
        protein_g=round(food.protein_g * factor, digits),
        carbohydrate_g=round(food.carbohydrate_g * factor, digits),
        fat_g=round(food.fat_g * factor, digits),
        fiber_g=None if food.fiber_g is None else round(food.fiber_g * factor, digits),
    )


def invalid_lookup_message(error: ValidationError) -> str:
    """State which arguments are wrong, as facts, without repeating what was sent."""
    fields = {str(e["loc"][0]) for e in error.errors() if e["loc"]}
    parts = lookup_problems(fields)
    return (
        "Invalid food lookup: " + ("; ".join(parts) or "the arguments do not fit the schema") + "."
    )


def lookup_problems(fields: set[str]) -> list[str]:
    """Return what is wrong with a food and grams pair, given the names of the failed fields."""
    parts = []
    if fields - set(FoodLookupArgs.model_fields):
        # Never names the extra field: it is the model's text.
        parts.append("only the arguments food and grams are accepted")
    if "food" in fields:
        parts.append(
            f"food must be the name of one food in {config.FOOD_MIN_NAME_CHARS} to "
            f"{config.FOOD_MAX_NAME_CHARS} characters, with at least one word of "
            f"{config.FOOD_MIN_NAME_CHARS} or more letters or digits"
        )
    if "grams" in fields:
        parts.append(
            f"the amount must be a number of grams from {config.FOOD_MIN_GRAMS:g} to "
            f"{config.FOOD_MAX_GRAMS}"
        )
    return parts


def lookup_food_nutrition(
    food: str, grams: float, table: Sequence[Food] | None = None
) -> FoodLookupResult:
    """Return the nutrients of the named food for the given grams, or a clear message why not."""
    # Invalid arguments and unknown foods give a result, never an exception; a missing or broken
    # table raises FoodTableError, which the tool wrapper (src/tools/registry.py) turns into a
    # tool error message. `table` replaces the committed foods table (tests); it is never a model
    # argument (the tool's args_schema is FoodLookupArgs).
    try:
        args = FoodLookupArgs(food=food, grams=grams)
    except ValidationError as exc:
        return FoodLookupResult(status="invalid", message=invalid_lookup_message(exc))

    query = _normalise(args.food)
    foods = load_food_table() if table is None else table
    ranked = _rank(query, foods)
    limit = config.FOOD_MAX_ALTERNATIVES

    if not ranked or not ranked[0].is_match:
        suggestions = [r.food.description for r in ranked[:limit]]
        message = "No close match in the USDA FoodData Central table."
        if suggestions:
            message += " Did you mean one of the alternatives? They are the closest names in it."
        else:
            message += (
                " No similar name: the table holds foods and dishes under USDA's plain English "
                "names (e.g. 'rolled oats')."
            )
        return FoodLookupResult(
            status="not_found", message=message, grams=args.grams, alternatives=suggestions
        )

    others = [r.food.description for r in ranked[1 : 1 + limit]]
    return _found(ranked[0].food, args.grams, others)


def _found(
    food: Food, grams: float, alternatives: list[str], data_type: str | None = None
) -> FoodLookupResult:
    """Return the "found" result for this food and amount; data_type for a food from the API."""
    message = f"{grams:g} g of {food.description}, from per-100 g USDA values."
    if data_type is not None:
        message = (
            "Not in the USDA FoodData Central table; found through the USDA FoodData Central API "
            f"({data_type}): {message}"
        )
    if food.fiber_g is None:
        message += " USDA reports no fiber value for this food."
    label = config.USDA_DATA_TYPES[food.data_type]
    extra: dict[str, object] = {"source": table_source([label]), "data_type": label}
    if data_type is not None:
        extra = {
            "source": config.FOOD_API_SOURCE.format(data_type=data_type),
            "origin": "api",
            "data_type": data_type,
            "api_code": "found",
        }
    return FoodLookupResult(
        status="found",
        message=message,
        grams=grams,
        matched_name=food.description,
        fdc_id=food.fdc_id,
        nutrients=_scale(food, grams),
        alternatives=alternatives,
        **extra,
    )


def food_names(table: Sequence[Food] | None = None) -> tuple[str, ...]:
    """Return the names of the foods in the table, sorted, for the Food lookup tab's dropdown."""
    foods = load_food_table() if table is None else table
    return tuple(sorted((food.description for food in foods), key=str.casefold))


def lookup_chosen_food(
    name: object, grams: object, table: Sequence[Food] | None = None
) -> FoodLookupResult:
    """Return the nutrients of the food with exactly this name, chosen from the dropdown (T4.8)."""
    # No fuzzy matching and no length limit on the name: it is one of the table's own names.
    # Anything else is invalid.
    foods = load_food_table() if table is None else table
    chosen = next((food for food in foods if food.description == name), None)
    # A number only (no strings or booleans); NaN fails both comparisons.
    grams_ok = (
        isinstance(grams, int | float)
        and not isinstance(grams, bool)
        and config.FOOD_MIN_GRAMS <= grams <= config.FOOD_MAX_GRAMS
    )
    if chosen is None or not grams_ok:
        parts = ["choose one food from the list"] if chosen is None else []
        parts += [] if grams_ok else lookup_problems({"grams"})
        return FoodLookupResult(
            status="invalid", message="Invalid food lookup: " + "; ".join(parts) + "."
        )
    return _found(chosen, float(cast(float, grams)), [])
