"""The store's file, schema and migrations (T9.6): tables, foreign keys, checks, UTC, no updates."""

import os
import re
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import get_args

import pytest

from src import config, profile
from src.store import access, db, my_data, schema, users, values
from tests.store_world import no_threads, opened

ROOT = config.PROJECT_ROOT
TABLES = {
    "users",
    "invitations",
    "coach_clients",
    "consents",
    "profile_entries",
    "body_measurements",
    "nutrition_targets",
    "meal_items",
    "workout_sessions",
    "exercise_sets",
    "preferences",
    "ai_reviews",
    "ai_evidence_refs",
    "ai_review_scopes",
    "audit_log",
    "invite_attempts",
    "review_questions",
    "notification_reads",
    "food_suggestion_lists",
    "food_suggestion_items",
    "messages",
    "meal_plans",
    "meal_plan_items",
    "recipes",
    "recipe_versions",
    "recipe_ingredients",
    "recipe_ratings",
    "recipe_comments",
    "client_notes",
    "ai_consents",
    "message_drafts",
    "dish_suggestion_counts",
    "recipe_video_clicks",
    "food_requests",
    "food_request_answers",
    "booking_slots",
    "bookings",
    "booking_events",
    "request_days",
    "request_minutes",
    "app_spend",
    "store_key_check",
}
# SQLite's own table behind recipes' AUTOINCREMENT (T11.8): the highest recipe ID, no user data.
SQLITE_SEQUENCE = "sqlite_sequence"
NOW = "2026-10-27T10:00:00+00:00"
DAY = "2026-10-27"
# A valid row for every table; the rows they refer to are made by _seed().
VALID_ROWS = {
    "users": {"id": "g2", "role": "gymer", "display_name": "Gym Two", "created_at": NOW},
    "invitations": {
        "coach_id": "c1",
        "code_hash": "h1",
        "created_at": NOW,
        "expires_at": NOW,
        "used_at": None,
    },
    "coach_clients": {
        "coach_id": "c1",
        "client_id": "g1",
        "status": "ended",
        "accepted_at": NOW,
        "ended_at": NOW,
    },
    "consents": {"relationship_id": 1, "scope": "body", "granted_at": NOW, "revoked_at": NOW},
    "profile_entries": {
        "user_id": "g1",
        "height_cm": 181.0,
        "age": 30,
        "sex": "male",
        "activity": "moderate",
        "goal": "maintain",
        "recorded_at": NOW,
    },
    "body_measurements": {
        "user_id": "g1",
        "weight_kg": 80.0,
        "measured_on": DAY,
        "recorded_at": NOW,
    },
    "nutrition_targets": {
        "user_id": "g1",
        "kcal": 2500.0,
        "protein_g": 150.0,
        "carbs_g": 300.0,
        "fat_g": 70.0,
        "set_by": "system",
        "calc_version": "1",
        "effective_from": DAY,
        "created_at": NOW,
    },
    "meal_items": {
        "user_id": "g1",
        "consumed_on": DAY,
        "meal": "lunch",
        "fdc_id": 1,
        "food_name": "Oats",
        "grams": 150.0,
        "kcal": 570.0,
        "protein_g": 20.0,
        "carbohydrate_g": 100.0,
        "fat_g": 10.0,
        "fiber_g": None,
        "recorded_at": NOW,
    },
    "workout_sessions": {"user_id": "g1", "performed_on": DAY, "recorded_at": NOW},
    "exercise_sets": {
        "session_id": 1,
        "exercise_id": "squat",
        "set_no": 2,
        "reps": 5,
        "weight_kg": 100.0,
        "rpe": 8.0,
    },
    "preferences": {"user_id": "g1", "text": "vegetarian", "created_at": NOW},
    "ai_reviews": {
        "client_id": "g1",
        "coach_id": "c1",
        "period_start": DAY,
        "metrics": "{}",
        "data_quality": "{}",
        "draft": "{}",
        "final": None,
        "status": "PENDING_REVIEW",
        "edited_by_coach": 0,
        "model_version": "m",
        "prompt_version": "0123456789ab",
        "created_at": NOW,
        "reviewed_by": None,
        "reviewed_at": None,
    },
    "ai_evidence_refs": {"review_id": 1, "source_id": "s1", "chunk_id": "s1-0"},
    "ai_review_scopes": {"review_id": 1, "scope": "training"},
    "audit_log": {
        "actor_id": "c1",
        "subject_id": "g1",
        "action": "read",
        "resource_type": "meal_items",
        "resource_id": None,
        "created_at": NOW,
    },
    "invite_attempts": {"user_id": "g1", "day": DAY, "count": 1},
    "review_questions": {
        "review_id": 1,
        "author_id": "g1",
        "kind": "question",
        "text": "Why fewer carbs?",
        "created_at": NOW,
    },
    "notification_reads": {"user_id": "g1", "read_up_to": NOW},
    "food_suggestion_lists": {"client_id": "g1", "coach_id": "c1", "created_at": NOW},
    "food_suggestion_items": {
        "list_id": 1,
        "meal": "breakfast",
        "fdc_id": 2,
        "food_name": "Oats",
        "grams": 80.0,
    },
    "messages": {
        "relationship_id": 1,
        "sender_id": "g1",
        "text": "Had oats this morning.",
        "created_at": NOW,
    },
    "meal_plans": {"client_id": "g1", "coach_id": "c1", "created_at": NOW},
    "meal_plan_items": {
        "plan_id": 1,
        "meal": "lunch",
        "fdc_id": 3,
        "food_name": "Rice",
        "grams": 150.0,
        "kcal": 195.0,
        "protein_g": 4.0,
        "carbohydrate_g": 42.0,
        "fat_g": 0.4,
    },
    "recipes": {"coach_id": "c1", "created_at": NOW},
    "recipe_versions": {
        "recipe_id": 1,
        "name": "Rice bowl",
        "steps": "Cook the rice.",
        "created_at": NOW,
    },
    "recipe_ingredients": {
        "version_id": 1,
        "fdc_id": 3,
        "food_name": "Rice",
        "grams": 150.0,
        "kcal": 195.0,
        "protein_g": 4.0,
        "carbohydrate_g": 42.0,
        "fat_g": 0.4,
        "fiber_g": 0.6,
    },
    "recipe_ratings": {"recipe_id": 1, "client_id": "g1", "stars": 4, "created_at": NOW},
    "recipe_comments": {
        "recipe_id": 1,
        "version_id": 1,
        "client_id": "g1",
        "text": "Quick to make.",
        "created_at": NOW,
    },
    "client_notes": {
        "relationship_id": 1,
        "coach_id": "c1",
        "client_id": "g1",
        "kind": "food_preference",
        "text": "Likes rice.",
        "replaces": None,
        "created_at": NOW,
        "prompt_version": "0123456789ab",
    },
    "ai_consents": {
        "user_id": "g1",
        "purpose": "message_drafts",
        "relationship_id": None,
        "text_version": "0123456789ab",
        "given_at": NOW,
        "withdrawn_at": None,
    },
    "message_drafts": {"message_id": 1},
    "booking_slots": {
        "coach_id": "c1",
        "starts_at": NOW,
        "minutes": 30,
        "created_at": NOW,
        "withdrawn_at": None,
    },
    "bookings": {
        "slot_id": 1,
        "relationship_id": 1,
        "coach_id": "c1",
        "client_id": "g1",
        "created_at": NOW,
    },
    "booking_events": {"booking_id": 1, "actor_id": "c1", "kind": "confirmed", "created_at": NOW},
    "dish_suggestion_counts": {"user_id": "g1", "day": "2026-10-27"},
    "recipe_video_clicks": {"recipe_id": 1},
    "food_requests": {
        "client_id": "g1",
        "coach_id": "c1",
        "consent_id": 1,
        "name": "Pho bo",
        "note": None,
        "created_at": NOW,
    },
    "food_request_answers": {
        "request_id": 1,
        "coach_id": "c1",
        "recipe_id": 1,
        "reason": None,
        "created_at": NOW,
    },
    "request_days": {"user_id": "g1", "day": DAY, "n": 1},
    "request_minutes": {"user_id": "g1", "minute": "2026-10-27T10:00", "n": 1},
    "app_spend": {"day": DAY, "tokens": 1200, "cost_micro_usd": 345},
}
NON_NEGATIVE = [
    ("profile_entries", "age"),
    ("nutrition_targets", "kcal"),
    ("nutrition_targets", "protein_g"),
    ("nutrition_targets", "carbs_g"),
    ("nutrition_targets", "fat_g"),
    ("meal_items", "kcal"),
    ("meal_items", "protein_g"),
    ("meal_items", "carbohydrate_g"),
    ("meal_items", "fat_g"),
    ("meal_items", "fiber_g"),
    ("meal_plan_items", "kcal"),
    ("meal_plan_items", "protein_g"),
    ("meal_plan_items", "carbohydrate_g"),
    ("meal_plan_items", "fat_g"),
    ("recipe_ingredients", "kcal"),
    ("recipe_ingredients", "protein_g"),
    ("recipe_ingredients", "carbohydrate_g"),
    ("recipe_ingredients", "fat_g"),
    ("recipe_ingredients", "fiber_g"),
    ("exercise_sets", "reps"),
    ("exercise_sets", "weight_kg"),
    ("exercise_sets", "rpe"),
    ("invite_attempts", "count"),
    ("app_spend", "tokens"),
    ("app_spend", "cost_micro_usd"),
]
ABOVE_ZERO = [
    ("profile_entries", "height_cm"),
    ("body_measurements", "weight_kg"),
    ("meal_items", "grams"),
    ("meal_items", "fdc_id"),
    ("food_suggestion_items", "grams"),
    ("food_suggestion_items", "fdc_id"),
    ("meal_plan_items", "grams"),
    ("meal_plan_items", "fdc_id"),
    ("recipe_ingredients", "grams"),
    ("recipe_ingredients", "fdc_id"),
    ("request_days", "n"),
    ("request_minutes", "n"),
]
IMMUTABLE = [
    "profile_entries",
    "body_measurements",
    "nutrition_targets",
    "meal_items",
    "workout_sessions",
    "exercise_sets",
    "preferences",
    "audit_log",
    "review_questions",
    "notification_reads",
    "food_suggestion_lists",
    "food_suggestion_items",
    "messages",
    "meal_plans",
    "meal_plan_items",
    "recipes",
    "recipe_versions",
    "recipe_ingredients",
    "recipe_ratings",
    "recipe_comments",
    "client_notes",
    "message_drafts",
    "dish_suggestion_counts",
    "recipe_video_clicks",
    "food_requests",
    "food_request_answers",
    "bookings",
    "booking_events",
    "request_days",
    "request_minutes",
    "app_spend",
]


def _insert(conn, table, row):
    """Insert one row into a table (test-only SQL built from the test's own names)."""
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(row.values()))


