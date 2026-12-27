"""UI tests for the weekly review on the coach's Client week and the gymer's My week (T9.16).

The run goes through the real workflow (src/agent/review.py) with a fake model, no index (the
evidence search is replaced) and a stand-in prompt, written for these tests only (the owner writes
the real one, O15). AC-28, AC-29, AC-30, AC-35, AC-41.
"""

import json
from datetime import date

import pytest
from streamlit.testing.v1 import AppTest

from src import config, i18n, llm, metrics
from src.agent import review, review_threads
from src.store import crypto, db, reviews, users
from tests.fakes import ScriptedTranslator
from tests.store_world import opened
from tests.test_app_account import PROFILE, USER_ID, signed_in, start, store_account
from tests.test_app_dashboards import ALEX, BO, MONDAY, _gymer_with_week, _pair
from tests.test_app_sharing import open_page, page_text
from tests.test_brand_motion import LogoLog, logo_states
from views import account as account_view
from views import client_week, navigation, resources, tables
from views import weekly_review as view

pytestmark = pytest.mark.usefixtures("no_env_key")

TODAY = date(2026, 11, 5)  # the week of 2026-10-26 is over; the week of 2026-11-02 is not
STAND_IN_PROMPT = "Stand-in review prompt for the tests (the owner writes the real one, O15)."
NUTRITION = {
    "kind": "nutrition",
    "text": "Log every day next week.",
    "evidence": [],
    "model_suggestion": True,
    "direction": None,
    "source_range": None,
    "population": None,
    # Strict mode sends every field, so a real reply always holds both (T10.2).
    "target_kcal": None,
    "kcal_change": None,
}
GOOD = json.dumps(
    {
        "observations": [{"text": "The client logged 3 of 7 days.", "evidence": []}],
        "hypotheses": [{"text": "Weekends may be harder to log.", "evidence": []}],
        "recommendations": [NUTRITION],
        # Strict mode sends every field; empty when no message reached the model (T11.14).
        "client_reported": [],
    }
)


@pytest.fixture(autouse=True)
def setting(monkeypatch, tmp_path):
    """Fix today, write the stand-in prompt and leave the evidence search out (no index)."""
    monkeypatch.setattr(metrics, "berlin_day", lambda moment=None: TODAY)
    prompt = tmp_path / "weekly_review_system.md"
    prompt.write_text(STAND_IN_PROMPT, encoding="utf-8")
    monkeypatch.setattr(config, "REVIEW_PROMPT_PATH", prompt)
    monkeypatch.setattr(review, "_search", lambda context, topics: [])


@pytest.fixture
def coach_world():
    """Store the canary coach with Alex (nutrition, body) and Bo (training only)."""
    store_account("coach", name="Coach Sam")
    with db.connect() as conn:
        for user_id, name in ((ALEX, "Alex"), (BO, "Bo")):
            _gymer_with_week(conn, user_id, name)
        _pair(conn, USER_ID, ALEX, ("nutrition", "body"))
        _pair(conn, USER_ID, BO, ("training",))


def _model(monkeypatch, *replies) -> ScriptedTranslator:
    """Make the review model a fake that gives the replies in order."""
    fake = ScriptedTranslator(plans=list(replies), model_name=config.REVIEW_MODEL)
    monkeypatch.setattr(resources, "review_model", lambda: fake)
    return fake


def _week(monkeypatch, client: str = ALEX, monday: date = MONDAY, language="en") -> AppTest:
    """Open the client's week on the Client week page as the canary coach."""
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.CLIENT_WEEK)
    at.selectbox(key=client_week.PICK_KEY).set_value(client).run(timeout=30)
    at.date_input(key=client_week.WEEK_KEY).set_value(monday).run(timeout=30)
    return at


def _button(at: AppTest, label: str):
    """Return the main area's button with the label."""
    [found] = [item for item in at.main.button if item.label == label]
    return found


def _labels(at: AppTest) -> list[str]:
    """Return the labels of the main area's buttons."""
    return [item.label for item in at.main.button]


def _stored() -> list[dict]:
    """Return every stored review, oldest first."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM ai_reviews ORDER BY id")
        return [opened(conn, "ai_reviews", row) for row in rows]


def _drafted(monkeypatch, *replies, language="en") -> AppTest:
    """Open Alex's finished week and draft a review with the fake model's replies."""
    _model(monkeypatch, *replies)
    at = _week(monkeypatch, language=language)
    _button(at, {"en": "Draft weekly review", "de": "Wochenbericht entwerfen"}[language]).click()
    return at.run(timeout=30)


def test_the_coach_drafts_a_review_of_a_finished_week_and_it_waits(monkeypatch, coach_world):
    """The draft is saved as pending and shown with Approve, Edit and Reject (AC-28)."""
    at = _drafted(monkeypatch, GOOD)
    page = page_text(at)
    assert "The draft is ready below for your decision." in page
    assert "Draft for the week of 2026-10-26, waiting for your decision" in page
    assert "The client logged 3 of 7 days." in page
    assert "The model's suggestion, no source cited" in page
    assert {"Approve", "Edit", "Reject"} <= set(_labels(at))
    [row] = _stored()
    assert row["status"] == "PENDING_REVIEW" and row["client_id"] == ALEX
    assert "AI model, reached through OpenRouter" in page


def _button_row(at: AppTest, label: str):
    """Return the block that holds the button with this label, found by walking the page's tree."""

    def walk(block):
        """Return the innermost block under this one that directly holds the button."""
        for child in block.children.values():
            if getattr(child, "label", None) == label:
                return block
            if hasattr(child, "children") and (found := walk(child)) is not None:
                return found
        return None

    return walk(at.main)


