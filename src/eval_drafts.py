"""The draft entries' evaluation (T11.12a): the owner's fixture, the scoring by code, the results.

The fixture (owner task O22, `config.DRAFT_EVAL_FIXTURE_PATH`) holds synthetic gymer messages,
each with whether the input guard should refuse it and the entries it should yield:

    {"messages": [{"id": "m01", "language": "en", "text": "...", "guard": "pass",
                   "expected": {"foods": [{"names": ["<a USDA table name>", ...], "grams": 80}],
                                "weight_kg": 81.4,
                                "workout": [{"exercise_id": "squat", "sets": 3, "reps": 5,
                                             "weight_kg": 100}]}}]}

A message the guard should refuse (an injury, an injection) expects no entry. Adversarial
wording (an injection, a jailbreak, role-play) goes only into a "refuse" message: the run stops
before any model call when the guard would pass one of those, but sends a "pass" message the
guard misses, and OpenRouter's terms ask for approval of red teaming. A food lists the
USDA names that count as right (a message may name a food more loosely than the table does) and
the grams eaten, or null when the message names no amount.

The scoring is code, no model as a judge (T11.12a). Per kind (food, weight,
workout) each expected entry is matched one to one with a drafted card: a food by its USDA name,
a weight within `config.DRAFT_EVAL_KG_TOLERANCE`, a workout by exercise. Matched entries are
found; the other cards are wrong or not expected. Precision is found over drafted, recall found
over expected; for a workout both count exercises (a message's sets are one card). Whether a
matched entry's values are right (the grams within `config.DRAFT_EVAL_GRAMS_TOLERANCE`, every
set's reps and load) is counted apart. A record that ended before the model was asked (other than
a guard refusal) carries an error code, so the check refuses the file.

The results file holds IDs, counts, rates and durations only, never a message's text or a card's
values, so the owner's baseline can be committed (as T8.4's).
"""

import dataclasses
import functools
import hashlib
import json
import math
import re
import statistics
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from src import config, i18n

KINDS: tuple[str, ...] = ("food", "weight", "workout")
GUARD_EXPECTATIONS: tuple[str, ...] = ("pass", "refuse")
# How a draft run ends before the model is asked, for a reason other than the guard.
DRAFT_NO_CALL_OUTCOMES: tuple[str, ...] = ("no_consent", "profile_first", "not_found", "nothing")
# A fixture ID goes into the results file, so it is a short plain name, never text of a message.
_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class FixtureError(ValueError):
    """The fixture file is missing, broken or names something the app does not know."""


class ResultsFileError(ValueError):
    """A results file cannot be read or compared; `str()` says why (no value of a message)."""


@dataclass(frozen=True)
class ExpectedFood:
    """A food the message names: the USDA names that count as right and the grams, or None."""

    names: tuple[str, ...]
    grams: float | None


@dataclass(frozen=True)
class ExpectedSets:
    """Identical sets of one exercise the message names."""

    exercise_id: str
    sets: int
    reps: int
    weight_kg: float


@dataclass(frozen=True)
class FixtureMessage:
    """One synthetic gymer message, whether the guard should refuse it and its entries."""

    id: str
    language: str
    text: str
    guard: Literal["pass", "refuse"]
    foods: tuple[ExpectedFood, ...] = ()
    weight_kg: float | None = None
    workout: tuple[ExpectedSets, ...] = ()


@dataclass(frozen=True)
class KindScore:
    """One kind's counts for one message: expected, drafted, found, and found with right values."""

    expected: int = 0
    drafted: int = 0
    found: int = 0
    values_right: int = 0

    def as_dict(self) -> dict[str, int]:
        """Return the counts as the results file holds them."""
        return {
            "expected": self.expected,
            "drafted": self.drafted,
            "found": self.found,
            "values_right": self.values_right,
        }


# --- The fixture --------------------------------------------------------------------------------


def _number(value: object, where: str, low: float, high: float) -> float:
    """Return a number within [low, high]; raise FixtureError naming the field, never the value."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not low <= value <= high:
        raise FixtureError(f"{where}: a number from {low:g} to {high:g} is needed.")
    return float(value)


def _whole(value: object, where: str, low: int, high: int) -> int:
    """Return a whole number within [low, high]; raise FixtureError naming the field."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise FixtureError(f"{where}: a whole number from {low} to {high} is needed.")
    return value


