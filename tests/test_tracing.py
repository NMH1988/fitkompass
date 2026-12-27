"""Masked LangSmith tracing (T9.8): off by default, every payload masked, turn_id on each trace.

The payloads are the ones LangSmith's own client sends, read from a fake `requests` session: the
real client, built by `tracing.build_client()` with the app's anonymizer, sends each run as it
happens (`batch=False`), and no test opens a connection. AC-33 for traces.
"""

import io
import json
import re
import threading
from pathlib import Path

import langsmith
import pytest
import requests
from langchain_core.load import dumpd
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import utils as ls_utils

from src import client_notes, coach_thread, config, llm, observability, preferences, tracing
from src.agent import search
from src.agent.memory import Conversation
from src.config import tracing_requested as real_tracing_requested
from src.preferences import PreferenceCheck
from src.store import ai_consents, crypto, db
from src.tools import client_thread, coach_clients, registry
from tests import store_world as world
from tests import test_agent_clients as clients_tests
from tests import test_agent_dishes as dishes_tests
from tests import test_agent_drafts as drafts_tests
from tests import test_agent_food_drafts as foods_tests
from tests import test_agent_media_drafts as media_tests
from tests import test_agent_notes as notes_tests
from tests import test_agent_replies as replies_tests
from tests import test_agent_review as review_tests
from tests import test_observability as obs
from tests.fakes import patch_config, tool_reply

# The canary fixtures of the log tests, so a trace is checked on the same turns as a log line.
canary_setup = obs.canary_setup
index_path = obs.index_path
index = obs.index

FAKE_LANGSMITH_KEY = "lsv2-test-not-a-real-key-CANARYLS"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# A run's own fields that LangSmith fills with random IDs and clock times, whose digits can hold a
# canary's by chance (only at the run's top level; IDs inside the data stay and are searched, with
# UUIDs replaced). The turn_id is pinned to the turn's own ID instead. The project's name is the
# app's (config.LANGSMITH_PROJECT, checked on its own), and holds "coach-a", a world user's ID.
GENERATED_FIELDS = frozenset(
    {
        "id",
        "trace_id",
        "parent_run_id",
        "dotted_order",
        "start_time",
        "end_time",
        "session_name",
    }
)


class RecordingSession(requests.Session):
    """A requests session that records what LangSmith would send and never opens a connection."""

    def __init__(self) -> None:
        """Start with nothing sent."""
        super().__init__()
        self.sent: list[dict] = []

    def request(self, method, url, **kwargs):
        """Record the request and answer it with 200 and an empty JSON body."""
        self.sent.append({"method": method, "url": url, "data": kwargs.get("data")})
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        response.url = url
        response.request = requests.Request(method, url).prepare()
        return response

    def runs(self) -> list[dict]:
        """Return every run payload sent (a new run or its update), parsed from JSON."""
        wait_for_all_tracers()
        found = []
        for request in self.sent:
            data = request["data"]
            if data:
                found.append(json.loads(data))
        return found


@pytest.fixture
def traced(monkeypatch):
    """Turn masked tracing on with the fake session and the fake key; return the session."""
    session = RecordingSession()
    # Not the machine's secrets.toml, which may hold the owner's real key (code review round 2).
    monkeypatch.setattr(config.st, "secrets", {})
    patch_config(monkeypatch, "tracing_requested", lambda: True)
    monkeypatch.setenv(config.LANGSMITH_API_KEY_NAME, FAKE_LANGSMITH_KEY)
    build = tracing.build_client
    monkeypatch.setattr(
        tracing, "build_client", lambda key: build(key, session=session, batch=False)
    )
    assert tracing.configure_tracing()
    yield session
    patch_config(monkeypatch, "tracing_requested", lambda: False)
    tracing.configure_tracing()


def _without_generated(run: dict) -> dict:
    """Return a run without its own random IDs and clock times (its events' times included)."""
    kept = {name: value for name, value in run.items() if name not in GENERATED_FIELDS}
    if isinstance(kept.get("events"), list):
        kept["events"] = [
            {name: value for name, value in event.items() if name != "time"}
            if isinstance(event, dict)
            else event
            for event in kept["events"]
        ]
    return kept


def _searched(runs: list[dict]) -> str:
    """Return the payloads as one text to search for canaries, IDs and times left out."""
    # `serialized` describes the model client: the app's ChatOpenAI holds settings only
    # (test_the_model_client_is_described_by_its_settings_only); the tests' fake models print
    # their scripted replies there, which a real client never sends.
    kept = [
        _without_generated({name: value for name, value in run.items() if name != "serialized"})
        for run in runs
    ]
    return UUID.sub("<uuid>", json.dumps(kept))


def _metadata(runs: list[dict]) -> list[dict]:
    """Return each run's metadata as sent."""
    return [run.get("extra", {}).get("metadata", {}) for run in runs]


# --- Off unless the flag and the key are set (AC 1) -----------------------------------------------


@pytest.mark.parametrize(
    ("flag", "key", "on"),
    [(True, FAKE_LANGSMITH_KEY, True), (True, None, False), (False, FAKE_LANGSMITH_KEY, False)],
)
def test_tracing_is_on_only_with_the_flag_and_the_key(monkeypatch, flag, key, on):
    """configure_tracing() turns LangSmith on only when both are set, and off otherwise."""
    # Not the machine's secrets.toml, which may hold the owner's real key (code review round 2).
    monkeypatch.setattr(config.st, "secrets", {})
    patch_config(monkeypatch, "tracing_requested", lambda: flag)
    if key is not None:
        monkeypatch.setenv(config.LANGSMITH_API_KEY_NAME, key)
    build = tracing.build_client
    monkeypatch.setattr(
        tracing, "build_client", lambda key: build(key, session=RecordingSession(), batch=False)
    )
    assert tracing.configure_tracing() is on
    assert ls_utils.tracing_is_enabled() is on


def test_the_installed_client_masks_and_sends_to_the_eu_endpoint(traced):
    """The one global client is the app's: the EU endpoint, the mask as anonymizer, no runtime."""
    client = langsmith.run_trees.get_cached_client()
    assert client.api_url == config.LANGSMITH_ENDPOINT == "https://eu.api.smith.langchain.com"
    assert client._anonymizer is tracing.mask
    assert client.api_key == FAKE_LANGSMITH_KEY
    assert client._omit_traced_runtime_info is True
    # An OpenTelemetry mode set in the environment would add another exporter.
    assert client.tracing_mode == "langsmith"


@pytest.mark.parametrize("name", ["LANGSMITH_RUNS_ENDPOINTS", "LANGCHAIN_RUNS_ENDPOINTS"])
def test_tracing_stays_off_when_the_environment_adds_destinations(monkeypatch, name):
    """Write replicas would send the runs beyond the EU project, so tracing stays off."""
    monkeypatch.setattr(config.st, "secrets", {})
    patch_config(monkeypatch, "tracing_requested", lambda: True)
    monkeypatch.setenv(config.LANGSMITH_API_KEY_NAME, FAKE_LANGSMITH_KEY)
    monkeypatch.setenv(name, '{"https://replica.test": "lsv2-test-not-a-real-key"}')
    assert tracing.configure_tracing() is False
    assert not ls_utils.tracing_is_enabled()


def _start_thread(work) -> tuple[threading.Thread, list[BaseException]]:
    """Start the work in a thread of its own, as Streamlit runs each script run."""
    errors: list[BaseException] = []

    def run():
        """Run the work and keep any error (a failed assert included) for the test's thread."""
        try:
            work()
        except BaseException as exc:  # noqa: BLE001 - raised again in the test's thread
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    return thread, errors


def _finish(thread: threading.Thread, errors: list[BaseException]) -> None:
    """Wait for the thread to end and raise its error, if any, in the test's thread."""
    thread.join(120)
    assert not thread.is_alive()
    if errors:
        raise errors[0]


def _in_a_new_thread(work) -> None:
    """Run the work in a thread of its own and wait for it."""
    _finish(*_start_thread(work))


def test_a_run_in_another_thread_goes_to_the_app_s_project(index, traced):
    """A later script run, in a new thread, traces into config.LANGSMITH_PROJECT (round 1)."""

    def turn():
        """Set tracing up as a rerun does, then run a turn."""
        observability.configure_logging(stream=io.StringIO())
        obs.CANARY_ENDINGS["answer"](index)

    _in_a_new_thread(turn)
    runs = traced.runs()
    assert runs
    assert {run.get("session_name") for run in runs} == {config.LANGSMITH_PROJECT}


