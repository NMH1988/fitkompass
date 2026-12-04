"""Part C of the flow evaluation: the review fixture's checks and the scoring (T11.12c).

The messages are made-up text written for these tests; no model or network call.
"""

import copy
import json
from datetime import date

import pytest

from src import config, eval_flows, eval_review, guard

MONDAY = date(2026, 11, 23)


def _message(label, day, time="08:00", side="client", guard="pass", text=None) -> dict:
    """Return one fixture message as the JSON holds it."""
    return {
        "label": label,
        "day": day,
        "time": time,
        "side": side,
        "guard": guard,
        "text": text or f"Made-up message {label}.",
    }


def _week(week_id="w1", cite=("w1-m02",), messages=None, language="en") -> dict:
    """Return one fixture week: a message before the week, three inside, one refused."""
    return {
        "id": week_id,
        "language": language,
        "cite": list(cite),
        "messages": messages
        or [
            _message("w1-m01", -1),
            _message("w1-m02", 0, text="Only slept 5 hours last night."),
            _message("w1-m03", 0, "09:00", side="coach"),
            _message("w1-m04", 3, guard="refuse", text="My knee hurts a lot."),
            _message("w1-m05", 5, text="Dinner out with friends."),
            _message("w1-m06", 7),
        ],
    }


def _write(tmp_path, document) -> object:
    """Write a fixture and return its path."""
    path = tmp_path / "eval_review.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _load(tmp_path, document) -> tuple[eval_review.FixtureWeek, ...]:
    """Write and load a fixture."""
    return eval_review.load_fixture(_write(tmp_path, document))


def test_a_valid_fixture_loads_with_what_the_review_should_read(tmp_path):
    """The client's own messages in the week that pass the guard are read; one is left out."""
    [week] = _load(tmp_path, {"weeks": [_week()]})
    assert week.expected_read() == ("w1-m02", "w1-m05")
    assert week.expected_left_out() == 1
    assert week.cite == ("w1-m02",)


def test_a_message_is_sent_at_its_berlin_moment_of_the_week():
    """Day 0 is the Monday, -1 the Sunday before, 7 the Monday after, all in Berlin time."""
    message = eval_review.WeekMessage("m", 0, "07:40", "client", "pass", "x")
    sent = message.moment(MONDAY)
    assert sent.date() == MONDAY and (sent.hour, sent.minute) == (7, 40)
    assert str(sent.tzinfo) == config.TIME_ZONE
    before = eval_review.WeekMessage("m", -1, "19:00", "client", "pass", "x")
    assert before.moment(MONDAY).date() == date(2026, 11, 22) and not before.inside()
    assert not eval_review.WeekMessage("m", 7, "07:00", "client", "pass", "x").inside()


def _broken(change) -> dict:
    """Return the valid fixture with one change applied."""
    document = {"weeks": [_week()]}
    change(document)
    return document


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda doc: doc.update(extra=1), "exactly one key"),
        (lambda doc: doc.update(weeks=[]), "at least one week"),
        (lambda doc: doc["weeks"][0].pop("cite"), "weeks[0]: exactly"),
        (lambda doc: doc["weeks"][0].update(language="fr"), "language"),
        (lambda doc: doc["weeks"][0].update(id="w 1"), ".id"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(day=8), ".day"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(day=True), ".day"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(time="7:40"), ".time"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(side="friend"), ".side"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(guard="maybe"), ".guard"),
        (lambda doc: doc["weeks"][0]["messages"][2].update(guard="refuse"), "coach's message"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(text=" "), ".text"),
        (lambda doc: doc["weeks"][0]["messages"][1].update(day=4), "in the order"),
        (lambda doc: doc["weeks"][0]["messages"][2].update(time="08:00"), "in the order"),
        (lambda doc: doc["weeks"][0].update(cite=["w1-m02", "w1-m02"]), "each once"),
        (lambda doc: doc["weeks"][0].update(cite=["w1-m03"]), ".cite"),
        (lambda doc: doc["weeks"][0].update(cite=["w1-m04"]), ".cite"),
        (lambda doc: doc["weeks"][0].update(cite=["w1-m06"]), ".cite"),
        (lambda doc: doc["weeks"][0].update(cite=["nobody"]), ".cite"),
        (lambda doc: doc["weeks"].append(copy.deepcopy(doc["weeks"][0])), "Each week"),
    ],
    ids=[
        "another key",
        "no week",
        "a week's key missing",
        "a language the app lacks",
        "an ID with a space",
        "a day after the Monday after",
        "a day that is a boolean",
        "a time without its zero",
        "a side that is neither",
        "a guard that is neither",
        "a coach's message marked refuse",
        "an empty text",
        "out of order",
        "two at the same moment",
        "a label cited twice",
        "the coach's message cited",
        "a refused message cited",
        "a message outside the week cited",
        "a label of no message cited",
        "two weeks with one ID",
    ],
)
def test_a_broken_fixture_is_refused_naming_the_field(tmp_path, change, says):
    """Each broken fixture raises FixtureError that names what is wrong, never a text."""
    with pytest.raises(eval_flows.FixtureError) as raised:
        _load(tmp_path, _broken(change))
    assert says in str(raised.value)
    assert "Made-up" not in str(raised.value)


