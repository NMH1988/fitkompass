"""The public demo on the pages (T11.56): its gate, recorded examples and a visitor's own key."""

import streamlit as st

from src import config, demo, demo_sessions
from src.realtime import server
from views import resources
from views.text import t


def gate() -> bool:
    """In the public demo, stop on a server key or a full demo, else show the banner (T11.56)."""
    if not config.public_demo_requested():
        return True
    if not config.public_demo() or server.mounted():
        # PUBLIC_DEMO without demo mode (or with [auth]) would start the ordinary app, and the
        # chat socket has no session store: either way the public demo refuses to start.
        st.error(t("demo.public_misconfigured"), icon=":material/settings_alert:")
        return False
    if config.server_key_set():
        st.error(t("demo.public_closed"), icon=":material/key_off:")
        return False
    try:
        resources.session_store()
    except demo_sessions.DemoFull:
        st.info(t("demo.public_full"), icon=":material/hourglass_top:")
        return False
    hours = config.PUBLIC_DEMO_SESSION_TTL_SECONDS // 3600
    st.warning(t("demo.public_banner", hours=hours), icon=":material/science:")
    return True


# The key box's field and why it refused what was pasted (a text key, never the key).
KEY_FIELD = "public_demo_key"
KEY_REFUSED = "public_demo_key_refused"


def _replaying() -> bool:
    """Return whether the AI actions replay recorded answers: the public demo with no own key."""
    return config.public_demo() and resources.visitor_key() is None


def key_box() -> None:
    """Let a visitor use their own OpenRouter key for this session only (public demo)."""
    if not config.public_demo():
        return
    with st.expander(t("demo.key_title"), icon=":material/key:"):
        if resources.visitor_key() is not None:
            st.caption(t("demo.key_in_use"))
            st.button(
                t("demo.key_forget"),
                icon=":material/key_off:",
                key="public_demo_forget_key",
                on_click=resources.forget_visitor_key,
                width="stretch",
            )
            return
        st.caption(t("demo.key_notice"))
        refused = st.session_state.pop(KEY_REFUSED, None)
        if refused in ("demo.key_refused", "demo.key_session_gone"):
            st.error(t(refused), icon=":material/error:")
        with st.form("public_demo_key_form", border=False):
            st.text_input(
                t("demo.key_label"),
                type="password",
                key=KEY_FIELD,
                max_chars=config.VISITOR_KEY_MAX_CHARS,
                autocomplete="off",
            )
            st.form_submit_button(
                t("demo.key_use"), icon=":material/key:", on_click=_keep_key, width="stretch"
            )


def _keep_key() -> None:
    """Move the pasted key out of the field into the session's keep, or refuse what is no key."""
    # Emptied first, so the field never draws the key again and no later run holds it there.
    value = st.session_state.get(KEY_FIELD, "")
    st.session_state[KEY_FIELD] = ""
    key = value.strip() if isinstance(value, str) else ""
    if not _looks_like_a_key(key):
        st.session_state[KEY_REFUSED] = "demo.key_refused"
    elif not resources.keep_visitor_key(key):
        # The session's store was deleted (its time limit) since the page was drawn.
        st.session_state[KEY_REFUSED] = "demo.key_session_gone"


def _looks_like_a_key(key: str) -> bool:
    """Return whether the text could be a key: printable ASCII, no spaces, not too long."""
    return (
        0 < len(key) <= config.VISITOR_KEY_MAX_CHARS
        and key.isascii()
        and key.isprintable()
        and not any(character.isspace() for character in key)
    )


def replay_note() -> None:
    """Say, next to an AI action in the public demo, that its answer is a recorded example."""
    if _replaying():
        note = t("demo.replay_note", video=config.CAPSTONE_VIDEO_URL)
        st.caption(f":material/history: {note}")


def recorded_question() -> str | None:
    """Offer the chat's recorded questions in the public demo; return the one pressed, if any."""
    if not _replaying():
        return None
    st.caption(t("demo.recorded_questions"))
    pressed = None
    for number, question in enumerate(demo.CHAT_QUESTIONS):
        if st.button(question, key=f"demo_question_{number}", icon=":material/chat:"):
            pressed = question
    return pressed
