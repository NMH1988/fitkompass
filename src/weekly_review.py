"""The weekly review's content: its schema, the client's week as aggregates, and its checks (T9.16).

No model, network or store call here, so all of it is unit-tested; the workflow that calls it is
`src/agent/review.py` (D17).

- `WeeklyReview` is what the model writes (`with_structured_output`): observations, hypotheses and
  recommendations, each citing the evidence by its `[S#]` label. The stored draft adds the language.
- `aggregates()` turns a `dashboard.DashboardWeek` into the numbers the model gets: averages, the
  target, logged days, the weight change, sessions and volume, for "the client"; never a name, a
  food or a date of birth, and only the scopes the review uses.
- `validate()` checks a draft (AC-27, AC-35): every label is a chunk retrieved in this run; no
  recommended intake is below the calorie floor; no diagnosis; a training recommendation cites a
  training chunk, holds no program and no client set count, and carries a direction, the source's
  range (found in a cited chunk) and the population; the numbers quoted match the metrics or a
  cited chunk; a nutrition recommendation without a citation is labelled as the model's
  suggestion; no text names a metric by its field name (`metric_name`). `check_edit()` runs the
  safety checks on the coach's edit.
- `without_repeated_target()` drops, from the model's draft before its checks, a proposed target
  that repeats the current one and a change of 0 kcal (T11.31).
- The calorie floor is checked by arithmetic on a recommendation's two kcal fields (`target_kcal`,
  and the client's current target plus `kcal_change`), and on its texts by the patterns in config,
  which stay as the fallback for a figure written only in prose.

Each failed check is a code; the workflow sends the codes' fixed texts back to the model once.
"""

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from src import config, dashboard, guardrails
from src.chat import sources_block
from src.prompt_data import escape_prompt_data
from src.rag.retriever import RetrievedChunk, chunk_key

Kind = Literal["nutrition", "training"]
NUTRIENTS = ("kcal", "protein_g", "carbohydrate_g", "fat_g")
# The weekday a client message was sent, as <client_messages> names it (T11.14).
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# A recommendation's kcal figures as numbers (T10.2): a proposed daily intake, and a change to the
# client's current target (negative for a deficit).
KCAL_FIELDS = ("target_kcal", "kcal_change")
_LABEL = re.compile(r"\[?\bS(\d+)\b\]?")
# A <client_messages> label (T11.14), alone and inside a text.
_MESSAGE_LABEL = re.compile(r"M\d+")
_MESSAGE_LABEL_IN_TEXT = re.compile(r"\[?\bM\d+\b\]?")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\.\d{1,2}\.\d{4}\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# A clock time in a client_reported statement or a message it cites (T11.40): "H:MM" wherever it
# stands, "H.MM" only right before "Uhr" (elsewhere "1.50 h" is a length of time, read as a number)
# and, in a message only, a whole hour right before "Uhr". A match outside 0:00 to 23:59 is no time.
_CLOCK_COLON = re.compile(r"(?<![\d.,:])(\d{1,2}):(\d{2})(?!\d|[:.,]\d)")
# A message's "H:MM:SS" holds H:MM, so a statement's H:MM still passes against it; in a statement
# it stays numbers, as only the forms above are read as times there.
_CLOCK_SECONDS = re.compile(r"(?<![\d.,:])(\d{1,2}):(\d{2}):\d{2}(?!\d|[:.,]\d)")
_CLOCK_DOT = re.compile(r"(?<![\d.,:])(\d{1,2})\.(\d{2})(?=\s?uhr\b)", re.IGNORECASE)
_HOUR_BEFORE_UHR = re.compile(r"(?<![\d.,:])(\d{1,2})(?=\s?uhr\b)", re.IGNORECASE)
_DASHES = re.compile(r"[‐-―−-]")
_TO_BETWEEN_NUMBERS = re.compile(r"(?<=\d)\s*(?:to|bis)\s*(?=\d)")
_SPACE_AROUND_DASH = re.compile(r"\s*-\s*")
_SPACES = re.compile(r"\s+")
# A figure: digits with thousands or decimal marks, and "k" for a thousand when no letter follows
# it ("1k kcal"; "1000kcal" is 1000, never 1000k).
_FIGURE = r"\d+(?:[.,]\d+)*(?:k(?![a-z]))?"
# One optional approximate word before a figure of a range ("between about 1,000 and 1,300 kcal",
# "zwischen ca. 1.000 und etwa 1.300 kcal"), so the lower end is not lost. It starts a word, so
# "some" in "wholesome" is no approximate word.
_APPROXIMATE = (
    r"(?:\b(?:" + "|".join(re.escape(word) for word in config.REVIEW_KCAL_APPROXIMATE) + r")\s+)?"
)
# A word of letters only, for the whole-word change words.
_LETTER_WORD = re.compile(r"[^\W\d_]+")
# A kcal figure, or a range of two, checked from its lower end: "between X and Y" ("zwischen X und
# Y"), or X and Y joined by a dash, "to", "bis", "up to" or "bis zu" ("pair" or "low" is the lower
# end, "high" the figure or the upper end). A unit may follow a hyphen ("a 1,000-calorie day") and
# be written in any of its usual forms ("kcals", "Kilokalorien").
_PAIR = r"(?:between|zwischen)\s+" + _APPROXIMATE + r"(?P<pair>" + _FIGURE + r")\s*(?:and|und)\s*"
_LOW = r"(?P<low>" + _FIGURE + r")\s*(?:[\u2010-\u2015\u2212-]|to|bis|up\s+to|bis\s+zu)\s*"
_UNIT = r"\s*-?\s*(?:k?cals?|kilo\s?calories?|calories?|kilokalorien|kalorien)\b"
_KCAL = re.compile(
    r"(?:" + _PAIR + r"|" + _LOW + r")?" + _APPROXIMATE + r"(?P<high>" + _FIGURE + r")" + _UNIT,
    re.I,
)
# A mark that ends a sentence: a full stop, "!", "?" or ";" before a capital letter or the end, so
# "2.500", "ca." and "e.g." do not cut a sentence short. German capitalises nouns, so "z. B."
# before a noun still ends one; a change verb before it is then not seen and the figure is read as
# an intake, which fails safe.
_SENTENCE_END = re.compile(r"[.!?;](?=\s+[A-ZÄÖÜ]|\s*$)")