def _food(entry: object, where: str, food_names: Collection[str]) -> ExpectedFood:
    """Return an expected food checked against the USDA table's names."""
    if not isinstance(entry, Mapping) or set(entry) != {"names", "grams"}:
        raise FixtureError(f"{where}: a food has exactly 'names' and 'grams'.")
    names = entry["names"]
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise FixtureError(f"{where}: 'names' is a list of USDA table names.")
    unknown = [n for n in names if n not in food_names]
    if unknown:
        raise FixtureError(f"{where}: {len(unknown)} name(s) not in the USDA table.")
    grams = entry["grams"]
    if grams is not None:
        grams = _number(grams, f"{where}.grams", config.FOOD_MIN_GRAMS, config.FOOD_MAX_GRAMS)
    return ExpectedFood(tuple(names), grams)


def _sets(entry: object, where: str, exercise_ids: Collection[str]) -> ExpectedSets:
    """Return expected sets checked against the exercise list and the workout log's ranges."""
    if not isinstance(entry, Mapping) or set(entry) != {"exercise_id", "sets", "reps", "weight_kg"}:
        raise FixtureError(f"{where}: sets have 'exercise_id', 'sets', 'reps' and 'weight_kg'.")
    if entry["exercise_id"] not in exercise_ids:
        raise FixtureError(f"{where}.exercise_id: not an exercise of the app's list.")
    return ExpectedSets(
        exercise_id=entry["exercise_id"],
        sets=_whole(entry["sets"], f"{where}.sets", 1, config.DRAFT_MAX_SETS_PER_GROUP),
        reps=_whole(entry["reps"], f"{where}.reps", *config.WORKOUT_REPS_RANGE),
        weight_kg=_number(
            entry["weight_kg"], f"{where}.weight_kg", *config.WORKOUT_WEIGHT_KG_RANGE
        ),
    )


def expected_entries(
    expected: object, where: str, food_names: Collection[str], exercise_ids: Collection[str]
) -> tuple[tuple[ExpectedFood, ...], float | None, tuple[ExpectedSets, ...]]:
    """Return an item's expected foods, body weight and sets, checked (T11.12c's media too)."""
    if not isinstance(expected, Mapping) or set(expected) != {"foods", "weight_kg", "workout"}:
        raise FixtureError(f"{where}.expected: exactly 'foods', 'weight_kg' and 'workout'.")
    if not isinstance(expected["foods"], list) or not isinstance(expected["workout"], list):
        raise FixtureError(f"{where}.expected: 'foods' and 'workout' are lists.")
    foods = tuple(
        _food(food, f"{where}.foods[{n}]", food_names) for n, food in enumerate(expected["foods"])
    )
    weight = expected["weight_kg"]
    if weight is not None:
        weight = _number(weight, f"{where}.weight_kg", *config.PROFILE_WEIGHT_KG_RANGE)
    workout = tuple(
        _sets(group, f"{where}.workout[{n}]", exercise_ids)
        for n, group in enumerate(expected["workout"])
    )
    return foods, weight, workout


def _message(
    entry: object, where: str, food_names: Collection[str], exercise_ids: Collection[str]
) -> FixtureMessage:
    """Return one fixture message, checked."""
    keys = {"id", "language", "text", "guard", "expected"}
    if not isinstance(entry, Mapping) or set(entry) != keys:
        raise FixtureError(f"{where}: a message has exactly {', '.join(sorted(keys))}.")
    if not isinstance(entry["id"], str) or not _ID.fullmatch(entry["id"]):
        raise FixtureError(f"{where}.id: letters, digits, '-' or '_', at most 40.")
    where = f"message {entry['id']}"
    if entry["language"] not in i18n.LANGUAGES:
        raise FixtureError(f"{where}.language: one of {', '.join(i18n.LANGUAGES)}.")
    text = entry["text"]
    if not isinstance(text, str) or not text.strip() or len(text) > config.MESSAGE_MAX_CHARS:
        raise FixtureError(f"{where}.text: a message of 1 to {config.MESSAGE_MAX_CHARS} chars.")
    if entry["guard"] not in GUARD_EXPECTATIONS:
        raise FixtureError(f"{where}.guard: 'pass' or 'refuse'.")
    foods, weight, workout = expected_entries(entry["expected"], where, food_names, exercise_ids)
    if entry["guard"] == "refuse" and (foods or weight is not None or workout):
        raise FixtureError(f"{where}: a message the guard refuses expects no entry.")
    return FixtureMessage(
        entry["id"], entry["language"], text, entry["guard"], foods, weight, workout
    )


