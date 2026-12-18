"""Store tests for a gymer's comment beside their stars for a recipe (T11.25).

A gymer who may rate a recipe (T11.8's check) and rated it comments in their own words, trimmed and
within `config.RATING_COMMENT_MAX_CHARS`; a new comment replaces their earlier one and a delete
removes it, each checkpointing the write-ahead log after the commit. The coach reads each client's
newest comment on the coach's own recipes, with the version it was written about, through the
audited nutrition read; who may call what is tested in tests/test_store_access.py, the rest here:
the refused cases, the audit rows, the recipe's and the users' deletes and the export.
"""

import json
import re
import sqlite3
from pathlib import Path

import pytest

from src import config
from src.store import my_data, ratings, recipe_comments, recipes, users
from src.store.access import NotFound
from src.store.values import StoreValueError
from tests.store_world import no_threads, opened
from tests.test_store_recipes import CLIENTS, COACH, MILK, OATS, OTHER_COACH, _count, _log, _save
from tests.test_store_recipes import world as world  # noqa: F401 (the fixture)

FIRST, SECOND, THIRD, FOURTH = CLIENTS
WORDS = "Too salty for me, but quick to make."


@pytest.fixture
def rated(store_conn, world):  # noqa: F811 (the imported fixture)
    """Save the coach's recipe, logged and rated by the first two clients; return its ID."""
    recipe_id = _save(store_conn)
    for client in (FIRST, SECOND):
        _log(store_conn, client, recipe_id)
        ratings.rate_recipe(store_conn, client, recipe_id, 4)
    return recipe_id


def _audit(conn: sqlite3.Connection) -> list[tuple]:
    """Return every audit row's actor, subject, action and resource type."""
    query = "SELECT actor_id, subject_id, action, resource_type FROM audit_log ORDER BY id"
    return [tuple(row) for row in conn.execute(query)]


def test_a_gymer_who_rated_a_recipe_comments_and_reads_it_back(store_conn, rated):
    """The comment is stored trimmed, with the recipe's version, and read back by its writer."""
    comment_id = recipe_comments.save_comment(store_conn, FIRST, rated, f"  {WORDS}\n ")
    assert recipe_comments.own_comment(store_conn, FIRST, rated) == WORDS
    [own] = recipe_comments.client_comments(store_conn, FIRST, FIRST)
    [found] = recipes.list_recipes(store_conn, COACH)
    assert own == {
        "id": comment_id,
        "recipe_id": rated,
        "version_id": found["version_id"],
        "text": WORDS,
    }
    assert recipe_comments.own_comment(store_conn, SECOND, rated) is None


def test_a_new_comment_replaces_the_earlier_one_and_a_delete_removes_it(store_conn, rated):
    """Only the newest comment is kept; Delete my comment leaves none (the earlier rows gone)."""
    recipe_comments.save_comment(store_conn, FIRST, rated, "First words")
    recipe_comments.save_comment(store_conn, FIRST, rated, "Second words")
    rows = store_conn.execute("SELECT text FROM recipe_comments").fetchall()
    assert [opened(store_conn, "recipe_comments", row)["text"] for row in rows] == ["Second words"]
    recipe_comments.delete_comment(store_conn, FIRST, rated)
    assert _count(store_conn, "recipe_comments") == 0
    assert recipe_comments.own_comment(store_conn, FIRST, rated) is None
    # Deleting with no comment left is fine and writes nothing.
    recipe_comments.delete_comment(store_conn, FIRST, rated)


def test_a_replace_and_a_delete_checkpoint_the_log_after_the_commit(store_conn, rated, monkeypatch):
    """The old words' copies leave the write-ahead log: a checkpoint runs after each commit."""
    calls = []
    monkeypatch.setattr(
        recipe_comments, "checkpoint", lambda conn: calls.append(conn.in_transaction)
    )
    recipe_comments.save_comment(store_conn, FIRST, rated, "First words")
    recipe_comments.save_comment(store_conn, FIRST, rated, "Second words")
    recipe_comments.delete_comment(store_conn, FIRST, rated)
    assert calls == [False, False, False]