def _seed(conn):
    """Insert the rows the valid rows refer to: users, a relationship, a session, a review."""
    _insert(conn, "users", {"id": "c1", "role": "coach", "display_name": "C", "created_at": NOW})
    _insert(conn, "users", {"id": "g1", "role": "gymer", "display_name": "G", "created_at": NOW})
    _insert(
        conn, "coach_clients", {**VALID_ROWS["coach_clients"], "status": "active", "ended_at": None}
    )
    _insert(conn, "workout_sessions", VALID_ROWS["workout_sessions"])
    review = VALID_ROWS["ai_reviews"]
    if "prompt_version" not in {row[1] for row in conn.execute("PRAGMA table_info(ai_reviews)")}:
        # Before version 7 (T10.4) a review has no prompt_version.
        review = {name: value for name, value in review.items() if name != "prompt_version"}
    _insert(conn, "ai_reviews", review)
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    if "food_suggestion_lists" in names:  # from version 6 (T9.34)
        _insert(conn, "food_suggestion_lists", VALID_ROWS["food_suggestion_lists"])
    if "meal_plans" in names:  # from version 9 (T11.7)
        _insert(conn, "meal_plans", VALID_ROWS["meal_plans"])
    if "recipes" in names:  # from version 10 (T11.8)
        _insert(conn, "recipes", VALID_ROWS["recipes"])
        _insert(conn, "recipe_versions", VALID_ROWS["recipe_versions"])
    if "message_drafts" in names:  # from version 11 (T11.5): a message for its drafted mark
        _insert(conn, "messages", VALID_ROWS["messages"])
    if "food_requests" in names:  # from version 16 (T11.21): a consent and a request to answer
        consent = {**VALID_ROWS["consents"], "scope": "nutrition", "revoked_at": None}
        _insert(conn, "consents", consent)
        _insert(conn, "food_requests", VALID_ROWS["food_requests"])
    if "bookings" in names:  # from version 18 (T11.39): a slot and a booking of it
        _insert(conn, "booking_slots", VALID_ROWS["booking_slots"])
        _insert(conn, "bookings", VALID_ROWS["bookings"])


def _columns(conn, table):
    """Return the column names of a table."""
    return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]


def test_connect_creates_the_file_in_the_configured_folder_with_every_table(store_conn):
    """A new file is made at config.STORE_PATH and migrated to the latest version."""
    assert config.STORE_PATH.is_file()
    names = {
        row["name"]
        for row in store_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert names == TABLES | {SQLITE_SEQUENCE}
    assert db.schema_version(store_conn) == len(schema.MIGRATIONS) == 23


def test_the_store_folder_is_gitignored_and_inside_the_project():
    """The real file lives in data/store/, which .gitignore keeps out of the repo."""
    # conftest points the config at a temporary file, so read the real values from the module text.
    source = (ROOT / "src" / "config" / "paths.py").read_text(encoding="utf-8")
    assert 'STORE_DIR = PROJECT_ROOT / "data" / "store"' in source
    assert 'STORE_PATH = STORE_DIR / "fitkompass.sqlite3"' in source
    assert "data/store/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_a_given_path_is_used_instead_of_the_config(tmp_path):
    """connect(path) opens that file and makes its folder."""
    path = tmp_path / "nested" / "other.sqlite3"
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
    assert path.is_file()
    assert not config.STORE_PATH.exists()


def test_every_table_is_strict(store_conn):
    """A value of the wrong type is refused by every table."""
    strict = {row["name"]: row["strict"] for row in store_conn.execute("PRAGMA table_list")}
    assert all(strict[table] == 1 for table in TABLES)
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            store_conn,
            "body_measurements",
            {**VALID_ROWS["body_measurements"], "weight_kg": "heavy"},
        )


def test_foreign_keys_are_on_in_every_connection(store_conn):
    """A row that refers to a missing user is refused."""
    assert store_conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(store_conn, "preferences", VALID_ROWS["preferences"])


def test_temporary_data_stays_in_memory(store_conn):
    """temp_store is MEMORY, and this SQLite build honours it (not compiled with TEMP_STORE=0)."""
    assert store_conn.execute("PRAGMA temp_store").fetchone()[0] == 2
    options = {row[0] for row in store_conn.execute("PRAGMA compile_options")}
    # TEMP_STORE=0 always uses files and ignores the pragma; 1 (the default) and 2 honour it.
    assert "TEMP_STORE=0" not in options


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_the_store_folder_and_file_are_owner_only():
    """The app's folder is 0700 and the file 0600, also when the folder already existed."""
    config.STORE_DIR.mkdir(mode=0o755, parents=True)
    os.chmod(config.STORE_DIR, 0o755)
    with db.connect():
        pass
    assert stat.S_IMODE(config.STORE_DIR.stat().st_mode) == 0o700
    assert stat.S_IMODE(config.STORE_PATH.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_a_file_made_before_the_permissions_were_set_is_made_owner_only():
    """An existing 0644 file (from an older version) is changed to 0600 at the next connect."""
    with db.connect():
        pass
    os.chmod(config.STORE_PATH, 0o644)
    with db.connect():
        pass
    assert stat.S_IMODE(config.STORE_PATH.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_a_failed_chmod_closes_the_store(monkeypatch):
    """If the file cannot be made owner-only, connect() raises StoreError and opens nothing."""

    def refuse(*args, **kwargs):
        """Fail as chmod does on a file owned by another account."""
        raise PermissionError("not ours")

    monkeypatch.setattr(os, "chmod", refuse)
    with pytest.raises(db.StoreError, match="folder or permissions could not be set") as caught:
        with db.connect():
            pytest.fail("the store must not open")
    # The OS error, whose text names the path, is neither the cause nor the context.
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_a_folder_that_cannot_be_made_closes_the_store(monkeypatch):
    """If mkdir fails (here with a path in its text), connect() raises StoreError, path-free."""

    def refuse(*args, **kwargs):
        """Fail as mkdir does on a read-only parent, naming the path."""
        raise PermissionError(13, "Permission denied", "CANARY-PATH/data/store")

    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(db.StoreError) as caught:
        with db.connect():
            pytest.fail("the store must not open")
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "CANARY-PATH" not in str(caught.value) + repr(caught.value)


def test_a_file_where_the_folder_should_be_closes_the_store():
    """A file named like the store's folder makes connect() raise StoreError, on every OS."""
    config.STORE_DIR.parent.mkdir(parents=True, exist_ok=True)
    config.STORE_DIR.write_text("not a folder", encoding="utf-8")
    with pytest.raises(db.StoreError, match="could not be set") as caught:
        with db.connect():
            pytest.fail("the store must not open")
    assert caught.value.__context__ is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_the_file_is_private_before_sqlite_opens_it(monkeypatch):
    """With an existing 0755 folder, the folder is 0700 and the file 0600 when SQLite opens it."""
    config.STORE_DIR.mkdir(mode=0o755, parents=True)
    os.chmod(config.STORE_DIR, 0o755)
    seen = []
    real_connect = sqlite3.connect

    def watching(path, *args, **kwargs):
        """Record the folder's and the file's modes at the moment SQLite opens the file."""
        seen.append(
            (stat.S_IMODE(config.STORE_DIR.stat().st_mode), stat.S_IMODE(Path(path).stat().st_mode))
        )
        return real_connect(path, *args, **kwargs)

    monkeypatch.setattr(db.sqlite3, "connect", watching)
    with db.connect():
        pass
    assert seen == [(0o700, 0o600)]


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_an_existing_database_is_never_opened_outside_sqlite(monkeypatch):
    """A second connect() opens no descriptor of the existing file (closing one drops locks)."""
    with db.connect():
        pass
    opened = []
    real_open = os.open

    def watching(path, *args, **kwargs):
        """Record every path os.open returns a descriptor for (a refused O_EXCL opens none)."""
        descriptor = real_open(path, *args, **kwargs)
        opened.append(Path(path))
        return descriptor

    monkeypatch.setattr(db.os, "open", watching)
    with db.connect():
        pass
    assert config.STORE_PATH not in opened


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_a_read_only_database_is_made_0600_and_opens():
    """An existing 0400 file (made read-only by hand) still opens and ends at 0600."""
    with db.connect():
        pass
    os.chmod(config.STORE_PATH, 0o400)
    with db.connect() as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
    assert stat.S_IMODE(config.STORE_PATH.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
@pytest.mark.parametrize("refused", ["open", "chmod"])
def test_a_file_that_cannot_be_made_private_closes_the_store(tmp_path, monkeypatch, refused):
    """For a caller's path (no folder chmod), a refused os.open or chmod raises StoreError."""

    def refuse(*args, **kwargs):
        """Fail as the OS does on a file owned by another account."""
        raise PermissionError(13, "Permission denied", "CANARY-PATH")

    monkeypatch.setattr(db.os, refused, refuse)
    with pytest.raises(db.StoreError) as caught:
        with db.connect(tmp_path / "s.sqlite3"):
            pytest.fail("the store must not open")
    assert caught.value.__context__ is None
    assert "CANARY-PATH" not in str(caught.value) + repr(caught.value)


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_a_folder_a_caller_passes_keeps_its_permissions(tmp_path):
    """connect(path) makes the file owner-only but leaves an existing folder as it was."""
    os.chmod(tmp_path, 0o755)
    with db.connect(tmp_path / "s.sqlite3"):
        pass
    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o755
    assert stat.S_IMODE((tmp_path / "s.sqlite3").stat().st_mode) == 0o600


def test_deleted_rows_are_overwritten_in_the_file(tmp_path):
    """secure_delete is on, so a deleted value is no longer in the file's bytes."""
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
        _seed(conn)
        _insert(conn, "preferences", {**VALID_ROWS["preferences"], "text": "CANARY-DELETED"})
        conn.execute("DELETE FROM preferences")
    assert b"CANARY-DELETED" not in path.read_bytes()


# The key's check table holds the one row the migration wrote (tests/test_store_sealing.py).
@pytest.mark.parametrize("table", sorted(TABLES - {"store_key_check"}))
def test_every_valid_row_is_accepted(store_conn, table):
    """The test's valid rows really are valid, so the refusals below test one thing each."""
    _seed(store_conn)
    _insert(store_conn, table, VALID_ROWS[table])


@pytest.mark.parametrize(("table", "column"), NON_NEGATIVE + ABOVE_ZERO)
def test_negative_quantities_are_refused(store_conn, table, column):
    """Every quantity column refuses a value below zero."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, table, {**VALID_ROWS[table], column: -1})


@pytest.mark.parametrize(("table", "column"), ABOVE_ZERO)
def test_weights_heights_and_grams_must_be_above_zero(store_conn, table, column):
    """Zero is refused where it means nothing (a weight, a height, grams eaten, a food ID)."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, table, {**VALID_ROWS[table], column: 0})


def _time_columns(conn):
    """Return (table, column) for every timestamp column, by its name."""
    return [
        (table, column)
        for table in sorted(TABLES)
        for column in _columns(conn, table)
        if column.endswith("_at")
    ]


def test_every_timestamp_column_refuses_a_time_that_is_not_utc(store_conn):
    """A local time, or one with another offset, is refused in every *_at column (D21)."""
    columns = _time_columns(store_conn)
    # T11.8's three created_at, T11.5's given_at and withdrawn_at, T11.21's two created_at,
    # T11.25's created_at, T11.39's starts_at, three created_at and withdrawn_at, T11.16's
    # created_at.
    assert len(columns) == 35
    _seed(store_conn)
    for table, column in columns:
        for bad in ("2026-10-27T10:00:00", "2026-10-27T10:00:00+01:00", "27.10.2026 10:00"):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                _insert(store_conn, table, {**VALID_ROWS[table], column: bad})


def test_a_read_mark_holds_a_utc_time_only(store_conn):
    """notification_reads.read_up_to refuses a local time, another offset or a day (T9.29, D21)."""
    _seed(store_conn)
    for bad in (
        "2026-10-27T10:00:00",
        "2026-10-27T10:00:00+01:00",
        DAY,
        "2026-02-30T10:00:00+00:00",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _insert(store_conn, "notification_reads", {"user_id": "g1", "read_up_to": bad})


def test_a_version_2_file_gets_the_read_mark_table_with_its_data_kept(tmp_path):
    """Migration 3 (T9.29) adds notification_reads, empty, and keeps the rows already there."""
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path, autocommit=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema.MIGRATIONS[0])
    conn.executescript(schema.MIGRATIONS[1])
    _seed(conn)
    conn.close()
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM notification_reads").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("body_measurements", "measured_on"),
        ("nutrition_targets", "effective_from"),
        ("meal_items", "consumed_on"),
        ("workout_sessions", "performed_on"),
        ("ai_reviews", "period_start"),
        ("invite_attempts", "day"),
    ],
)
def test_day_columns_hold_iso_dates_only(store_conn, table, column):
    """A day is YYYY-MM-DD; a timestamp or another format is refused."""
    _seed(store_conn)
    for bad in (NOW, "27.10.2026", "2026-10-7"):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _insert(store_conn, table, {**VALID_ROWS[table], column: bad})


@pytest.mark.parametrize(
    ("column", "literal"),
    [("sex", profile.Sex), ("activity", profile.ActivityLevel), ("goal", profile.Goal)],
)
def test_profile_choices_match_the_profile_model(store_conn, column, literal):
    """The table accepts exactly the values src/profile.py allows."""
    _seed(store_conn)
    for value in get_args(literal):
        _insert(store_conn, "profile_entries", {**VALID_ROWS["profile_entries"], column: value})
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "profile_entries", {**VALID_ROWS["profile_entries"], column: "other"})