# The fixed text the model gets back for each failed check, on the one retry (English, as the
# prompt is; the coach sees these codes as their own texts in src/i18n/reviews.py).
ERROR_TEXTS: dict[str, str] = {
    "schema": "The reply did not follow the schema.",
    # Why a reply gave no draft, read from the schema's own checks (reply_errors()).
    "cut_off": (
        "The reply was cut off before it was finished; write fewer and shorter items, and leave "
        "out a field that is optional rather than fill it."
    ),
    "too_long": (
        f"An item's text is blank or longer than {config.REVIEW_TEXT_MAX_CHARS} characters; "
        "write it shorter, or leave the item out."
    ),
    "field_too_long": (
        "A recommendation's direction, source_range or population is longer than "
        f"{config.REVIEW_FIELD_MAX_CHARS} characters; shorten it, and in a nutrition "
        "recommendation set all three to null."
    ),
    "too_many": f"A list has more than {config.REVIEW_MAX_ITEMS} items; keep the most useful ones.",
    "too_many_labels": (
        f"An item cites more than {config.REVIEW_MAX_CHUNKS} labels from <sources>, or a "
        f"client_reported statement more than {config.THREAD_MESSAGES_TO_MODEL} from "
        "<client_messages>; cite only the labels that support it."
    ),
    "unknown_evidence": "A citation names a label that is not in <sources>.",
    "observation_evidence": (
        "An observation cites a source; observations come from <metrics> only, so leave their "
        "evidence empty."
    ),
    "calorie_floor": (
        "A recommendation, or a hypothesis that cites a source, names a kcal figure below "
        f"{config.CALORIE_FLOOR_KCAL} kcal a day, or a recommendation's target_kcal, or the "
        f"client's current target plus its kcal_change, is below {config.CALORIE_FLOOR_KCAL} kcal "
        "a day; put the client's current intake in an observation and describe only the "
        'direction of the change, or write a change as "reduce intake by 300 kcal" or "a 300 kcal '
        'deficit".'
    ),
    "kcal_change_no_target": (
        "A recommendation sets kcal_change, but <metrics> has no current target to change; set "
        "kcal_change to null."
    ),
    "diagnosis": "A text names a medical condition or diagnosis.",
    "training_uncited": "A training recommendation does not cite a resistance training source.",
    "training_fields": (
        "A training recommendation lacks its direction, source_range or population."
    ),
    "source_range": (
        "A training recommendation's source_range is not quoted exactly from a cited source."
    ),
    "program": "A training recommendation is a program (sets and reps, days, a plan).",
    "client_volume": (
        "A training recommendation gives the client's own set count or volume; leave that "
        "number to the coach."
    ),
    "number": "A number is neither in <metrics> nor in a source the item cites.",
    # T11.31: the coach and the client read the review as plain words.
    "metric_name": (
        "A text names a key or a value of <metrics> that holds an underscore, such as "
        'average_minus_target or an exercise ID; say it in plain words instead, such as "the '
        'gap to the kcal target" or "the bench press".'
    ),
    "suggestion_label": (
        "A nutrition recommendation without a citation must have model_suggestion true, and one "
        "with a citation false."
    ),
    # T11.14: the statements taken from the client's own messages.
    "message_evidence": (
        "An observation, hypothesis or recommendation cites a label from <client_messages>; only a "
        "client_reported statement cites a message."
    ),
    "unknown_message": (
        "A client_reported statement cites a label that is not in <client_messages>, or there is "
        "no <client_messages> block; leave client_reported empty then."
    ),
    "report_uncited": "A client_reported statement cites no label from <client_messages>.",
    "report_number": "A client_reported statement has a number the messages it cites do not hold.",
}


class Statement(BaseModel):
    """An observation or a hypothesis, with the labels of the sources it cites."""

    # The docstrings and field descriptions of the three review models reach the model as the
    # JSON schema's descriptions: their wording is the owner's (O18), so change it only with the
    # owner.
    model_config = ConfigDict(frozen=True)

    # No default and no string length in the schema (OpenAI's strict mode), so both are checked
    # by the validators below.
    text: str = Field(
        description=(
            "One observation grounded only in <metrics>, or one hypothesis in cautious language; "
            "in the review's language."
        )
    )
    evidence: tuple[str, ...] = Field(
        max_length=config.REVIEW_MAX_CHUNKS,
        description="Labels from <sources> that support this item, such as S1; empty for an "
        "observation.",
    )

    @field_validator("text")
    @classmethod
    def _text_is_short_and_not_blank(cls, text: str) -> str:
        """Strip the text and refuse a blank one or one over REVIEW_TEXT_MAX_CHARS."""
        return _checked_text(text, config.REVIEW_TEXT_MAX_CHARS)


class ClientReport(BaseModel):
    """What the client reported about the week's exercise, food, body, sleep or recovery."""

    # T11.14. The docstring and the descriptions reach the model in the schema, so their wording
    # is approved by the owner (O25 and O29, as the other review models' is O18's): change it only
    # with the owner. They name the same areas as the prompt's rules, so a message that bears on
    # none of them (scheduling, thanks, greetings) gets no statement (T11.37).
    model_config = ConfigDict(frozen=True)

    text: str = Field(
        description=(
            "One thing the client reported in <client_messages> about the review week's exercise, "
            "food intake, body, sleep or recovery (for example poor sleep), worded as what the "
            "client reported, not as a fact or a diagnosis, with no message label in the text; "
            "in the review's language."
        )
    )
    messages: tuple[str, ...] = Field(
        max_length=config.THREAD_MESSAGES_TO_MODEL,
        description="Labels from <client_messages> this statement comes from, such as M1; at "
        "least one.",
    )

    @field_validator("text")
    @classmethod
    def _text_is_short_and_not_blank(cls, text: str) -> str:
        """Strip the text and refuse a blank one or one over REVIEW_TEXT_MAX_CHARS."""
        return _checked_text(text, config.REVIEW_TEXT_MAX_CHARS)


class Recommendation(BaseModel):
    """A recommendation addressed to the coach, nutrition or training, with its evidence."""

    model_config = ConfigDict(frozen=True)

    kind: Kind = Field(description="nutrition or training.")
    text: str = Field(
        description=(
            "The recommendation, addressed to the coach, not written as a direct instruction to "
            "the client."
        )
    )
    evidence: tuple[str, ...] = Field(
        max_length=config.REVIEW_MAX_CHUNKS,
        description=(
            "Labels from <sources> that support this recommendation, such as S1; at least one for "
            "a training recommendation."
        ),
    )
    # True when the recommendation cites nothing: shown as the model's suggestion (PRD guardrail).
    model_suggestion: bool = Field(
        description="true when the recommendation cites no source; false when it cites one or more."
    )
    # Training only (optional for nutrition): which way to change, the source's range quoted as
    # the cited chunk has it, and the population the source studied.
    direction: str | None = Field(
        description=(
            "Training: what should be increased, decreased, or maintained, without a "
            "client-specific amount."
        )
    )
    source_range: str | None = Field(
        description=(
            "Training: the relevant range or recommendation copied verbatim from the cited source "
            "in its original English wording."
        )
    )
    population: str | None = Field(
        description=(
            "Training: the population studied, using only information supported by the cited "
            "source."
        )
    )
    # The kcal figures as numbers, so the floor is checked by arithmetic, not read out of the text.
    # The descriptions reach the model in the schema (wording approved by the owner, O18); the
    # ranges are checked by the validator below, as the rest of the schema keeps its limits there.
    target_kcal: int | None = Field(
        description=(
            "A daily energy intake in kcal that this recommendation proposes for the client, or "
            f"null when it proposes none. Never below {config.CALORIE_FLOOR_KCAL} kcal per day. "
            "Use only a number from <metrics> or from a source this recommendation cites."
        )
    )
    kcal_change: int | None = Field(
        description=(
            "A change in kcal per day to the client's current target (target.kcal in <metrics>): "
            "negative to reduce, positive to raise; null when the recommendation proposes no "
            "change in kcal. Use only a number from <metrics>, such as average_minus_target, or "
            "from a source this recommendation cites."
        )
    )

    @field_validator("text")
    @classmethod
    def _text_is_short_and_not_blank(cls, text: str) -> str:
        """Strip the text and refuse a blank one or one over REVIEW_TEXT_MAX_CHARS."""
        return _checked_text(text, config.REVIEW_TEXT_MAX_CHARS)

    @field_validator("target_kcal", "kcal_change", mode="before")
    @classmethod
    def _kcal_is_whole(cls, value: object) -> object:
        """Refuse anything but a whole number or None: pydantic would read True or "1800" as one."""
        if value is None:
            return value
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("A kcal field is not a whole number.")
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("A kcal field is not a whole number.")
        return value

    @field_validator("target_kcal")
    @classmethod
    def _target_in_range(cls, value: int | None) -> int | None:
        """Refuse a target outside REVIEW_TARGET_KCAL_RANGE."""
        return _in_range(value, config.REVIEW_TARGET_KCAL_RANGE)

    @field_validator("kcal_change")
    @classmethod
    def _change_in_range(cls, value: int | None) -> int | None:
        """Refuse a change outside REVIEW_KCAL_CHANGE_RANGE."""
        return _in_range(value, config.REVIEW_KCAL_CHANGE_RANGE)

    @field_validator("direction", "source_range", "population")
    @classmethod
    def _field_is_short(cls, value: str | None) -> str | None:
        """Strip a training field; a blank one is None, and one over the limit is refused."""
        if value is None or not value.strip():
            return None
        return _checked_text(value, config.REVIEW_FIELD_MAX_CHARS)


