"""A gymer's consent (e) on the Messages page (T11.16): their coach's notes about them.

Under the gymer's active thread and consent (b): consent (e)'s text, naming the current coach,
whether it is on, and one button to give or withdraw it. Withdrawing deletes the coach's notes about
the gymer in the same store transaction. Consent (e) belongs to one relationship, so an ended thread
shows none of it: it is no consent any more and the coach's notes are gone.
"""

import streamlit as st

from src import account as accounts
from src import client_notes
from src.agent import review_threads
from src.store import ai_consents
from src.store.access import NotFound
from views import account, tables
from views.text import lang, t

FLASH_KEY = "client_notes_flash"


def _set(user_id: str, thread_id: int, *, on: bool) -> None:
    """Give consent (e) to its current text or withdraw it, then rerun."""
    threads: list[str] = []
    try:
        with accounts.open_store(account.store_path()) as conn:
            if on:
                ai_consents.give(
                    conn, user_id, client_notes.PURPOSE, client_notes.version(), thread_id
                )
            else:
                threads = ai_consents.withdraw_notes(conn, user_id, thread_id)
    except accounts.StoreUnavailable, NotFound:
        # NotFound: the relationship ended in the meantime; the next run shows the thread ended.
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    try:
        # The run threads of the pending reviews drafted with the notes, discarded with them. The
        # consent is withdrawn either way; a thread the file could not lose now stays until either
        # side's data is deleted, found by its metadata.
        review_threads.delete_ids(account.store_path(), threads)
    except accounts.StoreUnavailable:
        pass
    st.session_state[FLASH_KEY] = "client_notes.given" if on else "client_notes.withdrawn"
    st.rerun()


def section(user_id: str, thread: dict) -> None:
    """Show consent (e) with its one-click switch under the gymer's active thread; none if ended."""
    if thread["status"] != "active":
        return
    try:
        with accounts.open_store(account.store_path()) as conn:
            current = ai_consents.current(conn, user_id, client_notes.PURPOSE, thread["id"])
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        return  # ended in another tab: the next run shows the thread ended
    st.divider()
    st.markdown(f"**{t('client_notes.title')}**")
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is not None:
        st.info(t(flash))
    # The coach's name is a user's own text: one escaped line with links broken, so it never reads
    # as Markdown, an autolink or a link.
    st.markdown(client_notes.text(lang(), tables.one_line(thread["other_name"])))
    on = current is not None and current["text_version"] == client_notes.version()
    st.caption(t("client_notes.on") if on else t("client_notes.off"))
    key = f"client_notes_{thread['id']}"
    if on:
        if st.button(t("client_notes.stop"), key=key):
            _set(user_id, thread["id"], on=False)
        return
    if current is not None:
        st.warning(t("client_notes.changed"), icon=":material/update:")
        if st.button(t("client_notes.stop"), key=f"{key}_older"):
            _set(user_id, thread["id"], on=False)
    if st.button(t("client_notes.allow"), key=key, type="primary"):
        _set(user_id, thread["id"], on=True)
