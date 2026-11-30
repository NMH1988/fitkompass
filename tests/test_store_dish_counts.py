"""A gymer's daily count of AI dish suggestions (T11.9): the limit, the day, kept rows, access."""

import json
import sqlite3
from datetime import date

import pytest

from src.store import dish_counts, my_data, records
from src.store.access import NotFound
from src.store.values import StoreValueError
from tests import store_world as world

DAY = date(2026, 11, 25)
NEXT = date(2026, 11, 26)


@pytest.fixture
def relationships(store_conn):
    """Build the store's made-up world."""
    return world.build(store_conn)


def _rows(conn, user=world.SHARED) -> list[tuple]:
    """Return the user's count rows as (user, day)."""
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT user_id, day FROM dish_suggestion_counts WHERE user_id = ? ORDER BY id",
            (user,),
        )
    ]


def test_suggestions_are_counted_up_to_the_limit(store_conn, relationships):
    """Each call counts one; at the limit the next is refused and nothing is added."""
    assert [dish_counts.try_count(store_conn, world.SHARED, DAY, 2) for _ in range(3)] == [
        True,
        True,
        False,
    ]
    assert dish_counts.used_on(store_conn, world.SHARED, DAY) == 2
    assert _rows(store_conn) == [(world.SHARED, "2026-11-25")] * 2


def test_a_new_day_starts_at_zero_and_deletes_the_earlier_days_rows(store_conn, relationships):
    """Only the latest suggestion's day is kept: counting on a new day removes the other days'."""
    dish_counts.try_count(store_conn, world.SHARED, DAY, 2)
    dish_counts.try_count(store_conn, world.SHARED, DAY, 2)
    assert dish_counts.used_on(store_conn, world.SHARED, NEXT) == 0
    assert dish_counts.try_count(store_conn, world.SHARED, NEXT, 2) is True
    assert _rows(store_conn) == [(world.SHARED, "2026-11-26")]


def test_the_last_day_s_rows_stay_until_a_new_suggestion_or_a_delete(store_conn, relationships):
    """Reading the count deletes nothing: a gymer who stops asking keeps that day's rows."""
    dish_counts.try_count(store_conn, world.SHARED, DAY, 2)
    assert dish_counts.used_on(store_conn, world.SHARED, NEXT) == 0
    assert _rows(store_conn) == [(world.SHARED, "2026-11-25")]


def test_a_refused_count_still_deletes_the_other_days_rows(store_conn, relationships):
    """With a limit of 0 nothing is added, and an earlier day's row goes all the same."""
    dish_counts.try_count(store_conn, world.SHARED, DAY, 1)
    assert dish_counts.try_count(store_conn, world.SHARED, NEXT, 0) is False
    assert _rows(store_conn) == []


def test_each_gymer_has_their_own_count(store_conn, relationships):
    """One gymer's suggestions never count against another's, nor are deleted by theirs."""
    dish_counts.try_count(store_conn, world.SHARED, DAY, 1)
    assert dish_counts.try_count(store_conn, world.OTHERS, NEXT, 1) is True
    assert dish_counts.used_on(store_conn, world.SHARED, DAY) == 1
    assert _rows(store_conn) == [(world.SHARED, "2026-11-25")]


@pytest.mark.parametrize("actor", [world.COACH_A, world.MISSING, "", None, 5])
def test_only_a_gymer_has_a_count(store_conn, relationships, actor):
    """A coach, an unknown or a malformed ID: the same NotFound, with nothing written."""
    with pytest.raises(NotFound):
        dish_counts.try_count(store_conn, actor, DAY, 5)
    with pytest.raises(NotFound):
        dish_counts.used_on(store_conn, actor, DAY)
    assert store_conn.execute("SELECT count(*) FROM dish_suggestion_counts").fetchone()[0] == 0


