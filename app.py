"""Streamlit entry point: composes the page; the views are in views/, the logic in src/."""

import streamlit as st

from src import config, i18n, observability, page_errors
from src.agent import memory
from views import (
    about,
    account,
    getting_started,
    navigation,
    notifications,
    public_demo,
    serving,
    sidebar,
)

# The secrets are read through st.secrets on the pages (the API reads the files, T12.3); first, as
# everything below may read one.
serving.use_streamlit_secrets()
# One JSON log handler for the app's lines, set up on every rerun (it keeps a single handler, T8.2).
observability.configure_logging()
# An uncaught error in a page, a fragment or a callback logs its diagnostic only (T11.74).
page_errors.capture()
# The public demo runs app.py without serve.py's lifespan hook: its library loggers go through the
# JSON handler at WARNING too, now and after each of Streamlit's config parses, so uvicorn's line
# with a visitor's address stays out of the host's log (docs/SECURITY.md, T11.62).
if config.public_demo_requested():
    serving.quiet_library_logs_on_pages()

# The language: English at the start of a session, whatever the browser's (T9.5), then the user's
# choice in the sidebar (T7.1, moved from the header in T9.23) or the start page's link (T9.5).
# Written once, before the control is drawn, so it is kept for the session.
if i18n.SESSION_KEY not in st.session_state:
    st.session_state[i18n.SESSION_KEY] = config.DEFAULT_LANGUAGE
# Kept as the session's own value, so a run that draws no language control (the start page) does
# not drop it with the widget's state (T9.5).
st.session_state[i18n.SESSION_KEY] = st.session_state[i18n.SESSION_KEY]

st.set_page_config(
    page_title=i18n.t("app.title", st.session_state[i18n.SESSION_KEY]),
    page_icon=config.LOGO_PATH,
    layout="wide",
)
# The app's own stylesheet, once per run: fixed CSS from the repo, never user or model text (T9.23).
st.html(config.APP_CSS_PATH)
# The logo at the top of the sidebar (and in the header when it is collapsed): the repo's own SVG,
# read by Streamlit as text, so Pillow opens no image (docs/SECURITY.md) (T11.26).
st.logo(config.LOGO_PATH, size="large")
# The public demo (T11.56) stops here on a server key or when full, else shows its banner.
if not public_demo.gate():
    st.stop()

# Session state: "profile" holds the UserProfile (kg and cm), "units" the unit system the user
# chose, "language" the UI language (T7.1) and "messages" the chat history (questions, and
# TurnResults with their priced TurnUsage under "usage", T5.1); "food_result" the Food lookup
# tab's last result (USDA data only), with its inputs under "food_query" and "food_grams";
# "conversation" the chat's memory, the session's own checkpointer and thread (T9.4; never in
# st.cache_resource, so sessions share nothing); "account" this run's signed-in user (ID, role,
# display name), worked out again on every run from the sign-in or the demo picker (T9.5). All
# live for the session only and are never logged (docs/SECURITY.md).
st.session_state.setdefault("units", config.DEFAULT_UNIT_SYSTEM)
st.session_state.setdefault("messages", [])
if "conversation" not in st.session_state:
    st.session_state["conversation"] = memory.Conversation()

# The user decides which pages exist in this run (D20): a guest's chat, a new account's welcome
# page, or a role's pages. The account block sits at the top of the sidebar, under the menu.
user = account.resolve()
# The start page has no sidebar (T9.5): it shows its own language link.
on_start = account.needs_start(user)
if not on_start:
    with st.sidebar:
        account.sidebar_block(user)
        public_demo.key_box()
role_pages = navigation.pages_for(user)
current_page = st.navigation(role_pages)
# The bell under the account block, and this run's toasts, once the pages are registered so the
# bell's link finds its page (T9.29); a guest and the welcome page have none.
if not on_start:
    notifications.sidebar(user)
# An error the page did not catch logs its diagnostic and shows a fixed text (T11.74).
navigation.run_page(current_page)
# A new user's welcome, once per user and session, after the page so its own dialog goes first;
# its Start button opens the role's home, where the getting started box is (T11.46).
if not on_start:
    getting_started.welcome(user, role_pages[0])
# Last in the sidebar on every other page: About, then the language control directly below it
# (the answer prompt's language parts say so, T9.23).
if not on_start:
    with st.sidebar:
        about.sidebar_button()
        sidebar.language_control()