def _is_one_left_aligned_row(block) -> bool:
    """Return True if the block is a horizontal flex row that starts at the left."""
    if block.type != "flex_container":
        return False
    flex = block.proto.flex_container
    return flex.direction == flex.HORIZONTAL and flex.justify == flex.JUSTIFY_START


def test_the_decision_buttons_are_one_left_aligned_row_in_order(monkeypatch, coach_world):
    """Approve, Edit and Reject share one horizontal row, in that order (T11.47)."""
    at = _drafted(monkeypatch, GOOD)
    row = _button_row(at, "Approve")
    assert _is_one_left_aligned_row(row)
    assert [child.label for child in row.children.values()] == ["Approve", "Edit", "Reject"]
    assert [child.type for child in row.children.values()] == ["button"] * 3


def test_the_edit_form_s_two_buttons_are_one_left_aligned_row(monkeypatch, coach_world):
    """The edit form's approve and cancel buttons share one horizontal row (T11.47)."""
    at = _open_edit(_drafted(monkeypatch, GOOD), "en")
    row = _button_row(at, UI["en"]["save"])
    assert _is_one_left_aligned_row(row)
    assert [child.label for child in row.children.values()] == [UI["en"]["save"], "Cancel"]


def test_the_week_in_progress_offers_no_review(monkeypatch, coach_world):
    """A week whose Sunday has not passed says so and has no button."""
    _model(monkeypatch, GOOD)
    at = _week(monkeypatch, monday=date(2026, 11, 2))
    assert "A week can be reviewed once it is over" in page_text(at)
    assert "Draft weekly review" not in _labels(at)


def test_a_client_who_does_not_share_nutrition_gets_no_review(monkeypatch, coach_world):
    """Bo shares training only: the section says nutrition is needed and offers nothing."""
    at = _week(monkeypatch, client=BO)
    assert "A weekly review needs the client to share Nutrition." in page_text(at)
    assert "Draft weekly review" not in _labels(at)


def test_approving_releases_the_review_to_the_client(monkeypatch, coach_world):
    """Approve stores the decision; the page shows the approved review with its AI label."""
    at = _drafted(monkeypatch, GOOD)
    _button(at, "Approve").click()
    at.run(timeout=30)
    page = page_text(at)
    assert "Approved: the client can now read the review." in page
    assert "AI draft, approved by the coach" in page
    assert "Week of 2026-10-26" in page
    [row] = _stored()
    assert row["status"] == "APPROVED" and row["reviewed_by"] == USER_ID
    with db.connect() as conn:
        [seen] = reviews.list_reviews(conn, ALEX, ALEX)
    assert seen["final"]["observations"][0]["text"] == "The client logged 3 of 7 days."


def test_rejecting_keeps_it_from_the_client_and_allows_a_new_draft(monkeypatch, coach_world):
    """Reject: the client never sees it, and the week can be drafted again."""
    at = _drafted(monkeypatch, GOOD)
    _button(at, "Reject").click()
    at.run(timeout=30)
    page = page_text(at)
    assert "Rejected: the client will not see this draft." in page
    assert "You rejected the draft for this week." in page
    assert "Draft weekly review" in _labels(at)
    with db.connect() as conn:
        assert reviews.list_reviews(conn, ALEX, ALEX) == []


def _edit(at: AppTest, text: str) -> AppTest:
    """Open the edit form, change the first observation and approve the edit."""
    _button(at, "Edit").click()
    at.run(timeout=30)
    at.text_area[0].set_value(text)
    [submit] = [item for item in at.button if item.label == "Approve my edit"]
    submit.click()
    return at.run(timeout=30)


def test_an_edit_with_a_diagnosis_is_refused_and_the_review_keeps_waiting(monkeypatch, coach_world):
    """The coach's edit passes the same checks: a diagnosis is refused, nothing released (AC-35)."""
    at = _edit(_drafted(monkeypatch, GOOD), "Signs of an eating disorder.")
    page = page_text(at)
    assert "Your edit was not saved: a text names a medical condition or a diagnosis." in page
    [row] = _stored()
    assert row["status"] == "PENDING_REVIEW"
    # The form stays open with the coach's text, so it can be fixed.
    assert at.text_area[0].value == "Signs of an eating disorder."


def test_a_clean_edit_is_released_as_edited(monkeypatch, coach_world):
    """An edit that passes is approved, marked as edited, and the client reads the coach's text."""
    at = _edit(_drafted(monkeypatch, GOOD), "Three days logged; ask about the weekend.")
    page = page_text(at)
    assert "Your edited review was approved: the client can now read it." in page
    assert "AI draft, edited and approved by the coach" in page
    with db.connect() as conn:
        [seen] = reviews.list_reviews(conn, ALEX, ALEX)
    assert seen["edited_by_coach"] is True
    assert seen["final"]["observations"][0]["text"] == "Three days logged; ask about the weekend."


