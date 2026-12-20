"""Weekly reviews in the store (T9.6): who saves and decides them, the audit, who reads them."""

import json
from datetime import date

import pytest

from src import config
from src.store import access, my_data, reviews, users, values
from tests import store_world as world

WEEK = date(2026, 10, 19)
METRICS = {"logged_days": 3, "avg_kcal": 2210.5}
DRAFT = {"observations": ["CANARY-DRAFT logged 3 of 7 days"]}


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store and return its relationship IDs."""
    return world.build(store_conn)


def _save(conn, coach=world.COACH_A, client=world.SHARED, week=WEEK, draft=DRAFT, **extra):
    """Save a pending review of the week (the test week by default) and return its ID."""
    return reviews.save_review(
        conn,
        coach,
        client,
        period_start=week,
        metrics=METRICS,
        data_quality={"logged_days": 3},
        draft=draft,
        model_version="openai/gpt-5-mini",
        prompt_version="0123456789ab",
        evidence_refs=[("12", "12-3"), ("8", "8-1")],
        **extra,
    )


def test_a_saved_review_keeps_the_version_of_its_prompt(store_conn, relationships):
    """save_review() stores the prompt version beside the model's (T10.4)."""
    review_id = _save(store_conn)
    row = store_conn.execute(
        "SELECT model_version, prompt_version FROM ai_reviews WHERE id = ?", (review_id,)
    ).fetchone()
    assert tuple(row) == ("openai/gpt-5-mini", "0123456789ab")


@pytest.mark.parametrize(
    "bad", ["", "unknown", "protein", "0123456789AB", "0123456789abc", None, 123456789012]
)
def test_a_review_without_a_real_prompt_version_is_refused(store_conn, relationships, bad):
    """Anything but 12 lowercase hex characters fails, naming the field and never the value."""
    with pytest.raises(values.StoreValueError) as raised:
        reviews.save_review(
            store_conn,
            world.COACH_A,
            world.SHARED,
            period_start=WEEK,
            metrics=METRICS,
            data_quality={},
            draft=DRAFT,
            model_version="m",
            prompt_version=bad,
        )
    assert str(raised.value) == "prompt_version is not a prompt version"
    assert store_conn.execute("SELECT COUNT(*) FROM ai_reviews").fetchone()[0] == 0


def _audit_rows(conn):
    """Return every audit row as a dict."""
    return [dict(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]


def test_a_saved_review_starts_pending_with_its_evidence(store_conn, relationships):
    """The coach's own list shows the review as PENDING_REVIEW, with no final text or reviewer."""
    review_id = _save(store_conn)
    assert _audit_rows(store_conn) == []  # saving is not a read
    [review] = reviews.list_reviews(store_conn, world.COACH_A, world.COACH_A)
    assert review["id"] == review_id
    assert review["status"] == "PENDING_REVIEW"
    assert (review["final"], review["reviewed_by"], review["reviewed_at"]) == (None, None, None)
    assert review["metrics"] == METRICS and review["draft"] == DRAFT
    assert review["evidence_refs"] == [
        {"source_id": "12", "chunk_id": "12-3"},
        {"source_id": "8", "chunk_id": "8-1"},
    ]
    # The coach's own list reads client data: one audit row for the one client in it.
    [row] = _audit_rows(store_conn)
    assert (row["actor_id"], row["subject_id"], row["action"]) == (
        world.COACH_A,
        world.SHARED,
        "read",
    )


@pytest.mark.parametrize(
    ("coach", "client"),
    [
        (world.COACH_A, world.UNSHARED),
        (world.COACH_A, world.ENDED),
        (world.COACH_A, world.OTHERS),
        (world.COACH_A, world.MISSING),
        (world.COACH_A, world.COACH_A),
        (world.SHARED, world.SHARED),
        (world.UNSHARED, world.SHARED),
    ],
)
def test_a_review_is_saved_only_for_a_client_sharing_nutrition(
    store_conn, relationships, coach, client
):
    """Without an active relationship and the nutrition scope, saving gives NotFound and no row."""
    with pytest.raises(access.NotFound):
        _save(store_conn, coach, client)
    assert store_conn.execute("SELECT count(*) FROM ai_reviews").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("decision", "final", "status", "action", "edited"),
    [
        ("approve", None, "APPROVED", "review_approved", False),
        ("edit", {"observations": ["CANARY-EDIT"]}, "APPROVED", "review_edited", True),
        ("reject", None, "REJECTED", "review_rejected", False),
    ],
)
def test_each_decision_stores_the_reviewer_the_time_and_an_audit_row(
    store_conn, relationships, decision, final, status, action, edited
):
    """Approve, edit and reject store who and when, and write one audit row with no values."""
    review_id = _save(store_conn)
    reviews.decide_review(store_conn, world.COACH_A, review_id, decision, final)
    [row] = _audit_rows(store_conn)
    [review] = reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)
    assert review["status"] == status
    assert review["reviewed_by"] == world.COACH_A
    assert review["reviewed_at"].endswith("+00:00")
    assert review["edited_by_coach"] is edited
    assert review["final"] == {"approve": DRAFT, "edit": final, "reject": None}[decision]
    assert (row["actor_id"], row["subject_id"], row["action"]) == (
        world.COACH_A,
        world.SHARED,
        action,
    )
    assert (row["resource_type"], row["resource_id"]) == ("ai_reviews", review_id)
    assert "CANARY" not in str(row)