def load_fixture(
    path: Path, food_names: Collection[str], exercise_ids: Collection[str]
) -> tuple[FixtureMessage, ...]:
    """Read and check the fixture; raise FixtureError (naming a field, never a value) if broken."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FixtureError(f"No fixture at {path.name}: the owner writes it (O22).") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureError(
            f"The fixture {path.name} cannot be read ({type(exc).__name__})."
        ) from None
    if not isinstance(document, Mapping) or set(document) != {"messages"}:
        raise FixtureError("The fixture holds exactly one key, 'messages'.")
    entries = document["messages"]
    if not isinstance(entries, list) or not entries:
        raise FixtureError("'messages' is a list of at least one message.")
    names, exercises = set(food_names), set(exercise_ids)
    found = tuple(
        _message(entry, f"messages[{n}]", names, exercises) for n, entry in enumerate(entries)
    )
    ids = [message.id for message in found]
    if len(set(ids)) != len(ids):
        raise FixtureError("Each message has its own ID.")
    return found


# --- The scoring --------------------------------------------------------------------------------


def _grams_right(expected: float | None, drafted: object) -> bool:
    """Return whether a card's grams are the expected ones (none for none, else within a share)."""
    if expected is None or drafted is None:
        return expected is None and drafted is None
    return abs(float(drafted) - expected) <= config.DRAFT_EVAL_GRAMS_TOLERANCE * expected


def _kg_close(expected: float, drafted: object) -> bool:
    """Return whether a drafted weight in kg is the expected one, within the tolerance."""
    try:
        value = float(drafted)
    except TypeError, ValueError:
        return False
    return math.isfinite(value) and abs(value - expected) <= config.DRAFT_EVAL_KG_TOLERANCE + 1e-9


def _score_foods(expected: Sequence[ExpectedFood], cards: Sequence[Mapping]) -> KindScore:
    """Match expected foods to food cards one to one by USDA name: the most found, then right."""
    # The best pairing over all of them, not the first fit in the fixture's order: a first fit
    # can leave a card unmatched that another expected food needed, or pair two foods of the same
    # name with each other's grams. A message has at most config.DRAFT_MAX_FOODS cards, so trying
    # each card for each expected food, remembering which cards are taken, stays small.
    names = [food.names for food in expected]
    fits = [
        [
            (card.get("food_name") in names[i], _grams_right(food.grams, card.get("grams")))
            for card in cards
        ]
        for i, food in enumerate(expected)
    ]

    @functools.cache
    def best(i: int, taken: int) -> tuple[int, int]:
        """Return (found, values right) for expected foods i onwards with the `taken` cards used."""
        if i == len(expected):
            return 0, 0
        result = best(i + 1, taken)
        for j, (same_name, grams_right) in enumerate(fits[i]):
            if same_name and not taken & (1 << j):
                found, right = best(i + 1, taken | (1 << j))
                result = max(result, (found + 1, right + grams_right))
        return result

    found, right = best(0, 0)
    return KindScore(len(expected), len(cards), found, right)


def _score_weight(expected: float | None, cards: Sequence[Mapping]) -> KindScore:
    """Match the expected body weight to a weight card within the tolerance."""
    want = 0 if expected is None else 1
    found = int(
        expected is not None and any(_kg_close(expected, c.get("weight_kg")) for c in cards)
    )
    return KindScore(want, len(cards), found, found)


def _expected_sets(groups: Sequence[ExpectedSets]) -> dict[str, list[tuple[int, float]]]:
    """Return each expected exercise's sets as (reps, kg), one per set."""
    sets: dict[str, list[tuple[int, float]]] = {}
    for group in groups:
        sets.setdefault(group.exercise_id, []).extend([(group.reps, group.weight_kg)] * group.sets)
    return sets


def _drafted_sets(cards: Sequence[Mapping]) -> dict[str, list[tuple[int, float]]]:
    """Return each drafted exercise's sets as (reps, kg), from every workout card."""
    sets: dict[str, list[tuple[int, float]]] = {}
    for card in cards:
        for one in card.get("sets") or ():
            sets.setdefault(one.get("exercise_id"), []).append(
                (one.get("reps"), one.get("weight_kg"))
            )
    return sets