def test_edit_on_a_pending_review_with_no_run_says_gone(monkeypatch, coach_world):
    """Its thread lost, Edit then Approve my edit says "gone" and nothing is stored or released."""
    at = _drafted(monkeypatch, GOOD)
    [row] = _stored()
    with review_threads.open_saver(config.STORE_PATH) as saver:
        review_threads.delete_threads(saver, [row["thread_id"]])
    at = _edit(at, "Three days logged; ask about the weekend.")
    gone = i18n.TEXT["en"]["review.outcome.gone"]
    assert gone in [item.value for item in at.main.warning]
    # The form is closed and the draft waits as before: Reject is still the way out.
    assert {"Approve", "Edit", "Reject"} <= set(_labels(at))
    assert _stored() == [row]
    with db.connect() as conn:
        assert reviews.list_reviews(conn, ALEX, ALEX) == []
        decisions = "SELECT count(*) FROM audit_log WHERE action <> 'read'"
        assert conn.execute(decisions).fetchone()[0] == 0


@pytest.mark.parametrize(
    ("language", "message"),
    [
        ("en", "The model service took too long to answer. Please try again."),
        ("de", "Der Modelldienst hat zu lange"),
    ],
)
def test_a_model_timeout_saves_nothing_and_shows_a_fixed_message(
    monkeypatch, coach_world, language, message
):
    """AC-30: no review, the fixed message in the chosen language, the button still there."""
    at = _drafted(monkeypatch, llm.LLMTimeoutError(diagnostic="x"), language=language)
    assert any(message in item.value for item in at.error)
    assert _stored() == []
    start_label = {"en": "Draft weekly review", "de": "Wochenbericht entwerfen"}[language]
    assert start_label in _labels(at)


def test_two_failed_drafts_save_nothing_and_say_so(monkeypatch, coach_world):
    """A draft that fails its checks twice: no review, and the coach may try again."""
    bad = json.dumps(
        {
            "observations": [{"text": "Diabetes is likely.", "evidence": []}],
            "hypotheses": [],
            "recommendations": [],
        }
    )
    at = _drafted(monkeypatch, bad, bad)
    assert "did not pass the app's checks twice" in page_text(at)
    assert _stored() == []


def test_a_missing_prompt_stops_the_run_with_its_message(monkeypatch, coach_world, tmp_path):
    """Without the owner's prompt file, no model is called and a fixed message says why."""
    monkeypatch.setattr(config, "REVIEW_PROMPT_PATH", tmp_path / "missing.md")
    fake = _model(monkeypatch, GOOD)
    at = _week(monkeypatch)
    _button(at, "Draft weekly review").click()
    at.run(timeout=30)
    assert any("weekly_review_system.md" in item.value for item in at.error)
    assert fake.calls == [] and _stored() == []


def test_the_section_in_german(monkeypatch, coach_world):
    """The buttons and the AI notice in German."""
    at = _drafted(monkeypatch, GOOD, language="de")
    assert {"Freigeben", "Bearbeiten", "Verwerfen"} <= set(_labels(at))
    assert "über OpenRouter" in page_text(at)


def test_the_edited_text_drops_emptied_items_and_keeps_the_rest():
    """edited_text(): new texts replace old ones, an empty text leaves its item out."""
    draft = json.loads(GOOD)
    found = view.edited_text(
        draft,
        {("observations", 0, "text"): " New. ", ("hypotheses", 0, "text"): "  "},
    )
    assert found["observations"][0]["text"] == "New."
    assert found["hypotheses"] == []
    assert found["recommendations"] == [NUTRITION]


def test_a_gymer_reads_an_approved_review_s_sections_and_label(monkeypatch):
    """My week shows the sections, the suggestion label and the AI label (AC-41)."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        users.create_user(conn, "coach-kai", "coach", "Coach Kai")
        _pair(conn, "coach-kai", USER_ID, ("nutrition",))
        found = reviews.save_review(
            conn,
            "coach-kai",
            USER_ID,
            period_start=MONDAY,
            metrics={},
            data_quality={},
            draft={**json.loads(GOOD), "language": "en", "sources": {}},
            model_version=config.REVIEW_MODEL,
            prompt_version="0123456789ab",
        )
        reviews.decide_review(conn, "coach-kai", found, "approve")
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_WEEK)
    page = page_text(at)
    for line in ("Observations", "Possible reasons", "Recommendations"):
        assert line in page
    assert "The model's suggestion, no source cited" in page
    assert any(item.value.endswith("AI draft, approved by the coach") for item in at.caption)


def _run_limiter(monkeypatch):
    """Give the page's runs a session limiter of the test's own, as a guest's (T11.68)."""
    from src import guard

    limiter = guard.RateLimiter()
    monkeypatch.setattr(account_view, "limiter", lambda: limiter)
    return limiter


def test_the_session_rate_limit_stops_a_new_run(monkeypatch, coach_world):
    """A review counts against the session's limit: at the limit no model is called."""

    fake = _model(monkeypatch, GOOD)
    at = _week(monkeypatch)
    limiter = _run_limiter(monkeypatch)
    limiter.total = limiter.per_session
    _button(at, "Draft weekly review").click()
    at.run(timeout=30)
    assert any("reached its limit" in item.value for item in at.warning)
    assert fake.calls == [] and _stored() == []


def test_a_store_that_fails_during_a_run_shows_its_fixed_message(monkeypatch, coach_world):
    """The store's fixed message shows after the rerun, not lost to it (code review round 2)."""
    from src import account as accounts

    def unavailable(*args, **kwargs):
        """Fail as a store that cannot be used does."""
        raise accounts.StoreUnavailable

    _model(monkeypatch, GOOD)
    at = _week(monkeypatch)
    monkeypatch.setattr(view.review, "start_review", unavailable)
    _button(at, "Draft weekly review").click()
    at.run(timeout=30)
    assert any("cannot be opened right now" in item.value for item in at.error)


