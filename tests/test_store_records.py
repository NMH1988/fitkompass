"""A gymer's records and a coach's preferences in the store (T9.6, T9.7): written, read, deleted."""

import sqlite3
from datetime import date, timedelta

import pytest

from src import account, config
from src.store import access, my_data, records, users, values
from tests import store_world as world

GYMER = "gym-1"
OTHER = "gym-2"
COACH = "coach-1"
# The kinds a gymer keeps; preferences are a coach's (T9.7), tested on their own below.
GYMER_KINDS = tuple(kind for kind in records.RECORD_KINDS if kind != "preferences")
DAY = date(2026, 10, 26)


@pytest.fixture
def gymers(store_conn):
    """Create two gymers with no records."""
    users.create_user(store_conn, GYMER, "gymer", "One")
    users.create_user(store_conn, OTHER, "gymer", "Two")
    return store_conn


def _count(conn, table):
    """Return the number of rows in a table."""
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_records_are_read_back_as_written(gymers):
    """Every kind of record is returned with the values it was written with."""
    world.add_records(gymers, GYMER)
    [entry] = records.list_profile_entries(gymers, GYMER, GYMER)
    assert (entry["height_cm"], entry["age"], entry["sex"]) == (world.HEIGHT, 37, "male")
    assert entry["recorded_at"].endswith("+00:00")
    [weight] = records.list_body_measurements(gymers, GYMER, GYMER)
    assert (weight["weight_kg"], weight["measured_on"]) == (world.WEIGHT, "2026-10-26")
    [target] = records.list_targets(gymers, GYMER, GYMER)
    assert (target["kcal"], target["set_by"], target["calc_version"]) == (2345.0, "system", "t9.5")
    [meal] = records.list_meal_items(gymers, GYMER, GYMER)
    assert (meal["food_name"], meal["grams"], meal["kcal"], meal["fiber_g"]) == (
        "Oats, rolled",
        150.0,
        571.5,
        15.0,
    )
    [session] = records.list_workout_sessions(gymers, GYMER, GYMER)
    assert session["performed_on"] == "2026-10-26"
    assert session["sets"] == [
        {"exercise_id": "squat", "set_no": 1, "reps": 5, "weight_kg": 100.0, "rpe": 8.0},
        {"exercise_id": "squat", "set_no": 2, "reps": 5, "weight_kg": 100.0, "rpe": None},
    ]


def test_a_coachs_preference_is_read_back_as_written(gymers):
    """A coach's preference comes back with its text and the time it was saved (T9.7)."""
    users.create_user(gymers, COACH, "coach", "Coach")
    records.add_preference(gymers, COACH, world.PREFERENCE)
    [preference] = records.list_preferences(gymers, COACH, COACH)
    assert preference["text"] == world.PREFERENCE
    assert preference["created_at"].endswith("+00:00")


@pytest.mark.parametrize("owner", [GYMER, world.MISSING])
def test_only_a_coach_keeps_preferences(gymers, owner):
    """A gymer or a missing user gets NotFound for a preference, and nothing is written (T9.7)."""
    users.create_user(gymers, COACH, "coach", "Coach")
    with pytest.raises(access.NotFound):
        records.add_preference(gymers, owner, world.PREFERENCE)
    assert _count(gymers, "preferences") == 0
    records.add_preference(gymers, COACH, world.PREFERENCE)  # the same call works for a coach


def test_a_preference_longer_than_the_limit_is_refused(gymers):
    """The store keeps a preference within config.PREFERENCE_MAX_CHARS (T9.7)."""
    users.create_user(gymers, COACH, "coach", "Coach")
    records.add_preference(gymers, COACH, "a" * config.PREFERENCE_MAX_CHARS)
    with pytest.raises(values.StoreValueError, match="text"):
        records.add_preference(gymers, COACH, "a" * (config.PREFERENCE_MAX_CHARS + 1))
    assert _count(gymers, "preferences") == 1


def test_a_coach_deletes_only_their_own_preference(gymers):
    """Deleting another coach's preference is NotFound; the owner's delete removes it (T9.7)."""
    users.create_user(gymers, COACH, "coach", "Coach")
    users.create_user(gymers, "coach-2", "coach", "Coach Two")
    preference_id = records.add_preference(gymers, COACH, world.PREFERENCE)
    for record_id in (preference_id, 999, None, "1"):
        with pytest.raises(access.NotFound):
            records.delete_record(gymers, "coach-2", "preferences", record_id)
    records.delete_record(gymers, COACH, "preferences", preference_id)
    assert records.list_preferences(gymers, COACH, COACH) == []


def test_a_user_sees_only_their_own_rows(gymers):
    """Another gymer's records never appear in a user's lists."""
    world.add_records(gymers, OTHER)
    assert records.list_meal_items(gymers, GYMER, GYMER) == []
    assert records.list_workout_sessions(gymers, GYMER, GYMER) == []


