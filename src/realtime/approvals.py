"""The coach's approved AI reply drafts, as marks the chat socket reads (T11.6b, D30).

When the coach approves (or edits and approves) a reply draft, the Messages page records a mark
here for the acting coach and that thread: the SHA-256 of the approved text, the version of the
prompt that drafted it (T11.63) and an expiry (`config.REPLY_APPROVAL_TTL_SECONDS`). The page then
hands the text to its browser component, which sends it as an ordinary `send` frame. The chat app
(`src/realtime/app.py`) sets a message's `from_ai_draft` flag, and stores the prompt's version, only
when a send from that user in that thread has exactly that text, and takes the mark away, so the
flag labels one message once; the browser never names the flag or the version. A message the coach
typed alone has another text and gets no label.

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
    """One approved draft: its text's hash, its prompt's version and when the mark expires."""

    digest: str
    prompt_version: str
    # A monotonic time.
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


def _is_prompt_version(value: object) -> bool:
    """Return True if the value is a prompt's version: lowercase hex of the configured length."""
    return (
        isinstance(value, str)
        and len(value) == config.PROMPT_VERSION_LENGTH
        and all(char in "0123456789abcdef" for char in value)
    )


def record(
    user_id: str,
    thread_id: int,
    text: str,
    prompt_version: str | None,
    *,
    now: float | None = None,
) -> float | None:
    """Record the coach's approval of a text in a thread; return the mark's monotonic expiry."""
    # A new approval replaces an earlier mark in the thread. The page keeps the expiry, so the
    # component is never told it may send later than the mark lasts. Without a prompt version no
    # mark is made: the page then hands over no text, so nothing goes out unlabelled.
    key = _key(user_id, thread_id)
    if key is None or not isinstance(text, str) or not _is_prompt_version(prompt_version):
        return None
    start = time.monotonic() if now is None else now
    expires_at = start + config.REPLY_APPROVAL_TTL_SECONDS
    with _lock:
        _drop_expired(start)
        _marks[key] = _Mark(_digest(text), prompt_version, expires_at)
    return expires_at


def seconds_left(expires_at: object, *, now: float | None = None) -> float:
    """Return how long the component may still send an approved text, less a margin."""
    if isinstance(expires_at, bool) or not isinstance(expires_at, int | float):
        return 0.0
    moment = time.monotonic() if now is None else now
    return max(0.0, expires_at - moment - config.REPLY_SEND_MARGIN_SECONDS)


def take(
    user_id: object, thread_id: object, text: object, *, now: float | None = None
) -> str | None:
    """Return the prompt's version and remove the mark if this user approved exactly this text."""
    # None: no mark of this user in this thread holds this text, and the message is not labelled.
    key = _key(user_id, thread_id)
    if key is None or not isinstance(text, str):
        return None
    moment = time.monotonic() if now is None else now
    with _lock:
        _drop_expired(moment)
        mark = _marks.get(key)
        if mark is None or mark.digest != _digest(text):
            return None
        del _marks[key]
        return mark.prompt_version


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