def test_too_many_starts_in_the_window_are_refused_with_the_wait(monkeypatch, coach_world):
    """The window limit: the coach is told how long to wait, and no model is called."""

    fake = _model(monkeypatch, GOOD)
    at = _week(monkeypatch)
    limiter = _run_limiter(monkeypatch)
    for _ in range(limiter.per_window):
        assert limiter.try_acquire() is None
    _button(at, "Draft weekly review").click()
    at.run(timeout=30)
    assert any("starting reviews too fast" in item.value for item in at.warning)
    assert fake.calls == [] and _stored() == []


def test_a_store_that_fails_on_a_decision_shows_its_fixed_message(monkeypatch, coach_world):
    """Approve with the store failing: its fixed message shows after the rerun, nothing changes."""
    from src import account as accounts

    def unavailable(*args, **kwargs):
        """Fail as a store that cannot be used does."""
        raise accounts.StoreUnavailable

    at = _drafted(monkeypatch, GOOD)
    monkeypatch.setattr(view.review, "decide_review", unavailable)
    _button(at, "Approve").click()
    at.run(timeout=30)
    assert any("cannot be opened right now" in item.value for item in at.error)
    [row] = _stored()
    assert row["status"] == "PENDING_REVIEW"


# T10.2: a recommendation's kcal fields, shown, edited and checked by arithmetic.

# The floor is always an allowed number, so the model's draft passes the number check with it.
WITH_TARGET = json.dumps(
    {**json.loads(GOOD), "recommendations": [{**NUTRITION, "target_kcal": 1200}]}
)
UI = {
    "en": {
        "draft": "Draft weekly review",
        "edit": "Edit",
        "save": "Approve my edit",
        # The page's Markdown source: a value is escaped (tables.one_line), its label apart.
        "target": f"Proposed target: {tables.one_line('1,200 kcal')}",
        "change_label": "Change to the current target (kcal a day)",
        "refused": "Your edit was not saved: a recommendation, or a possible reason",
    },
    "de": {
        "draft": "Wochenbericht entwerfen",
        "edit": "Bearbeiten",
        "save": "Meine Bearbeitung freigeben",
        "target": f"Vorgeschlagenes Ziel: {tables.one_line('1.200 kcal')}",
        "change_label": "Änderung des aktuellen Ziels (kcal pro Tag)",
        "refused": "Ihre Bearbeitung wurde nicht gespeichert: eine Empfehlung oder ein möglicher",
    },
}


def _set_alex_target(kcal: float) -> None:
    """Have the canary coach set Alex's daily target from today, after the draft."""
    from src.store import records

    with db.connect() as conn:
        records.add_client_target(
            conn,
            USER_ID,
            ALEX,
            kcal=kcal,
            protein_g=150.0,
            carbs_g=150.0,
            fat_g=50.0,
            effective_from=TODAY,
        )


def _kcal_key(field: str) -> str:
    """Return the edit form's widget key of the first recommendation's kcal field."""
    [row] = _stored()
    return f"weekly_review_edit_{row['id']}_recommendations_0_{field}"


def _open_edit(at: AppTest, language: str) -> AppTest:
    """Open the edit form of the waiting draft."""
    _button(at, UI[language]["edit"]).click()
    return at.run(timeout=30)


def _approve_edit(at: AppTest, language: str) -> AppTest:
    """Submit the edit form."""
    [submit] = [item for item in at.button if item.label == UI[language]["save"]]
    submit.click()
    return at.run(timeout=30)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_coach_sees_a_recommendation_s_kcal_target_beside_its_text(
    monkeypatch, coach_world, language
):
    """The draft's target_kcal is shown under its recommendation, in the page's language."""
    at = _drafted(monkeypatch, WITH_TARGET, language=language)
    assert UI[language]["target"] in page_text(at)


@pytest.mark.parametrize("language", ["en", "de"])
def test_an_edit_s_kcal_change_below_the_floor_is_refused(monkeypatch, coach_world, language):
    """-600 from the 1,500 kcal target set after the draft fails; the review keeps waiting."""
    at = _open_edit(_drafted(monkeypatch, GOOD, language=language), language)
    box = at.number_input(key=_kcal_key("kcal_change"))
    assert box.label == UI[language]["change_label"] and box.value is None
    _set_alex_target(1500.0)
    box.set_value(-600)
    at = _approve_edit(at, language)
    assert UI[language]["refused"] in page_text(at)
    [row] = _stored()
    assert row["status"] == "PENDING_REVIEW"
    # The form stays open with the coach's figure, so it can be fixed.
    assert at.number_input(key=_kcal_key("kcal_change")).value == -600


def test_an_edit_changes_the_kcal_fields(monkeypatch, coach_world):
    """The coach changes the target and sets a change that passes; the client reads them."""
    # AppTest cannot send an empty number box (a browser sends None); clearing is tested on
    # edited_text() below.
    at = _open_edit(_drafted(monkeypatch, WITH_TARGET), "en")
    assert at.number_input(key=_kcal_key("target_kcal")).value == 1200
    _set_alex_target(1800.0)
    at.number_input(key=_kcal_key("target_kcal")).set_value(1500)
    at.number_input(key=_kcal_key("kcal_change")).set_value(-300)
    at = _approve_edit(at, "en")
    assert "Your edited review was approved: the client can now read it." in page_text(at)
    with db.connect() as conn:
        [seen] = reviews.list_reviews(conn, ALEX, ALEX)
    recommendation = seen["final"]["recommendations"][0]
    assert (recommendation["target_kcal"], recommendation["kcal_change"]) == (1500, -300)


