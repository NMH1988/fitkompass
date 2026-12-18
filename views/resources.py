"""Cached resources: built once per app process and shared by every view (not built twice).

In the public demo a visitor's own key gives that session clients of its own instead (T11.56).
Every client of the owner's key is metered against the app's daily spend ceiling (T11.68,
`src/spend.py`); the public demo's replays and a visitor's own clients are not.
"""

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import streamlit as st
from streamlit import runtime
from streamlit.runtime.scriptrunner import get_script_run_ctx

from src import (
    account,
    chat,
    coach_thread,
    config,
    demo,
    demo_sessions,
    dishes,
    drafting,
    llm,
    media,
    note_drafting,
    replay,
    spend,
)
from src.rag import fetch, hybrid, store


def index():
    """Return the knowledge base index: the session's own with a visitor's key, else the shared."""
    key = visitor_key()
    if key is not None:
        # Its own embeddings client, so the visitor's key never reaches the shared index (T11.56).
        # The download runs first, outside the per-session stores, which other sessions share.
        fetch.ensure_index()
        build = lambda: store.open_index(embeddings=llm.build_embeddings(api_key=key))  # noqa: E731
        return public_sessions().client(_session_id(), "index", build)
    return _shared_index()


def forget_index() -> None:
    """Open the index again on its next use, e.g. once the owner has rebuilt it."""
    _shared_index.clear()
    keyword_index.clear()
    if config.public_demo():
        public_sessions().forget_client(_session_id(), "index")


@st.cache_resource(show_spinner=False)
def _shared_index():
    """Open the knowledge base index once per app process; restart the app after a rebuild."""
    if config.public_demo():
        # The host has no index of its own: the published one is downloaded on first use.
        fetch.ensure_index()
        return store.open_index(embeddings=replay.ReplayEmbeddings(replay_book()))
    if config.demo_recording():
        metered = llm.build_embeddings(meter=spend_meter())
        recording = replay.RecordingEmbeddings(metered, replay_book())
        return store.open_index(embeddings=recording)
    return store.open_index(meter=spend_meter())


@st.cache_resource(show_spinner=False)
def keyword_index(_chroma):
    """Build the BM25 index of the knowledge base once per app process (T3.3)."""
    # The leading underscore keeps Streamlit from hashing the Chroma object; the cache is cleared
    # together with index, so it always matches the index the app holds.
    return hybrid.build_keyword_index(_chroma)


def chat_model():
    """Build the answer model's client once per app process."""
    return _client("chat", llm.build_chat_model)


def coach_chat_model():
    """Build a coach's answer model's client once per process, pinned as consent (b) says."""
    return _client("coach_chat", coach_thread.build_chat_model)


def note_model():
    """Build the client note drafts' model client once per process, pinned as consent (e) says."""
    return _client("notes", note_drafting.build_model)


def translation_model():
    """Build the query translation model's client once per app process."""
    return _client(
        "translation",
        lambda **key: llm.build_chat_model(
            config.QUERY_TRANSLATION_MODEL, config.QUERY_TRANSLATION_MAX_TOKENS, **key
        ),
    )


def review_model():
    """Build the weekly review model's client once per app process (T9.16), pinned (T11.14)."""
    return _client("review", coach_thread.build_review_model)


def foods_model():
    """Build the suggested foods draft model's client once per app process (T11.15), pinned."""
    return _client("foods", coach_thread.build_foods_model)


def draft_model():
    """Build the model that drafts log entries from a gymer's messages once per process (T11.5)."""
    return _client("drafts", drafting.build_model)


def media_model(kind: str):
    """Build the first call's client for a photo or a voice note once per process (T11.10)."""
    which = "voice" if kind == "voice" else "photo"
    return _client(f"media_{which}", lambda **key: media.build_model(which, **key))


def dish_model():
    """Build the model that names dishes for a meal of the coach's plan once per process (T11.9)."""
    return _client("dishes", dishes.build_model)


@st.cache_resource(show_spinner=False)
def manifest():
    """Read the approved sources once, for the journal and corrections on the source cards."""
    return chat.manifest_by_id()


@st.cache_resource(show_spinner=False)
def demo_store() -> Path:
    """Make the demo database once per app process, seeded with the synthetic users (T9.5, D18)."""
    # A temporary folder that lives as long as the process (the cache holds it); the real store in
    # data/store/ is never opened in demo mode.
    folder = tempfile.TemporaryDirectory(prefix="fitkompass-demo-")
    _DEMO_FOLDERS.append(folder)
    path = Path(folder.name) / "demo.sqlite3"
    seed_store(path)
    return path


