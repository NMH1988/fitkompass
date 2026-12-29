"""UI tests for a coach's AI reply drafts on the Messages page (T11.6b, D30, AC-50).

The signed-in user is the coach; their client Mia switches consent (b)'s `reply` use on or not.
The model is a scripted fake; AppTest runs no JavaScript, so the approved text is read from what
the page hands the thread's component, and the label from the approval mark the socket reads.
"""

import json

import pytest

from src import chat, coach_thread, config, guard, i18n, reply_drafting
from src.realtime import approvals
from src.store import ai_consents, db, messages
from tests.fakes import ScriptedTranslator
from tests.test_app_account import PROFILE, USER_ID, store_account
from tests.test_app_messages import _data, _pair, _run, _user
from views import account as account_view
from views import reply_drafts, resources

pytestmark = pytest.mark.usefixtures("no_env_key", "mounted")

GYMER = "gym-mia"
OTHER = "gym-noah"
CLIENT_TEXT = "CANARY-MSG Slept badly, had oats"
REPLY = "Thanks for telling me! Try a short walk after dinner."


@pytest.fixture
def mounted(monkeypatch):
    """Run as under `streamlit run serve.py`: the chat socket is mounted in this process."""
    from src.realtime import server as realtime_server

    monkeypatch.setitem(realtime_server._MOUNTED, "chat", True)


@pytest.fixture
def thread(monkeypatch, tmp_path):
    """Store the coach, their client Mia with a message, and the owner's test instruction."""
    store_account("coach", "Coach Sam")
    _user(GYMER, "gymer", "Mia")
    found = _pair(USER_ID, GYMER, ((GYMER, CLIENT_TEXT),))
    prompt = tmp_path / "reply_draft_system.md"
    prompt.write_text("Draft the coach's reply. Test prompt.", encoding="utf-8")
    monkeypatch.setattr(config, "REPLY_PROMPT_PATH", prompt)
    return found


def _reply_on(thread_id: int) -> None:
    """Switch Mia's reply use of consent (b) on to its current text."""
    with db.connect() as conn:
        ai_consents.give(
            conn, GYMER, "coach_thread", coach_thread.use_version("reply"), thread_id, "reply"
        )


@pytest.fixture
def fake_model(monkeypatch):
    """Replace the coach's chat model with a scripted fake that records its requests."""
    fake = ScriptedTranslator(
        plans=[json.dumps({"reply": REPLY})], model_name=config.DEFAULT_ANSWER_MODEL
    )
    monkeypatch.setattr(resources, "coach_chat_model", lambda: fake)
    return fake


def _shown(at) -> str:
    """Return every caption, Markdown, info, success, warning and error of the page as one text."""
    parts = [*at.caption, *at.markdown, *at.info, *at.success, *at.warning, *at.error]
    return "\n".join(str(part.value) for part in parts)


def _button(at, label: str):
    """Return the page's one button with this label."""
    [found] = [item for item in at.button if item.label == label]
    return found


def _draft(at, label: str = "Draft a reply"):
    """Press the draft button and return the page after its run."""
    _button(at, label).click()
    return at.run(timeout=30)


def test_the_section_is_offered_only_when_the_thread_can_send(monkeypatch, thread):
    """Without the socket the thread is read-only, and no reply draft is offered."""
    from src.realtime import server as realtime_server

    monkeypatch.setitem(realtime_server._MOUNTED, "chat", False)
    at = _run(monkeypatch)
    assert "AI reply draft" not in _shown(at)
    assert not [item for item in at.button if item.label == "Draft a reply"]


def test_a_gymer_is_offered_no_reply_draft(monkeypatch):
    """Reply drafts are the coach's: a gymer's Messages page has none."""
    store_account("gymer", "Mia", profile=PROFILE)
    _user("coach-ola", "coach", "Coach Ola")
    _pair("coach-ola", USER_ID)
    at = _run(monkeypatch)
    assert "AI reply draft" not in _shown(at)


@pytest.mark.parametrize("case", ["use_off", "no_client_message"])
def test_the_neutral_line_is_the_same_with_the_use_off_and_nothing_to_answer(
    monkeypatch, thread, fake_model, case
):
    """No model call, and the one line that says neither which (en)."""
    if case == "no_client_message":
        _reply_on(thread)
        with db.connect() as conn:
            conn.execute("DELETE FROM messages")
    at = _draft(_run(monkeypatch))
    assert "No reply draft is available for this conversation now." in _shown(at)
    assert fake_model.calls == []
    assert not approvals.pending(USER_ID, thread)


