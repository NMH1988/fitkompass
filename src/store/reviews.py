"""Weekly reviews in the store: saved as PENDING_REVIEW, then approved, edited or rejected (T9.6).

T9.16's workflow (`src/agent/review.py`) drafts a review and calls these functions; the checks on
its content (schema, citations, calorie floor, no diagnosis, the training rules) are in
`src/weekly_review.py`. Here: a review is saved and decided only by the client's coach, while the
relationship is active and the client shares every scope the review's metrics used (nutrition
always; body or training when the weight trend or the training week is in it, T9.16), so revoking
any of them hides a review and blocks a pending one (AC-22); every decision stores the reviewer and
the time and writes an audit row with no values (AC-29). While a review of a client and week is
pending or approved, the coach cannot save another one for that week; a rejected one may be run
again (T9.16). A gymer reads only the approved reviews about them, never the model's draft; a coach
reads the reviews they wrote, only about clients who still share every scope each one used, as for
a read of that data (AC-22).
"""

import json
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Literal

from src import config
from src.store import crypto, messages, notes, values
from src.store.access import SCOPES, NotFound, audit, authorise_read, authorised_read, role_of
from src.store.db import StoreError, checkpoint, transaction

Decision = Literal["approve", "edit", "reject"]
# A review text's statements drawn from the client's own messages, and the IDs of the messages
# they cite (T11.14; src/weekly_review.py writes them).
REPORTS_KEY = "client_reported"
MESSAGE_IDS_KEY = "messages"
# Set on a draft whose model call was given the coach's notes about the client (T11.16): such a
# draft may word what a note holds, so it goes with consent (e) and cannot be rejected into a row.
NOTES_KEY = "notes_used"
# The status and audit action each decision leads to.
_OUTCOMES: dict[str, tuple[str, str]] = {
    "approve": ("APPROVED", "review_approved"),
    "edit": ("APPROVED", "review_edited"),
    "reject": ("REJECTED", "review_rejected"),
}


class ReviewExists(ValueError):
    """Raised when the coach already has a pending or approved review of that client's week."""

    def __init__(self) -> None:
        """Give the one fixed message (the coach may read their own review, so it is no secret)."""
        super().__init__("a review of this week is pending or approved")