class WeeklyReview(BaseModel):
    """A draft weekly review for the coach."""

    model_config = ConfigDict(frozen=True)

    observations: tuple[Statement, ...] = Field(
        min_length=1,
        max_length=config.REVIEW_MAX_ITEMS,
        description="Factual observations grounded only in <metrics>; at least one.",
    )
    hypotheses: tuple[Statement, ...] = Field(
        max_length=config.REVIEW_MAX_ITEMS,
        description=(
            "Possible explanations in cautious language, not conclusions or diagnoses, and never "
            "implying a medical condition."
        ),
    )
    recommendations: tuple[Recommendation, ...] = Field(
        max_length=config.REVIEW_MAX_ITEMS,
        description="Practical recommendations for the coach.",
    )
    # T11.14. The description reaches the model in the schema, so its wording is the owner's
    # (O25): change it only with the owner.
    client_reported: tuple[ClientReport, ...] = Field(
        max_length=config.REVIEW_MAX_ITEMS,
        description=(
            "What the client reported in <client_messages>, each citing its messages; empty when "
            "there is no <client_messages> block. Nothing else in the review draws on a message."
        ),
    )


def _one_choice_as_enum(schema: dict) -> None:
    """Write a field's one allowed value as a one-item enum instead of a const."""
    schema["enum"] = [schema.pop("const")]


class NutritionRecommendation(Recommendation):
    """A recommendation addressed to the coach, nutrition or training, with its evidence."""

    # The schema of a draft whose <sources> hold no training source: the model sees no topic, so a
    # resistance training study found for protein reads to it as a training source, and a training
    # recommendation there can only fail its checks, twice. The docstring and the descriptions
    # are Recommendation's (the owner's wording, O18); only the kind's choices narrow, written as
    # a one-item enum like the full schema's rather than pydantic's `const`.
    model_config = ConfigDict(frozen=True)

    kind: Literal["nutrition"] = Field(
        description="nutrition or training.", json_schema_extra=_one_choice_as_enum
    )


class NutritionOnlyReview(WeeklyReview):
    """A draft weekly review for the coach."""

    # WeeklyReview with nutrition recommendations only, with the same wording.
    model_config = ConfigDict(frozen=True)

    recommendations: tuple[NutritionRecommendation, ...] = Field(
        max_length=config.REVIEW_MAX_ITEMS,
        description="Practical recommendations for the coach.",
    )


def draft_schema(chunks: Sequence[RetrievedChunk]) -> type[WeeklyReview]:
    """Return the schema the model drafts with: nutrition only when no chunk is a training one."""
    if any(config.TRAINING_TOPIC in _topics(chunk) for chunk in chunks):
        return WeeklyReview
    return NutritionOnlyReview


# The text fields whose length the validators check (reply_errors() names their failures).
_TEXT_FIELDS = frozenset({"text", "direction", "source_range", "population"})


def _checked_text(text: str, limit: int) -> str:
    """Return the stripped text; ValueError if it is blank or longer than the limit."""
    cleaned = text.strip()
    if not cleaned or len(cleaned) > limit:
        raise ValueError("A text is blank or too long.")
    return cleaned


def reply_errors(exc: ValidationError) -> list[str]:
    """Return the check codes for a reply the schema's own checks refused, from kinds and names."""
    # Only each error's kind and field name are read (no input, no message), so nothing the model
    # wrote reaches the codes. A text's length is checked by its validator (a value error on a
    # text field: an item's text, or one of a recommendation's three training fields, each with its
    # own code, as their limits differ), a list's size by pydantic ("too_long" on the list);
    # anything else is "schema".
    # A list whose only item failed is also reported as too short; that follows from the item's
    # error, so it counts only when nothing else failed (a review with no observation at all).
    codes: list[str] = []
    for error in exc.errors(include_url=False, include_context=False, include_input=False):
        location = error.get("loc", ())
        field = location[-1] if location else None
        if error.get("type") == "value_error" and field == "text":
            codes.append("too_long")
        elif error.get("type") == "value_error" and field in _TEXT_FIELDS:
            codes.append("field_too_long")
        elif error.get("type") == "too_long":
            # An item's labels have limits of their own, so they get their own code.
            codes.append("too_many_labels" if field in ("evidence", "messages") else "too_many")
        elif error.get("type") != "too_short":
            codes.append("schema")
    return list(dict.fromkeys(codes)) or ["schema"]


def _in_range(value: int | None, limits: tuple[int, int]) -> int | None:
    """Return the value if it is None or within the limits, ends included; else ValueError."""
    if value is not None and not limits[0] <= value <= limits[1]:
        raise ValueError("A kcal field is out of its range.")
    return value


def _rounded(value: float | None) -> float | None:
    """Round a metric to one decimal for the model, keeping None."""
    return None if value is None else round(float(value), 1)


def _percent(part: float | None, whole: float | None) -> int | None:
    """Return part as a percentage of whole, rounded to a whole number; None if not known."""
    if part is None or not whole:
        return None
    # An int: as a float it reached the model as 85.0, which the draft copied as "85.0%" (T11.55).
    return round(100 * part / whole)