def test_a_comment_cannot_be_changed_in_place(store_conn, rated):
    """The table's trigger refuses an UPDATE, as the ratings' does."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute("UPDATE recipe_comments SET text = 'changed'")


@pytest.mark.parametrize(
    "text", ["", "   \n ", "x" * (config.RATING_COMMENT_MAX_CHARS + 1), None, 5, b"bytes"]
)
def test_a_blank_long_or_wrong_comment_is_refused_by_field_only(store_conn, rated, text):
    """The error names the field, never the value; nothing is written."""
    with pytest.raises(StoreValueError) as caught:
        recipe_comments.save_comment(store_conn, FIRST, rated, text)
    assert "comment" in str(caught.value)
    assert "x" * 20 not in str(caught.value)
    assert _count(store_conn, "recipe_comments") == 0


def test_a_comment_of_the_longest_length_is_kept(store_conn, rated):
    """Exactly the limit (after trimming) is allowed."""
    text = "x" * config.RATING_COMMENT_MAX_CHARS
    recipe_comments.save_comment(store_conn, FIRST, rated, f" {text} ")
    assert recipe_comments.own_comment(store_conn, FIRST, rated) == text


def test_a_gymer_who_may_not_rate_or_has_not_rated_gets_the_same_not_found(store_conn, rated):
    """No log, no rating, the coach, another coach's recipe, a recipe gone: one NotFound, no row."""
    other_recipe = recipes.save_recipe(
        store_conn, OTHER_COACH, None, name="Other", steps="Steps.", ingredients=(OATS, MILK)
    )
    _log(store_conn, THIRD, rated)  # logged it, but has not rated it
    gone = _save(store_conn, name="Gone")
    _log(store_conn, FOURTH, gone)
    ratings.rate_recipe(store_conn, FOURTH, gone, 3)
    recipes.delete_recipe(store_conn, COACH, gone)
    cases = [
        (FOURTH, rated),  # neither logged nor rated it
        (THIRD, rated),  # logged, no rating yet
        (COACH, rated),
        (FIRST, other_recipe),
        (FOURTH, gone),
        ("missing-user", rated),
        (None, rated),
        (FIRST, "not an ID"),
    ]
    for user, recipe_id in cases:
        with pytest.raises(NotFound) as caught:
            recipe_comments.save_comment(store_conn, user, recipe_id, WORDS)
        assert str(caught.value) == "not found"
    assert _count(store_conn, "recipe_comments") == 0


def test_after_the_relationship_ended_the_gymer_may_not_comment(store_conn, world, rated):
    """The rating's check: the recipe is no longer their current coach's."""
    users.end_relationship(store_conn, FIRST, world[FIRST])
    with pytest.raises(NotFound):
        recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)


def test_only_a_gymer_deletes_and_reads_their_own_comment(store_conn, rated):
    """The coach cannot delete a client's comment; a missing user gets NotFound."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    for user in (COACH, "missing-user", None):
        with pytest.raises(NotFound):
            recipe_comments.delete_comment(store_conn, user, rated)
    with pytest.raises(NotFound):
        recipe_comments.delete_comment(store_conn, FIRST, "not an ID")
    assert recipe_comments.own_comment(store_conn, FIRST, rated) == WORDS
    with pytest.raises(NotFound):
        recipe_comments.own_comment(store_conn, "missing-user", rated)


# --- The coach's read ---------------------------------------------------------------------------


def test_the_coach_reads_each_sharing_clients_newest_comment_with_one_audit_row(store_conn, rated):
    """One read per client, one audit row each, whether or not the client wrote a comment."""
    recipe_comments.save_comment(store_conn, FIRST, rated, "Old words")
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    [comment] = recipe_comments.client_comments(store_conn, COACH, FIRST)
    assert (comment["recipe_id"], comment["text"]) == (rated, WORDS)
    assert recipe_comments.client_comments(store_conn, COACH, SECOND) == []
    assert _audit(store_conn) == [
        (COACH, FIRST, "read", "recipe_comments"),
        (COACH, SECOND, "read", "recipe_comments"),
    ]


def test_a_comment_keeps_the_version_it_was_written_about(store_conn, rated):
    """After the coach edits the recipe, the comment's version is not the newest; it stays."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    [before] = recipes.list_recipes(store_conn, COACH)
    _save(store_conn, rated, name="Overnight oats, less salt")
    [after] = recipes.list_recipes(store_conn, COACH)
    [comment] = recipe_comments.client_comments(store_conn, COACH, FIRST)
    assert comment["version_id"] == before["version_id"] != after["version_id"]


def test_a_comment_is_hidden_when_sharing_stops_or_the_relationship_ends(store_conn, world, rated):
    """Kept but hidden: NotFound for the coach, no audit row; shown again when sharing resumes."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    recipe_comments.save_comment(store_conn, SECOND, rated, WORDS)
    users.set_consent(store_conn, FIRST, world[FIRST], "nutrition", False)
    users.end_relationship(store_conn, SECOND, world[SECOND])
    for client in (FIRST, SECOND):
        with pytest.raises(NotFound):
            recipe_comments.client_comments(store_conn, COACH, client)
    assert _audit(store_conn) == []
    assert _count(store_conn, "recipe_comments") == 2
    users.set_consent(store_conn, FIRST, world[FIRST], "nutrition", True)
    assert len(recipe_comments.client_comments(store_conn, COACH, FIRST)) == 1


def test_another_coach_reads_no_comment_and_a_client_reads_no_other_clients(store_conn, rated):
    """Another coach and another client get the same NotFound."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    for actor in (OTHER_COACH, SECOND):
        with pytest.raises(NotFound):
            recipe_comments.client_comments(store_conn, actor, FIRST)


