"""A food the table lacks: the gymer's request and the coach's answer in the store (T11.21)."""

import json

import pytest

from src import config, metrics
from src import recipes as recipe_service
from src.store import access, food_requests, my_data, recipes, users, values
from tests import store_world as world

NAME = "CANARY-FOOD Pho bo"
NOTE = "CANARY-NOTE from the corner shop"
OATS = recipes.Ingredient(1001, "Oats, rolled", 80.0, 304.8, 10.6, 54.1, 5.2, 8.0)


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store and return its relationship IDs."""
    return world.build(store_conn)


def _recipe(conn, coach=world.COACH_A, name="Pho with USDA foods"):
    """Save a recipe as the coach; return its ID."""
    return recipes.save_recipe(conn, coach, None, name=name, steps="Simmer.", ingredients=[OATS])


def _ask(conn, gymer=world.SHARED, name=NAME, note=NOTE):
    """Ask the gymer's coach for a food; return the request's ID."""
    return food_requests.ask_food_request(conn, gymer, name, note)


def _rows(conn, table):
    """Return every row of a table as a dict."""
    rows = conn.execute(f"SELECT * FROM {table} ORDER BY id")
    return [world.opened(conn, table, row) for row in rows]


def _audit(conn):
    """Return every audit row as a dict."""
    return _rows(conn, "audit_log")


def _gymer_view(conn, gymer=world.SHARED):
    """Return the gymer's own requests."""
    return food_requests.list_food_requests(conn, gymer, gymer)


def _stop_nutrition(conn, relationships, gymer=world.SHARED):
    """Stop sharing nutrition with the coach."""
    users.set_consent(conn, gymer, relationships[gymer], "nutrition", False)


def test_a_sharing_gymer_asks_and_only_the_name_and_note_are_stored(store_conn, relationships):
    """The request holds the gymer, their coach, the consent, the name, the note and the time."""
    assert food_requests.can_ask(store_conn, world.SHARED)
    request_id = _ask(store_conn, name=f"  {NAME}  ", note=f" {NOTE} ")
    [row] = _rows(store_conn, "food_requests")
    assert row["id"] == request_id
    assert (row["client_id"], row["coach_id"], row["name"], row["note"]) == (
        world.SHARED,
        world.COACH_A,
        NAME,
        NOTE,
    )
    assert set(row) == {"id", "client_id", "coach_id", "consent_id", "name", "note", "created_at"}
    # Asking reads nothing of another user: no audit row.
    assert _audit(store_conn) == []
    [mine] = _gymer_view(store_conn)
    assert (mine["status"], mine["name"], mine["recipe_name"]) == ("open", NAME, None)


def test_an_empty_note_is_stored_as_none(store_conn, relationships):
    """A note of spaces only is no note."""
    _ask(store_conn, note="   ")
    assert _rows(store_conn, "food_requests")[0]["note"] is None


@pytest.mark.parametrize(
    "user", [world.UNSHARED, world.ENDED, world.COACH_A, world.MISSING, None, 5]
)
def test_no_coach_or_no_nutrition_share_cannot_ask(store_conn, relationships, user):
    """A gymer with no current coach sharing nutrition, a coach or no user gets NotFound."""
    assert not food_requests.can_ask(store_conn, user)
    with pytest.raises(access.NotFound):
        food_requests.ask_food_request(store_conn, user, NAME)
    assert _rows(store_conn, "food_requests") == []


def test_a_gymer_who_shares_only_other_scopes_cannot_ask(store_conn, relationships):
    """Body and training shared but not nutrition: no request."""
    _stop_nutrition(store_conn, relationships)
    assert not food_requests.can_ask(store_conn, world.SHARED)
    with pytest.raises(access.NotFound):
        _ask(store_conn)


@pytest.mark.parametrize(
    ("name", "note"),
    [
        ("", None),
        ("   ", None),
        ("x" * (config.FOOD_REQUEST_NAME_MAX_CHARS + 1), None),
        ("two\nlines", None),
        ("two\rlines", None),
        ("two\vlines", None),
        ("two\flines", None),
        ("two\u2028lines", None),
        ("two\u2029lines", None),
        ("two\x85lines", None),
        (5, None),
        (None, None),
        ("Pho", "x" * (config.FOOD_REQUEST_NOTE_MAX_CHARS + 1)),
        ("Pho", 7),
    ],
)
def test_a_bad_name_or_note_is_refused_before_writing(store_conn, relationships, name, note):
    """The name is one line within its limit; the note within its own; nothing else is stored."""
    with pytest.raises(values.StoreValueError):
        food_requests.ask_food_request(store_conn, world.SHARED, name, note)
    assert _rows(store_conn, "food_requests") == []