def test_only_an_approved_review_reaches_the_gymer(store_conn, relationships):
    """The gymer's own list holds the approved review only, never a pending or rejected one."""
    pending = _save(store_conn)
    rejected = _save(store_conn, week=date(2026, 10, 12))
    approved = _save(store_conn, week=date(2026, 10, 26))
    reviews.decide_review(store_conn, world.COACH_A, rejected, "reject")
    reviews.decide_review(store_conn, world.COACH_A, approved, "approve")
    assert [r["id"] for r in reviews.list_reviews(store_conn, world.SHARED, world.SHARED)] == [
        approved
    ]
    assert [r["id"] for r in reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)] == [
        rejected,
        pending,
        approved,
    ]


def test_a_coach_reading_a_client_sees_only_their_own_reviews_of_that_client(
    store_conn, relationships
):
    """Coach B's review of their own client never shows up in coach A's read of coach A's client."""
    mine = _save(store_conn)
    _save(store_conn, world.COACH_B, world.OTHERS)
    assert [r["id"] for r in reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)] == [
        mine
    ]
    assert [r["id"] for r in reviews.list_reviews(store_conn, world.COACH_A, world.COACH_A)] == [
        mine
    ]


def test_revoking_nutrition_blocks_a_pending_review(store_conn, relationships):
    """A review saved before the client turned nutrition off cannot be decided (AC-22)."""
    review_id = _save(store_conn)
    users.set_consent(store_conn, world.SHARED, relationships[world.SHARED], "nutrition", False)
    for decision in ("approve", "reject"):
        with pytest.raises(access.NotFound):
            reviews.decide_review(store_conn, world.COACH_A, review_id, decision)
    assert _audit_rows(store_conn) == []
    [status] = store_conn.execute("SELECT status FROM ai_reviews").fetchone()
    assert status == "PENDING_REVIEW"


def test_ending_the_relationship_blocks_a_pending_review(store_conn, relationships):
    """A review cannot be decided once the relationship has ended."""
    review_id = _save(store_conn)
    users.end_relationship(store_conn, world.SHARED, relationships[world.SHARED])
    with pytest.raises(access.NotFound):
        reviews.decide_review(store_conn, world.COACH_A, review_id, "approve")


@pytest.mark.parametrize("actor", [world.COACH_B, world.SHARED, world.MISSING])
def test_only_the_coach_who_wrote_it_decides_a_review(store_conn, relationships, actor):
    """Another coach, the client or a missing user gets NotFound."""
    review_id = _save(store_conn)
    with pytest.raises(access.NotFound):
        reviews.decide_review(store_conn, actor, review_id, "approve")


def test_a_review_is_decided_once(store_conn, relationships):
    """A decided review, or a review ID that does not exist, gives NotFound."""
    review_id = _save(store_conn)
    reviews.decide_review(store_conn, world.COACH_A, review_id, "approve")
    for target in (review_id, 999, None, "1", 0, 2**64):
        with pytest.raises(access.NotFound):
            reviews.decide_review(store_conn, world.COACH_A, target, "reject")
    assert len(_audit_rows(store_conn)) == 1


