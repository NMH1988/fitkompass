"""UI tests for the coach's client notes and the gymer's list of them (T11.16, AC-57)."""

import json

import pytest
from streamlit.testing.v1 import AppTest

from src import client_notes, config, i18n, quota
from src.store import ai_consents, db, messages, notes
from tests.fakes import ScriptedTranslator
from tests.store_world import opened
from tests.test_app_account import PROFILE, USER_ID, signed_in, start, store_account
from tests.test_app_dashboards import ALEX, _gymer_with_week, _pair
from tests.test_app_sharing import open_page, page_text
from views import client_week, navigation, resources

pytestmark = pytest.mark.usefixtures("no_env_key")

CLIENT_TEXT = "CANARY-MSG I like oats for breakfast, no fish please"
GOOD = {"topic": "food_preference", "text": "Likes oats for breakfast.", "messages": ["m1"]}
SECOND = {"topic": "food_dislike", "text": "Dislikes fish.", "messages": ["m1"]}
INTOLERANT = {"topic": "food_dislike", "text": "Is lactose intolerant.", "messages": ["m1"]}
LABEL = {
    "en": "Drafted by AI, approved by the coach",
    "de": "Von der KI entworfen, vom Coach freigegeben",
}


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Store the coach with Alex, who shared nutrition, wrote a message and gave consent (e)."""
    store_account("coach", name="Coach Sam")
    prompt = tmp_path / "client_notes_system.md"
    prompt.write_text("Stand-in note prompt for the tests (the owner writes the real one).")
    monkeypatch.setattr(config, "NOTE_PROMPT_PATH", prompt)
    with db.connect() as conn:
        _gymer_with_week(conn, ALEX, "Alex")
        rel = _pair(conn, USER_ID, ALEX, ("nutrition",))
        messages.send_message(conn, ALEX, rel, CLIENT_TEXT)
        ai_consents.give(conn, ALEX, "client_notes", client_notes.version(), rel)
    return rel


def _model(monkeypatch, *proposed) -> ScriptedTranslator:
    """Make the note model a fake that proposes the notes."""
    plan = json.dumps({"notes": list(proposed)})
    fake = ScriptedTranslator(plans=[plan], model_name=config.NOTE_MODEL)
    monkeypatch.setattr(resources, "note_model", lambda: fake)
    return fake


def _open(monkeypatch, language="en") -> AppTest:
    """Open Alex's Client week page as the coach."""
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.CLIENT_WEEK)
    return at.selectbox(key=client_week.PICK_KEY).set_value(ALEX).run(timeout=30)


def _button(at: AppTest, label: str):
    """Return the main area's one button with the label."""
    [found] = [item for item in at.main.button if item.label == label]
    return found


def _stored() -> list[tuple[str, str]]:
    """Return the kind and text of every stored note."""
    with db.connect() as conn:
        rows = conn.execute("SELECT kind, text FROM client_notes")
        return [(r["kind"], opened(conn, "client_notes", r)["text"]) for r in rows]


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_section_says_what_a_note_never_holds_and_offers_the_draft(
    monkeypatch, world, language
):
    """The limit is on the page before any note, in both languages, with the draft button."""
    at = _open(monkeypatch, language)
    shown = page_text(at)
    assert i18n.t("client_notes.coach_title", language) in shown
    assert i18n.t("client_notes.coach_intro", language) in shown
    assert i18n.t("client_notes.none", language) in shown
    assert _button(at, i18n.t("client_notes.draft", language))


