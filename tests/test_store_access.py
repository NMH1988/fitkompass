"""Who may read whose data (T9.6, D16): cross-client tests for every read function (AC-21, AC-22).

Every read function takes the acting user and the user whose data it reads. A user reads their own
data; a coach reads a gymer's only while the relationship is active and the scope is shared; every
other case raises the same `NotFound` and writes no audit row. A coach's allowed read writes one
audit row with no values.
"""

import ast
import importlib
import inspect
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src import config
from src.store import (
    access,
    ai_consents,
    crypto,
    food_requests,
    invitations,
    meal_plans,
    messages,
    questions,
    ratings,
    recipe_comments,
    recipes,
    records,
    reviews,
    suggestions,
    users,
    values,
)
from src.store.values import StoreValueError
from tests import store_world as world

STORE = Path(__file__).resolve().parents[1] / "src" / "store"

# Every read function of the store, with the scope its data belongs to (None: never shared).
READS = {
    "list_profile_entries": (records.list_profile_entries, "body"),
    "list_body_measurements": (records.list_body_measurements, "body"),
    "list_targets": (records.list_targets, "nutrition"),
    "list_meal_items": (records.list_meal_items, "nutrition"),
    "list_workout_sessions": (records.list_workout_sessions, "training"),
    "list_preferences": (records.list_preferences, None),
    "list_reviews": (reviews.list_reviews, "nutrition"),
    # T9.25: the threads under the reviews, by their rule (tests/test_store_questions.py).
    "list_questions": (questions.list_questions, "nutrition"),
    # T9.30: the threads' events behind the question notifications, by the same rule; audited by
    # default, so the matrix below checks its audit row (tests/test_store_question_notifications.py
    # checks the coach's own list and the sidebar's unaudited read).
    "list_question_events": (questions.list_question_events, "nutrition"),
    # T9.34: the active list of suggested foods (a coach: the newest one they wrote for the client).
    "current_suggestions": (suggestions.current_suggestions, "nutrition"),
    # T11.7: the active meal plan (a coach: the newest one they wrote for the client).
    "current_meal_plan": (meal_plans.current_meal_plan, "nutrition"),
    # T11.21: a gymer's requests for a food the table lacks, and the events behind their
    # notifications (audited by default; tests/test_store_food_requests.py checks the coach's own
    # unaudited list).
    "list_food_requests": (food_requests.list_food_requests, "nutrition"),
    "list_food_request_events": (food_requests.list_food_request_events, "nutrition"),
    # T11.25: a client's comments beside their stars, read by the coach with the client's name,
    # audited one row per client read (tests/test_store_recipe_comments.py).
    "client_comments": (recipe_comments.client_comments, "nutrition"),
}
# (actor, subject) pairs that must give NotFound for every read function.
REFUSED = {
    "a missing user": (world.COACH_A, world.MISSING),
    "another coach's client": (world.COACH_A, world.OTHERS),
    "an ended relationship": (world.COACH_A, world.ENDED),
    "a client sharing nothing": (world.COACH_A, world.UNSHARED),
    "a coach reading a coach": (world.COACH_B, world.COACH_A),
    "a gymer reading a gymer": (world.UNSHARED, world.SHARED),
    "a gymer reading their coach": (world.SHARED, world.COACH_A),
    "a missing actor": (world.MISSING, world.SHARED),
    "an actor ID that is not text": (None, world.SHARED),
    "a subject ID that is not text": (world.COACH_A, 5),
}


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store and return its relationship IDs."""
    return world.build(store_conn)


def _audit_rows(conn):
    """Return every audit row as a dict."""
    return [dict(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]


# Every other public function of the store, by how it is protected. A new function must be put in
# one of these groups (or in READS), so none escapes a review of who may call it.
OWN_ONLY = {
    # The acting user's own data only; the caller passes the signed-in user (T9.5).
    "users.find_user",
    # The user's own relationships, the other side's name read through display_name_of (T9.12).
    "users.list_relationships",
    "invitations.list_invitations",
    "records.delete_record",
    "my_data.export_user_data",
    "my_data.delete_user_data",
    # T9.16: the status of the coach's own review, asked after the store refused a decision.
    "reviews.is_pending",
    # T9.25: the IDs of the gymer's own approved reviews they may ask under now (no text or values).
    "questions.askable_reviews",
    # T9.29: the user's own notifications, from their own relationships, the scope history both
    # sides see and the approved reviews about a gymer; not audited (owner's choice, 2026-11-06).
    # Their isolation is tested in tests/test_store_notifications.py. From T9.30 they also hold the
    # questions and answers, read through questions.list_question_events (in READS, so in the
    # matrix); a coach's read is audited only with audited=True, which only the Notifications page
    # passes, never the sidebar's count or the toasts (the middle way, owner's choice, 2026-11-08).
    "notifications.list_notifications",
    # T9.34: whether an item is on the user's own active list; called by records.add_meal_item()
    # inside its write transaction, for the user it writes for.
    "suggestions.is_active_item",
    # T11.8: whether a recipe is the gymer's current coach's; called by records.add_recipe_items()
    # and the ratings inside their transactions, for the user they write or read for.
    "recipes.recipe_for_client",
    # T11.5: the gymer's own Art. 9 consents (a coach, another user or a foreign relationship gets
    # NotFound, and is_given() False; tests/test_store_ai_consents.py).
    "ai_consents.current",
    "ai_consents.is_given",
    # T11.5: the gymer's own undrafted messages of their active thread (never the coach's).
    "drafts.undrafted_messages",
    "drafts.is_open_thread",
    "drafts.is_still_undrafted",
    # T11.9: the gymer's own count of AI dish suggestions on a day (a coach or an unknown ID gets
    # NotFound; tests/test_store_dish_counts.py).
    "dish_counts.used_on",
    # T11.21: whether the user is a gymer who shares nutrition with their coach now (the button).
    "food_requests.can_ask",
}
WRITES = {
    # Each takes the user it writes for; the ones that change shared data check that it is the
    # acting user's to make. create_user (T9.5, at the first sign-in) and start_relationship
    # (T9.12, after a valid code) take no acting user: only their callers may decide.
    "users.create_user",
    "users.start_relationship",
    "users.set_consent",
    "users.set_scopes",
    "users.end_relationship",
    # T9.12: a coach's own codes; a gymer accepts one for themself (a valid code, D15).
    "invitations.create_invitation",
    "invitations.cancel_invitation",
    "invitations.accept_invitation",
    "records.add_profile_entry",
    "records.add_body_measurement",
    "records.add_target",
    "records.add_meal_item",
    "records.add_workout_session",
    # Replaces only the acting user's own workout (T9.14): NotFound for anyone else's.
    "records.replace_workout_session",
    "records.add_preference",
    # T9.13: a profile save in one transaction, and a meal edit (the user's own item only).
    "records.add_profile_with_target",
    "records.replace_meal_item",
    "reviews.save_review",
    "reviews.decide_review",
    # T9.16: the review workflow's authorise step, the check before save_review; it reads only the
    # client's open shares and the coach's own reviews of that week (tests/test_store_reviews.py).
    "reviews.prepare_review",
    # T9.16: removes the coach's own pending review of a run that failed after saving it.
    "reviews.discard_pending",
    # T11.14: inside end_relationship()'s transaction, the pair's pending reviews that hold a
    # statement drawn from the client's messages (tests/test_store_reviews.py).
    "reviews.discard_reported_pending",
    # T11.16: inside the transaction that withdraws consent (e) or deletes one note, the pair's
    # pending reviews drafted with notes (tests/test_agent_review_notes.py).
    "reviews.discard_noted_pending",
    # T11.14: the gymer's own approved review holding a statement drawn from their messages.
    "reviews.delete_own_review",
    # T9.25: the gymer's question and the coach's answer, each under a review the coach may read
    # (NotFound otherwise, nothing written; tests/test_store_questions.py); an answer is audited.
    "questions.ask_question",
    "questions.answer_question",
    # T9.29: the acting user's own read mark only.
    "notifications.mark_all_read",
    # T11.5: the gymer's own consents only, (b) and (e) for their own active relationship.
    "ai_consents.give",
    "ai_consents.withdraw",
    # T11.16: the gymer's own consent (e), returning the run threads of the reviews it discards.
    "ai_consents.withdraw_notes",
    # T11.5: the drafted mark of the gymer's own message, and with it the step's own entries.
    "drafts.mark_finished",
    "drafts.save_step",
    # T11.9: the gymer's own foods of a dish the AI named, and their own count of AI suggestions
    # (a coach or an unknown ID gets NotFound, nothing written).
    "records.add_meal_items",
    "dish_counts.try_count",
    # T11.10: the gymer's own entries drafted from a photo or a voice note (NotFound for anyone
    # else, nothing written; tests/test_store_drafts.py).
    "drafts.save_entries",
    # T11.21: the gymer's own request to the coach they share nutrition with now (NotFound for
    # anyone else, nothing written; tests/test_store_food_requests.py).
    "food_requests.ask_food_request",
    # T11.68: the user's own request count (an unknown ID gets NotFound, nothing written;
    # tests/test_store_request_counts.py).
    "request_counts.try_acquire",
}
INTERNALS = {
    # No user data in or out: opening the file, checks, and the access layer itself.
    "db.checkpoint",
    "db.connect",
    "db.migrate",
    "db.prepare_file",
    "db.schema_version",
    "db.transaction",
    "access.audit",
    "access.authorise_read",
    "access.authorised_read",
    "access.role_of",
    "invitations.normalise_code",
    *(
        f"values.{name}"
        for name in ("choice", "date_text", "in_range", "is_row_id", "is_utf8", "number")
    ),
    *(f"values.{name}" for name in ("text", "user_id", "utc_text", "whole_number")),
    "values.prompt_version",
    "values.video_link",
    # T11.14: whether a review text holds a client_reported statement (no store access).
    "reviews.holds_reports",
    # T11.16: whether a review text was drafted with notes; a text in, a bool out.
    "reviews.holds_notes",
    # T11.77: the store's key and the sealing of its free-text columns; no query, no user.
    "db.cipher_for",
    # The migration's own step: seals the rows an older store holds plain, for no one user.
    "sealing.seal_plain_rows",
    *(f"crypto.{name}" for name in ("cipher_of", "new_key", "open_value", "opened", "seal")),
    # T11.68: a time in, its UTC minute out; and the app's spend per day, which holds no user.
    "request_counts.minute_text",
    "spend.add",
    "spend.spent_on",
}


# A coach's writes into a client's records (T9.17): each runs access.authorise_read() for the
# scope the record belongs to inside its write transaction, so it is refused exactly where a read
# is (REFUSED, a scope not shared, the coach's own ID), with no row and no audit row.
COACH_WRITES = {
    "records.add_client_target": "nutrition",
    # T9.34: a coach's list of suggested foods for a client.
    "suggestions.add_client_suggestions": "nutrition",
    # T11.7: a coach's meal plan for a client, the third write into a client's records.
    "meal_plans.add_client_meal_plan": "nutrition",
    # T11.21: a coach's answer to a client's request for a food, the fourth write.
    "food_requests.answer_food_request": "nutrition",
}


# The one read of another user's data that does not go through access.authorised_read() (T9.12):
# the other side's display name, allowed for both sides of an active or ended relationship, checked
# by the function itself and not audited (owner's choices, 2026-10-28 and 2026-11-03).
NAME_READS = {"users.display_name_of"}

# The thread between a coach and a client (T11.3): read by its two sides, also after the end, and
# written by them only while the relationship is active, checked by the relationship itself (no
# scope) and not audited (owner's choices, 2026-11-19); tested at the end of this file.
# The coach's AI reads the coach's active thread with a client (T11.6a) only with the client's
# consent (b) for that use, by the same relationship check, not audited (owner's choice,
# 2026-11-23); tested at the end of this file.
THREAD_FUNCTIONS = {
    "messages.send_message",
    "messages.list_messages",
    "messages.thread_for_coach_ai",
    "messages.is_open_for_coach_ai",
    # T11.14: the client's own messages only, for the weekly review, under the same checks.
    "messages.client_messages_for_coach_ai",
    # T11.16: the client's own messages for the coach's note drafts, under consent (e).
    "messages.client_messages_for_notes",
    # T11.14: the same check as is_open_for_coach_ai(), inside a store write's own transaction.
    "messages.ai_use_is_on",
}

# The coach's notes about a client (T11.16): written and read by the coach only for the newest
# active relationship, with the client's open consent (e) under the text's current version, checked
# by the function itself inside its own transaction (no scope); a save and every read are audited
# (`note_set`, `read`); the client reads and deletes their own. Tested in
# tests/test_store_client_notes.py. Not in REFUSED or COACH_WRITES, as both check a scope through
# access.authorise_read(): a note needs consent (e) to its current text instead, whatever the client
# shares, so the same refused pairs (and a coach without (e), a former coach, another text) are
# tested there by the note functions' own matrix.
NOTE_FUNCTIONS = {
    "notes.add_client_note",
    "notes.list_client_notes",
    "notes.is_open",
    "notes.is_open_in",
    "notes.are_current_in",
    "notes.list_own_notes",
    "notes.delete_own_note",
    # Inside withdraw_notes() and end_relationship()'s transaction: every note of one relationship.
    "notes.delete_for_relationship",
}

# The coach's recipe library and the clients' ratings (T11.8): a recipe is the coach's own content,
# written and deleted only by its coach and read by the coach's current clients, checked by the
# relationship itself (no scope) and not audited; a meal logged from it and a rating need the
# gymer's current coach to be the recipe's; the coach, and from T11.29 the coach's current clients,
# read only an average and a count of clients who share nutrition, from a minimum, not audited
# (owner's choices, 2026-11-19 and 2026-12-01). Tested at the end of this file, and in
# tests/test_store_recipes.py.
RECIPE_FUNCTIONS = {
    "recipes.save_recipe",
    "recipes.delete_recipe",
    "recipes.list_recipes",
    "records.add_recipe_items",
    "ratings.rate_recipe",
    "ratings.can_rate",
    "ratings.own_rating",
    "ratings.rating_summaries",
    # T11.29: the coach's current clients read the same average and count, not audited.
    "ratings.client_rating_summaries",
    # T11.25: a gymer's own comment beside their stars, saved only with a rating of the recipe and
    # under T11.8's check, deleted and read back by the gymer only
    # (tests/test_store_recipe_comments.py).
    "recipe_comments.save_comment",
    "recipe_comments.delete_comment",
    "recipe_comments.own_comment",
    # T11.11: the coach's video link's redirect (no user: anyone who reaches the local server, a
    # known limit) and the coach's read of their own recipes' counts (not audited); tested in
    # tests/test_store_video_clicks.py.
    "video_clicks.open_video",
    "video_clicks.click_counts",
}
# T11.39: the booking calendar, checked by the relationship as a thread is: a coach's own slots,
# a booking read and acted on by its two sides only (a stranger, another coach's client, a former
# client and a malformed ID get NotFound, nothing written), the coach's free slots read by their
# current clients, none of it audited; the two pure helpers read no store. Tested in
# tests/test_store_bookings.py.
BOOKING_FUNCTIONS = {
    "bookings.plan_slots",
    "bookings.add_slots",
    "bookings.withdraw_slot",
    "bookings.book_slot",
    "bookings.status_of",
    "bookings.confirm_booking",
    "bookings.decline_booking",
    "bookings.cancel_booking",
    "bookings.calendar",
    "bookings.notification_events",
}


# SQL that filters on a relationship being active or not ended (a comparison, IN, LIKE, GLOB or
# IS), or on ended_at being NULL, under any table alias, spacing, case or value quote, with the
# column written first and unquoted and the value first in an IN list (docs/SECURITY.md lists what
# needs review). Writing a status as a value (INSERT ... VALUES, SET status = 'ended') is not one.
ACTIVE_FILTER = re.compile(
    r"status\s*(?:=|==|<>|!=|\bNOT\s+IN\b|\bIN\b|\bNOT\s+LIKE\b|\bLIKE\b|\bGLOB\b"
    r"|\bIS(?:\s+NOT)?\b)\s*\(?\s*['\"]active['\"]"
    r"|status\s*(?:<>|!=|\bNOT\s+IN\b|\bNOT\s+LIKE\b|\bIS\s+NOT\b)\s*\(?\s*['\"]ended['\"]"
    r"|ended_at\s+(?:IS\s+(?:NOT\s+)?NULL|ISNULL|NOTNULL|NOT\s+NULL)",
    re.IGNORECASE,
)
# The consent half of the rule: only open_shares, and users' two statements that manage
# consents, may test revoked_at for NULL (IS [NOT] NULL, ISNULL, NOTNULL, NOT NULL).
OPEN_CONSENT = re.compile(
    r"revoked_at\s+(?:IS\s+(?:NOT\s+)?NULL|ISNULL|NOTNULL|NOT\s+NULL)", re.IGNORECASE
)


def _sql_texts(path: Path) -> list[str]:
    """Return every string literal in a module (its SQL constants among them)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_only_the_view_filters_on_an_active_relationship():
    """No SQL outside schema.py filters on status 'active': sharing is read from open_shares."""
    for path in sorted(STORE.rglob("*.py")):
        if path.name == "schema.py":
            continue
        for text in _sql_texts(path):
            assert not ACTIVE_FILTER.search(text), (path, text)
    for path in ("access.py", "reviews.py", "my_data.py"):
        assert "open_shares" in (STORE / path).read_text(encoding="utf-8"), path


