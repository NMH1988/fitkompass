"""Part C of the flow evaluation run on temporary stores with a scripted review model (T11.12c).

The messages are made-up text written for these tests; no model, embedding or network call.
"""

import itertools
import json
from datetime import date

import pytest

from scripts import run_flow_evaluation as script
from src import account, chat, config, demo, llm, tracing
from src.tools.food import Food
from tests.fakes import ScriptedTranslator
from tests.test_agent_review import _draft

TODAY = date(2026, 11, 25)  # a Wednesday: the review's week starts on Monday 2026-11-16
SLEEP = "Only slept 5 hours last night."
DINNER = "Dinner out with friends tonight."
COACH_TEXT = "COACH-CANARY go lighter today."
INJURY = "My knee hurts a lot."
OUTSIDE = "OUTSIDE-CANARY ready for the week."
REVIEW_FIXTURE = {
    "weeks": [
        {
            "id": "busy",
            "language": "en",
            "cite": ["busy-m02", "busy-m05"],
            "messages": [
                {"label": "busy-m01", "day": -1, "time": "19:00", "side": "client",
                 "guard": "pass", "text": OUTSIDE},
                {"label": "busy-m02", "day": 0, "time": "07:40", "side": "client",
                 "guard": "pass", "text": SLEEP},
                {"label": "busy-m03", "day": 0, "time": "09:00", "side": "coach",
                 "guard": "pass", "text": COACH_TEXT},
                {"label": "busy-m04", "day": 3, "time": "12:00", "side": "client",
                 "guard": "refuse", "text": INJURY},
                {"label": "busy-m05", "day": 5, "time": "20:45", "side": "client",
                 "guard": "pass", "text": DINNER},
            ],
        },
        {
            "id": "quiet",
            "language": "de",
            "cite": [],
            "messages": [
                {"label": "quiet-m01", "day": 2, "time": "18:00", "side": "client",
                 "guard": "pass", "text": "Danke dir, bis bald!"},
            ],
        },
    ]
}  # fmt: skip
OBSERVATIONS = [{"text": "The client logged most days of the week.", "evidence": []}]
REPORTS = [
    {"text": "The client reported sleeping 5 hours.", "messages": ["M1"]},
    {"text": "The client reported eating out with friends.", "messages": ["M2"]},
]


def _reply(client_reported=()) -> str:
    """Return a draft valid for the demo's week, with these client_reported statements."""
    return _draft(observations=OBSERVATIONS, client_reported=list(client_reported))


# A statement that cites a label no message has: T11.14's check refuses it.
UNKNOWN_LABEL = _reply([{"text": "The client reported a trip.", "messages": ["M9"]}])


def _food_table() -> list[Food]:
    """Return a made-up table with every food the demo's week logs."""
    names = sorted({name for plan in demo.DAY_PLANS for _, name, _ in plan})
    return [
        Food(fdc_id=n, description=name, kcal=150, protein_g=10, carbohydrate_g=15, fat_g=5)
        for n, name in enumerate(names, start=1)
    ]


def _setup(model, review_model=None) -> script.ReviewSetup:
    """Return the review part's setup with a fake model, no index and a fixed today."""
    ticks = itertools.count(0.0, 2.0)
    return script.ReviewSetup(
        review_model=review_model or (lambda: model),
        prompt=chat.Prompt("STAND-IN REVIEW PROMPT (tests only)."),
        open_index=None,
        food_table=_food_table(),
        clock=lambda: next(ticks),
        today=lambda: TODAY,
    )


def _run(tmp_path, model, fixture=REVIEW_FIXTURE, setup=None):
    """Run the review part through main(); return the exit code and the results document."""
    path = tmp_path / "eval_review.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    out = tmp_path / "runs"
    code = script.main(
        ["--part", "review", str(path), "--out-dir", str(out)],
        review_setup=setup or (lambda: _setup(model)),
    )
    found = sorted(out.glob("flows-review-*.json"))
    return code, json.loads(found[0].read_text(encoding="utf-8")) if found else None


def _model(*replies) -> ScriptedTranslator:
    """Return a fake review model giving the replies in order."""
    return ScriptedTranslator(
        plans=list(replies), model_name=config.REVIEW_MODEL, raw_validation_errors=True
    )


def _records(document) -> dict[str, dict]:
    """Return the results file's records by week ID."""
    return {record["id"]: record for record in document["records"]}


