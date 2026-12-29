"""The weekly review workflow (T9.16, D17): each node and edge, with fake models and a real store.

AC-21, AC-22 (access at every step), AC-27, AC-28 (pending before the pause), AC-29 (decisions),
AC-30 (a model error saves nothing), AC-34 (threads deleted), AC-35 (the checks on edits).
"""

import io
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

import httpx2
import openai
import pydantic
import pytest

from src import account, chat, config, llm, observability
from src import weekly_review as wr
from src.agent import review, review_threads
from src.rag.retriever import RetrievedChunk, chunk_key
from src.rag.store import IndexNotReadyError
from src.store import (
    access,
    meal_plans,
    my_data,
    questions,
    records,
    reviews,
    suggestions,
    users,
)
from tests import store_world as world
from tests.fakes import ScriptedTranslator, fake_server_model

ARCHITECTURE = Path(__file__).resolve().parents[1] / "docs" / "ARCHITECTURE.md"
MONDAY = date(2026, 10, 26)  # world.DAY's week: one meal, one weight, one squat session
TODAY = date(2026, 11, 5)
PROMPT = "STAND-IN REVIEW PROMPT (tests only; the owner writes the real one, O15)."
TRAINING_TEXT = (
    "Made-up text: trained adults in these studies did 10 to 20 sets per muscle group per week."
)


def _draft(**changes) -> str:
    """Return a draft as the model's JSON reply: valid for the world's week unless changed."""
    body = {
        "observations": [{"text": "The client logged 1 of 7 days.", "evidence": []}],
        "hypotheses": [],
        "recommendations": [
            {
                "kind": "nutrition",
                "text": "Log every day next week.",
                "evidence": [],
                "model_suggestion": True,
                "direction": None,
                "source_range": None,
                "population": None,
                # Strict mode sends every field, so a real reply always holds both (T10.2).
                "target_kcal": None,
                "kcal_change": None,
            }
        ],
        # Strict mode sends this too; empty when no message reached the model (T11.14).
        "client_reported": [],
    }
    body.update(changes)
    return json.dumps(body)


DIAGNOSIS = _draft(hypotheses=[{"text": "Possible eating disorder.", "evidence": []}])


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store and return its relationship IDs."""
    return world.build(store_conn)


def _model(*replies) -> ScriptedTranslator:
    """Return a fake review model that gives the replies in order and records each request."""
    # A reply the schema refuses raises the SDK's ValidationError, as the real client does.
    return ScriptedTranslator(
        plans=list(replies), model_name=config.REVIEW_MODEL, raw_validation_errors=True
    )


def _context(model=None, **changes) -> review.ReviewContext:
    """Return a run's context on the test's store, with a fake model and no index."""
    fake = model if model is not None else _model(_draft())
    values = {
        "store_path": config.STORE_PATH,
        "chat_model": lambda: fake,
        "open_index": None,
        "prompt": chat.Prompt(PROMPT),
        "today": TODAY,
        **changes,
    }
    return review.ReviewContext(**values)


def _start(context, coach=world.COACH_A, client=world.SHARED, monday=MONDAY, language="en"):
    """Start a review run and return its result."""
    return review.start_review(context, coach, client, monday, language)


def _stored(conn):
    """Return every review row as a dict, oldest first, its sealed draft and final opened."""
    rows = conn.execute("SELECT * FROM ai_reviews ORDER BY id")
    return [world.opened(conn, "ai_reviews", row) for row in rows]


# A run's thread ID is a random UUID, which can hold a numeric canary's digits by chance, so the
# canary search leaves it out and pins its form instead: a write that put text there would fail.
THREAD_ID = re.compile(r"review-[0-9a-f]{32}")


def _stored_searched(conn) -> str:
    """Return every review row as JSON text to search for canaries, the thread ID left out."""
    rows = _stored(conn)
    for row in rows:
        thread_id = row.pop("thread_id")
        assert thread_id is None or THREAD_ID.fullmatch(thread_id), thread_id
    return json.dumps(rows)


def _threads() -> set[str]:
    """Return every thread in the test store's checkpointer file."""
    with review_threads.open_saver(config.STORE_PATH) as saver:
        return {c.config["configurable"]["thread_id"] for c in saver.list(None)}


def _revoke(conn, relationships, scope, on=False):
    """Turn a scope off (or on again) for the shared client."""
    users.set_consent(conn, world.SHARED, relationships[world.SHARED], scope, on)


def _pending(conn) -> dict:
    """Return the coach's one pending review of the shared client."""
    [row] = [
        r
        for r in reviews.list_reviews(conn, world.COACH_A, world.SHARED)
        if r["status"] == "PENDING_REVIEW"
    ]
    return row


def test_a_run_without_its_prompt_is_refused_before_anything_runs(store_conn, relationships):
    """A start context with no prompt is a caller's bug: no model call, review or thread (T10.4)."""
    model = _model(_draft())
    with pytest.raises(ValueError, match="needs its prompt"):
        _start(_context(model, prompt=None))
    assert model.calls == [] and _stored(store_conn) == [] and _threads() == set()


def test_a_run_saves_a_pending_review_and_waits_for_the_coach(store_conn, relationships):
    """The draft is saved as PENDING_REVIEW with its scopes and thread before the pause (AC-28)."""
    model = _model(_draft())
    result = _start(_context(model))
    assert result.outcome == "pending" and result.errors == ()
    [row] = _stored(store_conn)
    assert (row["id"], row["status"], row["final"]) == (result.review_id, "PENDING_REVIEW", None)
    assert row["model_version"] == config.REVIEW_MODEL
    # The version of the prompt the model received (T10.4).
    assert row["prompt_version"] == chat.prompt_version(model.calls[0][0].content)
    assert row["prompt_version"] == chat.prompt_version(PROMPT)
    draft = json.loads(row["draft"])
    assert draft["language"] == "en" and draft["observations"][0]["text"].startswith("The client")
    assert _pending(store_conn)["scopes"] == ["nutrition", "training", "body"]
    assert _threads() == {row["thread_id"]}
    # The draft is on a client from build_chat_model's settings with structured output only.
    assert model.structured_kwargs == [{"method": "json_schema", "include_raw": True}]


def test_the_model_gets_aggregates_for_the_client_and_never_a_name(store_conn, relationships):
    """The messages hold the week's numbers and "the client"; no name, ID or food (AC-26)."""
    model = _model(_draft())
    _start(_context(model))
    [messages] = model.calls
    assert messages[0].content == PROMPT
    text = messages[1].content
    assert "<metrics>" in text and "<sources>" in text and "<language>\nen\n</language>" in text
    assert '"the_client": "the client"' in text
    assert '"logged_days": 1' in text and '"latest_weight_kg": 87.3' in text
    for secret in (world.SHARED, world.COACH_A, "Coach A", "Oats", str(world.HEIGHT)):
        assert secret not in text