@pytest.mark.parametrize(
    "sql",
    [
        "AND consent.revoked_at IS NULL",
        "AND c.REVOKED_AT  is\n null",
        "AND revoked_at ISNULL",
        "AND revoked_at NOTNULL",
        "AND revoked_at IS NOT NULL",
        "AND revoked_at NOT NULL",
    ],
)
def test_the_open_consent_check_catches_each_spelling(sql):
    """The consent check finds a NULL test on revoked_at under any spelling SQLite accepts."""
    assert OPEN_CONSENT.search(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE consents SET revoked_at = ? WHERE id = ?",
        "INSERT INTO consents (relationship_id, scope, granted_at) VALUES (?, ?, ?)",
    ],
)
def test_the_open_consent_check_lets_a_write_pass(sql):
    """Setting revoked_at, or adding a consent, is not a test for an open consent."""
    assert not OPEN_CONSENT.search(sql)


def test_only_the_view_and_the_consent_statements_test_for_an_open_consent():
    """revoked_at is tested for NULL outside schema.py only in users' two consent statements."""
    allowed = {users._OPEN_CONSENT, users._REVOKE_ALL}
    for path in sorted(STORE.rglob("*.py")):
        if path.name == "schema.py":
            continue
        for text in _sql_texts(path):
            if OPEN_CONSENT.search(text):
                assert text in allowed, (path, text)


