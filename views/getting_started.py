"""A new user's guide (T11.46): the getting started box on each role's home, the welcome dialog.

The box lists the role's first steps, each marked from the user's own data (`src/onboarding.py`)
and linked to the page where it is done; it is not drawn once every step is done, or after "Hide"
for the rest of the session. The welcome dialog opens once per user and session and stays open
until the user starts, skips or closes it. Both flags live in st.session_state only, so a sign-out
or a demo user switch (`account.clear_session()`) forgets them. Neither is drawn for a guest or on
the start and welcome pages.
"""

import streamlit as st

from src import account as accounts
from src import metrics, onboarding
from src.store.access import NotFound
from views import account, links
from views.text import t

# The roles that have the box and the dialog.
ROLES = ("coach", "gymer")
HIDDEN_KEY = "getting_started_hidden"
WELCOME_SHOWN_KEY = "welcome_shown"
WELCOME_OPEN_KEY = "welcome_open"
# The profile form's dialog (views/pages.py): Streamlit opens one dialog per run.
PROFILE_FORM_OPEN_KEY = "profile_form_open"
# Each step's link: the page where it is done.
STEP_PAGES = {
    "profile": links.PROFILE,
    "food": links.TODAY,
    "coach": links.SHARING,
    "code": links.CLIENTS,
    "client": links.CLIENTS,
    "recipe": links.RECIPE_LIBRARY,
}


def _steps(user: dict) -> tuple[onboarding.Step, ...] | None:
    """Return the user's steps from their own data, or None when the store cannot say."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            return onboarding.read_steps(conn, user["id"], user["role"], metrics.berlin_day())
    except accounts.StoreUnavailable, accounts.AccountError, NotFound:
        # The page's own reads show their own message, if any: the box adds none.
        return None


def _hide() -> None:
    """Hide the box for the rest of the session."""
    st.session_state[HIDDEN_KEY] = True


def box(user: dict | None) -> None:
    """Show the getting started box on the role's home, unless every step is done or hidden."""
    if user is None or user["role"] not in ROLES or st.session_state.get(HIDDEN_KEY):
        return
    steps = _steps(user)
    if steps is None or onboarding.all_done(steps):
        return
    done = sum(step.done for step in steps)
    progress = t("getting_started.progress", done=done, total=len(steps))
    title = f"{t('getting_started.title')} · {progress}"
    with st.expander(title, expanded=True, icon=":material/flag:"):
        for step in steps:
            mark = (
                f":material/check_circle: {t('getting_started.done')}"
                if step.done
                else f":material/radio_button_unchecked: {t('getting_started.todo')}"
            )
            st.markdown(f"**{mark}** · {t(f'getting_started.step.{step.key}')}")
            links.link(STEP_PAGES[step.key])
        st.button(
            t("getting_started.hide"),
            icon=":material/visibility_off:",
            key="getting_started_hide",
            on_click=_hide,
        )


def _close_welcome() -> None:
    """Close the welcome dialog for good in this session."""
    st.session_state[WELCOME_OPEN_KEY] = False


def _welcome_body(role: str, home: st.Page) -> None:
    """Show the welcome dialog's texts and its Start and Skip buttons."""
    st.markdown(t(f"welcome.{role}"))
    st.markdown(t("welcome.ai"))
    st.caption(t("welcome.next"))
    with st.container(horizontal=True):
        start = st.button(t("welcome.start"), type="primary", key="welcome_start")
        skip = st.button(t("welcome.skip"), key="welcome_skip")
    if start:
        _close_welcome()
        st.switch_page(home)
    if skip:
        _close_welcome()
        st.rerun()


def welcome(user: dict | None, home: st.Page) -> None:
    """Open the welcome dialog on the first run of a user's session, and keep it until closed."""
    if user is None or user["role"] not in ROLES:
        return
    if not st.session_state.get(WELCOME_SHOWN_KEY):
        st.session_state[WELCOME_SHOWN_KEY] = True
        st.session_state[WELCOME_OPEN_KEY] = True
    # Streamlit opens one dialog per run: with the profile form open, a later run opens this one.
    if st.session_state.get(WELCOME_OPEN_KEY) and not st.session_state.get(PROFILE_FORM_OPEN_KEY):
        # Built on each run, so the dialog's title is in the language chosen now.
        st.dialog(t("welcome.title"), on_dismiss=_close_welcome)(_welcome_body)(user["role"], home)
