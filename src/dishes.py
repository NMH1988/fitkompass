"""Dishes for a meal slot of the coach's plan, made and checked in code (T11.9, feature 34, D27).

A meal slot of the plan (T11.7) is a list of USDA foods with grams. Dishes come from two places:

- **The coach's recipes** (T11.8), scaled in code: a recipe fits a slot when every food of it is
  in the slot, and it is scaled to the largest portion factor the recipe page offers at which no
  food goes above the slot's grams for it (`recipe_dishes()`). No model sees a recipe.
- **Dishes the model names** (`DishIdeas`), only with the gymer's consent (d) and only when fewer
  recipes fit than `config.DISH_MAX_SUGGESTIONS`: a well-known dish in the app's language, made
  from part of the slot's foods with grams the model proposes, plus basics from
  `config.DISH_BASICS`. `checked_model_dishes()` keeps a dish only if its foods are the slot's
  (named exactly as listed), each at most the slot's grams, its basics on the list, its name on
  one line within `config.DISH_NAME_MAX_CHARS` and passing the domain guardrails' checks (medical
  conditions, the weekly review's diagnosis wordings) and the injection check; anything else drops
  the whole dish, counted. The basics carry no grams or nutrients (they are used in small,
  unmeasured amounts) and are never logged.

For every dish the nutrients come from the USDA data (a recipe's stored values, which came from
the table when the coach saved it, times the factor; a model dish's from the table), never from the
model, and the day's planned total with the dish in place of the slot's foods must not be below
`config.CALORIE_FLOOR_KCAL` (a daily floor: a single dish well under it is fine). A dish's keys
avoid the trace mask's kept names (`name`, `kind`, ...), so a dish's text is masked in a trace.

The YouTube button's link is built here from the dish's name only (`youtube_url()`, D28); the model
never writes a URL. The consent this flow needs is (d), `PURPOSE` (`docs/PRD.md`, "Consents").
"""

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Literal
from urllib.parse import quote_plus

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from src import chat, config, diary, guard, guardrails, i18n, llm
from src import recipes as recipe_service
from src.prompt_data import escape_prompt_data
from src.store import records
from src.tools.food import Food, load_food_table

# Consent (d) of the PRD: dish suggestions that send the coach's meal plan to a model.
PURPOSE = "dish_suggestions"
CONSENT_TEXT_KEY = "dishes.consent_text"
Source = Literal["recipe", "model"]
NUTRIENTS = ("kcal", "protein_g", "carbohydrate_g", "fat_g")
_LANGUAGE_NAMES = {"en": "English", "de": "German"}
# Grams compared with a tolerance: a recipe's grams times a quarter step may differ in the last bit.
_GRAMS_TOLERANCE = 1e-6
# What would make a link, an image, HTML or code in a dish name, or a URL: such a name is dropped.
_NOT_IN_A_NAME = re.compile(r"://|www\.|[\[\]<>`\\@|*_#]")
# Unicode hyphens and dashes (U+2010 to U+2015: a non-breaking hyphen, an en or em dash; U+2212,
# a minus sign) become a plain hyphen, so a claim written with one is checked like "low-carb", and
# the name shown and searched for uses the plain hyphen too.
_DASHES = re.compile(f"[{chr(0x2010)}-{chr(0x2015)}{chr(0x2212)}]")


class DishFood(BaseModel):
    """One food of a dish, as listed in <foods>, with the grams the dish uses."""

    model_config = ConfigDict(extra="forbid")

    food: str = Field(description="The food's name exactly as listed in <foods>.")
    # An outer bound for the provider's schema; the code checks the grams against the plan's.
    grams: float = Field(
        ge=config.SCHEMA_GRAMS_RANGE[0],
        le=config.SCHEMA_GRAMS_RANGE[1],
        description="The grams of it the dish uses: at most the grams <foods> lists for it.",
    )