@pytest.mark.parametrize(
    "sql",
    [
        "WHERE relationship.status = 'active'",
        "WHERE cc.status='active'",
        "where CC.STATUS\n   =  'Active'",
        "AND status IN ('active')",
        "AND status <> 'active'",
        "AND r.ended_at IS NULL",
        "AND status <> 'ended'",
        "AND status NOT IN ('ended')",
        'AND status = "active"',
        "AND status LIKE 'active'",
        "AND r.ended_at ISNULL",
        "AND r.ended_at NOTNULL",
        "AND r.ended_at NOT NULL",
    ],
)
def test_the_active_filter_check_catches_each_spelling(sql):
    """The check above finds the filter under an alias, other spacing, case or operator."""
    assert ACTIVE_FILTER.search(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO coach_clients (status) VALUES ('active')",
        "UPDATE coach_clients SET status = 'ended', ended_at = ? WHERE id = ?",
    ],
)
def test_the_active_filter_check_lets_a_write_pass(sql):
    """Writing a status as a value, or setting a relationship to ended, is not a filter."""
    assert not ACTIVE_FILTER.search(sql)


def test_every_public_store_function_is_classified():
    """Every public function in src/store/ is a tested read, own-only, a write or an internal."""
    found = set()
    for path in sorted(STORE.rglob("*.py")):
        module = importlib.import_module("src.store." + path.stem)
        found |= {
            f"{path.stem}.{name}"
            for name, value in vars(module).items()
            if inspect.isfunction(value)
            and value.__module__ == module.__name__
            and not name.startswith("_")
        }
    reads = {f"{READS[name][0].__module__.rsplit('.', 1)[1]}.{name}" for name in READS}
    groups = [
        reads,
        OWN_ONLY,
        WRITES,
        INTERNALS,
        NAME_READS,
        set(COACH_WRITES),
        THREAD_FUNCTIONS,
        RECIPE_FUNCTIONS,
        BOOKING_FUNCTIONS,
        NOTE_FUNCTIONS,
    ]
    assert found == set().union(*groups)
    assert sum(len(group) for group in groups) == len(found)  # no function in two groups


@pytest.mark.parametrize("read", READS)
@pytest.mark.parametrize("case", REFUSED)
def test_every_refused_read_gives_the_same_not_found_and_no_audit(
    store_conn, relationships, read, case
):
    """A missing, foreign, ended or unshared resource, or a wrong role, gives one NotFound."""
    function, _ = READS[read]
    actor, subject = REFUSED[case]
    with pytest.raises(access.NotFound) as caught:
        function(store_conn, actor, subject)
    assert type(caught.value) is access.NotFound
    assert str(caught.value) == "not found"
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize(
    "events", [questions.list_question_events, food_requests.list_food_request_events]
)
@pytest.mark.parametrize("case", REFUSED)
def test_the_unaudited_question_events_read_is_refused_the_same_way(
    store_conn, relationships, case, events
):
    """T9.30, T11.21: the sidebar's unaudited read is refused exactly where the audited one is."""
    actor, subject = REFUSED[case]
    with pytest.raises(access.NotFound) as caught:
        events(store_conn, actor, subject, audited=False)
    assert str(caught.value) == "not found"
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("read", [name for name, (_, scope) in READS.items() if scope])
def test_a_scope_not_shared_is_refused_while_the_others_are_on(store_conn, relationships, read):
    """With every scope but the data's own shared, the read is refused (AC-22)."""
    function, scope = READS[read]
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], scope, False)
    with pytest.raises(access.NotFound):
        function(store_conn, world.COACH_A, world.SHARED)
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("read", [name for name, (_, scope) in READS.items() if scope])
def test_revoking_the_scope_blocks_the_next_read(store_conn, relationships, read):
    """A read that worked fails as soon as the client turns the scope off (AC-22)."""
    function, scope = READS[read]
    function(store_conn, world.COACH_A, world.SHARED)
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], scope, False)
    with pytest.raises(access.NotFound):
        function(store_conn, world.COACH_A, world.SHARED)


@pytest.mark.parametrize("read", READS)
def test_ending_the_relationship_blocks_the_next_read(store_conn, relationships, read):
    """Once either side ends the relationship, the coach reads nothing (AC-22)."""
    function, _ = READS[read]
    users.end_relationship(store_conn, world.COACH_A, relationships[world.SHARED])
    with pytest.raises(access.NotFound):
        function(store_conn, world.COACH_A, world.SHARED)


def test_preferences_are_never_shared_with_a_coach(store_conn, relationships):
    """Even with every scope on, a coach cannot read preferences of a client (scope None)."""
    with pytest.raises(access.NotFound):
        records.list_preferences(store_conn, world.COACH_A, world.SHARED)


@pytest.mark.parametrize("read", [name for name, (_, scope) in READS.items() if scope])
def test_a_coach_reads_a_shared_scope_and_leaves_one_audit_row_without_values(
    store_conn, relationships, read
):
    """The allowed read returns the client's rows and writes one audit row of IDs and names."""
    function, _ = READS[read]
    function(store_conn, world.COACH_A, world.SHARED)
    [row] = _audit_rows(store_conn)
    assert row["actor_id"] == world.COACH_A
    assert row["subject_id"] == world.SHARED
    assert row["action"] == "read"
    assert row["resource_id"] is None
    assert row["created_at"].endswith("+00:00")
    # Only these columns exist, so no value can be in the row.
    assert set(row) == {
        "id",
        "actor_id",
        "subject_id",
        "action",
        "resource_type",
        "resource_id",
        "created_at",
    }
    assert str(world.WEIGHT) not in str(row) and str(world.HEIGHT) not in str(row)


@pytest.mark.parametrize("read", READS)
def test_a_user_reads_their_own_data_without_an_audit_row(store_conn, relationships, read):
    """Reading one's own data needs no relationship or scope and is not audited."""
    function, _ = READS[read]
    function(store_conn, world.UNSHARED, world.UNSHARED)
    assert _audit_rows(store_conn) == []


def test_a_coach_sees_only_the_clients_own_rows(store_conn, relationships):
    """The coach's read returns the client's weight, never another gymer's rows."""
    [weight] = records.list_body_measurements(store_conn, world.COACH_A, world.SHARED)
    assert weight["weight_kg"] == world.WEIGHT
    [meal] = records.list_meal_items(store_conn, world.COACH_A, world.SHARED)
    own = records.list_meal_items(store_conn, world.SHARED, world.SHARED)
    assert [meal] == own


def test_sharing_again_after_a_revoke_opens_the_scope_again(store_conn, relationships):
    """Turning a scope off and on keeps both consents and allows the read again."""
    rel = relationships[world.SHARED]
    users.set_consent(store_conn, world.SHARED, rel, "body", False)
    users.set_consent(store_conn, world.SHARED, rel, "body", True)
    assert records.list_body_measurements(store_conn, world.COACH_A, world.SHARED)
    rows = store_conn.execute(
        "SELECT revoked_at FROM consents WHERE relationship_id = ? AND scope = 'body'", (rel,)
    ).fetchall()
    assert [row["revoked_at"] is None for row in rows] == [False, True]


# --- Who may change a relationship or a scope ---------------------------------------------------


def test_only_the_client_sets_their_scopes(store_conn, relationships):
    """The coach, another gymer or a missing user gets NotFound when setting a client's scope."""
    rel = relationships[world.UNSHARED]
    for actor in (world.COACH_A, world.SHARED, world.MISSING):
        with pytest.raises(access.NotFound):
            users.set_consent(store_conn, actor, rel, "body", True)
    with pytest.raises(access.NotFound):
        records.list_body_measurements(store_conn, world.COACH_A, world.UNSHARED)


@pytest.mark.parametrize("relationship_id", [999, None, "1", True, 0, -1, 2**64])
def test_a_missing_relationship_is_not_found(store_conn, relationships, relationship_id):
    """Setting a scope on, or ending, a relationship that does not exist gives NotFound."""
    with pytest.raises(access.NotFound):
        users.set_consent(store_conn, world.SHARED, relationship_id, "body", True)
    with pytest.raises(access.NotFound):
        users.end_relationship(store_conn, world.SHARED, relationship_id)


def test_an_ended_relationship_cannot_be_shared_again(store_conn, relationships):
    """The client of an ended relationship cannot turn a scope back on."""
    with pytest.raises(access.NotFound):
        users.set_consent(store_conn, world.ENDED, relationships[world.ENDED], "body", True)