@pytest.mark.parametrize(
    ("decision", "final"),
    [
        ("edit", None),
        ("approve", {"x": 1}),
        ("reject", {"x": 1}),
        ("publish", None),
        ("edit", {"x": float("nan")}),
    ],
)
def test_a_decision_with_the_wrong_final_text_is_refused(
    store_conn, relationships, decision, final
):
    """Only an edit carries a final text, it must be JSON, and the decision must be known."""
    review_id = _save(store_conn)
    with pytest.raises(values.StoreValueError):
        reviews.decide_review(store_conn, world.COACH_A, review_id, decision, final)


@pytest.mark.parametrize("bad", [[1, 2], {"x": object()}, {"x": float("inf")}, "{}"])
def test_review_fields_must_be_json_mappings(store_conn, relationships, bad):
    """metrics, data quality and the draft are JSON objects; anything else is refused."""
    with pytest.raises(values.StoreValueError):
        reviews.save_review(
            store_conn,
            world.COACH_A,
            world.SHARED,
            period_start=WEEK,
            metrics=bad,
            data_quality={},
            draft={},
            model_version="m",
            prompt_version="0123456789ab",
        )


def _save_metrics(conn, metrics):
    """Save a review of the test week with the given metrics and return its ID."""
    return reviews.save_review(
        conn,
        world.COACH_A,
        world.SHARED,
        period_start=WEEK,
        metrics=metrics,
        data_quality={},
        draft={},
        model_version="m",
        prompt_version="0123456789ab",
    )


@pytest.mark.parametrize("where", ["draft", "final"])
def test_a_review_with_a_lone_surrogate_is_a_store_value_error(store_conn, relationships, where):
    """A draft or an edit's final text that SQLite cannot encode is refused without its text."""
    bad = {"text": "CANARY-DRAFT " + chr(0xD800)}
    if where == "draft":
        call = lambda: reviews.save_review(  # noqa: E731 - one call per case
            store_conn,
            world.COACH_A,
            world.SHARED,
            period_start=WEEK,
            metrics={},
            data_quality={},
            draft=bad,
            model_version="m",
            prompt_version="0123456789ab",
        )
    else:
        review_id = _save(store_conn)
        call = lambda: reviews.decide_review(store_conn, world.COACH_A, review_id, "edit", bad)  # noqa: E731
    with pytest.raises(values.StoreValueError) as caught:
        call()
    assert caught.value.__context__ is None
    assert "CANARY" not in str(caught.value) + repr(caught.value)
    statuses = [row[0] for row in store_conn.execute("SELECT status FROM ai_reviews")]
    assert statuses == ([] if where == "draft" else ["PENDING_REVIEW"])


@pytest.mark.parametrize("bad", [{"x": float("nan")}, {"x": object()}])
def test_a_json_error_is_not_kept_as_the_context(store_conn, relationships, bad):
    """The error from json, which can quote a value, is neither the cause nor the context."""
    with pytest.raises(values.StoreValueError) as caught:
        _save_metrics(store_conn, bad)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_a_review_field_over_the_size_limit_is_refused(store_conn, relationships):
    """JSON longer than config.STORE_JSON_MAX_CHARS is refused and nothing is saved."""
    # One character over: the 9 characters around the value plus MAX - 8.
    metrics = {"x": "a" * (config.STORE_JSON_MAX_CHARS - 8)}
    assert len(json.dumps(metrics)) == config.STORE_JSON_MAX_CHARS + 1
    with pytest.raises(values.StoreValueError, match="metrics is too long"):
        _save_metrics(store_conn, metrics)
    assert store_conn.execute("SELECT count(*) FROM ai_reviews").fetchone()[0] == 0


def test_a_review_field_at_the_size_limit_is_saved(store_conn, relationships):
    """JSON of exactly config.STORE_JSON_MAX_CHARS characters is saved."""
    # '{"x": "' and '"}' are 9 characters around the value.
    metrics = {"x": "a" * (config.STORE_JSON_MAX_CHARS - 9)}
    assert len(json.dumps(metrics)) == config.STORE_JSON_MAX_CHARS
    _save_metrics(store_conn, metrics)
    [review] = reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)
    assert review["metrics"] == metrics


