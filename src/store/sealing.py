"""Sealing the rows an older store wrote in plain text, once, as it moves to schema 22 (T11.77).

`db.migrate()` calls `seal_plain_rows()` right after migration 23, in the same transaction, so a
store is either all plain (before) or all sealed (after), never half of each: any error rolls the
migration back with it. Records are never changed in place, and each table's trigger refuses an
update; this step is the one exception, as it changes how a value is kept, not what it says. It
drops the triggers that would refuse it, seals each value, and creates them again as they were
(tests/test_store_sealing.py compares the schema with a fresh store's). Every query is a constant.
"""

import sqlite3

from src.store import crypto
from src.store.errors import StoreError

# The triggers that refuse an update on a sealed table, dropped for the step and made again after.
_DROP_TRIGGERS = """
DROP TRIGGER messages_never_changed;
DROP TRIGGER client_notes_never_changed;
DROP TRIGGER review_questions_never_changed;
DROP TRIGGER food_requests_never_changed;
DROP TRIGGER recipe_comments_never_changed;
DROP TRIGGER preferences_never_changed;
DROP TRIGGER ai_reviews_decided_once;
"""
_CREATE_TRIGGERS = """
CREATE TRIGGER messages_never_changed BEFORE UPDATE ON messages
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER client_notes_never_changed BEFORE UPDATE ON client_notes
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER review_questions_never_changed BEFORE UPDATE ON review_questions
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER food_requests_never_changed BEFORE UPDATE ON food_requests
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER recipe_comments_never_changed BEFORE UPDATE ON recipe_comments
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER preferences_never_changed BEFORE UPDATE ON preferences
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER ai_reviews_decided_once BEFORE UPDATE ON ai_reviews
WHEN OLD.status <> 'PENDING_REVIEW'
BEGIN SELECT RAISE(ABORT, 'a decided review is never changed'); END;
"""

_MESSAGES = "SELECT id, text FROM messages"
_SEAL_MESSAGE = "UPDATE messages SET text = ? WHERE id = ?"
_NOTES = "SELECT id, text FROM client_notes"
_SEAL_NOTE = "UPDATE client_notes SET text = ? WHERE id = ?"
_QUESTIONS = "SELECT id, text FROM review_questions"
_SEAL_QUESTION = "UPDATE review_questions SET text = ? WHERE id = ?"
_REQUEST_NAMES = "SELECT id, name FROM food_requests"
_SEAL_REQUEST_NAME = "UPDATE food_requests SET name = ? WHERE id = ?"
_REQUEST_NOTES = "SELECT id, note FROM food_requests WHERE note IS NOT NULL"
_SEAL_REQUEST_NOTE = "UPDATE food_requests SET note = ? WHERE id = ?"
_COMMENTS = "SELECT id, text FROM recipe_comments"
_SEAL_COMMENT = "UPDATE recipe_comments SET text = ? WHERE id = ?"
_PREFERENCES = "SELECT id, text FROM preferences"
_SEAL_PREFERENCE = "UPDATE preferences SET text = ? WHERE id = ?"
_DRAFTS = "SELECT id, draft FROM ai_reviews"
_SEAL_DRAFT = "UPDATE ai_reviews SET draft = ? WHERE id = ?"
_FINALS = "SELECT id, final FROM ai_reviews WHERE final IS NOT NULL"
_SEAL_FINAL = "UPDATE ai_reviews SET final = ? WHERE id = ?"


def _sealed(
    conn: sqlite3.Connection, rows: sqlite3.Cursor, column: crypto.Column
) -> list[tuple[str, int]]:
    """Return (sealed value, row ID) for each (row ID, plain value) row read."""
    return [(crypto.seal(conn, value, column), row_id) for row_id, value in rows.fetchall()]


def seal_plain_rows(conn: sqlite3.Connection) -> None:
    """Seal every value of the free-text columns, inside the caller's migration transaction."""
    # tests/test_store_sealing.py checks that every column of crypto.SEALED is sealed here.
    if not conn.in_transaction:
        raise StoreError("seal_plain_rows() runs inside the migration's transaction.")
    conn.executescript(_DROP_TRIGGERS)
    conn.executemany(_SEAL_MESSAGE, _sealed(conn, conn.execute(_MESSAGES), crypto.MESSAGE_TEXT))
    conn.executemany(_SEAL_NOTE, _sealed(conn, conn.execute(_NOTES), crypto.NOTE_TEXT))
    questions = _sealed(conn, conn.execute(_QUESTIONS), crypto.QUESTION_TEXT)
    conn.executemany(_SEAL_QUESTION, questions)
    names = _sealed(conn, conn.execute(_REQUEST_NAMES), crypto.FOOD_REQUEST_NAME)
    conn.executemany(_SEAL_REQUEST_NAME, names)
    notes = _sealed(conn, conn.execute(_REQUEST_NOTES), crypto.FOOD_REQUEST_NOTE)
    conn.executemany(_SEAL_REQUEST_NOTE, notes)
    conn.executemany(_SEAL_COMMENT, _sealed(conn, conn.execute(_COMMENTS), crypto.COMMENT_TEXT))
    preferences = _sealed(conn, conn.execute(_PREFERENCES), crypto.PREFERENCE_TEXT)
    conn.executemany(_SEAL_PREFERENCE, preferences)
    conn.executemany(_SEAL_DRAFT, _sealed(conn, conn.execute(_DRAFTS), crypto.REVIEW_DRAFT))
    conn.executemany(_SEAL_FINAL, _sealed(conn, conn.execute(_FINALS), crypto.REVIEW_FINAL))
    conn.executescript(_CREATE_TRIGGERS)