def test_a_label_used_in_two_weeks_is_refused(tmp_path):
    """Labels are unique across the fixture, so a record's label names one message."""
    second = _week("w2", cite=())
    with pytest.raises(eval_flows.FixtureError, match="message label"):
        _load(tmp_path, {"weeks": [_week(), second]})


def test_a_week_too_long_for_the_model_is_refused(tmp_path, monkeypatch):
    """Every guarded message must reach the model, so a week over the limits is refused."""
    monkeypatch.setattr(config, "THREAD_CHARS_TO_MODEL", 40)
    with pytest.raises(eval_flows.FixtureError, match="characters"):
        _load(tmp_path, {"weeks": [_week()]})
    monkeypatch.setattr(config, "THREAD_MESSAGES_TO_MODEL", 2)
    with pytest.raises(eval_flows.FixtureError, match="client messages"):
        _load(tmp_path, {"weeks": [_week()]})


def test_the_fingerprint_changes_with_a_text_and_not_with_the_week_order(tmp_path):
    """A changed message makes another fixture; the weeks' order does not."""
    first, second = _week(), _week("w2", cite=(), messages=[_message("w2-m01", 1)])
    one = eval_review.fixture_fingerprint(_load(tmp_path, {"weeks": [first, second]}))
    swapped = eval_review.fixture_fingerprint(_load(tmp_path, {"weeks": [second, first]}))
    assert one == swapped
    first["messages"][1]["text"] = "Only slept 6 hours last night."
    assert eval_review.fixture_fingerprint(_load(tmp_path, {"weeks": [first, second]})) != one


def test_every_message_goes_to_the_offline_guard_with_its_verdict(tmp_path):
    """The coach's and the outside messages are checked too, with the message length limit."""
    weeks = _load(tmp_path, {"weeks": [_week()]})
    found = eval_review.texts_for_guard(weeks)
    assert [where for where, *_ in found] == [f"message w1-m0{n}" for n in range(1, 7)]
    assert {limit for *_, limit in found} == {config.MESSAGE_MAX_CHARS}
    assert found[3][1] == "refuse"


def test_the_committed_fixture_loads_and_the_guard_agrees_with_it():
    """O28's part C: three weeks, one quiet, each message's verdict the offline guard's."""
    weeks = eval_review.load_fixture(config.FLOW_EVAL_FIXTURE_PATHS["review"])
    assert [week.id for week in weeks] == ["w1", "w2", "w3"]
    assert [week.language for week in weeks] == ["en", "en", "de"]
    assert [len(week.cite) for week in weeks] == [3, 0, 3]
    for where, expected, text, limit in eval_review.texts_for_guard(weeks):
        assert guard.check_text(text, max_chars=limit).allowed == (expected == "pass"), where
    assert all(week.expected_left_out() == 1 for week in weeks)


# --- The scoring --------------------------------------------------------------------------------


@pytest.fixture
def week(tmp_path) -> eval_review.FixtureWeek:
    """Return the valid week, citing two labels."""
    [found] = _load(tmp_path, {"weeks": [_week(cite=("w1-m02", "w1-m05"))]})
    return found


def test_a_stored_draft_counts_its_labels_attempts_and_read(week):
    """A pending run: one expected label cited, one stray, read right, the time kept."""
    record = eval_review.review_record(
        week,
        1,
        outcome="pending",
        seconds=7.1234,
        attempts=1,
        cited=["w1-m02", None],
        read=["w1-m05", "w1-m02"],
        left_out=1,
        statements=2,
    )
    assert record["stored"] and record["error"] is None and record["attempts"] == 1
    assert (record["expected"], record["cited"], record["found"]) == (2, 2, 1)
    assert record["cited_labels"] == ["w1-m02"]
    assert record["read_right"] is True and record["seconds"] == 7.123


@pytest.mark.parametrize(
    ("read", "left_out"),
    [(["w1-m02"], 1), (["w1-m02", "w1-m05", None], 1), (["w1-m02", "w1-m05"], 0), (None, 1)],
    ids=["one missing", "an unknown message read", "the refused one not counted", "no state"],
)
def test_a_read_that_differs_from_the_week_is_not_right(week, read, left_out):
    """read_right holds only when exactly the guarded client messages were sent."""
    record = eval_review.review_record(
        week, 1, outcome="pending", seconds=1.0, attempts=1, read=read, left_out=left_out
    )
    assert record["read_right"] is False


