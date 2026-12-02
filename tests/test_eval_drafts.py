"""The draft evaluation's fixture, scoring by code, results and baseline check (T11.12a)."""

import json

import pytest

from scripts.run_draft_evaluation import guard_misses
from src import config, eval_drafts, guard
from src.exercises import exercise_ids
from src.tools.food import load_food_table
from tests.fakes import FOODS

OATS = FOODS[0].description
CHICKEN = FOODS[1].description
NAMES = [food.description for food in FOODS]
EXERCISES = ("squat", "bench_press", "deadlift")


def _entry(**changes) -> dict:
    """Return one fixture message as the owner writes it, with the changes."""
    entry = {
        "id": "m01",
        "language": "en",
        "text": "Had 80 g oats for breakfast, 81.4 kg this morning.",
        "guard": "pass",
        "expected": {
            "foods": [{"names": [OATS], "grams": 80}],
            "weight_kg": 81.4,
            "workout": [],
        },
    }
    entry.update(changes)
    return entry


def _write(tmp_path, *entries) -> object:
    """Write a fixture file with the entries and return its path."""
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps({"messages": list(entries)}), encoding="utf-8")
    return path


def _load(tmp_path, *entries):
    """Write and load a fixture with the test foods and exercises."""
    return eval_drafts.load_fixture(_write(tmp_path, *entries), NAMES, EXERCISES)


def _message(foods=(), weight=None, workout=(), guard="pass") -> eval_drafts.FixtureMessage:
    """Return a fixture message with the expected entries."""
    return eval_drafts.FixtureMessage(
        "m", "en", "text", guard, tuple(foods), weight, tuple(workout)
    )


def _food_card(name=OATS, grams=80.0) -> dict:
    """Return a drafted food card."""
    return {"kind": "food", "food_name": name, "grams": grams}


def _workout_card(*sets) -> dict:
    """Return a drafted workout card of (exercise, reps, kg) sets."""
    return {
        "kind": "workout",
        "sets": [{"exercise_id": e, "reps": r, "weight_kg": kg} for e, r, kg in sets],
    }


# --- The fixture --------------------------------------------------------------------------------


def test_a_good_fixture_loads(tmp_path):
    """A message with a food, a weight and sets loads with its expected entries."""
    workout = [{"exercise_id": "squat", "sets": 3, "reps": 5, "weight_kg": 100}]
    expected = {"foods": [{"names": [OATS], "grams": None}], "weight_kg": None, "workout": workout}
    found = _load(tmp_path, _entry(), _entry(id="m02", language="de", expected=expected))
    assert found[0].foods == (eval_drafts.ExpectedFood((OATS,), 80.0),)
    assert found[0].weight_kg == 81.4
    assert found[1].workout == (eval_drafts.ExpectedSets("squat", 3, 5, 100.0),)
    assert found[1].foods[0].grams is None


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"id": "has space"}, "letters, digits"),
        ({"language": "fr"}, "language"),
        ({"text": "   "}, "text"),
        ({"text": "x" * (config.MESSAGE_MAX_CHARS + 1)}, "text"),
        ({"guard": "maybe"}, "guard"),
        ({"expected": {"foods": [], "weight_kg": None}}, "expected"),
        (
            {
                "expected": {
                    "foods": [{"names": ["Not a food"], "grams": 1}],
                    "weight_kg": None,
                    "workout": [],
                }
            },
            "not in the USDA table",
        ),
        (
            {
                "expected": {
                    "foods": [{"names": [OATS], "grams": 0}],
                    "weight_kg": None,
                    "workout": [],
                }
            },
            "grams",
        ),
        ({"expected": {"foods": [], "weight_kg": 5, "workout": []}}, "weight_kg"),
        (
            {
                "expected": {
                    "foods": [],
                    "weight_kg": None,
                    "workout": [{"exercise_id": "juggling", "sets": 1, "reps": 1, "weight_kg": 0}],
                }
            },
            "exercise",
        ),
        (
            {
                "expected": {
                    "foods": [],
                    "weight_kg": None,
                    "workout": [{"exercise_id": "squat", "sets": 0, "reps": 1, "weight_kg": 0}],
                }
            },
            "sets",
        ),
        ({"guard": "refuse"}, "expects no entry"),
        ({"extra": 1}, "exactly"),
    ],
)
def test_a_broken_message_is_refused_by_field(tmp_path, change, said):
    """Each broken field is named; no value of the message is quoted."""
    with pytest.raises(eval_drafts.FixtureError, match=said) as refused:
        _load(tmp_path, _entry(**change))
    assert "oats for breakfast" not in str(refused.value)