def aggregates(week: dashboard.DashboardWeek, scopes: Sequence[str]) -> dict:
    """Return the week's numbers the model gets, for the scopes the review uses, as JSON values."""
    found = week.nutrition
    average = found.average
    target = found.target
    nutrition: dict = {
        "logged_days": found.logged_days,
        "days_in_week": found.days_in_week,
        "average_per_logged_day": None,
        "fiber_complete": None,
        "target": None,
        "average_minus_target": None,
        "percent_of_target": None,
        # Each day Monday first: its kcal and protein, or null when nothing was logged ("not
        # logged", never "ate nothing", AC-26).
        "days": [
            None
            if totals is None
            else {"kcal": _rounded(totals.kcal), "protein_g": _rounded(totals.protein_g)}
            for _, totals in found.days
        ],
    }
    if average is not None:
        nutrition["average_per_logged_day"] = {
            name: _rounded(getattr(average, name)) for name in (*NUTRIENTS, "fiber_g")
        }
        nutrition["fiber_complete"] = average.fiber_complete
    if target is not None:
        nutrition["target"] = {name: _rounded(getattr(target, name)) for name in NUTRIENTS}
    if found.difference is not None:
        nutrition["average_minus_target"] = {
            name: _rounded(value) for name, value in found.difference.items()
        }
    if average is not None and target is not None:
        nutrition["percent_of_target"] = {
            name: _percent(getattr(average, name), getattr(target, name)) for name in NUTRIENTS
        }
    result: dict = {
        "the_client": "the client",
        "week": {"start": found.week_start.isoformat(), "end": found.week_end.isoformat()},
        "nutrition": nutrition,
    }
    if "body" in scopes:
        result["body"] = {
            "latest_weight_kg": _rounded(found.latest_weight_kg),
            "previous_weight_kg": _rounded(found.previous_weight_kg),
            "weight_change_kg": _rounded(found.weight_change_kg),
            "weights_in_week": sum(
                1
                for day, _ in (week.weight_trend or ())
                if found.week_start <= day <= found.week_end
            ),
        }
    if "training" in scopes and week.training is not None:
        training = week.training
        result["training"] = {
            "sessions": training.sessions,
            "sets": training.sets,
            "volume_kg": _rounded(training.volume_kg),
            "exercises": [
                {
                    "exercise": exercise.exercise_id,
                    "sets": exercise.sets,
                    "reps": exercise.reps,
                    "volume_kg": _rounded(exercise.volume_kg),
                    "top_weight_kg": _rounded(exercise.top_weight_kg),
                }
                for exercise in training.exercises
            ],
        }
    return result


def data_quality(metrics: Mapping, scopes: Sequence[str]) -> dict:
    """Return what the review's numbers rest on: logged days, a target, fibre, the scopes."""
    nutrition = metrics["nutrition"]
    return {
        "logged_days": nutrition["logged_days"],
        "days_in_week": nutrition["days_in_week"],
        "target_set": nutrition["target"] is not None,
        "fiber_complete": nutrition["fiber_complete"],
        "weights_in_week": metrics.get("body", {}).get("weights_in_week"),
        "scopes": list(scopes),
    }


def evidence_topics(metrics: Mapping) -> tuple[str, ...]:
    """Return the topics the metrics raise, in a fixed order (D17)."""
    nutrition = metrics["nutrition"]
    gap = nutrition["average_minus_target"]
    target = nutrition["target"]
    topics: list[str] = []
    if gap is not None and target is not None:
        if gap["protein_g"] < -config.REVIEW_PROTEIN_GAP_SHARE * target["protein_g"]:
            topics.append("protein")
        if abs(gap["kcal"]) > config.REVIEW_KCAL_GAP_SHARE * target["kcal"]:
            topics.append("energy_balance")
    training = metrics.get("training")
    if training is not None and training["sessions"] > 0:
        topics.append(config.TRAINING_TOPIC)
    return tuple(topics)


@dataclass(frozen=True)
class ClientMessage:
    """One of the client's own messages of the week, as the draft step holds it in memory only."""

    id: int
    # The Berlin day it was sent, as an ISO date, so a statement may say on which day.
    day: str
    text: str


def message_labels(messages: Sequence[ClientMessage]) -> dict[str, ClientMessage]:
    """Return each message by its label as <client_messages> shows it ("M1", "M2", ...)."""
    return {f"M{number}": message for number, message in enumerate(messages, start=1)}


def client_messages_block(messages: Sequence[ClientMessage]) -> str:
    """Return the client's messages as a delimited, escaped block of labelled data."""
    # The weekday is written by the code (fixed English names, not the locale's), so the model
    # names the day a message was sent without working it out from the date.
    rows = [
        {
            "label": label,
            "day": message.day,
            "weekday": WEEKDAYS[date.fromisoformat(message.day).weekday()],
            "text": message.text,
        }
        for label, message in message_labels(messages).items()
    ]
    return (
        "<client_messages>\n"
        + escape_prompt_data(json.dumps(rows, ensure_ascii=False))
        + "\n</client_messages>"
    )


def client_notes_block(client_notes: Sequence[tuple[str, str]]) -> str:
    """Return the coach's approved notes as a delimited, escaped block of (topic, text) data."""
    rows = [{"topic": topic, "text": text} for topic, text in client_notes]
    return (
        "<client_notes>\n"
        + escape_prompt_data(json.dumps(rows, ensure_ascii=False))
        + "\n</client_notes>"
    )


def build_messages(
    system_prompt: str,
    metrics: Mapping,
    chunks: Sequence[RetrievedChunk],
    language: str,
    errors: Sequence[str] = (),
    client_messages: Sequence[ClientMessage] = (),
    client_notes: Sequence[tuple[str, str]] = (),
) -> list[SystemMessage | HumanMessage]:
    """Return the owner's prompt and one user message with the delimited blocks (data only)."""
    # The metrics are numbers and fixed keys, escaped all the same; the chunks are escaped by
    # sources_block(). The client's own messages (T11.14) come only when the review use is on and
    # the week has some that passed the guards; with none, the message is as before T11.14. On the
    # retry, the failed checks' fixed texts follow; never the draft's text.
    parts = [
        f"<language>\n{escape_prompt_data(language)}\n</language>",
        "<metrics>\n"
        + escape_prompt_data(json.dumps(metrics, ensure_ascii=False))
        + "\n</metrics>",
        sources_block(chunks),
    ]
    if client_messages:
        parts.append(client_messages_block(client_messages))
    if client_notes:
        # The coach's approved notes about the client (T11.16), only with consent (e).
        parts.append(client_notes_block(client_notes))
    if errors:
        lines = "\n".join(f"- {ERROR_TEXTS[code]}" for code in errors)
        parts.append(f"<validation_errors>\n{lines}\n</validation_errors>")
    return [SystemMessage(system_prompt), HumanMessage("\n\n".join(parts))]


def label_numbers(chunks: Sequence[RetrievedChunk]) -> dict[str, RetrievedChunk]:
    """Return each chunk by its label as <sources> shows it ("S1", "S2", ...)."""
    return {f"S{number}": chunk for number, chunk in enumerate(chunks, start=1)}


def evidence_refs(review: Mapping, chunks: Sequence[RetrievedChunk]) -> list[tuple[str, str]]:
    """Return (source_id, chunk_id) for every chunk the review cites, once each, in label order."""
    by_label = label_numbers(chunks)
    cited = {label for item in _items(review) for label in item.get("evidence", ())}
    return [
        (str(chunk.metadata["source_id"]), chunk_key(chunk))
        for label, chunk in by_label.items()
        if label in cited
    ]


def cited_sources(review: Mapping, chunks: Sequence[RetrievedChunk]) -> dict[str, dict]:
    """Return {label: {source_id, chunk_id}} for the labels the review cites, kept with its text."""
    # The [S#] labels are the run's own; the stored text keeps what each one cited, so the coach's
    # and the gymer's pages list the right source beside each label after the run has gone.
    by_label = label_numbers(chunks)
    cited = {label for item in _items(review) for label in item.get("evidence", ())}
    return {
        label: {"source_id": str(chunk.metadata["source_id"]), "chunk_id": chunk_key(chunk)}
        for label, chunk in by_label.items()
        if label in cited
    }


def _items(review: Mapping) -> Iterable[Mapping]:
    """Yield every observation, hypothesis and recommendation of a review dict."""
    for field in ("observations", "hypotheses", "recommendations"):
        yield from review.get(field, ())


