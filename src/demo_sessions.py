"""The public demo's stores: one temporary, seeded store per browser session (T11.56).

In the public demo every visitor gets a store of their own, so no visitor sees what another one
entered. A store is a temporary folder holding the demo database and, next to it, the weekly
review's threads (`src/agent/review_threads.py`), seeded with the made-up users when the session
first runs. It is deleted once Streamlit has not known its session as active for a grace period
(`config.PUBLIC_DEMO_DISCONNECT_GRACE_SECONDS`, longer than the time Streamlit keeps a disconnected
session for its browser to come back), or once it has not been used for
`config.PUBLIC_DEMO_SESSION_TTL_SECONDS`, whichever comes first. The check runs at every session's
run and, so that a store and its key never wait for the next visitor, on a timer
(`start_sweeper()`, every `config.PUBLIC_DEMO_SWEEP_SECONDS`). At most
`config.PUBLIC_DEMO_MAX_SESSIONS` stores live at once; when the demo is full, a store inactive and
unused for the grace period goes at once to make room. Nothing here reads or writes `data/store/`.

Seeding a store and building a client (which may download the index first) run outside the lock
every session shares, so one slow session never holds up the others' pages.

A visitor may also give their own OpenRouter key. It is kept with the session's store, in this
process's memory only, and goes with it; so do the model and embedding clients built with it, so
no two sessions ever share a client and a forgotten key leaves no client behind.
"""

import logging
import tempfile
import threading
import time
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src import llm

STORE_FILE_NAME = "demo.sqlite3"

logger = logging.getLogger(__name__)


class DemoFull(Exception):
    """Raised when the public demo already holds as many sessions' stores as it may."""


class _Secret:
    """Holds a visitor's key so that no repr, log line or error message can show it."""

    __slots__ = ("_value",)

    def __init__(self, value: str):
        """Keep the key."""
        self._value = value

    def reveal(self) -> str:
        """Return the key, for the one place that builds a client with it."""
        return self._value

    def __repr__(self) -> str:
        """Show that a key is held, never the key."""
        return "<hidden>"

    __str__ = __repr__


@dataclass
class _Store:
    """One session's store: its folder, its database file, its times of use, and its key."""

    folder: tempfile.TemporaryDirectory
    path: Path
    last_used: float
    # When the session was first seen not active, or None while it is (a phone switching apps
    # disconnects for a moment and comes back to the same session).
    inactive_since: float | None = None
    key: _Secret | None = field(default=None, repr=False)
    clients: dict[str, Any] = field(default_factory=dict, repr=False)


