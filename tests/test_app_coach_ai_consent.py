"""UI tests for consent (b), the coach's AI and the client's thread, on Messages (T11.6a)."""

import pytest
from streamlit.testing.v1 import AppTest

from src import chat, coach_thread
from src.i18n import TEXT
from src.store import ai_consents, db, users
from tests.test_app_account import PROFILE, USER_ID, store_account, texts
from tests.test_app_messages import _pair, _run, _user

pytestmark = pytest.mark.usefixtures("no_env_key")

COACH = "coach-ola"


@pytest.fixture
def thread():
    """Store the signed-in gymer with a profile, their coach Ola and their thread."""
    store_account("gymer", "Mia", profile=PROFILE)
    _user(COACH, "coach", "Coach Ola")
    return _pair(COACH, USER_ID)


def _use_on(thread_id: int, use: str) -> bool:
    """Return whether the gymer's use of consent (b) holds for its current text."""
    with db.connect() as conn:
        return ai_consents.is_given(
            conn, USER_ID, "coach_thread", coach_thread.use_version(use), thread_id, use
        )


def _chat_on(thread_id: int) -> bool:
    """Return whether the gymer's `chat` use of consent (b) holds for its current text."""
    return _use_on(thread_id, "chat")


def _buttons(at: AppTest, label: str) -> list:
    """Return the page's buttons with this label."""
    return [item for item in at.button if item.label == label]


@pytest.mark.parametrize(
    ("language", "consent", "use", "switch_on", "switch_off"),
    [
        (
            "en",
            "Consent (Art. 9 GDPR) to AI help with your conversation with your coach, Coach Ola",
            "Coach Ola's AI chat reads your conversation.",
            "Switch on",
            "Switch off",
        ),
        (
            "de",
            "Einwilligung (Art. 9 DSGVO) in KI-Hilfe zu Ihrem Gespräch mit Ihrem Coach, Coach Ola",
            "Der KI-Chat von Coach Ola liest Ihr Gespräch.",
            "Einschalten",
            "Ausschalten",
        ),
    ],
)
def test_the_chat_use_names_the_coach_and_recipients_and_switches_in_one_click(
    monkeypatch, thread, language, consent, use, switch_on, switch_off
):
    """The text names the current coach, OpenRouter and OpenAI; one click on, one click off."""
    at = _run(monkeypatch, language=language)
    page = texts(at)
    assert consent in page and use in page
    assert "OpenRouter" in page and "OpenAI" in page
    assert not _chat_on(thread)
    _buttons(at, switch_on)[0].click()
    at.run(timeout=30)
    assert _chat_on(thread) and not _use_on(thread, "reply") and not _use_on(thread, "review")
    assert not _use_on(thread, "foods")
    # The chat use is on, the reply (T11.6b), review (T11.14) and foods (T11.15) uses still off:
    # switching one use leaves the others as they are.
    assert len(_buttons(at, switch_off)) == 1 and len(_buttons(at, switch_on)) == 3
    _buttons(at, switch_off)[0].click()
    at.run(timeout=30)
    assert not _chat_on(thread)
    with db.connect() as conn:
        rows = conn.execute("SELECT use, withdrawn_at FROM ai_consents").fetchall()
    assert [(row[0], row[1] is not None) for row in rows] == [("chat", True)]


def test_consent_a_does_not_switch_on_the_chat_use(monkeypatch, thread):
    """Giving consent (a) for drafts leaves consent (b)'s chat use off."""
    at = _run(monkeypatch)
    [give] = _buttons(at, "Give this consent")
    give.click()
    at.run(timeout=30)
    assert not _chat_on(thread)


def test_a_chat_use_set_under_an_older_text_asks_again_and_can_be_switched_off(monkeypatch, thread):
    """An older text counts as off: the page says so and offers both switches."""
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, "coach_thread", "0123456789ab", thread, "chat")
    at = _run(monkeypatch)
    assert "The text of this use has changed" in texts(at)
    assert _buttons(at, "Switch on") and _buttons(at, "Switch off")
    _buttons(at, "Switch off")[0].click()
    at.run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, "coach_thread", thread, "chat") is None


@pytest.mark.parametrize(
    ("language", "use", "switch_on", "switch_off"),
    [
        ("en", "Coach Ola's AI drafts replies to you.", "Switch on", "Switch off"),
        ("de", "Die KI von Coach Ola entwirft Antworten an Sie.", "Einschalten", "Ausschalten"),
    ],
)
def test_the_reply_use_starts_off_and_switches_in_one_click_beside_chat(
    monkeypatch, thread, language, use, switch_on, switch_off
):
    """The reply use (T11.6b) has its own text and row: one click on and off, chat unchanged."""
    at = _run(monkeypatch, language=language)
    assert use in texts(at)
    assert not _use_on(thread, "reply") and not _chat_on(thread)
    _buttons(at, switch_on)[1].click()  # the chat use's switch first, then the reply use's
    at.run(timeout=30)
    assert _use_on(thread, "reply") and not _chat_on(thread)
    _buttons(at, switch_off)[0].click()
    at.run(timeout=30)
    assert not _use_on(thread, "reply")
    with db.connect() as conn:
        rows = conn.execute("SELECT use, withdrawn_at FROM ai_consents").fetchall()
    assert [(row[0], row[1] is not None) for row in rows] == [("reply", True)]