def test_either_side_ends_a_relationship_and_nobody_else(store_conn, relationships):
    """Another coach or gymer cannot end it; the coach can, which revokes every open scope."""
    rel = relationships[world.SHARED]
    for actor in (world.COACH_B, world.UNSHARED):
        with pytest.raises(access.NotFound):
            users.end_relationship(store_conn, actor, rel)
    users.end_relationship(store_conn, world.COACH_A, rel)
    open_scopes = store_conn.execute(
        "SELECT count(*) FROM consents WHERE relationship_id = ? AND revoked_at IS NULL", (rel,)
    ).fetchone()[0]
    assert open_scopes == 0


@pytest.mark.parametrize(
    ("coach", "client"),
    [
        (world.SHARED, world.UNSHARED),
        (world.COACH_A, world.COACH_B),
        (world.COACH_A, world.MISSING),
    ],
)
def test_a_relationship_needs_a_coach_and_a_gymer(store_conn, relationships, coach, client):
    """start_relationship refuses any other pair of roles."""
    with pytest.raises(ValueError, match="needs a coach and a gymer"):
        users.start_relationship(store_conn, coach, client)


def test_a_second_active_relationship_for_the_same_pair_is_refused(store_conn, relationships):
    """An active pair cannot be started twice; after it ends, a new one can be."""
    with pytest.raises(ValueError, match="the gymer has a coach already"):
        users.start_relationship(store_conn, world.COACH_A, world.SHARED)
    assert users.start_relationship(store_conn, world.COACH_A, world.ENDED)


def test_the_database_refuses_a_second_active_row_for_the_same_pair(store_conn, relationships):
    """Below the one-coach check, the coach_clients_one_active index refuses the same pair."""
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute(
            "INSERT INTO coach_clients (coach_id, client_id, status, accepted_at)"
            " VALUES (?, ?, 'active', '2026-11-03T10:00:00+00:00')",
            (world.COACH_A, world.SHARED),
        )


def test_set_scopes_changes_every_scope_in_one_transaction(store_conn, relationships, monkeypatch):
    """The scopes are set together: a failure part-way leaves every scope as it was."""
    rel = relationships[world.SHARED]
    users.set_scopes(store_conn, world.SHARED, rel, {"nutrition": False, "body": True})
    [mine] = users.list_relationships(store_conn, world.SHARED)
    assert mine["scopes"] == ("training", "body")
    real = users._set
    calls = []

    def fail_on_the_second(conn, relationship_id, scope, shared):
        """Change the first scope, then fail like a busy store."""
        calls.append(scope)
        if len(calls) == 2:
            raise users.values.StoreValueError("store", "is busy")
        real(conn, relationship_id, scope, shared)

    monkeypatch.setattr(users, "_set", fail_on_the_second)
    with pytest.raises(ValueError):
        users.set_scopes(store_conn, world.SHARED, rel, {"training": False, "body": False})
    [mine] = users.list_relationships(store_conn, world.SHARED)
    assert mine["scopes"] == ("training", "body")


@pytest.mark.parametrize(
    "choices",
    [{"preferences": True}, {"body": "False"}, {"body": True, "nutrition": 1}, [("body", True)]],
)
def test_set_scopes_refuses_a_bad_choice_before_writing(store_conn, relationships, choices):
    """An unknown scope or a value that is not a bool changes nothing."""
    rel = relationships[world.UNSHARED]
    with pytest.raises(ValueError):
        users.set_scopes(store_conn, world.UNSHARED, rel, choices)
    [mine] = users.list_relationships(store_conn, world.UNSHARED)
    assert mine["scopes"] == ()


@pytest.mark.parametrize("scope", [["body"], {"body": True}, None, "everything"])
def test_set_consent_refuses_a_scope_that_is_not_one_of_the_three(store_conn, relationships, scope):
    """Even an unhashable value gets the store's own value error, never a TypeError."""
    with pytest.raises(StoreValueError):
        users.set_consent(store_conn, world.UNSHARED, relationships[world.UNSHARED], scope, True)


@pytest.mark.parametrize("shared", ["False", "no", 1, 1.0, [0], None])
def test_a_scope_is_shared_only_with_true(store_conn, relationships, shared):
    """A value that is not a bool (a form's text, a model's argument) shares nothing."""
    rel = relationships[world.UNSHARED]
    with pytest.raises(ValueError, match="shared must be true or false"):
        users.set_consent(store_conn, world.UNSHARED, rel, "body", shared)
    assert (
        store_conn.execute(
            "SELECT count(*) FROM consents WHERE relationship_id = ?", (rel,)
        ).fetchone()[0]
        == 0
    )


# --- The other side's display name (T9.12): its own group, not authorised_read() ---------------

# (actor, other) pairs whose relationship lets each see the other's name.
NAME_ALLOWED = {
    "a coach, their active client": (world.COACH_A, world.SHARED),
    "an active client, their coach": (world.SHARED, world.COACH_A),
    "a coach, a client sharing nothing": (world.COACH_A, world.UNSHARED),
    "a coach, a former client": (world.COACH_A, world.ENDED),
    "a former client, their coach": (world.ENDED, world.COACH_A),
}
NAME_REFUSED = {
    "a missing user": (world.COACH_A, world.MISSING),
    "a missing actor": (world.MISSING, world.SHARED),
    "a stranger coach": (world.COACH_B, world.SHARED),
    "a stranger gymer": (world.UNSHARED, world.SHARED),
    "another coach's client": (world.COACH_A, world.OTHERS),
    "a gymer and another gymer's coach": (world.SHARED, world.COACH_B),
    "a coach and another coach": (world.COACH_A, world.COACH_B),
    "oneself": (world.COACH_A, world.COACH_A),
    "an actor ID that is not text": (None, world.SHARED),
    "an other ID that is not text": (world.COACH_A, 5),
    "an ID that is too long": (world.COACH_A, "x" * 1000),
}


@pytest.mark.parametrize("case", NAME_ALLOWED)
def test_both_sides_of_a_relationship_read_each_others_name_without_audit(
    store_conn, relationships, case
):
    """An active or ended relationship shows each side the other's name; nothing is audited."""
    actor, other = NAME_ALLOWED[case]
    expected = "Coach A" if other == world.COACH_A else other
    assert users.display_name_of(store_conn, actor, other) == expected
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("case", NAME_REFUSED)
def test_a_name_without_a_relationship_is_not_found(store_conn, relationships, case):
    """No relationship (or a bad ID) gives the same NotFound and no audit row."""
    actor, other = NAME_REFUSED[case]
    with pytest.raises(access.NotFound) as caught:
        users.display_name_of(store_conn, actor, other)
    assert str(caught.value) == "not found"
    assert _audit_rows(store_conn) == []


def test_a_gymer_does_not_see_a_coachs_name_before_accepting(store_conn, relationships):
    """An invitation joins nobody: the coach's name is not found until the code is accepted."""
    users.create_user(store_conn, "gym-new", "gymer", "Newcomer")
    world.add_records(store_conn, "gym-new")  # a saved profile, which a code needs (T11.17)
    new = invitations.create_invitation(store_conn, world.COACH_B)
    with pytest.raises(access.NotFound):
        users.display_name_of(store_conn, "gym-new", world.COACH_B)
    invitations.accept_invitation(store_conn, "gym-new", new.code, [])
    assert users.display_name_of(store_conn, "gym-new", world.COACH_B) == "Coach B"


def test_the_relationship_lists_read_names_through_display_name_of(
    store_conn, relationships, monkeypatch
):
    """The coach's client list and the gymer's coach both come from the same name function."""
    calls = []
    real = users.display_name_of

    def spy(conn, actor, other):
        """Record the call and read the name."""
        calls.append((actor, other))
        return real(conn, actor, other)

    monkeypatch.setattr(users, "display_name_of", spy)
    clients = users.list_relationships(store_conn, world.COACH_A)
    assert [row["other_name"] for row in clients] == [world.SHARED, world.UNSHARED, world.ENDED]
    [coach] = users.list_relationships(store_conn, world.SHARED)
    assert coach["other_name"] == "Coach A"
    assert calls == [
        (world.COACH_A, world.SHARED),
        (world.COACH_A, world.UNSHARED),
        (world.COACH_A, world.ENDED),
        (world.SHARED, world.COACH_A),
    ]


def test_the_relationship_list_shows_status_and_the_scopes_on(store_conn, relationships):
    """Each row has its status; only an active relationship lists scopes (from open_shares)."""
    rows = {row["other_id"]: row for row in users.list_relationships(store_conn, world.COACH_A)}
    assert rows[world.SHARED]["status"] == "active"
    assert rows[world.SHARED]["scopes"] == ("nutrition", "training", "body")
    assert rows[world.UNSHARED]["scopes"] == ()
    assert rows[world.ENDED]["status"] == "ended"
    assert rows[world.ENDED]["scopes"] == ()
    assert rows[world.ENDED]["ended_at"] is not None
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], "training", False)
    [mine] = users.list_relationships(store_conn, world.SHARED)
    assert mine["scopes"] == ("nutrition", "body")
    assert _audit_rows(store_conn) == []


def test_an_ended_pair_that_starts_again_lists_scopes_only_on_the_active_row(
    store_conn, relationships
):
    """The old, ended relationship of the same pair never shows the new one's scopes."""
    rel = users.start_relationship(store_conn, world.COACH_A, world.ENDED)
    users.set_consent(store_conn, world.ENDED, rel, "body", True)
    rows = users.list_relationships(store_conn, world.ENDED)
    assert [(row["status"], row["scopes"]) for row in rows] == [
        ("ended", ()),
        ("active", ("body",)),
    ]


