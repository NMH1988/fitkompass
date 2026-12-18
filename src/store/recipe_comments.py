"""A gymer's comment beside their stars for a recipe (T11.25): their own words, read by the coach.

A comment is the gymer's data. A gymer comments on a recipe only while they may rate it (their
current coach's recipe, and they logged its dish: T11.8's check) and only once they rated it; every
other case, a recipe that is gone included, is the same `NotFound` with nothing written
(`save_comment()`). The text is trimmed and at most `config.RATING_COMMENT_MAX_CHARS` characters; a
blank one is refused with an error that names the field, never the value. A comment keeps the
recipe version it was written about. A new comment deletes the gymer's earlier comments of that
recipe in the same transaction, and `delete_comment()` removes them all (a recorded exception to
keeping every row: the gymer meant to take the old words back); after either commit the write-ahead
log is checkpointed, so the old words' copies leave the `-wal` file too.

The coach reads a client's newest comment on each of the coach's own recipes through
`access.authorised_read()` with the nutrition scope (`client_comments()`), audited one row per
client read, whether or not the client commented, so no unaudited read finds the commenters first.
A client who stopped sharing nutrition, or whose relationship ended, is the same `NotFound`: their
comments stay stored, as their ratings do, but are not shown. A comment names its writer, so it
shows the coach that this client rated the recipe; the stars themselves stay in the average only.
No other client ever reads a comment. A comment is never logged, traced or sent to a model.
"""

import sqlite3

from src import config
from src.store import crypto, recipes, values
from src.store.access import NotFound, authorised_read, role_of
from src.store.db import checkpoint, transaction

_LOGGED = "SELECT 1 FROM meal_items WHERE user_id = ? AND from_recipe = ? LIMIT 1"
_RATED = "SELECT 1 FROM recipe_ratings WHERE recipe_id = ? AND client_id = ? LIMIT 1"
_DELETE_OWN = "DELETE FROM recipe_comments WHERE recipe_id = ? AND client_id = ?"
_ADD = """
INSERT INTO recipe_comments (recipe_id, version_id, client_id, text, created_at)
VALUES (?, ?, ?, ?, ?)
"""
_OWN = """
SELECT text FROM recipe_comments WHERE recipe_id = ? AND client_id = ? ORDER BY id DESC LIMIT 1
"""
# The client's newest comment on each recipe: of the reading coach's own recipes, or, for the
# client's own read, of every recipe; newest first.
_FOR_COACH = """
SELECT comment.id, comment.recipe_id, comment.version_id, comment.text
FROM recipe_comments AS comment
JOIN recipes AS recipe ON recipe.id = comment.recipe_id
WHERE recipe.coach_id = ? AND comment.client_id = ?
    AND comment.id = (
        SELECT max(newer.id) FROM recipe_comments AS newer
        WHERE newer.recipe_id = comment.recipe_id AND newer.client_id = comment.client_id
    )
ORDER BY comment.id DESC
"""
_FOR_SELF = """
SELECT comment.id, comment.recipe_id, comment.version_id, comment.text
FROM recipe_comments AS comment
WHERE comment.client_id = ?
    AND comment.id = (
        SELECT max(newer.id) FROM recipe_comments AS newer
        WHERE newer.recipe_id = comment.recipe_id AND newer.client_id = comment.client_id
    )
ORDER BY comment.id DESC
"""


def _checked_user(user_id: object) -> str:
    """Return the user ID, or raise NotFound for a value that is not one."""
    try:
        return values.user_id(user_id)
    except values.StoreValueError:
        raise NotFound from None


def _checked_text(text: object) -> str:
    """Return the comment trimmed, or raise StoreValueError naming the field, never the value."""
    if not isinstance(text, str):
        raise values.StoreValueError("comment", "must be text")
    return values.text(text.strip(), "comment", config.RATING_COMMENT_MAX_CHARS)


def save_comment(conn: sqlite3.Connection, user_id: str, recipe_id: int, text: str) -> int:
    """Save the gymer's comment on a recipe they rated, replacing any earlier one; return its ID."""
    user_id = _checked_user(user_id)
    checked = _checked_text(text)
    with transaction(conn):
        # T11.8's check (their current coach's recipe, and they logged its dish), then a rating.
        recipe = recipes.recipe_for_client(conn, user_id, recipe_id)
        if recipe is None:
            raise NotFound
        if conn.execute(_LOGGED, (user_id, recipe_id)).fetchone() is None:
            raise NotFound
        if conn.execute(_RATED, (recipe_id, user_id)).fetchone() is None:
            raise NotFound
        conn.execute(_DELETE_OWN, (recipe_id, user_id))
        comment_id = conn.execute(
            _ADD,
            (
                recipe_id,
                recipe["version_id"],
                user_id,
                crypto.seal(conn, checked, crypto.COMMENT_TEXT),
                values.utc_text(),
            ),
        ).lastrowid
    # After the commit: the replaced words' earlier copies leave the write-ahead log too.
    checkpoint(conn)
    return comment_id


def delete_comment(conn: sqlite3.Connection, user_id: str, recipe_id: int) -> None:
    """Delete every comment of the gymer's on a recipe (none is fine)."""
    user_id = _checked_user(user_id)
    if not values.is_row_id(recipe_id):
        raise NotFound
    with transaction(conn):
        if role_of(conn, user_id) != "gymer":
            raise NotFound
        conn.execute(_DELETE_OWN, (recipe_id, user_id))
    checkpoint(conn)


def own_comment(conn: sqlite3.Connection, user_id: str, recipe_id: int) -> str | None:
    """Return the text of the user's own newest comment on a recipe, or None."""
    user_id = _checked_user(user_id)
    if not values.is_row_id(recipe_id):
        return None
    with transaction(conn):
        if role_of(conn, user_id) is None:
            raise NotFound
        found = conn.execute(_OWN, (recipe_id, user_id)).fetchone()
    return None if found is None else crypto.open_value(conn, found["text"], crypto.COMMENT_TEXT)


def client_comments(conn: sqlite3.Connection, actor_id: str, subject_id: str) -> list[dict]:
    """Return a client's newest comment per recipe: on the coach's own recipes, or on any, own."""
    # Each dict holds the comment's ID, the recipe, the version it was written about and the text,
    # newest first. A coach's read is audited one row per call, whether or not there is a comment.
    with authorised_read(conn, actor_id, subject_id, "nutrition", "recipe_comments"):
        if actor_id == subject_id:
            rows = conn.execute(_FOR_SELF, (subject_id,)).fetchall()
        else:
            rows = conn.execute(_FOR_COACH, (actor_id, subject_id)).fetchall()
    return [crypto.opened(conn, row, crypto.COMMENT_TEXT) for row in rows]