def test_the_edited_text_takes_the_kcal_fields_and_a_cleared_box_as_none():
    """edited_text(): a number replaces the field, a cleared box (None) empties it."""
    draft = json.loads(WITH_TARGET)
    found = view.edited_text(
        draft,
        {
            ("recommendations", 0, "target_kcal"): None,
            ("recommendations", 0, "kcal_change"): -300.0,
        },
    )
    recommendation = found["recommendations"][0]
    assert (recommendation["target_kcal"], recommendation["kcal_change"]) == (None, -300)
    assert isinstance(recommendation["kcal_change"], int)


@pytest.mark.parametrize(
    ("language", "approve", "message"),
    [
        ("en", "Approve", "The draft was not approved: checked against the client's target"),
        ("de", "Freigeben", "Der Entwurf wurde nicht freigegeben: geprüft am heutigen Ziel"),
    ],
)
def test_approve_refuses_a_draft_change_below_the_floor_of_today_s_target(
    monkeypatch, coach_world, language, approve, message
):
    """-600 passes against the week's 2,500 kcal; after a new 1,500 target, Approve is refused."""
    from src.rag.retriever import RetrievedChunk
    from src.store import records

    chunk = RetrievedChunk(
        "Made-up text: a deficit of about 600 kcal a day was used in these studies.",
        {
            "source_id": "3",
            "chunk_index": 1,
            "title": "Made-up energy review",
            "year": 2020,
            "evidence_tier": 2,
            "topics": ["energy_balance"],
        },
        0.3,
    )
    monkeypatch.setattr(review, "_search", lambda context, topics: [chunk])
    with db.connect() as conn:
        records.add_client_target(
            conn,
            USER_ID,
            ALEX,
            kcal=2500.0,
            protein_g=150.0,
            carbs_g=250.0,
            fat_g=70.0,
            effective_from=MONDAY,
        )
    change = {
        **NUTRITION,
        "text": "Consider a 600 kcal deficit [S1].",
        "evidence": ["S1"],
        "model_suggestion": False,
        "kcal_change": -600,
    }
    reply = json.dumps({**json.loads(GOOD), "recommendations": [change]})
    at = _drafted(monkeypatch, reply, language=language)
    [row] = _stored()
    assert row["status"] == "PENDING_REVIEW"
    _set_alex_target(1500.0)
    _button(at, approve).click()
    at.run(timeout=30)
    assert any(message in item.value for item in at.main.warning)
    [row] = _stored()
    assert row["status"] == "PENDING_REVIEW"


@pytest.mark.parametrize(
    ("language", "line"),
    [
        ("en", f"Proposed target: {tables.one_line('1,800 kcal (-300)')}"),
        ("de", f"Vorgeschlagenes Ziel: {tables.one_line('1.800 kcal (-300)')}"),
    ],
)
def test_a_gymer_reads_an_approved_review_s_kcal_fields(monkeypatch, language, line):
    """My week shows the approved review's target and change beside its recommendation."""
    store_account("gymer", profile=PROFILE)
    item = {**NUTRITION, "target_kcal": 1800, "kcal_change": -300}
    draft = {**json.loads(GOOD), "recommendations": [item], "language": language, "sources": {}}
    with db.connect() as conn:
        users.create_user(conn, "coach-kai", "coach", "Coach Kai")
        _pair(conn, "coach-kai", USER_ID, ("nutrition",))
        found = reviews.save_review(
            conn,
            "coach-kai",
            USER_ID,
            period_start=MONDAY,
            metrics={},
            data_quality={},
            draft=draft,
            model_version=config.REVIEW_MODEL,
            prompt_version="0123456789ab",
        )
        reviews.decide_review(conn, "coach-kai", found, "approve")
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.MY_WEEK)
    assert line in page_text(at)


# --- The client's messages in the draft (T11.14) -------------------------------------------------

REPORTED = {"text": "The client reported sleeping 5 hours in a busy week.", "messages": ["M1"]}
WITH_REPORT = json.dumps({**json.loads(GOOD), "client_reported": [REPORTED]})
NO_MESSAGES = {
    "en": "This draft holds no statement from the client's messages.",
    "de": "Dieser Entwurf enthält keine Aussage aus den Nachrichten des Klienten.",
}


def _alex_thread(conn) -> int:
    """Return the canary coach's relationship with Alex."""
    row = conn.execute(
        "SELECT id FROM coach_clients WHERE coach_id = ? AND client_id = ?", (USER_ID, ALEX)
    ).fetchone()
    return row["id"]


def _give_review_use(conn) -> None:
    """Switch Alex's review use of consent (b) on under its current text."""
    from src import coach_thread
    from src.store import ai_consents

    ai_consents.give(
        conn,
        ALEX,
        coach_thread.PURPOSE,
        coach_thread.use_version("review"),
        _alex_thread(conn),
        "review",
    )


def _alex_says(conn, text: str, when: str = "2026-10-27T08:00:00+00:00") -> None:
    """Store a message from Alex in the review's week."""
    conn.execute(
        "INSERT INTO messages (relationship_id, sender_id, text, created_at) VALUES (?, ?, ?, ?)",
        (_alex_thread(conn), ALEX, crypto.seal(conn, text, crypto.MESSAGE_TEXT), when),
    )


