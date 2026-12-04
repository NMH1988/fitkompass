"""The logo comes alive (T11.27): logo D shows when the AI works, when an action worked or failed.

A browser component of our own (`views/components/brand_motion.mjs` and `.css`, `st.components.v2`,
as the Messages page's) draws the logo in one state from `STATES`, which this module checks:
`working` (the needle turns slowly), `done` (the needle settles and the dumbbell bounces once),
`error` (the needle wobbles twice) and `idle` (still). Its html is the logo file itself
(`config.LOGO_PATH`, shapes only), hidden from screen readers, and a line of text with
`role="status"` says the state, so motion is never the only signal. The component receives only
the state and a fixed label from `src/i18n/`, never a user's or a model's text.

`working()` replaces a spinner while the AI works. `play()` keeps a moment (`done` or `error`) for
the page's next run, as the pages' flashes are kept, and `show_moment()` draws it once there: in the
run the action's rerun starts, and never again. When one action is both, `error` wins. A gymer's
save that brings the current week to 7 of 7 days logged (the count My week shows) plays `done`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import streamlit as st

from src import account as accounts
from src import config, dashboard, i18n, metrics
from src.store.access import NotFound
from views import account
from views.text import t

NAME = "fitkompass_brand_motion"
STATES = ("working", "done", "error", "idle")
# The moments an action plays on the page where it happened, kept for its next run.
MOMENTS = ("done", "error")
# The pages that play a moment, each with its own key, so a moment shows only where it happened.
PAGES = ("messages", "today", "recipes", "client_week")
_MOMENT_KEY = "brand_motion_moment_{page}"
_HERE = Path(__file__).parent / "components"
# The component's root: the logo file as it is, hidden from screen readers, and the state's line.
_HTML = (
    '<div class="fk-brand"><span class="fk-brand-drawing" aria-hidden="true">'
    + config.LOGO_PATH.read_text(encoding="utf-8").strip()
    + '</span><p class="fk-brand-label" role="status"></p></div>'
)
# Registered once, at import: our own JavaScript and CSS, read from the repo, never user text.
_COMPONENT = st.components.v2.component(
    NAME,
    html=_HTML,
    css=(_HERE / "brand_motion.css").read_text(encoding="utf-8"),
    js=(_HERE / "brand_motion.mjs").read_text(encoding="utf-8"),
)


def check_state(state: object) -> str:
    """Return the state if it is one of `STATES`; raise ValueError otherwise."""
    if not isinstance(state, str) or state not in STATES:
        raise ValueError("not a state of the logo")
    return state


def check_label(key: object) -> str:
    """Return the label's key if it is a text of `src/i18n/`; raise ValueError otherwise."""
    if not isinstance(key, str) or key not in i18n.TEXT["en"]:
        raise ValueError("not a text of src/i18n/")
    return key


def _draw(state: str, label: str, key: str) -> None:
    """Mount the component with the state and the label's text in this language."""
    _COMPONENT(key=key, data={"state": state, "label": label})


def show(state: str, key: str, label: str | None = None) -> None:
    """Draw the logo in a checked state, with the label's text (by default the state's own)."""
    checked = check_state(state)
    _draw(checked, t(check_label(label or f"brand.{checked}")), key)


@contextmanager
def working(key: str, label: str = "brand.working") -> Iterator[None]:
    """Show the logo in `working` while the block runs (the AI's work), then take it away."""
    slot = st.empty()
    with slot:
        show("working", key, label)
    try:
        yield
    finally:
        slot.empty()


def _moment_key(page: str) -> str:
    """Return the session key that keeps a page's moment for its next run."""
    if page not in PAGES:
        raise ValueError("not a page that plays a moment")
    return _MOMENT_KEY.format(page=page)


def play(page: str, state: str) -> None:
    """Keep a moment for the page's next run; an error kept already stays (error wins)."""
    if check_state(state) not in MOMENTS:
        raise ValueError("only done or error is played once")
    key = _moment_key(page)
    if st.session_state.get(key) != "error":
        st.session_state[key] = state


def take_moment(page: str) -> str | None:
    """Return the page's kept moment and forget it, so it plays once."""
    return st.session_state.pop(_moment_key(page), None)


def show_moment(page: str, key: str) -> None:
    """Draw the page's kept moment once, if it has one."""
    state = take_moment(page)
    if state is not None:
        show(state, key)


def week_count(user_id: str) -> tuple[int, int] | None:
    """Return the current week's logged days and its days, as My week counts; None if unread."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            week = dashboard.own_week(conn, user_id, metrics.week_start(metrics.berlin_day()))
    except accounts.StoreUnavailable, accounts.AccountError, NotFound:
        return None  # no moment: a count that cannot be read is never a failed save
    return week.nutrition.logged_days, week.nutrition.days_in_week


def play_if_week_complete(page: str, user_id: str, before: tuple[int, int] | None) -> None:
    """Play done when a save brought the current week from fewer days to every day logged."""
    if before is None or before[0] >= before[1]:
        return
    after = week_count(user_id)
    if after is not None and after[0] >= after[1]:
        play(page, "done")