def test_turning_tracing_off_never_leaves_an_unmasked_client(
    index, traced, monkeypatch, no_network
):
    """A thread still on when another turns tracing off sends through the masked client only."""
    # no_network: had the bug come back, LangSmith's default client would try the real API.
    ready, turned_off = threading.Event(), threading.Event()

    def turn():
        """Turn tracing on in this thread, wait until it is turned off elsewhere, run a turn."""
        tracing.configure_tracing()
        ready.set()
        assert turned_off.wait(60)
        obs.CANARY_ENDINGS["answer"](index)

    worker, errors = _start_thread(turn)
    assert ready.wait(60)
    patch_config(monkeypatch, "tracing_requested", lambda: False)
    assert tracing.configure_tracing() is False
    turned_off.set()
    _finish(worker, errors)
    # The worker's own `enabled` is still on, so it traced; only through the masked client.
    assert langsmith.run_trees.get_cached_client()._anonymizer is tracing.mask
    runs = traced.runs()
    # After runs(), which flushes the client: a default client would have sent by now.
    assert no_network == []
    assert runs
    searched = _searched(runs)
    for canary in obs.CANARY_TEXTS:
        assert canary not in searched, canary


def test_a_rerun_keeps_the_client_already_installed(traced):
    """Streamlit calls configure_logging() on every run; the client is built once per key."""
    first = langsmith.run_trees.get_cached_client()
    assert tracing.configure_tracing()
    assert langsmith.run_trees.get_cached_client() is first


@pytest.mark.parametrize("value", ["true", "TRUE", " 1 ", "yes", "on"])
def test_the_flag_reads_on_values_from_the_environment(monkeypatch, value):
    """The app's own flag is on for the usual spellings of yes."""
    # Not the machine's secrets.toml, which may set the flag (code review round 3).
    monkeypatch.setattr(config.st, "secrets", {})
    monkeypatch.setenv(config.TRACING_FLAG_NAME, value)
    assert real_tracing_requested()


@pytest.mark.parametrize("value", ["", "false", "0", "no", "maybe"])
def test_the_flag_is_off_for_anything_else(monkeypatch, value):
    """Anything that is not a clear yes leaves tracing off."""
    monkeypatch.setattr(config.st, "secrets", {})
    monkeypatch.setenv(config.TRACING_FLAG_NAME, value)
    assert not real_tracing_requested()


def test_the_flag_and_the_key_come_from_secrets_first(secrets_from_file, monkeypatch):
    """secrets.toml wins over the environment, as for the OpenRouter key."""
    monkeypatch.setenv(config.LANGSMITH_API_KEY_NAME, "lsv2-test-env-key")
    secrets_from_file(
        f'{config.TRACING_FLAG_NAME} = true\n{config.LANGSMITH_API_KEY_NAME} = " lsv2-test-file "\n'
    )
    assert real_tracing_requested()
    assert config.get_langsmith_api_key() == "lsv2-test-file"


def test_a_missing_key_is_none_not_an_error(secrets_from_file, monkeypatch):
    """With no key anywhere tracing is simply off; nothing is raised."""
    monkeypatch.delenv(config.LANGSMITH_API_KEY_NAME, raising=False)
    secrets_from_file("OTHER = 1\n")
    assert config.get_langsmith_api_key() is None


@pytest.fixture
def langsmith_env_flag(monkeypatch):
    """Set LangSmith's own tracing flag and key in the environment, as a user might."""
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv(config.LANGSMITH_API_KEY_NAME, FAKE_LANGSMITH_KEY)
    # LangSmith caches what it reads from the environment.
    ls_utils.get_env_var.cache_clear()
    yield
    monkeypatch.delenv("LANGSMITH_TRACING")
    ls_utils.get_env_var.cache_clear()


@pytest.fixture
def no_network(monkeypatch):
    """Record every request any requests session makes, and refuse it."""
    sent = []

    def refuse(self, method, url, **kwargs):
        """Record the URL and fail as an offline machine does."""
        sent.append(url)
        raise requests.ConnectionError("no network in tests")

    monkeypatch.setattr(requests.Session, "request", refuse)
    return sent


def test_langsmiths_own_environment_flag_traces_nothing(index, langsmith_env_flag, no_network):
    """LANGSMITH_TRACING=true and a key, but not the app's flag: no run leaves the machine."""
    observability.configure_logging(stream=io.StringIO())
    obs.CANARY_ENDINGS["answer"](index)
    wait_for_all_tracers()
    assert not ls_utils.tracing_is_enabled()
    assert no_network == []


def test_without_the_app_s_setup_the_environment_flag_would_trace(langsmith_env_flag):
    """The check above has something to catch: left to the environment, LangSmith would trace."""
    langsmith.configure(enabled=None)
    assert ls_utils.tracing_is_enabled() is True


# --- The mask (AC 2) ---------------------------------------------------------------------------


def _message(kind: str, text: str, **extra) -> dict:
    """Return a message as LangChain serialises it into a run's inputs or outputs."""
    return {
        "lc": 1,
        "type": "constructor",
        "id": ["langchain", "schema", "messages", "Message"],
        "kwargs": {"content": text, "type": kind, **extra},
    }


def test_the_mask_replaces_text_and_numbers_and_keeps_the_shape():
    """Questions, answers, profile values and metrics become placeholders."""
    masked = tracing.mask(
        {
            "text": "CANARY-Q 87.3 kg",
            "history": [_message("human", "CANARY-H"), _message("ai", "CANARY-A")],
            "metrics": {"weight_kg": 87.3, "kcal": 2345, "days": 3},
            "tools_only": True,
            "answer": None,
        }
    )
    assert masked["text"] == config.TRACE_MASK
    assert masked["history"][0]["kwargs"] == {"content": config.TRACE_MASK, "type": "human"}
    # A record with nothing kept is one placeholder (code review round 4).
    assert masked["metrics"] == config.TRACE_MASK
    assert (masked["tools_only"], masked["answer"]) == (True, config.TRACE_MASK)
    assert "CANARY" not in json.dumps(masked) and "87.3" not in json.dumps(masked)


def test_the_mask_keeps_token_counts_tool_names_statuses_and_codes():
    """What reading a trace needs stays: tokens, counters, the app's tool names, fixed codes."""
    usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    masked = tracing.mask(
        {
            "messages": [
                _message(
                    "ai",
                    "CANARY",
                    tool_calls=[
                        {
                            "name": registry.TDEE_TOOL,
                            "args": {"weight_kg": 87.3},
                            "type": "tool_call",
                        },
                        {"name": "CANARY-TOOL", "args": {}, "type": "tool_call"},
                    ],
                    usage_metadata={**usage, "output_token_details": {"reasoning": 3}},
                )
            ],
            "rounds": 2,
            "attempts": 1,
            "status": "ok",
            "kind": "answer",
            "code": "answer.no_sources",
            "errors": ["calorie_floor", "CANARY text"],
        }
    )
    kwargs = masked["messages"][0]["kwargs"]
    assert [call["name"] for call in kwargs["tool_calls"]] == [
        registry.TDEE_TOOL,
        config.TRACE_MASK,
    ]
    assert [call["args"] for call in kwargs["tool_calls"]] == [config.TRACE_MASK] * 2
    assert kwargs["usage_metadata"] == {**usage, "output_token_details": {"reasoning": 3}}
    assert (masked["rounds"], masked["attempts"]) == (2, 1)
    assert (masked["status"], masked["kind"], masked["code"]) == (
        "ok",
        "answer",
        "answer.no_sources",
    )
    # A review's failed checks hint at a client's health: masked (owner's choice).
    assert masked["errors"] == config.TRACE_MASK


def test_a_guardrail_code_is_masked_and_its_kind_kept():
    """The health topic a guardrail names stays local; the trace says only that one answered."""
    masked = tracing.mask({"kind": "guardrail", "code": "guardrail.pregnancy"})
    assert masked == {"kind": "guardrail", "code": config.TRACE_MASK}


def test_a_day_with_no_log_looks_like_a_logged_one():
    """A logged day (a record) and a day with no log (None) both become one placeholder."""
    # The shape weekly_review.aggregates() gives (compliance run 1, code review round 4).
    logged = {"kcal": 1534.0, "protein_g": 120.0}
    masked = tracing.mask(
        {"nutrition": {"days": [logged, None, None, logged], "target": None}, "finish_reason": None}
    )
    # The whole week becomes one placeholder: a list with nothing kept collapses too (round 5).
    assert masked == {"nutrition": config.TRACE_MASK, "finish_reason": None}


def test_a_record_that_keeps_something_keeps_its_keys():
    """Only a record with nothing kept collapses; a message keeps its type and its shape."""
    masked = tracing.mask({"kwargs": {"content": "CANARY", "type": "human"}, "empty": {}})
    assert masked == {"kwargs": {"content": config.TRACE_MASK, "type": "human"}, "empty": {}}