def test_the_drafts_show_as_cards_and_nothing_is_stored_before_the_decision(monkeypatch, world):
    """Press, see cards, nothing stored; approve one, edit one, reject one: two notes saved."""
    model = _model(monkeypatch, GOOD, SECOND, {**SECOND, "text": "Dislikes tuna."})
    at = _open(monkeypatch)
    _button(at, "Draft notes from the client's messages").click()
    at.run(timeout=30)
    assert "Proposed notes: decide each one" in page_text(at)
    assert len(model.calls) == 1 and _stored() == []
    assert CLIENT_TEXT in model.calls[0][1].text
    at.radio[1].set_value("Edit, then save")
    at.text_area[1].set_value("Dislikes fish and tuna.")
    at.radio[2].set_value("Reject")
    _button(at, "Save my decisions").click()
    at.run(timeout=30)
    assert _stored() == [
        ("food_preference", "Likes oats for breakfast."),
        ("food_dislike", "Dislikes fish and tuna."),
    ]
    shown = page_text(at)
    assert "2 notes saved." in shown and "Likes oats for breakfast." in shown
    assert LABEL["en"] in shown


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_saved_note_is_labelled_for_the_coach_in_both_languages(monkeypatch, world, language):
    """Every saved note carries the AI-drafted and coach-approved label."""
    with db.connect() as conn:
        notes.add_client_note(
            conn,
            USER_ID,
            ALEX,
            "goal_context",
            "Wants to run 5 km.",
            client_notes.version(),
            prompt_version="0123456789ab",
        )
    shown = page_text(_open(monkeypatch, language))
    assert LABEL[language] in shown and "Wants to run 5 km." in shown


def test_a_proposed_note_naming_an_intolerance_is_dropped_and_counted(monkeypatch, world):
    """The intolerance note never reaches a card; the page says one was dropped."""
    _model(monkeypatch, GOOD, INTOLERANT)
    at = _open(monkeypatch)
    _button(at, "Draft notes from the client's messages").click()
    at.run(timeout=30)
    shown = page_text(at)
    assert "1 proposed notes were dropped" in shown and "lactose" not in shown.lower()
    assert len(at.radio) == 1


def test_an_edit_the_checks_refuse_saves_nothing_and_says_why(monkeypatch, world):
    """An edited card naming an allergy asks again with its reason."""
    _model(monkeypatch, GOOD)
    at = _open(monkeypatch)
    _button(at, "Draft notes from the client's messages").click()
    at.run(timeout=30)
    at.radio[0].set_value("Edit, then save")
    at.text_area[0].set_value("Has a peanut allergy.")
    _button(at, "Save my decisions").click()
    at.run(timeout=30)
    assert "a note names an allergy or an intolerance" in page_text(at)
    assert _stored() == []


@pytest.mark.parametrize("case", ["no_consent", "no_message"])
def test_with_no_consent_or_no_message_the_line_is_the_same_and_no_model_runs(
    monkeypatch, world, case
):
    """The coach is told one neutral line either way, so (e) is not revealed."""
    with db.connect() as conn:
        if case == "no_consent":
            ai_consents.withdraw_notes(conn, ALEX, world)
        else:
            conn.execute("DELETE FROM messages")
    model = _model(monkeypatch, GOOD)
    at = _open(monkeypatch)
    _button(at, "Draft notes from the client's messages").click()
    at.run(timeout=30)
    assert "No notes could be drafted now." in page_text(at)
    assert model.calls == [] and _stored() == []


def test_the_coach_reads_notes_through_an_audited_read(monkeypatch, world):
    """Showing saved notes writes a `read` audit row with no value."""
    with db.connect() as conn:
        notes.add_client_note(
            conn,
            USER_ID,
            ALEX,
            "goal_context",
            "CANARY-NOTE runs 5 km.",
            client_notes.version(),
            prompt_version="0123456789ab",
        )
    _open(monkeypatch)
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM audit_log WHERE resource_type = ?", ("client_notes",)
            )
        ]
    assert {r["action"] for r in rows} == {"note_set", "read"}
    assert "CANARY-NOTE" not in repr(rows)


# --- The gymer's list ----------------------------------------------------------------------------