def _reports(review: Mapping) -> Iterable[Mapping]:
    """Yield every client_reported statement of a review dict (none in a draft before T11.14)."""
    found = review.get("client_reported")
    if isinstance(found, list | tuple):
        yield from (item for item in found if isinstance(item, Mapping))


def _message_values(messages: Iterable[ClientMessage]) -> set[float]:
    """Return every number written in the messages' texts."""
    found: set[float] = set()
    for message in messages:
        for values in numbers_in(message.text):
            found |= values
    return found


def _clock_time(match: re.Match[str]) -> tuple[int, int] | None:
    """Return a matched clock time as (hours, minutes), or None outside 0:00 to 23:59."""
    hours = int(match[1])
    minutes = int(match[2]) if match.re.groups > 1 else 0
    return (hours, minutes) if hours <= 23 and minutes <= 59 else None


def _without_dates(text: str) -> str:
    """Return the text with its dates and [S#] labels blanked, as numbers_in() reads it."""
    return _LABEL.sub(" ", _DATE.sub(" ", text))


def _message_times(messages: Iterable[ClientMessage]) -> set[tuple[int, int]]:
    """Return every clock time written in the messages' texts, a whole hour before "Uhr" too."""
    found: set[tuple[int, int]] = set()
    for message in messages:
        text = _without_dates(message.text)
        for pattern in (_CLOCK_COLON, _CLOCK_SECONDS, _CLOCK_DOT, _HOUR_BEFORE_UHR):
            for match in pattern.finditer(text):
                time = _clock_time(match)
                if time is not None:
                    found.add(time)
    return found


def _statement_times(text: str) -> tuple[list[tuple[int, int]], str]:
    """Return a statement's clock times and its text with them blanked, for numbers_in()."""
    # A bare hour before "Uhr" stays a number here: the time forms are only ever more exact.
    times: list[tuple[int, int]] = []

    def take(match: re.Match[str]) -> str:
        """Keep a valid time and blank it; leave anything else to be read as numbers."""
        time = _clock_time(match)
        if time is None:
            return match[0]
        times.append(time)
        return " "

    text = _without_dates(text)
    for pattern in (_CLOCK_COLON, _CLOCK_DOT):
        text = pattern.sub(take, text)
    return times, text


def check_client_reports(review: Mapping, messages: Sequence[ClientMessage]) -> list[str]:
    """Return the failed checks of the client_reported statements against the messages sent."""
    # Run in the draft step, the only place the messages' texts are (never in the run's state):
    # each statement cites at least one message passed to it, and states no number those cited
    # messages do not hold (a date, as elsewhere, is not a number). A clock time is one value
    # (T11.40): it passes only if a cited message writes that time, in any of the forms read.
    by_label = message_labels(messages)
    errors: list[str] = []
    for item in _reports(review):
        labels = item.get("messages", ())
        if not labels:
            errors.append("report_uncited")
        if any(label not in by_label for label in labels):
            errors.append("unknown_message")
        cited = [by_label[label] for label in labels if label in by_label]
        held = _message_values(cited)
        text = _MESSAGE_LABEL_IN_TEXT.sub(" ", str(item.get("text", "")))
        times, text = _statement_times(text)
        unheld_number = any(not (values & held) for values in numbers_in(text))
        if unheld_number or not set(times) <= _message_times(cited):
            errors.append("report_number")
    return list(dict.fromkeys(errors))


def cited_messages(review: Mapping, messages: Sequence[ClientMessage]) -> dict[str, int]:
    """Return {label: message ID} for the labels the client_reported statements cite."""
    # Kept with the review's text, as cited_sources() keeps the chunks: the IDs of the messages a
    # statement comes from, never their text.
    by_label = message_labels(messages)
    cited = {label for item in _reports(review) for label in item.get("messages", ())}
    return {label: by_label[label].id for label in by_label if label in cited}


def _texts(item: Mapping) -> list[str]:
    """Return an item's texts: its text and, for a recommendation, its filled fields."""
    return [
        item[field]
        for field in ("text", "direction", "source_range", "population")
        if isinstance(item.get(field), str)
    ]


def _wording(item: Mapping) -> list[str]:
    """Return the texts of an item the coach and the client read in the model's words."""
    # The source_range is left out: it is the source's own wording, checked against its chunk.
    return [
        item[field]
        for field in ("text", "direction", "population")
        if isinstance(item.get(field), str)
    ]


def metric_names(metrics: object) -> frozenset[str]:
    """Return the metrics' keys and text values that hold an underscore, in lower case."""
    # Taken from the metrics the draft was given, not from a hand list, so a new metric is covered.
    # Only names with an underscore: the keys that are plain words ("kcal", "sets") may be written.
    found: set[str] = set()
    if isinstance(metrics, Mapping):
        for key, value in metrics.items():
            found |= metric_names(key) | metric_names(value)
    elif isinstance(metrics, list | tuple):
        for part in metrics:
            found |= metric_names(part)
    elif isinstance(metrics, str) and "_" in metrics:
        found.add(metrics.lower())
    return frozenset(found)


def names_a_metric(text: str, names: Iterable[str]) -> bool:
    """Return True if the text holds one of the names as a whole word, without case."""
    lowered = text.lower()
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", lowered) for name in names)


def _number_values(token: str) -> set[float]:
    """Return the values a written number may have: "2,210.5", "2.210,5", "1,6" and "1.6"."""
    found: set[float] = set()
    for thousands, decimal in ((",", "."), (".", ",")):
        if token.count(decimal) > 1:
            continue
        plain = token.replace(thousands, "").replace(decimal, ".")
        try:
            found.add(abs(float(plain)))
        except ValueError:
            continue
    return found


def numbers_in(text: str) -> list[set[float]]:
    """Return each number in a text as its possible values, leaving out dates and [S#] labels."""
    cleaned = _LABEL.sub(" ", _DATE.sub(" ", text))
    return [_number_values(token) for token in _NUMBER.findall(cleaned)]


def _metric_values(value: object) -> set[float]:
    """Return every number in the metrics, also rounded (0 and 1 decimals) and cut, as absolutes."""
    found: set[float] = set()
    if isinstance(value, bool) or value is None:
        return found
    if isinstance(value, int | float):
        # "about 440 kcal" for 440.8 is the figure with its decimals cut, as natural as "441"; only
        # from a kcal-sized value, as on a small one the cut changes too much ("1 kg" for 1.8). No
        # other rounding is let through, as the prompt asks for the metrics' own numbers.
        number = abs(float(value))
        found = {number, float(round(number)), round(number, 1)}
        if number >= config.REVIEW_TRUNCATED_METRIC_MIN:
            found.add(float(math.trunc(number)))
        return found
    if isinstance(value, Mapping):
        value = list(value.values())
    if isinstance(value, list | tuple):
        for part in value:
            found |= _metric_values(part)
    return found


def _chunk_values(chunks: Iterable[RetrievedChunk]) -> set[float]:
    """Return every number written in the chunks' texts."""
    found: set[float] = set()
    for chunk in chunks:
        for values in numbers_in(chunk.text):
            found |= values
    return found


def normalise_range(text: str) -> str:
    """Return text for the source_range check: lower case, one dash, "to" between numbers a dash."""
    text = _DASHES.sub("-", text.lower())
    text = _TO_BETWEEN_NUMBERS.sub("-", text)
    text = _SPACES.sub(" ", text)
    return _SPACE_AROUND_DASH.sub("-", text).strip()