def test_day_ranges_are_inclusive(gymers):
    """start and end keep the days between them, both included."""
    for day in (25, 26, 27, 28):
        records.add_body_measurement(
            gymers, GYMER, weight_kg=80 + day / 100, measured_on=date(2026, 10, day)
        )
    rows = records.list_body_measurements(
        gymers, GYMER, GYMER, start=date(2026, 10, 26), end=date(2026, 10, 27)
    )
    assert [row["measured_on"] for row in rows] == ["2026-10-26", "2026-10-27"]
    assert len(records.list_body_measurements(gymers, GYMER, GYMER, start=date(2026, 10, 28))) == 1
    assert len(records.list_body_measurements(gymers, GYMER, GYMER, end=date(2026, 10, 25))) == 1


def test_a_session_with_no_sets_is_listed_with_none(gymers):
    """A workout saved without sets comes back with an empty list of sets."""
    records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=[])
    [session] = records.list_workout_sessions(gymers, GYMER, GYMER)
    assert session["sets"] == []


def test_a_new_target_is_a_new_row_and_the_old_one_stays(gymers):
    """Setting a target twice keeps both rows; the latest started is the active one."""
    for kcal, day in ((2500.0, date(2026, 10, 1)), (2300.0, date(2026, 10, 20))):
        records.add_target(
            gymers,
            GYMER,
            kcal=kcal,
            protein_g=150,
            carbs_g=250,
            fat_g=70,
            set_by="system",
            effective_from=day,
        )
    assert [t["kcal"] for t in records.list_targets(gymers, GYMER, GYMER)] == [2500.0, 2300.0]


def test_a_new_profile_entry_is_a_new_row_and_the_old_one_stays(gymers):
    """Saving the profile again adds an entry; the earlier one is kept as history."""
    for age in (36, 37):
        records.add_profile_entry(
            gymers, GYMER, height_cm=180, age=age, sex="female", activity="light", goal="maintain"
        )
    assert [e["age"] for e in records.list_profile_entries(gymers, GYMER, GYMER)] == [36, 37]


@pytest.mark.parametrize(
    ("table", "statement"),
    [
        ("meal_items", "UPDATE meal_items SET kcal = 1, grams = 1"),
        ("profile_entries", "UPDATE profile_entries SET age = 99"),
        ("nutrition_targets", "UPDATE nutrition_targets SET kcal = 1"),
    ],
)
def test_snapshots_profile_entries_and_targets_are_never_changed_in_place(gymers, table, statement):
    """An UPDATE on a snapshot, a profile entry or a target fails and changes nothing."""
    world.add_records(gymers, GYMER)
    before = [dict(r) for r in gymers.execute(f"SELECT * FROM {table}")]
    with pytest.raises(sqlite3.IntegrityError, match="never changed in place"):
        gymers.execute(statement)
    assert [dict(r) for r in gymers.execute(f"SELECT * FROM {table}")] == before


def test_the_record_functions_offer_no_update():
    """The modules have no function that changes a stored record (an edit is delete and add)."""
    names = [name for name in dir(records) if not name.startswith("_")]
    assert not [name for name in names if name.startswith(("update", "edit", "set_", "change"))]


@pytest.mark.parametrize("kind", GYMER_KINDS)
def test_a_user_deletes_one_of_their_own_records(gymers, kind):
    """delete_record removes the one row (a workout with its sets) and nothing else."""
    world.add_records(gymers, GYMER)
    world.add_records(gymers, OTHER)
    [mine] = [
        row["id"] for row in gymers.execute(f"SELECT id FROM {kind} WHERE user_id = ?", (GYMER,))
    ]
    records.delete_record(gymers, GYMER, kind, mine)
    assert (
        gymers.execute(f"SELECT count(*) FROM {kind} WHERE user_id = ?", (GYMER,)).fetchone()[0]
        == 0
    )
    assert (
        gymers.execute(f"SELECT count(*) FROM {kind} WHERE user_id = ?", (OTHER,)).fetchone()[0]
        == 1
    )
    if kind == "workout_sessions":
        assert _count(gymers, "exercise_sets") == 2  # the other gymer's two sets


@pytest.mark.parametrize("kind", GYMER_KINDS)
def test_deleting_someone_elses_or_a_missing_record_is_not_found(gymers, kind):
    """Another user's record, or an ID that does not exist, gives NotFound and deletes nothing."""
    world.add_records(gymers, OTHER)
    [theirs] = [row["id"] for row in gymers.execute(f"SELECT id FROM {kind}")]
    for record_id in (theirs, 999, None, "1"):
        with pytest.raises(access.NotFound):
            records.delete_record(gymers, GYMER, kind, record_id)
    assert _count(gymers, kind) == 1


def test_an_unknown_kind_is_refused(gymers):
    """delete_record takes only the record tables, never another name."""
    with pytest.raises(values.StoreValueError):
        records.delete_record(gymers, GYMER, "users", 1)


