"""A gymer asks their coach to add a food the USDA table lacks; the coach answers (T11.21).

A gymer who shares nutrition with the coach they are connected with now asks that coach for a food:
its name and an optional note, the gymer's own plain text, and nothing else. The request keeps the
open nutrition consent it was asked under, and is open while that consent is open (read from the
`open_shares` view, which names the consent) and it has no answer: a stopped share or an ended
relationship closes it for good, also when the gymer shares again, as sharing again is a new
consent. The gymer may ask again, at most `config.FOOD_REQUEST_MAX_OPEN` open requests at a time.

The coach reads a client's requests through `access.authorised_read()` for the nutrition scope
(audited), and only those asked under a consent that is still open; every other reader gets the
same `NotFound`. The coach's answer is a write into the client's record, as a target, a list of
suggested foods and a meal plan are: it runs `access.authorise_read()` for nutrition inside its
write transaction and leaves a `food_request_answered` audit row with no values. It links one of
the coach's own recipes (whose foods and nutrients come from the USDA table, so no nutrient is ever
typed by hand) or closes the request with a reason from `config.FOOD_REQUEST_REASONS`. The recipe is
kept by its ID only, as a logged meal's mark is: when the coach deletes it, the gymer sees the
answer without it.

The notifications read the same rows by the same rule through `list_food_request_events()`, which
returns IDs and times only, never the text: a coach's read of one client is always audited, and the
coach's own list only when the caller says so (the Notifications page), as T9.30's question
notifications. Nothing here is sent to a model or to the USDA API.
"""

import sqlite3

from src import config
from src.store import crypto, recipes, values
from src.store.access import NotFound, audit, authorise_read, authorised_read, role_of
from src.store.db import transaction


class TooManyOpen(ValueError):
    """Raised when the gymer already has `config.FOOD_REQUEST_MAX_OPEN` open requests."""

    def __init__(self) -> None:
        """Give the one fixed message (only the gymer who asks gets it)."""
        super().__init__("too many open requests")


class AlreadyAnswered(ValueError):
    """Raised when the coach answers a request that has an answer already (another tab)."""

    def __init__(self) -> None:
        """Give the one fixed message (only the request's coach gets it)."""
        super().__init__("the request has an answer already")


# The gymer's open nutrition share: the coach they are connected with now and the consent.
_OPEN_NUTRITION = """
SELECT coach_id, consent_id FROM open_shares WHERE client_id = ? AND scope = 'nutrition'
"""
# The gymer's open requests: no answer, and the consent they were asked under still open.
_COUNT_OPEN = """
SELECT count(*) FROM food_requests AS request
WHERE request.client_id = ?
    AND NOT EXISTS (
        SELECT 1 FROM food_request_answers AS answer WHERE answer.request_id = request.id
    )
    AND EXISTS (SELECT 1 FROM open_shares AS share WHERE share.consent_id = request.consent_id)
"""
_INSERT = """
INSERT INTO food_requests (client_id, coach_id, consent_id, name, note, created_at)
VALUES (?, ?, ?, ?, ?, ?)
"""
_REQUEST = "SELECT id, client_id, coach_id, consent_id FROM food_requests WHERE id = ?"
_CONSENT_OPEN = "SELECT 1 FROM open_shares WHERE consent_id = ?"
_ANSWERED = "SELECT 1 FROM food_request_answers WHERE request_id = ?"
_RECIPE_OWNER = "SELECT coach_id FROM recipes WHERE id = ?"
_INSERT_ANSWER = """
INSERT INTO food_request_answers (request_id, coach_id, recipe_id, reason, created_at)
VALUES (?, ?, ?, ?, ?)
"""
# A coach's own recipe's newest name, or none when the coach deleted it.
_RECIPE_NAME = """
SELECT version.name FROM recipe_versions AS version
JOIN recipes AS recipe ON recipe.id = version.recipe_id
WHERE recipe.id = ? AND recipe.coach_id = ? ORDER BY version.id DESC LIMIT 1
"""
# The requests a coach reads about one client, after access.authorise_read() allowed nutrition:
# those asked of them under a consent that is still open, with their answer if any.
_OF_COACH_ABOUT = """
SELECT request.id, request.client_id, request.coach_id, request.name, request.note,
    request.created_at, answer.recipe_id, answer.reason, answer.created_at AS answered_at
FROM food_requests AS request
JOIN open_shares AS share ON share.consent_id = request.consent_id
LEFT JOIN food_request_answers AS answer ON answer.request_id = request.id
WHERE request.coach_id = ? AND request.client_id = ?
ORDER BY request.id
"""
# A coach's own read: the requests of every client, by the same rule.
_OF_COACH_ALL = """
SELECT request.id, request.client_id, request.coach_id, request.name, request.note,
    request.created_at, answer.recipe_id, answer.reason, answer.created_at AS answered_at
FROM food_requests AS request
JOIN open_shares AS share ON share.consent_id = request.consent_id
LEFT JOIN food_request_answers AS answer ON answer.request_id = request.id
WHERE request.coach_id = ?
ORDER BY request.id
"""
# A gymer's own read: every request they asked, a former coach's too, and whether it is still open.
_OF_GYMER = """
SELECT request.id, request.client_id, request.coach_id, request.name, request.note,
    request.created_at, answer.recipe_id, answer.reason, answer.created_at AS answered_at,
    EXISTS (
        SELECT 1 FROM open_shares AS share WHERE share.consent_id = request.consent_id
    ) AS consent_open
FROM food_requests AS request
LEFT JOIN food_request_answers AS answer ON answer.request_id = request.id
WHERE request.client_id = ?
ORDER BY request.id
"""
# The notifications' reads: the same rules, the requests for a coach and the answers for a gymer,
# with the coach, the client and the row's time; never the text. A coach reading one client:
_ASKED_ABOUT = """
SELECT request.id, request.coach_id, request.client_id, request.created_at
FROM food_requests AS request
JOIN open_shares AS share ON share.consent_id = request.consent_id
WHERE request.coach_id = ? AND request.client_id = ?
ORDER BY request.id
"""
# A coach's own: the requests of every client, by the same rule.
_ASKED_OF_COACH = """
SELECT request.id, request.coach_id, request.client_id, request.created_at
FROM food_requests AS request
JOIN open_shares AS share ON share.consent_id = request.consent_id
WHERE request.coach_id = ?
ORDER BY request.id
"""
# A gymer's own: the answers to every request they asked, a former coach's too.
_ANSWERED_FOR_GYMER = """
SELECT answer.id, request.coach_id, request.client_id, answer.created_at
FROM food_request_answers AS answer
JOIN food_requests AS request ON request.id = answer.request_id
WHERE request.client_id = ?
ORDER BY answer.id
"""