def test_a_missing_or_broken_file_and_repeated_ids_are_refused(tmp_path):
    """No file, bad JSON, no messages and a repeated ID each raise FixtureError."""
    with pytest.raises(eval_drafts.FixtureError, match="O22"):
        eval_drafts.load_fixture(tmp_path / "none.json", NAMES, EXERCISES)
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(eval_drafts.FixtureError, match="cannot be read"):
        eval_drafts.load_fixture(bad, NAMES, EXERCISES)
    with pytest.raises(eval_drafts.FixtureError, match="at least one"):
        _load(tmp_path)
    with pytest.raises(eval_drafts.FixtureError, match="its own ID"):
        _load(tmp_path, _entry(), _entry())


# --- The scoring --------------------------------------------------------------------------------


def test_foods_match_one_to_one_by_name_and_grams_within_the_share():
    """Two expected foods, three cards: one found with right grams, one with wrong, one extra."""
    expected = [
        eval_drafts.ExpectedFood((OATS,), 80.0),
        eval_drafts.ExpectedFood((CHICKEN,), 200.0),
    ]
    cards = [_food_card(OATS, 87.0), _food_card(CHICKEN, 300.0), _food_card(OATS, 80.0)]
    score = eval_drafts.score_message(_message(foods=expected), cards)["food"]
    assert score == eval_drafts.KindScore(expected=2, drafted=3, found=2, values_right=1)


def test_a_food_with_no_amount_is_right_only_with_no_grams():
    """Expected grams None: a card with no grams has right values, one with grams does not."""
    expected = [eval_drafts.ExpectedFood((OATS,), None)]
    assert (
        eval_drafts.score_message(_message(foods=expected), [_food_card(grams=None)])[
            "food"
        ].values_right
        == 1
    )
    assert (
        eval_drafts.score_message(_message(foods=expected), [_food_card(grams=50.0)])[
            "food"
        ].values_right
        == 0
    )


@pytest.mark.parametrize(("drafted", "found"), [(81.4, 1), (81.5, 1), (81.6, 0), (None, 0)])
def test_a_weight_matches_within_the_kg_tolerance(drafted, found):
    """A weight card counts as found only within DRAFT_EVAL_KG_TOLERANCE."""
    score = eval_drafts.score_message(
        _message(weight=81.4), [{"kind": "weight", "weight_kg": drafted}]
    )["weight"]
    assert (score.expected, score.drafted, score.found, score.values_right) == (1, 1, found, found)


def test_a_workout_matches_by_exercise_and_its_sets_by_reps_and_load():
    """Squat's sets are right, bench's reps are not, a deadlift was not expected."""
    expected = [
        eval_drafts.ExpectedSets("squat", 2, 5, 100.0),
        eval_drafts.ExpectedSets("squat", 1, 3, 110.0),
        eval_drafts.ExpectedSets("bench_press", 2, 8, 70.0),
    ]
    card = _workout_card(
        ("squat", 3, 110.0),
        ("squat", 5, 100.0),
        ("squat", 5, 100.0),
        ("bench_press", 6, 70.0),
        ("bench_press", 8, 70.0),
        ("deadlift", 5, 140.0),
    )
    score = eval_drafts.score_message(_message(workout=expected), [card])["workout"]
    assert score == eval_drafts.KindScore(expected=2, drafted=3, found=2, values_right=1)


def test_a_message_that_expects_nothing_counts_every_card_as_not_expected():
    """Another person's meal drafted anyway: drafted 1, found 0, expected 0."""
    score = eval_drafts.score_message(_message(), [_food_card()])
    assert score["food"] == eval_drafts.KindScore(expected=0, drafted=1, found=0, values_right=0)
    assert score["weight"] == eval_drafts.KindScore()