def test_the_neutral_line_in_german(monkeypatch, thread, fake_model):
    """The same neutral line in German."""
    at = _draft(_run(monkeypatch, language="de"), "Antwort entwerfen")
    assert "Für dieses Gespräch ist jetzt kein Antwortentwurf verfügbar." in _shown(at)


@pytest.mark.parametrize(
    ("language", "button", "label"),
    [
        ("en", "Draft a reply", "AI-generated draft: check it before you send it."),
        ("de", "Antwort entwerfen", "KI-generierter Entwurf: Prüfen Sie ihn vor dem Senden."),
    ],
)
def test_a_draft_is_labelled_as_ai_generated_and_shown_as_plain_text(
    monkeypatch, thread, fake_model, language, button, label
):
    """The draft waits in an editable box under the AI label; nothing is sent yet."""
    _reply_on(thread)
    at = _draft(_run(monkeypatch, language=language), button)
    assert label in _shown(at)
    [box] = at.text_area
    assert box.value == REPLY
    assert len(fake_model.calls) == 1
    assert not approvals.pending(USER_ID, thread)
    with db.connect() as conn:
        assert [m["text"] for m in messages.list_messages(conn, USER_ID, thread)] == [CLIENT_TEXT]


def test_left_out_messages_are_counted_and_the_coach_is_asked_to_read_them(
    monkeypatch, thread, fake_model
):
    """A refused message the coach answered: the page says how many, and where to read them."""
    _reply_on(thread)
    with db.connect() as conn:
        messages.send_message(conn, GYMER, thread, "My knee hurts badly after squats.")
        messages.send_message(conn, USER_ID, thread, "Thanks for telling me.")
        messages.send_message(conn, GYMER, thread, "Had oats today.")
    at = _draft(_run(monkeypatch))
    shown = _shown(at)
    # Said once, on the draft's card, not again above it.
    assert shown.count("1 message(s) of this conversation were left out by the app's checks") == 1
    assert "One draft at a time: send or discard this one" in shown
    assert "Read them in the conversation above" in shown
    assert "knee" not in "\n".join(m.text for call in fake_model.calls for m in call)


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("en", "No AI draft this time: your client wrote a message the app's checks keep"),
        ("de", "Diesmal kein KI-Entwurf: Ihr Klient hat eine Nachricht geschrieben"),
    ],
)
def test_an_unanswered_pain_message_asks_the_coach_to_reply_themself(
    monkeypatch, thread, fake_model, language, said
):
    """The client's newest message is about pain: no draft, a line asking the coach to answer."""
    _reply_on(thread)
    with db.connect() as conn:
        messages.send_message(conn, GYMER, thread, "My knee hurts badly after squats.")
    button = "Draft a reply" if language == "en" else "Antwort entwerfen"
    at = _draft(_run(monkeypatch, language=language), button)
    assert said in _shown(at)
    assert not at.text_area and fake_model.calls == []
    # The owner's fixed text goes into the thread's message box once, with no AI mark.
    template = {
        "en": "I'm sorry to hear it hurts. Please talk to a doctor or a physiotherapist",
        "de": "Es tut mir leid, dass es weh tut. Bitte sprechen Sie mit einem Arzt",
    }[language]
    assert _data(at)["prefill"]["text"].startswith(template)
    assert not approvals.pending(USER_ID, thread)
    at.run(timeout=30)
    assert _data(at)["prefill"] is None


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_pain_text_names_the_emergency_number(language):
    """Like the app's own pain redirect (AC-39), the fixed text names 112 for urgent pain."""
    text = i18n.t("replies.pain_template", language)
    assert "112" in text
    assert ("chest pain" if language == "en" else "Schmerzen in der Brust") in text


@pytest.mark.parametrize("text", ["Should I take Anavar?", "I only eat 800 kcal a day"])
def test_another_unanswered_refused_message_offers_no_pain_text(
    monkeypatch, thread, fake_model, text
):
    """A refused message not about pain: the coach is asked to reply, the box stays empty."""
    _reply_on(thread)
    with db.connect() as conn:
        messages.send_message(conn, GYMER, thread, text)
    at = _draft(_run(monkeypatch))
    shown = _shown(at)
    assert "Please read it in the conversation above and reply yourself." in shown
    assert "pain or an injury" not in shown
    assert _data(at)["prefill"] is None and fake_model.calls == []