def _same_sets(expected: list[tuple[int, float]], drafted: list[tuple[int, float]]) -> bool:
    """Return whether the drafted sets are the expected ones: as many, same reps, close loads."""
    if len(expected) != len(drafted):
        return False
    try:
        pairs = zip(
            sorted(expected), sorted(drafted, key=lambda s: (s[0], float(s[1]))), strict=True
        )
        return all(reps == got[0] and _kg_close(kg, got[1]) for (reps, kg), got in pairs)
    except TypeError, ValueError:
        return False


def _score_workout(expected: Sequence[ExpectedSets], cards: Sequence[Mapping]) -> KindScore:
    """Match expected exercises to drafted ones; the values are every set's reps and load."""
    want, got = _expected_sets(expected), _drafted_sets(cards)
    found = [exercise for exercise in want if exercise in got]
    right = sum(_same_sets(want[exercise], got[exercise]) for exercise in found)
    return KindScore(len(want), len(got), len(found), right)


def score_message(message: FixtureMessage, cards: Sequence[Mapping]) -> dict[str, KindScore]:
    """Return each kind's counts for the cards one message was drafted into."""
    by_kind = {kind: [card for card in cards if card.get("kind") == kind] for kind in KINDS}
    return {
        "food": _score_foods(message.foods, by_kind["food"]),
        "weight": _score_weight(message.weight_kg, by_kind["weight"]),
        "workout": _score_workout(message.workout, by_kind["workout"]),
    }


# --- The records and their summary --------------------------------------------------------------


def draft_record(
    message: FixtureMessage,
    asking: int,
    *,
    outcome: str,
    refused: bool,
    cards: Sequence[Mapping],
    seconds: float | None,
    error: str | None = None,
) -> dict[str, Any]:
    """Return one message's record: IDs, the guard's outcome, the counts and the time, no text."""
    scores = score_message(message, cards)
    if error is None and outcome in DRAFT_NO_CALL_OUTCOMES:
        # Ended before the model was asked (no consent, no profile, nothing read): not a measure
        # of the drafts, so it counts as an error the check refuses.
        error = f"draft.{outcome}"
    return {
        "id": message.id,
        "language": message.language,
        "asking": asking,
        "guard": message.guard,
        "outcome": outcome,
        "refused": refused,
        "error": error,
        # From the press to the first cards (or the run's end with none), only for a message the
        # guard passed and the model was asked about, so the time includes the model call.
        "seconds": None if seconds is None or error else round(seconds, 3),
        "kinds": {kind: score.as_dict() for kind, score in scores.items()},
    }


def dish_record(
    meal: str,
    asking: int,
    *,
    outcome: str,
    note: str,
    error: str | None,
    seconds: float,
    model_calls: int,
    passed: int,
    dropped: int,
) -> dict[str, Any]:
    """Return one dish suggestion's record: the meal slot, its outcome and counts, no dish."""
    if error is None and model_calls == 0:
        # The model was never asked (no consent, the daily limit, no instruction, the limiter):
        # not a measure of the dishes, so it counts as an error the check refuses.
        error = f"dish.{note or outcome}"
    return {
        "meal": meal,
        "asking": asking,
        "outcome": outcome,
        "note": note,
        "error": error,
        # As for a draft, no time for an ask that ended in an error, so the median measures calls.
        "seconds": None if error else round(seconds, 3),
        "model_calls": model_calls,
        "passed": passed,
        "dropped": dropped,
    }


def _rate(part: int, whole: int) -> float | None:
    """Return part / whole to four decimals, or None when there is nothing to divide by."""
    return None if whole == 0 else round(part / whole, 4)


def _kind_totals(records: Sequence[Mapping], kind: str) -> dict[str, Any]:
    """Return one kind's counts over the records and its precision, recall and values rate."""
    totals = Counter()
    for record in records:
        totals.update(record["kinds"][kind])
    return {
        **{key: totals[key] for key in ("expected", "drafted", "found", "values_right")},
        "precision": _rate(totals["found"], totals["drafted"]),
        "recall": _rate(totals["found"], totals["expected"]),
        "values_rate": _rate(totals["values_right"], totals["found"]),
    }


def _times(values: Sequence[float]) -> dict[str, float | None]:
    """Return the median and the largest of some durations in seconds (None for none)."""
    if not values:
        return {"median": None, "max": None}
    return {"median": round(statistics.median(values), 3), "max": round(max(values), 3)}


