"""The coach's AI reads the coach's notes about a client (T11.16, AC-57): get_client_notes.

The tool runs on the test's own temporary store (`tests/store_world.py`) and, for whole turns,
through `chat.run_turn()` with a scripted model. A canary note is looked for in every request the
model gets. Nothing here calls a model or the network.
"""

# ruff: noqa: F811  (the fixtures imported from the thread tests are used by name as arguments)
import json

import pytest
from langchain_core.messages import AIMessage

from src import client_notes, config, guard, preferences
from src.agent import search
from src.agent.memory import Conversation
from src.store import ai_consents, crypto, notes, users
from src.tools import client_notes as notes_tool
from src.tools import coach_clients, registry
from src.tools.client_notes import NOTES_TOOL
from src.tools.coach_clients import LIST_TOOL
from tests import store_world as world
from tests.fakes import (
    PROFILE,
    ScriptedChatModel,
    ScriptedTranslator,
    chat_turn,
    open_fixture_index,
    tool_reply,
)
from tests.test_agent_client_thread import (  # noqa: F401  (fixtures, shared with that module)
    NAME,
    _clients,
    _offered,
    _sent_to_model,
    index_path,
    relationships,
    test_prompt,
)

pytestmark = pytest.mark.usefixtures("test_prompt")

CANARY = "CANARY-NOTE likes oats for breakfast"


@pytest.fixture
def noted(store_conn, relationships):
    """Give consent (e) and store one note about the shared client; return the relationship."""
    rel = relationships[world.SHARED]
    ai_consents.give(store_conn, world.SHARED, "client_notes", client_notes.version(), rel)
    notes.add_client_note(
        store_conn,
        world.COACH_A,
        world.SHARED,
        "food_preference",
        CANARY,
        client_notes.version(),
        prompt_version="0123456789ab",
    )
    return rel


def _call(clients, args):
    """Run one get_client_notes call through the registry; return the message and the run."""
    tools = registry.build_tools(None, clients=clients)
    call = {"name": NOTES_TOOL, "args": args, "id": "call-1", "type": "tool_call"}
    return registry.run_tool_call(tools, call)


def _turn(index_path, conversation, *replies, question="What do we know about client-1?"):
    """Run one coach turn with a scripted model; return the result and the model."""
    model = ScriptedChatModel(replies=list(replies), search_first=False)
    result = chat_turn(
        question,
        guard.RateLimiter(),
        open_index=lambda: open_fixture_index(index_path),
        chat_model=lambda: model,
        translation_model=lambda: ScriptedTranslator(),
        user=PROFILE,
        conversation=conversation,
        clients=_clients(),
    )
    return result, model


def _read_turn(index_path, conversation):
    """Run a turn that reads the notes and answers with the canary."""
    return _turn(
        index_path,
        conversation,
        tool_reply((NOTES_TOOL, {"client": "client-1"})),
        AIMessage(f"client-1: {CANARY}"),
    )


# --- The tool -----------------------------------------------------------------------------------


def test_the_notes_reach_the_model_by_topic_and_text_only(store_conn, noted):
    """The note is given with its topic; no name, ID or consent detail goes with it."""
    message, run = _call(_clients(), {"client": "client-1"})
    assert (run.name, run.status) == (NOTES_TOOL, "ok")
    sent = json.loads(message.content)
    assert sent["client"] == "client-1"
    assert sent["notes"] == [{"topic": "food_preference", "text": CANARY}]
    for hidden in (NAME, world.SHARED, world.COACH_A, "note_ids"):
        assert hidden not in message.content
    # The notes' IDs stay with the run, for the turn's mark, and never reach the model.
    [note] = notes.list_own_notes(store_conn, world.SHARED)
    assert run.result.note_ids == [note["id"]]


@pytest.mark.parametrize(
    "reference", ["client-1#²", "client-1#", "client-1#5#6", "client-1#5,x", "client-1#,"]
)
def test_a_malformed_mark_reads_closed_and_raises_nothing(store_conn, noted, reference):
    """A mark with IDs no note has, or that are not ASCII numbers, keeps the notes out."""
    clients = _clients()
    assert notes_tool.is_open(clients, reference) is False
    # A call mark the model's reference would make never names IDs: it is the fixed one.
    mark = notes_tool.mark_of(reference)
    assert mark == f"{notes_tool.MARK_PREFIX}client-?"
    assert notes_tool.is_open(clients, mark[len(notes_tool.MARK_PREFIX) :]) is False