@pytest.mark.parametrize(
    ("function", "kwargs"),
    [
        (records.add_body_measurement, {"weight_kg": -80.0, "measured_on": DAY}),
        (records.add_body_measurement, {"weight_kg": float("nan"), "measured_on": DAY}),
        (records.add_body_measurement, {"weight_kg": 80.0, "measured_on": "2026-10-26"}),
        (
            records.add_profile_entry,
            {"height_cm": 180, "age": 30, "sex": "other", "activity": "light", "goal": "maintain"},
        ),
        (
            records.add_profile_entry,
            {"height_cm": 180, "age": 30.5, "sex": "male", "activity": "light", "goal": "maintain"},
        ),
        (
            records.add_target,
            {
                "kcal": -1,
                "protein_g": 1,
                "carbs_g": 1,
                "fat_g": 1,
                "set_by": "system",
                "effective_from": DAY,
            },
        ),
        (
            records.add_target,
            {
                "kcal": 1,
                "protein_g": 1,
                "carbs_g": 1,
                "fat_g": 1,
                "set_by": "model",
                "effective_from": DAY,
            },
        ),
        (records.add_preference, {"text": "   "}),
    ],
)
def test_invalid_values_are_refused_before_anything_is_written(gymers, function, kwargs):
    """A bad value raises StoreValueError and leaves every table empty."""
    with pytest.raises(values.StoreValueError):
        function(gymers, GYMER, **kwargs)
    total = sum(_count(gymers, t) for t in records.RECORD_KINDS)
    assert total == 0


@pytest.mark.parametrize(
    "change",
    [
        {"grams": 0},
        {"kcal": -1},
        {"fiber_g": -0.5},
        {"fdc_id": 0},
        {"meal": "brunch"},
        {"food_name": ""},
    ],
)
def test_a_meal_item_with_a_bad_value_is_refused(gymers, change):
    """grams above zero, nutrients zero or more, a known meal and a food are required."""
    item = {
        "consumed_on": DAY,
        "meal": "lunch",
        "fdc_id": 1,
        "food_name": "Oats",
        "grams": 100.0,
        "kcal": 381.0,
        "protein_g": 13.3,
        "carbohydrate_g": 67.6,
        "fat_g": 6.5,
        "fiber_g": None,
    }
    with pytest.raises(values.StoreValueError):
        records.add_meal_item(gymers, GYMER, **{**item, **change})
    assert _count(gymers, "meal_items") == 0


def test_a_workout_with_one_bad_set_writes_nothing(gymers):
    """A session and its sets are written together or not at all."""
    sets = [records.ExerciseSet("squat", 1, 5, 100.0), records.ExerciseSet("squat", 2, -5, 100.0)]
    with pytest.raises(values.StoreValueError):
        records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=sets)
    duplicate = [
        records.ExerciseSet("squat", 1, 5, 100.0),
        records.ExerciseSet("squat", 1, 5, 90.0),
    ]
    with pytest.raises(sqlite3.IntegrityError):
        records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=duplicate)
    assert _count(gymers, "workout_sessions") == _count(gymers, "exercise_sets") == 0


# One valid call of every add_* function, for a given owner.
ADDS = {
    "add_profile_entry": lambda conn, owner: records.add_profile_entry(
        conn, owner, height_cm=180, age=30, sex="male", activity="light", goal="maintain"
    ),
    "add_body_measurement": lambda conn, owner: records.add_body_measurement(
        conn, owner, weight_kg=80.0, measured_on=DAY
    ),
    "add_target": lambda conn, owner: records.add_target(
        conn,
        owner,
        kcal=2500,
        protein_g=150,
        carbs_g=250,
        fat_g=70,
        set_by="system",
        effective_from=DAY,
    ),
    "add_meal_item": lambda conn, owner: records.add_meal_item(
        conn,
        owner,
        consumed_on=DAY,
        meal="lunch",
        fdc_id=1,
        food_name="Oats",
        grams=100.0,
        kcal=381.0,
        protein_g=13.3,
        carbohydrate_g=67.6,
        fat_g=6.5,
        fiber_g=None,
    ),
    "add_workout_session": lambda conn, owner: records.add_workout_session(
        conn, owner, performed_on=DAY, sets=[]
    ),
    "add_profile_with_target": lambda conn, owner: records.add_profile_with_target(
        conn, owner, **PROFILE_WITH_TARGET
    ),
    # T11.9: the foods of a dish the AI named, logged together as plain entries.
    "add_meal_items": lambda conn, owner: records.add_meal_items(
        conn,
        owner,
        [
            records.MealEntry(
                consumed_on=DAY,
                meal="lunch",
                fdc_id=1,
                food_name="Oats",
                grams=100.0,
                kcal=381.0,
                protein_g=13.3,
                carbohydrate_g=67.6,
                fat_g=6.5,
                fiber_g=None,
            )
        ],
    ),
}

# One valid profile save: the entry, its weight and its target (T9.13).
PROFILE_WITH_TARGET = {
    "height_cm": 180,
    "age": 30,
    "sex": "male",
    "activity": "light",
    "goal": "maintain",
    "weight_kg": 80.0,
    "kcal": 2500,
    "protein_g": 150,
    "carbs_g": 250,
    "fat_g": 70,
    "set_by": "system",
    "day": DAY,
    "calc_version": "t9.13",
}