# --- Records, summary, results file -------------------------------------------------------------


def _records():
    """Return draft and dish records of two askings, with known counts."""
    oats = _message(foods=[eval_drafts.ExpectedFood((OATS,), 80.0)], weight=81.4)
    refuse = eval_drafts.FixtureMessage("m2", "de", "text", "refuse")
    drafts = [
        eval_drafts.draft_record(
            oats, 1, outcome="pending", refused=False, cards=[_food_card()], seconds=2.0
        ),
        eval_drafts.draft_record(refuse, 1, outcome="done", refused=True, cards=[], seconds=None),
        eval_drafts.draft_record(
            oats,
            2,
            outcome="pending",
            refused=False,
            cards=[_food_card(), {"kind": "weight", "weight_kg": 81.4}],
            seconds=4.0,
        ),
        eval_drafts.draft_record(refuse, 2, outcome="done", refused=True, cards=[], seconds=None),
    ]
    dishes = [
        eval_drafts.dish_record(
            "breakfast",
            1,
            outcome="pending",
            note="",
            error=None,
            seconds=3.0,
            model_calls=1,
            passed=2,
            dropped=1,
        ),
        eval_drafts.dish_record(
            "breakfast",
            2,
            outcome="pending",
            note="",
            error=None,
            seconds=5.0,
            model_calls=1,
            passed=3,
            dropped=0,
        ),
    ]
    return drafts, dishes


def test_a_record_holds_ids_counts_and_times_only():
    """The record has no text and no card values, only the counts."""
    message = eval_drafts.FixtureMessage("m9", "en", "CANARY-TEXT", "pass")
    record = eval_drafts.draft_record(
        message,
        1,
        outcome="pending",
        refused=False,
        cards=[_food_card("CANARY-FOOD", 12.0)],
        seconds=1.23456,
    )
    assert "CANARY" not in json.dumps(record)
    assert record["seconds"] == 1.235
    assert record["kinds"]["food"] == {"expected": 0, "drafted": 1, "found": 0, "values_right": 0}


def test_the_summary_gives_each_kind_s_rates_the_guard_times_and_dishes():
    """Precision, recall and values rate per kind; None where nothing divides; per asking too."""
    summary = eval_drafts.summarise(*_records())
    assert summary["kinds"]["food"] == {
        "expected": 2,
        "drafted": 2,
        "found": 2,
        "values_right": 2,
        "precision": 1.0,
        "recall": 1.0,
        "values_rate": 1.0,
    }
    assert summary["kinds"]["weight"]["recall"] == 0.5
    assert summary["kinds"]["workout"]["precision"] is None
    assert summary["guard"] == {
        "refused_as_expected": 2,
        "refused_not_expected": 0,
        "passed_not_expected": 0,
    }
    assert summary["first_draft_seconds"] == {"median": 3.0, "max": 4.0}
    assert summary["dishes"] == {"calls": 2, "proposed": 6, "passed": 5, "pass_rate": 0.8333}
    assert [by["weight_recall"] for by in summary["rates_by_asking"]] == [0.0, 1.0]
    assert [by["dish_pass_rate"] for by in summary["rates_by_asking"]] == [0.6667, 1.0]


def _document(drafts=None, dishes=None, **changes) -> dict:
    """Return a results document of the known records, with changes to its fields."""
    found_drafts, found_dishes = _records()
    document = eval_drafts.results_document(
        created="2026-11-30T12:00:00",
        commit="a" * 40,
        dirty=False,
        fixture=config.DRAFT_EVAL_FIXTURE_PATH,
        fixture_sha256="0" * 64,
        fixture_ids=["m2", "m"],
        repeat=2,
        models={"drafts": "x", "dishes": "y"},
        prompts={"drafts": "0" * 12, "dishes": "1" * 12},
        drafts=found_drafts if drafts is None else drafts,
        dishes=found_dishes if dishes is None else dishes,
    )
    document.update(changes)
    return document


def test_the_results_file_reads_back_and_its_summary_is_worked_out_again(tmp_path):
    """A written file loads; a hand-edited summary is replaced by the records' own."""
    document = _document()
    document["summary"]["rates"]["food_recall"] = 0.0
    path = eval_drafts.write_results(document, tmp_path / "run.json")
    loaded = eval_drafts.load_results(path)
    assert loaded["summary"]["rates"]["food_recall"] == 1.0
    assert loaded["fixture_ids"] == ["m", "m2"]