@pytest.mark.parametrize("table", IMMUTABLE)
def test_stored_records_are_never_changed_in_place(store_conn, table):
    """An UPDATE on a record table is refused by its trigger; only a delete and a new row work."""
    _seed(store_conn)
    _insert(store_conn, table, VALID_ROWS[table])
    column = next(c for c in _columns(store_conn, table) if c != "id")
    with pytest.raises(sqlite3.IntegrityError, match="never changed in place"):
        store_conn.execute(f"UPDATE {table} SET {column} = {column}")


def test_one_active_relationship_per_pair_and_one_open_consent_per_scope(store_conn):
    """A second active relationship, or a second open consent for a scope, is refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(
            store_conn,
            "coach_clients",
            {**VALID_ROWS["coach_clients"], "status": "active", "ended_at": None},
        )
    _insert(store_conn, "consents", {**VALID_ROWS["consents"], "revoked_at": None})
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "consents", {**VALID_ROWS["consents"], "revoked_at": None})


def test_a_relationship_with_oneself_is_refused(store_conn):
    """A coach cannot be their own client."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "coach_clients", {**VALID_ROWS["coach_clients"], "client_id": "c1"})


def test_connecting_again_keeps_the_data_and_the_version(tmp_path):
    """A second connect() runs no migration again and finds the rows of the first."""
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        _seed(conn)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 2


def test_a_file_from_a_newer_version_is_refused(tmp_path):
    """A schema version above the code's migrations raises StoreError and changes nothing."""
    path = tmp_path / "s.sqlite3"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(db.StoreError, match="newer version"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 99
    raw.close()


def test_a_failing_migration_leaves_the_file_as_it_was(tmp_path, monkeypatch):
    """A migration that fails halfway is rolled back: no table and version 0."""
    broken = (
        "CREATE TABLE a (x INTEGER) STRICT; CREATE TABLE a (x INTEGER); PRAGMA user_version = 1;"
    )
    monkeypatch.setattr(db, "MIGRATIONS", (broken,))
    path = tmp_path / "s.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 0
    assert raw.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0
    raw.close()


def test_a_transaction_rolls_back_on_error(store_conn):
    """Everything written in a transaction that raises is undone."""
    with pytest.raises(RuntimeError):
        with db.transaction(store_conn):
            _seed(store_conn)
            raise RuntimeError("stop")
    assert store_conn.execute("SELECT count(*) FROM users").fetchone()[0] == 0


def test_the_connection_is_closed_after_the_block(tmp_path):
    """connect() closes its connection, also when the block raises."""
    with pytest.raises(RuntimeError):
        with db.connect(tmp_path / "s.sqlite3") as conn:
            raise RuntimeError("stop")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


# --- Messages (T11.3, migration 8) ---------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "   "])
def test_a_message_needs_some_text(store_conn, bad):
    """The table refuses an empty or blank message, as the code does before it."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "messages", {**VALID_ROWS["messages"], "text": bad})


@pytest.mark.parametrize(("column", "missing"), [("relationship_id", 99), ("sender_id", "nobody")])
def test_a_message_refers_to_a_relationship_and_a_user(store_conn, column, missing):
    """Both references are foreign keys, so a message cannot point at nothing."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(store_conn, "messages", {**VALID_ROWS["messages"], column: missing})


def test_upgrading_a_version_7_file_adds_the_messages_table_and_keeps_the_rows(tmp_path):
    """A version 7 file gets migration 8: an empty messages table, every audit row kept."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 7)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


def test_a_migration_8_that_fails_halfway_leaves_the_version_7_file_as_it_was(tmp_path):
    """A failure after migration 8 made its table undoes it: version 7, no messages table."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 7)
    raw = sqlite3.connect(path, autocommit=True)
    # A trigger already named as migration 8's makes its CREATE TRIGGER fail after the table.
    raw.execute("CREATE TRIGGER messages_never_changed BEFORE DELETE ON users BEGIN SELECT 1; END")
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="messages_never_changed"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 7
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert "messages" not in names
    finally:
        raw.close()


# --- Meal plans (T11.7, migration 9) ------------------------------------------------------------


def test_upgrading_a_version_8_file_adds_the_meal_plan_tables_and_keeps_the_rows(tmp_path):
    """A version 8 file gets migrations 9 to 11: empty plan tables, every audit row kept."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 8)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM meal_plans").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM meal_plan_items").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


def test_a_migration_9_that_fails_halfway_leaves_the_version_8_file_as_it_was(tmp_path):
    """A failure after migration 9 made its tables and copied the audit rows undoes all."""
    path = tmp_path / "old.sqlite3"
    before = _old_file(path, 8)
    raw = sqlite3.connect(path, autocommit=True)
    # As for migrations 5 and 6: a view on audit_log makes the RENAME fail after the rest ran.
    raw.execute("CREATE VIEW audit_probe AS SELECT id FROM audit_log")
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="audit_probe"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 8
        sql = raw.execute("SELECT sql FROM sqlite_master WHERE name = 'audit_log'").fetchone()[0]
        assert "suggestions_set" in sql and "meal_plan_set" not in sql
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert not {"audit_log_v9", "meal_plans", "meal_plan_items"} & names
        assert [tuple(row) for row in raw.execute("SELECT * FROM audit_log ORDER BY id")] == before
    finally:
        raw.close()


def test_a_plan_needs_two_users_and_a_food_appears_once_per_meal(store_conn):
    """A plan for the coach themself, or a food twice in one meal slot, is refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "meal_plans", {**VALID_ROWS["meal_plans"], "client_id": "c1"})
    _insert(store_conn, "meal_plan_items", VALID_ROWS["meal_plan_items"])
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "meal_plan_items", VALID_ROWS["meal_plan_items"])
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "meal_plan_items", {**VALID_ROWS["meal_plan_items"], "meal": "brunch"})


# --- Recipes and ratings (T11.8, migration 10) ---------------------------------------------------


def test_upgrading_a_version_9_file_adds_the_recipe_tables_and_an_empty_mark(tmp_path):
    """A version 9 file gets migrations 10 to 12: empty recipe tables, its meal items unmarked."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 9)
    raw = sqlite3.connect(path, autocommit=True)
    raw.execute("PRAGMA foreign_keys = ON")
    meal = VALID_ROWS["meal_items"]
    raw.execute(
        f"INSERT INTO meal_items ({', '.join(meal)}) VALUES ({', '.join('?' for _ in meal)})",
        tuple(meal.values()),
    )
    raw.close()
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        for table in ("recipes", "recipe_versions", "recipe_ingredients", "recipe_ratings"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        marks = [row[0] for row in conn.execute("SELECT from_recipe FROM meal_items")]
        assert marks == [None]
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


def test_a_migration_10_that_fails_halfway_leaves_the_version_9_file_as_it_was(tmp_path):
    """A failure at migration 10's last statement undoes its tables and its new column."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 9)
    raw = sqlite3.connect(path, autocommit=True)
    # An index with the name migration 10 gives its last one: CREATE INDEX fails after the rest ran.
    raw.execute("CREATE INDEX meal_items_from_recipe ON meal_items (user_id)")
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="meal_items_from_recipe"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 9
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert not {"recipes", "recipe_versions", "recipe_ingredients", "recipe_ratings"} & names
        assert "from_recipe" not in {row[1] for row in raw.execute("PRAGMA table_info(meal_items)")}
    finally:
        raw.close()


def test_a_deleted_recipe_s_id_is_never_given_to_a_new_one(store_conn):
    """recipes is keyed with AUTOINCREMENT, so a marked meal never points at another recipe."""
    _seed(store_conn)  # recipe 1 with its version
    store_conn.execute("DELETE FROM recipe_versions")
    store_conn.execute("DELETE FROM recipes")
    _insert(store_conn, "recipes", VALID_ROWS["recipes"])
    assert [row[0] for row in store_conn.execute("SELECT id FROM recipes")] == [2]