def test_the_longest_name_and_note_are_kept(store_conn, relationships):
    """The limits themselves are allowed."""
    name = "n" * config.FOOD_REQUEST_NAME_MAX_CHARS
    note = "m" * config.FOOD_REQUEST_NOTE_MAX_CHARS
    _ask(store_conn, name=name, note=note)
    row = _rows(store_conn, "food_requests")[0]
    assert (row["name"], row["note"]) == (name, note)


def test_a_gymer_has_at_most_the_open_requests_config_allows(
    store_conn, relationships, monkeypatch
):
    """The next request is refused at the limit; an answered one no longer counts."""
    monkeypatch.setattr(config, "FOOD_REQUEST_MAX_OPEN", 2)
    first = _ask(store_conn, name="one")
    _ask(store_conn, name="two")
    with pytest.raises(food_requests.TooManyOpen):
        _ask(store_conn, name="three")
    food_requests.answer_food_request(store_conn, world.COACH_A, first, reason="unclear")
    _ask(store_conn, name="three")
    assert len(_rows(store_conn, "food_requests")) == 3


def test_the_coach_reads_the_client_s_requests_with_one_audit_row_without_values(
    store_conn, relationships
):
    """A coach's read goes through authorised_read for nutrition and leaves a read row."""
    _ask(store_conn)
    [seen] = food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED)
    assert (seen["name"], seen["note"], seen["status"]) == (NAME, NOTE, "open")
    [row] = _audit(store_conn)
    assert (row["actor_id"], row["subject_id"], row["action"], row["resource_type"]) == (
        world.COACH_A,
        world.SHARED,
        "read",
        "food_requests",
    )
    assert "CANARY" not in json.dumps(row)


def test_the_coach_s_own_list_holds_every_client_s_requests_audited_per_client(
    store_conn, relationships
):
    """A coach reading their own list gets the requests of every client, one read row each."""
    _ask(store_conn)
    found = food_requests.list_food_requests(store_conn, world.COACH_A, world.COACH_A)
    assert [row["client_id"] for row in found] == [world.SHARED]
    assert [row["subject_id"] for row in _audit(store_conn)] == [world.SHARED]
    assert food_requests.list_food_requests(store_conn, world.COACH_B, world.COACH_B) == []


def test_the_coach_answers_with_their_own_recipe_and_an_audit_row_without_values(
    store_conn, relationships
):
    """The answer links the recipe; the audit row names the action, the client and the answer."""
    recipe_id = _recipe(store_conn)
    request_id = _ask(store_conn)
    answer_id = food_requests.answer_food_request(
        store_conn, world.COACH_A, request_id, recipe_id=recipe_id
    )
    [answer] = _rows(store_conn, "food_request_answers")
    assert (answer["id"], answer["recipe_id"], answer["reason"]) == (answer_id, recipe_id, None)
    [row] = _audit(store_conn)
    assert (row["action"], row["subject_id"], row["resource_id"]) == (
        "food_request_answered",
        world.SHARED,
        answer_id,
    )
    assert "CANARY" not in json.dumps(row)
    [mine] = _gymer_view(store_conn)
    assert (mine["status"], mine["recipe_id"], mine["recipe_name"]) == (
        "answered",
        recipe_id,
        "Pho with USDA foods",
    )
    [seen] = food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED)
    assert (seen["status"], seen["recipe_name"]) == ("answered", "Pho with USDA foods")


@pytest.mark.parametrize("reason", config.FOOD_REQUEST_REASONS)
def test_the_coach_closes_a_request_with_a_reason_from_the_list(store_conn, relationships, reason):
    """A closed request shows the coach's reason and no recipe."""
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason=reason)
    [mine] = _gymer_view(store_conn)
    assert (mine["status"], mine["reason"], mine["recipe_id"]) == ("closed_by_coach", reason, None)


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"recipe_id": 1, "reason": "unclear"},
        {"reason": "too hard"},
        {"reason": None, "recipe_id": None},
    ],
)
def test_an_answer_is_one_recipe_or_one_reason(store_conn, relationships, answer):
    """Neither, both or a reason off the list is refused, and nothing is written."""
    request_id = _ask(store_conn)
    with pytest.raises(values.StoreValueError):
        food_requests.answer_food_request(store_conn, world.COACH_A, request_id, **answer)
    assert _rows(store_conn, "food_request_answers") == []
    assert _audit(store_conn) == []