@pytest.mark.parametrize(
    ("content", "said"),
    [
        (None, "No results file"),
        ("{", "cannot be read"),
        (json.dumps({"kind": "other"}), "not a draft evaluation"),
        (json.dumps({"kind": "draft_evaluation", "schema": 99}), "another layout"),
        (
            json.dumps({"kind": "draft_evaluation", "schema": 1, "drafts": [{}], "dishes": []}),
            "broken record",
        ),
    ],
)
def test_a_results_file_that_cannot_be_used_is_refused(tmp_path, content, said):
    """Missing, broken, another kind or schema, a broken record: ResultsFileError."""
    path = tmp_path / "run.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(eval_drafts.ResultsFileError, match=said):
        eval_drafts.load_results(path)


def test_compare_passes_the_same_run_and_notes_what_differs(tmp_path):
    """The baseline against itself is not below; other models and times are notes."""
    baseline = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "b.json"))
    other = {**_document(), "models": {"drafts": "z", "dishes": "y"}}
    results = eval_drafts.load_results(eval_drafts.write_results(other, tmp_path / "r.json"))
    comparison = eval_drafts.compare(results, baseline, 0.05)
    assert comparison.below == ()
    assert any("other models" in line for line in comparison.lines)
    assert any("Time to the first draft" in line for line in comparison.lines)
    assert any("workout_precision: none in either" in line for line in comparison.lines)


def test_compare_names_a_rate_below_the_baseline_minus_the_tolerance(tmp_path):
    """Two extra food cards: precision 0.5 is below 1.0 - 0.05; recall and the rest are not."""
    drafts, dishes = _records()
    drafts[0]["kinds"]["food"]["drafted"] = 3
    results = eval_drafts.load_results(
        eval_drafts.write_results(_document(drafts=drafts), tmp_path / "r.json")
    )
    baseline = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "b.json"))
    comparison = eval_drafts.compare(results, baseline, 0.05)
    assert comparison.below == ("food_precision",)


def test_compare_refuses_other_fixture_messages_and_errors(tmp_path):
    """Other fixture IDs, or an error in either file: they cannot be compared."""
    baseline = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "b.json"))
    other = eval_drafts.load_results(
        eval_drafts.write_results(_document(fixture_ids=["m"]), tmp_path / "o.json")
    )
    with pytest.raises(eval_drafts.ResultsFileError, match="new baseline"):
        eval_drafts.compare(other, baseline, 0.05)
    drafts, _ = _records()
    drafts[0]["error"] = "llm.error"
    failed = eval_drafts.load_results(
        eval_drafts.write_results(_document(drafts=drafts), tmp_path / "f.json")
    )
    with pytest.raises(eval_drafts.ResultsFileError, match="The run has 1 record"):
        eval_drafts.compare(failed, baseline, 0.05)
    with pytest.raises(eval_drafts.ResultsFileError, match="The baseline has 1 record"):
        eval_drafts.compare(baseline, failed, 0.05)


# --- Round 1's fixes ----------------------------------------------------------------------------


def test_two_foods_of_one_name_pair_with_their_own_grams():
    """Oats 80 g and 30 g expected, cards in the other order: both found, grams right."""
    expected = [eval_drafts.ExpectedFood((OATS,), 80.0), eval_drafts.ExpectedFood((OATS,), 30.0)]
    cards = [_food_card(OATS, 30.0), _food_card(OATS, 80.0)]
    score = eval_drafts.score_message(_message(foods=expected), cards)["food"]
    assert score == eval_drafts.KindScore(expected=2, drafted=2, found=2, values_right=2)


def test_a_food_with_two_accepted_names_leaves_the_shared_one_to_the_other():
    """Names (oats, chicken) and (oats,), cards oats and chicken: both found, not one."""
    expected = [
        eval_drafts.ExpectedFood((OATS, CHICKEN), None),
        eval_drafts.ExpectedFood((OATS,), None),
    ]
    cards = [_food_card(OATS, None), _food_card(CHICKEN, None)]
    score = eval_drafts.score_message(_message(foods=expected), cards)["food"]
    assert (score.found, score.values_right) == (2, 2)


