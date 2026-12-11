"""The public demo's per-session stores and its check for a key on the server (T11.56)."""

import gc
import logging
import threading
from pathlib import Path

import pytest

from src import config, demo_sessions
from src.config import environment


class Clock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current time."""
        return self.now


def _seed(path: Path) -> None:
    """Write a stand-in database file."""
    path.write_text("seeded", encoding="utf-8")


def _stores(clock: Clock, max_sessions: int = 3) -> demo_sessions.SessionStores:
    """Return a store keeper with a one-hour limit on the test clock."""
    return demo_sessions.SessionStores(
        _seed, ttl_seconds=3600, max_sessions=max_sessions, clock=clock
    )


def _active(*session_ids: str):
    """Return a check that says only these sessions are still served."""
    return lambda session_id: session_id in session_ids


def test_each_session_gets_its_own_seeded_store_and_keeps_it():
    """Two sessions get two files; a session's later run gets its own file again."""
    stores = _stores(Clock())
    first = stores.path_for("a", _active("a", "b"))
    second = stores.path_for("b", _active("a", "b"))
    assert first != second and first.parent != second.parent
    assert first.read_text(encoding="utf-8") == "seeded"
    assert stores.path_for("a", _active("a", "b")) == first
    assert len(stores) == 2


def test_an_ended_session_s_store_is_deleted_at_the_next_run():
    """Once Streamlit no longer serves a session, its folder goes at any session's next run."""
    stores = _stores(Clock())
    ended = stores.path_for("a", _active("a"))
    stores.path_for("b", _active("b"))
    assert not ended.parent.exists()
    assert len(stores) == 1


def test_a_store_unused_for_longer_than_the_limit_is_deleted_and_a_new_one_made():
    """After the time limit a store is deleted, its own session's included (it starts afresh)."""
    clock = Clock()
    stores = _stores(clock)
    old = stores.path_for("a", _active("a", "b"))
    clock.now = 3601
    new = stores.path_for("a", _active("a", "b"))
    assert new != old and not old.parent.exists() and new.exists()


def test_a_store_used_within_the_limit_is_kept():
    """Each run resets the time limit."""
    clock = Clock()
    stores = _stores(clock)
    path = stores.path_for("a", _active("a"))
    for _ in range(3):
        clock.now += 3000
        assert stores.path_for("a", _active("a")) == path


def test_a_session_above_the_cap_is_refused_until_a_store_is_freed():
    """At the cap a new session gets DemoFull; once one ends, it gets a store."""
    stores = _stores(Clock(), max_sessions=1)
    stores.path_for("a", _active("a", "b"))
    with pytest.raises(demo_sessions.DemoFull):
        stores.path_for("b", _active("a", "b"))
    assert stores.path_for("b", _active("b")).exists()


def test_a_failed_seed_leaves_no_folder_and_no_store():
    """A seed that fails removes its folder and keeps nothing."""
    made: list[Path] = []

    def broken(path: Path) -> None:
        """Remember the path, then fail."""
        made.append(path)
        raise RuntimeError("seed failed")

    stores = demo_sessions.SessionStores(broken, ttl_seconds=60, max_sessions=2)
    with pytest.raises(RuntimeError):
        stores.path_for("a", _active("a"))
    assert not made[0].parent.exists()
    assert len(stores) == 0


@pytest.fixture
def no_server_keys(monkeypatch):
    """Clear every key the public demo checks for, in the environment and the secrets."""
    for name in config.SERVER_KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(environment, "_secret", lambda name: None)
    monkeypatch.setattr(environment, "secrets_file_broken", lambda: False)


@pytest.mark.usefixtures("no_server_keys")
@pytest.mark.parametrize("name", config.SERVER_KEY_NAMES)
def test_any_server_key_in_the_environment_or_the_secrets_counts(monkeypatch, name):
    """The OpenRouter, USDA or LangSmith key, in either place, makes server_key_set() true."""
    assert not config.server_key_set()
    monkeypatch.setenv(name, "x-not-a-real-key")
    assert config.server_key_set()
    monkeypatch.delenv(name)
    monkeypatch.setattr(environment, "_secret", lambda asked: "x" if asked == name else None)
    assert config.server_key_set()


@pytest.mark.usefixtures("no_server_keys")
def test_blank_values_are_no_key_but_a_broken_secrets_file_counts(monkeypatch):
    """Whitespace is no key; a secrets file that cannot be parsed may hide one, so it counts."""
    for name in config.SERVER_KEY_NAMES:
        monkeypatch.setenv(name, "  ")
    assert not config.server_key_set()
    monkeypatch.setattr(environment, "secrets_file_broken", lambda: True)
    assert config.server_key_set()