@pytest.mark.parametrize("user", [world.MISSING, None])
def test_the_relationship_list_of_a_missing_user(store_conn, relationships, user):
    """A missing user gets NotFound; an ID that is not text a value error."""
    with pytest.raises((access.NotFound, ValueError)):
        users.list_relationships(store_conn, user)


# --- T9.17: a coach's writes into a client's records -------------------------------------------

COACH_WRITE_CALLS = {
    "records.add_client_target": lambda conn, coach, client: records.add_client_target(
        conn,
        coach,
        client,
        kcal=2100.0,
        protein_g=170.0,
        carbs_g=200.0,
        fat_g=65.0,
        effective_from=world.DAY,
    ),
    "suggestions.add_client_suggestions": lambda conn, coach, client: (
        suggestions.add_client_suggestions(
            conn, coach, client, [suggestions.SuggestedFood("lunch", 1, "Oats", 80.0)]
        )
    ),
    "meal_plans.add_client_meal_plan": lambda conn, coach, client: meal_plans.add_client_meal_plan(
        conn,
        coach,
        client,
        [meal_plans.PlannedFood("lunch", 1, "Oats", 400.0, 1500.0, 50.0, 260.0, 26.0)],
    ),
    "food_requests.answer_food_request": lambda conn, coach, client: (
        food_requests.answer_food_request(
            conn, coach, _food_request_of(conn, client), reason="unclear"
        )
    ),
}
# The audit action each coach write leaves.
COACH_WRITE_ACTIONS = {
    "records.add_client_target": "target_set",
    "suggestions.add_client_suggestions": "suggestions_set",
    "meal_plans.add_client_meal_plan": "meal_plan_set",
    "food_requests.answer_food_request": "food_request_answered",
}
# An ID no request has: what the answer gets for a client who could have none.
NO_REQUEST = 999_999


def _food_request_of(conn, client):
    """Write a request of the client to their newest coach, under their newest nutrition consent."""
    # Test-only SQL, past the store's own checks, so the answer is refused by its own check and not
    # by a request the client could never have asked (an ended relationship, a share stopped). A
    # client with no nutrition consent gets a revoked one; a user who is no client gets no request.
    if access.role_of(conn, client) != "gymer":
        return NO_REQUEST
    relationship = conn.execute(
        "SELECT id, coach_id FROM coach_clients WHERE client_id = ? ORDER BY id DESC LIMIT 1",
        (client,),
    ).fetchone()
    if relationship is None:
        return NO_REQUEST
    now = values.utc_text()
    consent = conn.execute(
        "SELECT id FROM consents WHERE relationship_id = ? AND scope = 'nutrition'"
        " ORDER BY id DESC LIMIT 1",
        (relationship["id"],),
    ).fetchone()
    if consent is None:
        consent_id = conn.execute(
            "INSERT INTO consents (relationship_id, scope, granted_at, revoked_at)"
            " VALUES (?, 'nutrition', ?, ?)",
            (relationship["id"], now, now),
        ).lastrowid
    else:
        consent_id = consent["id"]
    return conn.execute(
        "INSERT INTO food_requests (client_id, coach_id, consent_id, name, note, created_at)"
        " VALUES (?, ?, ?, ?, NULL, ?)",
        (
            client,
            relationship["coach_id"],
            consent_id,
            crypto.seal(conn, "Pho", crypto.FOOD_REQUEST_NAME),
            now,
        ),
    ).lastrowid


def _target_count(conn):
    """Return the number of rows the coach writes add: targets, suggestions, plans and answers."""
    return sum(
        conn.execute(query).fetchone()[0]
        for query in (
            "SELECT count(*) FROM nutrition_targets",
            "SELECT count(*) FROM food_suggestion_lists",
            "SELECT count(*) FROM food_suggestion_items",
            "SELECT count(*) FROM meal_plans",
            "SELECT count(*) FROM meal_plan_items",
            "SELECT count(*) FROM food_request_answers",
        )
    )


def test_every_coach_write_has_a_call_here():
    """Each function of the coach-writes group is run by the tests below."""
    assert set(COACH_WRITE_CALLS) == set(COACH_WRITES) == set(COACH_WRITE_ACTIONS)


@pytest.mark.parametrize("write", COACH_WRITES)
@pytest.mark.parametrize("case", REFUSED)
def test_every_refused_pair_gives_not_found_and_writes_nothing(
    store_conn, relationships, write, case
):
    """A coach's write is refused where a read is: one NotFound, no row, no audit row."""
    actor, subject = REFUSED[case]
    before = _target_count(store_conn)
    with pytest.raises(access.NotFound) as caught:
        COACH_WRITE_CALLS[write](store_conn, actor, subject)
    assert type(caught.value) is access.NotFound
    assert str(caught.value) == "not found"
    assert _target_count(store_conn) == before
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("write", COACH_WRITES)
def test_a_coach_write_into_their_own_records_is_refused(store_conn, relationships, write):
    """authorise_read() is False for the coach's own ID, which the write refuses too."""
    before = _target_count(store_conn)
    with pytest.raises(access.NotFound):
        COACH_WRITE_CALLS[write](store_conn, world.COACH_A, world.COACH_A)
    assert _target_count(store_conn) == before
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("write", COACH_WRITES)
def test_a_coach_write_needs_its_scope_while_others_are_shared(store_conn, relationships, write):
    """A client sharing body and training but not the write's scope refuses it (AC-22)."""
    users.set_consent(
        store_conn, world.SHARED, relationships[world.SHARED], COACH_WRITES[write], False
    )
    before = _target_count(store_conn)
    with pytest.raises(access.NotFound):
        COACH_WRITE_CALLS[write](store_conn, world.COACH_A, world.SHARED)
    assert _target_count(store_conn) == before
    assert _audit_rows(store_conn) == []
    scope = COACH_WRITES[write]
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], scope, True)
    COACH_WRITE_CALLS[write](store_conn, world.COACH_A, world.SHARED)  # allowed once shared again
    [row] = _audit_rows(store_conn)
    assert row["action"] == COACH_WRITE_ACTIONS[write]


# --- The thread between a coach and a client (T11.3) ---------------------------------------------

# (actor, the gymer whose relationship is the thread): the two sides of every active relationship.
THREAD_SIDES = {
    "a coach, their client sharing everything": (world.COACH_A, world.SHARED),
    "a client sharing everything, their coach": (world.SHARED, world.SHARED),
    "a coach, their client sharing nothing": (world.COACH_A, world.UNSHARED),
    "a client sharing nothing, their coach": (world.UNSHARED, world.UNSHARED),
    "another coach, their client": (world.COACH_B, world.OTHERS),
    "that client, their coach": (world.OTHERS, world.OTHERS),
}
ENDED_SIDES = {
    "a former coach": (world.COACH_A, world.ENDED),
    "a former client": (world.ENDED, world.ENDED),
}
THREAD_STRANGERS = {
    "a stranger coach": (world.COACH_B, world.SHARED),
    "a stranger gymer": (world.UNSHARED, world.SHARED),
    "a former coach of another client": (world.COACH_A, world.OTHERS),
    "a former client on their coach's other thread": (world.ENDED, world.SHARED),
    "another coach's client on a thread of coach A": (world.OTHERS, world.UNSHARED),
    "a missing user": (world.MISSING, world.SHARED),
}
BAD_ACTORS = {"no text": None, "a number": 5, "empty": "", "too long": "x" * 1000}
BAD_THREADS = {
    "missing": 9999,
    "zero": 0,
    "negative": -1,
    "text": "1",
    "a bool": True,
    "a float": 1.0,
    "None": None,
}
TEXT = "CANARY-MESSAGE had oats and two eggs"


def _message_count(conn):
    """Return how many messages the store holds."""
    return conn.execute("SELECT count(*) FROM messages").fetchone()[0]


def _coach_of(gymer):
    """Return the coach of a gymer in the made-up world."""
    return world.COACH_B if gymer == world.OTHERS else world.COACH_A