@pytest.mark.parametrize("stars", [0, 6, -1])
def test_a_rating_holds_one_to_five_stars(store_conn, stars):
    """A rating outside 1 to 5 stars is refused by its CHECK."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "recipe_ratings", {**VALID_ROWS["recipe_ratings"], "stars": stars})


def test_a_food_appears_once_per_recipe_version_and_names_and_steps_hold_text(store_conn):
    """A food twice in one version, or a blank name or steps, is refused."""
    _seed(store_conn)
    _insert(store_conn, "recipe_ingredients", VALID_ROWS["recipe_ingredients"])
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "recipe_ingredients", VALID_ROWS["recipe_ingredients"])
    for column in ("name", "steps"):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _insert(store_conn, "recipe_versions", {**VALID_ROWS["recipe_versions"], column: "  "})


def test_a_meal_item_s_recipe_mark_is_a_positive_id_with_no_foreign_key(store_conn):
    """from_recipe holds a positive ID or nothing, and may name a recipe that is gone."""
    _seed(store_conn)
    _insert(store_conn, "meal_items", {**VALID_ROWS["meal_items"], "from_recipe": 999})
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "meal_items", {**VALID_ROWS["meal_items"], "from_recipe": 0})
    keys = {row["from"] for row in store_conn.execute("PRAGMA foreign_key_list(meal_items)")}
    assert "from_recipe" not in keys


def test_one_open_ai_consent_per_purpose_and_relationship(store_conn):
    """A second open consent for a purpose (and relationship) is refused; a withdrawn one is not."""
    _seed(store_conn)
    row = VALID_ROWS["ai_consents"]
    _insert(store_conn, "ai_consents", row)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "ai_consents", row)
    _insert(store_conn, "ai_consents", {**row, "withdrawn_at": NOW})
    _insert(store_conn, "ai_consents", {**row, "purpose": "media"})
    thread = {**row, "purpose": "coach_thread", "relationship_id": 1, "use": "chat"}
    _insert(store_conn, "ai_consents", thread)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "ai_consents", thread)
    # Each use of (b) has its own open row (T11.6a).
    _insert(store_conn, "ai_consents", {**thread, "use": "reply"})
    _insert(store_conn, "ai_consents", {**thread, "purpose": "client_notes", "use": None})


@pytest.mark.parametrize(
    "changes",
    [
        {"purpose": "coach_thread", "use": "chat"},  # given to one coach: needs its relationship
        {"purpose": "client_notes"},
        {"relationship_id": 1},  # not given to one coach: names none
        {"purpose": "sharing"},
        {"text_version": "0123456789AB"},
        {"text_version": "0123456789a"},
        # Consent (b) needs a use, from the list; no other purpose has one (T11.6a).
        {"purpose": "coach_thread", "relationship_id": 1},
        {"purpose": "coach_thread", "relationship_id": 1, "use": "summary"},
        {"use": "chat"},
        {"purpose": "client_notes", "relationship_id": 1, "use": "chat"},
    ],
)
def test_an_ai_consent_row_that_breaks_a_rule_is_refused(store_conn, changes):
    """A purpose outside the list, a wrong relationship link or a malformed version is refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "ai_consents", {**VALID_ROWS["ai_consents"], **changes})


@pytest.mark.parametrize(
    "update",
    [
        "UPDATE ai_consents SET text_version = 'ffffffffffff'",
        "UPDATE ai_consents SET purpose = 'media', withdrawn_at = given_at",
        "UPDATE ai_consents SET given_at = '2026-10-28T10:00:00+00:00', withdrawn_at = given_at",
        "UPDATE ai_consents SET user_id = 'c1', withdrawn_at = given_at",
        "UPDATE ai_consents SET use = 'chat', withdrawn_at = given_at",
    ],
)
def test_an_ai_consent_changes_only_when_it_is_withdrawn(store_conn, update):
    """Only setting withdrawn_at once is allowed; any other change is refused by the trigger."""
    _seed(store_conn)
    _insert(store_conn, "ai_consents", VALID_ROWS["ai_consents"])
    with pytest.raises(sqlite3.IntegrityError, match="only changes when it is withdrawn"):
        store_conn.execute(update)
    store_conn.execute("UPDATE ai_consents SET withdrawn_at = given_at")
    for again in ("withdrawn_at = NULL", "withdrawn_at = '2026-10-28T10:00:00+00:00'"):
        with pytest.raises(sqlite3.IntegrityError, match="only changes when it is withdrawn"):
            store_conn.execute(f"UPDATE ai_consents SET {again}")


# --- Art. 9 consents and drafted messages (T11.5, migration 11) ---------------------------------


def test_upgrading_a_version_10_file_adds_the_consent_and_drafted_tables_and_keeps_the_rows(
    tmp_path,
):
    """A version 10 file gets migrations 11 and 12: empty consent and drafted tables, audit kept."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 10)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM ai_consents").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM message_drafts").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


def test_a_migration_11_that_fails_halfway_leaves_the_version_10_file_as_it_was(tmp_path):
    """A failure after migration 11 made both tables undoes it: version 10, no new table."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 10)
    raw = sqlite3.connect(path, autocommit=True)
    # A trigger already named as migration 11's last one makes it fail after both tables.
    raw.execute(
        "CREATE TRIGGER message_drafts_never_changed BEFORE DELETE ON users BEGIN SELECT 1; END"
    )
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="message_drafts_never_changed"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 10
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert not {"ai_consents", "message_drafts"} & names
    finally:
        raw.close()


# --- Consent (b)'s switch per use (T11.6a, migration 12) ----------------------------------------


def test_upgrading_a_version_11_file_keeps_every_consent_row_and_gives_b_the_chat_use(tmp_path):
    """Migration 12 keeps each consent row as it was; an earlier (b) row becomes the chat use."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 11)
    raw = sqlite3.connect(path, autocommit=True)
    raw.execute("PRAGMA foreign_keys = ON")
    # Only (b) rows, so the update below meets the trigger, not the table's use check.
    rows = [
        {**VALID_ROWS["ai_consents"], "withdrawn_at": "2026-10-28T10:00:00+00:00"},
        {**VALID_ROWS["ai_consents"], "purpose": "coach_thread", "relationship_id": 1},
    ]
    for row in rows:
        _insert(raw, "ai_consents", row)
    before = [tuple(row) for row in raw.execute("SELECT * FROM ai_consents ORDER BY id")]
    raw.close()
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        columns = "id, user_id, purpose, relationship_id, text_version, given_at, withdrawn_at"
        after = [
            tuple(row) for row in conn.execute(f"SELECT {columns} FROM ai_consents ORDER BY id")
        ]
        assert after == before
        uses = [row[0] for row in conn.execute("SELECT use FROM ai_consents ORDER BY id")]
        assert uses == [None, "chat"]
        # The trigger and the one-open index are built again with the table.
        with pytest.raises(sqlite3.IntegrityError, match="only changes when it is withdrawn"):
            conn.execute("UPDATE ai_consents SET use = 'reply', withdrawn_at = given_at")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            _insert(conn, "ai_consents", {**rows[1], "use": "chat"})


def test_a_migration_12_that_fails_halfway_leaves_the_version_11_file_as_it_was(tmp_path):
    """A failure after migration 12 rebuilt the table undoes it: version 11, the old table."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 11)
    raw = sqlite3.connect(path, autocommit=True)
    _insert(raw, "ai_consents", VALID_ROWS["ai_consents"])
    # A trigger named as migration 12's last one, on another table, survives the drop and fails it.
    raw.execute("DROP TRIGGER ai_consents_only_withdrawn")
    raw.execute(
        "CREATE TRIGGER ai_consents_only_withdrawn BEFORE DELETE ON users BEGIN SELECT 1; END"
    )
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="ai_consents_only_withdrawn"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 11
        columns = [row[1] for row in raw.execute("PRAGMA table_info(ai_consents)")]
        assert "use" not in columns
        assert raw.execute("SELECT count(*) FROM ai_consents").fetchone()[0] == 1
    finally:
        raw.close()


# --- The daily dish suggestion count (T11.9, migration 13) ----------------------------------------


def test_upgrading_a_version_12_file_adds_the_empty_dish_count_table_and_keeps_the_rows(tmp_path):
    """A version 12 file gets migration 13: an empty dish count table, the audit rows kept."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 12)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM dish_suggestion_counts").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


@pytest.mark.parametrize("day", ["2026-13-01", "2026-11-25T10:00", "25.11.2026", "", None])
def test_a_dish_count_holds_a_calendar_day_only(store_conn, day):
    """The day is a real date as YYYY-MM-DD, never a time: anything else is refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(store_conn, "dish_suggestion_counts", {"user_id": "g1", "day": day})


def test_a_dish_count_refers_to_a_user(store_conn):
    """A row for a user who does not exist is refused by the foreign key."""
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(store_conn, "dish_suggestion_counts", {"user_id": "nobody", "day": "2026-11-25"})


# --- The AI reply draft flag on a message (T11.6b, migration 15) ----------------------------------


def test_an_upgraded_message_is_not_from_an_ai_draft(tmp_path):
    """A message stored before version 15 gets from_ai_draft 0; the flag is 0 or 1 only."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 14)
    raw = sqlite3.connect(path, autocommit=True)
    _insert(raw, "messages", VALID_ROWS["messages"])
    raw.close()
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT from_ai_draft FROM messages").fetchone()[0] == 0
        for bad in (2, -1, None, "yes"):
            with pytest.raises(sqlite3.IntegrityError):
                _insert(conn, "messages", {**VALID_ROWS["messages"], "from_ai_draft": bad})
        _insert(
            conn,
            "messages",
            {**VALID_ROWS["messages"], "from_ai_draft": 1, "prompt_version": "0123456789ab"},
        )


# --- A second process: write-ahead log mode and the busy timeout (T11.3, D24) ---------------------

# Writes one gymer through the store from another process: the chat socket's own connections share
# the app's process since T11.4b (D24), and another process is the harder case of the same WAL rule.
_CHILD_WRITE = """
import sys
from pathlib import Path
from src import config
from src.store import db, users
config.STORE_PATH = Path(sys.argv[1])  # the real store's path, so both processes use one key
with db.connect(Path(sys.argv[1])) as conn:
    users.create_user(conn, "gym-child", "gymer", "Child Process")
"""


def _user_ids(conn) -> list[str]:
    """Return every account's ID in the store, in order."""
    return [row["id"] for row in conn.execute("SELECT id FROM users ORDER BY id")]


def test_the_store_is_in_write_ahead_log_mode(tmp_path):
    """A new store file is in WAL mode, and stays so when it is opened again."""
    path = tmp_path / "s.sqlite3"
    for _ in range(2):
        with db.connect(path) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_an_existing_store_is_moved_to_wal_with_its_data_kept(tmp_path):
    """A file written in the old rollback-journal mode is switched on connect; nothing is lost."""
    path = tmp_path / "s.sqlite3"
    # One version back: a file built by the scripts alone at the newest version lacks the key's
    # check value, which only the migration writes, and would not open.
    audit_rows = _old_file(path, len(schema.MIGRATIONS) - 1)
    plain = sqlite3.connect(path)
    assert plain.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    plain.close()
    with db.connect(path) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


def test_a_read_in_progress_does_not_block_a_write_on_another_connection(tmp_path, monkeypatch):
    """One connection inside a read does not stop another from committing a write."""
    monkeypatch.setattr(config, "STORE_BUSY_TIMEOUT_SECONDS", 0.2)
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as reader, db.connect(path) as writer:
        reader.execute("BEGIN")
        assert _user_ids(reader) == []
        users.create_user(writer, "gym-new", "gymer", "Gym New")  # would time out without WAL
        assert _user_ids(reader) == []  # the read keeps its snapshot
        reader.execute("COMMIT")
        assert _user_ids(reader) == ["gym-new"]