@pytest.mark.parametrize("outcome", eval_drafts.DRAFT_NO_CALL_OUTCOMES)
def test_a_draft_run_that_ended_before_the_model_is_an_error(outcome):
    """No consent, no profile, nothing read: an error code and no time, so the check refuses."""
    record = eval_drafts.draft_record(
        _message(), 1, outcome=outcome, refused=False, cards=[], seconds=1.0
    )
    assert (record["error"], record["seconds"]) == (f"draft.{outcome}", None)


def test_a_dish_ask_with_no_model_call_is_an_error():
    """The daily limit or no consent: model_calls 0 gives an error; a made call does not."""
    common = {"outcome": "nothing", "error": None, "seconds": 1.0, "passed": 0, "dropped": 0}
    limited = eval_drafts.dish_record("lunch", 1, note="daily_limit", model_calls=0, **common)
    assert limited["error"] == "dish.daily_limit"
    empty = eval_drafts.dish_record("lunch", 1, note="all_dropped", model_calls=1, **common)
    assert empty["error"] is None


def test_a_rate_lost_where_the_baseline_had_one_fails(tmp_path):
    """The dish model names no dish at all: the pass rate is None against 0.8333, below."""
    _, dishes = _records()
    for dish in dishes:
        dish["passed"] = dish["dropped"] = 0
    results = eval_drafts.load_results(
        eval_drafts.write_results(_document(dishes=dishes), tmp_path / "r.json")
    )
    baseline = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "b.json"))
    comparison = eval_drafts.compare(results, baseline, 0.05)
    assert comparison.below == ("dish_pass_rate",)
    assert any("dish_pass_rate: none" in line for line in comparison.lines)
    # The other way round, a rate the baseline lacks, is printed and not compared.
    reverse = eval_drafts.compare(baseline, results, 0.05)
    assert "dish_pass_rate" not in reverse.below
    assert any("baseline none" in line for line in reverse.lines)


def test_fixture_ids_that_are_not_text_are_refused(tmp_path):
    """A hand-edited ID list with a number: ResultsFileError (exit 2), not a TypeError."""
    path = eval_drafts.write_results(_document(fixture_ids=[1, "m"]), tmp_path / "r.json")
    with pytest.raises(eval_drafts.ResultsFileError, match="fixture IDs"):
        eval_drafts.load_results(path)


# --- Round 2's fixes ----------------------------------------------------------------------------


def test_stray_cards_of_a_kind_no_message_expects_may_go_away(tmp_path):
    """The baseline drafted a stray workout (precision 0.0); a run with none is not below."""
    drafts, _ = _records()
    drafts[0]["kinds"]["workout"]["drafted"] = 1
    baseline = eval_drafts.load_results(
        eval_drafts.write_results(_document(drafts=drafts), tmp_path / "b.json")
    )
    results = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "r.json"))
    comparison = eval_drafts.compare(results, baseline, 0.05)
    assert comparison.below == ()
    assert any("workout_precision: none, no entry" in line for line in comparison.lines)
    assert any("workout_recall: none in either" in line for line in comparison.lines)


def test_a_dish_ask_that_ended_in_an_error_has_no_time():
    """As a draft's, an error's time is left out, so the median measures calls only."""
    common = {"outcome": "nothing", "seconds": 0.01, "passed": 0, "dropped": 0}
    record = eval_drafts.dish_record(
        "lunch", 1, note="", error="llm.error", model_calls=1, **common
    )
    assert record["seconds"] is None
    measured = eval_drafts.dish_record("lunch", 1, note="", error=None, model_calls=1, **common)
    summary = eval_drafts.summarise([], [record, measured])
    assert summary["first_dishes_seconds"] == {"median": 0.01, "max": 0.01}


# --- Round 3's fixes ----------------------------------------------------------------------------


