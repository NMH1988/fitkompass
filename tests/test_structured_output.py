"""Tests for the structured output models and the prompts beside them (T10.3)."""

import json
import math
import re
from collections.abc import Iterator
from typing import Any

import httpx2
import pydantic
import pytest
from pydantic import BaseModel

from src import config, llm, units, weekly_review
from src.dishes import DishFood, DishIdea, DishIdeas
from src.drafting import DraftEntries, FoodEntry, SetGroup, WeightEntry
from src.foods_draft import FoodIdea, FoodsDraft
from src.note_drafting import NoteDrafts, ProposedNote
from src.rag.query_translation import QueryPlan
from src.reply_drafting import ReplyDraft
from src.weekly_review import (
    ClientReport,
    NutritionOnlyReview,
    NutritionRecommendation,
    Recommendation,
    Statement,
    WeeklyReview,
)

MODELS = (
    QueryPlan,
    WeeklyReview,
    Statement,
    Recommendation,
    ClientReport,
    NutritionOnlyReview,
    NutritionRecommendation,
    DraftEntries,
    FoodEntry,
    WeightEntry,
    SetGroup,
    DishIdeas,
    DishIdea,
    DishFood,
    FoodsDraft,
    FoodIdea,
)
PROMPTS = sorted((config.PROJECT_ROOT / "src" / "prompts").glob("*.md"))
FAKE_KEY = "sk-test-not-a-real-key"
# Decision, ticket, owner-task and criterion IDs: a developer reads them in a docstring, but the
# docstring is also the schema's description, and they mean nothing to the model.
PROJECT_ID = re.compile(r"\b(?:D\d+|T\d+\.\d+|O\d+|AC-\d+)\b")
EMPTY_VALUES = ([], {}, None, False, "", 0)


def _json_objects(text: str) -> Iterator[dict[str, Any]]:
    """Yield every JSON object written in the text, nested ones included."""
    decoder = json.JSONDecoder()
    for brace in re.finditer(r"\{", text):
        try:
            found, _ = decoder.raw_decode(text, brace.start())
        except json.JSONDecodeError:
            continue
        if isinstance(found, dict):
            yield found


def _is_skeleton(found: dict[str, Any], model: type[BaseModel]) -> bool:
    """Say whether the object lists two or more of the model's fields, every value empty."""
    # Empty values tell a skeleton from the prompt's few-shot examples, which fill the fields; a
    # skeleton written with placeholder values ("string", "integer or null") is not caught.
    shared = set(found) & set(model.model_fields)
    return len(shared) >= 2 and all(value in EMPTY_VALUES for value in found.values())


def _described(schema: dict[str, Any], where: str) -> Iterator[tuple[str, str | None]]:
    """Yield each object and property of a JSON schema with its description, nested ones too."""
    yield where, schema.get("description")
    for name, field in schema.get("properties", {}).items():
        yield f"{where}.{name}", field.get("description")
    for name, nested in schema.get("$defs", {}).items():
        yield from _described(nested, name)