@pytest.mark.parametrize("case", THREAD_SIDES)
def test_both_sides_of_an_active_relationship_write_and_read_the_thread(
    store_conn, relationships, case
):
    """Each side sends to its own thread and both read it, oldest first, with no audit row."""
    actor, gymer = THREAD_SIDES[case]
    thread = relationships[gymer]
    other = _coach_of(gymer) if actor == gymer else gymer
    first = messages.send_message(store_conn, actor, thread, TEXT)
    second = messages.send_message(store_conn, other, thread, "Ok!")
    for reader in (actor, other):
        found = messages.list_messages(store_conn, reader, thread)
        assert [(m["id"], m["sender_id"], m["text"]) for m in found] == [
            (first, actor, TEXT),
            (second, other, "Ok!"),
        ]
        assert all(m["relationship_id"] == thread for m in found)
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("case", ENDED_SIDES)
def test_after_the_end_both_sides_still_read_the_thread_but_nobody_writes(
    store_conn, relationships, case
):
    """A thread whose relationship ended is read-only: read by both sides, a send is NotFound."""
    actor, gymer = ENDED_SIDES[case]
    thread = relationships[gymer]
    # A message from before the end, written as the store held it then.
    store_conn.execute(
        "INSERT INTO messages (relationship_id, sender_id, text, created_at) VALUES (?, ?, ?, ?)",
        (
            thread,
            world.ENDED,
            crypto.seal(store_conn, TEXT, crypto.MESSAGE_TEXT),
            "2026-10-26T09:00:00+00:00",
        ),
    )
    assert [m["text"] for m in messages.list_messages(store_conn, actor, thread)] == [TEXT]
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.send_message(store_conn, actor, thread, "Still there?")
    assert _message_count(store_conn) == 1
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("case", THREAD_STRANGERS)
def test_anyone_else_gets_the_same_not_found_and_writes_nothing(store_conn, relationships, case):
    """A stranger, a side of another relationship or a missing user can neither read nor send."""
    actor, gymer = THREAD_STRANGERS[case]
    thread = relationships[gymer]
    messages.send_message(store_conn, gymer, thread, TEXT)
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.list_messages(store_conn, actor, thread)
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.send_message(store_conn, actor, thread, "Hello")
    assert _message_count(store_conn) == 1
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("bad", BAD_ACTORS.values(), ids=BAD_ACTORS)
def test_an_actor_that_is_not_a_user_id_gets_not_found(store_conn, relationships, bad):
    """A malformed acting user is the same NotFound as a stranger, for a read and a send."""
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.list_messages(store_conn, bad, relationships[world.SHARED])
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.send_message(store_conn, bad, relationships[world.SHARED], "Hello")
    assert _message_count(store_conn) == 0


@pytest.mark.parametrize("bad", BAD_THREADS.values(), ids=BAD_THREADS)
def test_a_thread_that_is_not_a_relationship_id_gets_not_found(store_conn, relationships, bad):
    """A missing or malformed thread ID is the same NotFound, for a read and a send."""
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.list_messages(store_conn, world.COACH_A, bad)
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.send_message(store_conn, world.COACH_A, bad, "Hello")
    assert _message_count(store_conn) == 0


def test_a_pair_that_connects_again_gets_a_new_thread_and_keeps_the_old_one_read_only(
    store_conn, relationships
):
    """A new relationship is a new thread; the ended one is still read by both, never written."""
    old = relationships[world.ENDED]
    new = users.start_relationship(store_conn, world.COACH_A, world.ENDED)
    messages.send_message(store_conn, world.ENDED, new, TEXT)
    assert messages.list_messages(store_conn, world.COACH_A, old) == []
    assert [m["text"] for m in messages.list_messages(store_conn, world.COACH_A, new)] == [TEXT]
    with pytest.raises(access.NotFound):
        messages.send_message(store_conn, world.COACH_A, old, "Old thread")


def test_a_read_after_an_id_returns_only_the_later_messages(store_conn, relationships):
    """after_id gives the messages a page has not shown yet (a reconnect, T11.4a)."""
    thread = relationships[world.SHARED]
    ids = [messages.send_message(store_conn, world.SHARED, thread, f"m{n}") for n in range(3)]
    later = messages.list_messages(store_conn, world.COACH_A, thread, after_id=ids[0])
    assert [m["id"] for m in later] == ids[1:]
    assert messages.list_messages(store_conn, world.COACH_A, thread, after_id=ids[2]) == []


def test_a_read_with_a_limit_returns_the_oldest_later_messages_first(store_conn, relationships):
    """limit bounds a batch (the chat socket's catch-up, T11.4a); the next batch starts after it."""
    thread = relationships[world.SHARED]
    ids = [messages.send_message(store_conn, world.SHARED, thread, f"m{n}") for n in range(5)]
    first = messages.list_messages(store_conn, world.COACH_A, thread, limit=2)
    assert [m["id"] for m in first] == ids[:2]
    rest = messages.list_messages(store_conn, world.COACH_A, thread, after_id=ids[1], limit=10)
    assert [m["id"] for m in rest] == ids[2:]


@pytest.mark.parametrize("bad", [0, -1, "2", True, 1.5])
def test_limit_must_be_a_positive_whole_number(store_conn, relationships, bad):
    """A bad limit is refused by name, before anything is read."""
    with pytest.raises(values.StoreValueError, match="limit"):
        messages.list_messages(store_conn, world.COACH_A, relationships[world.SHARED], limit=bad)


def test_a_limit_never_lets_a_stranger_read(store_conn, relationships):
    """With a limit, the side check still runs: a stranger gets NotFound."""
    with pytest.raises(access.NotFound):
        messages.list_messages(store_conn, world.COACH_B, relationships[world.SHARED], limit=1)


@pytest.mark.parametrize("bad", [-1, "1", True, 1.5, None])
def test_after_id_must_be_a_whole_number(store_conn, relationships, bad):
    """A bad after_id is refused by name, before anything is read."""
    with pytest.raises(values.StoreValueError, match="after_id"):
        messages.list_messages(store_conn, world.COACH_A, relationships[world.SHARED], after_id=bad)


def test_a_message_up_to_the_configured_length_is_stored(store_conn, relationships):
    """The longest message config allows is stored whole."""
    text = "x" * config.MESSAGE_MAX_CHARS
    messages.send_message(store_conn, world.SHARED, relationships[world.SHARED], text)
    found = messages.list_messages(store_conn, world.SHARED, relationships[world.SHARED])
    assert [m["text"] for m in found] == [text]


@pytest.mark.parametrize(
    "bad",
    ["", "   \n", None, 42, "CANARY-LONG " + "x" * config.MESSAGE_MAX_CHARS, "CANARY \ud800"],
)
def test_a_bad_message_is_refused_by_name_and_nothing_is_written(store_conn, relationships, bad):
    """Empty, blank, non-text, too long or unencodable text is refused; the error names no value."""
    with pytest.raises(values.StoreValueError) as raised:
        messages.send_message(store_conn, world.SHARED, relationships[world.SHARED], bad)
    assert "text" in str(raised.value) and "CANARY" not in str(raised.value)
    assert _message_count(store_conn) == 0


def test_a_coach_s_message_from_an_ai_draft_keeps_the_flag(store_conn, relationships):
    """The coach's message sent from an approved draft is flagged; one typed alone is not."""
    thread = relationships[world.SHARED]
    messages.send_message(store_conn, world.COACH_A, thread, "Typed.")
    messages.send_message(
        store_conn, world.COACH_A, thread, TEXT, from_ai_draft=True, prompt_version="0123456789ab"
    )
    found = messages.list_messages(store_conn, world.SHARED, thread)
    assert [(m["text"], m["from_ai_draft"]) for m in found] == [("Typed.", 0), (TEXT, 1)]


@pytest.mark.parametrize(
    ("flag", "version"),
    [(True, None), (True, "unknown"), (True, "0123456789AB"), (False, "0123456789ab")],
)
def test_a_message_s_prompt_version_comes_with_the_flag_and_only_then(
    store_conn, relationships, flag, version
):
    """A flagged message names a valid version and a typed one none (T11.63); else nothing."""
    with pytest.raises(values.StoreValueError, match="prompt_version"):
        messages.send_message(
            store_conn,
            world.COACH_A,
            relationships[world.SHARED],
            TEXT,
            from_ai_draft=flag,
            prompt_version=version,
        )
    assert _message_count(store_conn) == 0


def test_the_client_cannot_send_a_flagged_message(store_conn, relationships):
    """The flag is the coach's only: from the client it is NotFound and writes nothing."""
    with pytest.raises(access.NotFound, match="^not found$"):
        messages.send_message(
            store_conn,
            world.SHARED,
            relationships[world.SHARED],
            TEXT,
            from_ai_draft=True,
            prompt_version="0123456789ab",
        )
    assert _message_count(store_conn) == 0


@pytest.mark.parametrize("bad", [1, "yes", None])
def test_the_flag_must_be_a_boolean(store_conn, relationships, bad):
    """Anything but True or False is refused by name before anything is written."""
    with pytest.raises(values.StoreValueError, match="from_ai_draft"):
        messages.send_message(
            store_conn,
            world.COACH_A,
            relationships[world.SHARED],
            TEXT,
            from_ai_draft=bad,
            prompt_version="0123456789ab",
        )
    assert _message_count(store_conn) == 0


def test_a_message_sent_at_a_given_time_keeps_it_as_utc(store_conn, relationships):
    """The demo seed's time (T11.14) is stored as UTC text; without one the clock's is."""
    thread = relationships[world.SHARED]
    moment = datetime(2026, 11, 23, 8, 0, tzinfo=UTC)
    messages.send_message(store_conn, world.SHARED, thread, TEXT, sent_at=moment)
    messages.send_message(store_conn, world.SHARED, thread, "Now.")
    first, second = messages.list_messages(store_conn, world.SHARED, thread)
    assert first["created_at"] == "2026-11-23T08:00:00+00:00"
    assert second["created_at"] > first["created_at"]


def test_a_naive_sent_at_is_refused_and_nothing_is_written(store_conn, relationships):
    """A time with no zone could be any zone, so it is refused before the write."""
    thread = relationships[world.SHARED]
    with pytest.raises(values.StoreValueError, match="moment"):
        messages.send_message(store_conn, world.SHARED, thread, TEXT, sent_at=datetime(2026, 1, 1))
    assert _message_count(store_conn) == 0