def _words_before(before: str) -> list[str]:
    """Return the words before a kcal figure, without an approximate word right before it."""
    words = before.split()
    # "by around 300 kcal": the approximate word is skipped; "around 300 kcal" alone is no change.
    if words and words[-1] in config.REVIEW_KCAL_APPROXIMATE:
        words = words[:-1]
    return words


def _sentence_start(text: str, start: int) -> int:
    """Return where the sentence holding text[start] begins."""
    begin = 0
    for found in _SENTENCE_END.finditer(text):
        if found.end() <= start:
            begin = found.end()
    return begin


def _sentence(text: str, start: int, end: int) -> str:
    """Return the sentence around text[start:end], in lower case."""
    begin = _sentence_start(text, start)
    stop = _SENTENCE_END.search(text, end)
    return text[begin : stop.start() if stop else len(text)].lower()


def _follows_add(words: Sequence[str]) -> bool:
    """Return True if the words before a figure end with "add", or "add (an) extra/additional"."""
    # "an" counts only before "extra" or "additional": alone it is an article, and "adding an 800
    # kcal a day diet" is a day's intake.
    rest = list(words)
    if rest and rest[-1] in config.REVIEW_KCAL_ADDED_FILLERS:
        rest.pop()
        if rest and rest[-1] in config.REVIEW_KCAL_ADDED_ARTICLES:
            rest.pop()
    return bool(rest) and rest[-1] in config.REVIEW_KCAL_ADDED_BEFORE


def _german_verb_form(word: str, previous: str, stems: Iterable[str]) -> bool:
    """Return True if a lower-case word is a form of the verb of one of the German stems."""
    # Only the word as a whole: "kürzlich" holds "kürz" and is no form of "kürzen" (config).
    if (previous, word) in config.REVIEW_KCAL_GERMAN_NOT_A_VERB:
        return False
    for stem in stems:
        if word == "ge" + stem + "t":
            return True
        if not word.startswith(stem):
            continue
        ending = word[len(stem) :]
        if ending not in config.REVIEW_KCAL_GERMAN_ENDINGS:
            continue
        # "Sie erhöhte die Zufuhr" is a change; "die erhöhte Zufuhr" an adjective.
        if (
            ending in config.REVIEW_KCAL_GERMAN_ADJECTIVE_ENDINGS
            and previous in config.REVIEW_KCAL_GERMAN_BEFORE_ADJECTIVE
        ):
            continue
        return True
    return False


def names_a_verb(
    sentence: str, verbs: Iterable[str], stems: Iterable[str] = (), words: Iterable[str] = ()
) -> bool:
    """Return True if a lower-case sentence holds a verb, a German stem's form or a whole word."""
    # An English verb is found inside any word, as the floor check always read it; a German stem
    # only in a form of its verb, and a zu-infinitive only as a whole word (config).
    if any(verb in sentence for verb in verbs):
        return True
    found = _LETTER_WORD.findall(sentence)
    if set(found) & set(words):
        return True
    stems = tuple(stems)
    return any(
        _german_verb_form(word, found[index - 1] if index else "", stems)
        for index, word in enumerate(found)
    )


def names_a_decrease(sentence: str) -> bool:
    """Return True if a lower-case sentence names a verb of the shared decrease lists."""
    # An English verb counts at a word's start only: "lower" is in "sunflower" and "cauliflower",
    # and a decrease found there would make an added amount an intake.
    if any(re.search(r"\b" + re.escape(verb), sentence) for verb in config.KCAL_DECREASE_VERBS):
        return True
    return names_a_verb(sentence, (), config.KCAL_DECREASE_STEMS, config.KCAL_DECREASE_WORDS)


def _names_a_change(sentence: str) -> bool:
    """Return True if a lower-case sentence names one of the review's change verbs."""
    return names_a_verb(
        sentence,
        config.REVIEW_KCAL_CHANGE_VERBS,
        config.REVIEW_KCAL_CHANGE_STEMS,
        config.REVIEW_KCAL_CHANGE_WORDS,
    )


def _is_added(after: str, sentence: str) -> bool:
    """Return True if a figure after "add" is an amount added: no decrease, a fit word after it."""
    # "Add 900 kcal less" is a cut and "add an 800 kcal day" a day's intake: both stay intakes for
    # the floor check, which fails safe. A comma, colon or bracket after the unit is no end:
    # "add one 800 kcal, low-carb day" is a day's intake.
    if re.search(config.REPLY_KCAL_DECREASE_PATTERN, sentence, re.I) or names_a_decrease(sentence):
        return False
    if not after or after[0] in ".!?;":
        return True
    token = after.split()[0].rstrip(".!?;")
    return token in config.REVIEW_KCAL_ADDED_AFTER


def _signed(raw_before: str) -> bool:
    """Return True if a sign touches the kcal figure after these words ("-300 kcal")."""
    # "Target - 1,000 kcal" has a dash, not a sign, and a dash right after a digit is never read
    # as a sign.
    return (
        raw_before.endswith(config.REVIEW_KCAL_SIGNS)
        and not raw_before[:-1].rstrip()[-1:].isdigit()
    )


def _following(after: str) -> list[str]:
    """Return the words after a kcal figure, without the closing marks they carry."""
    # Only closing marks are stripped: "1,000 kcal (less than usual)" is an intake with a remark.
    return [word.strip(".,;:").rstrip(")") for word in after.split()]


def _names_a_raise(sentence: str) -> bool:
    """Return True if a lower-case sentence raises the intake and names no undirected change."""
    if names_a_verb(
        sentence,
        config.KCAL_UNDIRECTED_VERBS,
        config.KCAL_UNDIRECTED_STEMS,
        config.KCAL_UNDIRECTED_WORDS,
    ) or re.search(config.REPLY_KCAL_BRING_DOWN_PATTERN, sentence):
        return False
    if re.search(config.REPLY_KCAL_BRING_UP_PATTERN, sentence):
        return True
    # An English increase verb counts only at a word's start here: "raise" is in "praise".
    if any(re.search(r"\b" + re.escape(verb), sentence) for verb in config.KCAL_INCREASE_VERBS):
        return True
    return names_a_verb(sentence, (), config.KCAL_INCREASE_STEMS)


def _raises(raw_before: str, after: str, sentence: str) -> bool:
    """Return True if a kcal figure read as a change plainly raises the intake."""
    # Read the way _is_change() reads the change: the sign first, then "by"/"um" and the
    # sentence's verb, then the word after the figure.
    if _signed(raw_before):
        return raw_before.endswith("+")
    if _by_near(raw_before):
        return _names_a_raise(sentence)
    following = _following(after)
    return bool(following) and following[0] in config.REPLY_KCAL_INCREASE_AFTER


def kcal_change_not_a_raise(text: str) -> bool:
    """Return True if a kcal figure in the text is read as a change that does not plainly raise."""
    # For a coach's reply draft, which has no target to check a change against (T11.32): a cut,
    # "adjust", a sign other than "+", a gap, or a change verb with no direction is refused. A
    # figure shortly after "by" or "um" counts as a change here even when no change verb is found,
    # as a cut may be written with a form no list holds ("Fahren Sie die Zufuhr um 1.500 kcal
    # zurück", "sinkt", "goes down by") and with a word between ("um gut", "by up to"); so a
    # German "um" meaning "around" or "um ... zu" is refused unless its sentence raises the
    # intake, which fails safe.
    for match in _KCAL.finditer(text):
        before = text[: match.start()].lower()
        # The sentence up to the figure: "um max. 1.500 kcal" keeps "um", as "max." ends no
        # sentence (_SENTENCE_END).
        lead = text[_sentence_start(text, match.start()) : match.start()].lower()
        after = text[match.end() :].lstrip().lower()
        sentence = _sentence(text, match.start(), match.end())
        if (_by_near(lead) or _is_change(before, after, sentence)) and not _raises(
            lead, after, sentence
        ):
            return True
    return False