def test_every_add_function_is_in_the_gymer_only_test():
    """ADDS lists every add_* function but a coach's and the recipe log (tested on its own)."""
    coaches = {"add_preference", "add_client_target"}
    # T11.8: a recipe is logged only from the gymer's current coach's recipe, so the one call below
    # cannot work for any gymer; tests/test_store_access.py refuses a coach and a missing user.
    recipe_log = {"add_recipe_items"}
    found = {name for name in dir(records) if name.startswith("add_")}
    assert found == {*ADDS, *coaches, *recipe_log}


@pytest.mark.parametrize("add", ADDS)
@pytest.mark.parametrize("owner", [world.MISSING, "a-coach"])
def test_only_a_gymer_keeps_records(gymers, owner, add):
    """A missing user or a coach gets NotFound from every add_* function, and nothing is written."""
    users.create_user(gymers, "a-coach", "coach", "Coach")
    with pytest.raises(access.NotFound):
        ADDS[add](gymers, owner)
    total = sum(_count(gymers, t) for t in records.RECORD_KINDS)
    assert total == 0
    ADDS[add](gymers, GYMER)  # the same call works for a gymer


def test_a_target_cannot_claim_to_be_set_by_a_coach(gymers):
    """add_target() refuses "coach": only add_client_target() writes a coach's target (T9.17)."""
    with pytest.raises(values.StoreValueError, match="set_by"):
        records.add_target(
            gymers,
            GYMER,
            kcal=2500,
            protein_g=150,
            carbs_g=250,
            fat_g=70,
            set_by="coach",
            effective_from=DAY,
        )


MEAL = {
    "consumed_on": DAY,
    "meal": "lunch",
    "fdc_id": 1,
    "food_name": "Oats",
    "grams": 100.0,
    "kcal": 381.0,
    "protein_g": 13.3,
    "carbohydrate_g": 67.6,
    "fat_g": 6.5,
    "fiber_g": None,
}


LONE_SURROGATE = "CANARY private note 87.3 kg " + chr(0xD800)


@pytest.mark.parametrize("where", ["preference", "food name", "display name", "user ID"])
def test_text_the_store_cannot_encode_is_a_store_value_error(gymers, where):
    """A lone surrogate is refused with a fixed message that holds no part of the text."""
    calls = {
        "preference": lambda: records.add_preference(gymers, GYMER, LONE_SURROGATE),
        "food name": lambda: records.add_meal_item(
            gymers, GYMER, **{**MEAL, "food_name": LONE_SURROGATE}
        ),
        "display name": lambda: users.create_user(gymers, "gym-9", "gymer", LONE_SURROGATE),
        "user ID": lambda: users.create_user(gymers, LONE_SURROGATE, "gymer", "Nine"),
    }
    with pytest.raises(values.StoreValueError) as caught:
        calls[where]()
    assert caught.value.__context__ is None
    assert "CANARY" not in str(caught.value) + repr(caught.value)
    assert sum(_count(gymers, t) for t in records.RECORD_KINDS) == 0
    assert _count(gymers, "users") == 2


def test_an_integer_too_large_for_sqlite_is_a_store_value_error(gymers):
    """An fdc_id of 10**30 is refused with the field's name, not an OverflowError from sqlite3."""
    with pytest.raises(values.StoreValueError, match="fdc_id"):
        records.add_meal_item(gymers, GYMER, **{**MEAL, "fdc_id": 10**30})


def test_a_large_real_number_fits_in_sqlite(gymers):
    """10**30 grams fits in a REAL, so the store keeps it (T9.13's form sets the grams' range)."""
    records.add_meal_item(gymers, GYMER, **{**MEAL, "grams": 10**30})
    [meal] = records.list_meal_items(gymers, GYMER, GYMER)
    assert meal["grams"] == 1e30


@pytest.mark.parametrize("record_id", [0, -1, 2**64])
def test_a_record_id_that_cannot_exist_is_not_found(gymers, record_id):
    """An ID below 1 or beyond SQLite's INTEGER is NotFound, like any unknown ID."""
    with pytest.raises(access.NotFound):
        records.delete_record(gymers, GYMER, "preferences", record_id)


@pytest.mark.parametrize(
    ("function", "kwargs"),
    [
        (
            records.add_profile_entry,
            {"height_cm": 180, "age": 15, "sex": "male", "activity": "light", "goal": "maintain"},
        ),
        (
            records.add_profile_entry,
            {"height_cm": 180, "age": 101, "sex": "male", "activity": "light", "goal": "maintain"},
        ),
        (
            records.add_profile_entry,
            {"height_cm": 50, "age": 30, "sex": "male", "activity": "light", "goal": "maintain"},
        ),
        (records.add_body_measurement, {"weight_kg": 1e300, "measured_on": DAY}),
        (records.add_body_measurement, {"weight_kg": 10.0, "measured_on": DAY}),
        (
            records.add_target,
            {
                "kcal": config.CALORIE_FLOOR_KCAL - 1,
                "protein_g": 1,
                "carbs_g": 1,
                "fat_g": 1,
                "set_by": "user",
                "effective_from": DAY,
            },
        ),
    ],
)
def test_the_profile_ranges_and_the_calorie_floor_hold_in_the_store(gymers, function, kwargs):
    """A minor, a height or weight out of the form's ranges, or a target under the floor fails."""
    with pytest.raises(values.StoreValueError):
        function(gymers, GYMER, **kwargs)
    total = sum(_count(gymers, t) for t in records.RECORD_KINDS)
    assert total == 0


