"""The coach's notes about a client, kept with the client's consent (e) (T11.16).

A note is a short fact the client said (a food they like or dislike, a schedule, equipment, the
context of a goal), drafted by the coach's AI and stored only after the coach approved it. It is
the client's data, written and read by the coach under the store's rules, never sent to a model
without the client's consent (e) and never put in the vector store.

Every function that touches another user's notes first checks, inside its own transaction, that the
acting coach is the coach of the client's newest relationship, that the relationship is still
active (read as a value, `ended_at`, never as a sharing filter, which only the `open_shares` view
writes) and that the client's open consent (e) for this relationship names the text's version the
caller passes now; every other case (a former coach, a coach of another client, no consent, a
withdrawn one, an older text) is the same `NotFound`, with no row and no audit row. A save writes an
audit row with no values (`note_set`); the coach's read, which the AI's read shares, writes one
(`read`), as every coach read does.

Records are never changed in place: a changed note is a new row that replaces the earlier one, and
only the newest of a chain is read. The client reads every note about them and deletes any of them
(the whole chain, so no earlier wording stays), which discards the coach's pending reviews drafted
with notes too. Withdrawing (e) and the end of the relationship delete the notes of that
relationship in the same transaction (`delete_for_relationship()`, called by
`ai_consents.withdraw_notes()` and `users.end_relationship()`), which then checkpoint the
write-ahead log so the deleted rows' copies leave the `-wal` file.
"""

import sqlite3

from src import config
from src.store import ai_consents, crypto, values
from src.store.access import NotFound, audit, role_of
from src.store.db import StoreError, checkpoint, transaction

PURPOSE = "client_notes"
RESOURCE = "client_notes"

# The coach's newest relationship with a client, the one a note may be written or read for.
_NEWEST_PAIR = """
SELECT id, ended_at FROM coach_clients WHERE coach_id = ? AND client_id = ? ORDER BY id DESC LIMIT 1
"""
# The notes of a relationship that no later note replaces, oldest first.
_HEADS = """
SELECT id, kind, text, created_at FROM client_notes
WHERE relationship_id = ?
    AND id NOT IN (SELECT replaces FROM client_notes WHERE replaces IS NOT NULL)
ORDER BY id
"""
_HEAD = """
SELECT id FROM client_notes
WHERE id = ? AND relationship_id = ? AND coach_id = ?
    AND id NOT IN (SELECT replaces FROM client_notes WHERE replaces IS NOT NULL)
"""
_ADD = """
INSERT INTO client_notes (
    relationship_id, coach_id, client_id, kind, text, replaces, created_at, prompt_version
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""
_OWN_HEADS = """
SELECT id, coach_id, kind, text, created_at FROM client_notes
WHERE client_id = ? AND id NOT IN (SELECT replaces FROM client_notes WHERE replaces IS NOT NULL)
ORDER BY id
"""
# A note's chain: the note and every earlier version it replaced, deleted together.
_DELETE_CHAIN = """
DELETE FROM client_notes WHERE id IN (
    WITH RECURSIVE chain (id) AS (
        SELECT id FROM client_notes WHERE id = ? AND client_id = ?
        UNION
        SELECT note.replaces FROM client_notes AS note JOIN chain ON note.id = chain.id
        WHERE note.replaces IS NOT NULL
    )
    SELECT id FROM chain
)
"""
_OWNED = "SELECT coach_id FROM client_notes WHERE id = ? AND client_id = ?"
# A note that is still current in a relationship: not deleted and replaced by no later one.
_CURRENT = """
SELECT 1 FROM client_notes
WHERE id = ? AND relationship_id = ?
    AND id NOT IN (SELECT replaces FROM client_notes WHERE replaces IS NOT NULL)
"""
_DELETE_OF_RELATIONSHIP = "DELETE FROM client_notes WHERE relationship_id = ?"


def _relationship(
    conn: sqlite3.Connection, coach_id: object, client_id: object, version: object
) -> int:
    """Return the relationship the coach may use notes of, inside the caller's transaction."""
    # NotFound for a malformed ID, a coach who is not the client's, an ended relationship, or no
    # consent (e) under this text's version, so the answer never says which check failed.
    try:
        values.user_id(coach_id)
        values.user_id(client_id)
        values.prompt_version(version, "text_version")
    except values.StoreValueError:
        raise NotFound from None
    if role_of(conn, coach_id) != "coach" or role_of(conn, client_id) != "gymer":
        raise NotFound
    relationship = conn.execute(_NEWEST_PAIR, (coach_id, client_id)).fetchone()
    if relationship is None or relationship["ended_at"] is not None:
        raise NotFound
    row = ai_consents._open_row(conn, client_id, PURPOSE, relationship["id"], None)
    if row is None or row["text_version"] != version:
        raise NotFound
    return relationship["id"]


def is_open(conn: sqlite3.Connection, coach_id: object, client_id: object, version: object) -> bool:
    """Return whether the coach may keep, read and use notes of the client now."""
    try:
        with transaction(conn):
            _relationship(conn, coach_id, client_id, version)
    except NotFound:
        return False
    return True


def is_open_in(
    conn: sqlite3.Connection, coach_id: object, client_id: object, version: object
) -> bool:
    """Return whether notes may be used now, inside the caller's transaction."""
    # For a store write that must see it in its own transaction (a review decided after (e) was
    # withdrawn), as messages.ai_use_is_on() does for consent (b).
    if not conn.in_transaction:
        raise StoreError("is_open_in() runs inside the caller's transaction.")
    try:
        _relationship(conn, coach_id, client_id, version)
    except NotFound:
        return False
    return True