def _name(value: object) -> str:
    """Return the food's name, trimmed, on one line and within its length limit."""
    if not isinstance(value, str):
        raise values.StoreValueError("name", "must be non-empty text within the length limit")
    name = values.text(value.strip(), "name", config.FOOD_REQUEST_NAME_MAX_CHARS)
    # Every line break Python knows (vertical tab, form feed, U+2028 and the like), not only "\n".
    if len(name.splitlines()) != 1:
        raise values.StoreValueError("name", "must be one line")
    return name


def _note(value: object) -> str | None:
    """Return the optional note, trimmed and within its length limit, or None when empty."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        raise values.StoreValueError("note", "must be text within the length limit")
    return values.text(value.strip(), "note", config.FOOD_REQUEST_NOTE_MAX_CHARS)


def _open_share(conn: sqlite3.Connection, gymer_id: str) -> sqlite3.Row | None:
    """Return the gymer's open nutrition share (the coach and the consent), or None."""
    if role_of(conn, gymer_id) != "gymer":
        return None
    return conn.execute(_OPEN_NUTRITION, (gymer_id,)).fetchone()


def can_ask(conn: sqlite3.Connection, gymer_id: str) -> bool:
    """Return whether the user is a gymer who shares nutrition with their coach now."""
    with transaction(conn):
        return _open_share(conn, gymer_id) is not None


def ask_food_request(
    conn: sqlite3.Connection, gymer_id: str, name: object, note: object = None
) -> int:
    """Write the gymer's request that their coach add a food; return its ID."""
    food = _name(name)
    remark = _note(note)
    with transaction(conn):
        share = _open_share(conn, gymer_id)
        if share is None:
            raise NotFound
        if conn.execute(_COUNT_OPEN, (gymer_id,)).fetchone()[0] >= config.FOOD_REQUEST_MAX_OPEN:
            raise TooManyOpen
        # Asking one's own coach reads nothing of another user, so it is not audited.
        cursor = conn.execute(
            _INSERT,
            (
                gymer_id,
                share["coach_id"],
                share["consent_id"],
                crypto.seal(conn, food, crypto.FOOD_REQUEST_NAME),
                crypto.seal(conn, remark, crypto.FOOD_REQUEST_NOTE),
                values.utc_text(),
            ),
        )
    return cursor.lastrowid


def answer_food_request(
    conn: sqlite3.Connection,
    coach_id: object,
    request_id: object,
    *,
    recipe_id: object = None,
    reason: object = None,
) -> int:
    """Write the coach's answer to a client's open request: a recipe of theirs or a reason."""
    if (recipe_id is None) == (reason is None):
        raise values.StoreValueError("answer", "must be a recipe or a reason")
    if reason is not None:
        reason = values.choice(reason, "reason", config.FOOD_REQUEST_REASONS)
    elif not values.is_row_id(recipe_id):
        raise NotFound
    if not values.is_row_id(request_id):
        raise NotFound
    with transaction(conn):
        request = conn.execute(_REQUEST, (request_id,)).fetchone()
        if request is None or request["coach_id"] != coach_id:
            raise NotFound
        # authorise_read returns True for a coach's allowed read and raises NotFound otherwise;
        # a request's coach and client always differ (the table's CHECK), so it is never False.
        if not authorise_read(conn, coach_id, request["client_id"], "nutrition"):
            raise NotFound
        # A request asked under a share the client stopped (or a relationship that ended) is closed
        # for good, even once the client shares again: the coach no longer reads it.
        if conn.execute(_CONSENT_OPEN, (request["consent_id"],)).fetchone() is None:
            raise NotFound
        if recipe_id is not None:
            owner = conn.execute(_RECIPE_OWNER, (recipe_id,)).fetchone()
            if owner is None or owner["coach_id"] != coach_id:
                raise NotFound
        if conn.execute(_ANSWERED, (request_id,)).fetchone() is not None:
            raise AlreadyAnswered
        cursor = conn.execute(
            _INSERT_ANSWER, (request_id, coach_id, recipe_id, reason, values.utc_text())
        )
        # IDs, the action, the kind of data and the time; never the request's text or the recipe.
        audit(
            conn,
            coach_id,
            "food_request_answered",
            "food_request_answers",
            subject_id=request["client_id"],
            resource_id=cursor.lastrowid,
        )
    return cursor.lastrowid