def test_the_reply_use_has_a_version_of_its_own_and_leaves_the_chat_use_s():
    """Adding the reply use changed no other use's version: a chat switch already on stays on."""
    assert coach_thread.use_version("reply") != coach_thread.use_version("chat")
    # The chat use's version is its intro and its own text only; the reply text is not part of it.
    placeholder = "{coach}"
    parts = [
        "\n".join(
            (
                coach_thread.intro_text(lang, placeholder),
                coach_thread.use_text(lang, placeholder, "chat"),
            )
        )
        for lang in ("en", "de")
    ]
    assert coach_thread.use_version("chat") == chat.prompt_version("\n".join(parts))


@pytest.mark.parametrize(
    ("language", "sentences"),
    [
        (
            "en",
            (
                "the messages of your conversation from the last 7 days, also messages written "
                "before you switched this on, at most 50 (the newest)",
                "the short note Coach Ola may add for the draft",
                "AI draft approved by the coach",
                "A draft Coach Ola does not send is not stored.",
            ),
        ),
        (
            "de",
            (
                "die Nachrichten Ihres Gesprächs der letzten 7 Tage, auch vor dem Einschalten "
                "geschriebene, höchstens 50 (die neuesten)",
                "die kurze Notiz, die Coach Ola für den Entwurf hinzufügen kann",
                "KI-Entwurf, vom Coach freigegeben",
                "Ein Entwurf, den Coach Ola nicht sendet, wird nicht gespeichert.",
            ),
        ),
    ],
)
def test_the_reply_use_says_what_is_sent_the_label_and_that_drafts_are_not_stored(
    monkeypatch, thread, language, sentences
):
    """The reply text names the days, the count, the coach's note and the label."""
    at = _run(monkeypatch, language=language)
    page = " ".join(texts(at).split())
    for sentence in sentences:
        assert sentence in page


def test_an_ended_thread_shows_no_consent_b(monkeypatch, thread):
    """Consent (b) ends with its relationship: an ended thread offers no switch."""
    with db.connect() as conn:
        users.end_relationship(conn, USER_ID, thread)
    at = _run(monkeypatch)
    page = texts(at)
    assert "AI help with your conversation" not in page
    assert not _buttons(at, "Switch on")


def test_the_coachs_name_is_shown_escaped(monkeypatch):
    """A coach's display name is plain text in the consent, never a link or Markdown."""
    store_account("gymer", "Mia", profile=PROFILE)
    _user(COACH, "coach", "[Ola](https://example.com) **bold**")
    _pair(COACH, USER_ID)
    at = _run(monkeypatch)
    markdown = "\n".join(str(item.value) for item in at.markdown)
    captions = "\n".join(str(item.value) for item in at.caption)
    assert "](https://example.com)" not in markdown + captions
    assert "\\[Ola\\]" in markdown + captions


@pytest.mark.parametrize(
    ("role", "language", "said"),
    [
        # The notice is layered since T11.58: these words are in its folded part.
        ("gymer", "en", "only with your consent for each use"),
        ("gymer", "de", "nur mit Ihrer Einwilligung für die jeweilige Nutzung"),
        ("coach", "en", "only with the client's consent for each use"),
        ("coach", "de", "nur mit Einwilligung des Klienten für die jeweilige Nutzung"),
    ],
)
def test_the_intro_says_when_the_coachs_ai_reads_the_thread(monkeypatch, role, language, said):
    """Both roles' intro texts say the coach's AI reads the thread only with consent (b)."""
    store_account(role, "Mia", profile=PROFILE if role == "gymer" else None)
    at = _run(monkeypatch, language=language)
    page = " ".join(texts(at).split())
    assert said in page
    assert " ".join(TEXT[language][f"messages.use_chat_{role}"].split()) in page
    assert "never sent to the AI" not in page and "nie an die KI gesendet" not in page


@pytest.mark.parametrize(
    ("language", "sentences"),
    [
        (
            "en",
            (
                "which can be any week of your coaching with Coach Ola, also messages written "
                "before you switched this on",
                "The app does not store the answer, but Coach Ola can download their chat, with "
                "its answers, as a PDF.",
                "but they can miss some",
            ),
        ),
        (
            "de",
            (
                "die jede Woche Ihres Coachings mit Coach Ola sein kann, auch vor dem Einschalten "
                "geschriebene",
                "Die App speichert die Antwort nicht, aber Coach Ola kann den Chat mit seinen "
                "Antworten als PDF herunterladen.",
                "können aber einige übersehen",
            ),
        ),
    ],
)
def test_the_chat_use_says_any_week_the_pdf_and_that_the_checks_can_miss(
    monkeypatch, thread, language, sentences
):
    """The text says which weeks, that the coach can keep the answers, and the checks' limit."""
    at = _run(monkeypatch, language=language)
    page = " ".join(texts(at).split())
    for sentence in sentences:
        assert sentence in page
    assert "is not stored: it stays" not in page