def test_a_second_writer_waits_for_the_first_instead_of_failing(tmp_path):
    """Two writers take turns: the second waits within the busy timeout and then commits."""
    path = tmp_path / "s.sqlite3"
    errors: list[BaseException] = []
    started = threading.Event()

    def second_writer() -> None:
        """Write one account on a connection of the thread's own, keeping any error."""
        started.set()
        try:
            # connect() migrates in a write transaction, so the wait may start there already.
            with db.connect(path) as conn:
                users.create_user(conn, "gym-second", "gymer", "Gym Second")
        except BaseException as error:  # reported by the assert below
            errors.append(error)

    with db.connect(path) as first:
        with db.transaction(first):
            first.execute(
                "INSERT INTO users (id, role, display_name, created_at) VALUES (?, ?, ?, ?)",
                ("gym-first", "gymer", "Gym First", NOW),
            )
            thread = threading.Thread(target=second_writer)
            thread.start()
            assert started.wait(5)
            thread.join(0.5)
            assert thread.is_alive()  # waiting for the first writer's lock
        thread.join(10)
        assert errors == [] and not thread.is_alive()
        assert _user_ids(first) == ["gym-first", "gym-second"]


def test_a_second_process_writes_while_the_app_holds_the_store_open():
    """Another process writes while this one is inside a read (WAL: a commit never waits)."""
    # The real store's path (the test's own, tests/conftest.py) and the key from the environment
    # the child inherits: a temporary store's key lives only in the process that made it.
    path = config.STORE_PATH
    with db.connect(path) as conn:
        conn.execute("BEGIN")
        assert _user_ids(conn) == []
        done = subprocess.run(
            [sys.executable, "-c", _CHILD_WRITE, str(path)],
            cwd=ROOT,
            capture_output=True,
            timeout=60,
            check=False,
        )
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        conn.execute("COMMIT")
        assert _user_ids(conn) == ["gym-child"]


def _lock_old_file(path: Path) -> sqlite3.Connection:
    """Return a connection holding an exclusive lock on a rollback-journal store file."""
    _old_file(path, len(schema.MIGRATIONS))
    holder = sqlite3.connect(path, autocommit=True)
    holder.execute("BEGIN EXCLUSIVE")
    return holder


def test_a_store_that_cannot_be_switched_to_wal_is_not_opened(tmp_path, monkeypatch):
    """A file locked past the busy timeout during the switch closes the store, fail-safe."""
    monkeypatch.setattr(config, "STORE_BUSY_TIMEOUT_SECONDS", 0.1)
    path = tmp_path / "s.sqlite3"
    holder = _lock_old_file(path)
    try:
        with pytest.raises(db.StoreError) as raised:
            with db.connect(path):
                pass
    finally:
        holder.close()
    assert str(raised.value) == db._NO_WAL
    assert raised.value.__context__ is None and raised.value.__cause__ is None


def test_a_store_left_in_another_mode_is_not_opened(tmp_path, monkeypatch):
    """A switch that leaves the file in another mode (no error) closes the store too."""
    monkeypatch.setattr(db, "_WAL_ON", "PRAGMA journal_mode = DELETE")
    with pytest.raises(db.StoreError, match="several connections"):
        with db.connect(tmp_path / "s.sqlite3"):
            pass


def test_a_checkpoint_empties_the_write_ahead_log(tmp_path):
    """checkpoint() moves the log into the file and leaves the -wal file empty."""
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        users.create_user(conn, "gym-new", "gymer", "CANARY-IN-THE-LOG")
        wal = Path(f"{path}-wal")
        assert wal.stat().st_size > 0
        assert db.checkpoint(conn) is True
        assert wal.stat().st_size == 0
        assert b"CANARY-IN-THE-LOG" in path.read_bytes()


def _logged_warnings(monkeypatch) -> list[tuple]:
    """Record the store's warnings as (event, extra) instead of writing them."""
    seen: list[tuple] = []
    monkeypatch.setattr(db.logger, "warning", lambda event, extra=None: seen.append((event, extra)))
    return seen


def test_a_checkpoint_a_reader_holds_up_is_logged_and_finished_later(tmp_path, monkeypatch):
    """A delete during another connection's read leaves the log; a later checkpoint empties it."""
    seen = _logged_warnings(monkeypatch)
    path = tmp_path / "s.sqlite3"
    wal = Path(f"{path}-wal")
    with db.connect(path) as conn, db.connect(path) as reader:
        users.create_user(conn, "gym-gone", "gymer", "CANARY-DELETED-NAME")
        reader.execute("BEGIN")
        _user_ids(reader)  # holds a snapshot that still has the row
        started = time.monotonic()
        my_data.delete_user_data(conn, "gym-gone", no_threads)  # commits, then cannot finish
        # The checkpoint answers busy after its short wait instead of waiting out the busy timeout
        # while it holds the write lock, so another connection writes straight after.
        assert time.monotonic() - started < config.STORE_BUSY_TIMEOUT_SECONDS / 2
        assert seen == [("store_checkpoint", {"status": "busy"})]
        with db.connect(path) as other:
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
        assert b"CANARY-DELETED-NAME" in wal.read_bytes()  # the limit this records
        reader.execute("COMMIT")
        assert db.checkpoint(conn) is True
        assert wal.stat().st_size == 0
        assert b"CANARY-DELETED-NAME" not in path.read_bytes()
        assert _user_ids(conn) == []


def _hold_write_lock(path: Path, seconds: float) -> threading.Thread:
    """Start a thread that holds a store transaction's write lock for some seconds."""
    held = threading.Event()

    def hold() -> None:
        """Take the write lock on a connection of the thread's own, then let it go."""
        with db.connect(path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            held.set()
            time.sleep(seconds)
            conn.execute("COMMIT")

    thread = threading.Thread(target=hold)
    thread.start()
    assert held.wait(10)
    return thread


def test_a_checkpoint_waits_out_a_short_store_call(tmp_path, monkeypatch):
    """Another connection's store call shorter than the wait does not stop the checkpoint."""
    seen = _logged_warnings(monkeypatch)
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        users.create_user(conn, "gym-new", "gymer", "Gym New")
        thread = _hold_write_lock(path, config.STORE_CHECKPOINT_WAIT_SECONDS / 5)
        assert db.checkpoint(conn) is True
        thread.join(10)
        assert seen == []


def test_a_checkpoint_gives_up_soon_on_a_long_store_call(tmp_path, monkeypatch):
    """A store call longer than the wait makes it answer busy after the short wait, not 5 s."""
    seen = _logged_warnings(monkeypatch)
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        users.create_user(conn, "gym-new", "gymer", "Gym New")
        thread = _hold_write_lock(path, config.STORE_CHECKPOINT_WAIT_SECONDS * 6)
        started = time.monotonic()
        assert db.checkpoint(conn) is False
        assert time.monotonic() - started < config.STORE_CHECKPOINT_WAIT_SECONDS * 4
        thread.join(10)
        assert seen == [("store_checkpoint", {"status": "busy"})]
        assert db.checkpoint(conn) is True  # once the call ended


def test_a_checkpoint_never_creates_a_store_file(tmp_path, monkeypatch):
    """A file gone from its path while open is reported as an error, never opened again."""
    seen = _logged_warnings(monkeypatch)
    opened: list[object] = []
    with db.connect(tmp_path / "s.sqlite3") as conn:
        monkeypatch.setattr(db.Path, "is_file", lambda self: False)
        monkeypatch.setattr(db.sqlite3, "connect", opened.append)
        assert db.checkpoint(conn) is False
    assert opened == []
    assert seen == [("store_checkpoint", {"status": "error"})]


def test_a_checkpoint_that_fails_is_logged_and_does_not_raise(tmp_path, monkeypatch):
    """An error in the checkpoint after a committed delete is logged by status, never raised."""
    seen = _logged_warnings(monkeypatch)
    monkeypatch.setattr(db, "_CHECKPOINT", "SELECT * FROM no_such_table")
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        users.create_user(conn, "gym-gone", "gymer", "Gym Gone")
        my_data.delete_user_data(conn, "gym-gone", no_threads)
        assert _user_ids(conn) == []  # the delete stands
    assert seen == [("store_checkpoint", {"status": "error"})]


def test_every_connection_truncates_the_log_at_its_reset(tmp_path):
    """journal_size_limit is 0, so a reset log is cut to its new pages, not left at its old size."""
    with db.connect(tmp_path / "s.sqlite3") as conn:
        assert conn.execute("PRAGMA journal_size_limit").fetchone()[0] == 0


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions; Windows uses profile ACLs")
def test_the_log_and_shared_memory_files_are_owner_only_too(tmp_path):
    """SQLite gives -wal and -shm the store file's 0600 while a connection has them open."""
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        users.create_user(conn, "gym-new", "gymer", "Gym New")
        for suffix in ("-wal", "-shm"):
            assert stat.S_IMODE(Path(f"{path}{suffix}").stat().st_mode) == 0o600, suffix


# --- values: what the store functions check before writing ----------------------------------------


def test_utc_text_converts_to_utc_and_refuses_a_naive_time():
    """An aware time is written in UTC with +00:00; a naive one is refused."""
    berlin_summer = timezone(timedelta(hours=2))
    assert values.utc_text(datetime(2026, 7, 1, 12, 0, tzinfo=berlin_summer)) == (
        "2026-07-01T10:00:00+00:00"
    )
    assert values.utc_text().endswith("+00:00")
    with pytest.raises(values.StoreValueError):
        values.utc_text(datetime(2026, 7, 1, 12, 0))


def test_date_text_takes_a_date_only():
    """A date is written as ISO text; a datetime or text is refused."""
    assert values.date_text(date(2026, 1, 5), "day") == "2026-01-05"
    for bad in (datetime(2026, 1, 5, tzinfo=UTC), "2026-01-05"):
        with pytest.raises(values.StoreValueError):
            values.date_text(bad, "day")


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), -float("inf"), -0.1, True, "1", None, 10**400]
)
def test_number_refuses_what_is_not_a_finite_non_negative_number(bad):
    """NaN, infinities, negatives, booleans, text and huge integers are refused, value unnamed."""
    with pytest.raises(values.StoreValueError) as caught:
        values.number(bad, "grams")
    assert str(caught.value).startswith("grams ")
    assert repr(bad) not in str(caught.value)


def test_number_with_positive_refuses_zero():
    """Zero passes as a quantity and fails where the value must be above zero."""
    assert values.number(0, "kcal") == 0.0
    with pytest.raises(values.StoreValueError, match="above zero"):
        values.number(0, "grams", positive=True)


@pytest.mark.parametrize("bad", ["", "   ", 5, None, "x" * (config.STORE_TEXT_MAX_CHARS + 1)])
def test_text_refuses_empty_long_or_non_text(bad):
    """Empty, blank, too long or non-text values are refused."""
    with pytest.raises(values.StoreValueError):
        values.text(bad, "text")


@pytest.mark.parametrize("bad", ["", 5, None, "x" * (config.STORE_ID_MAX_CHARS + 1)])
def test_user_id_refuses_empty_long_or_non_text(bad):
    """A user ID is non-empty text within the limit."""
    with pytest.raises(values.StoreValueError):
        values.user_id(bad)


