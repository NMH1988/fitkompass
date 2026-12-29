"""A suggested foods draft from a client's own messages, checked in code (T11.15, D17, AC-56).

The model reads the client's own messages of the current week (never the coach's, each already
through the input guard and the domain guardrails by `review_messages.read()`) and the client's
current target, each delimited and escaped as data, never in the system prompt, and proposes foods
by name with a meal slot and grams (`FoodsDraft`, structured output). It proposes; the code decides
(`resolve()`): every name is matched to the local USDA table (`lookup_food_nutrition()`, never the
FoodData Central API) and a name with no match is dropped; grams outside the food log's range
(`config.FOOD_MIN_GRAMS` to `config.FOOD_MAX_GRAMS`) drop the food; a meal outside the food log's
fixed list drops it; a food stays at most once per slot, and at most `config.MAX_SUGGESTED_FOODS`
are kept; each proposed name passes the dish names' checks (`dishes.name_allowed()`: the domain
guardrails, the weekly review's diagnosis wordings, the health, diet and nutrition claims, the
injection check and links), so no medical diet gets through as a food; and a proposed name or its
matched table food that names a supplement (`config.FOODS_EXCLUDED_PATTERNS`: protein powders,
nutritional shakes, meal replacements, energy and sports drinks) is dropped. Nothing here reaches
the gymer: the coach edits the rows in the suggested foods editor and approves them before they are
saved (`src/agent/food_drafts.py`).

The consent this flow needs is (b) with its `foods` use (`src/coach_thread.py`), checked in the
store by the read, again right before the model call and again by the store at the save. This
module imports no streamlit.
"""

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from src import config, dishes
from src import weekly_review as wr
from src.prompt_data import escape_prompt_data
from src.store.suggestions import MEALS
from src.tools.food import Food, lookup_food_nutrition

# The consent (b) use a suggested foods draft reads under.
USE = "foods"
_LANGUAGES = {"en": "English", "de": "German"}
# Supplements are not foods for this list, whatever the model wrote (FOODS_EXCLUDED_PATTERNS).
_EXCLUDED = tuple(re.compile(pattern, re.IGNORECASE) for pattern in config.FOODS_EXCLUDED_PATTERNS)


def is_excluded(text: str) -> bool:
    """Return whether a food name names a supplement the draft never proposes."""
    return any(pattern.search(text) for pattern in _EXCLUDED)


class FoodIdea(BaseModel):
    """One food the model proposes: a name, a meal slot and grams, all checked in code."""

    model_config = ConfigDict(extra="forbid")

    # The field descriptions are part of what the model reads, so they say what the owner's
    # instruction says (O25); the limits come from config, which the code checks in resolve().
    food: str = Field(
        description=(
            "The plain food name in English, as the USDA food table names it, without nutrient "
            "or health qualifiers."
        )
    )
    meal: str = Field(description="One of the meal slots in <meals>.")
    # The description names the code's limits; the schema's bounds are outer ones, so a food
    # between the two is dropped alone in resolve() and the rest of the draft is kept.
    grams: float = Field(
        ge=config.SCHEMA_GRAMS_RANGE[0],
        le=config.SCHEMA_GRAMS_RANGE[1],
        description=(
            f"The suggested amount in grams, from {config.FOOD_MIN_GRAMS:g} to "
            f"{config.FOOD_MAX_GRAMS:g}."
        ),
    )


class FoodsDraft(BaseModel):
    """The model's draft: the foods it proposes for the client's list."""

    model_config = ConfigDict(extra="forbid")

    foods: list[FoodIdea] = Field(
        description=(
            f"The suggested foods, at most {config.MAX_SUGGESTED_FOODS}; each food at most once "
            "per meal slot."
        )
    )


@dataclass(frozen=True)
class Resolved:
    """The rows kept from a draft and how many proposed foods the checks dropped."""

    rows: list[dict]
    dropped: int


def build_messages(
    prompt_text: str,
    messages: Sequence[wr.ClientMessage],
    target: Mapping[str, float] | None,
    language: str,
) -> list[SystemMessage | HumanMessage]:
    """Return the model's input: the owner's instruction, then the data blocks, each escaped."""
    # The messages reach here only after the input guard and the domain guardrails passed them. A
    # message is shown as its Berlin day and its text, never an ID, a name or an address.
    sent = json.dumps([{"day": m.day, "text": m.text} for m in messages], ensure_ascii=False)
    target_json = "none" if target is None else json.dumps(dict(target))
    parts = [
        f"<language>\n{_LANGUAGES.get(language, 'English')}\n</language>",
        f"<meals>\n{', '.join(MEALS)}\n</meals>",
        f"<target>\n{target_json}\n</target>",
        f"<client_messages>\n{escape_prompt_data(sent)}\n</client_messages>",
    ]
    return [SystemMessage(prompt_text), HumanMessage("\n\n".join(parts))]


def _grams_ok(grams: object) -> bool:
    """Return whether the grams are a finite number within the food log's range."""
    return (
        isinstance(grams, int | float)
        and not isinstance(grams, bool)
        and math.isfinite(grams)
        and config.FOOD_MIN_GRAMS <= grams <= config.FOOD_MAX_GRAMS
    )


def resolve(draft: FoodsDraft, table: Sequence[Food]) -> Resolved:
    """Return the draft's foods that pass every check, matched to the USDA table, and the drops."""
    rows: list[dict] = []
    seen: set[tuple[str, int]] = set()
    dropped = 0
    for idea in draft.foods:
        if len(rows) >= config.MAX_SUGGESTED_FOODS:
            dropped += 1
            continue
        if (
            idea.meal not in MEALS
            or not _grams_ok(idea.grams)
            or not dishes.name_allowed(idea.food)
            or is_excluded(idea.food)
        ):
            dropped += 1
            continue
        found = lookup_food_nutrition(idea.food, idea.grams, table)
        food = (
            next((food for food in table if food.fdc_id == found.fdc_id), None)
            if found.status == "found"
            else None
        )
        # A plain name can still match a supplement in the table ("whey protein" finds a whey
        # protein powder), so the matched food is checked too.
        if food is None or is_excluded(food.description) or (idea.meal, food.fdc_id) in seen:
            dropped += 1
            continue
        seen.add((idea.meal, food.fdc_id))
        rows.append(
            {
                "meal": idea.meal,
                "fdc_id": food.fdc_id,
                "food_name": food.description,
                "grams": float(idea.grams),
            }
        )
    return Resolved(rows, dropped)