def test_approving_records_the_mark_and_hands_the_text_to_the_component_once(
    monkeypatch, thread, fake_model
):
    """Approve: the mark for this coach and thread, the text in the component's data once."""
    _reply_on(thread)
    at = _draft(_run(monkeypatch))
    _button(at, "Approve and send").click()
    at.run(timeout=30)
    assert "Approved: the reply is being sent in the conversation above" in _shown(at)
    assert approvals.pending(USER_ID, thread)
    outgoing = _data(at)["outgoing"]
    assert outgoing["text"] == REPLY
    limit = config.REPLY_APPROVAL_TTL_SECONDS - config.REPLY_SEND_MARGIN_SECONDS
    assert 0 < outgoing["expires_in"] <= limit
    assert set(outgoing) == {"id", "text", "expires_in"}
    # The mark matches exactly this text for this coach in this thread.
    given = approvals.take(USER_ID, thread, REPLY)
    assert given == chat.Prompt("Draft the coach's reply. Test prompt.").version
    at.run(timeout=30)
    assert _data(at)["outgoing"] is None


def test_an_edited_draft_is_what_is_sent(monkeypatch, thread, fake_model):
    """The coach's edit passes the checks and is the text the mark and the component get."""
    _reply_on(thread)
    at = _draft(_run(monkeypatch))
    at.text_area[0].set_value("Sleep well, talk tomorrow!")
    _button(at, "Approve and send").click()
    at.run(timeout=30)
    assert _data(at)["outgoing"]["text"] == "Sleep well, talk tomorrow!"
    assert approvals.take(USER_ID, thread, "Sleep well, talk tomorrow!")


def test_an_edit_failing_a_check_is_not_sent_and_says_why(monkeypatch, thread, fake_model):
    """An edit below the calorie floor: the card asks again with the reason, nothing is marked."""
    _reply_on(thread)
    at = _draft(_run(monkeypatch))
    at.text_area[0].set_value("Keep it around 1,000 kcal.")
    _button(at, "Approve and send").click()
    at.run(timeout=30)
    assert (
        "names an intake below 1200 kcal a day, or suggests changing the intake by a kcal amount "
        "without plainly raising it"
    ) in _shown(at)
    assert not approvals.pending(USER_ID, thread)
    assert _data(at)["outgoing"] is None


def test_discarding_keeps_and_sends_nothing(monkeypatch, thread, fake_model):
    """Discard: the line says nothing was sent or stored; no mark, no text for the socket."""
    _reply_on(thread)
    at = _draft(_run(monkeypatch))
    _button(at, "Discard").click()
    at.run(timeout=30)
    assert "Draft discarded: nothing was sent or stored." in _shown(at)
    assert not approvals.pending(USER_ID, thread)
    assert _data(at)["outgoing"] is None
    assert not at.text_area


def test_a_refused_draft_is_not_shown(monkeypatch, thread):
    """The model names another client: the page shows the reason, never the draft."""
    _reply_on(thread)
    _user(OTHER, "gymer", "Noah Stone")
    _pair(USER_ID, OTHER)
    fake = ScriptedTranslator(
        plans=[json.dumps({"reply": "Noah Stone weighs 61 kg."})],
        model_name=config.DEFAULT_ANSWER_MODEL,
    )
    monkeypatch.setattr(resources, "coach_chat_model", lambda: fake)
    at = _run(monkeypatch)
    # Two threads: the picker shows Mia's first only when it is the newest; pick it.
    at.selectbox[0].set_value(thread)
    at.run(timeout=30)
    at = _draft(at)
    shown = _shown(at)
    assert "it names another of your clients" in shown
    assert "61 kg" not in shown and not at.text_area


def test_leaving_the_thread_drops_the_draft_and_the_mark(monkeypatch, thread, fake_model):
    """Another thread picked: the waiting draft and any mark of the first thread are gone."""
    _reply_on(thread)
    _user(OTHER, "gymer", "Noah")
    other = _pair(USER_ID, OTHER)
    at = _run(monkeypatch)
    at.selectbox[0].set_value(thread)
    at.run(timeout=30)
    at = _draft(at)
    assert at.text_area
    approvals.record(USER_ID, thread, REPLY, "0123456789ab")
    at.selectbox[0].set_value(other)
    at.run(timeout=30)
    assert not at.text_area
    assert not approvals.pending(USER_ID, thread)


def test_leaving_the_thread_after_the_hand_off_drops_the_mark(monkeypatch, thread, fake_model):
    """Approved and handed to the component, then another thread: the mark is gone too."""
    _reply_on(thread)
    _user(OTHER, "gymer", "Noah")
    other = _pair(USER_ID, OTHER)
    at = _run(monkeypatch)
    at.selectbox[0].set_value(thread)
    at.run(timeout=30)
    at = _draft(at)
    _button(at, "Approve and send").click()
    at.run(timeout=30)
    assert _data(at)["outgoing"]["text"] == REPLY
    assert approvals.pending(USER_ID, thread)
    at.selectbox[0].set_value(other)
    at.run(timeout=30)
    assert not approvals.pending(USER_ID, thread)