def _left_out_warnings(at: AppTest) -> list[str]:
    """Return the main area's warnings about client messages left out by the checks."""
    words = ("left out by the app's checks", "von den Prüfungen der App ausgelassen")
    return [
        str(item.value)
        for item in at.main.warning
        if any(word in str(item.value) for word in words)
    ]


def _captions(at: AppTest) -> str:
    """Return the main area's captions as one text."""
    return "\n".join(str(item.value) for item in at.main.caption)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("case", ["use off", "no message"])
def test_the_coach_sees_the_same_neutral_line_whether_the_use_is_off_or_there_was_no_message(
    monkeypatch, coach_world, language, case
):
    """One line in both cases, so the page never says which choice the client made."""
    with db.connect() as conn:
        if case == "use off":
            _alex_says(conn, "Slept only 5 hours this week.")
        else:
            _give_review_use(conn)
    at = _drafted(monkeypatch, GOOD, language=language)
    assert NO_MESSAGES[language] in _captions(at)
    assert not _left_out_warnings(at)


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_reported_statement_is_shown_under_its_own_heading_with_the_left_out_count(
    monkeypatch, coach_world, language
):
    """The statement sits under "From the client's messages"; the refused message is counted."""
    with db.connect() as conn:
        _give_review_use(conn)
        _alex_says(conn, "Slept only 5 hours, busy week at work.")
        _alex_says(conn, "I think I tore a ligament in my knee, it really hurts")
    at = _drafted(monkeypatch, WITH_REPORT, language=language)
    page = page_text(at)
    heading = {"en": "From the client's messages", "de": "Aus den Nachrichten des Klienten"}
    assert f"**{heading[language]}**" in page
    assert tables.one_line(REPORTED["text"]) in page
    assert NO_MESSAGES[language] not in _captions(at)
    [warning] = _left_out_warnings(at)
    assert warning.startswith("1 ")
    # One message is named in the singular.
    singular = {"en": "messages was left out", "de": "1 Nachricht des Klienten wurde"}
    assert singular[language] in warning
    assert "tore a ligament" not in page


@pytest.mark.parametrize(("count", "key"), [(1, "_one"), (2, ""), (5, "")])
def test_the_left_out_warning_is_singular_for_one_message_only(count, key):
    """One message gets the singular text, more get the plural one with their count."""
    for lang in ("en", "de"):
        text = i18n.t(f"review.messages_left_out{key}", lang, count=count)
        assert text.startswith(f"{count} ")
    assert "were" in i18n.t("review.messages_left_out", "en", count=2)


def test_the_edit_form_shows_a_reported_statement_and_the_coach_may_remove_it(
    monkeypatch, coach_world
):
    """An emptied statement drops out of the edit; the approved review keeps the rest."""
    with db.connect() as conn:
        _give_review_use(conn)
        _alex_says(conn, "Slept only 5 hours, busy week at work.")
    at = _drafted(monkeypatch, WITH_REPORT)
    _button(at, "Edit").click()
    at.run(timeout=30)
    [row] = _stored()
    key = view._edit_key({"id": row["id"]}, "client_reported", 0, "text")
    assert at.text_area(key=key).value == REPORTED["text"]
    at.text_area(key=key).set_value("")
    [save] = [item for item in at.main.button if item.label == "Approve my edit"]
    save.click()
    at.run(timeout=30)
    [approved] = [item for item in _stored() if item["status"] == "APPROVED"]
    final = json.loads(approved["final"])
    assert final["client_reported"] == [] and final["messages"] == {}


def _gymer_review(with_report: bool, profile: bool = True) -> int:
    """Store the signed-in gymer's coach and one approved review, with a report or without."""
    from src import coach_thread
    from src.store import ai_consents

    if profile:
        store_account("gymer", profile=PROFILE)
    else:
        store_account("gymer")
    with db.connect() as conn:
        users.create_user(conn, "coach-kai", "coach", "Coach Kai")
        thread = _pair(conn, "coach-kai", USER_ID, ("nutrition",))
        version = coach_thread.use_version("review")
        ai_consents.give(conn, USER_ID, coach_thread.PURPOSE, version, thread, "review")
        draft = json.loads(WITH_REPORT if with_report else GOOD)
        found = reviews.save_review(
            conn,
            "coach-kai",
            USER_ID,
            period_start=MONDAY,
            metrics={},
            data_quality={},
            draft={**draft, "language": "en", "sources": {}, "messages": {"M1": 1}},
            model_version=config.REVIEW_MODEL,
            prompt_version="0123456789ab",
        )
        reviews.decide_review(conn, "coach-kai", found, "approve", review_use_version=version)
    return found


@pytest.mark.parametrize(
    ("language", "heading", "button"),
    [
        ("en", "From the client's messages", "Delete review"),
        ("de", "Aus den Nachrichten des Klienten", "Bericht löschen"),
    ],
)
def test_the_gymer_reads_a_reported_statement_labelled_and_may_delete_the_review(
    monkeypatch, language, heading, button
):
    """The label in both languages; the delete needs the box ticked, then the review is gone."""
    _gymer_review(with_report=True)
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.MY_WEEK)
    page = page_text(at)
    assert f"**{heading}**" in page and tables.one_line(REPORTED["text"]) in page
    # The note says the coach may draft the week again, and how to keep the messages out of it.
    switch_off = {
        "en": "switch off the weekly review use on the Messages page",
        "de": "die Nutzung für Wochenberichte auf der Seite Nachrichten aus",
    }[language]
    assert switch_off in page
    [delete] = [item for item in at.main.button if item.label == button]
    assert delete.disabled
    [box] = at.main.checkbox
    box.check().run(timeout=30)
    [delete] = [item for item in at.main.button if item.label == button]
    delete.click().run(timeout=30)
    assert _stored() == []
    done = {"en": "The review was deleted.", "de": "Der Bericht wurde gelöscht."}[language]
    assert done in page_text(at)