# --- A visitor's own key (T11.56) ---


def test_a_key_is_kept_per_session_and_never_shown_by_the_keeper():
    """Each session reads only its own key, and no repr of the keeper or a store shows it."""
    stores = _stores(Clock())
    stores.path_for("a", _active("a", "b"))
    stores.path_for("b", _active("a", "b"))
    assert stores.set_key("a", "sk-test-key-of-a")
    assert stores.key_for("a") == "sk-test-key-of-a"
    assert stores.key_for("b") is None
    shown = repr(stores._stores) + str(stores._stores["a"].key) + repr(stores._stores["a"].key)
    assert "sk-test-key-of-a" not in shown


def test_a_key_needs_the_session_s_store():
    """A session with no store keeps no key (the page then says the key was not taken)."""
    stores = _stores(Clock())
    assert not stores.set_key("a", "sk-test-key-of-a")
    assert stores.key_for("a") is None


def test_a_client_is_built_once_per_session_and_only_with_a_key():
    """No key, no client; with one, the role's client is built once and is the session's own."""
    stores = _stores(Clock())
    stores.path_for("a", _active("a", "b"))
    stores.path_for("b", _active("a", "b"))
    with pytest.raises(LookupError):
        stores.client("a", "chat", object)
    stores.set_key("a", "sk-test-key-of-a")
    stores.set_key("b", "sk-test-key-of-b")
    first = stores.client("a", "chat", object)
    assert stores.client("a", "chat", object) is first
    assert stores.client("b", "chat", object) is not first
    stores.forget_client("a", "chat")
    assert stores.client("a", "chat", object) is not first


def test_a_new_or_forgotten_key_drops_the_session_s_clients():
    """Changing or forgetting the key leaves no client built with the old one."""
    stores = _stores(Clock())
    stores.path_for("a", _active("a"))
    stores.set_key("a", "sk-test-key-of-a")
    first = stores.client("a", "chat", object)
    stores.set_key("a", "sk-test-other-key")
    assert stores.client("a", "chat", object) is not first
    stores.forget_key("a")
    assert stores.key_for("a") is None
    with pytest.raises(LookupError):
        stores.client("a", "chat", object)


def test_the_key_goes_with_the_session_s_store():
    """An ended session's store is deleted with its key and its clients."""
    stores = _stores(Clock())
    stores.path_for("a", _active("a"))
    stores.set_key("a", "sk-test-key-of-a")
    stores.path_for("b", _active("b"))
    assert stores.key_for("a") is None
    assert "a" not in stores._stores


def _graced(clock: Clock, grace: float = 600) -> demo_sessions.SessionStores:
    """Return a store keeper with a one-hour limit and a grace period for a lost connection."""
    return demo_sessions.SessionStores(
        _seed, ttl_seconds=3600, max_sessions=3, grace_seconds=grace, clock=clock
    )


def test_a_session_back_within_the_grace_period_keeps_its_store():
    """A browser that loses its connection for a moment comes back to the same store and key."""
    clock = Clock()
    stores = _graced(clock)
    path = stores.path_for("a", _active("a"))
    stores.set_key("a", "sk-test-key-of-a")
    stores.path_for("b", _active("b"))  # "a" is away: not active
    clock.now = 599
    stores.path_for("b", _active("b"))
    assert path.exists() and stores.key_for("a") == "sk-test-key-of-a"
    clock.now = 900
    assert stores.path_for("a", _active("a", "b")) == path
    clock.now = 1600  # away again, but the earlier time away no longer counts
    stores.path_for("b", _active("b"))
    assert path.exists()


def test_a_session_away_past_the_grace_period_loses_its_store():
    """Once a session has been inactive for the whole grace period, its store and key go."""
    clock = Clock()
    stores = _graced(clock)
    path = stores.path_for("a", _active("a"))
    stores.set_key("a", "sk-test-key-of-a")
    stores.path_for("b", _active("b"))
    clock.now = 600
    stores.path_for("b", _active("b"))
    assert not path.parent.exists()
    assert stores.key_for("a") is None


def test_a_client_is_built_outside_the_shared_lock():
    """A build (which may download the index) never holds up another session's store."""
    stores = _stores(Clock())
    stores.path_for("a", _active("a", "b"))
    stores.set_key("a", "sk-test-key-of-a")

    def build():
        """Use the keeper from inside the build, as another session's run would."""
        stores.path_for("b", _active("a", "b"))  # would deadlock if the lock were held
        return object()

    built = stores.client("a", "chat", build)
    assert stores.client("a", "chat", object) is built
    assert len(stores) == 2