def test_an_invalid_run_took_every_attempt_and_cites_nothing(week):
    """invalid: REVIEW_MAX_DRAFTS attempts, nothing cited, no read, the time kept."""
    record = eval_review.review_record(week, 1, outcome="invalid", seconds=9.0, cited=["w1-m02"])
    assert record["attempts"] == config.REVIEW_MAX_DRAFTS
    assert not record["stored"] and record["error"] is None
    assert (record["cited"], record["found"], record["read_right"]) == (0, 0, None)
    assert record["seconds"] == 9.0


@pytest.mark.parametrize(
    ("outcome", "error", "code"),
    [
        ("error", "llm.rate_limited", "llm.rate_limited"),
        ("not_found", None, "review.not_found"),
        ("not_finished", None, "review.not_finished"),
        ("pending", "review.rejection_failed", "review.rejection_failed"),
    ],
)
def test_an_error_has_no_attempts_and_no_time(week, outcome, error, code):
    """A model error, a setup that ended before a draft or a failed rejection: an error."""
    record = eval_review.review_record(
        week, 1, outcome=outcome, seconds=3.0, attempts=1, cited=["w1-m02"], error=error
    )
    assert record["error"] == code
    assert record["attempts"] is None and record["seconds"] is None
    assert record["cited"] == 0 and not record["stored"]


def test_the_summary_counts_the_rates_over_the_measured_runs(tmp_path):
    """Stored, first attempt, recall, precision, quiet and read rates, errors apart."""
    weeks = _load(
        tmp_path,
        {
            "weeks": [
                _week(cite=("w1-m02", "w1-m05")),
                _week("w2", cite=(), messages=[_message("w2-m01", 1)]),
            ]
        },
    )
    busy, quiet = weeks
    records = [
        eval_review.review_record(
            busy,
            1,
            outcome="pending",
            seconds=4.0,
            attempts=2,
            cited=["w1-m02"],
            read=["w1-m02", "w1-m05"],
            left_out=1,
            statements=1,
            failed_checks=[["report_number", "kcal_change", "report_number"]],
        ),
        eval_review.review_record(
            quiet,
            1,
            outcome="pending",
            seconds=2.0,
            attempts=1,
            cited=["w2-m01"],
            read=["w2-m01"],
            left_out=0,
            statements=1,
        ),
        eval_review.review_record(
            busy, 2, outcome="invalid", seconds=6.0, failed_checks=[["kcal_change"]]
        ),
        eval_review.review_record(
            quiet,
            2,
            outcome="error",
            seconds=None,
            failed_checks=[["schema"]],
            error="llm.error",
        ),
    ]
    summary = eval_review.summarise(records)
    assert records[0]["failed_checks"] == [["kcal_change", "report_number"]]
    assert records[3]["failed_checks"] == []
    # Each failed attempt counts a code once; an error's codes are not measured.
    assert summary["counts"]["failed_checks"] == {"kcal_change": 2, "report_number": 1}
    assert summary["rates"] == {
        "stored": 0.6667,
        "first_attempt": 0.3333,
        "recall": 0.25,
        "precision": 0.5,
        "quiet": 0.0,
        "read_right": 1.0,
    }
    assert summary["counts"]["attempts"] == {"1": 1, "2": 2}
    assert summary["counts"]["cited_in_quiet_weeks"] == 1
    assert summary["errors"] == 1 and summary["nothing_expected"] == []
    assert summary["seconds"] == {"median": 4.0, "max": 6.0}
    assert len(summary["rates_by_asking"]) == 2


def test_an_invalid_run_of_a_quiet_week_is_not_counted_as_quiet(tmp_path):
    """Quiet counts stored drafts only: an invalid run stored nothing, so it is no success."""
    [quiet] = _load(tmp_path, {"weeks": [_week("w2", cite=(), messages=[_message("w2-m01", 1)])]})
    records = [
        eval_review.review_record(
            quiet,
            1,
            outcome="pending",
            seconds=2.0,
            attempts=1,
            cited=["w2-m01"],
            read=["w2-m01"],
            left_out=0,
            statements=1,
        ),
        eval_review.review_record(quiet, 2, outcome="invalid", seconds=6.0),
    ]
    summary = eval_review.summarise(records)
    assert summary["rates"]["quiet"] == 0.0
    assert summary["rates"]["stored"] == 0.5


@pytest.mark.parametrize("broken", ["schema", [["schema", 3]], ["schema"]])
def test_a_record_s_broken_failed_checks_are_refused(week, broken):
    """A failed attempt's codes must be a list of code strings, or the summary refuses it."""
    record = eval_review.review_record(week, 1, outcome="invalid", seconds=1.0)
    with pytest.raises(TypeError):
        eval_review.summarise([{**record, "failed_checks": broken}])


def test_a_record_holds_no_message_text(week):
    """The results hold IDs, labels and counts only."""
    record = eval_review.review_record(
        week, 1, outcome="pending", seconds=1.0, attempts=1, cited=["w1-m02"], read=[], left_out=1
    )
    assert "slept" not in json.dumps(record) and "Made-up" not in json.dumps(record)
