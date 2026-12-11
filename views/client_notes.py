"""A coach's notes about a client, and the client's own list of them (T11.16, PRD feature 40).

On the coach's Client week page the coach reads the saved notes (one audited store read per run,
`notes.list_client_notes()`, which needs the client's consent (e) under the current text) and, on
the coach's press, asks the AI to draft new ones from the client's own messages
(`src/agent/notes.py`, only with (e)). The draft is shown as cards, each decided on its own
(save as written, edit, or reject); nothing is stored before the coach decides, and a stored note
is labelled as drafted by AI and approved by the coach. With no consent, no message or nothing
draftable the page shows one neutral line, so it never tells the coach which. The run lives in this
session only (`NoteDrafter`), keyed by the acting user, and leaving the client drops it.

On the My data page a gymer reads every note about them and deletes any of them.
"""

import streamlit as st

from src import account as accounts
from src import chat, client_notes, config, guard
from src.agent import graph, review_threads
from src.agent import notes as workflow
from src.store import notes
from src.store.access import NotFound
from src.store.users import display_name_of
from views import account, public_demo, resources, tables
from views.text import t

FLASH_KEY = "client_notes_run_flash"
DELETED_KEY = "client_notes_deleted_flash"
_ACTIONS = ("approve", "edit", "reject")


def _drafter(user_id: str) -> workflow.NoteDrafter:
    """Return the session's note drafts of this user (demo mode can switch users)."""
    key = f"client_notes_drafter_{user_id}"
    if key not in st.session_state:
        st.session_state[key] = workflow.NoteDrafter()
    return st.session_state[key]


def _context(prompt: chat.Prompt | None = None) -> workflow.NoteContext:
    """Return a run's context: the store file, the cached model and the owner's instruction."""
    found = prompt or graph.load_prompt(
        config.NOTE_PROMPT_PATH, config.NOTE_PROMPT_MISSING_MESSAGE, "prompt.notes_missing"
    )
    return workflow.NoteContext(
        store_path=account.store_path(), prompt=found, chat_model=resources.note_model
    )


def leave_other_client(user_id: str, client_id: str | None) -> None:
    """Drop a run that belongs to another client than the one shown (a pick, a demo switch)."""
    drafter = st.session_state.get(f"client_notes_drafter_{user_id}")
    if isinstance(drafter, workflow.NoteDrafter) and drafter.client_id not in (None, client_id):
        drafter.drop()


def _flash(result: workflow.RunResult) -> None:
    """Keep what the page says about a run or a decision until the next run shows it."""
    st.session_state[FLASH_KEY] = {
        "outcome": result.outcome,
        "saved": result.saved,
        "left_out": result.left_out,
        "dropped": sum(result.dropped.values()),
        "error_code": result.error_code,
    }


def _show_flash() -> None:
    """Show the last run's or decision's outcome, then forget it."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if not isinstance(flash, dict):
        return
    if flash["left_out"]:
        st.warning(
            t("client_notes.left_out", count=flash["left_out"]), icon=":material/visibility_off:"
        )
    if flash["dropped"]:
        st.caption(t("client_notes.dropped", count=flash["dropped"]))
    outcome = flash["outcome"]
    if outcome == "nothing":
        st.info(t("client_notes.nothing"), icon=":material/info:")
    elif outcome == "saved":
        st.success(t("client_notes.saved", count=flash["saved"]), icon=":material/check:")
    elif outcome == "not_found":
        st.error(t("client_notes.gone"), icon=":material/error:")
    elif outcome == "error":
        st.error(t(flash.get("error_code") or "account.store_unavailable"), icon=":material/error:")


def _start(user_id: str, client_id: str) -> None:
    """Run the workflow on the coach's press, then rerun to show the cards or the outcome."""
    try:
        context = _context()
    except chat.PromptMissingError as missing:
        st.error(t(missing.code), icon=":material/error:")
        return
    # A press may spend a model call on the owner's key, so it counts against the session's limit,
    # as a chat question, a weekly review and a reply draft do; a refusal makes no call.
    refused = guard.session_limiter(st.session_state).try_acquire()
    if refused is not None:
        st.warning(t(f"drafts.{refused.reason.value}", **refused.params), icon=":material/timer:")
        return
    with st.spinner(t("client_notes.drafting")):
        result = _drafter(user_id).start(context, coach_id=user_id, client_id=client_id)
    _flash(result)
    st.rerun()


def _decide(user_id: str, decisions: list[dict]) -> None:
    """Resume the run with the coach's decisions; a refused one asks again."""
    drafter = _drafter(user_id)
    result = drafter.decide(_context(drafter.prompt), decisions)
    _flash(result)
    st.rerun()