def test_suggested_foods_and_their_share_never_reach_the_review_s_model(store_conn, relationships):
    """T9.34: a canary list and an item logged from it in the week are in no message or review."""
    suggestions.add_client_suggestions(
        store_conn,
        world.COACH_A,
        world.SHARED,
        [suggestions.SuggestedFood("lunch", 4242, "CANARY-FOOD suggested", 66.6)],
    )
    [item] = suggestions.current_suggestions(store_conn, world.SHARED, world.SHARED)["items"]
    records.add_meal_item(
        store_conn,
        world.SHARED,
        consumed_on=MONDAY,
        meal="lunch",
        fdc_id=4242,
        food_name="CANARY-FOOD suggested",
        grams=66.6,
        kcal=432.1,
        protein_g=20.0,
        carbohydrate_g=50.0,
        fat_g=10.0,
        fiber_g=None,
        suggestion_item_id=item["id"],
    )
    model = _model(_draft())
    assert _start(_context(model)).outcome == "pending"
    [messages] = model.calls
    sent = "\n".join(str(message.content) for message in messages)
    assert "<metrics>" in sent
    # The share's field names (metrics.SuggestedShare), not "suggest": the draft's own schema
    # has model_suggestion.
    for canary in ("CANARY", "66.6", "suggested_items", "energy_share", "from_suggestion"):
        assert canary not in sent, canary
        assert canary not in _stored_searched(store_conn), canary


def test_a_meal_plan_never_reaches_the_review_s_model(store_conn, relationships):
    """T11.7: a canary meal plan is in no message to the review's model and in no stored review."""
    meal_plans.add_client_meal_plan(
        store_conn,
        world.COACH_A,
        world.SHARED,
        [meal_plans.PlannedFood("dinner", 7, "CANARY-PLAN pasta", 432.1, 1777.7, 1.0, 2.0, 3.0)],
    )
    model = _model(_draft())
    assert _start(_context(model)).outcome == "pending"
    [messages] = model.calls
    sent = "\n".join(str(message.content) for message in messages)
    assert "<metrics>" in sent
    for canary in ("CANARY-PLAN", "432.1", "1777", "meal_plan"):
        assert canary not in sent, canary
        assert canary not in _stored_searched(store_conn), canary


def test_a_question_to_the_coach_never_reaches_the_review_s_model(store_conn, relationships):
    """A question and an answer under an earlier review are in no message (T9.25, AC-42)."""
    earlier = reviews.save_review(
        store_conn,
        world.COACH_A,
        world.SHARED,
        period_start=date(2026, 10, 19),
        metrics={"logged_days": 2},
        data_quality={},
        draft={"observations": ["x"]},
        model_version="m",
        prompt_version="0123456789ab",
    )
    reviews.decide_review(store_conn, world.COACH_A, earlier, "approve")
    questions.ask_question(store_conn, world.SHARED, earlier, "CANARY-QUESTION carbs at 87.3 kg?")
    questions.answer_question(store_conn, world.COACH_A, earlier, "CANARY-ANSWER eat more rice")
    model = _model(_draft())
    assert _start(_context(model)).outcome == "pending"
    [messages] = model.calls
    sent = "\n".join(str(message.content) for message in messages)
    assert "<metrics>" in sent
    assert "CANARY" not in sent
    assert "CANARY" not in _stored_searched(store_conn)


def test_a_scope_not_shared_stays_out_of_the_messages_and_the_review(store_conn, relationships):
    """With body off, no weight goes to the model and the review uses nutrition and training."""
    _revoke(store_conn, relationships, "body")
    model = _model(_draft())
    _start(_context(model))
    text = model.calls[0][1].content
    assert '"body"' not in text and "latest_weight_kg" not in text
    assert str(world.WEIGHT) not in text
    assert _pending(store_conn)["scopes"] == ["nutrition", "training"]


@pytest.mark.parametrize(
    ("coach", "client"),
    [
        (world.COACH_A, world.UNSHARED),
        (world.COACH_A, world.ENDED),
        (world.COACH_A, world.OTHERS),
        (world.COACH_A, world.MISSING),
        (world.SHARED, world.SHARED),
        (world.COACH_B, world.SHARED),
    ],
)
def test_authorise_ends_with_not_found_and_calls_no_model(store_conn, relationships, coach, client):
    """No access gives "not found" with no model call, no review and no thread (AC-21)."""
    model = _model(_draft())
    assert _start(_context(model), coach, client).outcome == "not_found"
    assert model.calls == [] and _stored(store_conn) == [] and _threads() == set()


def test_a_week_that_is_not_over_cannot_be_reviewed(store_conn, relationships):
    """The current week (its Sunday not yet past) ends with "not finished", no model call."""
    model = _model(_draft())
    result = _start(_context(model, today=date(2026, 11, 1)))
    assert result.outcome == "not_finished" and model.calls == []
    assert _start(_context(model, today=date(2026, 11, 2))).outcome == "pending"


def test_a_pending_or_approved_week_refuses_a_new_run_and_a_rejected_one_allows_it(
    store_conn, relationships
):
    """A second run of the same week ends with "exists" until the first is rejected."""
    first = _start(_context())
    model = _model(_draft())
    assert _start(_context(model)).outcome == "exists" and model.calls == []
    thread = _pending(store_conn)["thread_id"]
    review.decide_review(_context(), world.COACH_A, first.review_id, thread, "reject")
    assert _start(_context(_model(_draft()))).outcome == "pending"


def test_a_draft_that_fails_once_is_retried_with_the_failed_checks(store_conn, relationships):
    """The retry sends the fixed texts of the failed checks; the second draft is saved."""
    model = _model(DIAGNOSIS, _draft())
    assert _start(_context(model)).outcome == "pending"
    first, second = (call[1].content for call in model.calls)
    assert "<validation_errors>" not in first
    assert "<validation_errors>" in second and "medical condition or diagnosis" in second
    assert "eating disorder" not in second  # the draft's own text is never sent back


@pytest.mark.parametrize(
    "replies",
    [
        (DIAGNOSIS, DIAGNOSIS),
        (llm.InvalidReplyError(diagnostic="x"), llm.InvalidReplyError(diagnostic="x")),
        (llm.ReplyCutOffError(diagnostic="x"), DIAGNOSIS),
    ],
)
def test_two_failed_drafts_end_the_run_with_no_review(store_conn, relationships, replies):
    """After the one retry the run ends: no review, no thread, the failed checks reported."""
    model = _model(*replies)
    result = _start(_context(model))
    assert result.outcome == "invalid" and len(model.calls) == config.REVIEW_MAX_DRAFTS
    assert result.errors
    assert _stored(store_conn) == [] and _threads() == set()