class SessionStores:
    """Gives each browser session its own seeded store and deletes the ones no longer needed."""

    def __init__(
        self,
        seed: Callable[[Path], None],
        *,
        ttl_seconds: float,
        max_sessions: int,
        grace_seconds: float = 0,
        clock: Callable[[], float] = time.monotonic,
    ):
        """Keep how a store is seeded, the time limit, the cap, the grace period and the clock."""
        self._seed = seed
        self._ttl = ttl_seconds
        self._max = max_sessions
        self._grace = grace_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._stores: dict[str, _Store] = {}
        # Stores being seeded right now, outside the lock: they count against the cap.
        self._seeding = 0

    def path_for(self, session_id: str, is_active: Callable[[str], bool]) -> Path:
        """Return this session's store, made and seeded on its first run; raise DemoFull if full."""
        with self._lock:
            now = self._clock()
            self._sweep(now, is_active, session_id)
            found = self._stores.get(session_id)
            if found is not None:
                found.last_used = now
                return found.path
            if len(self._stores) + self._seeding >= self._max:
                self._make_room(now)
            if len(self._stores) + self._seeding >= self._max:
                raise DemoFull
            self._seeding += 1
        folder = tempfile.TemporaryDirectory(
            prefix="fitkompass-public-demo-", ignore_cleanup_errors=True
        )
        path = Path(folder.name) / STORE_FILE_NAME
        try:
            self._seed(path)
        except BaseException:
            folder.cleanup()
            with self._lock:
                self._seeding -= 1
            raise
        with self._lock:
            self._seeding -= 1
            found = self._stores.get(session_id)
            if found is None:
                self._stores[session_id] = _Store(folder, path, self._clock())
                return path
        # The same session's other run seeded one first (two tabs' first runs): keep that one.
        folder.cleanup()
        return found.path

    def set_key(self, session_id: str, key: str) -> bool:
        """Keep a visitor's key for this session, dropping its clients; False with no store."""
        with self._lock:
            found = self._stores.get(session_id)
            if found is None:
                return False
            found.key = _Secret(key)
            found.clients.clear()
            return True

    def forget_key(self, session_id: str) -> None:
        """Forget this session's key and every client built with it."""
        with self._lock:
            found = self._stores.get(session_id)
            if found is not None:
                found.key = None
                found.clients.clear()

    def key_for(self, session_id: str) -> str | None:
        """Return this session's key, or None when it gave none (or its store is gone)."""
        with self._lock:
            found = self._stores.get(session_id)
            return None if found is None or found.key is None else found.key.reveal()

    def client(self, session_id: str, role: str, build: Callable[[], Any]) -> Any:
        """Return this session's client for the role, built once while its key is kept."""
        with self._lock:
            found = self._stores.get(session_id)
            if found is None or found.key is None:
                raise LookupError("no key for this session")
            if role in found.clients:
                return found.clients[role]
            key = found.key
        # Built without the lock: a build may take long (the index), and other sessions go on.
        built = build()
        with self._lock:
            found = self._stores.get(session_id)
            if found is None or found.key is not key:
                # The key was forgotten or changed meanwhile: never keep a client of the old key.
                raise LookupError("the key changed while the client was built")
            return found.clients.setdefault(role, built)

    def forget_client(self, session_id: str, role: str) -> None:
        """Drop this session's client for the role, so the next use builds it again."""
        with self._lock:
            found = self._stores.get(session_id)
            if found is not None:
                found.clients.pop(role, None)

    def sweep(self, is_active: Callable[[str], bool]) -> None:
        """Delete the stores of sessions gone past the grace period or unused past the limit."""
        with self._lock:
            self._sweep(self._clock(), is_active, current=None)

    def __len__(self) -> int:
        """Return how many sessions' stores are alive."""
        with self._lock:
            return len(self._stores)

    def _sweep(self, now: float, is_active: Callable[[str], bool], current: str | None) -> None:
        """Delete the stores of sessions gone past the grace period or unused past the limit."""
        for session_id, store in list(self._stores.items()):
            if session_id == current or is_active(session_id):
                store.inactive_since = None
            elif store.inactive_since is None:
                store.inactive_since = now
            ended = store.inactive_since is not None and now - store.inactive_since >= self._grace
            if ended or now - store.last_used > self._ttl:
                del self._stores[session_id]
                store.folder.cleanup()

    def _make_room(self, now: float) -> None:
        """At the cap, delete inactive stores unused for the grace period, the oldest first."""
        # A store's grace period starts only when a sweep first sees its session gone, so a
        # visitor idle for longer who has only just left would still hold a place for a whole
        # grace period. When visitors are being turned away, a store nobody has used for the
        # grace period is free to go at once.
        idle = [
            (store.last_used, session_id)
            for session_id, store in self._stores.items()
            if store.inactive_since is not None and now - store.last_used >= self._grace
        ]
        for _, session_id in sorted(idle):
            if len(self._stores) + self._seeding < self._max:
                return
            self._stores.pop(session_id).folder.cleanup()


def start_sweeper(
    stores: SessionStores,
    is_active: Callable[[str], bool],
    interval: float,
    stop: threading.Event | None = None,
) -> threading.Thread:
    """Start a daemon thread that sweeps the stores every interval, until they or stop are gone."""
    # A weak reference: a keeper dropped (a cache cleared) ends its thread instead of being kept.
    ref = weakref.ref(stores)
    stop = stop or threading.Event()

    def run() -> None:
        """Sweep on each tick; log only a fixed event and the error's diagnostic on a failure."""
        while not stop.wait(interval):
            current = ref()
            if current is None:
                return
            try:
                current.sweep(is_active)
            except Exception as exc:  # a failed sweep must not end the timer
                logger.warning(
                    "public_demo_sweep",
                    extra={"status": "failed", "diagnostic": llm.error_diagnostic(exc)},
                )
            del current

    thread = threading.Thread(target=run, name="public-demo-sweep", daemon=True)
    thread.start()
    return thread