@pytest.mark.parametrize(
    ("message", "role"),
    [
        (SystemMessage("CANARY system"), "SystemMessage"),
        (HumanMessage("CANARY-Q 87.3 kg", id="CANARY-msg-1"), "HumanMessage"),
        (AIMessage("CANARY-A", id="lc_run--CANARY"), "AIMessage"),
        (ToolMessage("CANARY result", tool_call_id="call_CANARY"), "ToolMessage"),
    ],
)
def test_a_message_keeps_its_class_path_so_its_role_shows(message, role):
    """lc and the class path stay, so LangSmith shows the role; the text and the IDs go (O13)."""
    masked = tracing.mask({"messages": [[dumpd(message)]]})
    [[sent]] = masked["messages"]
    assert sent["lc"] == 1
    assert sent["id"] == ["langchain", "schema", "messages", role]
    assert sent["kwargs"]["content"] == config.TRACE_MASK
    assert "CANARY" not in json.dumps(masked) and "87.3" not in json.dumps(masked)


@pytest.mark.parametrize("value", ["lc_run--1234", "call_abc", "CANARY", "HumanMessage x"])
def test_an_id_outside_the_class_path_is_masked(value):
    """A message's or a tool call's own ID is masked; only the class path's names are kept."""
    assert tracing.mask({"id": value, "lc": 2}) == {
        "id": config.TRACE_MASK,
        "lc": config.TRACE_MASK,
    }


def test_a_traced_model_call_carries_its_messages_class_paths(index, traced):
    """A real turn's model call keeps its messages' class paths, in and out (owner's O13)."""
    obs.CANARY_ENDINGS["answer"](index)
    text = json.dumps(traced.runs())
    assert '"id": ["langchain", "schema", "messages", "SystemMessage"]' in text
    assert '"id": ["langchain", "schema", "messages", "HumanMessage"]' in text
    # The output: the reply's class path and the result's type (code review round 7).
    assert re.search(r'"id": \["langchain", "schema", "messages", "AIMessage(Chunk)?"\]', text)
    assert '"type": "LLMResult"' in text


@pytest.mark.parametrize("items", [[], ["squat"], ["squat", "bench", "row", "deadlift"], [None]])
def test_a_list_with_nothing_kept_hides_its_length(items):
    """No exercise, one or four: the trace shows one placeholder (code review round 5)."""
    assert tracing.mask({"exercises": items}) == {"exercises": config.TRACE_MASK}


def test_a_list_that_keeps_something_keeps_its_items():
    """LangGraph's node path and a reply's tool calls keep their items."""
    masked = tracing.mask(
        {
            "langgraph_path": ["__pregel_pull", "agent"],
            "tool_calls": [{"name": registry.FOOD_TOOL, "args": {}, "type": "tool_call"}],
        }
    )
    assert masked["langgraph_path"] == ["__pregel_pull", "agent"]
    assert masked["tool_calls"][0]["name"] == registry.FOOD_TOOL


def test_only_the_turn_s_flow_flags_keep_their_booleans():
    """tools_only, stopped and awaiting stay; any other boolean (a client's flag) is masked."""
    masked = tracing.mask(
        {"tools_only": True, "stopped": False, "awaiting": True, "fiber_complete": False}
    )
    assert masked == {
        "tools_only": True,
        "stopped": False,
        "awaiting": True,
        "fiber_complete": config.TRACE_MASK,
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("name", "Oats, rolled"),
        ("name", "oats"),
        ("status", "CANARY"),
        ("kind", "87.3"),
        ("type", "CANARY"),
        ("code", "CANARY Q"),
        ("weight_kg", 87.3),
        ("age", 37),
        ("tokens_note", 15),
        ("turn_id", "CANARY Q with spaces"),
    ],
)
def test_a_value_outside_its_key_s_rule_is_masked(key, value):
    """A food name, a free text under a kept key, or a number not a token count is masked."""
    assert tracing.mask({key: value}) == {key: config.TRACE_MASK}


def test_a_stored_message_is_masked_whole(store_conn):
    """A thread as the store returns it (T11.3) keeps neither its text nor the users' IDs."""
    from src.store import messages, users

    users.create_user(store_conn, "CANARY-COACH-ID", "coach", "Coach")
    users.create_user(store_conn, "CANARY-GYM-ID", "gymer", "Gym")
    thread = users.start_relationship(store_conn, "CANARY-COACH-ID", "CANARY-GYM-ID")
    messages.send_message(store_conn, "CANARY-GYM-ID", thread, "CANARY-MESSAGE 82.4 this morning")
    rows = messages.list_messages(store_conn, "CANARY-COACH-ID", thread)
    masked = json.dumps(tracing.mask({"messages": rows, "text": rows[0]["text"]}))
    assert "CANARY" not in masked and "82.4" not in masked


def test_a_key_that_is_not_an_identifier_is_masked():
    """A key the model or a user could write (spaces, digits first) does not reach the trace."""
    masked = tracing.mask({"CANARY key 87.3": "x", "1st": "y", "ok_key": "z"})
    assert set(masked) == {"[masked key 0]", "[masked key 1]", "ok_key"}
    assert "CANARY" not in json.dumps(masked)


def test_metadata_keeps_the_turn_and_node_and_masks_the_users_ids():
    """turn_id and LangGraph's node fields stay; a review's coach, client and thread go."""
    masked = tracing.mask(
        {
            "turn_id": "0b5c1a2e-0d86-468f-8d14-20c58e2b20fa",
            "langgraph_node": "agent",
            "langgraph_step": 3,
            "langgraph_path": ["__pregel_pull", "agent"],
            "ls_model_name": "openai/gpt-5-mini",
            "coach_id": "coach-a",
            "client_id": "gym-shared",
            "thread_id": "f3b1",
        }
    )
    assert masked["turn_id"] == "0b5c1a2e-0d86-468f-8d14-20c58e2b20fa"
    assert (masked["langgraph_node"], masked["langgraph_step"]) == ("agent", 3)
    assert masked["langgraph_path"] == ["__pregel_pull", "agent"]
    assert masked["ls_model_name"] == "openai/gpt-5-mini"
    assert [masked[k] for k in ("coach_id", "client_id", "thread_id")] == [config.TRACE_MASK] * 3


VERSION = "0123456789ab"


@pytest.mark.parametrize("key", sorted(tracing.PROMPT_VERSION_KEYS))
def test_a_prompt_version_survives_the_mask(key):
    """Twelve lowercase hex characters under a prompt version key are kept (T10.4)."""
    assert tracing.mask({key: VERSION}) == {key: VERSION}


@pytest.mark.parametrize("key", sorted(tracing.PROMPT_VERSION_KEYS))
@pytest.mark.parametrize(
    "value",
    [
        "protein",
        "CANARY",
        "0123456789AB",
        "0123456789abc",
        "0123456789a",
        "0123456789ag",
        " 0123456789ab",
        "0b5c1a2e-0d86",
        123456789012,
        True,
        None,
        [VERSION, "protein"],
        {"text": VERSION},
    ],
)
def test_any_other_value_under_a_prompt_version_key_is_masked(key, value):
    """A word, the wrong length or case, a number or a record is masked (no identifier rule)."""
    masked = tracing.mask({key: value})
    if isinstance(value, list):
        # A list keeps its key's rule item by item: the version stays, the word goes.
        assert masked == {key: [VERSION, config.TRACE_MASK]}
    else:
        assert masked == {key: config.TRACE_MASK}


def test_the_run_metadata_takes_only_the_prompt_version_keys():
    """Any other key passed with the versions is left out, so nothing rides along under it."""
    metadata = tracing.run_metadata(
        "turn-1", {"prompt_answer": VERSION, "question": "CANARY Q", "prompt_review": VERSION}
    )
    assert metadata == {"turn_id": "turn-1", "prompt_answer": VERSION, "prompt_review": VERSION}
    assert tracing.run_metadata("", {"prompt_answer": VERSION}) == {}


@pytest.mark.parametrize(
    ("error", "kept"),
    [
        (
            "RuntimeError('CANARY 87.3')\n\nTraceback (most recent call last): CANARY",
            "RuntimeError",
        ),
        ("openai.InternalServerError('CANARY')", "openai.InternalServerError"),
        ("CANARY: something", config.TRACE_MASK),
        ("canary(87.3)", config.TRACE_MASK),
        (12, config.TRACE_MASK),
    ],
)
def test_an_error_keeps_only_its_class_name(error, kept):
    """LangSmith passes an error as {"error": repr and traceback}; only the class is sent."""
    assert tracing.mask({"error": error}) == {"error": kept}


def test_the_model_client_is_described_by_its_settings_only():
    """The `serialized` form of the app's chat client holds its settings, never the key."""
    model = llm.build_chat_model(api_key=obs.CANARY_KEY)
    text = json.dumps(dumpd(model))
    assert obs.CANARY_KEY not in text
    # Since T11.80 every client carries OpenRouter's routing object: the providers only.
    assert dumpd(model)["kwargs"]["extra_body"] == {
        "provider": {"only": list(config.CHAT_PROVIDERS), "allow_fallbacks": False}
    }
    assert set(dumpd(model)["kwargs"]) <= {
        "extra_body",
        "model_name",
        "openai_api_key",
        "openai_api_base",
        "request_timeout",
        "stream_usage",
        "max_retries",
        "max_tokens",
        "reasoning_effort",
        "use_responses_api",
    }