@pytest.mark.parametrize("change", ["revoke nutrition", "end the relationship"])
def test_a_coachs_own_list_and_export_hide_a_client_no_longer_sharing(
    store_conn, relationships, change
):
    """After a revoke or an end, the coach's own list and export hold no review of that client."""
    _save(store_conn)
    rel = relationships[world.SHARED]
    if change == "revoke nutrition":
        users.set_consent(store_conn, world.SHARED, rel, "nutrition", False)
    else:
        users.end_relationship(store_conn, world.SHARED, rel)
    assert reviews.list_reviews(store_conn, world.COACH_A, world.COACH_A) == []
    assert _audit_rows(store_conn) == []
    document = json.loads(my_data.export_user_data(store_conn, world.COACH_A))
    assert document["ai_reviews"] == [] and document["ai_evidence_refs"] == []
    assert "CANARY-DRAFT" not in json.dumps(document)
    # The export read nothing about the client, so it audited nothing either.
    assert _audit_rows(store_conn) == []


def test_an_edited_draft_never_reaches_the_gymer(store_conn, relationships):
    """The model's draft that the coach replaced is in neither the gymer's list nor their export."""
    review_id = _save(store_conn)
    reviews.decide_review(store_conn, world.COACH_A, review_id, "edit", {"text": "coach's text"})
    [review] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert review["draft"] is None and review["final"] == {"text": "coach's text"}
    export = my_data.export_user_data(store_conn, world.SHARED)
    assert "CANARY-DRAFT" not in export and "coach's text" in export


# A draft as T9.16 stored it, before T10.2 added the kcal fields to a recommendation.
OLD_DRAFT = {
    "observations": [{"text": "The client logged 3 of 7 days.", "evidence": []}],
    "hypotheses": [],
    "recommendations": [
        {
            "kind": "nutrition",
            "text": "Log every day next week.",
            "evidence": [],
            "model_suggestion": True,
            "direction": None,
            "source_range": None,
            "population": None,
        }
    ],
    "language": "en",
    "model": "openai/gpt-5-mini",
}


@pytest.mark.parametrize("decision", ["approve", "edit"])
def test_a_draft_from_before_the_kcal_fields_loads_shows_and_is_decided(
    store_conn, relationships, decision
):
    """T10.2: an old draft loads as stored, is shown, passes the edit's checks and is decided."""
    from src import weekly_review as wr
    from views import tables

    review_id = reviews.save_review(
        store_conn,
        world.COACH_A,
        world.SHARED,
        period_start=WEEK,
        metrics=METRICS,
        data_quality={"logged_days": 3},
        draft=OLD_DRAFT,
        model_version="openai/gpt-5-mini",
        prompt_version="0123456789ab",
        evidence_refs=[],
    )
    [stored] = reviews.list_reviews(store_conn, world.COACH_A, world.SHARED)
    assert stored["draft"] == OLD_DRAFT
    shown = dict(tables.review_sections(stored["draft"], "en"))
    assert "Log every day next week." in shown["Recommendations"]
    final = None
    if decision == "edit":
        final = {**wr.without_language(stored["draft"]), "language": "en"}
        final["observations"] = [{"text": "One day logged.", "evidence": []}]
        assert wr.check_edit(wr.without_language(final), []) == []
    reviews.decide_review(store_conn, world.COACH_A, review_id, decision, final)
    [seen] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert seen["status"] == "APPROVED"
    assert seen["final"] == (OLD_DRAFT if decision == "approve" else final)


# --- T11.14: statements drawn from the client's own messages -------------------------------------

REPORTED = {
    "observations": [{"text": "Logged 3 of 7 days.", "evidence": []}],
    "client_reported": [{"text": "CANARY-REPORT a busy week", "messages": ["M1"]}],
    "messages": {"M1": 7},
}
USE_VERSION = "0123456789ab"


def _give_review_use(conn, relationships, version=USE_VERSION):
    """Switch the shared client's review use of consent (b) on under a version."""
    from src.store import ai_consents

    ai_consents.give(
        conn, world.SHARED, "coach_thread", version, relationships[world.SHARED], "review"
    )