FIELD_NAME = _draft(
    observations=[{"text": "The client's logged_days were 1 of 7.", "evidence": []}]
)


def test_a_draft_naming_a_metric_key_is_retried_and_a_clean_second_draft_saved(
    store_conn, relationships
):
    """A first draft that copies a field name of <metrics> is sent back once; the next is saved."""
    model = _model(FIELD_NAME, _draft())
    assert _start(_context(model)).outcome == "pending"
    second = model.calls[1][1].content
    assert wr.ERROR_TEXTS["metric_name"] in second
    assert "The client's logged_days" not in second  # the draft's own text is never sent back
    (row,) = _stored(store_conn)
    assert "logged_days were" not in row["draft"]


def test_on_checks_gets_each_attempt_s_number_and_failed_codes(store_conn, relationships):
    """The evaluation's hook sees every attempt's codes, the passing one's empty, never text."""
    seen = []
    model = _model(FIELD_NAME, _draft())
    result = _start(_context(model, on_checks=lambda attempt, codes: seen.append((attempt, codes))))
    assert result.outcome == "pending"
    assert seen == [(1, ("metric_name",)), (2, ())]


def test_on_checks_gets_both_codes_of_an_invalid_run_whose_thread_is_gone(
    store_conn, relationships
):
    """Two failed drafts: the hook got both attempts' codes, though the run's state was deleted."""
    seen = []
    model = _model(FIELD_NAME, DIAGNOSIS)
    result = _start(_context(model, on_checks=lambda attempt, codes: seen.append((attempt, codes))))
    assert result.outcome == "invalid" and _threads() == set()
    assert [attempt for attempt, _ in seen] == [1, 2]
    assert seen[0][1] == ("metric_name",) and seen[1][1] == result.errors
    assert all(isinstance(code, str) for _, codes in seen for code in codes)


def test_two_drafts_naming_a_metric_key_save_no_review(store_conn, relationships):
    """A second draft that names a field too ends the run with no review, as the other checks."""
    result = _start(_context(_model(FIELD_NAME, FIELD_NAME)))
    assert result.outcome == "invalid" and "metric_name" in result.errors
    assert _stored(store_conn) == []


LONG_TEXT = "CANARY-LONG " + "x" * config.REVIEW_TEXT_MAX_CHARS
_NUTRITION = json.loads(_draft())["recommendations"][0]
_OBSERVATION = {"text": "The client logged 1 of 7 days.", "evidence": []}


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (_draft(observations=[{"text": LONG_TEXT, "evidence": []}]), "too_long"),
        (
            _draft(recommendations=[{**_NUTRITION, "source_range": "x" * 201}]),
            "field_too_long",
        ),
        (
            _draft(recommendations=[{**_NUTRITION, "population": "x" * 201}]),
            "field_too_long",
        ),
        (_draft(observations=[{"text": "   ", "evidence": []}]), "too_long"),
        (
            _draft(
                recommendations=[
                    {**_NUTRITION, "evidence": ["S1"] * (config.REVIEW_MAX_CHUNKS + 1)}
                ]
            ),
            "too_many_labels",
        ),
        (_draft(recommendations=[{**_NUTRITION, "target_kcal": 0}]), "schema"),
        (_draft(observations=[_OBSERVATION] * (config.REVIEW_MAX_ITEMS + 1)), "too_many"),
        (llm.ReplyCutOffError(diagnostic="x"), "cut_off"),
        ("not json", "schema"),
    ],
    ids=[
        "text-too-long",
        "source-range-too-long",
        "population-too-long",
        "blank-text",
        "too-many-labels",
        "kcal-out-of-range",
        "too-many-items",
        "cut-off",
        "not-json",
    ],
)
def test_a_reply_the_schema_refuses_is_retried_with_its_cause(
    store_conn, relationships, reply, code
):
    """The retry and the result name why the reply gave no draft; the reply is never sent back."""
    model = _model(reply, _draft())
    assert _start(_context(model)).outcome == "pending"
    second = model.calls[1][1].content
    assert wr.ERROR_TEXTS[code] in second and "CANARY-LONG" not in second


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("target_kcal", config.REVIEW_TARGET_KCAL_RANGE[1] + 1),
        ("kcal_change", config.REVIEW_KCAL_CHANGE_RANGE[0] - 1),
    ],
)
def test_a_kcal_field_outside_its_bounds_through_the_real_client_is_a_schema_failure(
    store_conn, relationships, field, value
):
    """The real client's SDK refuses the reply: retried once, then invalid with code "schema"."""
    reply = _draft(recommendations=[{**_NUTRITION, field: value}])
    result = _start(_context(fake_server_model(reply, reply, model=config.REVIEW_MODEL)))
    assert result.outcome == "invalid" and result.errors == ("schema",)
    assert _stored(store_conn) == []


def test_a_too_long_text_and_a_too_long_field_are_told_apart():
    """An item's text and a training field have their own codes, as their limits differ."""
    reply = json.loads(
        _draft(
            observations=[{"text": LONG_TEXT, "evidence": []}],
            recommendations=[
                {**_NUTRITION, "direction": "x" * (config.REVIEW_FIELD_MAX_CHARS + 1)}
            ],
        )
    )
    with pytest.raises(pydantic.ValidationError) as raised:
        wr.WeeklyReview.model_validate(reply)
    assert wr.reply_errors(raised.value) == ["too_long", "field_too_long"]
    assert f"{config.REVIEW_TEXT_MAX_CHARS} characters" in wr.ERROR_TEXTS["too_long"]
    assert f"{config.REVIEW_FIELD_MAX_CHARS} characters" in wr.ERROR_TEXTS["field_too_long"]


@pytest.mark.parametrize(
    "reply",
    [
        _draft(observations=[{"text": LONG_TEXT, "evidence": []}]),
        llm.ReplyCutOffError(diagnostic="x"),
    ],
)
def test_two_replies_refused_by_the_schema_report_their_cause(store_conn, relationships, reply):
    """A run that ends on such replies reports the cause's code, not only "schema"."""
    result = _start(_context(_model(reply, reply)))
    assert result.outcome == "invalid" and result.errors
    assert "schema" not in result.errors and set(result.errors) <= {"too_long", "cut_off"}