class DishIdea(BaseModel):
    """A well-known dish made from part of the meal's foods."""

    model_config = ConfigDict(extra="forbid")

    dish: str = Field(description="The dish's common name, in the language <language> names.")
    foods: list[DishFood] = Field(description="The foods of <foods> the dish uses.")
    basics: list[str] = Field(
        description="Items of <basics> the dish also uses, exactly as listed there."
    )


class DishIdeas(BaseModel):
    """The dishes the model names for the meal; empty when none fits."""

    model_config = ConfigDict(extra="forbid")

    dishes: list[DishIdea] = Field(description="At most <count> dishes.")


def build_model(*, api_key: str | None = None, http_client: Any = None):
    """Build the dish model's client: its model, cap and the providers its consent names."""
    return llm.build_chat_model(
        config.DISH_MODEL,
        config.DISH_MAX_TOKENS,
        providers=config.DISH_PROVIDERS,
        api_key=api_key,
        http_client=http_client,
    )


def model_provider() -> str:
    """Return the name of the provider the dish model is pinned to, as the consent shows it."""
    names = {"openai": "OpenAI", "azure": "Microsoft Azure"}
    return " / ".join(names.get(slug, slug) for slug in config.DISH_PROVIDERS)


def consent_text(lang: i18n.Language) -> str:
    """Return consent (d)'s text in a language, naming OpenRouter, the provider and the count."""
    return i18n.t(
        CONSENT_TEXT_KEY, lang, provider=model_provider(), count=config.DISH_MAX_SUGGESTIONS
    )


def consent_version() -> str:
    """Return the version of consent (d)'s text: both languages, so either changing asks again."""
    return chat.prompt_version(consent_text("en") + "\n" + consent_text("de"))


def youtube_url(dish_name: str, lang: i18n.Language) -> str:
    """Return the YouTube search link for a dish: the configured URL, the name and "recipe"."""
    return config.DISH_SEARCH_URL + quote_plus(f"{dish_name} {config.DISH_SEARCH_WORD[lang]}")


# --- The plan -------------------------------------------------------------------------------------


def slot_foods(plan_items: Sequence[Mapping], meal: str) -> list[dict]:
    """Return the plan's foods of one meal slot, with their grams and nutrients."""
    keys = ("fdc_id", "food_name", "grams", *NUTRIENTS)
    return [{key: item[key] for key in keys} for item in plan_items if item["meal"] == meal]


def day_kcal_with(plan_items: Sequence[Mapping], meal: str, dish_kcal: float) -> float:
    """Return the plan's day energy with the dish in place of the slot's foods."""
    others = sum(item["kcal"] for item in plan_items if item["meal"] != meal)
    return others + dish_kcal


def keeps_floor(plan_items: Sequence[Mapping], meal: str, dish_kcal: float) -> bool:
    """Return True if the day's planned energy with the dish in place is not below the floor."""
    return day_kcal_with(plan_items, meal, dish_kcal) >= config.CALORIE_FLOOR_KCAL


def totals(foods: Sequence[Mapping]) -> dict[str, float]:
    """Return the foods' total energy and macronutrients."""
    return {key: sum(food[key] for food in foods) for key in NUTRIENTS}


def _within(grams: float, planned: float) -> bool:
    """Return True if grams are in the food log's range and at most the plan's grams."""
    return config.FOOD_MIN_GRAMS <= grams <= planned + _GRAMS_TOLERANCE


# --- The coach's recipes, scaled in code ----------------------------------------------------------


def recipe_factor(ingredients: Sequence[Mapping], slot: Sequence[Mapping]) -> float | None:
    """Return the largest portion factor at which the recipe fits the slot, or None."""
    planned = {food["fdc_id"]: food["grams"] for food in slot}
    if not ingredients or any(food["fdc_id"] not in planned for food in ingredients):
        return None
    fitting = [
        factor
        for factor in recipe_service.portion_factors()
        if all(_within(food["grams"] * factor, planned[food["fdc_id"]]) for food in ingredients)
    ]
    return max(fitting, default=None)