@pytest.mark.parametrize("recipe", ["another coach's", "missing", "not an ID"])
def test_a_recipe_that_is_not_the_coach_s_own_is_not_found(store_conn, relationships, recipe):
    """Only the request's coach's own recipe may be linked."""
    other = _recipe(store_conn, coach=world.COACH_B)
    recipe_id = {"another coach's": other, "missing": 999, "not an ID": "1"}[recipe]
    request_id = _ask(store_conn)
    with pytest.raises(access.NotFound):
        food_requests.answer_food_request(
            store_conn, world.COACH_A, request_id, recipe_id=recipe_id
        )
    assert _rows(store_conn, "food_request_answers") == []


def test_a_second_answer_is_refused(store_conn, relationships):
    """A request answered in another tab keeps its first answer."""
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="in_table")
    with pytest.raises(food_requests.AlreadyAnswered):
        food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="unclear")
    assert len(_rows(store_conn, "food_request_answers")) == 1


@pytest.mark.parametrize("actor", [world.COACH_B, world.SHARED, world.MISSING, None])
def test_anyone_but_the_request_s_coach_gets_not_found(store_conn, relationships, actor):
    """Another coach, the gymer or no user cannot answer; nothing is written."""
    request_id = _ask(store_conn)
    with pytest.raises(access.NotFound):
        food_requests.answer_food_request(store_conn, actor, request_id, reason="unclear")
    assert _rows(store_conn, "food_request_answers") == []
    assert _audit(store_conn) == []


@pytest.mark.parametrize("request_id", [999, 0, -1, "1", None, True])
def test_a_request_that_is_not_there_is_not_found(store_conn, relationships, request_id):
    """A missing request, or an ID that is not one, gets the same NotFound."""
    with pytest.raises(access.NotFound):
        food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="unclear")


def test_a_stopped_share_closes_the_request_for_good(store_conn, relationships):
    """The coach no longer reads or answers it; the gymer sees it closed, also once shared again."""
    request_id = _ask(store_conn)
    _stop_nutrition(store_conn, relationships)
    with pytest.raises(access.NotFound):
        food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED)
    with pytest.raises(access.NotFound):
        food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="unclear")
    assert _gymer_view(store_conn)[0]["status"] == "closed"
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], "nutrition", True)
    assert _gymer_view(store_conn)[0]["status"] == "closed"
    assert food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED) == []
    with pytest.raises(access.NotFound):
        food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="unclear")
    # The gymer may ask again: a new request under the new consent, open.
    _ask(store_conn, name="Pho again")
    statuses = [row["status"] for row in _gymer_view(store_conn)]
    assert statuses == ["closed", "open"]
    [seen] = food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED)
    assert seen["name"] == "Pho again"


def test_a_closed_request_no_longer_counts_as_open(store_conn, relationships, monkeypatch):
    """The open limit counts only requests still open."""
    monkeypatch.setattr(config, "FOOD_REQUEST_MAX_OPEN", 1)
    _ask(store_conn)
    _stop_nutrition(store_conn, relationships)
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], "nutrition", True)
    _ask(store_conn, name="again")


def test_an_ended_relationship_closes_the_request(store_conn, relationships):
    """After the end the coach gets NotFound and the gymer sees the request closed."""
    request_id = _ask(store_conn)
    users.end_relationship(store_conn, world.SHARED, relationships[world.SHARED])
    with pytest.raises(access.NotFound):
        food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED)
    with pytest.raises(access.NotFound):
        food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="unclear")
    assert _gymer_view(store_conn)[0]["status"] == "closed"
    assert not food_requests.can_ask(store_conn, world.SHARED)


def test_a_deleted_recipe_leaves_the_answer_without_it(store_conn, relationships):
    """The answer stays answered; neither side sees the recipe's name once it is deleted."""
    recipe_id = _recipe(store_conn)
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, recipe_id=recipe_id)
    recipes.delete_recipe(store_conn, world.COACH_A, recipe_id)
    [mine] = _gymer_view(store_conn)
    assert (mine["status"], mine["recipe_id"], mine["recipe_name"]) == ("answered", recipe_id, None)
    [seen] = food_requests.list_food_requests(store_conn, world.COACH_A, world.SHARED)
    assert seen["recipe_name"] is None


def test_a_former_coach_s_recipe_is_not_named_to_the_gymer(store_conn, relationships):
    """After the end, an answered request stays answered without the former coach's recipe."""
    recipe_id = _recipe(store_conn)
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, recipe_id=recipe_id)
    users.end_relationship(store_conn, world.SHARED, relationships[world.SHARED])
    [mine] = _gymer_view(store_conn)
    assert (mine["status"], mine["recipe_name"]) == ("answered", None)