_ALL = "SELECT * FROM ai_reviews"


def _rows_text(conn) -> str:
    """Return every column of every review row as one text."""
    rows = conn.execute("SELECT * FROM ai_reviews")
    return json.dumps([world.opened(conn, "ai_reviews", row) for row in rows])


def test_a_decision_with_the_use_on_keeps_the_report_in_the_same_row(store_conn, relationships):
    """Approved under the current version, the statement and its message IDs stay."""
    _give_review_use(store_conn, relationships)
    review_id = _save(store_conn, draft=REPORTED)
    decided = reviews.decide_review(
        store_conn, world.COACH_A, review_id, "approve", review_use_version=USE_VERSION
    )
    assert decided == review_id
    [approved] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert approved["final"]["client_reported"] == REPORTED["client_reported"]
    assert approved["final"]["messages"] == {"M1": 7}


@pytest.mark.parametrize(
    "case", ["use off", "an older version", "no version given", "the use never given"]
)
@pytest.mark.parametrize("decision", ["approve", "edit", "reject"])
def test_a_decision_without_the_use_saves_the_row_again_without_the_report(
    store_conn, relationships, case, decision
):
    """No column keeps the statement; evidence, scopes, week and creation time are kept."""
    if case != "the use never given":
        _give_review_use(store_conn, relationships)
    if case == "use off":
        from src.store import ai_consents

        ai_consents.withdraw(
            store_conn, world.SHARED, "coach_thread", relationships[world.SHARED], "review"
        )
    version = {"an older version": "ba9876543210", "no version given": None}.get(case, USE_VERSION)
    review_id = _save(store_conn, draft=REPORTED)
    [before] = [world.opened(store_conn, "ai_reviews", r) for r in store_conn.execute(_ALL)]
    final = dict(REPORTED) if decision == "edit" else None
    decided = reviews.decide_review(
        store_conn, world.COACH_A, review_id, decision, final, review_use_version=version
    )
    text = _rows_text(store_conn)
    assert "CANARY-REPORT" not in text and '"M1"' not in text
    [after] = [world.opened(store_conn, "ai_reviews", r) for r in store_conn.execute(_ALL)]
    assert after["id"] == decided
    for column in ("period_start", "created_at", "metrics", "model_version", "prompt_version"):
        assert after[column] == before[column]
    refs = store_conn.execute(
        "SELECT source_id, chunk_id FROM ai_evidence_refs WHERE review_id = ? ORDER BY id",
        (decided,),
    ).fetchall()
    assert [tuple(ref) for ref in refs] == [("12", "12-3"), ("8", "8-1")]
    assert json.loads(after["draft"])["observations"] == REPORTED["observations"]


def test_a_draft_without_a_report_is_decided_as_before_with_no_version(store_conn, relationships):
    """A review that drew on no message needs no use: decided in place, as before T11.14."""
    review_id = _save(store_conn)
    assert reviews.decide_review(store_conn, world.COACH_A, review_id, "approve") == review_id
    [approved] = reviews.list_reviews(store_conn, world.SHARED, world.SHARED)
    assert approved["final"] == DRAFT


def test_ending_the_relationship_discards_only_pending_reviews_with_a_report(
    store_conn, relationships
):
    """The one with a statement goes with its evidence; the other pending one stays (AC-22)."""
    with_report = _save(store_conn, draft=REPORTED, thread_id="review-a")
    plain = _save(store_conn, week=date(2026, 10, 12), thread_id="review-b")
    threads = users.end_relationship(store_conn, world.SHARED, relationships[world.SHARED])
    assert threads == ["review-a"]
    ids = [row[0] for row in store_conn.execute("SELECT id FROM ai_reviews")]
    assert ids == [plain]
    for table in ("ai_evidence_refs", "ai_review_scopes"):
        left = store_conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE review_id = ?",  # noqa: S608 - test-only name
            (with_report,),
        ).fetchone()[0]
        assert left == 0
    assert "CANARY-REPORT" not in _rows_text(store_conn)


def test_the_discard_runs_only_inside_a_transaction(store_conn, relationships):
    """Called on its own, it refuses rather than delete outside end_relationship()."""
    with pytest.raises(Exception, match="inside the caller's transaction"):
        reviews.discard_reported_pending(store_conn, world.COACH_A, world.SHARED)