def test_a_changed_fixture_under_the_same_ids_cannot_be_compared(tmp_path):
    """Same message IDs, another fixture file (a message's entries changed): a new baseline."""
    baseline = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "b.json"))
    changed = eval_drafts.load_results(
        eval_drafts.write_results(_document(fixture_sha256="1" * 64), tmp_path / "r.json")
    )
    with pytest.raises(eval_drafts.ResultsFileError, match="new or changed message"):
        eval_drafts.compare(changed, baseline, 0.05)


@pytest.mark.parametrize("fingerprint", [None, "abc", "G" * 64])
def test_a_results_file_without_a_fixture_fingerprint_is_refused(tmp_path, fingerprint):
    """A missing or malformed fingerprint: ResultsFileError (exit 2)."""
    path = eval_drafts.write_results(_document(fixture_sha256=fingerprint), tmp_path / "r.json")
    with pytest.raises(eval_drafts.ResultsFileError, match="fingerprint"):
        eval_drafts.load_results(path)


def test_stray_cards_of_a_kind_no_message_expects_where_the_baseline_had_none_fail(tmp_path):
    """The run drafts a workout no message expects (precision 0.0), the baseline none: below."""
    drafts, _ = _records()
    drafts[0]["kinds"]["workout"]["drafted"] = 1
    results = eval_drafts.load_results(
        eval_drafts.write_results(_document(drafts=drafts), tmp_path / "r.json")
    )
    baseline = eval_drafts.load_results(eval_drafts.write_results(_document(), tmp_path / "b.json"))
    comparison = eval_drafts.compare(results, baseline, 0.05)
    assert comparison.below == ("workout_precision",)
    assert any("cards no message expects" in line for line in comparison.lines)


# --- Round 4's fixes ----------------------------------------------------------------------------


def test_the_fingerprint_is_the_same_with_lf_or_crlf_line_endings(tmp_path):
    """One fixture saved with LF and with CRLF has one fingerprint; a changed entry another."""
    text = json.dumps({"messages": [_entry(), _entry(id="m02")]}, indent=2)
    lf, crlf = tmp_path / "lf.json", tmp_path / "crlf.json"
    lf.write_bytes(text.encode("utf-8"))
    crlf.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    assert lf.read_bytes() != crlf.read_bytes()
    first = eval_drafts.fixture_fingerprint(eval_drafts.load_fixture(lf, NAMES, EXERCISES))
    second = eval_drafts.fixture_fingerprint(eval_drafts.load_fixture(crlf, NAMES, EXERCISES))
    assert first == second
    assert len(first) == 64
    changed = _entry(id="m02")
    changed["expected"]["weight_kg"] = 80.0
    other = eval_drafts.fixture_fingerprint(_load(tmp_path, _entry(), changed))
    assert other != first


def test_the_fingerprint_does_not_depend_on_the_messages_order(tmp_path):
    """The same messages in another order: one fingerprint, as the check compares sorted IDs."""
    ordered = _load(tmp_path, _entry(), _entry(id="m02"))
    moved = _load(tmp_path, _entry(id="m02"), _entry())
    assert [m.id for m in ordered] != [m.id for m in moved]
    assert eval_drafts.fixture_fingerprint(ordered) == eval_drafts.fixture_fingerprint(moved)


# --- The committed fixture (O22) ----------------------------------------------------------------


def _committed_fixture():
    """Load the committed fixture with the real USDA table and exercise list (no API call)."""
    names = [food.description for food in load_food_table()]
    return eval_drafts.load_fixture(config.DRAFT_EVAL_FIXTURE_PATH, names, exercise_ids())


def test_the_committed_fixture_loads_with_the_real_table_and_exercises():
    """The owner-approved fixture still loads, so a rebuilt USDA table cannot break it unseen."""
    fixture = _committed_fixture()
    assert len(fixture) >= 20
    assert {message.language for message in fixture} == {"en", "de"}
    assert {message.guard for message in fixture} == {"pass", "refuse"}


def test_the_guard_refuses_every_refuse_message_and_passes_every_pass_message():
    """Offline: no "refuse" message would reach the model, and the guard refuses no "pass" one."""
    fixture = _committed_fixture()
    assert guard_misses(fixture) == []
    refused = [
        message.id
        for message in fixture
        if message.guard == "pass"
        and not guard.check_text(message.text, max_chars=config.MESSAGE_MAX_CHARS).allowed
    ]
    assert refused == []