def _schema_sent(model: type[BaseModel]) -> dict[str, Any]:
    """Return the json_schema the real client sends for the model, against a fake server."""
    requests: list[dict[str, Any]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        """Record the request and reply with a cut-off completion, so the call stops there."""
        requests.append(json.loads(request.content))
        choice = {"index": 0, "message": {"role": "assistant", "content": ""}}
        body = {"id": "gen-test", "object": "chat.completion", "created": 0, "model": "x"}
        return httpx2.Response(
            200, json={**body, "choices": [{**choice, "finish_reason": "length"}]}
        )

    chat = llm.build_chat_model(
        config.QUERY_TRANSLATION_MODEL,
        config.QUERY_TRANSLATION_MAX_TOKENS,
        api_key=FAKE_KEY,
        http_client=httpx2.Client(transport=httpx2.MockTransport(answer)),
    )
    with pytest.raises(llm.ReplyCutOffError), llm.mapped_errors():
        chat.with_structured_output(model, method="json_schema").invoke("question")
    return requests[0]["response_format"]["json_schema"]


# --- The schema is given once (criterion 1) -------------------------------------------------------


def test_the_skeleton_check_finds_the_old_query_translation_skeleton():
    """The check below catches the JSON skeleton the prompt held before T10.3."""
    old = '{"queries": [], "topics": [], "min_year": null, "evidence_tier": null}'
    assert any(_is_skeleton(found, QueryPlan) for found in _json_objects(f"Return:\n{old}\n"))


@pytest.mark.parametrize("prompt", PROMPTS, ids=lambda path: path.name)
def test_no_prompt_holds_a_schema_skeleton(prompt):
    """No prompt repeats a structured output model's fields as a JSON object of empty values."""
    for found in _json_objects(prompt.read_text(encoding="utf-8")):
        for model in MODELS:
            assert not _is_skeleton(found, model), f"{prompt.name} repeats {model.__name__}."


def test_every_example_in_the_query_translation_prompt_is_a_valid_plan():
    """Each example output in the owner's prompt has exactly the plan's fields and parses."""
    text = config.QUERY_TRANSLATION_PROMPT_PATH.read_text(encoding="utf-8")
    examples = [found for found in _json_objects(text) if "queries" in found]
    assert examples, "The prompt has no example output."
    for example in examples:
        assert set(example) == set(QueryPlan.model_fields), example["queries"]
        QueryPlan.model_validate(example)


# --- No prompt describes behaviour the app no longer has (criteria 2 and 3) -----------------------


@pytest.mark.parametrize("name", ["<profile>", "needs_tool", "needs_profile"])
def test_the_query_translation_prompt_names_nothing_the_app_dropped(name):
    """The prompt names no <profile> block and neither routing flag (dropped in T9.3 and T10.3)."""
    assert name not in config.QUERY_TRANSLATION_PROMPT_PATH.read_text(encoding="utf-8")


def test_the_plan_has_no_routing_flags():
    """QueryPlan keeps only the search fields: the agent decides on tools since T9.3."""
    assert tuple(QueryPlan.model_fields) == ("queries", "topics", "min_year", "evidence_tier")


# --- Field meanings live in the models (criterion 4) ----------------------------------------------


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.__name__)
def test_every_model_and_field_has_a_description(model):
    """Each model and each of its fields has a description, with no project ID in it."""
    for where, text in _described(model.model_json_schema(), model.__name__):
        assert text and text.strip(), f"{where} has no description."
        assert not PROJECT_ID.search(text), f"{where} names a project ID: {text}"


@pytest.mark.parametrize(
    "model",
    [QueryPlan, WeeklyReview, NutritionOnlyReview, DraftEntries, DishIdeas, FoodsDraft],
    ids=lambda model: model.__name__,
)
def test_the_strict_schema_sent_keeps_every_description(model):
    """The strict schema the real client sends carries every description, all fields required."""
    sent = _schema_sent(model)
    assert sent["strict"] is True
    schema = sent["schema"]
    assert all(text for _, text in _described(schema, model.__name__))
    assert dict(_described(schema, model.__name__)) == dict(
        _described(model.model_json_schema(), model.__name__)
    )
    for nested in (schema, *schema.get("$defs", {}).values()):
        assert nested["additionalProperties"] is False
        assert sorted(nested["required"]) == sorted(nested["properties"])
        assert '"default"' not in json.dumps(nested)