def _approved_with_report(conn, relationships) -> int:
    """Save and approve a review holding a statement drawn from the client's messages."""
    _give_review_use(conn, relationships)
    review_id = _save(conn, draft=REPORTED)
    reviews.decide_review(conn, world.COACH_A, review_id, "approve", review_use_version=USE_VERSION)
    return review_id


def test_the_gymer_deletes_their_own_approved_review_with_its_questions(store_conn, relationships):
    """The review, its evidence, scopes and the questions under it go; the audit rows stay."""
    from src.store import questions

    review_id = _approved_with_report(store_conn, relationships)
    questions.ask_question(store_conn, world.SHARED, review_id, "CANARY-QUESTION why?")
    audits = _audit_rows(store_conn)
    reviews.delete_own_review(store_conn, world.SHARED, review_id)
    assert reviews.list_reviews(store_conn, world.SHARED, world.SHARED) == []
    for table in ("ai_reviews", "ai_evidence_refs", "ai_review_scopes", "review_questions"):
        assert store_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0  # noqa: S608
    assert _audit_rows(store_conn) == audits


@pytest.mark.parametrize("case", ["the coach", "another gymer", "no report", "pending", "missing"])
def test_only_the_gymer_deletes_their_own_approved_review_with_a_report(
    store_conn, relationships, case
):
    """Anyone else, a review with no statement, a pending or a missing one: NotFound, kept."""
    if case == "no report":
        review_id = _save(store_conn)
        reviews.decide_review(store_conn, world.COACH_A, review_id, "approve")
    elif case == "pending":
        review_id = _save(store_conn, draft=REPORTED)
    else:
        review_id = _approved_with_report(store_conn, relationships)
    actor = {"the coach": world.COACH_A, "another gymer": world.UNSHARED}.get(case, world.SHARED)
    target = 9999 if case == "missing" else review_id
    with pytest.raises(access.NotFound):
        reviews.delete_own_review(store_conn, actor, target)
    assert store_conn.execute("SELECT COUNT(*) FROM ai_reviews").fetchone()[0] == 1


@pytest.mark.parametrize("kept", [True, False])
def test_an_edit_with_the_use_on_keeps_only_what_the_coach_left_in_the_final(
    store_conn, relationships, kept
):
    """The model's draft column loses the statement; the final keeps it only if the coach did."""
    _give_review_use(store_conn, relationships)
    review_id = _save(store_conn, draft=REPORTED)
    final = dict(REPORTED) if kept else {**REPORTED, "client_reported": [], "messages": {}}
    decided = reviews.decide_review(
        store_conn, world.COACH_A, review_id, "edit", final, review_use_version=USE_VERSION
    )
    [row] = [world.opened(store_conn, "ai_reviews", r) for r in store_conn.execute(_ALL)]
    assert row["id"] == decided
    assert "CANARY-REPORT" not in row["draft"]
    assert ("CANARY-REPORT" in row["final"]) is kept


def test_a_rejection_with_the_use_on_keeps_no_report_in_any_column(store_conn, relationships):
    """A rejected review is read by no client, so nothing drawn from a message stays in it."""
    _give_review_use(store_conn, relationships)
    review_id = _save(store_conn, draft=REPORTED)
    reviews.decide_review(
        store_conn, world.COACH_A, review_id, "reject", review_use_version=USE_VERSION
    )
    text = _rows_text(store_conn)
    assert "CANARY-REPORT" not in text and '"M1"' not in text
    [row] = [dict(r) for r in store_conn.execute("SELECT status FROM ai_reviews")]
    assert row["status"] == "REJECTED"


@pytest.mark.parametrize(
    ("text", "holds"),
    [
        (REPORTED, True),
        ({**REPORTED, "client_reported": []}, False),
        (DRAFT, False),
        ({"client_reported": "not a list"}, False),
        (None, False),
        (["client_reported"], False),
    ],
)
def test_a_review_text_holds_reports_only_with_a_non_empty_list(text, holds):
    """The one rule for "holds a statement drawn from the client's messages", used everywhere."""
    assert reviews.holds_reports(text) is holds