def test_the_gymer_logs_the_linked_recipe_as_any_recipe_of_their_coach(store_conn, relationships):
    """The answer's recipe is logged through the recipe path, with its check and portion factor."""
    recipe_id = _recipe(store_conn)
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, recipe_id=recipe_id)
    recipe_service.log_recipe(
        store_conn, world.SHARED, recipe_id, factor=1.5, meal="lunch", day=metrics.berlin_day()
    )
    logged = store_conn.execute(
        "SELECT grams, from_recipe FROM meal_items WHERE from_recipe IS NOT NULL"
    ).fetchall()
    assert [tuple(row) for row in logged] == [(120.0, recipe_id)]


# --- The notifications' reads ------------------------------------------------------------------


def test_the_coach_s_own_events_are_audited_only_when_asked(store_conn, relationships):
    """The sidebar and the toasts read unaudited; the Notifications page audits per client."""
    request_id = _ask(store_conn)
    found = food_requests.list_food_request_events(
        store_conn, world.COACH_A, world.COACH_A, audited=False
    )
    assert [(row["id"], row["client_id"]) for row in found] == [(request_id, world.SHARED)]
    assert set(found[0]) == {"id", "coach_id", "client_id", "created_at"}
    assert _audit(store_conn) == []
    food_requests.list_food_request_events(store_conn, world.COACH_A, world.COACH_A, audited=True)
    assert [(row["action"], row["subject_id"]) for row in _audit(store_conn)] == [
        ("read", world.SHARED)
    ]


def test_a_coach_s_read_of_one_client_s_events_is_always_audited(store_conn, relationships):
    """Even unaudited by flag, a read of one named client leaves a read row."""
    _ask(store_conn)
    food_requests.list_food_request_events(store_conn, world.COACH_A, world.SHARED, audited=False)
    assert len(_audit(store_conn)) == 1


def test_the_gymer_s_events_are_the_answers_with_no_text(store_conn, relationships):
    """A gymer is told of each answer: its ID, the coach and the time."""
    request_id = _ask(store_conn)
    assert food_requests.list_food_request_events(store_conn, world.SHARED, world.SHARED) == []
    answer_id = food_requests.answer_food_request(
        store_conn, world.COACH_A, request_id, reason="unclear"
    )
    [event] = food_requests.list_food_request_events(store_conn, world.SHARED, world.SHARED)
    assert (event["id"], event["coach_id"]) == (answer_id, world.COACH_A)
    assert "CANARY" not in json.dumps(event)


def test_a_stopped_share_takes_the_request_out_of_the_coach_s_events(store_conn, relationships):
    """The coach is no longer told of a request asked under a consent the client stopped."""
    _ask(store_conn)
    _stop_nutrition(store_conn, relationships)
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], "nutrition", True)
    assert (
        food_requests.list_food_request_events(
            store_conn, world.COACH_A, world.COACH_A, audited=False
        )
        == []
    )


# --- Export and delete ------------------------------------------------------------------------


def _export(conn, user_id):
    """Return a user's export as a dict."""
    return json.loads(my_data.export_user_data(conn, user_id))


def test_both_exports_hold_the_request_and_answer_while_the_client_shares(
    store_conn, relationships
):
    """The gymer's and the coach's exports hold them; the coach's read is audited per client."""
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="in_table")
    for user in (world.SHARED, world.COACH_A):
        document = _export(store_conn, user)
        assert [row["name"] for row in document["food_requests"]] == [NAME]
        assert [row["reason"] for row in document["food_request_answers"]] == ["in_table"]
    reads = [
        row
        for row in _audit(store_conn)
        if row["action"] == "read" and row["actor_id"] == world.COACH_A
    ]
    assert [(row["resource_type"], row["subject_id"]) for row in reads] == [
        ("food_requests", world.SHARED)
    ]


def test_the_coach_s_export_leaves_out_a_client_who_stopped_sharing(store_conn, relationships):
    """With nutrition off the coach's export holds neither; the gymer's still holds both."""
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, reason="in_table")
    _stop_nutrition(store_conn, relationships)
    coach = _export(store_conn, world.COACH_A)
    assert coach["food_requests"] == [] and coach["food_request_answers"] == []
    gymer = _export(store_conn, world.SHARED)
    assert len(gymer["food_requests"]) == 1 and len(gymer["food_request_answers"]) == 1


@pytest.mark.parametrize("deleter", [world.SHARED, world.COACH_A])
def test_either_side_s_delete_removes_the_requests_and_answers(store_conn, relationships, deleter):
    """A request and its answer go with the gymer's or the coach's data."""
    recipe_id = _recipe(store_conn)
    request_id = _ask(store_conn)
    food_requests.answer_food_request(store_conn, world.COACH_A, request_id, recipe_id=recipe_id)
    my_data.delete_user_data(store_conn, deleter, world.no_threads)
    assert _rows(store_conn, "food_requests") == []
    assert _rows(store_conn, "food_request_answers") == []