def seed_store(path: Path) -> None:
    """Make a demo database at this path and seed it with the made-up users (T9.5, T11.56)."""
    with account.open_store(path) as conn:
        demo.seed(conn)


@st.cache_resource(show_spinner=False)
def public_sessions() -> demo_sessions.SessionStores:
    """Hold the public demo's per-session stores, once per app process (T11.56)."""
    # Through a lambda, so seed_store is looked up at each new store (a test may wrap it).
    stores = demo_sessions.SessionStores(
        lambda path: seed_store(path),
        ttl_seconds=config.PUBLIC_DEMO_SESSION_TTL_SECONDS,
        max_sessions=config.PUBLIC_DEMO_MAX_SESSIONS,
        grace_seconds=config.PUBLIC_DEMO_DISCONNECT_GRACE_SECONDS,
    )
    # So a visitor's store and key go on time even when no other visitor comes.
    demo_sessions.start_sweeper(stores, _session_active, config.PUBLIC_DEMO_SWEEP_SECONDS)
    return stores


def session_store() -> Path:
    """Return this browser session's own store in the public demo; raise DemoFull when full."""
    return public_sessions().path_for(_session_id(), _session_active)


def _session_id() -> str:
    """Return the ID Streamlit gave this browser session."""
    context = get_script_run_ctx()
    if context is None:  # never on a page's run: a store is tied to a session
        raise RuntimeError("no session")
    return context.session_id


def _session_active(session_id: str) -> bool:
    """Return whether Streamlit still serves this browser session (always, with no runtime)."""
    # AppTest runs with no runtime: there only the time limit deletes a store.
    if not runtime.exists():
        return True
    return runtime.get_instance().is_active_session(session_id)


@st.cache_resource(show_spinner=False)
def replay_book() -> replay.ReplayBook:
    """Read the recorded model replies once per process; writable while recording (T11.56)."""
    return replay.ReplayBook.load(config.DEMO_REPLAYS_PATH, writable=config.demo_recording())


def _client(role: str, build: Callable[..., Any]) -> Any:
    """Return a role's model client: shared by the process, the session's own, or a replay."""
    # The public demo holds no key: a replaying client never builds a real one. A visitor who
    # gave their own key gets clients of their own, built by the same builders (so the allowlist,
    # the caps and the provider pins the consent texts name still hold), never shared (T11.56).
    if config.public_demo():
        key = visitor_key()
        if key is None:
            return replay.ReplayChatModel(replay_book(), role)
        return public_sessions().client(_session_id(), role, lambda: build(api_key=key))
    return _shared_client(role, build)


@st.cache_resource(show_spinner=False)
def _shared_client(role: str, _build: Callable[..., Any]) -> Any:
    """Build a role's client once per app process (the builder is not part of the cache key)."""
    # While recording, the real client (built and checked by src/llm.py) is wrapped and its
    # replies written down. Either way its calls count against the daily spend ceiling (T11.68).
    if config.demo_recording():
        return spend.MeteredChatModel(
            replay.RecordingChatModel(_build(), replay_book(), role), spend_meter()
        )
    return spend.MeteredChatModel(_build(), spend_meter())


@st.cache_resource(show_spinner=False)
def spend_meter() -> spend.SpendMeter:
    """Return the meter of the owner's key's daily spend, kept in the store (T11.68)."""
    # The demo's own store in demo mode, else STORE_PATH; the public demo meters nothing, as it
    # never builds a client of the owner's key.
    return spend.SpendMeter(_spend_store)


def _spend_store() -> Path:
    """Return the file the day's spend is kept in: the demo store in demo mode, else STORE_PATH."""
    return demo_store() if config.demo_mode() else config.STORE_PATH


def visitor_key() -> str | None:
    """Return the key this session's visitor gave in the public demo, or None (T11.56)."""
    if not config.public_demo():
        return None
    return public_sessions().key_for(_session_id())


def keep_visitor_key(key: str) -> bool:
    """Keep the visitor's key for this session only; False when the session has no store."""
    return public_sessions().set_key(_session_id(), key)


def forget_visitor_key() -> None:
    """Forget this session's key and every client built with it."""
    public_sessions().forget_key(_session_id())


# Keeps each demo folder alive (and deleted at exit) while the cached path is in use.
_DEMO_FOLDERS: list[tempfile.TemporaryDirectory] = []