def test_a_target_at_the_calorie_floor_is_accepted(gymers):
    """The floor itself is allowed."""
    records.add_target(
        gymers,
        GYMER,
        kcal=config.CALORIE_FLOOR_KCAL,
        protein_g=1,
        carbs_g=1,
        fat_g=1,
        set_by="user",
        effective_from=DAY,
    )
    assert len(records.list_targets(gymers, GYMER, GYMER)) == 1


def test_a_user_is_created_once_with_one_role(store_conn):
    """create_user stores the role; a second account with the same ID is refused."""
    users.create_user(store_conn, GYMER, "gymer", "One")
    assert users.find_user(store_conn, GYMER)["role"] == "gymer"
    assert users.find_user(store_conn, OTHER) is None
    with pytest.raises(sqlite3.IntegrityError):
        users.create_user(store_conn, GYMER, "coach", "One")
    with pytest.raises(values.StoreValueError):
        users.create_user(store_conn, OTHER, "admin", "Two")


# --- T9.13: a profile save in one transaction, and a meal edit as a new row -----------------------


def test_a_profile_save_writes_the_entry_weight_and_target_together(gymers):
    """add_profile_with_target writes the three rows, all on the given day."""
    records.add_profile_with_target(gymers, GYMER, **PROFILE_WITH_TARGET)
    [entry] = records.list_profile_entries(gymers, GYMER, GYMER)
    [weight] = records.list_body_measurements(gymers, GYMER, GYMER)
    [target] = records.list_targets(gymers, GYMER, GYMER)
    assert entry["age"] == 30
    assert (weight["weight_kg"], weight["measured_on"]) == (80.0, "2026-10-26")
    assert (target["kcal"], target["effective_from"], target["calc_version"]) == (
        2500.0,
        "2026-10-26",
        "t9.13",
    )


def test_a_profile_save_without_a_weight_writes_no_weight(gymers):
    """weight_kg=None (the goal control) writes the entry and the target only."""
    records.add_profile_with_target(gymers, GYMER, **{**PROFILE_WITH_TARGET, "weight_kg": None})
    assert _count(gymers, "profile_entries") == _count(gymers, "nutrition_targets") == 1
    assert _count(gymers, "body_measurements") == 0


def test_a_profile_save_that_fails_at_the_target_writes_nothing(gymers, monkeypatch):
    """A failure after the entry is written rolls the whole save back (one transaction)."""
    failing = "INSERT INTO nutrition_targets (no_such_column) VALUES (?)"
    monkeypatch.setattr(records, "_ADD_TARGET", failing)
    with pytest.raises(sqlite3.OperationalError):
        records.add_profile_with_target(gymers, GYMER, **PROFILE_WITH_TARGET)
    assert sum(_count(gymers, t) for t in records.RECORD_KINDS) == 0


def test_a_profile_save_under_the_calorie_floor_writes_nothing(gymers):
    """Every row is checked before the transaction: a target under the floor writes no entry."""
    with pytest.raises(values.StoreValueError, match="kcal"):
        records.add_profile_with_target(
            gymers, GYMER, **{**PROFILE_WITH_TARGET, "kcal": config.CALORIE_FLOOR_KCAL - 1}
        )
    assert sum(_count(gymers, t) for t in records.RECORD_KINDS) == 0


def test_replacing_a_meal_item_deletes_it_and_adds_a_new_row(gymers):
    """The edited item is a new row with the new values; the old row is gone."""
    old = records.add_meal_item(gymers, GYMER, **MEAL)
    new = records.replace_meal_item(
        gymers, GYMER, old, **{**MEAL, "meal": "dinner", "grams": 50.0, "kcal": 190.5}
    )
    # SQLite may give the new row the old ID (it was the largest); the values show the new row.
    [meal] = records.list_meal_items(gymers, GYMER, GYMER)
    assert (meal["id"], meal["meal"], meal["grams"], meal["kcal"]) == (new, "dinner", 50.0, 190.5)


@pytest.mark.parametrize("record_id", ["theirs", 999, 0, None, "1"])
def test_replacing_someone_elses_or_a_missing_meal_item_is_not_found(gymers, record_id):
    """Another user's item, or an ID that does not exist, gives NotFound and writes nothing."""
    theirs = records.add_meal_item(gymers, OTHER, **MEAL)
    with pytest.raises(access.NotFound):
        records.replace_meal_item(
            gymers, GYMER, theirs if record_id == "theirs" else record_id, **MEAL
        )
    assert [row["id"] for row in gymers.execute("SELECT id FROM meal_items")] == [theirs]