# --- Every payload a turn sends is masked (AC 2, AC-33) ------------------------------------------


@pytest.mark.turn_error
@pytest.mark.parametrize("ending", obs.CANARY_ENDINGS)
def test_no_payload_holds_the_question_the_answer_the_profile_or_the_key(index, traced, ending):
    """Every ending of a turn is traced with canary values; none reaches LangSmith."""
    result = obs.CANARY_ENDINGS[ending](index)
    runs = traced.runs()
    assert runs, ending
    # Every run has a turn_id; a setup turn before (a waiting proposal) has an ID of its own.
    turn_ids = {meta.get("turn_id") for meta in _metadata(runs)}
    assert result.turn_id in turn_ids and None not in turn_ids
    searched = _searched(runs)
    # '"guardrail.': a guardrail's code (its health topic) is masked too (owner's choice).
    for canary in (*obs.CANARY_TEXTS, FAKE_LANGSMITH_KEY, '"guardrail.'):
        assert canary not in searched, (ending, canary)


def test_a_turn_with_history_masks_the_earlier_answer(index, traced):
    """The conversation's kept question and answer (T9.4) are masked in the next turn's trace."""
    conversation = Conversation()
    obs._canary_turn(
        obs.CANARY_QUESTION,
        index,
        obs._answer_model(),
        obs._rewrites_translator(),
        conversation=conversation,
    )
    assert len(conversation.messages()) == 2
    traced.sent.clear()
    obs._canary_turn(
        "And per day?",
        index,
        obs._answer_model(),
        obs._rewrites_translator(),
        conversation=conversation,
    )
    searched = _searched(traced.runs())
    for canary in obs.CANARY_TEXTS:
        assert canary not in searched, canary


def test_a_trace_keeps_the_nodes_tools_statuses_tokens_and_timing(index, traced):
    """The masked trace still shows the graph: node names, tool names, statuses, tokens, times."""
    obs.CANARY_ENDINGS["answer with tools"](index)
    runs = traced.runs()
    names = {run.get("name") for run in runs}
    assert {"guard", "prepare", "agent", "tools", "end_round", "finish"} <= names
    text = json.dumps(runs)
    assert f'"name": "{registry.TDEE_TOOL}"' in text
    assert f'"name": "{registry.FOOD_TOOL}"' in text
    assert '"status": "ok"' in text
    # The query translation's usage (tests/fakes.py: the answer fakes report none).
    assert '"input_tokens": 5' in text and '"total_tokens": 10' in text
    finished = [run for run in runs if run.get("end_time")]
    assert finished and all(run["start_time"] <= run["end_time"] for run in finished)


def test_the_leak_check_catches_an_unmasked_payload(index, traced, monkeypatch):
    """With the mask switched off, the same check finds the question in the payload."""
    monkeypatch.setattr(tracing, "_mask_value", lambda value, key: value)
    obs.CANARY_ENDINGS["answer"](index)
    assert "CANARY-Q" in _searched(traced.runs())


# --- The coach's memories, a preference and the weekly review (AC 2) ------------------------------


def test_a_coach_s_memories_and_proposal_are_masked(index, traced):
    """The <memories> block, the proposed text and the coach's answer on the card are masked."""
    conversation = Conversation()
    obs._canary_turn(
        "CANARY-Q keep answers short",
        index,
        obs._proposing_model("CANARY-PREF keep answers short"),
        coach=obs.CANARY_COACH,
        conversation=conversation,
    )
    conversation.decide("save", "CANARY-PREF edited", lambda text: PreferenceCheck(True, text))
    searched = _searched(traced.runs())
    # "keep answers short" is also the tool description's own example, so the canaries are these.
    for canary in ("CANARY", "answer in bullet points"):
        assert canary not in searched, canary


REVIEW_CANARIES = (
    "CANARY",
    world.COACH_A,
    world.SHARED,
    str(world.WEIGHT),
    str(world.HEIGHT),
    "2345",
    "571.5",
    "Oats",
    review_tests.PROMPT,
)


def test_a_weekly_review_and_its_decision_are_masked_and_carry_their_turn_id(store_conn, traced):
    """A client's metrics, the draft and the users' IDs stay out; each run has its log's turn_id."""
    world.build(store_conn)
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    draft = review_tests._draft(
        observations=[{"text": "CANARY-REVIEW The client logged 1 of 7 days.", "evidence": []}]
    )
    context = review_tests._context(review_tests._model(draft))
    started = review_tests._start(context)
    assert started.outcome == "pending"
    start_runs = traced.runs()
    traced.sent.clear()
    [row] = review_tests.reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)
    decided = review_tests.review.decide_review(
        context, world.COACH_A, row["id"], row["thread_id"], "approve"
    )
    assert decided.outcome == "approved"
    decide_runs = traced.runs()
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = [line["turn_id"] for line in lines if line["event"] == "weekly_review"]
    assert len(ids) == 2 and ids[0] != ids[1]
    assert {meta.get("turn_id") for meta in _metadata(start_runs)} == {ids[0]}
    assert {meta.get("turn_id") for meta in _metadata(decide_runs)} == {ids[1]}
    # The run that drafts carries its prompt's version on every run; a decision sends no prompt.
    version = context.prompt.version
    assert {meta.get("prompt_review") for meta in _metadata(start_runs)} == {version}
    assert {meta.get("prompt_review") for meta in _metadata(decide_runs)} == {None}
    searched = _searched(start_runs + decide_runs)
    for canary in REVIEW_CANARIES:
        assert canary not in searched, canary
    # The world's week (one logged day and six without, one exercise) is traced as one
    # placeholder: neither its days nor how many exercises show (code review rounds 4 and 5).
    weeks = list(_values_under("metrics", start_runs))
    assert weeks and all(week == config.TRACE_MASK for week in weeks)


def test_a_weekly_review_reading_the_clients_messages_is_masked(store_conn, traced):
    """T11.14: the messages sent, a statement drawn from one and their IDs reach no trace."""
    from tests import test_agent_review_messages as messages_tests

    relationships = world.build(store_conn)
    messages_tests._give_review(store_conn, relationships)
    messages_tests._week_of_messages(store_conn, relationships)
    quoting = {"text": f"The client reported: {messages_tests.QUOTED} [M1]", "messages": ["M1"]}
    model = review_tests._model(review_tests._draft(client_reported=[quoting]))
    started = review_tests._start(review_tests._context(model))
    assert started.outcome == "pending"
    # The model did receive the messages, so the trace had them to mask.
    assert any("CANARY-QUOTED" in str(m.content) for call in model.calls for m in call)
    runs = traced.runs()
    traced.sent.clear()
    [row] = review_tests.reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)
    review_tests.review.decide_review(
        review_tests._context(), world.COACH_A, row["id"], row["thread_id"], "approve"
    )
    searched = _searched(runs + traced.runs())
    for canary in (*REVIEW_CANARIES, "client_messages", "slept 5 hours"):
        assert canary not in searched, canary


DRAFT_CANARIES = (
    "CANARY",
    "ASKED-oats",
    world.SHARED,
    world.COACH_A,
    "Coach A",
    drafts_tests.OATS,
    drafts_tests.PROMPT,
    "81.6",
)


def test_a_draft_run_and_its_decision_are_masked_and_carry_their_turn_id(store_conn, traced):
    """The message, the cards' values, the prompt and the IDs stay out of each draft run (T11.5)."""
    relationships = world.build(store_conn)
    drafts_tests.ai_consents.give(
        store_conn, world.SHARED, "message_drafts", drafts_tests.drafting.consent_version()
    )
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    drafts_tests._send(store_conn, relationships, "CANARY-MSG oats, 180 lb, squats 3 x 5 x 100")
    reply = json.loads(drafts_tests.FULL)
    reply["foods"][0]["food"] = "ASKED-oats rolled"  # the model's own name, on the card only
    model = drafts_tests._model(json.dumps(reply))
    drafter, started = drafts_tests._start(model, relationships)
    assert started.outcome == "pending"
    start_runs = traced.runs()
    traced.sent.clear()
    decided = drafter.decide(drafts_tests._context(model), drafts_tests._approve_all(started))
    assert decided.outcome == "done"
    decide_runs = traced.runs()
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = [line["turn_id"] for line in lines if line["event"] == "draft_entries"]
    assert len(ids) == 2 and ids[0] != ids[1]
    assert start_runs and {meta.get("turn_id") for meta in _metadata(start_runs)} == {ids[0]}
    assert decide_runs and {meta.get("turn_id") for meta in _metadata(decide_runs)} == {ids[1]}
    version = drafts_tests.chat.Prompt(drafts_tests.PROMPT).version
    assert {meta.get("prompt_drafts") for meta in _metadata(start_runs)} == {version}
    searched = _searched(start_runs + decide_runs)
    for canary in DRAFT_CANARIES:
        assert canary not in searched, canary