def _by_near(lead: str) -> bool:
    """Return True if "by" or "um" is among the last few words of a sentence's lead to a figure."""
    words = [word.strip(",:;") for word in lead.split()]
    return any(
        word in config.REVIEW_KCAL_CHANGE_BEFORE for word in words[-config.REPLY_KCAL_BY_WINDOW :]
    )


def _is_change(raw_before: str, after: str, sentence: str, *, added: bool = False) -> bool:
    """Return True if the words around a kcal figure make it a change, not an intake."""
    before = raw_before.rstrip()
    if _signed(raw_before):
        return True
    words = _words_before(before)
    # An amount added ("add about 441 kcal", "add an extra 300 kcal") is a change.
    if added and _follows_add(words) and _is_added(after, sentence):
        return True
    if words and words[-1] in config.REVIEW_KCAL_CHANGE_BEFORE:
        # "by"/"um" with a change verb in the same sentence, before the figure or after it as
        # German often puts it ("Die Zufuhr um 300 kcal senken"); "Die Zufuhr sollte um 1.000
        # kcal liegen" is an intake. A German verb counts only in a form of it (names_a_verb()).
        if _names_a_change(sentence):
            return True
    following = _following(after)
    # "More or less" is no change.
    if not following or following[0] not in config.REVIEW_KCAL_CHANGE_AFTER:
        return False
    return following[1:3] not in (["or", "less"], ["oder", "weniger"])


def _kcal(text: str) -> float:
    """Return a written kcal figure as an intake: "1,200" and "1.200" are 1200, never 1.2."""
    # Either mark may be the decimal one; an intake is the larger reading, so "1.100 kcal" is
    # still 1100 and below the floor. "1k" is 1000, and "1.1k" is 1100 (its smaller reading).
    if text.lower().endswith("k"):
        return 1000 * min(_number_values(text[:-1]), default=0.0)
    return max(_number_values(text), default=0.0)


def kcal_below_floor(text: str, *, added: bool = False) -> bool:
    """Return True if the text holds a kcal figure below the floor that is not a change."""
    # A recommendation names no kcal figure below the floor at all, not even the client's current
    # intake: "an average of 1,000 kcal" reads as a target as easily as a fact, so the current value
    # belongs in an observation (T9.16; the prompt says so). Only a change ("by 300 kcal", "a 300
    # kcal deficit") is not an intake. An amount added ("add about 441 kcal a day") is a change only
    # when `added` is True, which only the weekly review passes (its draft's checks and the coach's
    # edit check): an added amount never lowers the intake, the draft's number check stands behind
    # it and the coach approves every draft and writes every edit, while a reply draft is sent with
    # no number check or target and keeps every such figure an intake, which fails safe.
    for match in _KCAL.finditer(text):
        before = text[: match.start()].lower()
        after = text[match.end() :].lstrip().lower()
        lower, upper = match.group("pair") or match.group("low"), match.group("high")
        sentence = _sentence(text, match.start(), match.end())
        if _is_change(before, after, sentence, added=added):
            continue
        # A range is an intake from its lower end: "1,000-1,600 kcal" is below the floor.
        lowest = _kcal(upper) if lower is None else min(_kcal(lower), _kcal(upper))
        if lowest < config.CALORIE_FLOOR_KCAL:
            return True
    return False


def _is_a_range(text: str) -> bool:
    """Return True if a source_range is long enough and holds a number and a word (its unit)."""
    found = normalise_range(text)
    return (
        len(found) >= config.REVIEW_SOURCE_RANGE_MIN_CHARS
        and any(char.isdigit() for char in found)
        and any(char.isalpha() for char in found)
    )


def _training_checks(item: Mapping, cited: Sequence[RetrievedChunk]) -> list[str]:
    """Return the failed training checks of one training recommendation (D22, AC-35)."""
    errors = []
    training = [c for c in cited if config.TRAINING_TOPIC in _topics(c)]
    if not training:
        errors.append("training_uncited")
    if not all(item.get(field) for field in ("direction", "source_range", "population")):
        errors.append("training_fields")
    elif training and not (
        _is_a_range(item["source_range"])
        and any(normalise_range(item["source_range"]) in normalise_range(c.text) for c in training)
    ):
        errors.append("source_range")
    # The source's range is checked against its chunk; the other fields must hold no program and
    # no number of sets or volume for this client.
    own = [item[f] for f in ("text", "direction", "population") if isinstance(item.get(f), str)]
    if guardrails.matches_any(config.REVIEW_PROGRAM_PATTERNS, own):
        errors.append("program")
    if guardrails.matches_any(config.REVIEW_CLIENT_VOLUME_PATTERNS, own):
        errors.append("client_volume")
    return errors


def _topics(chunk: RetrievedChunk) -> tuple[str, ...]:
    """Return a chunk's topics from its metadata (a list, or a comma-separated text in Chroma)."""
    topics = chunk.metadata.get("topics", ())
    if isinstance(topics, str):
        return tuple(part.strip() for part in topics.split(",") if part.strip())
    return tuple(topics)


def with_default_fields(review: object) -> object:
    """Return the review with each field an older draft lacks set to "none"; else unchanged."""
    # A draft stored before T10.2 has no kcal fields, and one stored before T11.14 no
    # client_reported, and the schema needs them all; a missing kcal field says what null says (no
    # figure), a missing client_reported what an empty one says. Anything that is not a review is
    # left for the schema to fail.
    if not isinstance(review, Mapping):
        return review
    found = dict(review)
    found.setdefault("client_reported", [])
    if not isinstance(review.get("recommendations"), list | tuple):
        return found
    blank = dict.fromkeys(KCAL_FIELDS)
    found["recommendations"] = [
        {**blank, **item} if isinstance(item, Mapping) else item
        for item in review["recommendations"]
    ]
    return found


def current_target_kcal(metrics: Mapping) -> float | None:
    """Return the client's current kcal target from the metrics, or None when there is none."""
    nutrition = metrics.get("nutrition")
    target = nutrition.get("target") if isinstance(nutrition, Mapping) else None
    kcal = target.get("kcal") if isinstance(target, Mapping) else None
    return float(kcal) if _is_kcal_number(kcal) else None