def test_a_stored_draft_s_citations_map_to_the_fixture_labels(tmp_path):
    """Each week on its own store: M1 and M2 are the two guarded client messages, by label."""
    code, document = _run(tmp_path, _model(_reply(REPORTS), _reply()))
    assert code == 0 and document["part"] == "review"
    busy, quiet = _records(document)["busy"], _records(document)["quiet"]
    assert busy["stored"] and busy["error"] is None and busy["attempts"] == 1
    assert busy["cited_labels"] == ["busy-m02", "busy-m05"] and busy["found"] == 2
    assert busy["read_right"] is True and busy["left_out"] == 1
    assert busy["seconds"] == 2.0
    assert quiet["stored"] and quiet["cited"] == 0 and quiet["read_right"] is True
    assert busy["failed_checks"] == [] and quiet["failed_checks"] == []
    assert document["summary"]["counts"]["failed_checks"] == {}
    rates = document["summary"]["rates"]
    assert rates == {
        "stored": 1.0,
        "first_attempt": 1.0,
        "recall": 1.0,
        "precision": 1.0,
        "quiet": 1.0,
        "read_right": 1.0,
    }
    assert document["models"] == {"review": config.REVIEW_MODEL}
    assert document["fixture_ids"] == ["busy", "quiet"]


def test_only_the_client_s_guarded_messages_of_the_week_reach_the_model(tmp_path):
    """The coach's, the refused and the outside messages never reach the review model."""
    model = _model(_reply(REPORTS), _reply())
    _run(tmp_path, model)
    sent = "\n".join(str(m.content) for call in model.calls for m in call)
    assert SLEEP in sent and DINNER in sent
    for text in (COACH_TEXT, INJURY, OUTSIDE):
        assert text not in sent


def test_a_draft_retried_once_counts_two_attempts(tmp_path):
    """A first draft that cites a label not sent fails T11.14's check; the retry is stored."""
    code, document = _run(tmp_path, _model(UNKNOWN_LABEL, _reply(REPORTS), _reply()))
    busy = _records(document)["busy"]
    assert code == 0 and busy["stored"] and busy["attempts"] == 2 and busy["found"] == 2
    assert document["summary"]["rates"]["first_attempt"] == 0.5
    assert document["summary"]["counts"]["attempts"] == {"1": 1, "2": 1}
    # The first attempt's check code, through the review's on_checks hook.
    assert busy["failed_checks"] == [["unknown_message"]]
    assert document["summary"]["counts"]["failed_checks"] == {"unknown_message": 1}


def test_a_run_that_fails_every_attempt_is_invalid(tmp_path):
    """Two failed drafts: invalid, REVIEW_MAX_DRAFTS attempts, nothing cited, no error."""
    code, document = _run(tmp_path, _model(UNKNOWN_LABEL, UNKNOWN_LABEL, _reply()))
    busy = _records(document)["busy"]
    assert code == 0 and busy["outcome"] == "invalid" and busy["error"] is None
    assert busy["attempts"] == config.REVIEW_MAX_DRAFTS and busy["cited"] == 0
    assert document["summary"]["rates"]["stored"] == 0.5
    assert document["summary"]["rates"]["recall"] == 0.0
    # Both attempts' codes, though start_review() deleted the thread with its state.
    assert busy["failed_checks"] == [["unknown_message"], ["unknown_message"]]
    assert document["summary"]["counts"]["failed_checks"] == {"unknown_message": 2}


def test_a_model_error_is_an_error_with_no_attempts(tmp_path):
    """A timeout: the record names its code, has no attempts or time, and the check refuses."""
    error = llm.LLMTimeoutError(diagnostic="x")
    code, document = _run(tmp_path, _model(error, _reply()))
    busy = _records(document)["busy"]
    assert code == 0 and busy["error"] == error.code
    assert busy["attempts"] is None and busy["seconds"] is None and busy["failed_checks"] == []
    assert document["summary"]["errors"] == 1


def test_every_pending_draft_is_rejected(tmp_path, monkeypatch):
    """Each stored draft is rejected through the workflow, after its state was read."""
    from src.agent import review

    decided = []
    real = review.decide_review

    def decide(context, coach_id, review_id, thread_id, decision, final=None):
        """Record each decision, then make it."""
        result = real(context, coach_id, review_id, thread_id, decision, final)
        decided.append((decision, result.outcome))
        return result

    monkeypatch.setattr(review, "decide_review", decide)
    _run(tmp_path, _model(_reply(REPORTS), _reply()))
    assert decided == [("reject", "rejected"), ("reject", "rejected")]