def test_the_error_message_names_the_field_and_a_fixed_problem():
    """str() joins the field and the problem; the arguments are the same two texts."""
    error = values.StoreValueError("weight_kg", "must be above zero")
    assert str(error) == "weight_kg must be above zero"
    assert error.args == ("weight_kg", "must be above zero")


def test_a_transaction_inside_another_is_refused(store_conn):
    """Nesting raises StoreError with a fixed message, and the outer transaction rolls back."""
    with pytest.raises(db.StoreError, match="inside another"):
        with db.transaction(store_conn):
            _seed(store_conn)
            with db.transaction(store_conn):
                pass
    assert not store_conn.in_transaction
    assert store_conn.execute("SELECT count(*) FROM users").fetchone()[0] == 0


def test_an_error_after_sqlite_rolled_back_keeps_the_real_error(store_conn):
    """When the block already ended the transaction, the block's own error is what is raised."""
    with pytest.raises(RuntimeError, match="the real error"):
        with db.transaction(store_conn):
            store_conn.execute("ROLLBACK")  # as SQLite does on a full disk or an I/O error
            raise RuntimeError("the real error")
    assert not store_conn.in_transaction


def test_a_failed_commit_leaves_no_open_transaction(tmp_path, monkeypatch):
    """If COMMIT fails (here: a reader holds the file), the transaction is rolled back."""
    # In WAL mode a reader never stops a commit, so this file stays in rollback-journal mode,
    # where it does: transaction() must handle a failed COMMIT whatever the cause.
    monkeypatch.setattr(db, "_use_wal", lambda conn: None)
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        _seed(conn)
        reader = sqlite3.connect(path, timeout=0)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM users").fetchall()  # holds a SHARED lock
        conn.execute("PRAGMA busy_timeout = 0")
        with pytest.raises(sqlite3.OperationalError):
            with db.transaction(conn):
                conn.execute("DELETE FROM preferences")
                conn.execute("DELETE FROM audit_log")
                conn.execute(
                    "INSERT INTO users (id, role, display_name, created_at) VALUES (?, ?, ?, ?)",
                    ("g9", "gymer", "G9", NOW),
                )
        reader.close()
        assert not conn.in_transaction
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 2


@pytest.mark.parametrize(
    ("table", "column", "bad"),
    [
        ("body_measurements", "measured_on", "2026-02-30"),
        ("body_measurements", "measured_on", "2026-13-45"),
        ("body_measurements", "recorded_at", "2026-99-99T+00:00"),
        ("body_measurements", "recorded_at", "2026-10-27T25:00:00+00:00"),
        ("body_measurements", "recorded_at", "2026-02-30T10:00:00+00:00"),
    ],
)
def test_a_day_or_time_that_does_not_exist_is_refused(store_conn, table, column, bad):
    """The shape is not enough: the day and the time must parse."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, table, {**VALID_ROWS[table], column: bad})


def test_a_decided_review_is_never_changed(store_conn):
    """The pending review can be decided; once decided, any UPDATE is refused."""
    _seed(store_conn)
    decide = "UPDATE ai_reviews SET status = 'REJECTED', reviewed_by = 'c1', reviewed_at = ?"
    store_conn.execute(decide, (NOW,))
    with pytest.raises(sqlite3.IntegrityError, match="never changed"):
        store_conn.execute("UPDATE ai_reviews SET status = 'PENDING_REVIEW' WHERE id = 1")


def test_a_version_1_file_gets_its_reviews_filed_under_nutrition(tmp_path):
    """Migration 2 (T9.16) gives an older review the nutrition scope and no thread, data kept."""
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path, autocommit=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema.MIGRATIONS[0])
    _seed(conn)
    conn.close()
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        rows = conn.execute("SELECT review_id, scope FROM ai_review_scopes")
        scopes = [tuple(row) for row in rows]
        assert scopes == [(1, "nutrition")]
        assert conn.execute("SELECT thread_id FROM ai_reviews").fetchone()[0] is None


@pytest.mark.parametrize("bad", ["", "lunch"])
def test_a_review_scope_must_be_a_known_scope(store_conn, bad):
    """ai_review_scopes refuses an empty or unknown scope."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "ai_review_scopes", {"review_id": 1, "scope": bad})


def test_an_empty_thread_id_is_refused(store_conn):
    """A review's thread_id is NULL or a non-empty text."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "ai_reviews", {**VALID_ROWS["ai_reviews"], "thread_id": ""})


# --- Migration 4 (T9.25): the questions table and audit_log rebuilt with review_answered ----------


def _audit_table_sql(text: str) -> str:
    """Return audit_log's CREATE TABLE statement with its action list taken out, normalised."""
    # ALTER TABLE ... RENAME writes the new name quoted.
    text = text.replace('CREATE TABLE "audit_log"', "CREATE TABLE audit_log")
    start = text.index("CREATE TABLE audit_log")
    end = text.find(") STRICT", start)
    statement = text[start : len(text) if end < 0 else end + len(") STRICT")]
    statement = re.sub(r"action IN \([^)]*\)", "action IN (...)", statement)
    return " ".join(statement.split())


def _check_actions(conn) -> tuple[str, ...]:
    """Return the actions audit_log's CHECK lists, in order."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'audit_log'").fetchone()[0]
    found = re.search(r"action IN \(([^)]*)\)", sql)
    return tuple(re.findall(r"'([a-z_]+)'", found.group(1)))


def _old_file(path: Path, migrations: int):
    """Write a store file at an older version with two audit rows; return the rows."""
    conn = sqlite3.connect(path, autocommit=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    for script in schema.MIGRATIONS[:migrations]:
        conn.executescript(script)
    _seed(conn)
    _insert(conn, "audit_log", VALID_ROWS["audit_log"])
    _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "review_rejected"})
    rows = [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]
    conn.close()
    return rows


def test_the_rebuilt_audit_table_is_v1_s_apart_from_the_action_list(store_conn):
    """STRICT, both foreign keys and the created_at check stay; only the action list grows."""
    built = store_conn.execute("SELECT sql FROM sqlite_master WHERE name = 'audit_log'").fetchone()
    assert _audit_table_sql(built[0]) == _audit_table_sql(schema._V1)
    assert _check_actions(store_conn) == (*get_args(access.Action),)
    keys = {row["from"] for row in store_conn.execute("PRAGMA foreign_key_list(audit_log)")}
    assert keys == {"actor_id", "subject_id"}


def test_the_audit_check_and_access_action_list_the_same_actions(store_conn):
    """A new action is added in both places, or neither."""
    assert set(_check_actions(store_conn)) == set(get_args(access.Action))
    assert {
        "review_answered",
        "target_set",
        "suggestions_set",
        "meal_plan_set",
        "food_request_answered",
    } <= set(get_args(access.Action))


@pytest.mark.parametrize("migrations", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15])
def test_upgrading_an_older_file_keeps_every_audit_row_index_and_trigger(tmp_path, migrations):
    """An older file with audit rows reaches the latest version, its rows, IDs and guards kept."""
    path = tmp_path / "old.sqlite3"
    before = _old_file(path, migrations)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        after = [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]
        assert after == before
        indexes = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE tbl_name = 'audit_log'")
        }
        assert {"audit_log_actor", "audit_log_subject", "audit_log_never_changed"} <= indexes
        with pytest.raises(sqlite3.IntegrityError, match="never changed in place"):
            conn.execute("UPDATE audit_log SET resource_type = 'x'")
        _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "review_answered"})
        _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "target_set"})
        _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "suggestions_set"})
        _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "meal_plan_set"})
        _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "food_request_answered"})
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "deleted"})
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert "review_questions" in {
            row["name"] for row in conn.execute("SELECT name FROM sqlite_master")
        }


def test_a_question_kind_must_be_question_or_answer(store_conn):
    """review_questions refuses another kind and an empty text."""
    _seed(store_conn)
    for bad in ({"kind": "note"}, {"text": ""}):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _insert(store_conn, "review_questions", {**VALID_ROWS["review_questions"], **bad})


def test_a_question_refers_to_a_review_and_a_user(store_conn):
    """A question under a missing review, or by a missing user, is refused by its foreign keys."""
    _seed(store_conn)
    for bad in ({"review_id": 99}, {"author_id": "nobody"}):
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            _insert(store_conn, "review_questions", {**VALID_ROWS["review_questions"], **bad})


def test_a_migration_4_that_fails_halfway_leaves_the_version_3_file_as_it_was(tmp_path):
    """A clash part-way through migration 4 rolls all of it back: version 3, audit rows kept."""
    path = tmp_path / "old.sqlite3"
    before = _old_file(path, 3)
    raw = sqlite3.connect(path, autocommit=True)
    # A table with the name migration 4 builds audit_log under makes its CREATE fail after
    # review_questions and its trigger were made in the same transaction.
    raw.execute("CREATE TABLE audit_log_v4 (x INTEGER) STRICT")
    raw.close()
    with pytest.raises(sqlite3.OperationalError):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 3
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert "review_questions" not in names and "audit_log_never_changed" in names
        assert [tuple(row) for row in raw.execute("SELECT * FROM audit_log ORDER BY id")] == before
    finally:
        raw.close()


def test_a_migration_5_that_fails_halfway_leaves_the_version_4_file_as_it_was(tmp_path):
    """A failure after migration 5 (T9.17) copied the rows and dropped the old table undoes all."""
    path = tmp_path / "old.sqlite3"
    before = _old_file(path, 4)
    raw = sqlite3.connect(path, autocommit=True)
    # A view on audit_log lets the new table, the copy and the DROP run, then makes the RENAME
    # fail, as SQLite checks every view while renaming and this one names a table now gone.
    raw.execute("CREATE VIEW audit_probe AS SELECT id FROM audit_log")
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="audit_probe"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 4
        sql = raw.execute("SELECT sql FROM sqlite_master WHERE name = 'audit_log'").fetchone()[0]
        assert "review_answered" in sql and "target_set" not in sql
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert "audit_log_v5" not in names
        assert {"audit_log_actor", "audit_log_subject", "audit_log_never_changed"} <= names
        assert [tuple(row) for row in raw.execute("SELECT * FROM audit_log ORDER BY id")] == before
    finally:
        raw.close()


def test_a_migration_6_that_fails_halfway_leaves_the_version_5_file_as_it_was(tmp_path):
    """A failure after migration 6 (T9.34) made its tables and copied the audit rows undoes all."""
    path = tmp_path / "old.sqlite3"
    before = _old_file(path, 5)
    raw = sqlite3.connect(path, autocommit=True)
    # As for migration 5: a view on audit_log makes the RENAME fail after everything else ran.
    raw.execute("CREATE VIEW audit_probe AS SELECT id FROM audit_log")
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="audit_probe"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 5
        sql = raw.execute("SELECT sql FROM sqlite_master WHERE name = 'audit_log'").fetchone()[0]
        assert "target_set" in sql and "suggestions_set" not in sql
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert not {"audit_log_v6", "food_suggestion_lists", "food_suggestion_items"} & names
        assert "from_suggestion" not in {
            row[1] for row in raw.execute("PRAGMA table_info(meal_items)")
        }
        assert [tuple(row) for row in raw.execute("SELECT * FROM audit_log ORDER BY id")] == before
    finally:
        raw.close()


def test_an_upgraded_meal_item_is_not_from_a_suggestion(tmp_path):
    """A meal item stored before version 6 gets from_suggestion 0; the flag is 0 or 1 only."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 5)
    raw = sqlite3.connect(path, autocommit=True)
    _insert(raw, "meal_items", VALID_ROWS["meal_items"])
    raw.close()
    with db.connect(path) as conn:
        assert conn.execute("SELECT from_suggestion FROM meal_items").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _insert(conn, "meal_items", {**VALID_ROWS["meal_items"], "from_suggestion": 2})