def _review_reply(content: str, finish_reason: str = "stop") -> Any:
    """Send a review request through the real client to a fake server that replies the content."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        """Reply with the given completion."""
        choice = {"index": 0, "message": {"role": "assistant", "content": content}}
        body = {"id": "gen-test", "object": "chat.completion", "created": 0, "model": "x"}
        return httpx2.Response(
            200, json={**body, "choices": [{**choice, "finish_reason": finish_reason}]}
        )

    chat = llm.build_chat_model(
        config.REVIEW_MODEL,
        config.REVIEW_MAX_TOKENS,
        api_key=FAKE_KEY,
        http_client=httpx2.Client(transport=httpx2.MockTransport(answer)),
    )
    structured = chat.with_structured_output(WeeklyReview, method="json_schema", include_raw=True)
    return structured.invoke("week")


def test_the_real_client_raises_the_schema_s_own_checks_for_the_review_to_name():
    """A reply over a text's limit or a list's size reaches the review as the SDK's error."""
    item = {"text": "CANARY-TEXT " + "x" * config.REVIEW_TEXT_MAX_CHARS, "evidence": []}
    review = {"observations": [item], "hypotheses": [], "recommendations": []}
    with pytest.raises(pydantic.ValidationError) as raised:
        _review_reply(json.dumps({**review, "client_reported": []}))
    assert weekly_review.reply_errors(raised.value) == ["too_long"]
    many = [{"text": "Logged 1 of 7 days.", "evidence": []}] * (config.REVIEW_MAX_ITEMS + 1)
    with pytest.raises(pydantic.ValidationError) as raised:
        _review_reply(json.dumps({**review, "observations": many, "client_reported": []}))
    assert weekly_review.reply_errors(raised.value) == ["too_many"]
    assert "CANARY" not in repr(weekly_review.reply_errors(raised.value))


def test_the_real_client_s_cut_off_review_is_a_cut_off_error():
    """A review reply cut at the token cap is ReplyCutOffError inside mapped_errors()."""
    with pytest.raises(llm.ReplyCutOffError), llm.mapped_errors():
        _review_reply("", finish_reason="length")


def test_the_nutrition_only_review_sends_its_one_kind_as_an_enum():
    """The real client sends the narrow schema's kind as a one-item enum, never a const."""
    sent = _schema_sent(NutritionOnlyReview)
    full = _schema_sent(WeeklyReview)
    kind = sent["schema"]["$defs"]["NutritionRecommendation"]["properties"]["kind"]
    assert kind["enum"] == ["nutrition"] and "const" not in kind
    assert full["schema"]["$defs"]["Recommendation"]["properties"]["kind"]["enum"] == [
        "nutrition",
        "training",
    ]


# --- Every number the model fills is bounded (T11.70) ---------------------------------------------

# A valid instance of each model with a number field the model fills, to change one field at a time.
BOUNDED = (
    (FoodEntry, {"food": "rice", "grams": 100.0, "meal": None, "count": 2.0, "portion": None}),
    (WeightEntry, {"value": 80.0, "unit": "kg"}),
    (SetGroup, {"exercise_id": "squat", "sets": 3, "reps": 8, "weight": 60.0, "unit": "kg"}),
    (DishFood, {"food": "rice", "grams": 100.0}),
    (FoodIdea, {"food": "rice", "meal": "lunch", "grams": 100.0}),
    *(
        (
            model,
            {
                "kind": "nutrition",
                "text": "Log every day next week.",
                "evidence": [],
                "model_suggestion": True,
                "direction": None,
                "source_range": None,
                "population": None,
                "target_kcal": 1800,
                "kcal_change": -200,
            },
        )
        for model in (Recommendation, NutritionRecommendation)
    ),
)


