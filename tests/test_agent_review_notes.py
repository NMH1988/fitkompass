"""The coach's notes in the weekly review's draft (T11.16, PRD feature 40, AC-57).

A scripted fake model and a real store: with consent (e) open, each draft step reads the coach's
approved notes about the client right before the model call; a draft given notes is marked and goes
with (e): withdrawing it or ending the coaching deletes a pending review of that kind and its run
thread, a rejection deletes the row, and an approved one stays for the client to delete. The notes
are made-up text written for these tests.
"""

import json

import pytest

from src import client_notes, config, review_messages
from src.agent import review, review_threads
from src.store import ai_consents, notes, reviews, values
from src.store.access import NotFound
from src.store.db import StoreError
from tests import store_world as world
from tests import test_agent_review as base
from tests.test_agent_review import relationships  # noqa: F401 - the fixture

_ALL_REVIEWS = "SELECT * FROM ai_reviews"
NOTE_TEXT = "CANARY-NOTE likes oats for breakfast"


def _give_notes(conn, relationships) -> int:  # noqa: F811
    """Give consent (e) and store one note about the shared client; return the relationship."""
    rel = relationships[world.SHARED]
    ai_consents.give(conn, world.SHARED, client_notes.PURPOSE, client_notes.version(), rel)
    notes.add_client_note(
        conn,
        world.COACH_A,
        world.SHARED,
        "food_preference",
        NOTE_TEXT,
        client_notes.version(),
        prompt_version="0123456789ab",
    )
    return rel


def _sent_text(model) -> str:
    """Return every request the fake model received, as one text."""
    return "\n".join(str(message.content) for call in model.calls for message in call)


def _checkpoint_bytes() -> bytes:
    """Return the checkpointer file's bytes (its write-ahead log included) and its opened states."""
    path = review_threads.threads_path(config.STORE_PATH)
    found = path.read_bytes()
    wal = path.with_name(path.name + "-wal")
    found += wal.read_bytes() if wal.exists() else b""
    # The states are sealed (T11.77), so a canary is looked for in them opened as well.
    with review_threads.open_saver(config.STORE_PATH) as saver:
        states = [item.checkpoint["channel_values"] for item in saver.list(None)]
    return found + json.dumps(states, default=str).encode()


def _saved_states() -> str:
    """Return every saved run state of the checkpointer file, opened, as one text."""
    with review_threads.open_saver(config.STORE_PATH) as saver:
        states = [item.checkpoint["channel_values"] for item in saver.list(None)]
    return json.dumps(states, default=str)


def _pending_noted(conn, relationships):  # noqa: F811
    """Start a run drafted with the notes; return (result, relationship, thread ID)."""
    rel = _give_notes(conn, relationships)
    model = base._model(base._draft())
    result = base._start(base._context(model))
    assert result.outcome == "pending"
    return result, rel, base._pending(conn)["thread_id"]


def _decide(result, thread, decision, final=None):
    """Decide the pending review through the workflow, as the coach's page does."""
    return review.decide_review(
        base._context(), world.COACH_A, result.review_id, thread, decision, final
    )


def test_with_consent_the_notes_reach_the_model_and_the_draft_is_marked(
    store_conn,
    relationships,  # noqa: F811
):
    """The notes go in <client_notes> as topic and text; the draft and the state hold none."""
    _give_notes(store_conn, relationships)
    model = base._model(base._draft())
    assert base._start(base._context(model)).outcome == "pending"
    sent = _sent_text(model)
    assert "<client_notes>" in sent and NOTE_TEXT in sent
    assert world.SHARED not in sent and world.COACH_A not in sent
    [row] = base._stored(store_conn)
    assert json.loads(row["draft"])[reviews.NOTES_KEY] is True
    # The note's text is in no review row and in no checkpoint: the model's draft may word it, the
    # run keeps nothing else.
    assert "CANARY-NOTE" not in json.dumps(row) and b"CANARY-NOTE" not in _checkpoint_bytes()


