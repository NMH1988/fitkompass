"""The click count of a coach's own video link (T11.11, D28): one row per counted click.

The video button goes through the chat server's redirect (`src/realtime/app.py`), which calls
`open_video()`: it returns the link stored on the recipe's newest version, checked again
(`values.video_link()`), and, when the redirect counts the request, adds a row that holds only the
recipe: no user and no time, so the table is no timed log of one client's clicks. The redirect
takes no token, so anyone who can reach the local server may be sent to a recipe's stored link and
may raise its count (a known limit in `docs/SECURITY.md`, accepted while the app runs locally).

`click_counts()` gives a coach the counts of their own recipes. It is not audited: a count holds
no single person's value, though with one client it shows that client clicked (`docs/SECURITY.md`).
The rows go with their recipe (`recipes.delete_recipe()`, `my_data.delete_user_data()`).
"""

import sqlite3

from src.store import values
from src.store.access import NotFound, role_of
from src.store.db import transaction

_LINK = """
SELECT version.video_url FROM recipe_versions AS version
WHERE version.recipe_id = ? ORDER BY version.id DESC LIMIT 1
"""
_ADD_CLICK = "INSERT INTO recipe_video_clicks (recipe_id) VALUES (?)"
_COUNTS = """
SELECT recipe.id AS recipe_id, count(click.id) AS clicks
FROM recipes AS recipe LEFT JOIN recipe_video_clicks AS click ON click.recipe_id = recipe.id
WHERE recipe.coach_id = ? GROUP BY recipe.id ORDER BY recipe.id
"""


def open_video(conn: sqlite3.Connection, recipe_id: object, *, counted: bool) -> str | None:
    """Return a recipe's stored video link, adding one click if counted; None if it has none."""
    if not values.is_row_id(recipe_id):
        return None
    with transaction(conn):
        row = conn.execute(_LINK, (recipe_id,)).fetchone()
        if row is None or row["video_url"] is None:
            return None
        try:
            link = values.video_link(row["video_url"])
        except values.StoreValueError:
            # A link that no longer passes the check (config's hosts changed) sends no one there.
            return None
        if counted:
            conn.execute(_ADD_CLICK, (recipe_id,))
        return link


def click_counts(conn: sqlite3.Connection, coach_id: str) -> dict[int, int]:
    """Return the click count of each of the coach's own recipes; NotFound for anyone else."""
    try:
        values.user_id(coach_id)
    except values.StoreValueError:
        raise NotFound from None
    with transaction(conn):
        if role_of(conn, coach_id) != "coach":
            raise NotFound
        return {row["recipe_id"]: row["clicks"] for row in conn.execute(_COUNTS, (coach_id,))}