def recipe_dish(recipe: Mapping, slot: Sequence[Mapping]) -> dict | None:
    """Return a coach's recipe as a dish scaled to the slot, or None if it does not fit."""
    factor = recipe_factor(recipe["ingredients"], slot)
    if factor is None:
        return None
    foods = [
        {key: food[key] for key in ("fdc_id", "food_name", "grams", *NUTRIENTS, "fiber_g")}
        for food in recipe_service.scaled(recipe["ingredients"], factor)
    ]
    return {
        "source": "recipe",
        "recipe_id": recipe["id"],
        "factor": factor,
        "dish_name": recipe["name"],
        "foods": foods,
        "basics": [],
        "totals": totals(foods),
    }


def recipe_dishes(
    recipes: Sequence[Mapping], plan_items: Sequence[Mapping], meal: str
) -> list[dict]:
    """Return every coach's recipe that fits the slot and keeps the floor, the largest first."""
    slot = slot_foods(plan_items, meal)
    found = [dish for recipe in recipes if (dish := recipe_dish(recipe, slot)) is not None]
    kept = [dish for dish in found if keeps_floor(plan_items, meal, dish["totals"]["kcal"])]
    # The one covering most of the slot's energy first; the recipe's ID keeps the order stable.
    return sorted(kept, key=lambda dish: (-dish["totals"]["kcal"], dish["recipe_id"]))


# --- Dishes the model names, checked in code ------------------------------------------------------


def normalised_name(text: str) -> str:
    """Return a dish name as it is checked and shown: NFKC, no format characters, one line."""
    # Format characters (a soft hyphen, a zero-width space) are removed first, so none can split a
    # claim word or keep a letter from its accent; NFKC then composes letters and turns full-width
    # and other compatibility forms into plain ones (a full-width hyphen into "-"); Unicode dashes
    # become "-"; whitespace runs and line breaks become one space.
    visible = "".join(char for char in text if unicodedata.category(char) != "Cf")
    folded = unicodedata.normalize("NFKC", visible)
    return " ".join(_DASHES.sub("-", folded).split())


def name_allowed(dish_name: str) -> bool:
    """Return True if a dish name passes the guardrails, the diagnosis, claim and link checks."""
    if not dish_name or len(dish_name) > config.DISH_NAME_MAX_CHARS:
        return False
    if _NOT_IN_A_NAME.search(dish_name) or guard.looks_like_injection(dish_name):
        return False
    if guardrails.find_concern(dish_name) is not None:
        return False
    # A named condition or diagnosis, then a health, diet or nutrition claim that names none.
    patterns = (*config.REVIEW_DIAGNOSIS_PATTERNS, *config.DISH_CLAIM_PATTERNS)
    return not guardrails.matches_any(patterns, [dish_name])


def _basics(found: Sequence[str]) -> list[str] | None:
    """Return the dish's basics as listed in config, or None if one is not on the list."""
    known = {basic.casefold(): basic for basic in config.DISH_BASICS}
    kept: list[str] = []
    for basic in found:
        listed = known.get(" ".join(str(basic).split()).casefold())
        if listed is None:
            return None
        if listed not in kept:
            kept.append(listed)
    return kept


def _model_foods(
    idea: DishIdea, slot: Sequence[Mapping], table: Sequence[Food]
) -> list[dict] | None:
    """Return a dish's foods with nutrients from the USDA table, or None if one fails a check."""
    # A name as the model saw it in <foods> (escaped) or as the table has it: the same food.
    by_name = {food["food_name"]: food for food in slot}
    by_name.update({escape_prompt_data(food["food_name"]): food for food in slot})
    by_id = {food.fdc_id: food for food in table}
    foods: list[dict] = []
    for found in idea.foods:
        planned = by_name.get(found.food)
        if planned is None or any(food["fdc_id"] == planned["fdc_id"] for food in foods):
            return None  # a food outside the slot, or named twice
        grams = found.grams
        if not math.isfinite(grams) or not _within(grams, planned["grams"]):
            return None  # a made-up amount: none, or more than the plan's grams
        usda = by_id.get(planned["fdc_id"])
        if usda is None:
            return None
        nutrients = diary.snapshot(usda, grams)
        foods.append(
            {
                "fdc_id": usda.fdc_id,
                "food_name": usda.description,
                "grams": grams,
                **{key: nutrients[key] for key in (*NUTRIENTS, "fiber_g")},
            }
        )
    return foods or None