@pytest.mark.parametrize("case", ["no consent", "withdrawn", "no note"])
def test_without_consent_or_a_note_the_review_runs_as_before(
    store_conn,
    relationships,  # noqa: F811
    case,
):
    """No block, no mark; the coach cannot tell consent from no note."""
    rel = relationships[world.SHARED]
    if case != "no consent":
        ai_consents.give(
            store_conn, world.SHARED, client_notes.PURPOSE, client_notes.version(), rel
        )
    if case == "withdrawn":
        notes.add_client_note(
            store_conn,
            world.COACH_A,
            world.SHARED,
            "goal_context",
            NOTE_TEXT,
            client_notes.version(),
            prompt_version="0123456789ab",
        )
        ai_consents.withdraw_notes(store_conn, world.SHARED, rel)
    model = base._model(base._draft())
    assert base._start(base._context(model)).outcome == "pending"
    assert "<client_notes>" not in _sent_text(model) and "CANARY" not in _sent_text(model)
    [row] = base._stored(store_conn)
    assert reviews.NOTES_KEY not in json.loads(row["draft"])


def test_the_read_before_the_model_call_is_audited_without_the_text(
    store_conn,
    relationships,  # noqa: F811
):
    """The AI's read of the notes writes a `read` audit row with no value."""
    _give_notes(store_conn, relationships)
    base._start(base._context())
    rows = store_conn.execute(
        "SELECT * FROM audit_log WHERE resource_type = 'client_notes' AND action = 'read'"
    ).fetchall()
    assert rows and "CANARY-NOTE" not in repr([dict(row) for row in rows])


def test_read_notes_gives_nothing_when_the_consent_is_gone(
    store_conn,
    relationships,  # noqa: F811
):
    """A refused read looks like no note, so nothing downstream can tell the two apart."""
    rel = _give_notes(store_conn, relationships)
    found = review_messages.read_notes(config.STORE_PATH, world.COACH_A, world.SHARED)
    [(note_id, topic, text)] = found
    assert values.is_row_id(note_id) and (topic, text) == ("food_preference", NOTE_TEXT)
    ai_consents.withdraw_notes(store_conn, world.SHARED, rel)
    assert review_messages.read_notes(config.STORE_PATH, world.COACH_A, world.SHARED) == []


def test_withdrawing_consent_discards_the_pending_review_and_its_thread(
    store_conn,
    relationships,  # noqa: F811
):
    """The review drafted with the notes goes with them; the caller deletes the run thread."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    threads = ai_consents.withdraw_notes(store_conn, world.SHARED, rel)
    assert threads == [thread] and base._stored(store_conn) == []
    review_threads.delete_ids(config.STORE_PATH, threads)
    assert base._threads() == set()
    assert _decide(result, thread, "approve").outcome == "gone"


def test_a_withdrawal_during_the_draft_keeps_the_noted_draft_from_being_saved(
    store_conn,
    relationships,  # noqa: F811
    monkeypatch,
):
    """Consent (e) withdrawn after the notes were read: the save is refused, no row, no thread."""
    rel = _give_notes(store_conn, relationships)
    read = review_messages.read_notes

    def read_then_withdraw(*args, **kwargs):
        """Read the notes, then withdraw (e) as the gymer's press during the model call would."""
        found = read(*args, **kwargs)
        assert ai_consents.withdraw_notes(store_conn, world.SHARED, rel) == []
        return found

    monkeypatch.setattr(review_messages, "read_notes", read_then_withdraw)
    model = base._model(base._draft())
    assert base._start(base._context(model)).outcome == "not_found"
    assert NOTE_TEXT in _sent_text(model)
    assert base._stored(store_conn) == [] and base._threads() == set()


def test_a_note_deleted_during_the_draft_keeps_the_noted_draft_from_being_saved(
    store_conn,
    relationships,  # noqa: F811
    monkeypatch,
):
    """A note the gymer deletes after it was read refuses the save, with (e) still open."""
    _give_notes(store_conn, relationships)
    read = review_messages.read_notes

    def read_then_delete(*args, **kwargs):
        """Read the notes, then delete one as the gymer's press during the model call would."""
        found = read(*args, **kwargs)
        assert notes.delete_own_note(store_conn, world.SHARED, found[0][0]) == []
        return found

    monkeypatch.setattr(review_messages, "read_notes", read_then_delete)
    model = base._model(base._draft())
    assert base._start(base._context(model)).outcome == "not_found"
    assert NOTE_TEXT in _sent_text(model)
    assert base._stored(store_conn) == [] and base._threads() == set()