@pytest.mark.parametrize("bad", [("day", "2026-11-25"), ("limit", -1), ("limit", 1.0)])
def test_a_bad_day_or_limit_is_refused(store_conn, relationships, bad):
    """The day is a date, the limit a whole number of at least 0."""
    field, value = bad
    arguments = {"day": DAY, "limit": 1, field: value}
    with pytest.raises(StoreValueError):
        dish_counts.try_count(store_conn, world.SHARED, arguments["day"], arguments["limit"])


def test_a_count_row_is_never_changed_in_place(store_conn, relationships):
    """The table's trigger refuses an UPDATE: rows are added and deleted, never changed."""
    dish_counts.try_count(store_conn, world.SHARED, DAY, 1)
    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute("UPDATE dish_suggestion_counts SET day = '2026-11-20'")


def test_the_count_is_in_the_gymer_s_export_only_and_goes_with_their_data(
    store_conn, relationships
):
    """The gymer's export holds their rows (no time), the coach's none; a delete removes them."""
    dish_counts.try_count(store_conn, world.SHARED, DAY, 1)
    mine = json.loads(my_data.export_user_data(store_conn, world.SHARED))
    assert [(row["user_id"], row["day"]) for row in mine["dish_suggestion_counts"]] == [
        (world.SHARED, "2026-11-25")
    ]
    assert set(mine["dish_suggestion_counts"][0]) == {"id", "user_id", "day"}
    coach = json.loads(my_data.export_user_data(store_conn, world.COACH_A))
    assert coach["dish_suggestion_counts"] == []
    my_data.delete_user_data(store_conn, world.SHARED, world.no_threads)
    assert store_conn.execute("SELECT count(*) FROM dish_suggestion_counts").fetchone()[0] == 0


def _entry(**changes) -> records.MealEntry:
    """Return one food of a dish to log."""
    values = {
        "consumed_on": DAY,
        "meal": "breakfast",
        "fdc_id": 1,
        "food_name": "Oats",
        "grams": 150.0,
        "kcal": 570.0,
        "protein_g": 19.8,
        "carbohydrate_g": 102.0,
        "fat_g": 9.6,
        "fiber_g": 15.0,
        **changes,
    }
    return records.MealEntry(**values)


def test_a_dish_s_foods_are_logged_together_as_plain_entries(store_conn, relationships):
    """Every food of the dish is a meal item with no suggestion flag and no recipe mark."""
    before = store_conn.execute("SELECT count(*) FROM meal_items").fetchone()[0]
    ids = records.add_meal_items(
        store_conn, world.SHARED, [_entry(), _entry(fdc_id=2, food_name="Chicken")]
    )
    assert len(ids) == 2
    rows = store_conn.execute(
        "SELECT user_id, from_suggestion, from_recipe FROM meal_items WHERE id IN (?, ?)", ids
    ).fetchall()
    assert [tuple(row) for row in rows] == [(world.SHARED, 0, None)] * 2
    assert store_conn.execute("SELECT count(*) FROM meal_items").fetchone()[0] == before + 2


@pytest.mark.parametrize(
    "entries",
    [[], "oats", [{"food_name": "Oats"}], [_entry(), _entry(grams=-1.0)]],
)
def test_a_bad_list_of_foods_writes_nothing(store_conn, relationships, entries):
    """An empty list, not a list, not entries, or one bad value: refused, no row written."""
    before = store_conn.execute("SELECT count(*) FROM meal_items").fetchone()[0]
    with pytest.raises(StoreValueError):
        records.add_meal_items(store_conn, world.SHARED, entries)
    assert store_conn.execute("SELECT count(*) FROM meal_items").fetchone()[0] == before


@pytest.mark.parametrize("actor", [world.COACH_A, world.MISSING])
def test_only_a_gymer_logs_a_dish(store_conn, relationships, actor):
    """A coach or an unknown user: NotFound, with nothing written."""
    before = store_conn.execute("SELECT count(*) FROM meal_items").fetchone()[0]
    with pytest.raises(NotFound):
        records.add_meal_items(store_conn, actor, [_entry()])
    assert store_conn.execute("SELECT count(*) FROM meal_items").fetchone()[0] == before