_INSERT_REVIEW = """
INSERT INTO ai_reviews (
    client_id, coach_id, period_start, metrics, data_quality, draft,
    status, edited_by_coach, model_version, prompt_version, created_at, thread_id
) VALUES (?, ?, ?, ?, ?, ?, 'PENDING_REVIEW', 0, ?, ?, ?, ?)
"""
_INSERT_REF = "INSERT INTO ai_evidence_refs (review_id, source_id, chunk_id) VALUES (?, ?, ?)"
_INSERT_SCOPE = "INSERT INTO ai_review_scopes (review_id, scope) VALUES (?, ?)"
_OPEN_FOR_WEEK = """
SELECT 1 FROM ai_reviews
WHERE coach_id = ? AND client_id = ? AND period_start = ?
  AND status IN ('PENDING_REVIEW', 'APPROVED')
"""
# The scopes a coach may use for a client right now (the sharing rule is the open_shares view).
_SHARED_SCOPES = "SELECT scope FROM open_shares WHERE coach_id = ? AND client_id = ?"
_REVIEW = "SELECT client_id, coach_id, status, draft FROM ai_reviews WHERE id = ?"
_STATUS = "SELECT status FROM ai_reviews WHERE id = ? AND coach_id = ?"
_PENDING_OF_THREAD = """
SELECT id FROM ai_reviews WHERE coach_id = ? AND thread_id = ? AND status = 'PENDING_REVIEW'
"""
_DISCARD_REFS = "DELETE FROM ai_evidence_refs WHERE review_id = ?"
_DISCARD_SCOPES = "DELETE FROM ai_review_scopes WHERE review_id = ?"
_DISCARD = "DELETE FROM ai_reviews WHERE id = ? AND status = 'PENDING_REVIEW'"
_USED_SCOPES = "SELECT scope FROM ai_review_scopes WHERE review_id = ?"
# A pending row as save_review() wrote it, to save it again without its client_reported statements
# (T11.14), and its evidence in the order it was saved.
_PENDING_ROW = """
SELECT client_id, coach_id, period_start, metrics, data_quality, model_version, prompt_version,
    created_at, thread_id
FROM ai_reviews WHERE id = ? AND status = 'PENDING_REVIEW'
"""
_REFS_OF = "SELECT source_id, chunk_id FROM ai_evidence_refs WHERE review_id = ? ORDER BY id"
_OWN_APPROVED = "SELECT client_id, final FROM ai_reviews WHERE id = ? AND status = 'APPROVED'"
_DELETE_QUESTIONS_OF = "DELETE FROM review_questions WHERE review_id = ?"
_DELETE_APPROVED = "DELETE FROM ai_reviews WHERE id = ? AND status = 'APPROVED'"
_PENDING_OF_PAIR = """
SELECT id, draft, thread_id FROM ai_reviews
WHERE coach_id = ? AND client_id = ? AND status = 'PENDING_REVIEW' ORDER BY id
"""
_DECIDE = """
UPDATE ai_reviews
SET status = ?, final = ?, edited_by_coach = ?, reviewed_by = ?, reviewed_at = ?
WHERE id = ? AND status = 'PENDING_REVIEW'
"""
# The columns every list returns; evidence_refs and scopes as JSON arrays built by SQLite. A gymer
# never gets the model's draft (an edited review's draft holds text the coach replaced, AC-29) or
# the workflow's thread.
_APPROVED_ABOUT = """
SELECT review.id, review.client_id, review.coach_id, review.period_start, review.metrics,
    review.data_quality, NULL AS draft, review.final, review.status, review.edited_by_coach,
    review.model_version, review.created_at, review.reviewed_by, review.reviewed_at,
    NULL AS thread_id,
    (SELECT json_group_array(json_object('source_id', ref.source_id, 'chunk_id', ref.chunk_id))
     FROM ai_evidence_refs AS ref WHERE ref.review_id = review.id) AS evidence_refs,
    (SELECT json_group_array(used.scope)
     FROM ai_review_scopes AS used WHERE used.review_id = review.id) AS scopes
FROM ai_reviews AS review
WHERE review.client_id = ? AND review.status = 'APPROVED'
ORDER BY review.period_start, review.id
"""
# A coach's reviews of one client, read after access.authorise_read() allowed nutrition: only those
# whose every scope the client still shares (T9.16).
_WRITTEN_ABOUT = """
SELECT review.id, review.client_id, review.coach_id, review.period_start, review.metrics,
    review.data_quality, review.draft, review.final, review.status, review.edited_by_coach,
    review.model_version, review.created_at, review.reviewed_by, review.reviewed_at,
    review.thread_id,
    (SELECT json_group_array(json_object('source_id', ref.source_id, 'chunk_id', ref.chunk_id))
     FROM ai_evidence_refs AS ref WHERE ref.review_id = review.id) AS evidence_refs,
    (SELECT json_group_array(used.scope)
     FROM ai_review_scopes AS used WHERE used.review_id = review.id) AS scopes
FROM ai_reviews AS review
WHERE review.coach_id = ? AND review.client_id = ?
    AND NOT EXISTS (
        SELECT 1 FROM ai_review_scopes AS used
        WHERE used.review_id = review.id AND NOT EXISTS (
            SELECT 1 FROM open_shares AS share
            WHERE share.coach_id = review.coach_id AND share.client_id = review.client_id
              AND share.scope = used.scope
        )
    )
ORDER BY review.period_start, review.id
"""
# A coach's reviews of every client who still shares nutrition and every scope the review used:
# the same rule as access.authorise_read(), so an ended relationship or a revoked scope hides the
# review (AC-22).
_WRITTEN_FOR_SHARED = """
SELECT review.id, review.client_id, review.coach_id, review.period_start, review.metrics,
    review.data_quality, review.draft, review.final, review.status, review.edited_by_coach,
    review.model_version, review.created_at, review.reviewed_by, review.reviewed_at,
    review.thread_id,
    (SELECT json_group_array(json_object('source_id', ref.source_id, 'chunk_id', ref.chunk_id))
     FROM ai_evidence_refs AS ref WHERE ref.review_id = review.id) AS evidence_refs,
    (SELECT json_group_array(used.scope)
     FROM ai_review_scopes AS used WHERE used.review_id = review.id) AS scopes
FROM ai_reviews AS review
WHERE review.coach_id = ? AND EXISTS (
    SELECT 1 FROM open_shares AS share
    WHERE share.coach_id = review.coach_id AND share.client_id = review.client_id
      AND share.scope = 'nutrition'
)
    AND NOT EXISTS (
        SELECT 1 FROM ai_review_scopes AS used
        WHERE used.review_id = review.id AND NOT EXISTS (
            SELECT 1 FROM open_shares AS share
            WHERE share.coach_id = review.coach_id AND share.client_id = review.client_id
              AND share.scope = used.scope
        )
    )
ORDER BY review.period_start, review.id
"""
_JSON_FIELDS = ("metrics", "data_quality", "draft", "final", "evidence_refs", "scopes")