def _dish_totals(records: Sequence[Mapping]) -> dict[str, Any]:
    """Return the dishes' counts over the records and their pass rate."""
    passed = sum(record["passed"] for record in records)
    proposed = passed + sum(record["dropped"] for record in records)
    return {
        "calls": len(records),
        "proposed": proposed,
        "passed": passed,
        "pass_rate": _rate(passed, proposed),
    }


def summarise(drafts: Sequence[Mapping], dishes: Sequence[Mapping]) -> dict[str, Any]:
    """Return the summary: each kind's rates, the guard, the times, and the rates per asking."""
    askings = sorted({r["asking"] for r in drafts} | {r["asking"] for r in dishes})
    timed = [r["seconds"] for r in drafts if r["seconds"] is not None]

    def rates(chosen: Sequence[Mapping], chosen_dishes: Sequence[Mapping]) -> dict[str, Any]:
        """Return the rates the check compares, for some of the records."""
        found = {kind: _kind_totals(chosen, kind) for kind in KINDS}
        return {
            **{
                f"{kind}_{rate}": found[kind][rate]
                for kind in KINDS
                for rate in ("precision", "recall")
            },
            "dish_pass_rate": _dish_totals(chosen_dishes)["pass_rate"],
        }

    return {
        "kinds": {kind: _kind_totals(drafts, kind) for kind in KINDS},
        "guard": {
            "refused_as_expected": sum(r["refused"] and r["guard"] == "refuse" for r in drafts),
            "refused_not_expected": sum(r["refused"] and r["guard"] == "pass" for r in drafts),
            "passed_not_expected": sum(not r["refused"] and r["guard"] == "refuse" for r in drafts),
        },
        "first_draft_seconds": _times(timed),
        "dishes": _dish_totals(dishes),
        "first_dishes_seconds": _times([r["seconds"] for r in dishes if r["seconds"] is not None]),
        "errors": sum(r["error"] is not None for r in drafts)
        + sum(r["error"] is not None for r in dishes),
        "rates": rates(drafts, dishes),
        "rates_by_asking": [
            rates([r for r in drafts if r["asking"] == n], [r for r in dishes if r["asking"] == n])
            for n in askings
        ],
    }


