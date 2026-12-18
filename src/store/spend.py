"""The app's spend on the owner's key per `Europe/Berlin` day, for the daily ceiling (T11.68).

One row per model or embedding call made with the owner's key: the day, the call's tokens and its
cost in millionths of a US dollar. No user, no model, no text and no time: the rows say only what
the app spent on a day. Rows are added, never changed, and only the current day's are kept: each
add deletes the rows of earlier days in its own transaction, as the ceiling reads only today's sum
and, on a day with one active user, a day's rows are that person's calls (the fifth recorded
exception to keeping every row, T11.68). The deletes do not checkpoint, as the dish counts' do
not.
"""

import sqlite3
from datetime import date

from src.store import values
from src.store.db import transaction

_ADD = "INSERT INTO app_spend (day, tokens, cost_micro_usd) VALUES (?, ?, ?)"
_DELETE_EARLIER = "DELETE FROM app_spend WHERE day < ?"
_SPENT = "SELECT coalesce(sum(cost_micro_usd), 0) FROM app_spend WHERE day = ?"


def add(conn: sqlite3.Connection, day: date, tokens: int, cost_micro_usd: int) -> None:
    """Add one call's tokens and cost to the day's spend, deleting the rows of earlier days."""
    row = (
        values.date_text(day, "day"),
        values.whole_number(tokens, "tokens"),
        values.whole_number(cost_micro_usd, "cost_micro_usd"),
    )
    with transaction(conn):
        conn.execute(_DELETE_EARLIER, row[:1])
        conn.execute(_ADD, row)


def spent_on(conn: sqlite3.Connection, day: date) -> int:
    """Return the day's spend so far in millionths of a US dollar."""
    return conn.execute(_SPENT, (values.date_text(day, "day"),)).fetchone()[0]