def test_the_chat_socket_never_passes_a_sent_time():
    """Only the demo seed sets a message's time; a live message always gets the server's."""
    source = (config.PROJECT_ROOT / "src" / "realtime" / "app.py").read_text(encoding="utf-8")
    assert "send_message(" in source and "sent_at" not in source
    # No other caller in the app passes one either: only the seed and the store name it.
    allowed = {Path("src/demo.py"), Path("src/store/messages.py")}
    found = [
        path.relative_to(config.PROJECT_ROOT)
        for folder in ("src", "views")
        for path in (config.PROJECT_ROOT / folder).rglob("*.py")
        if "sent_at" in path.read_text(encoding="utf-8")
    ]
    assert found and set(found) <= allowed, found


def test_a_message_is_never_changed_in_place(store_conn, relationships):
    """The table's trigger refuses an UPDATE, so a sent message stays as it was sent."""
    messages.send_message(store_conn, world.SHARED, relationships[world.SHARED], TEXT)
    with pytest.raises(sqlite3.IntegrityError, match="never changed in place"):
        store_conn.execute("UPDATE messages SET text = 'changed'")


# --- The coach's recipes and the clients' ratings (T11.8) ----------------------------------------

OATS = recipes.Ingredient(123, "Oats, rolled", 80.0, 304.8, 10.6, 54.1, 5.2, 8.0)
# Users who read coach A's recipes: the coach and the clients connected with them now (sharing or
# not); everyone else reads none, or gets NotFound when they are not a user.
RECIPE_READERS = {
    "the coach": world.COACH_A,
    "a client sharing everything": world.SHARED,
    "a client sharing nothing": world.UNSHARED,
}
RECIPE_NON_READERS = {
    "a former client": world.ENDED,
    "another coach's client": world.OTHERS,
    "another coach": world.COACH_B,
}
# Who may not edit or delete coach A's recipe: every case is the same NotFound.
RECIPE_NON_WRITERS = {
    "another coach": world.COACH_B,
    "a client": world.SHARED,
    "a missing user": world.MISSING,
    "an ID that is not text": None,
}
# Who may not log or rate coach A's recipe.
RECIPE_NON_RATERS = {
    "a former client": world.ENDED,
    "another coach's client": world.OTHERS,
    "the coach": world.COACH_A,
    "another coach": world.COACH_B,
    "a missing user": world.MISSING,
}


def _recipe(conn, coach=world.COACH_A):
    """Save a one-food recipe as the coach; return its ID."""
    return recipes.save_recipe(
        conn, coach, None, name="Overnight oats", steps="Soak overnight.", ingredients=[OATS]
    )


def _log(conn, gymer, recipe_id):
    """Log the recipe for the gymer at its own grams; return the new items' IDs."""
    return records.add_recipe_items(
        conn, gymer, recipe_id, consumed_on=world.DAY, meal="breakfast", factor=1.0
    )


def _rows(conn, table):
    """Return how many rows a table holds (test-only SQL with the test's own table names)."""
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


@pytest.mark.parametrize("case", RECIPE_READERS)
def test_the_coach_and_their_current_clients_read_the_recipes_with_no_audit(
    store_conn, relationships, case
):
    """The coach and every current client, sharing or not, read the recipe; nothing is audited."""
    recipe_id = _recipe(store_conn)
    found = recipes.list_recipes(store_conn, RECIPE_READERS[case])
    assert [(r["id"], r["name"]) for r in found] == [(recipe_id, "Overnight oats")]
    assert _audit_rows(store_conn) == []


@pytest.mark.parametrize("case", RECIPE_NON_READERS)
def test_anyone_else_reads_none_of_the_coach_s_recipes(store_conn, relationships, case):
    """A former client, another coach's client and another coach see none of coach A's recipes."""
    _recipe(store_conn)
    assert recipes.list_recipes(store_conn, RECIPE_NON_READERS[case]) == []


@pytest.mark.parametrize("bad", [world.MISSING, None, 5, ""])
def test_a_reader_that_is_not_a_user_gets_not_found(store_conn, relationships, bad):
    """A missing user or a value that is not an ID gets NotFound."""
    with pytest.raises(access.NotFound):
        recipes.list_recipes(store_conn, bad)


@pytest.mark.parametrize("case", RECIPE_NON_WRITERS)
def test_only_the_recipe_s_coach_edits_or_deletes_it(store_conn, relationships, case):
    """Everyone else gets the same NotFound and writes nothing, the recipe left as it was."""
    recipe_id = _recipe(store_conn)
    actor = RECIPE_NON_WRITERS[case]
    tables = ("recipes", "recipe_versions", "recipe_ingredients")
    before = [_rows(store_conn, table) for table in tables]
    with pytest.raises(access.NotFound):
        recipes.save_recipe(
            store_conn, actor, recipe_id, name="Changed", steps="Changed.", ingredients=[OATS]
        )
    with pytest.raises(access.NotFound):
        recipes.delete_recipe(store_conn, actor, recipe_id)
    assert [_rows(store_conn, table) for table in tables] == before


@pytest.mark.parametrize("actor", [world.SHARED, world.MISSING, None])
def test_only_a_coach_writes_a_new_recipe(store_conn, relationships, actor):
    """A gymer, a missing user or a value that is not an ID gets NotFound and writes nothing."""
    with pytest.raises(access.NotFound):
        _recipe(store_conn, actor)
    assert _rows(store_conn, "recipes") == 0


@pytest.mark.parametrize("case", RECIPE_NON_RATERS)
def test_anyone_but_a_current_client_gets_not_found_and_writes_nothing(
    store_conn, relationships, case
):
    """Logging and rating coach A's recipe is refused alike, with no meal item and no rating."""
    recipe_id = _recipe(store_conn)
    actor = RECIPE_NON_RATERS[case]
    meals = _rows(store_conn, "meal_items")
    with pytest.raises(access.NotFound):
        _log(store_conn, actor, recipe_id)
    with pytest.raises(access.NotFound):
        ratings.rate_recipe(store_conn, actor, recipe_id, 5)
    assert ratings.can_rate(store_conn, actor, recipe_id) is False
    assert _rows(store_conn, "meal_items") == meals
    assert _rows(store_conn, "recipe_ratings") == 0


def test_a_former_client_who_logged_it_may_rate_it_no_more(store_conn, relationships):
    """A client who logged the recipe and then ended the relationship gets NotFound."""
    recipe_id = _recipe(store_conn)
    _log(store_conn, world.SHARED, recipe_id)
    users.end_relationship(store_conn, world.SHARED, relationships[world.SHARED])
    with pytest.raises(access.NotFound):
        ratings.rate_recipe(store_conn, world.SHARED, recipe_id, 4)
    assert _rows(store_conn, "recipe_ratings") == 0


def test_a_current_client_who_has_not_logged_it_gets_not_found(store_conn, relationships):
    """Reading a recipe is not enough: only a client who logged its dish rates it."""
    recipe_id = _recipe(store_conn)
    assert ratings.can_rate(store_conn, world.SHARED, recipe_id) is False
    with pytest.raises(access.NotFound):
        ratings.rate_recipe(store_conn, world.SHARED, recipe_id, 4)
    assert _rows(store_conn, "recipe_ratings") == 0


@pytest.mark.parametrize("bad", [9999, 0, -1, "1", True, 1.0, None])
def test_a_recipe_that_is_not_one_gets_not_found(store_conn, relationships, bad):
    """A missing recipe or a value that is not a row ID is refused alike."""
    with pytest.raises(access.NotFound):
        _log(store_conn, world.SHARED, bad)
    with pytest.raises(access.NotFound):
        ratings.rate_recipe(store_conn, world.SHARED, bad, 4)
    with pytest.raises(access.NotFound):
        recipes.delete_recipe(store_conn, world.COACH_A, bad)
    if bad is None:
        return  # save_recipe() takes None for a new recipe
    with pytest.raises(access.NotFound):
        recipes.save_recipe(
            store_conn, world.COACH_A, bad, name="X", steps="Y.", ingredients=[OATS]
        )


def test_a_mark_whose_recipe_is_gone_allows_no_rating(store_conn, relationships):
    """After the coach deletes the recipe, the logged meal stays marked but rates nothing."""
    recipe_id = _recipe(store_conn)
    _log(store_conn, world.SHARED, recipe_id)
    recipes.delete_recipe(store_conn, world.COACH_A, recipe_id)
    items = records.list_meal_items(store_conn, world.SHARED, world.SHARED)
    assert [item["from_recipe"] for item in items].count(recipe_id) == 1
    assert ratings.can_rate(store_conn, world.SHARED, recipe_id) is False
    with pytest.raises(access.NotFound):
        ratings.rate_recipe(store_conn, world.SHARED, recipe_id, 4)


@pytest.mark.parametrize("actor", [world.SHARED, world.MISSING, None])
def test_only_a_coach_reads_rating_summaries(store_conn, relationships, actor):
    """A gymer, a missing user or a value that is not an ID gets NotFound."""
    with pytest.raises(access.NotFound):
        ratings.rating_summaries(store_conn, actor)