def test_replacing_a_meal_item_with_a_bad_value_keeps_the_old_row(gymers):
    """The new row is checked before the delete, so a bad edit leaves the item as it was."""
    old = records.add_meal_item(gymers, GYMER, **MEAL)
    with pytest.raises(values.StoreValueError):
        records.replace_meal_item(gymers, GYMER, old, **{**MEAL, "grams": 0})
    assert [row["id"] for row in records.list_meal_items(gymers, GYMER, GYMER)] == [old]


def test_a_coach_cannot_replace_a_meal_item(gymers):
    """replace_meal_item is a gymer's own write, like every add_* function."""
    users.create_user(gymers, "a-coach", "coach", "Coach")
    with pytest.raises(access.NotFound):
        records.replace_meal_item(gymers, "a-coach", 1, **MEAL)


# --- The workout log's sets (T9.14) ---------------------------------------------------------------


def _set(**change) -> records.ExerciseSet:
    """Return one valid set (squat, 5 reps at 100 kg, RPE 8), with the given fields changed."""
    fields = {"exercise_id": "squat", "set_no": 1, "reps": 5, "weight_kg": 100.0, "rpe": 8.0}
    return records.ExerciseSet(**{**fields, **change})


@pytest.mark.parametrize(
    "change",
    [
        {"exercise_id": "CANARY-EXERCISE"},
        {"exercise_id": "Squat"},
        {"reps": 0},
        {"reps": config.WORKOUT_REPS_RANGE[1] + 1},
        {"reps": 5.5},
        {"weight_kg": -0.5},
        {"weight_kg": config.WORKOUT_WEIGHT_KG_RANGE[1] + 0.5},
        {"rpe": 0.5},
        {"rpe": 10.5},
        {"rpe": 7.25},
        {"set_no": 0},
    ],
)
def test_a_set_off_the_list_or_out_of_its_ranges_is_refused(gymers, change):
    """An unknown exercise, reps, kg or RPE outside config's ranges writes nothing."""
    with pytest.raises(values.StoreValueError) as caught:
        records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=[_set(**change)])
    assert "CANARY" not in str(caught.value)
    assert _count(gymers, "workout_sessions") == _count(gymers, "exercise_sets") == 0


@pytest.mark.parametrize(
    "change",
    [
        {"reps": config.WORKOUT_REPS_RANGE[0], "weight_kg": 0.0, "rpe": None},
        {"reps": config.WORKOUT_REPS_RANGE[1], "weight_kg": config.WORKOUT_WEIGHT_KG_RANGE[1]},
        {"rpe": config.WORKOUT_RPE_RANGE[0]},
        {"rpe": config.WORKOUT_RPE_RANGE[1]},
        {"rpe": 7.5},
    ],
)
def test_a_set_at_the_ends_of_its_ranges_is_kept(gymers, change):
    """The ranges' ends, a body-weight set at 0 kg and a half-step RPE are allowed."""
    records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=[_set(**change)])
    [session] = records.list_workout_sessions(gymers, GYMER, GYMER)
    assert len(session["sets"]) == 1


def test_a_workout_has_at_most_the_sets_config_allows(gymers):
    """WORKOUT_MAX_SETS sets are kept; one more is refused with nothing written."""
    most = [_set(set_no=n) for n in range(1, config.WORKOUT_MAX_SETS + 1)]
    records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=most)
    too_many = [*most, _set(set_no=config.WORKOUT_MAX_SETS + 1)]
    with pytest.raises(values.StoreValueError, match="sets"):
        records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=too_many)
    assert _count(gymers, "workout_sessions") == 1


def test_replacing_a_workout_keeps_only_the_edited_one(gymers):
    """An edit deletes the old session and its sets and writes the new ones (AC-24)."""
    two_sets = [_set(), _set(set_no=2)]
    old = records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=two_sets)
    new = records.replace_workout_session(
        gymers, GYMER, old, performed_on=date(2026, 10, 27), sets=[_set(reps=8, weight_kg=90.0)]
    )
    [session] = records.list_workout_sessions(gymers, GYMER, GYMER)
    # SQLite may give the new row the deleted row's ID (no AUTOINCREMENT): the content counts.
    assert session["id"] == new
    assert session["performed_on"] == "2026-10-27"
    assert session["sets"] == [
        {"exercise_id": "squat", "set_no": 1, "reps": 8, "weight_kg": 90.0, "rpe": 8.0}
    ]
    assert _count(gymers, "exercise_sets") == 1


def test_a_failed_edit_keeps_the_old_workout(gymers):
    """A bad set or a duplicate set number in the edit leaves the old session as it was."""
    old = records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=[_set()])
    before = records.list_workout_sessions(gymers, GYMER, GYMER)
    with pytest.raises(values.StoreValueError):
        records.replace_workout_session(gymers, GYMER, old, performed_on=DAY, sets=[_set(reps=0)])
    with pytest.raises(sqlite3.IntegrityError):
        records.replace_workout_session(gymers, GYMER, old, performed_on=DAY, sets=[_set(), _set()])
    assert records.list_workout_sessions(gymers, GYMER, GYMER) == before