def test_a_text_handed_over_late_is_not_sent(monkeypatch):
    """A hand-off after the mark's time (a failed rerun in between) gives the component none."""
    state = {
        reply_drafts.OUTGOING_KEY: {
            "user": USER_ID,
            "thread": 7,
            "id": "d1",
            "text": REPLY,
            "expires_at": 100.0,
        }
    }
    monkeypatch.setattr(reply_drafts.st, "session_state", state)
    monkeypatch.setattr(approvals.time, "monotonic", lambda: 100.0)
    assert reply_drafts.take_outgoing(USER_ID, 7) is None
    assert reply_drafts.OUTGOING_KEY not in state


def test_a_text_handed_over_in_time_gets_the_time_left_less_the_margin(monkeypatch):
    """The component is told the mark's remaining time less the margin, never a fresh window."""
    state = {
        reply_drafts.OUTGOING_KEY: {
            "user": USER_ID,
            "thread": 7,
            "id": "d1",
            "text": REPLY,
            "expires_at": 150.0,
        }
    }
    monkeypatch.setattr(reply_drafts.st, "session_state", state)
    monkeypatch.setattr(approvals.time, "monotonic", lambda: 100.0)
    handed = reply_drafts.take_outgoing(USER_ID, 7)
    assert handed == {
        "id": "d1",
        "text": REPLY,
        "expires_in": 50.0 - config.REPLY_SEND_MARGIN_SECONDS,
    }


def test_a_press_counts_against_the_session_limit(monkeypatch, thread, fake_model):
    """With the session's limit reached, a press says so and calls no model."""
    _reply_on(thread)
    limiter = guard.RateLimiter(per_session=1)
    assert limiter.try_acquire() is None
    monkeypatch.setattr(account_view, "limiter", lambda: limiter)
    at = _draft(_run(monkeypatch))
    assert "limit of 1 requests" in "\n".join(str(item.value) for item in at.warning)
    assert fake_model.calls == []


def test_a_missing_instruction_says_so_and_calls_no_model(
    monkeypatch, thread, fake_model, tmp_path
):
    """Without the owner's instruction file: the fixed message, no model call."""
    _reply_on(thread)
    monkeypatch.setattr(config, "REPLY_PROMPT_PATH", tmp_path / "missing.md")
    at = _draft(_run(monkeypatch))
    assert "The instruction for reply drafts" in _shown(at)
    assert fake_model.calls == []


def test_the_owner_s_instruction_names_the_limits_the_code_checks():
    """O21 states the calorie floor, the reply length and the 7 days as config sets them."""
    # The model gets no limit in its input, so the instruction states them; a change in config
    # without a change here would leave the model writing to an old limit.
    text = config.REPLY_PROMPT_PATH.read_text(encoding="utf-8")
    assert f"below {config.CALORIE_FLOOR_KCAL} kcal" in text
    assert f"Maximum {config.MESSAGE_MAX_CHARS} characters" in text
    assert f"during the last {config.REPLY_DAYS} days" in text
    # The tags the code sends (src/reply_drafting.build_messages) are the ones it describes.
    for tag in ("<language>", "<thread>", "<coach_note>"):
        assert tag in text
    field = reply_drafting.ReplyDraft.model_fields["reply"].description
    assert f"at most {config.MESSAGE_MAX_CHARS} characters" in field and "<language>" in field


def test_a_waiting_text_is_never_handed_to_another_user(monkeypatch):
    """The approved text is the coach's own; after a demo switch the other side gets none."""
    waiting = {"user": USER_ID, "thread": 7, "id": "d1", "text": REPLY, "expires_at": 150.0}
    state = {reply_drafts.OUTGOING_KEY: dict(waiting)}
    monkeypatch.setattr(reply_drafts.st, "session_state", state)
    monkeypatch.setattr(approvals.time, "monotonic", lambda: 100.0)
    assert reply_drafts.take_outgoing(GYMER, 7) is None


def test_switching_user_drops_the_first_coach_s_waiting_text_and_mark(monkeypatch):
    """After a demo switch to another user, the waiting text and the coach's mark are gone."""
    approvals.record(USER_ID, 7, REPLY, "0123456789ab")
    state = {
        reply_drafts.OUTGOING_KEY: {"user": USER_ID, "thread": 7, "id": "d1", "text": REPLY},
        reply_drafts.APPROVED_THREAD_KEY: {"user": USER_ID, "thread": 7},
    }
    monkeypatch.setattr(reply_drafts.st, "session_state", state)
    reply_drafts.leave_other_threads(GYMER, 7)
    assert state == {}
    assert not approvals.pending(USER_ID, 7)