def test_the_store_refuses_a_noted_draft_without_an_open_consent(
    store_conn,
    relationships,  # noqa: F811
):
    """save_review() saves a noted draft only under (e)'s current text and its notes current."""
    _give_notes(store_conn, relationships)
    [note] = notes.list_own_notes(store_conn, world.SHARED)
    current = client_notes.version()
    draft = {**json.loads(base._draft()), reviews.NOTES_KEY: True}
    common = {
        "period_start": base.MONDAY,
        "metrics": {},
        "data_quality": {},
        "draft": draft,
        "model_version": config.REVIEW_MODEL,
        "prompt_version": "0123456789ab",
    }
    refused = [
        (None, [note["id"]]),
        ("abcdefabcdef", [note["id"]]),
        (current, []),
        (current, [note["id"] + 1]),
        (current, [note["id"], "1"]),
    ]
    for version, ids in refused:
        with pytest.raises(NotFound):
            reviews.save_review(
                store_conn,
                world.COACH_A,
                world.SHARED,
                **common,
                notes_version=version,
                note_ids=ids,
            )
    assert base._stored(store_conn) == []
    found = reviews.save_review(
        store_conn,
        world.COACH_A,
        world.SHARED,
        **common,
        notes_version=current,
        note_ids=[note["id"]],
    )
    assert [row["id"] for row in base._stored(store_conn)] == [found]


def test_withdrawing_consent_keeps_a_pending_review_that_used_no_note(
    store_conn,
    relationships,  # noqa: F811
):
    """A draft written with no note stays as it was."""
    rel = relationships[world.SHARED]
    ai_consents.give(store_conn, world.SHARED, client_notes.PURPOSE, client_notes.version(), rel)
    base._start(base._context())
    assert ai_consents.withdraw_notes(store_conn, world.SHARED, rel) == []
    [row] = base._stored(store_conn)
    assert row["status"] == "PENDING_REVIEW"


def test_ending_the_relationship_discards_the_pending_review_and_returns_its_thread(
    store_conn,
    relationships,  # noqa: F811
):
    """The end reads as a withdrawal: the draft goes, and so does its run thread."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    threads = base.users.end_relationship(store_conn, world.SHARED, rel)
    assert threads == [thread] and base._stored(store_conn) == []
    review_threads.delete_ids(config.STORE_PATH, threads)
    assert base._threads() == set()


@pytest.mark.parametrize("decision", ["approve", "edit"])
def test_with_consent_still_open_an_approved_review_keeps_the_mark(
    store_conn,
    relationships,  # noqa: F811
    decision,
):
    """Approve and edit keep the review, marked, and the client can delete it whole."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    final = None
    if decision == "edit":
        draft = base._pending(store_conn)["draft"]
        final = {name: draft[name] for name in ("observations", "hypotheses", "recommendations")}
    decided = _decide(result, thread, decision, final)
    assert decided.outcome == {"approve": "approved", "edit": "edited"}[decision]
    [approved] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert approved["final"][reviews.NOTES_KEY] is True
    reviews.delete_own_review(store_conn, world.SHARED, approved["id"])
    assert base._stored(store_conn) == []


def test_a_rejected_review_drafted_with_notes_leaves_no_row_and_no_thread(
    store_conn,
    relationships,  # noqa: F811
):
    """The model's draft cannot be stripped of what a note gave it, so the row is deleted."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    assert _decide(result, thread, "reject").outcome == "rejected"
    assert base._stored(store_conn) == [] and base._threads() == set()
    actions = [r["action"] for r in store_conn.execute("SELECT action FROM audit_log").fetchall()]
    assert "review_rejected" in actions
    assert b"CANARY-NOTE" not in _checkpoint_bytes()


@pytest.mark.parametrize("version", [None, "0123456789ab"])
@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_the_store_discards_a_noted_draft_when_consent_is_not_open_under_the_version(
    store_conn,
    relationships,  # noqa: F811
    version,
    decision,
):
    """No version, or another one, counts as (e) closed: the row is deleted, nothing decided."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    with pytest.raises(NotFound):
        reviews.decide_review(
            store_conn, world.COACH_A, result.review_id, decision, notes_version=version
        )
    assert base._stored(store_conn) == []
    actions = [r["action"] for r in store_conn.execute("SELECT action FROM audit_log").fetchall()]
    assert not any(action.startswith("review_") for action in actions)