@pytest.mark.parametrize("actor", [OTHER, "a-coach", world.MISSING])
def test_only_the_owner_replaces_a_workout(gymers, actor):
    """Another gymer, a coach or a missing user gets NotFound, and the workout stays."""
    users.create_user(gymers, "a-coach", "coach", "Coach")
    old = records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=[_set()])
    before = records.list_workout_sessions(gymers, GYMER, GYMER)
    with pytest.raises(access.NotFound):
        records.replace_workout_session(gymers, actor, old, performed_on=DAY, sets=[_set()])
    assert records.list_workout_sessions(gymers, GYMER, GYMER) == before


@pytest.mark.parametrize("session_id", [999, 0, None, "1"])
def test_replacing_a_missing_workout_is_not_found(gymers, session_id):
    """An ID that does not exist or cannot be one gives NotFound and writes nothing."""
    with pytest.raises(access.NotFound):
        records.replace_workout_session(gymers, GYMER, session_id, performed_on=DAY, sets=[_set()])
    assert _count(gymers, "workout_sessions") == 0


def test_a_workout_after_today_is_refused_and_today_is_kept(gymers):
    """A day after today in Berlin is refused, by an add and by an edit; today is allowed."""
    today = account.today()
    with pytest.raises(values.StoreValueError, match="performed_on"):
        records.add_workout_session(
            gymers, GYMER, performed_on=today + timedelta(days=1), sets=[_set()]
        )
    kept = records.add_workout_session(gymers, GYMER, performed_on=today, sets=[_set()])
    with pytest.raises(values.StoreValueError, match="performed_on"):
        records.replace_workout_session(
            gymers, GYMER, kept, performed_on=today + timedelta(days=30), sets=[_set()]
        )
    [session] = records.list_workout_sessions(gymers, GYMER, GYMER)
    assert session["performed_on"] == today.isoformat()


@pytest.mark.parametrize("sets", ["squat", b"squat", None, [{"exercise_id": "squat"}], ("x",)])
def test_sets_that_are_not_exercise_sets_are_a_store_value_error(gymers, sets):
    """A text, None or a list of other things gives StoreValueError, never AttributeError."""
    with pytest.raises(values.StoreValueError, match="sets"):
        records.add_workout_session(gymers, GYMER, performed_on=DAY, sets=sets)
    assert _count(gymers, "workout_sessions") == 0


# --- T9.17: a coach's target for a client --------------------------------------------------------

COACH_TARGET = {"kcal": 2100.0, "protein_g": 170.0, "carbs_g": 200.0, "fat_g": 65.0}


@pytest.fixture
def coached(store_conn):
    """Build the made-up world of two coaches and four gymers; return the relationship IDs."""
    return world.build(store_conn)


def _set_target(conn, coach=world.COACH_A, client=world.SHARED, **changes):
    """Set a coach's target for a client with the test's values; return its ID."""
    return records.add_client_target(
        conn, coach, client, **{**COACH_TARGET, **changes}, effective_from=DAY
    )