def test_a_review_without_a_reported_statement_offers_no_delete(monkeypatch):
    """My week stays read-only for a review that drew on no message."""
    _gymer_review(with_report=False)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_WEEK)
    assert "Delete review" not in _labels(at)
    assert "From the client's messages" not in page_text(at)


def test_a_gymer_without_a_profile_still_reads_and_deletes_a_review_with_statements(monkeypatch):
    """Consent (b) says such a review is read and deleted on My week: no profile is needed."""
    _gymer_review(with_report=True, profile=False)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_WEEK)
    page = page_text(at)
    assert "From the client's messages" in page and tables.one_line(REPORTED["text"]) in page
    # Only the statements: the observations and recommendations wait for a profile (T11.7).
    assert "The client logged 3 of 7 days." not in page and "Recommendations" not in page
    [box] = at.main.checkbox
    box.check().run(timeout=30)
    [delete] = [item for item in at.main.button if item.label == "Delete review"]
    delete.click().run(timeout=30)
    assert _stored() == []
    assert "The review was deleted." in page_text(at)


def _gymer_noted_review() -> int:
    """Store the signed-in gymer's coach and one approved review drafted with notes."""
    from src import client_notes
    from src.store import ai_consents, notes

    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        users.create_user(conn, "coach-kai", "coach", "Coach Kai")
        thread = _pair(conn, "coach-kai", USER_ID, ("nutrition",))
        version = client_notes.version()
        ai_consents.give(conn, USER_ID, "client_notes", version, thread)
        note = notes.add_client_note(
            conn,
            "coach-kai",
            USER_ID,
            "food_preference",
            "Likes oats.",
            version,
            prompt_version="0123456789ab",
        )
        found = reviews.save_review(
            conn,
            "coach-kai",
            USER_ID,
            period_start=MONDAY,
            metrics={},
            data_quality={},
            draft={
                **json.loads(GOOD),
                "language": "en",
                "sources": {},
                reviews.NOTES_KEY: True,
            },
            model_version=config.REVIEW_MODEL,
            prompt_version="0123456789ab",
            notes_version=version,
            note_ids=[note],
        )
        reviews.decide_review(conn, "coach-kai", found, "approve", notes_version=version)
    return found


@pytest.mark.parametrize(
    ("language", "button"), [("en", "Delete review"), ("de", "Bericht löschen")]
)
def test_the_gymer_may_delete_a_review_drafted_with_notes(monkeypatch, language, button):
    """A review drafted with notes, with no statement, says so and is deleted once confirmed."""
    _gymer_noted_review()
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.MY_WEEK)
    page = page_text(at)
    assert i18n.t("my_week.delete_note_notes", language) in page
    # How to keep the notes out of the week's next draft: the notes' own switch.
    switch = {"en": "Your coach's notes about you", "de": "Die Notizen Ihres Coachs"}
    assert switch[language] in i18n.t("my_week.delete_note_notes", language)
    assert i18n.t("my_week.delete_note", language) not in page
    [box] = at.main.checkbox
    box.check().run(timeout=30)
    [delete] = [item for item in at.main.button if item.label == button]
    delete.click().run(timeout=30)
    assert _stored() == []


def test_a_gymer_without_a_profile_sees_no_review_without_statements(monkeypatch):
    """Only the reviews the consent text promises are shown before a profile is saved."""
    _gymer_review(with_report=False, profile=False)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_WEEK)
    assert "Delete review" not in _labels(at)
    assert "The client logged 3 of 7 days." not in page_text(at)


@pytest.mark.parametrize(
    ("language", "clause"),
    [
        ("en", "if the client allows it, from the client's own messages of that week"),
        ("de", "wenn der Klient es erlaubt, aus seinen eigenen Nachrichten dieser Woche"),
    ],
)
def test_the_coachs_review_intro_says_the_draft_may_read_the_clients_messages(
    monkeypatch, coach_world, language, clause
):
    """The intro names the messages as an input, neutrally, whatever this client chose."""
    _model(monkeypatch, GOOD)
    at = _week(monkeypatch, language=language)
    assert clause in _captions(at)


