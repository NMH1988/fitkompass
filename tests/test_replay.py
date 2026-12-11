"""Recording model replies on the demo's data and replaying them with no key (T11.56)."""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

from src import config, i18n, llm, replay
from tests.fakes import KeywordEmbeddings, ScriptedChatModel, ScriptedTranslator


class _Plan(BaseModel):
    """A small schema for the structured replies under test."""

    items: list[str]


def _messages(day: str = "2026-12-10", text: str = "Two eggs at breakfast") -> list:
    """Return a prompt whose text names a day, as the workflows' prompts do."""
    return [SystemMessage(f"Today is {day} (Thursday)."), HumanMessage(text)]


def _structured(model, include_raw=True):
    """Return the model's structured runnable for _Plan, as a workflow builds it."""
    return model.with_structured_output(_Plan, method="json_schema", include_raw=include_raw)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("on 2026-12-10 at 07:45", "on <date> at <time>"),
        ("sent 2026-12-10T07:45:12+00:00", "sent <ts>"),
        ("Thursday, 10 December 2026", "<day>, <date>"),
        ("Donnerstag, 10. Dezember", "<day>, <date>"),
        ("week of Dec 8", "week of <date>"),
        ("run 1f2e3d4c5b6a7980", "run <id>"),
        ("82.4 kg and 100 g", "82.4 kg and 100 g"),
    ],
)
def test_mask_hides_what_moves_with_the_day_and_keeps_the_values(text, expected):
    """Dates, times, weekdays and IDs are masked; weights and grams stay as they are."""
    assert replay.mask(text) == expected


def test_a_fingerprint_ignores_the_day_but_not_the_text_or_the_role():
    """The same call on another day matches; another text, role or kind does not."""
    first = replay.fingerprint("drafts", "structured", _messages("2026-12-10"), ["_Plan"])
    assert first == replay.fingerprint("drafts", "structured", _messages("2027-01-04"), ["_Plan"])
    assert first != replay.fingerprint(
        "drafts", "structured", _messages(text="Three eggs"), ["_Plan"]
    )
    assert first != replay.fingerprint("notes", "structured", _messages(), ["_Plan"])
    assert first != replay.fingerprint("drafts", "stream", _messages(), ["_Plan"])


def test_a_tool_calls_id_does_not_change_the_fingerprint():
    """The model's own call IDs differ between runs; the name and arguments decide the match."""

    def conversation(call_id: str) -> list:
        """Return a conversation with one tool call and its result under the given ID."""
        call = {"name": "search", "args": {"query": "protein"}, "id": call_id}
        return [
            HumanMessage("How much protein?"),
            AIMessage("", tool_calls=[call]),
            ToolMessage('{"chunks": []}', tool_call_id=call_id, name="search"),
        ]

    assert replay.fingerprint("chat", "stream", conversation("call_a")) == replay.fingerprint(
        "chat", "stream", conversation("call_b")
    )


def test_a_structured_reply_recorded_is_replayed_with_no_model(tmp_path):
    """A recorded structured reply comes back parsed, raw included, with no real client."""
    book = replay.ReplayBook.load(tmp_path / "replays.json", writable=True)
    inner = ScriptedTranslator(plans=[json.dumps({"items": ["oats", "eggs"]})])
    recorded = _structured(replay.RecordingChatModel(inner, book, "drafts")).invoke(_messages())
    assert recorded["parsed"] == _Plan(items=["oats", "eggs"])

    again = replay.ReplayBook.load(tmp_path / "replays.json")
    replayed = _structured(replay.ReplayChatModel(again, "drafts")).invoke(_messages("2027-02-01"))
    assert replayed["parsed"] == _Plan(items=["oats", "eggs"])
    assert replayed["parsing_error"] is None
    assert isinstance(replayed["raw"], AIMessage)
    assert replayed["raw"].usage_metadata is None  # a replay prices no tokens
    plain = _structured(replay.ReplayChatModel(again, "drafts"), include_raw=False)
    assert plain.invoke(_messages()) == _Plan(items=["oats", "eggs"])


def test_a_call_with_no_recording_raises_the_replay_missing_error(tmp_path):
    """Another text, or another role, finds no reply: the page shows the fixed message."""
    book = replay.ReplayBook()
    with pytest.raises(replay.ReplayMissingError) as raised:
        _structured(replay.ReplayChatModel(book, "drafts")).invoke(_messages())
    assert raised.value.code == "llm.replay_missing"
    assert isinstance(raised.value, llm.LLMError)
    assert str(raised.value) == i18n.t("llm.replay_missing", "en")
    assert i18n.t("llm.replay_missing", "de") != i18n.t("llm.replay_missing", "en")