def _audit(conn):
    """Return every audit row as a dict, by ID."""
    return [dict(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]


def test_a_coach_sets_a_shared_clients_target_with_one_audit_row(store_conn, coached):
    """The new row is the coach's; the audit row names the row, never a value."""
    target_id = _set_target(store_conn)
    rows = records.list_targets(store_conn, world.SHARED, world.SHARED)
    [target] = [row for row in rows if row["id"] == target_id]
    assert (target["kcal"], target["set_by"], target["calc_version"]) == (2100.0, "coach", None)
    assert target["effective_from"] == DAY.isoformat()
    [row] = _audit(store_conn)
    assert row["actor_id"] == world.COACH_A
    assert row["subject_id"] == world.SHARED
    assert (row["action"], row["resource_type"], row["resource_id"]) == (
        "target_set",
        "nutrition_targets",
        target_id,
    )
    assert "2100" not in str(row)


def test_a_coach_cannot_set_a_target_under_the_calorie_floor(store_conn, coached):
    """The floor holds for a coach too: refused before the transaction, nothing written."""
    before = _count(store_conn, "nutrition_targets")
    with pytest.raises(values.StoreValueError, match="kcal"):
        _set_target(store_conn, kcal=config.CALORIE_FLOOR_KCAL - 1)
    assert _count(store_conn, "nutrition_targets") == before
    assert _audit(store_conn) == []
    _set_target(store_conn, kcal=config.CALORIE_FLOOR_KCAL)  # the floor itself is allowed


def test_a_failure_after_the_insert_leaves_no_target_and_no_audit_row(
    store_conn, coached, monkeypatch
):
    """The share check, the insert and the audit row are one transaction."""
    before = _count(store_conn, "nutrition_targets")

    def failing_audit(*args, **kwargs):
        """Fail as the audit row is written."""
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(records, "audit", failing_audit)
    with pytest.raises(sqlite3.OperationalError):
        _set_target(store_conn)
    assert _count(store_conn, "nutrition_targets") == before


def test_a_coach_s_target_cannot_start_after_today(store_conn, coached, monkeypatch):
    """A day after today is refused before any write: no row, no audit row; today is accepted."""
    monkeypatch.setattr(records.metrics, "berlin_day", lambda moment=None: DAY)
    before = _count(store_conn, "nutrition_targets")
    with pytest.raises(values.StoreValueError, match="effective_from"):
        records.add_client_target(
            store_conn,
            world.COACH_A,
            world.SHARED,
            **COACH_TARGET,
            effective_from=DAY + timedelta(days=1),
        )
    assert _count(store_conn, "nutrition_targets") == before
    assert _audit(store_conn) == []
    _set_target(store_conn)  # DAY itself, today here


def test_the_gymer_cannot_delete_a_target_their_coach_set(store_conn, coached):
    """delete_record() refuses a coach's target with NotFound and deletes nothing."""
    target_id = _set_target(store_conn)
    with pytest.raises(access.NotFound):
        records.delete_record(store_conn, world.SHARED, "nutrition_targets", target_id)
    ids = [row["id"] for row in records.list_targets(store_conn, world.SHARED, world.SHARED)]
    assert target_id in ids


def test_the_gymer_still_deletes_a_system_or_user_target(store_conn, coached):
    """Only a coach's target is kept from delete_record(); the gymer's own still go."""
    _set_target(store_conn)
    for source in ("system", "user"):
        own = records.add_target(
            store_conn, world.SHARED, **COACH_TARGET, set_by=source, effective_from=DAY
        )
        records.delete_record(store_conn, world.SHARED, "nutrition_targets", own)
    stored = records.list_targets(store_conn, world.SHARED, world.SHARED)
    sources = [row["set_by"] for row in stored]
    assert sources == ["system", "coach"]  # world.add_records' target and the coach's


@pytest.mark.parametrize("who", [world.SHARED, world.COACH_A])
def test_deleting_everything_removes_a_coach_set_target(store_conn, coached, who):
    """Only delete_user_data() removes a coach's target: the gymer's, or the coach's (AC-34)."""
    target_id = _set_target(store_conn)
    my_data.delete_user_data(store_conn, who, world.no_threads)
    found = "SELECT 1 FROM nutrition_targets WHERE id = ?"
    if who == world.SHARED:
        assert store_conn.execute(found, (target_id,)).fetchone() is None
    else:
        # The coach's delete takes the audit rows that name them; the gymer's row stays theirs.
        assert store_conn.execute(found, (target_id,)).fetchone() is not None
        assert _audit(store_conn) == []


def test_a_profile_save_keeps_the_coachs_target_while_the_gymer_has_a_coach(store_conn, coached):
    """With the coach's target the latest and a coach now, a Save writes no target (T9.17)."""
    _set_target(store_conn)
    before = _count(store_conn, "nutrition_targets")
    written = records.add_profile_with_target(store_conn, world.SHARED, **PROFILE_WITH_TARGET)
    assert written is False
    assert _count(store_conn, "nutrition_targets") == before
    assert len(records.list_profile_entries(store_conn, world.SHARED, world.SHARED)) == 2
    latest = records.list_targets(store_conn, world.SHARED, world.SHARED)[-1]
    assert latest["set_by"] == "coach"


def test_a_profile_save_replaces_the_coachs_target_once_the_relationship_ended(store_conn, coached):
    """Without a coach, a Save writes its target again, which becomes the latest."""
    _set_target(store_conn)
    users.end_relationship(store_conn, world.SHARED, coached[world.SHARED])
    later = {**PROFILE_WITH_TARGET, "day": DAY + timedelta(days=1)}
    assert records.add_profile_with_target(store_conn, world.SHARED, **later) is True
    latest = records.list_targets(store_conn, world.SHARED, world.SHARED)[-1]
    assert latest["set_by"] == "system"


def test_a_profile_save_replaces_it_when_nutrition_is_not_shared(store_conn, coached):
    """A coach the gymer shares no nutrition with does not keep an earlier coach's target."""
    _set_target(store_conn)
    users.set_consent(store_conn, world.SHARED, coached[world.SHARED], "nutrition", False)
    assert records.add_profile_with_target(store_conn, world.SHARED, **PROFILE_WITH_TARGET)
    assert records.list_targets(store_conn, world.SHARED, world.SHARED)[-1]["set_by"] == "system"


def test_a_profile_save_with_a_coach_but_no_coach_target_writes_its_target(store_conn, coached):
    """A coach alone does not stop the Save: only the coach's target as the latest does."""
    assert records.add_profile_with_target(store_conn, world.SHARED, **PROFILE_WITH_TARGET)
    assert records.list_targets(store_conn, world.SHARED, world.SHARED)[-1]["set_by"] == "system"