@pytest.mark.parametrize(
    "error",
    [llm.LLMTimeoutError(diagnostic="x"), llm.ServiceUnavailableError(503, diagnostic="x")],
)
def test_a_model_error_saves_no_review_and_loses_no_log_entry(store_conn, relationships, error):
    """A timeout or outage: no review, no thread, the client's logs kept, one line (AC-30)."""
    before = records.list_meal_items(store_conn, world.SHARED, world.SHARED)
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    result = _start(_context(_model(error)))
    assert result.outcome == "error" and result.error_code == error.code
    assert _stored(store_conn) == [] and _threads() == set()
    assert records.list_meal_items(store_conn, world.SHARED, world.SHARED) == before
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert [line["event"] for line in lines] == ["llm_error"]
    assert lines[0]["code"] == error.code and lines[0]["kind"] == "weekly_review"


def _raise(error):
    """Return a function that raises the error, whatever it is called with."""

    def failing(*args, **kwargs):
        """Raise the error."""
        raise error

    return failing


def _stand_in_index() -> object:
    """Return a stand-in index, which the replaced embeddings never use."""
    return object()


def _records(conn) -> list[str]:
    """Return the store's rows as SQL lines, the audit rows of the coach's reads left out."""
    return [line for line in conn.iterdump() if '"audit_log"' not in line]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (
            openai.APITimeoutError(
                httpx2.Request("POST", "https://openrouter.ai/api/v1/embeddings")
            ),
            "llm.timeout",
        ),
        (IndexNotReadyError("The knowledge base index is missing."), "index.missing"),
    ],
    ids=["embedding", "index"],
)
def test_an_embedding_or_index_error_saves_no_review_and_names_its_code(
    store_conn, relationships, monkeypatch, error, code
):
    """The evidence search fails: the error's code, no draft, review or thread, records kept."""
    # The world's week has a squat session, so the training topic is searched (AC-30).
    if isinstance(error, IndexNotReadyError):
        open_index = _raise(error)
    else:
        # The SDK's timeout, raised by the embeddings, is mapped by llm.mapped_errors().
        monkeypatch.setattr(review, "embed_queries", _raise(error))
        open_index = _stand_in_index
    before = _records(store_conn)
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    model = _model(_draft())
    result = _start(_context(model, open_index=open_index))
    assert (result.outcome, result.error_code) == ("error", code)
    assert model.calls == []
    assert _stored(store_conn) == [] and _threads() == set()
    assert _records(store_conn) == before
    [line] = [json.loads(text) for text in stream.getvalue().splitlines()]
    assert (line["event"], line["code"], line["kind"]) == ("llm_error", code, "weekly_review")


def test_a_missing_key_ends_the_run_with_its_fixed_message(store_conn, relationships):
    """No key: the error outcome with the key's message code, nothing saved."""

    def no_key():
        """Fail as build_chat_model() does without a key."""
        raise config.MissingAPIKeyError(config.MISSING_KEY_MESSAGE)

    result = _start(_context(chat_model=no_key))
    assert (result.outcome, result.error_code) == ("error", "key.missing")
    assert _stored(store_conn) == [] and _threads() == set()


def test_the_run_and_decision_log_lines_hold_no_values(store_conn, relationships):
    """The weekly_review lines carry the outcome, counts and check codes only (AC-33)."""
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    result = _start(_context(_model(DIAGNOSIS, _draft())))
    thread = _pending(store_conn)["thread_id"]
    review.decide_review(_context(), world.COACH_A, result.review_id, thread, "approve")
    text = stream.getvalue()
    lines = [json.loads(line) for line in text.splitlines()]
    assert [(line["event"], line["code"]) for line in lines] == [
        ("weekly_review", "pending"),
        ("weekly_review", "approved"),
    ]
    assert lines[0]["attempts"] == 2 and lines[0]["checks"] == []
    # The run that drafted names its prompt's version; the decision sent no prompt (T10.4).
    assert lines[0]["prompt_review"] == chat.prompt_version(PROMPT)
    assert lines[1]["prompt_review"] is None
    for secret in (world.SHARED, world.COACH_A, "logged 1 of 7", str(world.WEIGHT), "disorder"):
        assert secret not in text


@pytest.mark.parametrize(
    ("decision", "final", "outcome", "status", "edited"),
    [
        ("approve", None, "approved", "APPROVED", False),
        ("reject", None, "rejected", "REJECTED", False),
    ],
)
def test_approve_and_reject_resume_the_run_and_store_the_decision(
    store_conn, relationships, decision, final, outcome, status, edited
):
    """Command(resume=...) stores the decision with an audit row and deletes the thread (AC-29)."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, decision)
    assert result.outcome == outcome
    [row] = _stored(store_conn)
    assert (row["status"], bool(row["edited_by_coach"]), row["reviewed_by"]) == (
        status,
        edited,
        world.COACH_A,
    )
    actions = [r["action"] for r in store_conn.execute("SELECT action FROM audit_log")]
    assert f"review_{'approved' if decision == 'approve' else 'rejected'}" in actions
    assert _threads() == set()
    gymer = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert [r["id"] for r in gymer] == ([started.review_id] if decision == "approve" else [])


def test_an_edit_that_passes_the_checks_is_released_as_edited(store_conn, relationships):
    """The coach's text is saved as the final review, marked as edited, with the language."""
    started = _start(_context(), language="de")
    thread = _pending(store_conn)["thread_id"]
    edited = json.loads(_draft())
    edited["observations"][0]["text"] = "Nur ein Tag protokolliert."
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", edited
    )
    assert result.outcome == "edited"
    [gymer_view] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert gymer_view["edited_by_coach"] is True
    assert gymer_view["final"]["observations"][0]["text"] == "Nur ein Tag protokolliert."
    assert gymer_view["final"]["language"] == "de"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"hypotheses": [{"text": "Clear signs of bulimia.", "evidence": []}]}, "diagnosis"),
        ({"observations": []}, "schema"),
    ],
)
def test_an_edit_that_fails_a_check_waits_for_another_decision(
    store_conn, relationships, change, code
):
    """A refused edit stores nothing and the run waits again; an approval then works (AC-35)."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    edited = {**json.loads(_draft()), **change}
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", edited
    )
    assert (result.outcome, result.errors) == ("edit_invalid", (code,))
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"
    decisions = "SELECT count(*) FROM audit_log WHERE action <> 'read'"
    assert store_conn.execute(decisions).fetchone()[0] == 0
    again = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert again.outcome == "approved"


@pytest.mark.parametrize("scope", ["nutrition", "training", "body"])
def test_a_scope_revoked_while_the_review_waits_blocks_its_resume(store_conn, relationships, scope):
    """The decision is refused, the review waits; sharing again lets it through (AC-22)."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    _revoke(store_conn, relationships, scope)
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert result.outcome == "not_found"
    [row] = _stored(store_conn)
    assert row["status"] == "PENDING_REVIEW" and _threads() == {thread}
    _revoke(store_conn, relationships, scope, on=True)
    again = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert again.outcome == "approved"