def are_current_in(
    conn: sqlite3.Connection,
    coach_id: object,
    client_id: object,
    version: object,
    note_ids: object,
) -> bool:
    """Return whether notes may be used and each given note is current, in a transaction."""
    # For a review draft given notes (reviews.save_review()): a note the gymer deleted, or one
    # the coach replaced, during the model call refuses the save, as a withdrawal of (e) does.
    # No note at all is refused too, as a draft marked with notes was given some.
    if not conn.in_transaction:
        raise StoreError("are_current_in() runs inside the caller's transaction.")
    if not isinstance(note_ids, list | tuple) or not note_ids:
        return False
    if not all(values.is_row_id(note_id) for note_id in note_ids):
        return False
    try:
        relationship_id = _relationship(conn, coach_id, client_id, version)
    except NotFound:
        return False
    return all(
        conn.execute(_CURRENT, (note_id, relationship_id)).fetchone() is not None
        for note_id in note_ids
    )


def add_client_note(
    conn: sqlite3.Connection,
    coach_id: str,
    client_id: str,
    kind: str,
    text: str,
    version: str,
    *,
    prompt_version: str,
    replaces: int | None = None,
) -> int:
    """Save a note the coach approved about a client; return its ID, else NotFound."""
    # The kind and text are checked before the transaction, so a bad value writes nothing. The
    # relationship and consent check, the insert and the audit row are one transaction. A note
    # that replaces another must replace the coach's newest note of this relationship.
    # Every note is drafted by AI, so it names the version of the prompt that drafted it (T11.63).
    checked_kind = values.choice(kind, "kind", config.NOTE_KINDS)
    values.prompt_version(prompt_version)
    checked_text = values.text(text, "text", config.MAX_NOTE_CHARS).strip()
    if replaces is not None and not values.is_row_id(replaces):
        raise values.StoreValueError("replaces", "is not a note")
    with transaction(conn):
        relationship_id = _relationship(conn, coach_id, client_id, version)
        if replaces is not None:
            if conn.execute(_HEAD, (replaces, relationship_id, coach_id)).fetchone() is None:
                raise NotFound
        note_id = conn.execute(
            _ADD,
            (
                relationship_id,
                coach_id,
                client_id,
                checked_kind,
                crypto.seal(conn, checked_text, crypto.NOTE_TEXT),
                replaces,
                values.utc_text(),
                prompt_version,
            ),
        ).lastrowid
        audit(conn, coach_id, "note_set", RESOURCE, subject_id=client_id, resource_id=note_id)
        return note_id


def list_client_notes(
    conn: sqlite3.Connection, coach_id: str, client_id: str, version: str
) -> list[dict]:
    """Return the coach's current notes about a client, oldest first, and audit the read."""
    # The coach's page and the AI's read share this one read, so both are audited (T11.16).
    with transaction(conn):
        relationship_id = _relationship(conn, coach_id, client_id, version)
        rows = conn.execute(_HEADS, (relationship_id,)).fetchall()
        audit(conn, coach_id, "read", RESOURCE, subject_id=client_id)
    return [crypto.opened(conn, row, crypto.NOTE_TEXT) for row in rows]


def list_own_notes(conn: sqlite3.Connection, client_id: str) -> list[dict]:
    """Return every current note about the gymer, oldest first; NotFound for anyone else."""
    try:
        client_id = values.user_id(client_id)
    except values.StoreValueError:
        raise NotFound from None
    with transaction(conn):
        if role_of(conn, client_id) != "gymer":
            raise NotFound
        rows = conn.execute(_OWN_HEADS, (client_id,)).fetchall()
    return [crypto.opened(conn, row, crypto.NOTE_TEXT) for row in rows]


def delete_own_note(conn: sqlite3.Connection, client_id: str, note_id: int) -> list[str]:
    """Delete one note about the gymer and its earlier wordings; return review threads to delete."""
    # The coach's pending reviews of the gymer drafted with notes go in the same transaction, as
    # at a withdrawal of (e): any of them may word the deleted note. The caller deletes their run
    # threads (src/agent/review_threads.py).
    from src.store import reviews

    if not values.is_row_id(note_id):
        raise NotFound
    try:
        client_id = values.user_id(client_id)
    except values.StoreValueError:
        raise NotFound from None
    with transaction(conn):
        if role_of(conn, client_id) != "gymer":
            raise NotFound
        owned = conn.execute(_OWNED, (note_id, client_id)).fetchone()
        if owned is None:
            raise NotFound
        conn.execute(_DELETE_CHAIN, (note_id, client_id))
        threads = reviews.discard_noted_pending(conn, owned["coach_id"], client_id)
    checkpoint(conn)
    return threads


def delete_for_relationship(conn: sqlite3.Connection, relationship_id: int) -> int:
    """Delete every note of a relationship inside the caller's transaction; return the count."""
    # Called by ai_consents.withdraw_notes() and users.end_relationship(); the caller
    # checkpoints after its commit.
    if not conn.in_transaction:
        raise StoreError("delete_for_relationship() runs inside the caller's transaction.")
    return conn.execute(_DELETE_OF_RELATIONSHIP, (relationship_id,)).rowcount