def checked_model_dishes(
    ideas: DishIdeas,
    plan_items: Sequence[Mapping],
    meal: str,
    *,
    wanted: int,
    taken: Sequence[str] = (),
    table: Sequence[Food] | None = None,
) -> tuple[list[dict], int]:
    """Return the model's dishes that pass every check (at most `wanted`) and how many dropped."""
    foods_table = load_food_table() if table is None else table
    slot = slot_foods(plan_items, meal)
    # The coach's recipe names are compared as the model's are, normalised the same way.
    names = {normalised_name(name).casefold() for name in taken}
    dishes: list[dict] = []
    dropped = max(0, len(ideas.dishes) - config.DISH_MAX_MODEL_DISHES)
    for idea in ideas.dishes[: config.DISH_MAX_MODEL_DISHES]:
        dish_name = normalised_name(idea.dish)
        foods = _model_foods(idea, slot, foods_table)
        basics = _basics(idea.basics)
        if (
            not name_allowed(dish_name)
            or dish_name.casefold() in names
            or foods is None
            or basics is None
            or not keeps_floor(plan_items, meal, totals(foods)["kcal"])
            or len(dishes) >= wanted
        ):
            dropped += 1
            continue
        names.add(dish_name.casefold())
        dishes.append(
            {
                "source": "model",
                "recipe_id": None,
                "factor": None,
                "dish_name": dish_name,
                "foods": foods,
                "basics": basics,
                "totals": totals(foods),
            }
        )
    return dishes, dropped


def _shown_grams(grams: float) -> float:
    """Return grams rounded down to 0.1 g, as the model is shown them."""
    return math.floor(grams * 10 + 1e-9) / 10


def build_messages(
    prompt_text: str, meal: str, slot: Sequence[Mapping], lang: i18n.Language, wanted: int
) -> list[SystemMessage | HumanMessage]:
    """Return the model's input: the owner's instruction, then the meal's data, delimited."""
    # Only the plan's meal slot (a fixed list), its USDA food names and grams, the basics list,
    # the language and the count: no text a person typed, no name, no other meal or the day.
    # Grams are shown rounded down to 0.1 g, so the amount the model may not exceed is never above
    # the stored one the check compares with.
    foods = "\n".join(
        f"- {escape_prompt_data(food['food_name'])}: {_shown_grams(food['grams'])} g"
        for food in slot
    )
    parts = [
        f"<meal>\n{meal}\n</meal>",
        f"<language>\n{_LANGUAGE_NAMES[lang]}\n</language>",
        f"<count>\n{wanted}\n</count>",
        f"<foods>\n{foods}\n</foods>",
        f"<basics>\n{', '.join(config.DISH_BASICS)}\n</basics>",
    ]
    return [SystemMessage(prompt_text), HumanMessage("\n\n".join(parts))]


# --- Logging a picked dish ------------------------------------------------------------------------


def still_fits(dish: Mapping, plan_items: Sequence[Mapping], meal: str) -> bool:
    """Return True if a picked dish still fits the slot of the plan as it is now."""
    slot = {food["fdc_id"]: food["grams"] for food in slot_foods(plan_items, meal)}
    return all(
        food["fdc_id"] in slot and _within(food["grams"], slot[food["fdc_id"]])
        for food in dish["foods"]
    ) and keeps_floor(plan_items, meal, dish["totals"]["kcal"])


def meal_entries(
    dish: Mapping, meal: str, day: date, today: date, table: Sequence[Food] | None = None
) -> list[records.MealEntry]:
    """Return a model dish's foods as plain entries, with the diary's checks and USDA values."""
    entries = []
    for food in dish["foods"]:
        item = diary.checked_meal_item(food["food_name"], food["grams"], meal, day, today, table)
        entries.append(records.MealEntry(**item))
    return entries