def test_only_the_coach_who_started_the_run_may_resume_it(store_conn, relationships):
    """Another coach gets "not found"; a review ID that is not the thread's gets "gone"."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    other = review.decide_review(_context(), world.COACH_B, started.review_id, thread, "approve")
    assert other.outcome == "not_found"
    wrong = review.decide_review(_context(), world.COACH_A, 999, thread, "approve")
    assert wrong.outcome == "gone"
    missing = review.decide_review(_context(), world.COACH_A, started.review_id, "nope", "approve")
    assert missing.outcome == "gone"
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"


def test_deleting_the_client_deletes_the_waiting_thread(store_conn, relationships):
    """my_data's delete with the threads callback leaves no thread about the client (AC-34)."""
    _start(_context())
    my_data.delete_user_data(
        store_conn,
        world.SHARED,
        lambda threads: review_threads.delete_for_user(config.STORE_PATH, world.SHARED, threads),
    )
    assert _threads() == set()


def _training_chunk() -> RetrievedChunk:
    """Return a made-up training chunk as the index would give it."""
    meta = {
        "source_id": "24",
        "chunk_index": 2,
        "title": "Made-up training review",
        "year": 2021,
        "evidence_tier": 2,
        "topics": [config.TRAINING_TOPIC],
    }
    return RetrievedChunk(TRAINING_TEXT, meta, 0.3)


def test_cited_evidence_is_stored_with_the_review(store_conn, relationships, monkeypatch):
    """A training recommendation citing [S1] passes, and S1's chunk is the stored evidence."""
    chunk = _training_chunk()
    monkeypatch.setattr(review, "_search", lambda context, topics: [chunk])
    training = {
        "kind": "training",
        "text": "Consider more weekly leg work if recovery allows [S1].",
        "evidence": ["S1"],
        "model_suggestion": False,
        "direction": "increase",
        "source_range": "10 to 20 sets per muscle group per week",
        "population": "trained adults",
        "target_kcal": None,
        "kcal_change": None,
    }
    model = _model(_draft(recommendations=[training]))
    assert _start(_context(model)).outcome == "pending"
    # A training source was found, so the model may write a training recommendation.
    assert model.schemas == [wr.WeeklyReview]
    assert "[S1] Made-up training review" in model.calls[0][1].content
    assert _pending(store_conn)["evidence_refs"] == [
        {"source_id": "24", "chunk_id": chunk_key(chunk)}
    ]


def test_with_no_training_source_every_draft_may_recommend_nutrition_only(
    store_conn, relationships, monkeypatch
):
    """A protein source about resistance training is no training source: both drafts narrow."""
    # Found in the owner's live check of T11.14: with no training shared, the model read a protein
    # source on resistance training as a training source, and its training recommendation failed
    # the checks on both drafts. Now the schema offers no training kind, on the retry too.
    meta = {**_training_chunk().metadata, "source_id": "25", "topics": ["protein"]}
    protein = RetrievedChunk("Made-up text: protein intake with resistance training.", meta, 0.3)
    monkeypatch.setattr(review, "_search", lambda context, topics: [protein])
    model = _model(DIAGNOSIS, _draft())  # the first draft fails a check, so the run retries
    assert _start(_context(model)).outcome == "pending"
    assert model.schemas == [wr.NutritionOnlyReview, wr.NutritionOnlyReview]
    assert "[S1]" in model.calls[0][1].content


def test_a_citation_of_a_chunk_not_retrieved_is_refused(store_conn, relationships):
    """With no chunk retrieved, a draft citing [S1] fails twice and no review is saved (AC-27)."""
    cited = _draft(observations=[{"text": "The client logged 1 of 7 days.", "evidence": ["S1"]}])
    result = _start(_context(_model(cited, cited)))
    assert result.outcome == "invalid" and "unknown_evidence" in result.errors


def test_search_queries_each_raised_topic_with_its_filter(monkeypatch):
    """One embedding call for the fixed queries; each topic searched with its topic filter."""
    embedded, searched = [], []
    chunks = {
        "protein": [_chunk_for("1", n) for n in range(4)],
        config.TRAINING_TOPIC: [_chunk_for("24", n) for n in range(4)],
    }

    def embed(index, queries, recorder=None):
        """Record the queries and return one vector each."""
        embedded.append(list(queries))
        return [[0.0]] * len(queries)

    def search(index, queries, vectors, where, keyword_index):
        """Record the filter and return that topic's chunks."""
        topic = where["topics"]["$contains"]
        searched.append(topic)
        return chunks[topic]

    monkeypatch.setattr(review, "embed_queries", embed)
    monkeypatch.setattr(review.hybrid, "hybrid_search", search)
    context = _context(open_index=lambda: object())
    found = review._search(context, ("protein", config.TRAINING_TOPIC))
    assert embedded == [
        [
            config.REVIEW_EVIDENCE_QUERIES["protein"],
            config.REVIEW_EVIDENCE_QUERIES["resistance_training"],
        ]
    ]
    assert searched == ["protein", config.TRAINING_TOPIC]
    # Taken in turns, up to the cap: both topics get places.
    assert len(found) == config.REVIEW_MAX_CHUNKS
    assert [c.metadata["source_id"] for c in found[:2]] == ["1", "24"]


def _chunk_for(source_id: str, index: int) -> RetrievedChunk:
    """Return a made-up chunk of a source."""
    return RetrievedChunk(
        f"made-up text {source_id}-{index}",
        {"source_id": source_id, "chunk_index": index, "topics": []},
        0.3,
    )


def test_search_with_no_topic_opens_no_index():
    """When the metrics raise no topic, the index is not opened and nothing is embedded."""

    def refuse():
        """Fail if the index is opened."""
        raise AssertionError("opened")

    assert review._search(_context(open_index=refuse), ()) == []


@pytest.mark.parametrize(
    ("state", "route"),
    [
        ({"errors": []}, "save"),
        ({"errors": ["number"], "attempts": 1}, "draft"),
        ({"errors": ["number"], "attempts": 2}, "invalid"),
    ],
)
def test_after_validate(state, route):
    """Valid: save; failed once: draft again; failed twice: end with no review."""
    assert review.after_validate(state) == route


@pytest.mark.parametrize(
    ("state", "route"),
    [
        ({"decision": None}, "decide"),
        ({"decision": {"decision": "approve", "final": None}}, "release"),
        ({"decision": {"decision": "edit", "final": {}}}, "release"),
        ({"decision": {"decision": "reject", "final": None}}, "reject"),
    ],
)
def test_after_decide(state, route):
    """A refused or unusable answer waits again; approve and edit release; reject rejects."""
    assert review.after_decide(state) == route