def test_a_coach_name_that_looks_like_a_web_address_is_no_link(monkeypatch):
    """A coach named like a web address shows the name, its "www." broken, beside the switch."""
    store_account("gymer", "Mia", profile=PROFILE)
    _user(COACH, "coach", "www.attacker.example")
    _pair(COACH, USER_ID)
    at = _run(monkeypatch)
    shown = "\n".join(str(item.value) for item in [*at.markdown, *at.caption])
    assert "attacker" in shown
    assert "www.attacker" not in shown


@pytest.mark.parametrize(
    ("language", "title", "said"),
    [
        (
            "en",
            "Coach Ola's weekly review drafts read your own messages.",
            (
                "Coach Ola's messages are not",
                "marked as from your messages",
                "which Coach Ola also reads while you share your nutrition with them",
                "also after you switch this off or your coaching ends",
                "you can delete such a review there",
                "keeps those statements in its saved draft until Coach Ola decides",
            ),
        ),
        (
            "de",
            "Die Wochenbericht-Entwürfe von Coach Ola lesen Ihre eigenen Nachrichten.",
            (
                "die Nachrichten von Coach Ola nicht",
                "gekennzeichnet als aus Ihren Nachrichten",
                "die Coach Ola auch liest, solange Sie Ihre Ernährung mit Coach Ola teilen",
                "auch nachdem Sie dies ausschalten oder Ihr Coaching endet",
                "Bericht dort löschen",
                "bis Coach Ola entscheidet",
            ),
        ),
    ],
)
def test_the_review_use_is_asked_on_its_own_and_starts_off(
    monkeypatch, thread, language, title, said
):
    """T11.14: its own text and switch; the chat use already on stays on, under its own text."""
    with db.connect() as conn:
        ai_consents.give(
            conn, USER_ID, "coach_thread", coach_thread.use_version("chat"), thread, "chat"
        )
    at = _run(monkeypatch, language=language)
    page = texts(at)
    assert title in page
    for words in said:
        assert words in page, words
    assert _use_on(thread, "chat") and not _use_on(thread, "review")
    switch_on = {"en": "Switch on", "de": "Einschalten"}[language]
    # The switches on are the reply use's (T11.6b), the review use's and the foods use's.
    [_, button, _] = _buttons(at, switch_on)
    button.click()
    at.run(timeout=30)
    assert _use_on(thread, "review") and _use_on(thread, "chat")


def test_the_review_use_has_a_version_of_its_own():
    """Adding the review use left the chat use's version, and so its switches, as they were."""
    assert coach_thread.use_version("review") != coach_thread.use_version("chat")


@pytest.mark.parametrize(
    ("language", "title", "said"),
    [
        (
            "en",
            "Coach Ola's suggested foods drafts read your own messages.",
            (
                "your own messages of the current week",
                "current calorie and macro target",
                "Coach Ola's messages are not",
                "The app checks no allergy or intolerance in a draft",
                "stays, with its label, after you switch this off",
            ),
        ),
        (
            "de",
            "Die Entwürfe von Coach Ola für Lebensmittelvorschläge lesen Ihre eigenen Nachrichten.",
            (
                "Ihre eigenen Nachrichten der aktuellen Woche",
                "Ihr aktuelles Kalorien- und Makroziel",
                "Die App prüft in einem Entwurf keine Allergie",
            ),
        ),
    ],
)
def test_the_foods_use_is_asked_on_its_own_and_starts_off(
    monkeypatch, thread, language, title, said
):
    """T11.15: its own text and switch; the chat use already on stays on, under its own text."""
    with db.connect() as conn:
        ai_consents.give(
            conn, USER_ID, "coach_thread", coach_thread.use_version("chat"), thread, "chat"
        )
    at = _run(monkeypatch, language=language)
    page = texts(at)
    assert title in page
    for words in said:
        assert words in page, words
    assert _use_on(thread, "chat") and not _use_on(thread, "foods")
    switch_on = {"en": "Switch on", "de": "Einschalten"}[language]
    # The switches on are the reply use's, the review use's and then the foods use's.
    [_, _, button] = _buttons(at, switch_on)
    button.click()
    at.run(timeout=30)
    assert _use_on(thread, "foods") and _use_on(thread, "chat") and not _use_on(thread, "reply")


def test_the_foods_use_has_a_version_of_its_own():
    """Adding the foods use left the other uses' versions, and so their switches, as they were."""
    versions = {use: coach_thread.use_version(use) for use in coach_thread.USE_TEXT_KEYS}
    assert len(set(versions.values())) == len(versions)