REPLY_CANARIES = (
    "CANARY",
    world.SHARED,
    world.COACH_A,
    "Coach A",
    replies_tests.PROMPT,
    "walk after dinner",
    "NOTE-keep it warm",
)


def test_a_reply_draft_run_and_its_approval_are_masked_and_carry_their_turn_id(store_conn, traced):
    """The thread, the note, the draft, the prompt and the IDs stay out of each run (T11.6b)."""
    relationships = world.build(store_conn)
    replies_tests._switch(store_conn, relationships[world.SHARED], "reply")
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    replies_tests._send(store_conn, relationships, replies_tests.CLIENT_TEXT)
    replies_tests._send(store_conn, relationships, replies_tests.COACH_TEXT, sender=world.COACH_A)
    model = replies_tests._model(replies_tests._reply())
    replier, started = replies_tests._start(model, relationships, note="NOTE-keep it warm")
    assert started.outcome == "pending"
    start_runs = traced.runs()
    traced.sent.clear()
    edited = replier.decide(replies_tests._context(model), "edit", "CANARY-EDIT see you soon")
    assert edited.outcome == "approved"
    decide_runs = traced.runs()
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = [line["turn_id"] for line in lines if line["event"] == "reply_draft"]
    assert len(ids) == 2 and ids[0] != ids[1]
    assert start_runs and {meta.get("turn_id") for meta in _metadata(start_runs)} == {ids[0]}
    assert decide_runs and {meta.get("turn_id") for meta in _metadata(decide_runs)} == {ids[1]}
    version = replies_tests.chat.Prompt(replies_tests.PROMPT).version
    assert {meta.get("prompt_reply") for meta in _metadata(start_runs)} == {version}
    searched = _searched(start_runs + decide_runs)
    logged = stream.getvalue()
    for canary in REPLY_CANARIES:
        assert canary not in searched, canary
        assert canary not in logged, canary


NOTE_CANARIES = (
    "CANARY",
    world.SHARED,
    world.COACH_A,
    "Coach A",
    notes_tests.PROMPT,
    "oats",
    "dumbbells",
)


def test_a_note_draft_run_and_its_decision_are_masked_and_carry_their_turn_id(store_conn, traced):
    """The client's messages, the notes, the edit, the prompt and the IDs stay out (T11.16)."""
    relationships = world.build(store_conn)
    ai_consents.give(
        store_conn,
        world.SHARED,
        client_notes.PURPOSE,
        client_notes.version(),
        relationships[world.SHARED],
    )
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    notes_tests._send(store_conn, relationships, notes_tests.CLIENT_TEXT)
    model = notes_tests._model(notes_tests._plan(notes_tests.GOOD, notes_tests.EQUIPMENT))
    drafter, started = notes_tests._start(model)
    assert started.outcome == "pending"
    start_runs = traced.runs()
    traced.sent.clear()
    done = drafter.decide(
        notes_tests._context(model),
        [{"action": "edit", "text": "CANARY-EDIT likes oats"}, {"action": "reject", "text": ""}],
    )
    assert done.outcome == "saved"
    decide_runs = traced.runs()
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = [line["turn_id"] for line in lines if line["event"] == "note_draft"]
    assert len(ids) == 2 and ids[0] != ids[1]
    assert start_runs and {meta.get("turn_id") for meta in _metadata(start_runs)} == {ids[0]}
    assert decide_runs and {meta.get("turn_id") for meta in _metadata(decide_runs)} == {ids[1]}
    version = notes_tests.chat.Prompt(notes_tests.PROMPT).version
    assert {meta.get(tracing.PROMPT_NOTES_KEY) for meta in _metadata(start_runs)} == {version}
    searched = _searched(start_runs + decide_runs)
    logged = stream.getvalue()
    for canary in NOTE_CANARIES:
        assert canary not in searched, canary
        assert canary not in logged, canary


FOODS_CANARIES = (
    "CANARY",
    world.SHARED,
    world.COACH_A,
    "Coach A",
    foods_tests.PROMPT,
    foods_tests.OATS,
    foods_tests.BANANA,
    "2345",
)


def test_a_foods_draft_run_and_its_save_are_masked_and_carry_their_turn_id(store_conn, traced):
    """The messages, the target, the foods, the prompt and the IDs stay out of each run (T11.15)."""
    relationships = world.build(store_conn)
    foods_tests._switch(store_conn, relationships[world.SHARED], "foods")
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    foods_tests._send(store_conn, relationships, foods_tests.CLIENT_TEXT)
    model = foods_tests._model(
        foods_tests._draft(
            foods_tests._idea(foods_tests.OATS), foods_tests._idea(foods_tests.BANANA)
        )
    )
    drafter, started = foods_tests._start(model)
    assert started.outcome == "pending"
    start_runs = traced.runs()
    traced.sent.clear()
    saved = drafter.decide(foods_tests._context(model), "save", started.rows)
    assert saved.outcome == "saved"
    decide_runs = traced.runs()
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = [line["turn_id"] for line in lines if line["event"] == "foods_draft"]
    assert len(ids) == 2 and ids[0] != ids[1]
    assert start_runs and {meta.get("turn_id") for meta in _metadata(start_runs)} == {ids[0]}
    assert decide_runs and {meta.get("turn_id") for meta in _metadata(decide_runs)} == {ids[1]}
    version = foods_tests.chat.Prompt(foods_tests.PROMPT).version
    assert {meta.get("prompt_foods") for meta in _metadata(start_runs)} == {version}
    searched = _searched(start_runs + decide_runs)
    logged = stream.getvalue()
    for canary in FOODS_CANARIES:
        assert canary not in searched, canary
        assert canary not in logged, canary


DISH_CANARIES = (
    "CANARY",
    world.SHARED,
    world.COACH_A,
    "Coach A",
    dishes_tests.OATS,
    dishes_tests.CHICKEN,
    dishes_tests.PROMPT,
    "Cook it.",
)


def test_a_dish_run_its_pick_and_its_approval_are_masked_and_carry_their_turn_id(
    store_conn, traced
):
    """The plan's foods, the dishes, the recipe, the prompt and the IDs stay out (T11.9)."""
    dishes_tests.build_plan_world(store_conn)
    dishes_tests._recipe(store_conn, name="CANARY-RECIPE bowl")
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    reply = dishes_tests._reply(dishes_tests._idea(name="CANARY-DISH porridge"))
    model = dishes_tests._model(reply)
    suggester, started = dishes_tests._start(model)
    assert [dish["source"] for dish in started.dishes] == ["recipe", "model"]
    start_runs = traced.runs()
    traced.sent.clear()
    suggester.choose(dishes_tests._context(model), 1)
    done = suggester.decide(
        dishes_tests._context(model), approve=True, day=dishes_tests.metrics.berlin_day()
    )
    assert done.outcome == "logged"
    step_runs = traced.runs()
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    ids = [line["turn_id"] for line in lines if line["event"] == "dish_suggestions"]
    assert len(ids) == 3 and len(set(ids)) == 3
    assert start_runs and {meta.get("turn_id") for meta in _metadata(start_runs)} == {ids[0]}
    version = dishes_tests.chat.Prompt(dishes_tests.PROMPT).version
    assert {meta.get("prompt_dishes") for meta in _metadata(start_runs)} == {version}
    searched = _searched(start_runs + step_runs)
    logged = stream.getvalue()
    for canary in DISH_CANARIES:
        assert canary not in searched, canary
        assert canary not in logged, canary


def _values_under(key: str, value):
    """Yield every value found under the key anywhere in the value."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name == key:
                yield item
            yield from _values_under(key, item)
    elif isinstance(value, list):
        for item in value:
            yield from _values_under(key, item)


# --- The key and the turn_id (AC 1, AC 3) -------------------------------------------------------


def test_the_key_is_never_logged_or_sent_in_a_payload(index, traced):
    """The LangSmith key goes only in the request header, never in a log line or a run."""
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    obs.CANARY_ENDINGS["answer"](index)
    assert FAKE_LANGSMITH_KEY not in stream.getvalue()
    assert FAKE_LANGSMITH_KEY not in json.dumps(traced.runs())


def test_each_run_of_a_turn_carries_the_turn_id_of_its_log_line(index, traced):
    """The turn's log line and every run of its trace share one turn_id (T8.2)."""
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    result = obs.CANARY_ENDINGS["answer with tools"](index)
    [line] = [json.loads(x) for x in stream.getvalue().splitlines() if '"event": "turn"' in x]
    runs = traced.runs()
    assert line["turn_id"] == result.turn_id
    assert len(runs) > 6
    assert all(meta.get("turn_id") == result.turn_id for meta in _metadata(runs))


