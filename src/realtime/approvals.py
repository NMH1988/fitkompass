"""The coach's approved AI reply drafts, as marks the chat socket reads (T11.6b, D30).

When the coach approves (or edits and approves) a reply draft, the Messages page records a mark
here for the acting coach and that thread: the SHA-256 of the approved text and an expiry
(`config.REPLY_APPROVAL_TTL_SECONDS`). The page then hands the text to its browser component, which
sends it as an ordinary `send` frame. The chat app (`src/realtime/app.py`) sets a message's
`from_ai_draft` flag only when a send from that user in that thread has exactly that text, and takes
the mark away, so the flag labels one message once; the browser never names the flag. A message the
coach typed alone has another text and gets no label.

The marks live in this process's memory only, which the page and the socket share under
`streamlit run serve.py`: nothing about a draft is stored, and a restart forgets them. They hold
the text's hash, never the text. Discarding the draft or leaving the thread drops the mark.
"""

import hashlib
import threading
import time
from dataclasses import dataclass

from src import config


@dataclass(frozen=True)
class _Mark:
    """One approved draft: its text's hash and when the mark expires (a monotonic time)."""

    digest: str
    expires_at: float


_lock = threading.Lock()
_marks: dict[tuple[str, int], _Mark] = {}


def _digest(text: str) -> str:
    """Return the SHA-256 hex digest of a text."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _key(user_id: object, thread_id: object) -> tuple[str, int] | None:
    """Return a mark's key, or None for values that cannot name a user and a thread."""
    if not isinstance(user_id, str) or not user_id:
        return None
    if isinstance(thread_id, bool) or not isinstance(thread_id, int):
        return None
    return user_id, thread_id


def record(user_id: str, thread_id: int, text: str, *, now: float | None = None) -> float | None:
    """Record the coach's approval of a text in a thread; return the mark's monotonic expiry."""
    # A new approval replaces an earlier mark in the thread. The page keeps the expiry, so the
    # component is never told it may send later than the mark lasts.
    key = _key(user_id, thread_id)
    if key is None or not isinstance(text, str):
        return None
    start = time.monotonic() if now is None else now
    expires_at = start + config.REPLY_APPROVAL_TTL_SECONDS
    with _lock:
        _drop_expired(start)
        _marks[key] = _Mark(_digest(text), expires_at)
    return expires_at


def seconds_left(expires_at: object, *, now: float | None = None) -> float:
    """Return how long the component may still send an approved text, less a margin."""
    if isinstance(expires_at, bool) or not isinstance(expires_at, int | float):
        return 0.0
    moment = time.monotonic() if now is None else now
    return max(0.0, expires_at - moment - config.REPLY_SEND_MARGIN_SECONDS)


def take(user_id: object, thread_id: object, text: object, *, now: float | None = None) -> bool:
    """Return True and remove the mark if this user approved exactly this text in this thread."""
    key = _key(user_id, thread_id)
    if key is None or not isinstance(text, str):
        return False
    moment = time.monotonic() if now is None else now
    with _lock:
        _drop_expired(moment)
        mark = _marks.get(key)
        if mark is None or mark.digest != _digest(text):
            return False
        del _marks[key]
        return True


def drop(user_id: object, thread_id: object) -> None:
    """Remove the mark of this user in this thread, if any (a discarded draft, another thread)."""
    key = _key(user_id, thread_id)
    if key is None:
        return
    with _lock:
        _marks.pop(key, None)


def pending(user_id: object, thread_id: object, *, now: float | None = None) -> bool:
    """Return True if this user has an unexpired mark in this thread."""
    key = _key(user_id, thread_id)
    if key is None:
        return False
    moment = time.monotonic() if now is None else now
    with _lock:
        _drop_expired(moment)
        return key in _marks


def _drop_expired(now: float) -> None:
    """Remove the expired marks; the caller holds the lock."""
    for key in [key for key, mark in _marks.items() if mark.expires_at <= now]:
        del _marks[key]


def clear() -> None:
    """Forget every mark (tests)."""
    with _lock:
        _marks.clear()
