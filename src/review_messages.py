"""The client's own messages of a review's week, for the weekly review's draft (T11.14, D17).

The draft step (`src/agent/review.py`) calls `read()` right before each model call, the first
draft and the retry alike, so the relationship and consent (b)'s `review` use are checked again
each time, in the store read's own transaction (`messages.client_messages_for_coach_ai()`): only
the client's own messages (never the coach's) of the week, Monday to Sunday in `Europe/Berlin`, at
most `config.THREAD_MESSAGES_TO_MODEL`, the newest kept. Each one passes the input guard and the
domain guardrails (`guard.check_text()`, no model call) first; a refused one (an injection, an
injury) is left out and only counted, and the page shows the count in code. Of the rest, the
newest that fit together in `config.THREAD_CHARS_TO_MODEL` are sent. A read that is
refused (the use off, the relationship ended, no consent under the current text) gives no message
and no count, exactly like a week with no message, so nothing downstream can tell the two apart.

The messages live only in the draft step's memory: the run's state keeps their IDs and the count
left out, never their text (the draft may word one in a "client reported" statement). Nothing
here is logged, and the read writes no audit row (T11.6a's rule for the AI's reads of a thread).
This module imports no streamlit.
"""

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src import account, client_notes, coach_thread, config, guard
from src import weekly_review as wr
from src.prompt_data import newest_fitting
from src.store import messages, notes
from src.store.access import NotFound

USE = "review"


def _berlin_midnight(day: date) -> datetime:
    """Return the start of a Berlin day as an aware time."""
    return datetime.combine(day, time(0), tzinfo=ZoneInfo(config.TIME_ZONE))


def _berlin_day(created_at: str) -> str:
    """Return the Berlin day a stored message was sent, as an ISO date."""
    return (
        datetime.fromisoformat(created_at).astimezone(ZoneInfo(config.TIME_ZONE)).date().isoformat()
    )


def read(
    store_path: Path, coach_id: str, client_id: str, monday: date, use: str = USE
) -> tuple[list[wr.ClientMessage], int]:
    """Return the week's guarded messages of the client and how many the guards left out."""
    # `use` is the consent (b) use the read is made under: the review's, or the suggested foods
    # draft's (T11.15), which reads the same kind of window on the same terms.
    start = _berlin_midnight(monday).astimezone(UTC)
    end = _berlin_midnight(monday + timedelta(days=7)).astimezone(UTC)
    try:
        with account.open_store(store_path) as conn:
            rows = messages.client_messages_for_coach_ai(
                conn,
                coach_id,
                client_id,
                use,
                coach_thread.use_version(use),
                start=start,
                end=end,
                limit=config.THREAD_MESSAGES_TO_MODEL,
            )
    except NotFound:
        return [], 0
    kept: list[wr.ClientMessage] = []
    left_out = 0
    for row in rows:
        checked = guard.check_text(row["text"], max_chars=config.MESSAGE_MAX_CHARS)
        if not checked.allowed:
            left_out += 1  # an injection or a guardrail topic (an injury): never sent
            continue
        kept.append(wr.ClientMessage(row["id"], _berlin_day(row["created_at"]), checked.text))
    # The newest that fit together in config.THREAD_CHARS_TO_MODEL, as the chat's thread tool
    # keeps them: the gymer writes them, so their size is a third party's and would otherwise set
    # the cost of every draft. The older ones are simply not sent, as a message past the limit.
    first = newest_fitting([message.text for message in kept], config.THREAD_CHARS_TO_MODEL)
    return kept[first:], left_out


def read_notes(store_path: Path, coach_id: str, client_id: str) -> list[tuple[int, str, str]]:
    """Return the coach's approved notes about the client as (ID, topic, text), or none (T11.16)."""
    # Read right before each model call, with consent (e) and the relationship checked again in the
    # store read's own transaction (audited as the coach's read); a refused read looks like no note.
    # The topics and texts stay in the draft step's memory; the state keeps the IDs only, which
    # the save checks are still current.
    try:
        with account.open_store(store_path) as conn:
            rows = notes.list_client_notes(conn, coach_id, client_id, client_notes.version())
    except NotFound:
        return []
    return [(row["id"], row["kind"], row["text"]) for row in rows]
