"""A signed-in or demo user's rate limit in the store (T11.68): limits, kept rows, export."""

import inspect
import json
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from src.store import my_data, request_counts
from src.store.access import NotFound
from src.store.values import StoreValueError
from tests import store_world as world

NOW = datetime(2026, 12, 17, 10, 15, 30, tzinfo=UTC)
DAY = date(2026, 12, 17)


@pytest.fixture
def relationships(store_conn):
    """Build the store's made-up world."""
    return world.build(store_conn)


def _acquire(conn, user=world.SHARED, now=NOW, day=DAY, per_minute=3, per_day=5):
    """Ask the store for one request with small limits."""
    return request_counts.try_acquire(conn, user, now, day, per_minute, per_day)


def _days(conn, user=world.SHARED) -> list[tuple]:
    """Return the user's day rows as (day, n)."""
    query = "SELECT day, n FROM request_days WHERE user_id = ? ORDER BY day, n"
    return [tuple(row) for row in conn.execute(query, (user,))]


def _minutes(conn, user=world.SHARED) -> list[tuple]:
    """Return the user's minute rows as (minute, n)."""
    query = "SELECT minute, n FROM request_minutes WHERE user_id = ? ORDER BY minute, n"
    return [tuple(row) for row in conn.execute(query, (user,))]


def test_the_minute_limit_refuses_the_next_request_and_adds_nothing(store_conn, relationships):
    """Three requests pass in a minute; the fourth is refused by the minute's limit."""
    results = [_acquire(store_conn) for _ in range(4)]
    assert results == [None, None, None, "minute"]
    assert _minutes(store_conn) == [("2026-12-17T10:15", n) for n in (1, 2, 3)]
    assert _days(store_conn) == [("2026-12-17", n) for n in (1, 2, 3)]


def test_a_new_minute_starts_again_and_deletes_the_earlier_minutes_rows(store_conn, relationships):
    """Only the latest request's minute is kept; the day's count goes on."""
    for _ in range(3):
        _acquire(store_conn)
    assert _acquire(store_conn, now=NOW + timedelta(seconds=40)) is None
    assert _minutes(store_conn) == [("2026-12-17T10:16", 1)]
    assert len(_days(store_conn)) == 4


def test_the_day_limit_refuses_until_the_next_berlin_day(store_conn, relationships):
    """Five requests over several minutes fill the day; the next day starts from zero."""
    for minute in range(5):
        assert _acquire(store_conn, now=NOW + timedelta(minutes=minute)) is None
    assert _acquire(store_conn, now=NOW + timedelta(minutes=9)) == "day"
    assert len(_days(store_conn)) == 5
    tomorrow = NOW + timedelta(days=1)
    assert _acquire(store_conn, now=tomorrow, day=DAY + timedelta(days=1)) is None
    assert _days(store_conn) == [("2026-12-18", 1)]
    assert _minutes(store_conn) == [("2026-12-18T10:15", 1)]


def test_a_refused_request_deletes_the_old_rows_but_adds_none(store_conn, relationships):
    """The clean-up runs on a refusal too, so no earlier minute stays behind it."""
    for minute in range(5):
        _acquire(store_conn, now=NOW + timedelta(minutes=minute))
    assert _acquire(store_conn, now=NOW + timedelta(minutes=30)) == "day"
    assert _minutes(store_conn) == []


def test_two_users_do_not_share_a_count(store_conn, relationships):
    """One user's full minute leaves another's untouched."""
    for _ in range(3):
        _acquire(store_conn)
    assert _acquire(store_conn) == "minute"
    assert _acquire(store_conn, user=world.COACH_A) is None
    assert _minutes(store_conn, world.COACH_A) == [("2026-12-17T10:15", 1)]


def test_the_night_the_clocks_go_back_counts_two_minutes_and_keeps_only_the_latest(
    store_conn, relationships
):
    """02:30 in Berlin happens twice on 2026-10-25; in UTC they are two minutes, one kept."""
    first = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # 02:30 CEST
    second = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)  # 02:30 CET
    day = date(2026, 10, 25)
    for _ in range(3):
        assert _acquire(store_conn, now=first, day=day) is None
    assert _acquire(store_conn, now=second, day=day) is None
    assert _minutes(store_conn) == [("2026-10-25T01:30", 1)]
    assert len(_days(store_conn)) == 4


def test_a_minute_is_read_in_utc_whatever_the_zone_of_the_time():
    """The same instant gives the same minute, from UTC or from another offset."""
    berlin = NOW.astimezone(ZoneInfo("Europe/Berlin"))
    assert request_counts.minute_text(berlin) == request_counts.minute_text(NOW)
    assert request_counts.minute_text(NOW) == "2026-12-17T10:15"
    with pytest.raises(StoreValueError):
        request_counts.minute_text(datetime(2026, 12, 17, 10, 15))


def test_an_unknown_user_gets_not_found_and_nothing_is_written(store_conn, relationships):
    """A user with no account is NotFound, so no row of no one is kept."""
    with pytest.raises(NotFound):
        _acquire(store_conn, user="nobody")
    assert store_conn.execute("SELECT count(*) FROM request_minutes").fetchone()[0] == 0


@pytest.mark.parametrize(("per_minute", "per_day"), [(0, 5), (3, 0), (True, 5), (3, "5")])
def test_a_limit_must_be_a_whole_number_of_at_least_one(
    store_conn, relationships, per_minute, per_day
):
    """A zero, a boolean or a text limit is refused by its field's name."""
    with pytest.raises(StoreValueError):
        _acquire(store_conn, per_minute=per_minute, per_day=per_day)


def test_the_module_never_updates_a_row():
    """Rows are only inserted and deleted: no UPDATE anywhere in the module."""
    assert "UPDATE" not in inspect.getsource(request_counts).upper()


def test_the_rows_are_in_the_users_export_and_go_with_their_data(store_conn, relationships):
    """The user's own rows are exported, nobody else's, and deleting the data removes them."""
    _acquire(store_conn)
    _acquire(store_conn, user=world.COACH_A)
    mine = json.loads(my_data.export_user_data(store_conn, world.SHARED))
    assert mine["request_days"] == [{"user_id": world.SHARED, "day": "2026-12-17", "n": 1}]
    assert mine["request_minutes"] == [
        {"user_id": world.SHARED, "minute": "2026-12-17T10:15", "n": 1}
    ]
    my_data.delete_user_data(store_conn, world.SHARED, world.no_threads)
    assert _days(store_conn) == [] and _minutes(store_conn) == []
    assert _days(store_conn, world.COACH_A) == [("2026-12-17", 1)]