def _status(row: sqlite3.Row, *, consent_open: bool) -> str:
    """Return a request's status: answered, closed by the coach, open or closed."""
    if row["recipe_id"] is not None:
        return "answered"
    if row["reason"] is not None:
        return "closed_by_coach"
    return "open" if consent_open else "closed"


def _opened(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    """Return a request's row as a dict with its name and note opened (T11.77)."""
    return crypto.opened(conn, row, crypto.FOOD_REQUEST_NAME, crypto.FOOD_REQUEST_NOTE)


def _for_coach(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    """Return a coach's rows with their status and the linked recipe's name (None if deleted)."""
    found = []
    for row in rows:
        recipe_name = None
        if row["recipe_id"] is not None:
            named = conn.execute(_RECIPE_NAME, (row["recipe_id"], row["coach_id"])).fetchone()
            recipe_name = None if named is None else named["name"]
        found.append(
            {
                **_opened(conn, row),
                "status": _status(row, consent_open=True),
                "recipe_name": recipe_name,
            }
        )
    return found


def _for_gymer(conn: sqlite3.Connection, gymer_id: str, rows: list[sqlite3.Row]) -> list[dict]:
    """Return a gymer's rows with their status and the recipe's name while they may open it."""
    found = []
    for row in rows:
        recipe_name = None
        if row["recipe_id"] is not None:
            # Only a recipe of the coach the gymer is connected with now, as the Recipes page
            # shows; a deleted recipe, or a former coach's, shows as removed.
            recipe = recipes.recipe_for_client(conn, gymer_id, row["recipe_id"])
            recipe_name = None if recipe is None else recipe["name"]
        entry = {key: value for key, value in _opened(conn, row).items() if key != "consent_open"}
        found.append(
            {
                **entry,
                "status": _status(row, consent_open=bool(row["consent_open"])),
                "recipe_name": recipe_name,
            }
        )
    return found


def list_food_requests(conn: sqlite3.Connection, actor_id: str, subject_id: str) -> list[dict]:
    """Return the requests the actor may read about the subject, oldest first, with a status."""
    # A coach reading a client gets the requests asked of them under a consent still open (audited
    # by authorised_read); a coach reading their own gets those of every client (one audit row per
    # client); a gymer reading their own gets every request they asked.
    with authorised_read(conn, actor_id, subject_id, "nutrition", "food_requests"):
        if actor_id != subject_id:
            rows = conn.execute(_OF_COACH_ABOUT, (actor_id, subject_id)).fetchall()
            return _for_coach(conn, rows)
        if role_of(conn, actor_id) == "coach":
            rows = conn.execute(_OF_COACH_ALL, (actor_id,)).fetchall()
            for client_id in dict.fromkeys(row["client_id"] for row in rows):
                audit(conn, actor_id, "read", "food_requests", subject_id=client_id)
            return _for_coach(conn, rows)
        rows = conn.execute(_OF_GYMER, (subject_id,)).fetchall()
        return _for_gymer(conn, subject_id, rows)


def list_food_request_events(
    conn: sqlite3.Connection, actor_id: str, subject_id: str, *, audited: bool = True
) -> list[dict]:
    """Return the request or answer events the actor may be told of about the subject, no text."""
    # The same three cases as list_food_requests. A coach's read of one named client is always
    # audited; the coach's own list, which the sidebar's count and the toasts read on every page,
    # leaves its audit rows (one `read` per client found) only when `audited` (the Notifications
    # page), as the question notifications do (T9.30), so the audit is not filled with page loads.
    with transaction(conn):
        by_coach = authorise_read(conn, actor_id, subject_id, "nutrition")
        if by_coach:
            rows = conn.execute(_ASKED_ABOUT, (actor_id, subject_id)).fetchall()
            audit(conn, actor_id, "read", "food_requests", subject_id=subject_id)
        elif role_of(conn, actor_id) == "coach":
            rows = conn.execute(_ASKED_OF_COACH, (actor_id,)).fetchall()
            if audited:
                for client_id in dict.fromkeys(row["client_id"] for row in rows):
                    audit(conn, actor_id, "read", "food_requests", subject_id=client_id)
        else:
            rows = conn.execute(_ANSWERED_FOR_GYMER, (subject_id,)).fetchall()
    return [dict(row) for row in rows]