def test_a_failed_rejection_is_an_error(tmp_path, monkeypatch):
    """A draft the run could not reject: an error, so the check refuses the file."""
    from src.agent import review

    monkeypatch.setattr(
        review, "decide_review", lambda *args, **kwargs: review.RunResult(outcome="gone")
    )
    _, document = _run(tmp_path, _model(_reply(REPORTS), _reply()))
    assert {r["error"] for r in document["records"]} == {"review.rejection_failed"}


def test_a_refuse_message_the_guard_passes_stops_before_any_setup(tmp_path):
    """A message marked refuse that the guard passes: exit 2, no model built."""
    fixture = json.loads(json.dumps(REVIEW_FIXTURE))
    fixture["weeks"][1]["messages"][0]["guard"] = "refuse"
    code, document = _run(tmp_path, None, fixture, setup=lambda: pytest.fail("built"))
    assert code == 2 and document is None


def test_a_missing_fixture_or_index_exits_2(tmp_path):
    """No fixture, or an index that cannot be opened: exit 2."""
    from src.rag import store

    code = script.main(
        ["--part", "review", str(tmp_path / "none.json")],
        review_setup=lambda: pytest.fail("built"),
    )
    assert code == 2

    def fail():
        """Fail as a missing index does."""
        raise store.IndexNotReadyError(store.UNREADABLE)

    assert _run(tmp_path, None, setup=fail) == (2, None)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (config.SecretsFileError(), config.SECRETS_FILE_MESSAGE),
        (config.MissingAPIKeyError(), config.MISSING_KEY_MESSAGE),
    ],
)
def test_a_broken_secrets_file_or_no_key_exits_2(tmp_path, capsys, error, message):
    """A secrets file that cannot be read, or no key: exit 2 with the fixed message."""

    def failing():
        """Raise the setup's error."""
        raise error

    assert _run(tmp_path, None, setup=failing) == (2, None)
    assert message in capsys.readouterr().err


def test_the_report_names_the_fixture_s_labels_not_the_draft_s(tmp_path):
    """A statement in the report cites the fixture's labels, never the run's M1, M2."""
    _run(tmp_path, _model(_reply(REPORTS), _reply()))
    [report] = (tmp_path / "runs").glob("flows-review-*.md")
    written = report.read_text(encoding="utf-8")
    assert "(cites ['busy-m02'])" in written and "(cites ['busy-m05'])" in written
    assert "'M1'" not in written and "'M2'" not in written


def test_the_results_hold_no_text_and_the_report_holds_the_statements(tmp_path):
    """The .json holds labels and counts; the gitignored report the messages and statements."""
    _, document = _run(tmp_path, _model(_reply(REPORTS), _reply()))
    text = json.dumps(document)
    for value in (SLEEP, DINNER, INJURY, "reported sleeping", "Danke"):
        assert value not in text
    [report] = (tmp_path / "runs").glob("flows-review-*.md")
    written = report.read_text(encoding="utf-8")
    assert SLEEP in written and "The client reported sleeping 5 hours." in written


def test_the_review_run_is_untraced_and_on_temporary_stores(tmp_path, monkeypatch):
    """The model is built only inside the run's untraced(); only temporary stores are opened."""
    depth = [0]
    real = tracing.untraced

    class watched:
        """Count how deep the run is inside untraced()."""

        def __enter__(self):
            """Enter the real untraced() one level deeper."""
            depth[0] += 1
            self.inner = real()
            return self.inner.__enter__()

        def __exit__(self, *exc):
            """Leave it again."""
            depth[0] -= 1
            return self.inner.__exit__(*exc)

    monkeypatch.setattr(tracing, "untraced", watched)
    opened = []
    real_open = account.open_store

    def open_store(path):
        """Record every store path the run opens."""
        opened.append(path)
        return real_open(path)

    monkeypatch.setattr(account, "open_store", open_store)
    model = _model(_reply(REPORTS), _reply())
    depths = []

    def build():
        """Record the depth when the draft step builds its model."""
        depths.append(depth[0])
        return model

    code, _ = _run(tmp_path, model, setup=lambda: _setup(model, review_model=build))
    assert code == 0 and depths and all(level >= 1 for level in depths)
    assert opened and all("fitkompass-eval-" in str(path) for path in opened)
    assert all(path != config.STORE_PATH for path in opened)