@pytest.fixture
def gymer_with_notes():
    """Store the signed-in gymer with a coach, consent (e) and two notes."""
    store_account("gymer", "Mia", profile=PROFILE)
    with db.connect() as conn:
        from src.store import users

        users.create_user(conn, "coach-ola", "coach", "Coach Ola")
        rel = users.start_relationship(conn, "coach-ola", USER_ID)
        version = client_notes.version()
        ai_consents.give(conn, USER_ID, "client_notes", version, rel)
        notes.add_client_note(
            conn,
            "coach-ola",
            USER_ID,
            "food_dislike",
            "Dislikes fish.",
            version,
            prompt_version="0123456789ab",
        )
        notes.add_client_note(
            conn,
            "coach-ola",
            USER_ID,
            "goal_context",
            "Wants to run.",
            version,
            prompt_version="0123456789ab",
        )
    return rel


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_gymer_reads_every_note_with_its_label_and_deletes_one(
    monkeypatch, gymer_with_notes, language
):
    """My data lists the notes with the coach and the label; one delete leaves the other."""
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.MY_DATA)
    shown = page_text(at)
    assert i18n.t("client_notes.own_title", language) in shown
    assert "Dislikes fish." in shown and "Wants to run." in shown
    assert LABEL[language] in shown and "Coach Ola" in shown
    # The limit of the checks: a list without health facts says nothing about health.
    assert i18n.t("client_notes.own_limit", language) in shown
    at.selectbox(key="client_notes_pick").set_value(
        at.selectbox(key="client_notes_pick").options[0]
    ).run(timeout=30)
    delete = [b for b in at.main.button if b.label == i18n.t("client_notes.delete", language)][0]
    delete.click()
    at.run(timeout=30)
    with db.connect() as conn:
        left = [n["text"] for n in notes.list_own_notes(conn, USER_ID)]
    assert len(left) == 1


def test_deleting_a_note_deletes_the_run_thread_of_a_noted_pending_review(
    monkeypatch, gymer_with_notes
):
    """The page hands the threads the delete returns to the checkpointer's delete, and says done."""
    from tests import test_app_client_notes_consent as consent_tests

    consent_tests.noted_pending("coach-ola", gymer_with_notes)
    asked = consent_tests.spy_thread_deletes(monkeypatch)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_DATA)
    at.selectbox(key="client_notes_pick").set_value(
        at.selectbox(key="client_notes_pick").options[0]
    ).run(timeout=30)
    [delete] = [b for b in at.main.button if b.label == "Delete this note"]
    delete.click()
    at.run(timeout=30)
    assert asked == [[consent_tests.NOTED_THREAD]]
    assert "Note deleted." in page_text(at)
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM ai_reviews").fetchone()[0] == 0


def test_a_gymer_with_no_notes_is_told_so(monkeypatch):
    """The list says nothing is kept, with no note and no delete button."""
    store_account("gymer", "Mia", profile=PROFILE)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_DATA)
    assert "No notes are kept about you." in page_text(at)
    assert i18n.t("client_notes.own_limit", "en") in page_text(at)
    assert not [b for b in at.main.button if b.label == "Delete this note"]


def test_a_coach_has_no_notes_list_on_my_data(monkeypatch, world):
    """The coach's My data page shows no list of notes about a client."""
    at = open_page(start(monkeypatch, user=signed_in()), navigation.MY_DATA)
    assert "Notes your coach's AI drafted about you" not in page_text(at)


def _day_used_up(monkeypatch) -> None:
    """Allow one request a day and use it up for the signed-in coach in the store (T11.68)."""
    monkeypatch.setattr(config, "RATE_LIMIT_PER_DAY", 1)
    assert quota.StoreRateLimiter(config.STORE_PATH, USER_ID).try_acquire() is None


def test_the_coach_s_day_used_up_in_the_store_makes_no_model_call(monkeypatch, world):
    """The store's limit counts the coach's requests of the day, so a press calls no model."""
    model = _model(monkeypatch, GOOD)
    _day_used_up(monkeypatch)
    at = _open(monkeypatch)
    _button(at, "Draft notes from the client's messages").click()
    at.run(timeout=30)
    assert i18n.t("drafts.rate_day", "en", limit=1) in page_text(at)
    assert model.calls == [] and _stored() == []