def _numbers(schema: Any, where: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield every number or integer type of a JSON schema with its place, nested ones too."""
    # A number with an enum (the evidence tier) is bounded by its choices: it is not yielded.
    if isinstance(schema, dict):
        if schema.get("type") in ("number", "integer") and "enum" not in schema:
            yield where, schema
        for key, value in schema.items():
            yield from _numbers(value, f"{where}.{key}")
    elif isinstance(schema, list):
        for index, value in enumerate(schema):
            yield from _numbers(value, f"{where}[{index}]")


def _bounds(model: type[BaseModel], field: str) -> dict[str, Any]:
    """Return the number type of one field of the model's schema, nullable or not."""
    found = [schema for _, schema in _numbers(model.model_json_schema()["properties"][field], "")]
    assert len(found) == 1, f"{model.__name__}.{field} has no single number type."
    return found[0]


def _outside(schema: dict[str, Any]) -> tuple[float, float]:
    """Return the values just below the minimum and just above the maximum."""
    low, high = schema["minimum"], schema["maximum"]
    if schema["type"] == "integer":
        return low - 1, high + 1
    return math.nextafter(low, -math.inf), math.nextafter(high, math.inf)


def _bounded_fields() -> Iterator[tuple[type[BaseModel], dict[str, Any], str]]:
    """Yield each model of BOUNDED with its valid payload and each of its number fields."""
    for model, payload in BOUNDED:
        for field in model.model_json_schema()["properties"]:
            if list(_numbers(model.model_json_schema()["properties"][field], "")):
                yield model, payload, field


@pytest.mark.parametrize(
    "model",
    (*MODELS, NoteDrafts, ProposedNote, ReplyDraft),
    ids=lambda model: model.__name__,
)
def test_every_number_the_model_fills_has_a_minimum_and_a_maximum(model):
    """Each number or integer in the model's schema, nested ones included, is bounded."""
    found = list(_numbers(model.model_json_schema(), model.__name__))
    for where, schema in found:
        assert "minimum" in schema and "maximum" in schema, f"{where} is not bounded."


@pytest.mark.parametrize(
    "model",
    [QueryPlan, WeeklyReview, NutritionOnlyReview, DraftEntries, DishIdeas, FoodsDraft],
    ids=lambda model: model.__name__,
)
def test_the_strict_schema_sent_keeps_every_bound(model):
    """The real client sends each number's minimum and maximum as the model's schema has them."""

    def bounds(schema: dict[str, Any]) -> list[tuple[Any, Any]]:
        """Return each number's bounds, in the schema's order."""
        return [(found["minimum"], found["maximum"]) for _, found in _numbers(schema, "")]

    sent = bounds(_schema_sent(model)["schema"])
    assert sent and sent == bounds(model.model_json_schema())


@pytest.mark.parametrize(
    ("model", "payload", "field"),
    list(_bounded_fields()),
    ids=[f"{model.__name__}.{field}" for model, _, field in _bounded_fields()],
)
def test_a_value_just_outside_a_bound_is_refused_and_the_bound_is_kept(model, payload, field):
    """Each bound is part of the model: the end itself parses, one step past it does not."""
    schema = _bounds(model, field)
    model.model_validate(payload)
    for kept in (schema["minimum"], schema["maximum"]):
        assert getattr(model.model_validate({**payload, field: kept}), field) == kept
    for refused in _outside(schema):
        with pytest.raises(pydantic.ValidationError):
            model.model_validate({**payload, field: refused})


def test_the_outer_bounds_reach_past_every_limit_the_code_checks():
    """A real entry the code would keep, in kg or lb, never fails the schema's outer bounds."""

    def lb(kg: float) -> float:
        """Return a kg limit in lb, rounded up to a tenth, never down."""
        return math.ceil(units.kg_to_lb(kg) * 10) / 10

    grams_low, grams_high = config.SCHEMA_GRAMS_RANGE
    assert grams_low <= config.FOOD_MIN_GRAMS and grams_high > config.FOOD_MAX_GRAMS
    count_low, count_high = config.DRAFT_SCHEMA_COUNT_RANGE
    assert count_low <= config.DRAFT_COUNT_RANGE[0] and count_high > config.DRAFT_COUNT_RANGE[1]
    sets_low, sets_high = config.DRAFT_SCHEMA_SETS_RANGE
    assert sets_low <= 1 and sets_high > config.DRAFT_MAX_SETS_PER_GROUP
    reps_low, reps_high = config.DRAFT_SCHEMA_REPS_RANGE
    assert reps_low <= config.WORKOUT_REPS_RANGE[0] and reps_high > config.WORKOUT_REPS_RANGE[1]
    load_low, load_high = config.DRAFT_SCHEMA_LOAD_RANGE
    assert load_low <= config.WORKOUT_WEIGHT_KG_RANGE[0]
    assert load_high > lb(config.WORKOUT_WEIGHT_KG_RANGE[1])
    body_low, body_high = config.DRAFT_SCHEMA_BODY_WEIGHT_RANGE
    assert body_low <= config.PROFILE_WEIGHT_KG_RANGE[0]
    assert body_high > lb(config.PROFILE_WEIGHT_KG_RANGE[1])
    assert lb(config.PROFILE_WEIGHT_KG_RANGE[1]) == pytest.approx(661.4)
