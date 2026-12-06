"""UI tests for consent (e), the coach's notes about the gymer, on Messages (T11.16)."""

import json

import pytest
from streamlit.testing.v1 import AppTest

from src import client_notes, i18n
from src.store import ai_consents, db, notes
from tests.test_app_account import PROFILE, USER_ID, store_account, texts
from tests.test_app_messages import _end, _pair, _run, _user

pytestmark = pytest.mark.usefixtures("no_env_key")

COACH = "coach-ola"
LABELS = {
    "en": ("Allow notes", "Stop notes", "Notes: on", "Notes: off"),
    "de": ("Notizen erlauben", "Notizen beenden", "Notizen: ein", "Notizen: aus"),
}


@pytest.fixture
def thread():
    """Store the signed-in gymer with a profile, their coach Ola and their thread."""
    store_account("gymer", "Mia", profile=PROFILE)
    _user(COACH, "coach", "Coach Ola")
    return _pair(COACH, USER_ID)


def _given(thread_id: int) -> bool:
    """Return whether the gymer's consent (e) holds for its current text."""
    with db.connect() as conn:
        return ai_consents.is_given(
            conn, USER_ID, "client_notes", client_notes.version(), thread_id
        )


def _buttons(at: AppTest, label: str) -> list:
    """Return the page's buttons with this label."""
    return [item for item in at.button if item.label == label]


@pytest.mark.parametrize("language", ["en", "de"])
def test_consent_e_names_the_coach_the_recipients_and_the_limits_in_both_languages(
    monkeypatch, thread, language
):
    """The text names the coach, OpenRouter and OpenAI, what is kept, and what notes never hold."""
    at = _run(monkeypatch, language=language)
    page = texts(at)
    assert i18n.t("client_notes.title", language) in page
    assert "Coach Ola" in page and "OpenRouter" in page and "OpenAI" in page
    # The limits the ticket asks the text to state: an empty list says nothing about health.
    keywords = {
        "en": (
            "allergies, intolerances, conditions and injuries",
            "can miss some",
            "halal",
            "My data",
        ),
        "de": (
            "Allergien, Unverträglichkeiten, Erkrankungen und Verletzungen",
            "manche übersehen",
            "halal",
            "Meine Daten",
        ),
    }[language]
    for word in keywords:
        assert word in page
    assert LABELS[language][3] in page and not _given(thread)


@pytest.mark.parametrize("language", ["en", "de"])
def test_consent_e_is_given_and_withdrawn_in_one_click_each(monkeypatch, thread, language):
    """One click gives it, one withdraws it and deletes the coach's notes about the gymer."""
    allow, stop, on, off = LABELS[language]
    at = _run(monkeypatch, language=language)
    _buttons(at, allow)[0].click()
    at.run(timeout=30)
    assert _given(thread) and on in texts(at)
    with db.connect() as conn:
        notes.add_client_note(
            conn, COACH, USER_ID, "food_preference", "likes rice", client_notes.version()
        )
    _buttons(at, stop)[0].click()
    at.run(timeout=30)
    assert not _given(thread) and off in texts(at)
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM client_notes").fetchone()[0] == 0


def test_consent_b_does_not_give_consent_e_and_e_does_not_switch_b_on(monkeypatch, thread):
    """Giving (e) leaves consent (b)'s uses off: the two consents are separate."""
    at = _run(monkeypatch)
    _buttons(at, "Allow notes")[0].click()
    at.run(timeout=30)
    with db.connect() as conn:
        rows = conn.execute("SELECT purpose FROM ai_consents").fetchall()
    assert [row[0] for row in rows] == ["client_notes"]


def test_consent_e_under_an_older_text_asks_again_and_can_be_stopped(monkeypatch, thread):
    """An older text counts as off: the page says so and offers both buttons."""
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, "client_notes", "0123456789ab", thread)
    at = _run(monkeypatch)
    assert "The text of this consent has changed" in texts(at)
    # What happens to the notes kept under the earlier text meanwhile (kept, read by nobody).
    assert "neither your coach nor the AI reads the notes kept about you" in texts(at)
    assert _buttons(at, "Allow notes") and _buttons(at, "Stop notes")
    _buttons(at, "Stop notes")[0].click()
    at.run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, "client_notes", thread) is None


def test_an_ended_thread_shows_no_consent_e(monkeypatch, thread):
    """Consent (e) belongs to the relationship: after the end there is nothing to give."""
    _end(COACH, thread)
    at = _run(monkeypatch)
    assert not _buttons(at, "Allow notes") and "Your coach's notes about you" not in texts(at)


def test_the_version_ignores_the_coachs_name_and_changes_with_the_text():
    """A coach renaming themselves asks nobody again; the version is 12 hex characters."""
    version = client_notes.version()
    assert len(version) == 12 and set(version) <= set("0123456789abcdef")
    assert client_notes.text("en", "Coach Ola") != client_notes.text("en", "Coach Bo")
    assert client_notes.version() == version


NOTED_THREAD = "review-" + "a" * 32


def noted_pending(coach: str, rel: int) -> None:
    """Store a pending review of USER_ID drafted with the stored notes, with a run thread ID."""
    from src import config
    from src.store import reviews, users
    from tests.test_agent_review import MONDAY, _draft

    with db.connect() as conn:
        users.set_consent(conn, USER_ID, rel, "nutrition", True)
        given = [note["id"] for note in notes.list_own_notes(conn, USER_ID)]
        reviews.save_review(
            conn,
            coach,
            USER_ID,
            period_start=MONDAY,
            metrics={},
            data_quality={},
            draft={**json.loads(_draft()), reviews.NOTES_KEY: True},
            model_version=config.REVIEW_MODEL,
            prompt_version="0123456789ab",
            thread_id=NOTED_THREAD,
            notes_version=client_notes.version(),
            note_ids=given,
        )


def spy_thread_deletes(monkeypatch) -> list:
    """Record every list of run threads a page asks review_threads.delete_ids() to delete."""
    from src.agent import review_threads

    asked: list = []
    monkeypatch.setattr(
        review_threads, "delete_ids", lambda path, threads: asked.append(list(threads))
    )
    return asked


def test_stopping_notes_deletes_the_run_thread_of_a_noted_pending_review(monkeypatch, thread):
    """The page hands the threads the withdrawal returns to the checkpointer's delete."""
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, "client_notes", client_notes.version(), thread)
        notes.add_client_note(
            conn, COACH, USER_ID, "food_preference", "likes rice", client_notes.version()
        )
    noted_pending(COACH, thread)
    asked = spy_thread_deletes(monkeypatch)
    at = _run(monkeypatch)
    _buttons(at, "Stop notes")[0].click()
    at.run(timeout=30)
    assert asked == [[NOTED_THREAD]]
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM ai_reviews").fetchone()[0] == 0