def _cards(user_id: str, pending: workflow.RunResult) -> None:
    """Show the proposed notes as cards, one decision each, and save them together."""
    st.markdown(f"**{t('client_notes.review_title')}**")
    if pending.error:
        st.warning(
            t("client_notes.refused", reason=t(f"client_notes.reason.{pending.error}")),
            icon=":material/block:",
        )
    drafter = _drafter(user_id)
    prefix = f"client_notes_card_{drafter.thread_id}"
    labels = {t(f"client_notes.{name}"): name for name in _ACTIONS}
    with st.form(f"{prefix}_form"):
        picked: list[tuple[str, str]] = []
        for place, card in enumerate(pending.cards):
            kind = t(f"client_notes.kind.{card['topic']}")
            st.markdown(f"**{t('client_notes.card')} {place + 1} · {kind}**")
            st.markdown(tables.one_line(card["text"]))
            # The options are the translated labels themselves, read back through `labels`.
            action = labels[
                st.radio(
                    t("client_notes.card"),
                    list(labels),
                    key=f"{prefix}_{place}_action",
                    horizontal=True,
                    label_visibility="collapsed",
                )
            ]
            text = st.text_area(
                t("client_notes.edit_box"),
                value=card["text"],
                max_chars=config.MAX_NOTE_CHARS,
                key=f"{prefix}_{place}_text",
            )
            picked.append((action, text))
        submitted = st.form_submit_button(t("client_notes.save"), type="primary")
    if submitted:
        _decide(user_id, [{"action": action, "text": text} for action, text in picked])


def coach_section(user: dict, client_id: str) -> None:
    """Show the client's saved notes and the draft-notes flow on the coach's Client week page."""
    leave_other_client(user["id"], client_id)
    st.divider()
    st.subheader(t("client_notes.coach_title"))
    st.caption(t("client_notes.coach_intro"))
    try:
        with accounts.open_store(account.store_path()) as conn:
            saved = notes.list_client_notes(conn, user["id"], client_id, client_notes.version())
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        saved = []  # no consent or an ended relationship: the same line as no notes
    _show_flash()
    if saved:
        for note in saved:
            kind = t(f"client_notes.kind.{note['kind']}")
            st.markdown(f"**{kind}** · {tables.one_line(note['text'])}")
            st.caption(f":material/smart_toy: {t('client_notes.label')}")
    else:
        st.caption(t("client_notes.none"))
    public_demo.replay_note()
    pending = _drafter(user["id"]).pending()
    if pending is not None:
        _cards(user["id"], pending)
    elif st.button(t("client_notes.draft"), key="client_notes_draft", icon=":material/note_add:"):
        _start(user["id"], client_id)


def gymer_section(user: dict) -> None:
    """Show every note kept about the gymer on My data, and let them delete any of them."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            kept = notes.list_own_notes(conn, user["id"])
            coaches = {row["coach_id"] for row in kept}
            names = {coach: display_name_of(conn, user["id"], coach) for coach in coaches}
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        return
    st.subheader(t("client_notes.own_title"))
    if st.session_state.pop(DELETED_KEY, False):
        st.success(t("client_notes.deleted"), icon=":material/check:")
    if not kept:
        st.caption(t("client_notes.own_none"))
        st.caption(t("client_notes.own_limit"))
        return
    st.caption(t("client_notes.own_intro"))
    st.caption(t("client_notes.own_limit"))
    choices: dict[str, int] = {}
    for number, note in enumerate(kept, start=1):
        kind = t(f"client_notes.kind.{note['kind']}")
        who = t(
            "client_notes.own_from",
            coach=tables.one_line(names[note["coach_id"]]),
            date=note["created_at"][:10],
        )
        st.markdown(f"**{kind}** · {tables.one_line(note['text'])}")
        st.caption(f":material/smart_toy: {t('client_notes.label')} · {who}")
        # The options are the labels themselves, read back through `choices` (one line each).
        choices[tables.one_line(f"{number}. {kind}: {note['text']}")] = note["id"]
    picked = st.selectbox(
        t("client_notes.pick"),
        list(choices),
        index=None,
        key="client_notes_pick",
    )
    if st.button(t("client_notes.delete"), icon=":material/delete:", disabled=picked is None):
        note_id = choices[picked]
        threads: list[str] = []
        try:
            with accounts.open_store(account.store_path()) as conn:
                threads = notes.delete_own_note(conn, user["id"], note_id)
            st.session_state[DELETED_KEY] = True
        except accounts.StoreUnavailable:
            st.error(t("account.store_unavailable"), icon=":material/error:")
            return
        except NotFound:
            pass  # deleted already (another tab, or consent withdrawn): the list is read again
        try:
            # The run threads of the coach's pending reviews drafted with notes, discarded with
            # them; a thread the file could not lose now stays until either side's data is deleted.
            review_threads.delete_ids(account.store_path(), threads)
        except accounts.StoreUnavailable:
            pass
        st.session_state.pop("client_notes_pick", None)
        # A prepared export still holds the deleted note: it is dropped, to be prepared again.
        st.session_state.pop(account.MY_DATA_EXPORT_KEY, None)
        st.rerun()