def test_a_reply_off_the_schema_is_not_recorded(tmp_path):
    """Only a parsed reply is kept: a reply the client could not parse leaves no entry."""
    book = replay.ReplayBook()
    inner = ScriptedTranslator(plans=[json.dumps({"wrong": 1})])
    with pytest.raises(Exception):  # noqa: B017 - the client's own validation error
        _structured(replay.RecordingChatModel(inner, book, "drafts")).invoke(_messages())
    assert len(book) == 0


def test_a_streamed_reply_with_tool_calls_is_replayed(tmp_path):
    """A streamed reply keeps its text and its tool calls; another tool set finds nothing."""
    book = replay.ReplayBook()
    call = {"name": "search", "args": {"query": "protein"}, "id": "call_1"}
    inner = ScriptedChatModel(
        search_first=False, replies=[AIMessage("Let me look.", tool_calls=[call])]
    )
    tools = [{"name": "search", "description": "Search.", "parameters": {"type": "object"}}]
    recording = replay.RecordingChatModel(inner, book, "chat").bind_tools(tools, tool_choice=None)
    whole = None
    for chunk in recording.stream(_messages()):
        whole = chunk if whole is None else whole + chunk
    assert whole.tool_calls[0]["name"] == "search"

    replaying = replay.ReplayChatModel(book, "chat").bind_tools(tools, tool_choice=None)
    [chunk] = list(replaying.stream(_messages("2027-03-03")))
    assert chunk.text == "Let me look."
    assert chunk.tool_calls == [{**call, "type": "tool_call"}]
    assert chunk.response_metadata["finish_reason"] == "stop"
    with pytest.raises(replay.ReplayMissingError):
        list(
            replay.ReplayChatModel(book, "chat")
            .bind_tools([], tool_choice="none")
            .stream(_messages())
        )


def test_a_cut_off_streamed_reply_is_not_recorded():
    """A reply that ended at the token limit is never replayed as if it were whole."""
    book = replay.ReplayBook()
    cut = AIMessage("Half an ans", response_metadata={"finish_reason": "length"})
    inner = ScriptedChatModel(search_first=False, replies=[cut])
    list(replay.RecordingChatModel(inner, book, "chat").bind_tools([]).stream(_messages()))
    assert len(book) == 0


def test_query_vectors_are_recorded_and_replayed():
    """A search query's vector comes back the same; an unrecorded query raises."""
    book = replay.ReplayBook()
    real = KeywordEmbeddings()
    recorded = replay.RecordingEmbeddings(real, book).embed_documents(["protein per day"])
    replaying = replay.ReplayEmbeddings(book)
    assert replaying.embed_documents(["protein per day"]) == recorded
    assert replaying.embed_query("protein per day") == recorded[0]
    with pytest.raises(replay.ReplayMissingError):
        replaying.embed_query("sets per week")


def test_the_book_file_holds_fingerprints_and_replies_only(tmp_path):
    """The written file has its format, hex keys and the replies, never the prompt's text."""
    path = tmp_path / "replays.json"
    book = replay.ReplayBook.load(path, writable=True)
    inner = ScriptedTranslator(plans=[json.dumps({"items": ["oats"]})])
    _structured(replay.RecordingChatModel(inner, book, "drafts")).invoke(
        _messages(text="CANARY-PROMPT two eggs")
    )
    text = path.read_text(encoding="utf-8")
    assert "CANARY-PROMPT" not in text
    data = json.loads(text)
    assert data["format"] == replay.FORMAT
    [key] = data["replies"]
    assert len(key) == 64 and all(c in "0123456789abcdef" for c in key)
    assert data["replies"][key] == {"kind": "structured", "parsed": {"items": ["oats"]}}


def test_a_book_of_another_format_is_refused(tmp_path):
    """A file of another format is never half read."""
    path = tmp_path / "replays.json"
    path.write_text(json.dumps({"format": 99, "replies": {}}), encoding="utf-8")
    with pytest.raises(ValueError):
        replay.ReplayBook.load(path)
    assert len(replay.ReplayBook.load(tmp_path / "missing.json")) == 0


@pytest.mark.parametrize(
    ("demo", "public", "record", "expected"),
    [
        ("", "true", "", (False, False)),
        ("true", "", "", (False, False)),
        ("true", "true", "", (True, False)),
        ("true", "", "1", (False, True)),
        ("true", "true", "1", (True, False)),
    ],
)
def test_the_public_demo_and_recording_need_demo_mode(monkeypatch, demo, public, record, expected):
    """Both need DEMO_MODE; recording is never on in the public demo."""
    monkeypatch.setenv(config.DEMO_MODE_NAME, demo)
    monkeypatch.setenv(config.PUBLIC_DEMO_NAME, public)
    monkeypatch.setenv(config.DEMO_RECORD_NAME, record)
    assert (config.public_demo(), config.demo_recording()) == expected