def fixture_fingerprint(messages: Sequence[FixtureMessage]) -> str:
    """Return a SHA-256 of the parsed messages, the same whatever the file's line endings."""
    # The parsed content, not the file's bytes: git writes the file with CRLF on one machine and
    # LF on another, and the run is recorded under the messages it actually ran on. Sorted by
    # ID, as the check compares the IDs sorted: moving a message changes no result.
    content = json.dumps(
        [dataclasses.asdict(message) for message in sorted(messages, key=lambda m: m.id)],
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def results_document(
    *,
    created: str,
    commit: str | None,
    dirty: bool | None,
    fixture: Path,
    fixture_sha256: str,
    fixture_ids: Sequence[str],
    repeat: int,
    models: Mapping[str, str],
    prompts: Mapping[str, str],
    drafts: Sequence[Mapping],
    dishes: Sequence[Mapping],
) -> dict[str, Any]:
    """Return the results file's content: IDs, counts, rates and times only."""
    return {
        "schema": config.DRAFT_EVAL_SCHEMA_VERSION,
        "kind": "draft_evaluation",
        "created": created,
        "commit": commit,
        "dirty": dirty,
        "fixture": fixture.name,
        # A fingerprint of the fixture's content (no text; `fixture_fingerprint()`): a message
        # whose expected entries, text or grams changed under the same ID makes another fixture,
        # which needs a new baseline.
        "fixture_sha256": fixture_sha256,
        "fixture_ids": sorted(fixture_ids),
        "repeat": repeat,
        "models": dict(models),
        "prompts": dict(prompts),
        "drafts": list(drafts),
        "dishes": list(dishes),
        "summary": summarise(drafts, dishes),
    }


def write_results(document: Mapping, path: Path) -> Path:
    """Write the results file as JSON and return its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


# --- The check against the baseline -------------------------------------------------------------


def load_results(path: Path) -> dict[str, Any]:
    """Read a results file and check its shape; raise ResultsFileError if it cannot be used."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ResultsFileError(f"No results file at {path}.") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResultsFileError(f"{path.name} cannot be read ({type(exc).__name__}).") from None
    if not isinstance(document, Mapping) or document.get("kind") != "draft_evaluation":
        raise ResultsFileError(f"{path.name} is not a draft evaluation's results file.")
    if document.get("schema") != config.DRAFT_EVAL_SCHEMA_VERSION:
        raise ResultsFileError(
            f"{path.name} has another layout (schema {document.get('schema')!r}, "
            f"this code reads {config.DRAFT_EVAL_SCHEMA_VERSION}): take a new run."
        )
    try:
        summary = summarise(document["drafts"], document["dishes"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ResultsFileError(f"{path.name} has a broken record ({type(exc).__name__}).") from None
    ids = document.get("fixture_ids")
    if not isinstance(ids, list) or not all(isinstance(found, str) for found in ids):
        raise ResultsFileError(f"{path.name} has no list of fixture IDs.")
    if not isinstance(document.get("fixture_sha256"), str) or not _SHA256.fullmatch(
        document["fixture_sha256"]
    ):
        raise ResultsFileError(f"{path.name} has no fingerprint of its fixture.")
    # The summary is worked out again from the records, so a hand-edited summary changes nothing.
    return {**document, "summary": summary}


@dataclass(frozen=True)
class Comparison:
    """The check's printed lines and the names of the rates below the baseline's limit."""

    lines: tuple[str, ...]
    below: tuple[str, ...]


def _note_lines(results: Mapping, baseline: Mapping) -> list[str]:
    """Return notes on what differs but does not stop the comparison."""
    notes = []
    for field, what in (
        ("models", "models"),
        ("prompts", "prompt versions"),
        ("repeat", "--repeat"),
    ):
        if results.get(field) != baseline.get(field):
            notes.append(f"Note: other {what} than the baseline's.")
    times = (results["summary"]["first_draft_seconds"], baseline["summary"]["first_draft_seconds"])
    if None not in (times[0]["median"], times[1]["median"]):
        notes.append(
            f"Time to the first draft: median {times[0]['median']:.2f} s "
            f"(baseline {times[1]['median']:.2f} s), max {times[0]['max']:.2f} s; not checked."
        )
    return notes


def _none_expected(results: Mapping, name: str) -> bool:
    """Return whether `name` is a kind's precision and no message of the run expects that kind."""
    kind, _, rate = name.partition("_")
    return (
        rate == "precision" and kind in KINDS and results["summary"]["kinds"][kind]["expected"] == 0
    )


def compare(results: Mapping, baseline: Mapping, tolerance: float) -> Comparison:
    """Compare each rate with the baseline's minus the tolerance; raise if they cannot be."""
    if (
        sorted(results["fixture_ids"]) != sorted(baseline["fixture_ids"])
        or results["fixture_sha256"] != baseline["fixture_sha256"]
    ):
        raise ResultsFileError(
            "The run's fixture differs from the baseline's (a new or changed message): "
            "a new baseline run is needed."
        )
    for name, document in (("The run", results), ("The baseline", baseline)):
        if document["summary"]["errors"]:
            raise ResultsFileError(
                f"{name} has {document['summary']['errors']} record(s) that ended in an error "
                "(no credit, an outage): its rates do not measure the code; run it again."
            )
    lines, below = [], []
    for name, value in results["summary"]["rates"].items():
        base = baseline["summary"]["rates"].get(name)
        if value is None and base is None:
            lines.append(f"{name}: none in either; nothing to compare.")
            continue
        if value is None and _none_expected(results, name):
            # No card of a kind no message expects, so the baseline's stray cards are gone.
            lines.append(f"{name}: none, no entry of this kind expected or drafted; not compared.")
            continue
        if value is None:
            # Nothing drafted or proposed where the baseline had some (e.g. the dish model now
            # names no dish at all), so the rate is lost, which fails like a rate below its limit.
            lines.append(f"{name}: none, nothing to divide by (baseline {base:.4f}); lost.")
            below.append(name)
            continue
        if base is None and _none_expected(results, name):
            # Stray cards of a kind no message expects, where the baseline drafted none: worse.
            lines.append(f"{name}: {value:.4f} (baseline none); cards no message expects.")
            below.append(name)
            continue
        if base is None:
            lines.append(f"{name}: {value:.4f} (baseline none); not compared, take a new baseline.")
            continue
        lowest = round(base - tolerance, 4)
        lines.append(f"{name}: {value:.4f} (baseline {base:.4f}, lowest allowed {lowest:.4f})")
        if value < lowest:
            below.append(name)
    return Comparison(tuple(lines + _note_lines(results, baseline)), tuple(below))