@pytest.mark.parametrize("with_conversation", [False, True])
def test_every_run_of_a_turn_carries_its_prompt_versions(index, traced, with_conversation):
    """The turn's prompt versions are on every run, the conversation's root run included."""
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    conversation = Conversation() if with_conversation else None
    result = obs._canary_turn(
        obs.CANARY_QUESTION,
        index,
        obs._answer_model(),
        conversation=conversation,
    )
    [line] = [json.loads(x) for x in stream.getvalue().splitlines() if '"event": "turn"' in x]
    versions = dict(result.prompts)
    assert set(versions) == {"prompt_answer", "prompt_query"}
    assert {key: line[key] for key in versions} == versions
    runs = traced.runs()
    assert runs
    for meta in _metadata(runs):
        assert {key: meta.get(key) for key in versions} == versions


def test_the_evaluation_judge_s_calls_are_masked_and_carry_the_scored_turn_s_id(traced):
    """A scored evaluation's judge calls carry the answer's turn_id and hide its texts (round 8)."""
    from src import eval_scoring, usage  # Needs the eval extra, as tests/test_eval_scoring.py.
    from tests.fakes import FakeJudgeChat

    turn_id = "0f1e2d3c-4b5a-4968-8776-655443322110"
    judge = eval_scoring.Judge(FakeJudgeChat(reason="CANARY-REASON"), usage.UsageRecorder())
    scores = eval_scoring.score_answer(
        "CANARY-QUESTION protein?",
        "CANARY-ANSWER 0.4 g/kg.",
        ["CANARY-CHUNK text."],
        judge.for_turn(turn_id),
    )
    assert all(score.score is not None for score in scores.values())
    runs = traced.runs()
    assert runs
    assert all(meta.get("turn_id") == turn_id for meta in _metadata(runs))
    searched = _searched(runs)
    for canary in ("CANARY", "claim one", "statement one", "truth one"):
        assert canary not in searched


def test_a_search_tool_name_is_kept():
    """The knowledge base search keeps its name in a trace, like the other tools."""
    assert tracing.mask({"name": search.SEARCH_TOOL}) == {"name": search.SEARCH_TOOL}


# --- The coach's client tools (T9.17) -------------------------------------------------------------

# Never in either tool's result by design (a client is a reference), so they must not reach a
# trace either: the clients' display names and the users' IDs.
CLIENT_CANARIES = ("CANARYNAME", world.COACH_A, *world.GYMERS)
# What the two results do hold for client-1 (the made-up world's week), as a trace would carry
# it: in the tool message's JSON text (quotes escaped) or as the result's own fields. The week
# gives the logged food's energy, the latest weight and the target; the list gives the logged
# days, the workouts and a follow-up reason; both give the reference and the week's Monday.
_FIELD = r'{}\\*"\s*:\s*{}\b'
CLIENT_VALUES = tuple(
    re.compile(pattern)
    for pattern in (
        r"571\.5",
        re.escape(str(world.WEIGHT)),
        r"2345",
        _FIELD.format("logged_days", 1),
        _FIELD.format("workouts", 1),
        r"few_logged_days",
        # As a JSON value: the tool's fixed description, kept in the trace, has 'client-1' as an
        # example in single quotes.
        r'\\*"client-1\\*"',
        re.escape(str(world.DAY)),
    )
)
relationships = clients_tests.relationships


@pytest.mark.parametrize("name", [coach_clients.LIST_TOOL, coach_clients.WEEK_TOOL])
def test_a_client_tool_name_is_kept(name):
    """Both client tools keep their names in a trace, like the other tools."""
    assert tracing.mask({"name": name}) == {"name": name}


@pytest.mark.parametrize("masked", [True, False])
def test_a_coach_s_client_tools_are_masked_in_a_trace(
    relationships, index_path, traced, monkeypatch, masked
):
    """Both tools' results, a week now and a past one, leave no stored value or name in a trace."""
    if not masked:
        # The check itself: with the mask switched off, the same search finds the values.
        monkeypatch.setattr(tracing, "_mask_value", lambda value, key: value)
    clients = clients_tests._clients()
    result, _ = clients_tests._turn(
        index_path,
        clients,
        tool_reply((coach_clients.LIST_TOOL, {})),
        tool_reply((coach_clients.WEEK_TOOL, {"client": "client-1"})),
        tool_reply((coach_clients.WEEK_TOOL, {"client": "client-1", "week_of": "2026-10-19"})),
        AIMessage("client-1 logged one day."),
        question="How did my clients do?",
    )
    assert result.kind == "answer"
    assert [(run.name, run.status) for run in result.tool_runs] == [
        (coach_clients.LIST_TOOL, "ok"),
        (coach_clients.WEEK_TOOL, "ok"),
        (coach_clients.WEEK_TOOL, "ok"),
    ]
    # The tools did read the stored values: the unmasked result holds the logged food's energy.
    assert "571.5" in result.tool_runs[1].result.model_dump_json()
    runs = traced.runs()
    text = json.dumps(runs)
    assert f'"name": "{coach_clients.LIST_TOOL}"' in text
    assert f'"name": "{coach_clients.WEEK_TOOL}"' in text
    searched = _searched(runs)
    found = [pattern.pattern for pattern in CLIENT_VALUES if pattern.search(searched)]
    if not masked:
        # The check itself: with the mask off, the search finds every value both results hold.
        assert found == [pattern.pattern for pattern in CLIENT_VALUES]
        return
    assert found == []
    for canary in CLIENT_CANARIES:
        assert canary not in searched, canary


@pytest.mark.parametrize("masked", [True, False])
def test_a_client_s_name_the_coach_types_and_its_mapping_never_reach_a_trace(
    relationships, index_path, traced, monkeypatch, masked
):
    """T11.24: the typed name, and the question as mapped to the reference, leave no trace."""
    if not masked:
        # The check itself: with the mask switched off, the same search finds both.
        monkeypatch.setattr(tracing, "_mask_value", lambda value, key: value)
    name = clients_tests.CANARY_NAMES[world.SHARED]
    with db.connect() as conn:
        coach = preferences.load(conn, world.COACH_A)
    result, _ = clients_tests._turn(
        index_path,
        clients_tests._clients(),
        tool_reply((coach_clients.WEEK_TOOL, {"client": "client-1"})),
        AIMessage("client-1 logged one day."),
        question=f"How did {name} do this week?",
        coach=coach,
    )
    assert result.kind == "answer"
    assert [read.reference for read in result.names_read] == ["client-1"]
    searched = _searched(traced.runs())
    found = [text for text in (name, "How did client-1 do this week?") if text in searched]
    if not masked:
        assert len(found) == 2
        return
    assert found == []
    for canary in CLIENT_CANARIES:
        assert canary not in searched, canary


# --- A client's thread in the coach's chat (T11.6a) ---------------------------------------------


def test_the_thread_tool_name_is_kept():
    """The thread tool keeps its name in a trace, like the other tools."""
    assert tracing.mask({"name": client_thread.THREAD_TOOL}) == {"name": client_thread.THREAD_TOOL}


@pytest.mark.parametrize("masked", [True, False])
def test_a_turn_that_reads_a_thread_leaves_no_message_in_a_trace(
    relationships, index_path, traced, monkeypatch, masked, store_conn
):
    """The thread's messages, both sides', and the answer quoting them never reach a trace."""
    if not masked:
        # The check itself: with the mask switched off, the same search finds the messages.
        monkeypatch.setattr(tracing, "_mask_value", lambda value, key: value)
    thread = relationships[world.SHARED]
    version = coach_thread.use_version("chat")
    ai_consents.give(store_conn, world.SHARED, "coach_thread", version, thread, "chat")
    sent = "INSERT INTO messages (relationship_id, sender_id, text, created_at) VALUES (?, ?, ?, ?)"
    store_conn.execute(
        sent,
        (
            thread,
            world.SHARED,
            crypto.seal(store_conn, "CANARYMSG client", crypto.MESSAGE_TEXT),
            "2026-10-27T07:00:00+00:00",
        ),
    )
    store_conn.execute(
        sent,
        (
            thread,
            world.COACH_A,
            crypto.seal(store_conn, "CANARYMSG coach", crypto.MESSAGE_TEXT),
            "2026-10-27T08:00:00+00:00",
        ),
    )
    clients = clients_tests._clients()
    result, _ = clients_tests._turn(
        index_path,
        clients,
        tool_reply((coach_clients.LIST_TOOL, {})),
        tool_reply((client_thread.THREAD_TOOL, {"client": "client-1"})),
        AIMessage("client-1 wrote CANARYANSWER about breakfast."),
        question="Summarise client-1's messages.",
    )
    assert [(run.name, run.status) for run in result.tool_runs][-1] == (
        client_thread.THREAD_TOOL,
        "ok",
    )
    searched = _searched(traced.runs())
    found = [canary for canary in ("CANARYMSG", "CANARYANSWER") if canary in searched]
    if not masked:
        assert found == ["CANARYMSG", "CANARYANSWER"]
        return
    assert found == []
    for canary in CLIENT_CANARIES:
        assert canary not in searched, canary


# --- A client's notes in the coach's chat and in the weekly review (T11.16) ----------------------