@pytest.mark.parametrize("actor", [world.COACH_A, world.MISSING, None, 7])
def test_only_a_gymer_reads_the_clients_rating_summaries(store_conn, relationships, actor):
    """A coach, a missing user or a value that is not an ID gets NotFound (T11.29)."""
    with pytest.raises(access.NotFound):
        ratings.client_rating_summaries(store_conn, actor)


# --- The coach's AI reads a thread (T11.6a) -----------------------------------------------------

AI_VERSION = "0123456789ab"
WEEK = (
    datetime(2026, 11, 23, tzinfo=UTC),
    datetime(2026, 11, 30, tzinfo=UTC),
)


def _give_chat(conn, gymer, thread, use="chat", version=AI_VERSION):
    """Switch a use of the gymer's consent (b) on for this relationship."""
    ai_consents.give(conn, gymer, "coach_thread", version, thread, use)


def _ai_read(conn, coach, gymer, use="chat", version=AI_VERSION, limit=50):
    """Read the week's thread as the coach's AI."""
    return messages.thread_for_coach_ai(
        conn, coach, gymer, use, version, start=WEEK[0], end=WEEK[1], limit=limit
    )


def _sent(conn, thread, sender, text, when):
    """Store a message as sent at a given time (UTC text)."""
    conn.execute(
        "INSERT INTO messages (relationship_id, sender_id, text, created_at) VALUES (?, ?, ?, ?)",
        (thread, sender, crypto.seal(conn, text, crypto.MESSAGE_TEXT), when),
    )


def test_the_coachs_ai_reads_the_weeks_thread_with_the_chat_use_on(store_conn, relationships):
    """Both sides' messages of the week, oldest first, the newest `limit` kept, no audit row."""
    thread = relationships[world.SHARED]
    _give_chat(store_conn, world.SHARED, thread)
    _sent(store_conn, thread, world.SHARED, "before the week", "2026-11-22T22:59:59+00:00")
    _sent(store_conn, thread, world.SHARED, "m1", "2026-11-23T08:00:00+00:00")
    _sent(store_conn, thread, world.COACH_A, "m2", "2026-11-24T08:00:00+00:00")
    _sent(store_conn, thread, world.SHARED, "m3", "2026-11-29T22:59:59+00:00")
    _sent(store_conn, thread, world.SHARED, "after the week", "2026-11-30T00:00:00+00:00")
    found = _ai_read(store_conn, world.COACH_A, world.SHARED)
    assert [(m["sender_id"], m["text"]) for m in found] == [
        (world.SHARED, "m1"),
        (world.COACH_A, "m2"),
        (world.SHARED, "m3"),
    ]
    newest = _ai_read(store_conn, world.COACH_A, world.SHARED, limit=2)
    assert [m["text"] for m in newest] == ["m2", "m3"]
    assert messages.is_open_for_coach_ai(
        store_conn, world.COACH_A, world.SHARED, "chat", AI_VERSION
    )
    assert _audit_rows(store_conn) == []


AI_REFUSED = {
    "no consent (b)": dict(give=False),
    "another use on": dict(use_given="reply"),
    "an older text": dict(version_given="ba9876543210"),
    "a stranger coach": dict(coach=world.COACH_B),
    "the client as reader": dict(coach=world.SHARED),
    "a missing client": dict(gymer=world.MISSING),
    "a malformed coach": dict(coach=""),
    "an unknown use": dict(use="summary"),
}


@pytest.mark.parametrize("case", AI_REFUSED)
def test_every_refused_ai_read_is_the_same_not_found_with_no_audit(store_conn, relationships, case):
    """No consent, another use, an older text, a stranger or a bad value: one NotFound."""
    options = AI_REFUSED[case]
    thread = relationships[world.SHARED]
    if options.get("give", True):
        _give_chat(
            store_conn,
            world.SHARED,
            thread,
            options.get("use_given", "chat"),
            options.get("version_given", AI_VERSION),
        )
    _sent(store_conn, thread, world.SHARED, TEXT, "2026-11-24T08:00:00+00:00")
    coach = options.get("coach", world.COACH_A)
    gymer = options.get("gymer", world.SHARED)
    use = options.get("use", "chat")
    with pytest.raises(access.NotFound, match="^not found$"):
        _ai_read(store_conn, coach, gymer, use)
    assert not messages.is_open_for_coach_ai(store_conn, coach, gymer, use, AI_VERSION)
    assert _audit_rows(store_conn) == []


def test_an_ended_relationship_and_a_new_coach_get_no_ai_read(store_conn, relationships):
    """After the end the former coach's AI reads nothing; a (b) given to them is no consent now."""
    thread = relationships[world.SHARED]
    _give_chat(store_conn, world.SHARED, thread)
    _sent(store_conn, thread, world.SHARED, TEXT, "2026-11-24T08:00:00+00:00")
    users.end_relationship(store_conn, world.SHARED, thread)
    with pytest.raises(access.NotFound):
        _ai_read(store_conn, world.COACH_A, world.SHARED)
    assert not messages.is_open_for_coach_ai(
        store_conn, world.COACH_A, world.SHARED, "chat", AI_VERSION
    )
    # The same coach again: a new relationship needs a new consent (b).
    new = users.start_relationship(store_conn, world.COACH_A, world.SHARED)
    _sent(store_conn, new, world.SHARED, TEXT, "2026-11-24T09:00:00+00:00")
    with pytest.raises(access.NotFound):
        _ai_read(store_conn, world.COACH_A, world.SHARED)
    _give_chat(store_conn, world.SHARED, new)
    assert [m["text"] for m in _ai_read(store_conn, world.COACH_A, world.SHARED)] == [TEXT]


# --- The weekly review reads the client's own messages (T11.14) ---------------------------------


def _client_read(conn, coach, gymer, use="review", version=AI_VERSION, limit=50):
    """Read the week's messages of the client only, as the weekly review's AI."""
    return messages.client_messages_for_coach_ai(
        conn, coach, gymer, use, version, start=WEEK[0], end=WEEK[1], limit=limit
    )


def test_the_review_reads_only_the_clients_own_messages_of_the_week(store_conn, relationships):
    """The coach's messages never come back; the window and the limit hold; no audit row."""
    thread = relationships[world.SHARED]
    _give_chat(store_conn, world.SHARED, thread, "review")
    _sent(store_conn, thread, world.SHARED, "before the week", "2026-11-22T22:59:59+00:00")
    _sent(store_conn, thread, world.SHARED, "m1", "2026-11-23T08:00:00+00:00")
    _sent(store_conn, thread, world.COACH_A, "CANARY-COACH advice", "2026-11-24T08:00:00+00:00")
    _sent(store_conn, thread, world.SHARED, "m3", "2026-11-25T08:00:00+00:00")
    _sent(store_conn, thread, world.SHARED, "m4", "2026-11-29T22:59:59+00:00")
    _sent(store_conn, thread, world.SHARED, "after the week", "2026-11-30T00:00:00+00:00")
    found = _client_read(store_conn, world.COACH_A, world.SHARED)
    assert [(m["sender_id"], m["text"]) for m in found] == [
        (world.SHARED, "m1"),
        (world.SHARED, "m3"),
        (world.SHARED, "m4"),
    ]
    # The limit counts the client's messages only, the newest kept.
    newest = _client_read(store_conn, world.COACH_A, world.SHARED, limit=2)
    assert [m["text"] for m in newest] == ["m3", "m4"]
    assert _audit_rows(store_conn) == []


CLIENT_READ_REFUSED = {
    **AI_REFUSED,
    "the chat use on, not review": dict(use_given="chat"),
}


@pytest.mark.parametrize("case", CLIENT_READ_REFUSED)
def test_every_refused_client_read_is_the_same_not_found(store_conn, relationships, case):
    """No review use, another use, an older text, a stranger or a bad value: one NotFound."""
    options = CLIENT_READ_REFUSED[case]
    thread = relationships[world.SHARED]
    if options.get("give", True):
        _give_chat(
            store_conn,
            world.SHARED,
            thread,
            options.get("use_given", "review"),
            options.get("version_given", AI_VERSION),
        )
    _sent(store_conn, thread, world.SHARED, TEXT, "2026-11-24T08:00:00+00:00")
    with pytest.raises(access.NotFound, match="^not found$"):
        _client_read(
            store_conn,
            options.get("coach", world.COACH_A),
            options.get("gymer", world.SHARED),
            options.get("use", "review"),
        )
    assert _audit_rows(store_conn) == []


def test_an_ended_relationship_or_a_withdrawn_use_reads_no_client_message(
    store_conn, relationships
):
    """Withdrawing the review use, or ending the coaching, refuses the next read."""
    thread = relationships[world.SHARED]
    _give_chat(store_conn, world.SHARED, thread, "review")
    _sent(store_conn, thread, world.SHARED, TEXT, "2026-11-24T08:00:00+00:00")
    assert [m["text"] for m in _client_read(store_conn, world.COACH_A, world.SHARED)] == [TEXT]
    ai_consents.withdraw(store_conn, world.SHARED, "coach_thread", thread, "review")
    with pytest.raises(access.NotFound):
        _client_read(store_conn, world.COACH_A, world.SHARED)
    _give_chat(store_conn, world.SHARED, thread, "review")
    users.end_relationship(store_conn, world.SHARED, thread)
    with pytest.raises(access.NotFound):
        _client_read(store_conn, world.COACH_A, world.SHARED)