def test_a_coach_reads_only_comments_on_their_own_recipes(store_conn, world, rated):
    """A client's comment on a former coach's recipe never reaches the new coach."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    users.end_relationship(store_conn, FIRST, world[FIRST])
    relationship = users.start_relationship(store_conn, OTHER_COACH, FIRST)
    users.set_consent(store_conn, FIRST, relationship, "nutrition", True)
    assert recipe_comments.client_comments(store_conn, OTHER_COACH, FIRST) == []


def test_an_edit_keeps_the_comments_and_a_delete_takes_them(store_conn, rated):
    """A new version keeps the recipe's comments; deleting the recipe deletes them."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    _save(store_conn, rated, name="Renamed")
    assert recipe_comments.own_comment(store_conn, FIRST, rated) == WORDS
    recipes.delete_recipe(store_conn, COACH, rated)
    assert _count(store_conn, "recipe_comments") == 0
    assert recipe_comments.client_comments(store_conn, COACH, FIRST) == []


# --- Export and delete --------------------------------------------------------------------------


def test_a_gymers_comments_are_in_their_export_and_none_in_the_coachs(store_conn, rated):
    """The gymer's export holds their comment; the coach's holds none, only the audit row."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    recipe_comments.client_comments(store_conn, COACH, FIRST)
    gymer = json.loads(my_data.export_user_data(store_conn, FIRST))
    assert [row["text"] for row in gymer["recipe_comments"]] == [WORDS]
    coach = json.loads(my_data.export_user_data(store_conn, COACH))
    assert coach["recipe_comments"] == []
    assert WORDS not in json.dumps(coach)
    assert [row["resource_type"] for row in coach["audit_log"]] == ["recipe_comments"]


@pytest.mark.parametrize("deleted", [FIRST, COACH])
def test_a_comment_goes_with_the_gymers_or_the_coachs_data(store_conn, rated, deleted):
    """Either side's delete removes the comment."""
    recipe_comments.save_comment(store_conn, FIRST, rated, WORDS)
    recipe_comments.save_comment(store_conn, SECOND, rated, WORDS)
    my_data.delete_user_data(store_conn, deleted, no_threads)
    remaining = 1 if deleted == FIRST else 0
    assert _count(store_conn, "recipe_comments") == remaining


# --- A comment never reaches a model (decision 5) -----------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
# The table, the store module and its functions, and src/recipes.py's wrappers: a file that names
# one of them can read or write a comment.
COMMENT_NAMES = re.compile(
    r"\b(recipe_comments|save_comment|delete_comment|own_comment|client_comments|comment_box)\b"
)
# The only code that may name them: the store, the wrappers, the two recipe pages, the Dishes page
# that offers the rating (T11.9), and the demo seed. Never src/agent/, src/tools/, src/prompts/ or
# a graph's state, so no prompt, tool or workflow can read a comment.
ALLOWED = {
    "src/recipes.py",
    "src/demo.py",
    "views/recipes.py",
    "views/recipe_library.py",
    "views/dishes.py",
}


def _code_files() -> list[Path]:
    """Return the app's code and prompt files: src/, views/, scripts/, app.py and serve.py."""
    found = [ROOT / "app.py", ROOT / "serve.py"]
    for folder in ("src", "views", "scripts"):
        found += [
            path
            for path in (ROOT / folder).rglob("*")
            if path.suffix in {".py", ".md", ".js", ".txt", ".json"}
            and "__pycache__" not in str(path)
        ]
    return found


def test_only_the_store_the_recipe_pages_and_the_demo_name_the_comments():
    """No prompt, tool, agent, graph state or other page names the comments or their functions."""
    named = set()
    for path in _code_files():
        if COMMENT_NAMES.search(path.read_text(encoding="utf-8")):
            named.add(path.relative_to(ROOT).as_posix())
    outside = {name for name in named if not name.startswith("src/store/")} - ALLOWED
    assert outside == set()
    # The scan finds what it is meant to find.
    assert {"src/store/recipe_comments.py", "src/store/my_data.py", *ALLOWED} <= named
    for folder in ("src/agent/", "src/tools/", "src/prompts/"):
        assert not any(name.startswith(folder) for name in named)