def test_a_suggestion_list_needs_two_users_and_an_item_appears_once_per_meal(store_conn):
    """A list for the coach themself, or a food twice in one meal slot, is refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(
            store_conn,
            "food_suggestion_lists",
            {**VALID_ROWS["food_suggestion_lists"], "client_id": "c1"},
        )
    _insert(store_conn, "food_suggestion_items", VALID_ROWS["food_suggestion_items"])
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "food_suggestion_items", VALID_ROWS["food_suggestion_items"])
    _insert(
        store_conn,
        "food_suggestion_items",
        {**VALID_ROWS["food_suggestion_items"], "meal": "snack"},
    )
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(
            store_conn,
            "food_suggestion_items",
            {**VALID_ROWS["food_suggestion_items"], "meal": "brunch"},
        )


# --- Migration 7 (T10.4): the prompt version of a stored review -----------------------------------


@pytest.mark.parametrize("migrations", [1, 2, 3, 4, 5, 6])
def test_upgrading_keeps_every_review_and_marks_its_prompt_version_unknown(tmp_path, migrations):
    """A review written before version 7 keeps every value and gets the version 'unknown'."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, migrations)
    raw = sqlite3.connect(path)
    raw.row_factory = sqlite3.Row
    before = [dict(row) for row in raw.execute("SELECT * FROM ai_reviews ORDER BY id")]
    raw.close()
    assert len(before) == 1
    with db.connect(path) as conn:
        rows = conn.execute("SELECT * FROM ai_reviews ORDER BY id")
        after = [opened(conn, "ai_reviews", row) for row in rows]
        assert [row["prompt_version"] for row in after] == [config.PROMPT_VERSION_UNKNOWN]
        # Columns an earlier migration added (thread_id, migration 2) are left to their own tests.
        assert [{name: row[name] for name in before[0]} for row in after] == before
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_migration_7_s_check_has_the_configured_version_length():
    """The CHECK fixes the length at 12; a new length in config needs a new migration."""
    assert "length(prompt_version) = 12" in schema._V7
    assert config.PROMPT_VERSION_LENGTH == 12


def test_a_new_review_must_name_its_prompt_version(store_conn):
    """'unknown' (or no value, its default) is for older rows only; a new row is refused."""
    _seed(store_conn)
    row = {**VALID_ROWS["ai_reviews"], "period_start": "2026-10-12"}
    without = {name: value for name, value in row.items() if name != "prompt_version"}
    for bad in (without, {**row, "prompt_version": config.PROMPT_VERSION_UNKNOWN}):
        with pytest.raises(sqlite3.IntegrityError, match="names its prompt version"):
            _insert(store_conn, "ai_reviews", bad)


@pytest.mark.parametrize(
    "bad", ["", "protein", "0123456789AB", "0123456789abc", "0123456789a", "0123456789ag"]
)
def test_a_prompt_version_is_twelve_lowercase_hex_characters(store_conn, bad):
    """Any other text under prompt_version is refused by its CHECK."""
    _seed(store_conn)
    row = {**VALID_ROWS["ai_reviews"], "period_start": "2026-10-12", "prompt_version": bad}
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "ai_reviews", row)


def test_a_migration_7_that_fails_halfway_leaves_the_version_6_file_as_it_was(tmp_path):
    """A failure after migration 7 added the column undoes it: version 6, the review kept."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 6)
    raw = sqlite3.connect(path, autocommit=True)
    # A trigger already named as migration 7's makes its CREATE TRIGGER fail after the ALTER TABLE.
    raw.execute(
        "CREATE TRIGGER ai_reviews_prompt_version_known BEFORE DELETE ON users BEGIN SELECT 1; END"
    )
    before = raw.execute("SELECT * FROM ai_reviews ORDER BY id").fetchall()
    raw.close()
    with pytest.raises(sqlite3.OperationalError, match="ai_reviews_prompt_version_known"):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 6
        columns = {row[1] for row in raw.execute("PRAGMA table_info(ai_reviews)")}
        assert "prompt_version" not in columns
        assert raw.execute("SELECT * FROM ai_reviews ORDER BY id").fetchall() == before
    finally:
        raw.close()


# --- The coach's video link and its click count (T11.11, migration 14) ---------------------------


def test_upgrading_a_version_13_file_adds_the_link_column_and_an_empty_click_table(tmp_path):
    """A version 13 file gets migration 14: no link on the old versions, no clicks, audit kept."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 13)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT video_url FROM recipe_versions").fetchall()[0][0] is None
        assert conn.execute("SELECT count(*) FROM recipe_video_clicks").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


@pytest.mark.parametrize("link", ["http://youtube.com/x", "youtube.com/x", ""])
def test_a_stored_video_link_is_https_by_the_table_s_own_check(store_conn, link):
    """The table refuses a link that is not https, a backstop to the store's own check."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(store_conn, "recipe_versions", {**VALID_ROWS["recipe_versions"], "video_url": link})


def test_a_click_refers_to_a_recipe(store_conn):
    """A click for a recipe that does not exist is refused by the foreign key."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(store_conn, "recipe_video_clicks", {"recipe_id": 999})


# --- A food the table lacks: requests and the coach's answers (T11.21, migration 16) -------------


def test_upgrading_a_version_15_file_names_the_consent_in_open_shares_and_keeps_the_rows(tmp_path):
    """open_shares gains the consent's ID with the same rows; the request tables start empty."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 15)
    raw = sqlite3.connect(path, autocommit=True)
    _insert(raw, "consents", {**VALID_ROWS["consents"], "scope": "nutrition", "revoked_at": None})
    before = raw.execute("SELECT coach_id, client_id, scope FROM open_shares").fetchall()
    raw.close()
    assert before == [("c1", "g1", "nutrition")]
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        after = conn.execute("SELECT coach_id, client_id, scope, consent_id FROM open_shares")
        assert [tuple(row) for row in after.fetchall()] == [("c1", "g1", "nutrition", 1)]
        for table in ("food_requests", "food_request_answers"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_a_migration_16_that_fails_halfway_leaves_the_version_15_file_as_it_was(tmp_path):
    """A clash part-way through migration 16 rolls all of it back: version 15, the old view kept."""
    path = tmp_path / "old.sqlite3"
    before = _old_file(path, 15)
    raw = sqlite3.connect(path, autocommit=True)
    # The name migration 16 builds audit_log under, so its CREATE fails after the view was dropped
    # and made again and the request tables were made, in the same transaction.
    raw.execute("CREATE TABLE audit_log_v16 (x INTEGER) STRICT")
    raw.close()
    with pytest.raises(sqlite3.OperationalError):
        with db.connect(path):
            pass
    raw = sqlite3.connect(path)
    try:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 15
        names = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert "food_requests" not in names and "open_shares" in names
        columns = [row[1] for row in raw.execute("PRAGMA table_info(open_shares)")]
        assert columns == ["coach_id", "client_id", "scope"]
        assert [tuple(r) for r in raw.execute("SELECT * FROM audit_log ORDER BY id")] == before
    finally:
        raw.close()


@pytest.mark.parametrize("bad", [{"name": ""}, {"note": ""}, {"client_id": "c1"}])
def test_a_food_request_holds_a_name_and_two_users(store_conn, bad):
    """A request needs a name, an empty note is NULL, and its coach and client differ."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "food_requests", {**VALID_ROWS["food_requests"], **bad})


@pytest.mark.parametrize(
    "bad",
    [
        {"recipe_id": None, "reason": None},
        {"recipe_id": 1, "reason": "unclear"},
        {"recipe_id": None, "reason": "too hard"},
        {"recipe_id": 0},
    ],
)
def test_an_answer_is_a_recipe_or_a_reason_from_the_list(store_conn, bad):
    """An answer links one recipe or names one reason from the fixed list, never both or none."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "food_request_answers", {**VALID_ROWS["food_request_answers"], **bad})


def test_a_request_has_one_answer_and_its_recipe_has_no_foreign_key(store_conn):
    """A second answer to a request is refused; a recipe ID that is gone is kept (no reference)."""
    _seed(store_conn)
    gone = {**VALID_ROWS["food_request_answers"], "recipe_id": 99}
    _insert(store_conn, "food_request_answers", gone)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        _insert(store_conn, "food_request_answers", VALID_ROWS["food_request_answers"])


def test_the_reasons_in_the_check_are_config_s(store_conn):
    """The CHECK lists exactly config.FOOD_REQUEST_REASONS: every reason the page offers fits."""
    sql = store_conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'food_request_answers'"
    ).fetchone()[0]
    listed = re.search(r"reason IN \(([^)]*)\)", sql).group(1)
    assert tuple(re.findall(r"'([a-z_]+)'", listed)) == config.FOOD_REQUEST_REASONS


# --- A comment beside a recipe's stars (T11.25, migration 17) -----------------------------------


def test_upgrading_a_version_16_file_adds_an_empty_comment_table(tmp_path):
    """The comment table starts empty, and a comment is never changed in place."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 16)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM recipe_comments").fetchone()[0] == 0
        # _old_file() seeded the users and the recipe the comment refers to.
        _insert(conn, "recipe_comments", VALID_ROWS["recipe_comments"])
        with pytest.raises(sqlite3.IntegrityError, match="never changed"):
            conn.execute("UPDATE recipe_comments SET text = 'other'")


@pytest.mark.parametrize(
    ("column", "value"), [("recipe_id", 999), ("version_id", 999), ("client_id", "nobody")]
)
def test_a_comment_refers_to_a_recipe_its_version_and_a_user(store_conn, column, value):
    """A comment naming a recipe, a version or a user that does not exist is refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(store_conn, "recipe_comments", {**VALID_ROWS["recipe_comments"], column: value})


@pytest.mark.parametrize("text", ["", "   "])
def test_a_blank_comment_is_refused_by_the_table_too(store_conn, text):
    """The CHECK refuses an empty or blank text, whatever the code above it does."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "recipe_comments", {**VALID_ROWS["recipe_comments"], "text": text})


# --- The booking calendar (T11.39, migration 18) -------------------------------------------------


