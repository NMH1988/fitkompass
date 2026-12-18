"""A signed-in or demo user's rate limit, kept in the store so a reload is no new quota (T11.68).

Two tables, one row per accepted request each, written and deleted, never changed in place:
`request_days` holds the rows of the `Europe/Berlin` day of the user's latest request (no time),
`request_minutes` the rows of the minute of that request, in UTC as `YYYY-MM-DDTHH:MM` (so a
minute never comes back the next day, nor when the clocks go back). `try_acquire()` deletes the
user's rows of every other day and minute, counts the current ones and adds one of each only while
both counts are below their limits, all in one transaction, so two tabs cannot both take the last
request. Each user therefore keeps the minute of their latest accepted request and that day's
count, until their next request or the deletion of their data: deleting the earlier rows is a
recorded exception to keeping every row, as for the dish counts (T11.9).

Only the user reads and writes their own rows: an unknown ID is `NotFound`; the rows are in the
user's own export and deleted with their data. The caller passes the time, so the store holds no
clock of its own here.
"""

import sqlite3
from datetime import UTC, date, datetime
from typing import Literal

from src.store import values
from src.store.access import NotFound, role_of
from src.store.db import transaction

_DROP_OTHER_DAYS = "DELETE FROM request_days WHERE user_id = ? AND day <> ?"
_DROP_OTHER_MINUTES = "DELETE FROM request_minutes WHERE user_id = ? AND minute <> ?"
_COUNT_DAY = "SELECT count(*) FROM request_days WHERE user_id = ? AND day = ?"
_COUNT_MINUTE = "SELECT count(*) FROM request_minutes WHERE user_id = ? AND minute = ?"
_ADD_DAY = "INSERT INTO request_days (user_id, day, n) VALUES (?, ?, ?)"
_ADD_MINUTE = "INSERT INTO request_minutes (user_id, minute, n) VALUES (?, ?, ?)"

# Which limit refused a request.
Refusal = Literal["minute", "day"]


def minute_text(now: datetime) -> str:
    """Return the UTC minute of an aware time as YYYY-MM-DDTHH:MM."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise values.StoreValueError("minute", "must be an aware time")
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")


def _user(conn: sqlite3.Connection, user_id: object) -> str:
    """Return the ID if it is a user's; NotFound for an unknown one."""
    if role_of(conn, user_id) is None:
        raise NotFound
    return values.user_id(user_id)


def try_acquire(
    conn: sqlite3.Connection,
    user_id: str,
    now: datetime,
    day: date,
    per_minute: int,
    per_day: int,
) -> Refusal | None:
    """Count one request if the user is below both limits; else return which limit refused it."""
    # The earlier minutes and days go in the same transaction: only the latest request's are kept.
    minute = minute_text(now)
    checked_day = values.date_text(day, "day")
    minute_limit = values.whole_number(per_minute, "per_minute", minimum=1)
    day_limit = values.whole_number(per_day, "per_day", minimum=1)
    with transaction(conn):
        user_id = _user(conn, user_id)
        conn.execute(_DROP_OTHER_DAYS, (user_id, checked_day))
        conn.execute(_DROP_OTHER_MINUTES, (user_id, minute))
        used_today = conn.execute(_COUNT_DAY, (user_id, checked_day)).fetchone()[0]
        if used_today >= day_limit:
            return "day"
        used_now = conn.execute(_COUNT_MINUTE, (user_id, minute)).fetchone()[0]
        if used_now >= minute_limit:
            return "minute"
        conn.execute(_ADD_DAY, (user_id, checked_day, used_today + 1))
        conn.execute(_ADD_MINUTE, (user_id, minute, used_now + 1))
        return None