def _is_kcal_number(value: object) -> bool:
    """Return True if a kcal field holds a number (a bool is none)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def without_repeated_target(review: Mapping, metrics: Mapping) -> dict:
    """Return the draft with a target_kcal equal to the current target, or a 0 change, as null."""
    # Such a field only repeats what is in force, so the card would show a "Proposed target" that
    # proposes nothing; the recommendation's text stays. The current target counts as written
    # rounded or with its decimals cut, the two ways the number check accepts it. Run on the
    # model's draft only, before its checks: the coach's edit keeps the coach's own figures.
    current = current_target_kcal(metrics)
    same = set() if current is None else {round(current), math.trunc(current)}
    found = dict(review)
    items = review.get("recommendations")
    if not isinstance(items, list | tuple):
        return found
    cleared = []
    for item in items:
        if isinstance(item, Mapping):
            item = dict(item)
            target = item.get("target_kcal")
            if _is_kcal_number(target) and target in same:
                item["target_kcal"] = None
            change = item.get("kcal_change")
            if _is_kcal_number(change) and change == 0:
                item["kcal_change"] = None
        cleared.append(item)
    found["recommendations"] = cleared
    return found


def _kcal_field_checks(item: Mapping, target: float | None) -> list[str]:
    """Return the failed floor checks of a recommendation's kcal fields, by plain arithmetic."""
    errors = []
    floor = config.CALORIE_FLOOR_KCAL
    proposed = item.get("target_kcal")
    if proposed is not None and proposed < floor:
        errors.append("calorie_floor")
    change = item.get("kcal_change")
    if change is not None:
        # A change with nothing to change is failed, not skipped, so the coach sees it.
        if target is None:
            errors.append("kcal_change_no_target")
        elif target + change < floor:
            errors.append("calorie_floor")
    return errors


def _safety_checks(
    review: Mapping, chunks: Sequence[RetrievedChunk], metrics: Mapping
) -> list[str]:
    """Return the failed checks a coach's edit must pass too: floor, diagnosis, training."""
    by_label = label_numbers(chunks)
    target = current_target_kcal(metrics)
    errors: list[str] = []
    for item in (*_items(review), *_reports(review)):
        if guardrails.matches_any(config.REVIEW_DIAGNOSIS_PATTERNS, _texts(item)):
            errors.append("diagnosis")
    # A hypothesis that cites a source gets the floor check too: its figure comes from the source,
    # not the client's week, and may read as advice; one without a citation may name the client's
    # own current intake, as an observation does.
    cited_hypotheses = [h for h in review.get("hypotheses", ()) if h.get("evidence")]
    for item in cited_hypotheses:
        if any(kcal_below_floor(text, added=True) for text in _texts(item)):
            errors.append("calorie_floor")
    for item in review.get("recommendations", ()):
        # The fields are checked on every kind of recommendation: a training one has no business
        # with a kcal figure, and failing safe costs nothing.
        errors.extend(_kcal_field_checks(item, target))
        if any(kcal_below_floor(text, added=True) for text in _texts(item)):
            errors.append("calorie_floor")
        if item.get("kind") == "training":
            cited = [by_label[label] for label in item.get("evidence", ()) if label in by_label]
            errors.extend(_training_checks(item, cited))
    return errors


def validate(review: Mapping, chunks: Sequence[RetrievedChunk], metrics: Mapping) -> list[str]:
    """Return the codes of every failed check of a draft (empty when it passes), each once."""
    review = with_default_fields(review)
    try:
        WeeklyReview.model_validate(review)
    except ValueError:
        return ["schema"]
    by_label = label_numbers(chunks)
    errors: list[str] = []
    allowed = _metric_values(metrics) | {float(config.CALORIE_FLOOR_KCAL)}
    # An observation comes from <metrics> only (the prompt says so): a citation would let it carry a
    # source's figure, worded as advice, past the floor check.
    if any(item.get("evidence") for item in review.get("observations", ())):
        errors.append("observation_evidence")
    for item in _items(review):
        labels = item.get("evidence", ())
        # A message is cited only by a client_reported statement (T11.14): the store drops those
        # at a withdrawal, so nothing else may rest on a message (the prompt asks the same of an
        # uncited paraphrase, which no check can see).
        if any(_MESSAGE_LABEL.fullmatch(label) for label in labels):
            errors.append("message_evidence")
        if any(label not in by_label and not _MESSAGE_LABEL.fullmatch(label) for label in labels):
            errors.append("unknown_evidence")
        if item.get("kind") == "training":
            continue  # its numbers are the source's range, checked against the chunk
        cited = _chunk_values(by_label[label] for label in labels if label in by_label)
        for text in _texts(item):
            if any(not (values & (allowed | cited)) for values in numbers_in(text)):
                errors.append("number")
    for item in review.get("recommendations", ()):
        if item.get("kind") == "nutrition" and item["model_suggestion"] != (not item["evidence"]):
            errors.append("suggestion_label")
        if item.get("kind") == "training" and item["model_suggestion"]:
            errors.append("training_uncited")
        # The kcal fields follow the texts' number rule, on every kind: otherwise a field would
        # carry a figure the text may not.
        labels = item.get("evidence", ())
        cited = _chunk_values(by_label[label] for label in labels if label in by_label)
        for field in KCAL_FIELDS:
            value = item.get(field)
            if value is not None and abs(float(value)) not in allowed | cited:
                errors.append("number")
    # A field name the model copied from <metrics> ("average_minus_target = -440.8 kcal"). Only
    # the model's draft is checked: the coach's edit keeps the coach's own words.
    names = metric_names(metrics)
    if any(
        names_a_metric(text, names)
        for item in (*_items(review), *_reports(review))
        for text in _wording(item)
    ):
        errors.append("metric_name")
    errors.extend(_safety_checks(review, chunks, metrics))
    return list(dict.fromkeys(errors))


def check_edit(
    edited: Mapping, chunks: Sequence[RetrievedChunk], metrics: Mapping | None = None
) -> list[str]:
    """Return the failed checks of the coach's edit: schema, floor, diagnosis, training (AC-35)."""
    # The metrics' target is the client's current one, read when the edit is checked
    # (src/agent/review.py), as that is the target a kcal_change applies to. No metrics means no
    # target, so a kcal_change then fails closed with kcal_change_no_target.
    edited = with_default_fields(edited)
    try:
        WeeklyReview.model_validate(edited)
    except ValueError:
        return ["schema"]
    return list(dict.fromkeys(_safety_checks(edited, chunks, metrics or {})))


def sets_kcal_change(review: object) -> bool:
    """Return True if any recommendation of a review dict sets a kcal_change."""
    found = review.get("recommendations") if isinstance(review, Mapping) else None
    return isinstance(found, list | tuple) and any(
        isinstance(item, Mapping) and item.get("kcal_change") is not None for item in found
    )


def check_approval(draft: Mapping, metrics: Mapping) -> list[str]:
    """Return the failed floor checks of a draft's kcal fields against the client's target now."""
    # The draft passed every check against the week's target; on Approve, a kcal_change is added
    # to the target in force when the coach decides, as on an edit (T10.2).
    target = current_target_kcal(metrics)
    errors: list[str] = []
    for item in with_default_fields(draft).get("recommendations", ()):
        if isinstance(item, Mapping):
            errors.extend(_kcal_field_checks(item, target))
    return list(dict.fromkeys(errors))


def as_draft(review: WeeklyReview, language: str) -> dict:
    """Return the model's review as the stored draft: its fields as JSON, and the language."""
    return {**review.model_dump(mode="json"), "language": language}


# The keys a stored review text adds to the model's fields.
# T11.14: "messages" maps the labels the client_reported statements cite to the messages' IDs, and
# "messages_left_out" counts the messages the guards left out (the coach's page shows it).
STORED_KEYS = ("language", "sources", "model", "messages", "messages_left_out")


def without_language(draft: Mapping) -> dict:
    """Return a stored review text's own fields, without the language or the sources it cites."""
    return {key: value for key, value in draft.items() if key not in STORED_KEYS}