def test_a_client_built_with_a_key_forgotten_meanwhile_is_not_kept():
    """A key forgotten or changed while its client was built leaves no client of the old key."""
    stores = _stores(Clock())
    stores.path_for("a", _active("a"))
    stores.set_key("a", "sk-test-key-of-a")

    def build():
        """Change the key while the client is built."""
        stores.set_key("a", "sk-test-other-key")
        return object()

    with pytest.raises(LookupError):
        stores.client("a", "chat", build)
    assert stores._stores["a"].clients == {}


def test_a_store_is_seeded_outside_the_shared_lock_and_counts_against_the_cap():
    """Seeding never holds the lock, and a store being seeded already takes a place."""
    holder: dict[str, demo_sessions.SessionStores] = {}
    seen: list[int] = []

    def seed(path: Path) -> None:
        """Check the keeper from inside the seed, as another session's run would."""
        seen.append(len(holder["stores"]))  # would deadlock if the lock were held
        if len(seen) == 1:
            with pytest.raises(demo_sessions.DemoFull):
                holder["stores"].path_for("b", _active("a", "b"))
        _seed(path)

    holder["stores"] = demo_sessions.SessionStores(seed, ttl_seconds=60, max_sessions=1)
    path = holder["stores"].path_for("a", _active("a", "b"))
    assert path.read_text(encoding="utf-8") == "seeded"
    assert seen == [0]


def test_a_full_demo_frees_stores_left_long_ago_for_a_new_visitor():
    """After a quiet spell, a new visitor gets a place at once; the oldest idle store goes first."""
    clock = Clock()
    stores = demo_sessions.SessionStores(
        _seed, ttl_seconds=7200, max_sessions=2, grace_seconds=600, clock=clock
    )
    old = stores.path_for("a", _active("a"))
    clock.now = 100
    newer = stores.path_for("b", _active("b"))
    clock.now = 1800  # both left long ago; neither the grace nor the time limit has run yet
    path = stores.path_for("c", _active("c"))
    assert path.exists() and newer.exists()
    assert not old.parent.exists()
    assert len(stores) == 2


def test_a_full_demo_keeps_stores_used_within_the_grace_period():
    """A store used less than the grace period ago is kept, and the new visitor waits."""
    clock = Clock()
    stores = demo_sessions.SessionStores(
        _seed, ttl_seconds=7200, max_sessions=2, grace_seconds=600, clock=clock
    )
    first = stores.path_for("a", _active("a"))
    second = stores.path_for("b", _active("b"))
    clock.now = 500
    with pytest.raises(demo_sessions.DemoFull):
        stores.path_for("c", _active("c"))
    assert first.exists() and second.exists()


def test_the_timer_deletes_a_gone_session_s_store_with_no_other_visitor():
    """With no visitor at all, the timer's sweeps delete a store and its key once due."""
    clock = Clock()
    stores = _graced(clock)
    path = stores.path_for("a", _active("a"))
    stores.set_key("a", "sk-test-key-of-a")
    gone = _active()
    stores.sweep(gone)  # the timer's first tick sees the session gone
    clock.now = 599
    stores.sweep(gone)
    assert path.exists()
    clock.now = 600
    stores.sweep(gone)
    assert not path.parent.exists()
    assert stores.key_for("a") is None


def test_the_sweeper_thread_sweeps_on_each_tick_and_stops(caplog):
    """The thread sweeps until told to stop, survives a failed sweep and logs no message."""
    caplog.set_level(logging.DEBUG, logger="src")
    clock = Clock()
    stores = _graced(clock, grace=0)
    path = stores.path_for("a", _active("a"))
    ticks = threading.Semaphore(0)
    calls = []

    def is_active(session_id):
        """Fail the first sweep, then report the session gone; count each call."""
        calls.append(session_id)
        ticks.release()
        if len(calls) == 1:
            raise RuntimeError("first sweep fails")
        return False

    stop = threading.Event()
    thread = demo_sessions.start_sweeper(stores, is_active, 0.01, stop)
    assert ticks.acquire(timeout=5) and ticks.acquire(timeout=5)
    stop.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert not path.parent.exists()
    failed = [r for r in caplog.records if r.getMessage() == "public_demo_sweep"]
    assert [r.status for r in failed] == ["failed"]
    assert "first sweep fails" not in caplog.text
    assert not any(r.exc_info for r in caplog.records)


def test_the_sweeper_thread_ends_when_its_keeper_is_dropped():
    """A keeper dropped (a cleared cache) ends its timer instead of being kept alive by it."""
    stores = _stores(Clock())
    thread = demo_sessions.start_sweeper(stores, _active(), 0.01)
    del stores
    gc.collect()
    thread.join(timeout=5)
    assert not thread.is_alive()