@pytest.mark.parametrize("masked", [True, False])
def test_a_turn_that_reads_a_clients_notes_leaves_no_note_in_a_trace(
    relationships, index_path, traced, monkeypatch, masked, store_conn
):
    """The notes the tool gives and the answer quoting them never reach a trace."""
    from src.store import notes
    from src.tools import client_notes as notes_tool

    if not masked:
        # The check itself: with the mask switched off, the same search finds the note.
        monkeypatch.setattr(tracing, "_mask_value", lambda value, key: value)
    version = client_notes.version()
    ai_consents.give(
        store_conn, world.SHARED, client_notes.PURPOSE, version, relationships[world.SHARED]
    )
    notes.add_client_note(
        store_conn,
        world.COACH_A,
        world.SHARED,
        "food_preference",
        "CANARYNOTE oats",
        version,
        prompt_version="0123456789ab",
    )
    result, _ = clients_tests._turn(
        index_path,
        clients_tests._clients(),
        tool_reply((coach_clients.LIST_TOOL, {})),
        tool_reply((notes_tool.NOTES_TOOL, {"client": "client-1"})),
        AIMessage("client-1 likes CANARYANSWER oats."),
        question="What do we know about client-1?",
    )
    assert [(run.name, run.status) for run in result.tool_runs][-1] == (
        notes_tool.NOTES_TOOL,
        "ok",
    )
    searched = _searched(traced.runs())
    found = [canary for canary in ("CANARYNOTE", "CANARYANSWER") if canary in searched]
    if not masked:
        assert found == ["CANARYNOTE", "CANARYANSWER"]
        return
    assert found == []
    for canary in CLIENT_CANARIES:
        assert canary not in searched, canary


@pytest.mark.parametrize("masked", [True, False])
def test_a_weekly_review_drafted_with_notes_leaves_no_note_in_a_trace(
    store_conn, traced, monkeypatch, masked
):
    """The <client_notes> block the review model gets, and its notes, never reach a trace."""
    from tests import test_agent_review_notes as review_notes_tests

    if not masked:
        monkeypatch.setattr(tracing, "_mask_value", lambda value, key: value)
    relationships = world.build(store_conn)
    review_notes_tests._give_notes(store_conn, relationships)
    model = review_tests._model(review_tests._draft())
    started = review_tests._start(review_tests._context(model))
    assert started.outcome == "pending"
    # The model did receive the note, so the trace had it to mask.
    assert any("CANARY-NOTE" in str(m.content) for call in model.calls for m in call)
    searched = _searched(traced.runs())
    if not masked:
        assert "CANARY-NOTE" in searched
        return
    for canary in (*REVIEW_CANARIES, "CANARY-NOTE", "client_notes"):
        assert canary not in searched, canary


# --- No other way to trace, and nothing that writes past the mask (code review round 1) ---------

ROOT = Path(__file__).resolve().parents[1]
TRACING_MODULE = ROOT / "src" / "tracing.py"
# The evaluation's LangSmith experiments (T9.33): its own unmasked client and a tracer for each
# evaluation turn, used only by scripts/run_evaluation.py (test_only_the_evaluation_script_...).
EXPERIMENTS_MODULE = ROOT / "src" / "experiments.py"
EVALUATION_SCRIPT = ROOT / "scripts" / "run_evaluation.py"
SCANNED = [*(ROOT / "src").rglob("*.py"), *(ROOT / "views").rglob("*.py")]
SCANNED += [*(ROOT / "scripts").glob("*.py"), ROOT / "app.py", ROOT / "serve.py"]
# Only src/tracing.py and src/experiments.py import langsmith (configure, traceable, trace,
# tracing_context all come from it). LangChain's own ways to trace are named too, and a retry,
# whose events carry an error's message and a reply past the anonymizer (LangGraph's RetryPolicy
# also logs the error outside the app's formatter).
TRACE_BYPASS = re.compile(
    r"^\s*(?:import|from)\s+langsmith\b"
    r"|\b(?:with_retry|RetryPolicy|retry_policy|tracing_v2_enabled|LangChainTracer)\b",
    re.MULTILINE,
)


def bypasses(source: str) -> list[str]:
    """Return what in the source would trace another way or send a retry's text."""
    return [found.strip() for found in TRACE_BYPASS.findall(source)]


# What src/experiments.py may use of the scanned names: LangSmith's client and LangChain's tracer,
# for its own unmasked runs. A retry stays refused there too (code review round 1 of T9.33).
EXPERIMENTS_ALLOWED = re.compile(r"^\s*(?:import|from)\s+langsmith\b|^LangChainTracer$")


def test_only_the_tracing_module_uses_langsmith_and_nothing_retries():
    """No module but the two tracing ones imports langsmith or traces otherwise; nothing retries."""
    found = {}
    for path in SCANNED:
        if path == TRACING_MODULE:
            continue
        hits = bypasses(path.read_text(encoding="utf-8"))
        if path == EXPERIMENTS_MODULE:
            hits = [hit for hit in hits if not EXPERIMENTS_ALLOWED.match(hit)]
        if hits:
            found[str(path.relative_to(ROOT))] = hits
    assert found == {}


def test_the_experiments_module_may_not_retry_either():
    """The experiments module's exemption covers langsmith and the tracer, never a retry."""
    hits = bypasses("from langsmith import Client\ntracer = LangChainTracer()\nm.with_retry()")
    assert [hit for hit in hits if not EXPERIMENTS_ALLOWED.match(hit)] == ["with_retry"]


# An import of src/experiments.py in any form: `from src import experiments`, the module named
# among others on one line or in parentheses over several (as ruff wraps a long import),
# `import src.experiments`, or `from src.experiments import ...`.
EXPERIMENTS_IMPORT = re.compile(
    r"^\s*(?:from\s+src\s+import\s+(?:\([^)]*|[^\n]*)\bexperiments\b"
    r"|(?:import|from)\s+src\.experiments\b)",
    re.MULTILINE,
)


def test_only_the_evaluation_script_uses_the_unmasked_experiments():
    """Only scripts/run_evaluation.py imports src/experiments.py: the app's runs stay masked."""
    found = sorted(
        str(path.relative_to(ROOT))
        for path in SCANNED
        if path not in {EXPERIMENTS_MODULE, EVALUATION_SCRIPT}
        and EXPERIMENTS_IMPORT.search(path.read_text(encoding="utf-8"))
    )
    assert found == []
    assert EXPERIMENTS_IMPORT.search(EVALUATION_SCRIPT.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "source",
    [
        "from src import experiments",
        "from src import chat, experiments, guard",
        "from src import (\n    chat,\n    experiments,\n    guard,\n)",
        "import src.experiments",
        "from src.experiments import build_client",
    ],
)
def test_the_experiments_import_scan_catches(source):
    """The scan finds each way of importing the experiments module."""
    assert EXPERIMENTS_IMPORT.search(source)


@pytest.mark.parametrize(
    "source",
    [
        "model.with_retry(stop_after_attempt=2)",
        "builder.add_node('x', f, retry_policy=RetryPolicy())",
        "from langsmith import traceable",
        "import langsmith as ls",
        "    from langsmith.run_helpers import tracing_context",
        "from langchain_core.tracers.context import tracing_v2_enabled",
        "callbacks=[LangChainTracer()]",
    ],
)
def test_the_bypass_scan_catches(source):
    """The scan finds each pattern it is meant to refuse."""
    assert bypasses(source)


@pytest.mark.parametrize(
    "source",
    ["# the word traceable in a comment", "text = 'langsmith is a service'", "x.retry_count = 2"],
)
def test_the_bypass_scan_passes_plain_text(source):
    """Plain words pass; a comment or string naming a scanned name (e.g. with_retry) fails."""
    assert bypasses(source) == []


# --- Unmasked traces in demo mode only (T9.35) ----------------------------------------------------


def _demo_setup(monkeypatch, *, tracing_on=True, demo=True, flag="true", key=FAKE_LANGSMITH_KEY):
    """Set the demo gate's four conditions as given, with fake clients on a fake session."""
    session = RecordingSession()
    # Not the machine's secrets.toml, which may hold the owner's real key and flags.
    monkeypatch.setattr(config.st, "secrets", {})
    patch_config(monkeypatch, "tracing_requested", lambda: tracing_on)
    patch_config(monkeypatch, "demo_mode", lambda: demo)
    monkeypatch.delenv(config.TRACING_DEMO_UNMASKED_FLAG_NAME, raising=False)
    monkeypatch.delenv(config.LANGSMITH_API_KEY_NAME, raising=False)
    if flag is not None:
        monkeypatch.setenv(config.TRACING_DEMO_UNMASKED_FLAG_NAME, flag)
    if key is not None:
        monkeypatch.setenv(config.LANGSMITH_API_KEY_NAME, key)
    build, build_demo = tracing.build_client, tracing.build_demo_client
    monkeypatch.setattr(
        tracing, "build_client", lambda key: build(key, session=session, batch=False)
    )
    monkeypatch.setattr(
        tracing, "build_demo_client", lambda key: build_demo(key, session=session, batch=False)
    )
    return session