@pytest.mark.parametrize(
    ("outcome", "route"),
    [
        ("approved", "__end__"),
        ("edited", "__end__"),
        ("rejected", "__end__"),
        ("not_found", "decide"),
    ],
)
def test_after_decision(outcome, route):
    """A stored decision ends the run; a refusal by the store waits again."""
    assert review.after_decision({"outcome": outcome}) == route


@pytest.mark.parametrize(
    "answer",
    [
        None,
        "approve",
        {"decision": "publish"},
        {"decision": "edit"},
        {"decision": "approve", "final": {}},
    ],
)
def test_an_answer_of_the_wrong_shape_is_no_decision(answer):
    """Only {decision, final} with a final for an edit, and only then, is a decision."""
    assert review._decision(answer) is None


def test_the_graph_has_the_nodes_and_edges_of_d17():
    """authorise, compute, retrieve, draft, validate, save, decide, release, reject (D17)."""
    graph = review._builder().compile().get_graph()
    assert set(graph.nodes) == {
        "__start__",
        "authorise",
        "compute",
        "retrieve",
        "draft",
        "validate",
        "invalid",
        "save",
        "decide",
        "release",
        "reject",
        "__end__",
    }
    edges = {(edge.source, edge.target) for edge in graph.edges}
    assert {
        ("__start__", "authorise"),
        ("authorise", "compute"),
        ("authorise", "__end__"),
        ("compute", "retrieve"),
        ("retrieve", "draft"),
        ("draft", "validate"),
        ("validate", "draft"),
        ("validate", "save"),
        ("validate", "invalid"),
        ("save", "decide"),
        ("decide", "release"),
        ("decide", "reject"),
        ("decide", "decide"),
        ("release", "decide"),
        ("release", "__end__"),
        ("reject", "__end__"),
    } <= edges


def test_the_committed_diagram_matches_the_graph():
    """docs/ARCHITECTURE.md shows the Mermaid diagram of the compiled review graph as it is now."""
    text = ARCHITECTURE.read_text(encoding="utf-8")
    blocks = re.findall(r"```mermaid\n(.*?)```", text, re.DOTALL)
    assert review.mermaid() in blocks, (
        "Regenerate the review graph diagram in docs/ARCHITECTURE.md with "
        '`python -c "from src.agent.review import mermaid; print(mermaid())"`.'
    )


def test_a_coach_cannot_read_a_review_through_another_coachs_thread(store_conn, relationships):
    """The store still decides: a resumed run with the wrong coach never reaches decide_review."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    with pytest.raises(access.NotFound):
        reviews.decide_review(store_conn, world.COACH_B, started.review_id, "approve")
    other = review.decide_review(_context(), world.COACH_B, started.review_id, thread, "reject")
    assert other.outcome == "not_found"
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"


class _FailingOnce:
    """Make a store function raise StoreUnavailable on its first call, then work as before."""

    def __init__(self, function):
        """Keep the function to call after the first failure."""
        self.function = function
        self.failed = False

    def __call__(self, *args, **kwargs):
        """Fail once, then call the real function."""
        if not self.failed:
            self.failed = True
            raise account.StoreUnavailable
        return self.function(*args, **kwargs)


def test_a_decision_stuck_after_a_store_failure_is_finished_next_time(
    store_conn, relationships, monkeypatch
):
    """Approve fails in the store once; the next click finishes it instead of "gone"."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert _pending(store_conn)["status"] == "PENDING_REVIEW" and _threads() == {thread}
    again = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert again.outcome == "approved" and _threads() == set()


def test_a_review_saved_by_a_run_that_then_failed_is_discarded(
    store_conn, relationships, monkeypatch
):
    """The review is saved, then the run fails: no pending review is left and the week reruns."""

    def failing_save(state, runtime):
        """Save the review as the node does, then fail as a lost checkpoint write would."""
        review.save(state, runtime)
        raise RuntimeError("checkpoint write failed")

    builder, graph_of = review._builder, review.review_graph

    def patched():
        """Return the graph builder with the failing save node."""
        found = builder()
        found.nodes["save"].runnable = failing_save  # type: ignore[attr-defined]
        return found

    monkeypatch.setattr(review, "_builder", patched)
    monkeypatch.setattr(
        review,
        "review_graph",
        lambda saver: patched().compile(checkpointer=saver),
    )
    with pytest.raises(RuntimeError):
        _start(_context())
    assert _stored(store_conn) == [] and _threads() == set()
    # Put back only these two: monkeypatch.undo() would also undo the fixture that points the
    # store at a temporary file, and the next run would open the real data/store/ file.
    monkeypatch.setattr(review, "_builder", builder)
    monkeypatch.setattr(review, "review_graph", graph_of)
    assert _start(_context()).outcome == "pending"


def test_a_pending_review_with_no_run_can_be_rejected_but_not_approved(store_conn, relationships):
    """With its thread lost, Approve and Edit say "gone"; Reject decides it in the store."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    with review_threads.open_saver(config.STORE_PATH) as saver:
        review_threads.delete_threads(saver, [thread])
    approve = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert approve.outcome == "gone"
    other = review.decide_review(_context(), world.COACH_B, started.review_id, thread, "reject")
    assert other.outcome == "not_found"
    reject = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "reject")
    assert reject.outcome == "rejected"
    assert _start(_context()).outcome == "pending"  # the week can be drafted again


def test_a_review_decided_in_another_tab_ends_its_run(store_conn, relationships):
    """Decided outside the run (another tab), the run's resume ends with "gone", thread deleted."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    reviews.decide_review(store_conn, world.COACH_A, started.review_id, "reject")
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert result.outcome == "gone" and _threads() == set()
    [row] = _stored(store_conn)
    assert row["status"] == "REJECTED"


def test_a_threads_file_that_cannot_be_used_gives_the_store_s_fixed_error(monkeypatch):
    """An error of the threads file is StoreUnavailable, with the class name logged only."""

    def locked(*args, **kwargs):
        """Fail as a file locked past the busy timeout does."""
        raise sqlite3.OperationalError("database is locked: C:/secret/path")

    monkeypatch.setattr(review_threads.sqlite3, "connect", locked)
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    with pytest.raises(account.StoreUnavailable) as caught:
        _start(_context())
    # As account.open_store(): the fixed message, the OS error's text never shown or chained.
    assert caught.value.__suppress_context__ and "secret" not in str(caught.value)
    [line] = [json.loads(text) for text in stream.getvalue().splitlines()]
    assert (line["event"], line["code"]) == ("store_unavailable", "OperationalError")
    assert "secret" not in stream.getvalue()


