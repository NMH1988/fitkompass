"""A gymer's daily count of model-backed dish suggestions (T11.9, feature 34, D25).

One row per suggestion that called a model, holding only the gymer's ID and the `Europe/Berlin`
day it counts for (no time). `try_count()` deletes the gymer's rows of any other day, counts the
day's rows and adds one only while the count is below the limit, all in one transaction, so two
tabs cannot both take the last suggestion and only the count of the day of the latest suggestion
is kept (a gymer who stops asking keeps that day's rows, at most the limit, until they delete
their data, as nothing else deletes them). Deleting the earlier days' rows is the second recorded
exception to keeping every row, after the notification read marks (T9.29): a row per suggestion
rather than one raised with an UPDATE, which would be a third exception, to never changing a
record in place.

Only the gymer reads and writes their own count: a coach or an unknown ID is the same `NotFound`,
the coach never sees it, and it is in the gymer's export only and deleted with their data. The
caller passes the day (`metrics.berlin_day()`), so the store holds no clock of its own here.
"""

import sqlite3
from datetime import date

from src.store import values
from src.store.access import NotFound, role_of
from src.store.db import transaction

_DROP_OTHER_DAYS = "DELETE FROM dish_suggestion_counts WHERE user_id = ? AND day <> ?"
_COUNT_DAY = "SELECT count(*) FROM dish_suggestion_counts WHERE user_id = ? AND day = ?"
_ADD = "INSERT INTO dish_suggestion_counts (user_id, day) VALUES (?, ?)"


def _gymer(conn: sqlite3.Connection, user_id: object) -> str:
    """Return the ID if it is a gymer's; NotFound for anyone else (a coach, no such user)."""
    if role_of(conn, user_id) != "gymer":
        raise NotFound
    return values.user_id(user_id)


def _limit(limit: object) -> int:
    """Return the daily limit if it is a whole number of at least 0."""
    return values.whole_number(limit, "limit", minimum=0)


def used_on(conn: sqlite3.Connection, user_id: str, day: date) -> int:
    """Return how many model-backed suggestions the gymer made on the day."""
    user_id = _gymer(conn, user_id)
    found = conn.execute(_COUNT_DAY, (user_id, values.date_text(day, "day"))).fetchone()
    return found[0]


def try_count(conn: sqlite3.Connection, user_id: str, day: date, limit: int) -> bool:
    """Count one suggestion for the day if the gymer is below the limit; return whether it was."""
    # The other days' rows go in the same transaction: only the latest suggestion's day is kept.
    checked_day = values.date_text(day, "day")
    checked_limit = _limit(limit)
    with transaction(conn):
        user_id = _gymer(conn, user_id)
        conn.execute(_DROP_OTHER_DAYS, (user_id, checked_day))
        used = conn.execute(_COUNT_DAY, (user_id, checked_day)).fetchone()[0]
        if used >= checked_limit:
            return False
        conn.execute(_ADD, (user_id, checked_day))
        return True