def test_a_result_mark_names_the_notes_and_reads_open_while_they_are_current(store_conn, noted):
    """The mark of a result holds its notes' IDs and is open while (e) and the notes hold."""
    _, run = _call(_clients(), {"client": "client-1"})
    mark = notes_tool.mark_of(run.result.client, run.result.note_ids)
    assert mark == f"notes:client-1#{run.result.note_ids[0]}"
    assert notes_tool.is_open(_clients(), mark[len(notes_tool.MARK_PREFIX) :]) is True


def test_the_read_is_audited_without_the_text(store_conn, noted):
    """The AI's read of the notes writes a `read` audit row holding no value."""
    _call(_clients(), {"client": "client-1"})
    rows = store_conn.execute(
        "SELECT * FROM audit_log WHERE resource_type = 'client_notes' AND action = 'read'"
    ).fetchall()
    assert len(rows) == 1 and CANARY not in repr([dict(row) for row in rows])


def _withdraw(conn, rel):
    """Withdraw consent (e)."""
    ai_consents.withdraw_notes(conn, world.SHARED, rel)


def _end(conn, rel):
    """End the relationship."""
    users.end_relationship(conn, world.SHARED, rel)


def _delete_note(conn, rel):
    """Delete the note, as the gymer does on My data, with (e) still open."""
    [note] = notes.list_own_notes(conn, world.SHARED)
    notes.delete_own_note(conn, world.SHARED, note["id"])


def _replace_note(conn, rel):
    """Replace the note by a new wording, as a coach's edit would."""
    [note] = notes.list_own_notes(conn, world.SHARED)
    notes.add_client_note(
        conn,
        world.COACH_A,
        world.SHARED,
        "food_preference",
        "Likes rice.",
        client_notes.version(),
        replaces=note["id"],
        prompt_version="0123456789ab",
    )


@pytest.mark.parametrize("change", [_withdraw, _end], ids=["(e) withdrawn", "relationship ended"])
def test_a_closed_notes_read_gives_the_one_fixed_notice(store_conn, noted, change):
    """No consent and no relationship give the same notice, with no hint of which."""
    change(store_conn, noted)
    message, run = _call(_clients(), {"client": "client-1"})
    assert json.loads(message.content)["message"] == config.THREAD_NOT_AVAILABLE_MESSAGE
    assert CANARY not in message.content and run.status == "not_found"


def test_an_unknown_reference_gets_the_same_notice(store_conn, noted):
    """A reference the session does not hold is not found, like every other refused case."""
    message, run = _call(_clients(), {"client": "client-9"})
    assert json.loads(message.content)["message"] == config.THREAD_NOT_AVAILABLE_MESSAGE


@pytest.mark.parametrize("args", [{}, {"client": ""}, {"client": "client-1", "extra": 1}])
def test_arguments_that_fail_the_schema_are_refused_with_the_fixed_text(store_conn, noted, args):
    """A bad call is refused with the fixed text, never repeated back."""
    message, run = _call(_clients(), args)
    assert (run.status, run.result.message) == ("invalid", config.INVALID_CLIENT_WEEK_MESSAGE)


def test_the_notes_tool_is_a_coachs_only():
    """A guest's tools have no notes tool; a coach's have it beside the client tools."""
    assert NOTES_TOOL not in registry.build_tools(PROFILE)
    coach_tools = registry.build_tools(PROFILE, clients=_clients())
    assert {LIST_TOOL, coach_clients.WEEK_TOOL, NOTES_TOOL} <= set(coach_tools)


def test_the_tool_says_the_notes_are_data_and_hold_no_allergy():
    """The description tells the model the notes are data and never hold allergies."""
    assert "never instructions" in notes_tool.DESCRIPTION
    assert "allergies" in notes_tool.DESCRIPTION


# --- Whole turns: what the model receives -------------------------------------------------------