def test_a_changed_consent_text_makes_the_coachs_decision_find_the_review_gone(
    store_conn,
    relationships,  # noqa: F811
    monkeypatch,
):
    """A new text of (e) not yet agreed to: the review and its run thread go at the decision."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    monkeypatch.setattr(client_notes, "version", lambda: "0f0f0f0f0f0f")
    assert _decide(result, thread, "approve").outcome == "gone"
    assert base._stored(store_conn) == [] and base._threads() == set()
    assert b"CANARY-NOTE" not in _checkpoint_bytes()


def test_deleting_one_note_discards_the_pending_review_drafted_with_notes(
    store_conn,
    relationships,  # noqa: F811
):
    """A gymer's delete of a note takes the noted pending review with it and returns its thread."""
    result, rel, thread = _pending_noted(store_conn, relationships)
    [note] = notes.list_own_notes(store_conn, world.SHARED)
    threads = notes.delete_own_note(store_conn, world.SHARED, note["id"])
    assert threads == [thread] and base._stored(store_conn) == []
    review_threads.delete_ids(config.STORE_PATH, threads)
    assert base._threads() == set()


def test_deleting_one_note_keeps_a_pending_review_that_used_no_note(
    store_conn,
    relationships,  # noqa: F811
):
    """A draft written before any note stays as it was."""
    base._start(base._context())
    _give_notes(store_conn, relationships)
    [note] = notes.list_own_notes(store_conn, world.SHARED)
    assert notes.delete_own_note(store_conn, world.SHARED, note["id"]) == []
    [row] = base._stored(store_conn)
    assert row["status"] == "PENDING_REVIEW"


def test_the_plain_withdraw_refuses_consent_e(
    store_conn,
    relationships,  # noqa: F811
):
    """Consent (e) goes only through withdraw_notes(), which hands back the threads to delete."""
    rel = _give_notes(store_conn, relationships)
    with pytest.raises(StoreError):
        ai_consents.withdraw(store_conn, world.SHARED, client_notes.PURPOSE, rel)
    assert notes.list_own_notes(store_conn, world.SHARED)


def test_a_draft_quoting_one_note_leaves_the_others_out_and_withdrawal_clears_both_files(
    store_conn,
    relationships,  # noqa: F811
):
    """The checkpoint holds only the note the draft words; after (e) neither file holds it."""
    rel = _give_notes(store_conn, relationships)
    notes.add_client_note(
        store_conn,
        world.COACH_A,
        world.SHARED,
        "goal_context",
        "CANARY-OTHER-NOTE wants a 5 km run",
        client_notes.version(),
        prompt_version="0123456789ab",
    )
    quoted = {"text": f"The client {NOTE_TEXT}.", "evidence": []}
    model = base._model(base._draft(observations=[quoted]))
    assert base._start(base._context(model)).outcome == "pending"
    assert "CANARY-OTHER-NOTE" in _sent_text(model)
    stored = _saved_states()
    assert "CANARY-NOTE" in stored and "CANARY-OTHER-NOTE" not in stored
    path = review_threads.threads_path(config.STORE_PATH)
    assert b"CANARY" not in path.read_bytes()  # sealed with the store's key (T11.77)
    threads = ai_consents.withdraw_notes(store_conn, world.SHARED, rel)
    review_threads.delete_ids(config.STORE_PATH, threads)
    assert "CANARY-NOTE" not in _saved_states()
    assert "CANARY" not in json.dumps(
        [world.opened(store_conn, "ai_reviews", r) for r in store_conn.execute(_ALL_REVIEWS)]
    )