def test_upgrading_a_version_17_file_adds_the_empty_booking_tables(tmp_path):
    """The three tables start empty; a slot changes only when withdrawn, and only once."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 17)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        for table in ("booking_slots", "bookings", "booking_events"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        _insert(conn, "booking_slots", VALID_ROWS["booking_slots"])
        with pytest.raises(sqlite3.IntegrityError, match="only changes when it is withdrawn"):
            conn.execute("UPDATE booking_slots SET minutes = 60")
        conn.execute("UPDATE booking_slots SET withdrawn_at = ?", (NOW,))
        with pytest.raises(sqlite3.IntegrityError, match="only changes when it is withdrawn"):
            conn.execute("UPDATE booking_slots SET withdrawn_at = ?", (NOW,))


@pytest.mark.parametrize(
    ("table", "column", "value"),
    [
        ("booking_slots", "minutes", 20),
        ("booking_slots", "starts_at", "2026-10-27 10:00"),
        ("booking_events", "kind", "moved"),
        ("bookings", "client_id", "c1"),
    ],
)
def test_a_booking_row_out_of_range_is_refused(store_conn, table, column, value):
    """A length off the list, a time not in UTC, an unknown event and a self-booking are refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(store_conn, table, {**VALID_ROWS[table], column: value})


def test_the_slot_lengths_in_the_check_are_config_s(store_conn):
    """The CHECK lists exactly config.BOOKING_SLOT_MINUTES: every length the page offers fits."""
    sql = store_conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'booking_slots'"
    ).fetchone()[0]
    listed = re.search(r"minutes IN \(([^)]*)\)", sql).group(1)
    assert tuple(int(n) for n in re.findall(r"[0-9]+", listed)) == config.BOOKING_SLOT_MINUTES


# --- The coach's notes about a client (T11.16, migration 19) -------------------------------------


def test_upgrading_a_version_18_file_adds_an_empty_notes_table_and_the_note_set_action(tmp_path):
    """The notes table starts empty, never changes in place, and the audit CHECK allows note_set."""
    path = tmp_path / "old.sqlite3"
    kept = _old_file(path, 18)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        assert conn.execute("SELECT count(*) FROM client_notes").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == kept
        _insert(conn, "client_notes", VALID_ROWS["client_notes"])
        _insert(conn, "audit_log", {**VALID_ROWS["audit_log"], "action": "note_set"})
        with pytest.raises(sqlite3.IntegrityError, match="never changed"):
            conn.execute("UPDATE client_notes SET text = 'other'")


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("kind", "injury"),
        ("text", "   "),
        ("created_at", "2026-10-26"),
        ("client_id", "c1"),
        ("replaces", 999),
        ("relationship_id", 999),
        ("coach_id", "nobody"),
    ],
)
def test_a_note_with_a_bad_value_or_a_missing_reference_is_refused(store_conn, column, value):
    """The kind list, a blank text, the time, the two sides and every reference are checked."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(store_conn, "client_notes", {**VALID_ROWS["client_notes"], column: value})


def test_the_notes_kind_list_is_the_configured_one(store_conn):
    """The kind CHECK lists config.NOTE_KINDS in order; the text's length is checked in code."""
    sql = store_conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'client_notes'"
    ).fetchone()[0]
    listed = re.search(r"kind IN \(([^)]*)\)", sql).group(1)
    assert tuple(re.findall(r"'([a-z_]+)'", listed)) == config.NOTE_KINDS
    # A sealed note is longer than its text (T11.77): notes.add_client_note() checks the length.
    assert "length(text) <=" not in sql


# --- A list saved from an AI draft (T11.15, migration 20) -----------------------------------------


def test_upgrading_a_version_19_file_keeps_every_list_unflagged(tmp_path):
    """The new column starts at 0 for the lists already stored; no row is lost."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 19)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        rows = conn.execute("SELECT from_ai_draft FROM food_suggestion_lists").fetchall()
        assert rows and [row[0] for row in rows] == [0] * len(rows)


@pytest.mark.parametrize("bad", [2, -1])
def test_the_ai_flag_of_a_list_is_zero_or_one(store_conn, bad):
    """Anything but 0 or 1 is refused by the column's check."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(
            store_conn,
            "food_suggestion_lists",
            {**VALID_ROWS["food_suggestion_lists"], "from_ai_draft": bad},
        )


# --- Migration 21 (T11.63): the prompt version of every AI draft a coach approved ---------------

AI_VERSION = "0123456789ab"
OLD_NOTE = {
    name: value for name, value in VALID_ROWS["client_notes"].items() if name != "prompt_version"
}


def test_upgrading_marks_older_ai_rows_unknown_and_leaves_the_others_without_a_version(tmp_path):
    """A version-20 file's AI rows get 'unknown', its other rows none, and every value stays."""
    path = tmp_path / "old.sqlite3"
    _old_file(path, 20)
    raw = sqlite3.connect(path, autocommit=True)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON")
    _insert(raw, "messages", VALID_ROWS["messages"])
    _insert(raw, "messages", {**VALID_ROWS["messages"], "sender_id": "c1", "from_ai_draft": 1})
    _insert(raw, "food_suggestion_lists", VALID_ROWS["food_suggestion_lists"])
    _insert(
        raw, "food_suggestion_lists", {**VALID_ROWS["food_suggestion_lists"], "from_ai_draft": 1}
    )
    _insert(raw, "client_notes", OLD_NOTE)
    before = {
        table: [dict(row) for row in raw.execute(f"SELECT * FROM {table} ORDER BY id")]  # noqa: S608
        for table in ("messages", "food_suggestion_lists", "client_notes")
    }
    raw.close()
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS) == 23
        for table, rows in before.items():
            found = conn.execute(f"SELECT * FROM {table} ORDER BY id")  # noqa: S608
            after = [opened(conn, table, row) for row in found]
            assert [{name: row[name] for name in rows[0]} for row in after] == rows
            # A note is always AI-drafted; a message or a list only when it says so.
            assert [row["prompt_version"] for row in after] == [
                config.PROMPT_VERSION_UNKNOWN
                if table == "client_notes" or row["from_ai_draft"] == 1
                else None
                for row in after
            ]
            assert config.PROMPT_VERSION_UNKNOWN in [row["prompt_version"] for row in after]
        # The never-changed triggers are back after the one marking statement.
        for table in ("messages", "food_suggestion_lists", "client_notes"):
            with pytest.raises(sqlite3.IntegrityError, match="never changed in place"):
                conn.execute(f"UPDATE {table} SET created_at = created_at")  # noqa: S608
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("table", ["messages", "food_suggestion_lists"])
def test_a_new_ai_row_names_its_prompt_version_and_no_other_row_does(store_conn, table):
    """An AI row without a version (or 'unknown') is refused, and so is a version on another row."""
    _seed(store_conn)
    row = {**VALID_ROWS[table], **({"sender_id": "c1"} if table == "messages" else {})}
    for bad in (
        {**row, "from_ai_draft": 1},
        {**row, "from_ai_draft": 1, "prompt_version": config.PROMPT_VERSION_UNKNOWN},
        {**row, "from_ai_draft": 0, "prompt_version": AI_VERSION},
    ):
        with pytest.raises(sqlite3.IntegrityError, match="names its prompt version"):
            _insert(store_conn, table, bad)
    _insert(store_conn, table, {**row, "from_ai_draft": 1, "prompt_version": AI_VERSION})
    _insert(store_conn, table, row)


def test_a_new_note_must_name_its_prompt_version(store_conn):
    """'unknown' (or no value, its default) is for notes from before migration 21 only."""
    _seed(store_conn)
    for bad in (OLD_NOTE, {**OLD_NOTE, "prompt_version": config.PROMPT_VERSION_UNKNOWN}):
        with pytest.raises(sqlite3.IntegrityError, match="names its prompt version"):
            _insert(store_conn, "client_notes", bad)


@pytest.mark.parametrize("table", ["messages", "food_suggestion_lists", "client_notes"])
@pytest.mark.parametrize("bad", ["", "0123456789AB", "0123456789abc", "0123456789ag"])
def test_a_stored_prompt_version_is_twelve_lowercase_hex_characters(store_conn, table, bad):
    """The CHECK refuses any other value, as ai_reviews' does (migration 7)."""
    _seed(store_conn)
    row = {**VALID_ROWS[table], "prompt_version": bad}
    if table != "client_notes":
        row = {**row, "from_ai_draft": 1, **({"sender_id": "c1"} if table == "messages" else {})}
    with pytest.raises(sqlite3.IntegrityError):
        _insert(store_conn, table, row)


# --- The rate limit's rows and the app's spend (T11.68, migration 22) -----------------------------


def test_upgrading_a_version_21_file_adds_the_three_empty_tables_and_keeps_the_rows(tmp_path):
    """A version 21 file gets migration 22: the request and spend tables, empty; rows kept."""
    path = tmp_path / "old.sqlite3"
    audit_rows = _old_file(path, 21)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS)
        for table in ("request_days", "request_minutes", "app_spend"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        assert [tuple(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")] == (
            audit_rows
        )


@pytest.mark.parametrize("table", ["request_days", "request_minutes"])
def test_the_request_tables_keep_no_rowid(store_conn, table):
    """Both are WITHOUT ROWID, so the file orders their rows by key, never by when they came."""
    sql = store_conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()
    assert sql[0].rstrip().endswith("WITHOUT ROWID")
    with pytest.raises(sqlite3.OperationalError, match="rowid"):
        store_conn.execute(f"SELECT rowid FROM {table}")


@pytest.mark.parametrize(
    "minute", ["2026-10-27T10:00:00", "2026-10-27 10:00", "2026-10-27T24:00", "2026-13-01T10:00"]
)
def test_a_request_minute_is_a_real_minute_without_seconds(store_conn, minute):
    """The minute is YYYY-MM-DDTHH:MM and a real one; seconds, a space or a bad hour are refused."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        _insert(store_conn, "request_minutes", {**VALID_ROWS["request_minutes"], "minute": minute})


@pytest.mark.parametrize("day", ["2026-13-01", "2026-10-27T10:00", "", None])
@pytest.mark.parametrize("table", ["request_days", "app_spend"])
def test_a_request_day_and_a_spend_day_are_calendar_days(store_conn, table, day):
    """The day is a real date as YYYY-MM-DD, never a time."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(store_conn, table, {**VALID_ROWS[table], "day": day})


@pytest.mark.parametrize("table", ["request_days", "request_minutes"])
def test_a_request_row_refers_to_a_user_and_is_counted_once(store_conn, table):
    """A row of no user is refused by the foreign key, a second row with the same n by the key."""
    _seed(store_conn)
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _insert(store_conn, table, {**VALID_ROWS[table], "user_id": "nobody"})
    _insert(store_conn, table, VALID_ROWS[table])
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE|PRIMARY KEY"):
        _insert(store_conn, table, VALID_ROWS[table])


def test_the_spend_table_holds_no_user(store_conn):
    """app_spend's columns are the day, the tokens and the cost: nothing names a user or a model."""
    columns = {row[1] for row in store_conn.execute("PRAGMA table_info(app_spend)")}
    assert columns == {"id", "day", "tokens", "cost_micro_usd"}