def test_a_stuck_decision_takes_the_coach_s_new_click(store_conn, relationships, monkeypatch):
    """Approve fails in the store once; Reject then rejects: the client never reads the draft."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "reject")
    assert result.outcome == "rejected" and _threads() == set()
    assert reviews.list_reviews(store_conn, world.SHARED, world.SHARED) == []


def test_a_stuck_decision_replaced_by_an_edit_runs_the_edit_s_checks(
    store_conn, relationships, monkeypatch
):
    """A refused edit leaves the stuck run as it was; a clean edit then replaces the approval."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    bad = {**json.loads(_draft()), "hypotheses": [{"text": "Diabetes.", "evidence": []}]}
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    refused = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", bad
    )
    assert (refused.outcome, refused.errors) == ("edit_invalid", ("diagnosis",))
    # The refusal is logged by its codes only, as at the decide node (code review round 4).
    [line] = [json.loads(text) for text in stream.getvalue().splitlines()]
    assert (line["event"], line["code"], line["checks"]) == (
        "weekly_review",
        "edit_invalid",
        ["diagnosis"],
    )
    assert "Diabetes" not in stream.getvalue()
    good = json.loads(_draft())
    good["observations"][0]["text"] = "One day logged."
    edited = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", good
    )
    assert edited.outcome == "edited"
    [seen] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert seen["final"]["observations"][0]["text"] == "One day logged."


# T10.2: the coach's edit is checked by arithmetic against the client's target as it is now.


def _kcal_edit(kcal_change=None, target_kcal=None) -> dict:
    """Return the world's draft as the coach's edit, with the recommendation's kcal fields set."""
    edited = json.loads(_draft())
    edited["recommendations"][0].update(target_kcal=target_kcal, kcal_change=kcal_change)
    return edited


def _set_target(conn, kcal: float) -> None:
    """Have coach A set the shared client's daily target from the week after the reviewed one."""
    records.add_client_target(
        conn,
        world.COACH_A,
        world.SHARED,
        kcal=kcal,
        protein_g=150.0,
        carbs_g=150.0,
        fat_g=50.0,
        effective_from=date(2026, 11, 2),
    )


def _target_reads(conn) -> int:
    """Return how many audited reads of nutrition targets the store holds."""
    query = (
        "SELECT count(*) FROM audit_log WHERE action = 'read' "
        "AND resource_type = 'nutrition_targets'"
    )
    return conn.execute(query).fetchone()[0]


def test_an_edit_s_kcal_change_is_added_to_the_client_s_current_target(store_conn, relationships):
    """-600 from the 1,500 kcal target the coach set after the draft fails; -300 passes."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    # The draft's metrics hold the week's target, 2,345 kcal, against which -600 would pass.
    _set_target(store_conn, 1500.0)
    before = _target_reads(store_conn)
    refused = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-600)
    )
    assert (refused.outcome, refused.errors) == ("edit_invalid", ("calorie_floor",))
    # The current target is read through the store's audited read.
    assert _target_reads(store_conn) == before + 1
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"
    edited = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-300)
    )
    assert edited.outcome == "edited"
    [seen] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert seen["final"]["recommendations"][0]["kcal_change"] == -300


def test_an_edit_without_a_kcal_change_reads_no_target(store_conn, relationships):
    """Only an edit that sets a kcal_change reads the target, so no audit row is added for one."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    before = _target_reads(store_conn)
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(target_kcal=1800)
    )
    assert result.outcome == "edited"
    assert _target_reads(store_conn) == before


def test_an_edit_s_target_below_the_floor_is_refused(store_conn, relationships):
    """A coach's target_kcal below the floor fails as the model's does."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(target_kcal=1100)
    )
    assert (result.outcome, result.errors) == ("edit_invalid", ("calorie_floor",))


def test_a_refused_target_read_fails_the_change_closed(store_conn, relationships, monkeypatch):
    """When the store refuses the target read, a kcal_change fails with kcal_change_no_target."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]

    def refused(*args, **kwargs):
        """Refuse the read as the store does for a scope no longer shared."""
        raise access.NotFound

    monkeypatch.setattr(review.records, "list_targets", refused)
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(300)
    )
    assert (result.outcome, result.errors) == ("edit_invalid", ("kcal_change_no_target",))


def test_an_edit_of_a_draft_from_before_the_kcal_fields_is_released(store_conn, relationships):
    """An edit without the two fields, as a draft stored before T10.2 gives, passes its checks."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    edited = json.loads(_draft())
    for field in ("target_kcal", "kcal_change"):
        del edited["recommendations"][0][field]
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", edited
    )
    assert result.outcome == "edited"


def test_a_stuck_decision_replaced_by_an_edit_checks_its_kcal_change(
    store_conn, relationships, monkeypatch
):
    """After a store failure, an edit's kcal_change is checked against the current target too."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    _set_target(store_conn, 1500.0)
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    refused = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-600)
    )
    assert (refused.outcome, refused.errors) == ("edit_invalid", ("calorie_floor",))


def test_a_store_failure_while_an_edit_reads_the_target_leaves_the_run_waiting(
    store_conn, relationships, monkeypatch
):
    """A store failure in the target read: the review waits, and the next click is checked anew."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    _set_target(store_conn, 1500.0)
    monkeypatch.setattr(review.records, "list_targets", _FailingOnce(records.list_targets))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(
            _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-300)
        )
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"
    with review_threads.open_saver(config.STORE_PATH) as saver:
        snapshot = review.review_graph(saver).get_state({"configurable": {"thread_id": thread}})
    assert snapshot.next == ("decide",)
    # The next click's own answer is the one checked: -600 from 1,500 fails, not the earlier -300.
    refused = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-600)
    )
    assert (refused.outcome, refused.errors) == ("edit_invalid", ("calorie_floor",))
    passed = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-300)
    )
    assert passed.outcome == "edited"


# Approve checks a draft's kcal_change against the client's target now (owner's choice, 2026-11-18).

ENERGY_TEXT = "Made-up text: a deficit of about 600 kcal a day was used in these studies."
CITED_CHANGE = {
    "kind": "nutrition",
    "text": "Consider a 600 kcal deficit [S1].",
    "evidence": ["S1"],
    "model_suggestion": False,
    "direction": None,
    "source_range": None,
    "population": None,
    "target_kcal": None,
    "kcal_change": -600,
}


def _energy_chunk() -> RetrievedChunk:
    """Return a made-up energy balance chunk whose 600 kcal lets the draft's change pass."""
    meta = {
        "source_id": "3",
        "chunk_index": 1,
        "title": "Made-up energy review",
        "year": 2020,
        "evidence_tier": 2,
        "topics": ["energy_balance"],
    }
    return RetrievedChunk(ENERGY_TEXT, meta, 0.3)


