"""A coach's AI reply drafts under a client's thread on the Messages page (T11.6b, D30, AC-50).

On the coach's press, `src/agent/replies.py` drafts a reply from this one thread, with the coach's
optional note, only when the client's consent (b) has its `reply` use on; otherwise, or with no
message of the client to answer, the page shows one neutral line, so it never tells the coach which.
The draft is labelled as AI-generated, in English and German, and shown as plain text in an editable
box; the coach approves it as it is, edits and approves it, or discards it. An approved text passes
the draft's checks again, then the page records the approval mark for the acting coach and this
thread (`src/realtime/approvals.py`) and hands the text to the thread's browser component once,
which sends it as an ordinary message; the chat socket labels it "AI draft approved by the coach"
from the mark alone. Discarding the draft or leaving the thread drops the run and the mark. The run
lives in this session only (`Replier`), keyed by the acting user; nothing about a draft is stored.
"""

import uuid

import streamlit as st

from src import chat, coach_thread, config, guard
from src.agent import graph
from src.agent import replies as workflow
from src.realtime import approvals
from views import account, resources
from views.text import t

FLASH_KEY = "replies_flash"
# The approved text waiting for the thread's component, with its thread and its mark's expiry:
# handed over once.
OUTGOING_KEY = "replies_outgoing"
# The thread of the latest approval, kept after the hand-off: leaving that thread drops its mark.
APPROVED_THREAD_KEY = "replies_approved_thread"
# The owner's fixed text for a client's unanswered message the guards refused, waiting to go into
# the thread's message box once (no mark: it is sent, if at all, as the coach's own message).
PREFILL_KEY = "replies_prefill"


def _replier(user_id: str) -> workflow.Replier:
    """Return the session's reply drafts of this user (demo mode can switch users)."""
    key = f"replies_replier_{user_id}"
    if key not in st.session_state:
        st.session_state[key] = workflow.Replier()
    return st.session_state[key]


def _context(prompt: chat.Prompt | None = None) -> workflow.ReplyContext:
    """Return a run's context: the store file, the cached model and the owner's instruction."""
    found = prompt or graph.load_prompt(
        config.REPLY_PROMPT_PATH, config.REPLY_PROMPT_MISSING_MESSAGE, "prompt.reply_missing"
    )
    return workflow.ReplyContext(
        store_path=account.store_path(), prompt=found, chat_model=resources.coach_chat_model
    )


def take_outgoing(user_id: str, thread_id: int) -> dict | None:
    """Return the text this coach approved to send in this thread, once; the component sends it."""
    # Bound to the acting user too: in demo mode the picker can switch to the thread's other side,
    # whose socket would send the coach's text as their own.
    waiting = st.session_state.get(OUTGOING_KEY)
    if (
        not isinstance(waiting, dict)
        or waiting.get("user") != user_id
        or waiting.get("thread") != thread_id
    ):
        return None
    del st.session_state[OUTGOING_KEY]
    # The component may send only while the mark lasts, less a margin: a text handed over late
    # (a rerun that failed in between) is never sent, so it never goes out without the label.
    left = approvals.seconds_left(waiting.get("expires_at"))
    if left <= 0:
        return None
    return {"id": waiting["id"], "text": waiting["text"], "expires_in": left}


def take_prefill(user_id: str, thread_id: int) -> dict | None:
    """Return the fixed text to put into this thread's message box, once, for this user only."""
    waiting = st.session_state.get(PREFILL_KEY)
    if (
        not isinstance(waiting, dict)
        or waiting.get("user") != user_id
        or waiting.get("thread") != thread_id
    ):
        return None
    del st.session_state[PREFILL_KEY]
    return {"id": waiting["id"], "text": waiting["text"]}


def leave_other_threads(user_id: str, thread_id: int | None) -> None:
    """Drop a run, a waiting text and a mark that belong to another user or thread than shown."""
    # Run for every role on every run of the Messages page: a demo picker switch to another user
    # is a thread left too.
    replier = st.session_state.get(f"replies_replier_{user_id}")
    if isinstance(replier, workflow.Replier) and replier.relationship_id not in (None, thread_id):
        approvals.drop(user_id, replier.relationship_id)
        replier.drop()
    here = {"user": user_id, "thread": thread_id}
    for key in (OUTGOING_KEY, PREFILL_KEY):
        waiting = st.session_state.get(key)
        if isinstance(waiting, dict) and {k: waiting.get(k) for k in here} != here:
            del st.session_state[key]
    approved = st.session_state.get(APPROVED_THREAD_KEY)
    if isinstance(approved, dict) and approved != here:
        # Handed over or not, the approval belongs to a thread no longer shown: its own coach's.
        approvals.drop(approved.get("user"), approved.get("thread"))
        del st.session_state[APPROVED_THREAD_KEY]


def _flash(result: workflow.RunResult) -> None:
    """Keep what the page says about a run or a decision until the next run shows it."""
    st.session_state[FLASH_KEY] = {
        "outcome": result.outcome,
        "error": result.error,
        "left_out": result.left_out,
        "error_code": result.error_code,
    }