def _json_text(value: object, field: str) -> str:
    """Return a mapping as JSON text within the size limit, or raise StoreValueError."""
    if not isinstance(value, Mapping):
        raise values.StoreValueError(field, "must be a mapping")
    try:
        # allow_nan=False: NaN and infinities are not JSON and SQLite's json_valid() refuses them.
        text = json.dumps(value, allow_nan=False, ensure_ascii=False, sort_keys=True)
    except TypeError, ValueError:
        text = None
    # Raised outside the `except`, so the error from json (which can quote a value) is not kept.
    if text is None:
        raise values.StoreValueError(field, "must hold JSON values only")
    if not values.is_utf8(text):
        raise values.StoreValueError(field, "must be text the store can encode")
    if len(text) > config.STORE_JSON_MAX_CHARS:
        raise values.StoreValueError(field, "is too long")
    return text


def _ordered_scopes(scopes: object) -> tuple[str, ...]:
    """Return the scopes in SCOPES order, each once; nutrition must be one of them."""
    if isinstance(scopes, str) or not isinstance(scopes, Sequence | frozenset | set):
        raise values.StoreValueError("scopes", "must be a list of scopes")
    for scope in scopes:
        values.choice(scope, "scopes", SCOPES)
    if "nutrition" not in scopes:
        raise values.StoreValueError("scopes", "must include nutrition")
    return tuple(scope for scope in SCOPES if scope in scopes)


def _sealed_draft(conn: sqlite3.Connection, draft: Mapping) -> str:
    """Return a draft as JSON text within the size limit, sealed for the store (T11.77)."""
    return crypto.seal(conn, _json_text(draft, "draft"), crypto.REVIEW_DRAFT)


def _loaded(conn: sqlite3.Connection, stored: object, column: crypto.Column) -> dict:
    """Return a stored review text (draft or final) opened and decoded."""
    return json.loads(crypto.open_value(conn, stored, column))