@pytest.fixture
def demo_traced(monkeypatch):
    """Turn the demo-only unmasked tracing on with the fake session; return the session."""
    session = _demo_setup(monkeypatch)
    assert tracing.configure_tracing()
    yield session
    patch_config(monkeypatch, "tracing_requested", lambda: False)
    tracing.configure_tracing()


@pytest.mark.parametrize(
    ("tracing_on", "demo", "flag", "key", "unmasked"),
    [
        (True, True, "true", FAKE_LANGSMITH_KEY, True),
        (True, True, " 1 ", FAKE_LANGSMITH_KEY, True),
        (True, True, None, FAKE_LANGSMITH_KEY, False),
        (True, True, "false", FAKE_LANGSMITH_KEY, False),
        (True, True, "maybe", FAKE_LANGSMITH_KEY, False),
        (True, False, "true", FAKE_LANGSMITH_KEY, False),
        (False, True, "true", FAKE_LANGSMITH_KEY, False),
        (True, True, "true", None, False),
    ],
)
def test_traces_are_unmasked_only_with_all_four_conditions(
    monkeypatch, tracing_on, demo, flag, key, unmasked
):
    """Tracing, the key, the demo flag and demo mode must all hold; else masked or no tracing."""
    _demo_setup(monkeypatch, tracing_on=tracing_on, demo=demo, flag=flag, key=key)
    on = tracing.configure_tracing()
    assert on is (tracing_on and key is not None)
    assert tracing.demo_gate_open() is unmasked
    if on:
        client = langsmith.run_trees.get_cached_client()
        assert client._anonymizer is (tracing._masked_unless_demo if unmasked else tracing.mask)
    # No cleanup here: the autouse `tracing_is_off` fixture turns tracing off and closes the gate.


def test_the_demo_flag_is_off_by_default(monkeypatch):
    """With demo mode on but the flag unset, traces stay masked."""
    _demo_setup(monkeypatch, flag=None)
    assert not config.tracing_demo_unmasked()


def test_with_auth_configured_the_demo_flag_is_no_use(monkeypatch):
    """[auth] set means demo mode is off (real users), so the flag cannot unmask anything."""
    monkeypatch.setattr(config.st, "secrets", {config.AUTH_SECTION: {"cookie_secret": "x" * 40}})
    patch_config(monkeypatch, "tracing_requested", lambda: True)
    monkeypatch.setenv(config.TRACING_DEMO_UNMASKED_FLAG_NAME, "true")
    monkeypatch.setenv(config.DEMO_MODE_NAME, "true")
    assert config.auth_configured()
    assert not config.demo_mode()
    assert not config.tracing_demo_unmasked()


def test_a_demo_turn_sends_the_question_the_answer_and_the_tools_to_the_demo_project(
    index, demo_traced
):
    """With the gate open the payloads hold the canaries, in the demo project, with the turn_id."""
    result = obs.CANARY_ENDINGS["answer with tools"](index)
    runs = demo_traced.runs()
    assert runs
    searched = _searched(runs)
    assert "CANARY-Q" in searched
    assert "CANARY-A" in searched
    assert "CANARY-FOOD" in searched
    assert {run.get("session_name") for run in runs} == {config.LANGSMITH_DEMO_PROJECT}
    client = langsmith.run_trees.get_cached_client()
    assert client.api_url == config.LANGSMITH_ENDPOINT
    turn_ids = {meta.get("turn_id") for meta in _metadata(runs)}
    assert result.turn_id in turn_ids and None not in turn_ids
    assert FAKE_LANGSMITH_KEY not in searched


def test_a_demo_trace_never_holds_the_key(index, demo_traced):
    """Unmasked or not, neither LangSmith's key nor the model's key is in a payload."""
    obs.CANARY_ENDINGS["answer"](index)
    searched = _searched(demo_traced.runs())
    assert FAKE_LANGSMITH_KEY not in searched
    assert obs.CANARY_KEY not in searched


def test_the_gate_fails_closed_when_demo_mode_stops_being_true(index, demo_traced, monkeypatch):
    """With the client installed, a demo mode that turns off masks the next payload."""
    patch_config(monkeypatch, "demo_mode", lambda: False)
    assert not tracing.demo_gate_open()
    obs.CANARY_ENDINGS["answer"](index)
    searched = _searched(demo_traced.runs())
    for canary in obs.CANARY_TEXTS:
        assert canary not in searched, canary


def test_the_gate_fails_closed_when_the_check_raises(monkeypatch, demo_traced):
    """An error while reading demo mode (e.g. a broken secrets file) masks the payload."""

    def broken() -> bool:
        """Fail as an unreadable secrets file might."""
        raise RuntimeError("secrets unreadable")

    patch_config(monkeypatch, "demo_mode", broken)
    assert tracing.demo_gate_open() is False
    assert tracing._masked_unless_demo({"question": "CANARY-Q"}) == {"question": config.TRACE_MASK}


def test_turning_tracing_off_closes_the_gate_at_once(demo_traced, monkeypatch):
    """After tracing is turned off, a thread still on through the demo client sends masked."""
    assert tracing.demo_gate_open()
    patch_config(monkeypatch, "tracing_requested", lambda: False)
    assert tracing.configure_tracing() is False
    assert not tracing.demo_gate_open()
    assert tracing._masked_unless_demo({"question": "CANARY-Q"}) == {"question": config.TRACE_MASK}


def test_leaving_the_demo_installs_the_masked_client_again(monkeypatch, demo_traced):
    """Demo mode off with tracing still on: the next run installs the masked client again."""
    patch_config(monkeypatch, "demo_mode", lambda: False)
    assert tracing.configure_tracing()
    assert langsmith.run_trees.get_cached_client()._anonymizer is tracing.mask
    assert not tracing.demo_gate_open()


def test_a_demo_trace_s_error_keeps_only_its_class_name(demo_traced):
    """With the gate open an error is still reduced to its class name, as in T9.33's experiments."""
    error = {"error": "RuntimeError('CANARY-ERR provider reply')\nTraceback (most recent call)"}
    assert tracing._masked_unless_demo(error) == {"error": "RuntimeError"}
    assert tracing._masked_unless_demo({"question": "CANARY-Q"}) == {"question": "CANARY-Q"}


def test_a_demo_coach_turn_sends_the_client_tools_results_unmasked(
    relationships, index_path, demo_traced
):
    """A coach's turn in demo mode shows its question, tool arguments and results, and answer."""
    clients = clients_tests._clients()
    result, _ = clients_tests._turn(
        index_path,
        clients,
        tool_reply((coach_clients.LIST_TOOL, {})),
        tool_reply((coach_clients.WEEK_TOOL, {"client": "client-1"})),
        AIMessage("client-1 logged one day."),
        question="How did my clients do?",
    )
    assert result.kind == "answer"
    runs = demo_traced.runs()
    assert {run.get("session_name") for run in runs} == {config.LANGSMITH_DEMO_PROJECT}
    searched = _searched(runs)
    assert "How did my clients do?" in searched
    assert "client-1 logged one day." in searched
    # A tool argument, and a value only the week tool's result holds (the logged food's energy).
    assert '"args": {"client": "client-1"}' in searched
    assert "571.5" in searched
    assert FAKE_LANGSMITH_KEY not in searched


def test_a_photo_s_run_and_decision_send_nothing_even_with_the_demo_gate_open(
    store_conn, demo_traced
):
    """The file, its description and the cards reach no trace, unmasked or masked (T11.10)."""
    world.build(store_conn)
    media_tests.ai_consents.give(
        store_conn, world.SHARED, media_tests.media.PURPOSE, media_tests.media.consent_version()
    )
    assert tracing.demo_gate_open()
    first = media_tests._media_model(media_tests.DESCRIPTION)
    draft = media_tests._draft_model(media_tests.ONE_FOOD)
    drafter, started = media_tests._start(first, draft)
    assert started.outcome == "pending"
    decided = drafter.decide(media_tests._context(first, draft), [{"action": "approve"}])
    assert decided.outcome == "done" and len(first.calls) == 1 and len(draft.calls) == 1
    assert demo_traced.runs() == []
    # The control: the same fake called outside the workflow is traced, unmasked, with its text,
    # so the empty list above is the workflow's doing, not a session that records nothing.
    control = media_tests._media_model("CANARY-CONTROL two eggs")
    control.invoke("CANARY-CONTROL question")
    sent = json.dumps(demo_traced.runs())
    assert "CANARY-CONTROL two eggs" in sent


def test_untraced_turns_tracing_off_only_inside_its_block(traced):
    """A call inside untraced() sends nothing; the next call outside it is traced (masked)."""
    model = media_tests._media_model("inside", "outside")
    with tracing.untraced():
        model.invoke("first")
    assert traced.runs() == []
    model.invoke("second")
    assert traced.runs()