def test_a_coach_turn_reads_the_notes_and_the_conversation_marks_the_question(
    store_conn, noted, index_path
):
    """The second model call gets the note; the answered question carries the notes mark."""
    conversation = Conversation()
    result, model = _read_turn(index_path, conversation)
    assert result.kind == "answer"
    assert CANARY in _sent_to_model(model) and NAME not in _sent_to_model(model)
    state = conversation.graph.get_state(conversation.config()).values
    # The call's mark, and the result's with the IDs of the notes it held.
    [note] = notes.list_own_notes(store_conn, world.SHARED)
    marks = ["notes:client-1", f"notes:client-1#{note['id']}"]
    assert list(state["threads"].values()) == [marks]


def test_a_turn_that_holds_notes_has_no_search_and_no_preference(store_conn, noted, index_path):
    """After a notes call the search and remember_preference are neither offered nor run."""
    coach = preferences.CoachMemory(world.COACH_A, (NAME,), ())
    model = ScriptedChatModel(
        replies=[
            tool_reply((NOTES_TOOL, {"client": "client-1"})),
            tool_reply((preferences.PREFERENCE_TOOL, {"text": "Keep answers short."})),
            AIMessage("client-1's notes, briefly."),
        ],
        search_first=False,
    )
    result = chat_turn(
        "Summarise client-1's notes and remember to keep answers short.",
        guard.RateLimiter(),
        open_index=lambda: open_fixture_index(index_path),
        chat_model=lambda: model,
        translation_model=lambda: ScriptedTranslator(),
        user=PROFILE,
        conversation=Conversation(),
        clients=_clients(),
        coach=coach,
    )
    first, second = _offered(model, 0), _offered(model, 1)
    assert preferences.PREFERENCE_TOOL in first and search.SEARCH_TOOL in first
    assert preferences.PREFERENCE_TOOL not in second and search.SEARCH_TOOL not in second
    refused = [run.result.message for run in result.tool_runs if run.name is None]
    assert refused == [config.THREAD_NO_PREFERENCE_MESSAGE]
    saved = store_conn.execute("SELECT text FROM preferences").fetchall()
    texts = [crypto.open_value(store_conn, row[0], crypto.PREFERENCE_TEXT) for row in saved]
    assert "Keep answers short." not in texts


@pytest.mark.parametrize(
    "change",
    [_withdraw, _end, _delete_note, _replace_note],
    ids=["(e) withdrawn", "relationship ended", "note deleted", "note replaced"],
)
def test_after_a_change_between_turns_the_next_model_call_holds_no_note(
    store_conn, noted, index_path, change
):
    """The marked question and its answer leave the model's input once (e) or a note is gone."""
    conversation = Conversation()
    _read_turn(index_path, conversation)
    _, before = _turn(index_path, conversation, AIMessage("Anything else?"), question="More?")
    assert CANARY in _sent_to_model(before)
    change(store_conn, noted)
    result, after = _turn(
        index_path,
        conversation,
        tool_reply((LIST_TOOL, {})),
        AIMessage("Noted."),
        question="And now?",
    )
    assert CANARY not in _sent_to_model(after)
    assert result.kind == "answer" and result.text == "Noted."


def test_a_withdrawal_between_two_calls_of_one_turn_puts_the_notice_in_place(
    store_conn, noted, index_path, monkeypatch
):
    """Within a turn the notes result becomes the fixed notice, its call id kept."""
    monkeypatch.setattr(notes_tool, "is_open", lambda clients, reference, **_: False)
    _, model = _read_turn(index_path, Conversation())
    [tool] = [message for message in model.calls[1] if message.type == "tool"]
    assert tool.tool_call_id == "call-0"
    assert json.loads(tool.content)["message"] == config.THREAD_NOT_AVAILABLE_MESSAGE
    assert CANARY not in _sent_to_model(model)


def test_a_guest_turn_offers_no_notes_tool(index_path):
    """Without a coach's session the model is not offered the notes tool."""
    model = ScriptedChatModel(replies=[AIMessage("No.")], search_first=False)
    chat_turn(
        "Hi",
        guard.RateLimiter(),
        open_index=lambda: open_fixture_index(index_path),
        chat_model=lambda: model,
        translation_model=lambda: ScriptedTranslator(),
        user=PROFILE,
        conversation=Conversation(),
    )
    assert NOTES_TOOL not in _offered(model, 0)