def _decoded(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    """Return a review row as a dict with its JSON fields decoded, its scopes in SCOPES order."""
    review = crypto.opened(conn, row, crypto.REVIEW_DRAFT, crypto.REVIEW_FINAL)
    for field in _JSON_FIELDS:
        if review[field] is not None:
            review[field] = json.loads(review[field])
    review["scopes"] = [scope for scope in SCOPES if scope in (review["scopes"] or ())]
    review["edited_by_coach"] = bool(review["edited_by_coach"])
    return review


def _check_no_open_review(
    conn: sqlite3.Connection, coach_id: str, client_id: str, period_start: str
) -> None:
    """Raise ReviewExists while the coach's review of that client's week is pending or approved."""
    if conn.execute(_OPEN_FOR_WEEK, (coach_id, client_id, period_start)).fetchone() is not None:
        raise ReviewExists


def prepare_review(
    conn: sqlite3.Connection, coach_id: str, client_id: str, period_start: date
) -> tuple[str, ...]:
    """Return the scopes a new review of the client's week may use; NotFound or ReviewExists."""
    # The workflow's first step (authorise): a coach with nutrition access and no open review of
    # that week gets the scopes the client shares now, in SCOPES order. Nothing is read from the
    # client's records, so nothing is audited.
    week = values.date_text(period_start, "period_start")
    with transaction(conn):
        if not authorise_read(conn, coach_id, client_id, "nutrition"):
            raise NotFound  # a user reviewing themselves
        _check_no_open_review(conn, coach_id, client_id, week)
        shared = {row["scope"] for row in conn.execute(_SHARED_SCOPES, (coach_id, client_id))}
    return tuple(scope for scope in SCOPES if scope in shared)


def save_review(
    conn: sqlite3.Connection,
    coach_id: str,
    client_id: str,
    *,
    period_start: date,
    metrics: Mapping,
    data_quality: Mapping,
    draft: Mapping,
    model_version: str,
    prompt_version: str,
    evidence_refs: Sequence[tuple[str, str]] = (),
    scopes: Sequence[str] = ("nutrition",),
    thread_id: str | None = None,
    notes_version: str | None = None,
    note_ids: Sequence[int] = (),
) -> int:
    """Save a drafted review as PENDING_REVIEW with its evidence and scopes; return its ID."""
    # prompt_version: the version of the review prompt that drafted it (T10.4), beside the model.
    # A draft given notes (T11.16) is saved only while consent (e) is open under notes_version
    # and each note it was given (note_ids) is still current, checked in the insert's
    # transaction: a withdrawal or a note's delete during the model call found no pending review
    # to discard, so the save must not store one after it.
    used = _ordered_scopes(scopes)
    week = values.date_text(period_start, "period_start")
    row = (
        week,
        _json_text(metrics, "metrics"),
        _json_text(data_quality, "data_quality"),
        _sealed_draft(conn, draft),
        values.text(model_version, "model_version"),
        values.prompt_version(prompt_version),
        values.utc_text(),
        None if thread_id is None else values.text(thread_id, "thread_id"),
    )
    refs = [
        (values.text(source_id, "source_id"), values.text(chunk_id, "chunk_id"))
        for source_id, chunk_id in evidence_refs
    ]
    with transaction(conn):
        # Only a coach's allowed read of the client, for every scope used, passes; a user reviewing
        # themselves does not (authorise_read returns False for them).
        for scope in used:
            if not authorise_read(conn, coach_id, client_id, scope):
                raise NotFound
        if holds_notes(draft) and not notes.are_current_in(
            conn, coach_id, client_id, notes_version, list(note_ids)
        ):
            raise NotFound
        _check_no_open_review(conn, coach_id, client_id, week)
        review_id = conn.execute(_INSERT_REVIEW, (client_id, coach_id, *row)).lastrowid
        for ref in refs:
            conn.execute(_INSERT_REF, (review_id, *ref))
        for scope in used:
            conn.execute(_INSERT_SCOPE, (review_id, scope))
    return review_id


def holds_reports(text: object) -> bool:
    """Return True if a review text holds a statement drawn from the client's messages (T11.14)."""
    found = text.get(REPORTS_KEY) if isinstance(text, Mapping) else None
    return isinstance(found, list | tuple) and len(found) > 0


def holds_notes(text: object) -> bool:
    """Return True if a review text was drafted with the coach's notes about the client (T11.16)."""
    return isinstance(text, Mapping) and text.get(NOTES_KEY) is True


def _without_reports(text: Mapping) -> dict:
    """Return a review text with no client_reported statement and no ID of a message it cited."""
    found = {key: value for key, value in text.items() if key != MESSAGE_IDS_KEY}
    found[REPORTS_KEY] = []
    return found


def _save_again(conn: sqlite3.Connection, review_id: int, draft: Mapping) -> int:
    """Delete a pending row and save it again with this draft, its evidence and scopes kept."""
    # Inside the caller's transaction. The row is deleted rather than changed, so the earlier
    # draft's text leaves the table (and, after db.checkpoint(), the write-ahead log); the new row
    # keeps every other column, its creation time and its run's thread included.
    row = conn.execute(_PENDING_ROW, (review_id,)).fetchone()
    refs = [tuple(ref) for ref in conn.execute(_REFS_OF, (review_id,)).fetchall()]
    scopes = [used["scope"] for used in conn.execute(_USED_SCOPES, (review_id,)).fetchall()]
    conn.execute(_DISCARD_REFS, (review_id,))
    conn.execute(_DISCARD_SCOPES, (review_id,))
    conn.execute(_DISCARD, (review_id,))
    new_id = conn.execute(
        _INSERT_REVIEW,
        (
            row["client_id"],
            row["coach_id"],
            row["period_start"],
            row["metrics"],
            row["data_quality"],
            _sealed_draft(conn, draft),
            row["model_version"],
            row["prompt_version"],
            row["created_at"],
            row["thread_id"],
        ),
    ).lastrowid
    for ref in refs:
        conn.execute(_INSERT_REF, (new_id, *ref))
    for scope in scopes:
        conn.execute(_INSERT_SCOPE, (new_id, scope))
    return new_id


def _discard_if_notes_closed(
    conn: sqlite3.Connection, coach_id: str, review_id: int, notes_version: str | None
) -> bool:
    """Delete the coach's pending review drafted with notes when (e) no longer holds; say if so."""
    with transaction(conn):
        review = conn.execute(_REVIEW, (review_id,)).fetchone()
        if review is None or review["coach_id"] != coach_id or review["status"] != "PENDING_REVIEW":
            return False
        if not holds_notes(_loaded(conn, review["draft"], crypto.REVIEW_DRAFT)):
            return False
        if notes.is_open_in(conn, coach_id, review["client_id"], notes_version):
            return False
        conn.execute(_DISCARD_REFS, (review_id,))
        conn.execute(_DISCARD_SCOPES, (review_id,))
        conn.execute(_DISCARD, (review_id,))
    return True


def decide_review(
    conn: sqlite3.Connection,
    coach_id: str,
    review_id: int,
    decision: Decision,
    final: Mapping | None = None,
    *,
    review_use_version: str | None = None,
    notes_version: str | None = None,
) -> int:
    """Approve, edit or reject a pending review, with an audit row; return the decided row's ID."""
    # review_use_version: the current version of consent (b)'s review use (T11.14). Statements
    # drawn from the client's messages are kept only in the review the client reads, and only while
    # the relationship is active and that use is on under this version, checked in this
    # transaction: an approval keeps the draft's, an edit keeps those the coach left in the final.
    # The model's draft column keeps them only on such an approval (it is then the final itself);
    # on a rejection, an edit, or with the use off, the pending row is deleted and saved again
    # without them (its ID returned; with no AUTOINCREMENT SQLite may give the same one again,
    # which nothing depends on, as a pending review has no audit row or question), and with the
    # use off the coach's edit loses them too. No version (a caller that cannot tell) counts as the
    # use off.
    # notes_version: the current version of consent (e) (T11.16). A draft written with the coach's
    # notes is decided only while (e) is open under it: otherwise the pending row is deleted first
    # and NotFound raised (the caller then finds it gone and deletes its run thread); an edit keeps
    # the mark, and a rejection deletes the row, as the model's draft cannot be stripped of what a
    # note gave it. No version counts as (e) closed.
    values.choice(decision, "decision", tuple(_OUTCOMES))
    if (decision == "edit") != (final is not None):
        raise values.StoreValueError("final", "is given with an edit and only then")
    if final is not None:
        _json_text(final, "final")  # a final the store cannot keep is refused before anything
    if not values.is_row_id(review_id):
        raise NotFound
    if _discard_if_notes_closed(conn, coach_id, review_id, notes_version):
        # The draft words what a note gave it and (e) no longer holds (a changed text, or a
        # withdrawal that raced the run's save): the review is gone, as at a withdrawal.
        checkpoint(conn)
        raise NotFound
    status, action = _OUTCOMES[decision]
    replaced = False
    with transaction(conn):
        review = conn.execute(_REVIEW, (review_id,)).fetchone()
        if review is None or review["coach_id"] != coach_id or review["status"] != "PENDING_REVIEW":
            raise NotFound
        # A scope may have been revoked, or the relationship ended, while the review waited: every
        # scope the review used must still be shared (AC-22).
        authorise_read(conn, coach_id, review["client_id"], "nutrition")
        for used in conn.execute(_USED_SCOPES, (review_id,)).fetchall():
            authorise_read(conn, coach_id, review["client_id"], used["scope"])
        draft_text = crypto.open_value(conn, review["draft"], crypto.REVIEW_DRAFT)
        draft = json.loads(draft_text)
        dropped = False
        if holds_notes(draft):
            if not notes.is_open_in(conn, coach_id, review["client_id"], notes_version):
                raise NotFound
            if final is not None:
                final = {**final, NOTES_KEY: True}
            dropped = decision == "reject"
        if dropped:
            conn.execute(_DISCARD_REFS, (review_id,))
            conn.execute(_DISCARD_SCOPES, (review_id,))
            conn.execute(_DISCARD, (review_id,))
        elif holds_reports(draft) or holds_reports(final):
            use_on = messages.ai_use_is_on(
                conn, coach_id, review["client_id"], "review", review_use_version
            )
            if not use_on and final is not None:
                final = _without_reports(final)
            if holds_reports(draft) and not (use_on and decision == "approve"):
                draft = _without_reports(draft)
                draft_text = _json_text(draft, "draft")
                review_id = _save_again(conn, review_id, draft)
                replaced = True
        if not dropped:
            edited = None if final is None else _json_text(final, "final")
            final_text = {"approve": draft_text, "edit": edited, "reject": None}[decision]
            conn.execute(
                _DECIDE,
                (
                    status,
                    crypto.seal(conn, final_text, crypto.REVIEW_FINAL),
                    int(decision == "edit"),
                    coach_id,
                    values.utc_text(),
                    review_id,
                ),
            )
        audit(
            conn,
            coach_id,
            action,
            "ai_reviews",
            subject_id=review["client_id"],
            resource_id=review_id,
        )
    if replaced or dropped:
        # The earlier draft's copies leave the write-ahead log now, or at a later checkpoint.
        checkpoint(conn)
    return review_id


def is_pending(conn: sqlite3.Connection, coach_id: str, review_id: object) -> bool:
    """Return True while the coach's own review is pending (its status only, no client data)."""
    # The workflow asks after the store refused a decision: a review decided in another tab is no
    # longer pending, while one whose client revoked a scope still is (T9.16).
    if not values.is_row_id(review_id):
        return False
    row = conn.execute(_STATUS, (review_id, coach_id)).fetchone()
    return row is not None and row["status"] == "PENDING_REVIEW"


def discard_reported_pending(conn: sqlite3.Connection, coach_id: str, client_id: str) -> list[str]:
    """Delete the coach's pending reviews of the client that hold a report; return their threads."""
    # Inside the transaction that ends the relationship (users.end_relationship(), T11.14): such a
    # review can never be decided any more (AC-22), and it holds statements drawn from the client's
    # messages, which consent (b)'s text says go when the coaching ends. Its evidence and scopes go
    # with it; the caller deletes the run threads returned, which hold the same draft. No audit
    # row: nothing was decided. A pending review with no such statement stays as before.
    if not conn.in_transaction:
        raise StoreError("discard_reported_pending() runs inside the caller's transaction.")
    threads: list[str] = []
    for row in conn.execute(_PENDING_OF_PAIR, (coach_id, client_id)).fetchall():
        draft = _loaded(conn, row["draft"], crypto.REVIEW_DRAFT)
        if not (holds_reports(draft) or holds_notes(draft)):
            continue
        conn.execute(_DISCARD_REFS, (row["id"],))
        conn.execute(_DISCARD_SCOPES, (row["id"],))
        conn.execute(_DISCARD, (row["id"],))
        if row["thread_id"] is not None:
            threads.append(row["thread_id"])
    return threads


def discard_noted_pending(conn: sqlite3.Connection, coach_id: str, client_id: str) -> list[str]:
    """Delete the coach's pending reviews of the client drafted with notes; return their threads."""
    # Inside the transaction that withdraws consent (e) (ai_consents.withdraw_notes()), deletes
    # one note (notes.delete_own_note()) or ends the relationship: such a draft may word what a
    # note gave it, so it goes with the notes, with its evidence and scopes;
    # the caller deletes the run threads returned. No audit row: nothing was decided.
    if not conn.in_transaction:
        raise StoreError("discard_noted_pending() runs inside the caller's transaction.")
    threads: list[str] = []
    for row in conn.execute(_PENDING_OF_PAIR, (coach_id, client_id)).fetchall():
        if not holds_notes(_loaded(conn, row["draft"], crypto.REVIEW_DRAFT)):
            continue
        conn.execute(_DISCARD_REFS, (row["id"],))
        conn.execute(_DISCARD_SCOPES, (row["id"],))
        conn.execute(_DISCARD, (row["id"],))
        if row["thread_id"] is not None:
            threads.append(row["thread_id"])
    return threads


def delete_own_review(conn: sqlite3.Connection, gymer_id: str, review_id: object) -> None:
    """Delete the gymer's own approved review that holds a statement drawn from their messages."""
    # T11.14: consent (b)'s review use says such statements stay in an approved review after the
    # use is switched off or the coaching ends, and that the gymer can delete them: the whole
    # review (T11.14), as records are never changed in place. Its evidence, scopes
    # and the questions and answers under it (T9.25) go with it; the audit rows of the coach's
    # decision stay, as they hold no values. Anyone else, another review, or a review with no such
    # statement gets the same NotFound and nothing is deleted.
    if not values.is_row_id(review_id):
        raise NotFound
    with transaction(conn):
        row = conn.execute(_OWN_APPROVED, (review_id,)).fetchone()
        if row is None or row["client_id"] != gymer_id:
            raise NotFound
        final = _loaded(conn, row["final"], crypto.REVIEW_FINAL)
        if not (holds_reports(final) or holds_notes(final)):
            raise NotFound
        conn.execute(_DELETE_QUESTIONS_OF, (review_id,))
        conn.execute(_DISCARD_REFS, (review_id,))
        conn.execute(_DISCARD_SCOPES, (review_id,))
        conn.execute(_DELETE_APPROVED, (review_id,))
    # The deleted rows' copies leave the write-ahead log now, or at a later checkpoint.
    checkpoint(conn)


def discard_pending(conn: sqlite3.Connection, coach_id: str, thread_id: str) -> None:
    """Delete the coach's pending review of a run that failed after saving it, if there is one."""
    # The review was saved but its run cannot wait for the coach (its thread could not be
    # written); no one has seen or decided it, so it goes with its evidence and scopes, and the
    # week can be run again (T9.16). No audit row: nothing was decided.
    thread = values.text(thread_id, "thread_id")
    with transaction(conn):
        for row in conn.execute(_PENDING_OF_THREAD, (coach_id, thread)).fetchall():
            conn.execute(_DISCARD_REFS, (row["id"],))
            conn.execute(_DISCARD_SCOPES, (row["id"],))
            conn.execute(_DISCARD, (row["id"],))


def list_reviews(conn: sqlite3.Connection, actor_id: str, subject_id: str) -> list[dict]:
    """Return the reviews the actor may read about the subject (scope: nutrition, and the rest)."""
    # A coach reading a client gets the reviews they wrote about that client whose every scope is
    # still shared (audited by authorised_read); a coach reading their own gets the reviews they
    # wrote about every client who still shares each one's scopes (one audit row per client); a
    # gymer reading their own gets the approved reviews about them, without the model's draft.
    with authorised_read(conn, actor_id, subject_id, "nutrition", "ai_reviews"):
        if actor_id != subject_id:
            rows = conn.execute(_WRITTEN_ABOUT, (actor_id, subject_id)).fetchall()
        elif role_of(conn, actor_id) == "coach":
            rows = conn.execute(_WRITTEN_FOR_SHARED, (actor_id,)).fetchall()
            for client_id in dict.fromkeys(row["client_id"] for row in rows):
                audit(conn, actor_id, "read", "ai_reviews", subject_id=client_id)
        else:
            rows = conn.execute(_APPROVED_ABOUT, (subject_id,)).fetchall()
    return [_decoded(conn, row) for row in rows]