def _start_with_change(monkeypatch) -> review.RunResult:
    """Draft a review whose recommendation cuts 600 kcal (2,345 - 600 passes); return its start."""
    monkeypatch.setattr(review, "_search", lambda context, topics: [_energy_chunk()])
    started = _start(_context(_model(_draft(recommendations=[CITED_CHANGE]))))
    assert (started.outcome, started.errors) == ("pending", ())
    return started


def test_approve_refuses_a_draft_change_that_takes_today_s_target_below_the_floor(
    store_conn, relationships, monkeypatch
):
    """-600 passed against the week's 2,345 kcal; against today's 1,500 Approve is refused."""
    started = _start_with_change(monkeypatch)
    thread = _pending(store_conn)["thread_id"]
    _set_target(store_conn, 1500.0)
    before = _target_reads(store_conn)
    refused = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert (refused.outcome, refused.errors) == ("approve_invalid", ("calorie_floor",))
    assert _target_reads(store_conn) == before + 1
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"
    assert reviews.list_reviews(store_conn, world.SHARED, world.SHARED) == []
    # The review keeps waiting: the coach may edit the figure (or reject the draft).
    edited = json.loads(_draft(recommendations=[{**CITED_CHANGE, "kcal_change": -300}]))
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", edited
    )
    assert result.outcome == "edited"


def test_approve_releases_a_draft_change_that_today_s_target_allows(
    store_conn, relationships, monkeypatch
):
    """With the week's target still in force, Approve of the -600 draft releases it."""
    started = _start_with_change(monkeypatch)
    thread = _pending(store_conn)["thread_id"]
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert result.outcome == "approved"
    [seen] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert seen["final"]["recommendations"][0]["kcal_change"] == -600


def test_approve_of_a_draft_without_a_change_reads_no_target(store_conn, relationships):
    """Only a draft that sets a kcal_change makes Approve read the target (no audit row else)."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    before = _target_reads(store_conn)
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert result.outcome == "approved"
    assert _target_reads(store_conn) == before


def test_approve_fails_closed_when_the_target_read_is_refused(
    store_conn, relationships, monkeypatch
):
    """A refused read on Approve leaves no target: kcal_change_no_target, the review waits."""
    started = _start_with_change(monkeypatch)
    thread = _pending(store_conn)["thread_id"]

    def refused(*args, **kwargs):
        """Refuse the read as the store does for a scope no longer shared."""
        raise access.NotFound

    monkeypatch.setattr(review.records, "list_targets", refused)
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert (result.outcome, result.errors) == ("approve_invalid", ("kcal_change_no_target",))
    assert _pending(store_conn)["status"] == "PENDING_REVIEW"


def test_a_stuck_edit_replaced_by_approve_checks_the_draft_s_change(
    store_conn, relationships, monkeypatch
):
    """After a store failure on an edit, an Approve in its place is checked against today too."""
    started = _start_with_change(monkeypatch)
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    plain = json.loads(_draft(recommendations=[{**CITED_CHANGE, "kcal_change": None}]))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "edit", plain)
    _set_target(store_conn, 1500.0)
    refused = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert (refused.outcome, refused.errors) == ("approve_invalid", ("calorie_floor",))


def test_a_stuck_approve_repeated_after_a_new_target_is_checked_again(
    store_conn, relationships, monkeypatch
):
    """Code review round 2: the same click after a store failure is checked against today too."""
    started = _start_with_change(monkeypatch)
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    _set_target(store_conn, 1500.0)
    refused = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    assert (refused.outcome, refused.errors) == ("approve_invalid", ("calorie_floor",))
    assert reviews.list_reviews(store_conn, world.SHARED, world.SHARED) == []
    # The run stays stuck with the earlier Approve; an edit in its place is checked and released.
    edited = json.loads(_draft(recommendations=[{**CITED_CHANGE, "kcal_change": -300}]))
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", edited
    )
    assert result.outcome == "edited"


def test_a_stuck_approve_can_always_be_rejected_without_a_target_read(
    store_conn, relationships, monkeypatch
):
    """Code review round 3: Reject reads no target, so a refused read never blocks the way out."""
    started = _start_with_change(monkeypatch)
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(_context(), world.COACH_A, started.review_id, thread, "approve")
    calls = []

    def refused(*args, **kwargs):
        """Record the call and refuse the read, as for a scope no longer shared."""
        calls.append(1)
        raise access.NotFound

    monkeypatch.setattr(review.records, "list_targets", refused)
    before = _target_reads(store_conn)
    result = review.decide_review(_context(), world.COACH_A, started.review_id, thread, "reject")
    assert result.outcome == "rejected"
    assert calls == [] and _target_reads(store_conn) == before


def test_a_stuck_edit_repeated_after_a_new_target_is_checked_again(
    store_conn, relationships, monkeypatch
):
    """Code review round 3: the same edit clicked again runs check_edit against today's target."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    monkeypatch.setattr(review.reviews, "decide_review", _FailingOnce(reviews.decide_review))
    # -600 from the week's 2,345 kcal passes; the store then fails as the edit is released.
    with pytest.raises(account.StoreUnavailable):
        review.decide_review(
            _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-600)
        )
    _set_target(store_conn, 1500.0)
    refused = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", _kcal_edit(-600)
    )
    assert (refused.outcome, refused.errors) == ("edit_invalid", ("calorie_floor",))
    assert reviews.list_reviews(store_conn, world.SHARED, world.SHARED) == []


# T11.31: a proposed target that repeats the client's current one (the world's week: 2,345 kcal).
REPEATED_TARGET = {
    **_NUTRITION,
    "text": "Bring the intake closer to the current target.",
    "target_kcal": 2345,
    "kcal_change": 0,
}


def test_a_draft_s_target_equal_to_the_current_one_is_saved_as_null(store_conn, relationships):
    """The repeated target and the 0 change are dropped before the checks; the text stays."""
    started = _start(_context(_model(_draft(recommendations=[REPEATED_TARGET]))))
    assert (started.outcome, started.errors) == ("pending", ())
    [item] = _pending(store_conn)["draft"]["recommendations"]
    assert (item["target_kcal"], item["kcal_change"]) == (None, None)
    assert item["text"] == REPEATED_TARGET["text"]


def test_the_coach_s_edit_keeps_a_target_equal_to_the_current_one(store_conn, relationships):
    """The coach's own figures are theirs: an edit's repeated target is kept as written."""
    started = _start(_context())
    thread = _pending(store_conn)["thread_id"]
    edited = json.loads(_draft(recommendations=[{**REPEATED_TARGET, "kcal_change": None}]))
    result = review.decide_review(
        _context(), world.COACH_A, started.review_id, thread, "edit", edited
    )
    assert result.outcome == "edited"
    [seen] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert seen["final"]["recommendations"][0]["target_kcal"] == 2345