def _show_flash() -> None:
    """Show the last run's or decision's outcome, then forget it."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if not isinstance(flash, dict):
        return
    outcome = flash["outcome"]
    # A waiting draft's card says how many messages were left out itself, and the lines asking the
    # coach to reply themself say why: said once, not twice.
    if flash.get("left_out") and outcome not in ("pending", "answer_yourself", "answer_pain"):
        st.warning(t("replies.left_out", count=flash["left_out"]), icon=":material/visibility_off:")
    if outcome == "nothing":
        st.info(t("replies.nothing"), icon=":material/info:")
    elif outcome in ("answer_yourself", "answer_pain"):
        st.warning(t(f"replies.{outcome}"), icon=":material/front_hand:")
    elif outcome == "refused":
        reason = t(f"replies.reason.{flash['error']}")
        st.warning(t("replies.refused", reason=reason), icon=":material/block:")
    elif outcome == "note_refused":
        st.warning(t("replies.note_refused", message=t(flash["error"])), icon=":material/block:")
    elif outcome == "approved":
        st.success(t("replies.sending"), icon=":material/send:")
    elif outcome == "discarded":
        st.info(t("replies.discarded"), icon=":material/delete:")
    elif outcome in ("error", "not_found"):
        st.error(t(flash.get("error_code") or "account.store_unavailable"), icon=":material/error:")


def _start(user_id: str, thread: dict, note: str) -> None:
    """Run the workflow on the coach's press, then rerun to show the draft or the outcome."""
    try:
        context = _context()
    except chat.PromptMissingError as missing:
        st.error(t(missing.code), icon=":material/error:")
        return
    # A press may spend a model call on the owner's key, so it counts against the session's limit,
    # as a chat question, a weekly review and a gymer's drafts do; a refusal makes no call.
    refused = guard.session_limiter(st.session_state).try_acquire()
    if refused is not None:
        st.warning(t(f"drafts.{refused.reason.value}", **refused.params), icon=":material/timer:")
        return
    with st.spinner(t("replies.drafting")):
        result = _replier(user_id).start(
            context,
            coach_id=user_id,
            client_id=thread["other_id"],
            relationship_id=thread["id"],
            note=note,
            language=st.session_state.get("language", "en"),
        )
    if result.outcome == "answer_pain":
        # The owner's fixed text goes into the message box once, for the coach to change and
        # send as their own message: no mark, so it carries no AI label.
        st.session_state[PREFILL_KEY] = {
            "user": user_id,
            "thread": thread["id"],
            "id": str(uuid.uuid4()),
            "text": t("replies.pain_template"),
        }
    _flash(result)
    st.rerun()


def _decide(user_id: str, thread_id: int, action: str, text: str | None = None) -> None:
    """Resume the run with the coach's decision; an approved text goes to the socket once."""
    replier = _replier(user_id)
    result = replier.decide(_context(replier.prompt), action, text)
    if result.outcome == "approved" and result.approved:
        # The mark first: the component may send as soon as it gets the text.
        expires_at = approvals.record(
            user_id, thread_id, result.approved, replier.prompt.version if replier.prompt else None
        )
        st.session_state[OUTGOING_KEY] = {
            "user": user_id,
            "thread": thread_id,
            "id": str(uuid.uuid4()),
            "text": result.approved,
            "expires_at": expires_at,
        }
        st.session_state[APPROVED_THREAD_KEY] = {"user": user_id, "thread": thread_id}
    elif action == "discard":
        approvals.drop(user_id, thread_id)
    _flash(result)
    st.rerun()


def _card(user_id: str, thread_id: int, pending: workflow.RunResult, run_key: str) -> None:
    """Show the waiting draft, labelled as AI-generated, with approve and discard."""
    st.info(t("replies.label"), icon=":material/smart_toy:")
    if pending.error:
        reason = t(f"replies.reason.{pending.error}")
        st.warning(t("replies.edit_refused", reason=reason), icon=":material/block:")
    # Plain text in a box: no Markdown, link or image is ever rendered from the model's text.
    text = st.text_area(
        t("replies.text_label"),
        value=pending.draft or "",
        max_chars=config.MESSAGE_MAX_CHARS,
        key=f"replies_text_{run_key}",
    )
    approve = discard = st.container(horizontal=True, gap="small")
    if approve.button(t("replies.approve"), key=f"replies_approve_{run_key}", type="primary"):
        if text == pending.draft:
            _decide(user_id, thread_id, "approve")
        else:
            _decide(user_id, thread_id, "edit", text)
    if discard.button(t("replies.discard"), key=f"replies_discard_{run_key}"):
        _decide(user_id, thread_id, "discard")
    # The note and the draft button come back once this draft is sent or discarded.
    st.caption(t("replies.one_at_a_time"))


def section(user_id: str, thread: dict, *, can_send: bool) -> None:
    """Show the reply draft section under a coach's active thread that can send."""
    if thread["status"] != "active" or not can_send:
        return
    st.divider()
    st.markdown(f"**{t('replies.title')}**")
    st.caption(t("replies.intro", days=config.REPLY_DAYS, provider=coach_thread.model_provider()))
    _show_flash()
    replier = _replier(user_id)
    pending = replier.pending() if replier.relationship_id == thread["id"] else None
    if pending is not None:
        if pending.left_out:
            st.warning(
                t("replies.left_out", count=pending.left_out), icon=":material/visibility_off:"
            )
        _card(user_id, thread["id"], pending, replier.thread_id or "")
        return
    note = st.text_input(
        t("replies.note"),
        max_chars=config.REPLY_HINT_MAX_CHARS,
        help=t("replies.note_help"),
        key=f"replies_note_{thread['id']}",
    )
    if st.button(t("replies.draft_button"), key=f"replies_draft_{thread['id']}"):
        _start(user_id, thread, note)