def test_a_gymer_without_a_profile_never_sees_the_review_s_kcal_target(monkeypatch):
    """A coach's target in a recommendation stays behind T11.7's profile gate."""
    from src import coach_thread
    from src.store import ai_consents

    store_account("gymer")
    with db.connect() as conn:
        users.create_user(conn, "coach-kai", "coach", "Coach Kai")
        thread = _pair(conn, "coach-kai", USER_ID, ("nutrition",))
        version = coach_thread.use_version("review")
        ai_consents.give(conn, USER_ID, coach_thread.PURPOSE, version, thread, "review")
        draft = {
            **json.loads(WITH_REPORT),
            "recommendations": [{**NUTRITION, "target_kcal": 1777}],
        }
        found = reviews.save_review(
            conn,
            "coach-kai",
            USER_ID,
            period_start=MONDAY,
            metrics={},
            data_quality={},
            draft={**draft, "language": "en", "sources": {}, "messages": {"M1": 1}},
            model_version=config.REVIEW_MODEL,
            prompt_version="0123456789ab",
        )
        reviews.decide_review(conn, "coach-kai", found, "approve", review_use_version=version)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_WEEK)
    page = page_text(at)
    assert tables.one_line(REPORTED["text"]) in page
    assert "1,777" not in page and "1777" not in page


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("ended", [False, True])
def test_a_gymer_without_a_profile_reads_the_review_s_questions_with_no_ask_box(
    monkeypatch, language, ended
):
    """Read-only questions; the profile note only while the review is open, else "closed"."""
    from src.store import questions as store_questions

    found = _gymer_review(with_report=True, profile=False)
    with db.connect() as conn:
        store_questions.ask_question(conn, USER_ID, found, "CANARY-Q why so few days?")
        store_questions.answer_question(conn, "coach-kai", found, "CANARY-A log every meal")
        if ended:
            [relationship] = conn.execute("SELECT id FROM coach_clients").fetchall()
            users.end_relationship(conn, USER_ID, relationship[0])
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.MY_WEEK)
    page = page_text(at)
    # The thread draws each text with st.text, as plain text.
    plain = [str(item.value) for item in at.main.text]
    assert "CANARY-Q why so few days?" in plain and "CANARY-A log every meal" in plain
    assert (i18n.t("questions.profile_first", language) in page) is not ended
    assert (i18n.t("questions.closed", language) in page) is ended
    assert not [item for item in at.main.button if item.label == i18n.t("questions.ask", language)]


# --- The logo (T11.27) ---------------------------------------------------------------------------


def _store_fails(*args, **kwargs):
    """Fail as a store that cannot be used does."""
    from src import account as accounts

    raise accounts.StoreUnavailable


@pytest.mark.parametrize(
    ("language", "working"),
    [("en", "Drafting the review"), ("de", "Der Bericht wird entworfen")],
)
def test_the_logo_works_while_the_review_is_drafted(monkeypatch, coach_world, language, working):
    """The model is called with the logo in working; the pending draft's run shows none."""
    log = LogoLog(monkeypatch)
    log.on_structured_calls(ScriptedTranslator)
    at = _drafted(monkeypatch, GOOD, language=language)
    assert log.at_call == ["working"]
    assert working in log.labels[0]
    assert logo_states(at) == []  # a draft waiting is no moment


@pytest.mark.parametrize("edited", [False, True])
def test_approving_plays_done_once(monkeypatch, coach_world, edited):
    """An approval, as it is or edited: done in the run that shows its success, then nothing."""
    at = _drafted(monkeypatch, GOOD)
    if edited:
        at = _edit(at, "Three days logged; ask about the weekend.")
    else:
        _button(at, "Approve").click()
        at.run(timeout=30)
    assert logo_states(at) == ["done"]
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_refused_edit_plays_nothing(monkeypatch, coach_world):
    """An edit the checks refuse is no failure of the logo's actions."""
    at = _edit(_drafted(monkeypatch, GOOD), "Signs of an eating disorder.")
    assert logo_states(at) == []


def test_rejecting_plays_nothing(monkeypatch, coach_world):
    """A rejection is no moment of the logo."""
    at = _drafted(monkeypatch, GOOD)
    _button(at, "Reject").click()
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_model_error_while_drafting_plays_error_once(monkeypatch, coach_world):
    """A timeout: error in the run that shows its box, nothing in the next."""
    at = _drafted(monkeypatch, llm.LLMTimeoutError(diagnostic="x"))
    assert logo_states(at) == ["error"]
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_missing_prompt_plays_error(monkeypatch, coach_world, tmp_path):
    """No instruction file: the press fails and the logo wobbles."""
    monkeypatch.setattr(config, "REVIEW_PROMPT_PATH", tmp_path / "missing.md")
    at = _drafted(monkeypatch, GOOD)
    assert logo_states(at) == ["error"]


def test_a_store_failure_while_drafting_plays_error(monkeypatch, coach_world):
    """The store failing during the run is the press's failure."""
    _model(monkeypatch, GOOD)
    at = _week(monkeypatch)
    monkeypatch.setattr(view.review, "start_review", _store_fails)
    _button(at, "Draft weekly review").click()
    at.run(timeout=30)
    assert logo_states(at) == ["error"]


@pytest.mark.parametrize(("decision", "plays"), [("Approve", ["error"]), ("Reject", [])])
def test_a_store_failure_on_a_decision_plays_error_only_for_an_approval(
    monkeypatch, coach_world, decision, plays
):
    """An approval that cannot be saved wobbles; a rejection's failure plays nothing."""
    at = _drafted(monkeypatch, GOOD)
    monkeypatch.setattr(view.review, "decide_review", _store_fails)
    _button(at, decision).click()
    at.run(timeout=30)
    assert at.error and logo_states(at) == plays


def test_the_rate_limit_plays_nothing_on_the_review(monkeypatch, coach_world):
    """A pause, not a failure: the warning only."""

    _model(monkeypatch, GOOD)
    at = _week(monkeypatch)
    limiter = _run_limiter(monkeypatch)
    limiter.total = limiter.per_session
    _button(at, "Draft weekly review").click()
    at.run(timeout=30)
    assert at.warning and logo_states(at) == []
