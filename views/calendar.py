"""The Calendar page (T11.39): a coach's free times, a gymer's bookings, both sides' month view.

A month grid drawn by a browser component of our own (`views/components/calendar.mjs`,
`st.components.v2`): Monday first, today and the picked day marked, a dot per kind on each day (a
booking waiting for confirmation, a confirmed one, a free time), and arrows to the months around.
A pick or a month step comes back as a trigger value, which the page checks (a date shown in the
grid, a step of one) before it uses it. Below the grid, the picked day's list in Berlin time with
the actions the store allows: a gymer books one of their current coach's free times and cancels
their own booking; a coach opens free times, removes a free one, and confirms, declines or cancels
a booking. Every read and write goes through `src/store/bookings.py` with the session's own user
ID (`views/account.py`); nothing here reaches a model, and the other side's display name is
escaped as Markdown.
"""

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import NoReturn

import streamlit as st

from src import account as accounts
from src import booking_calendar, chat, config
from src.store import bookings
from src.store.access import NotFound
from src.store.values import StoreValueError
from views import account, header, links
from views.text import t

URL_PATH = "calendar"
ROLES = ("coach", "gymer")
COMPONENT_NAME = "fitkompass_calendar"
COMPONENT_KEY = "calendar_grid"
# The month shown, as (year, month), and the day picked; both kept for the session only.
MONTH_KEY = "calendar_month"
DAY_KEY = "calendar_day"
# The outcome of the last action, shown once on the next run: ("saved" | "error", key).
FLASH_KEY = "calendar_flash"
# The free-times form's own outcome, shown inside it, and whether the form is open: a form that
# closed after a press would hide its outcome (T11.55).
OPEN_FLASH_KEY = "calendar_open_flash"
OPEN_KEY = "calendar_open_expanded"
# The free-times form's fields, and the picked day they were last filled for.
FORM_DAY_KEY = "calendar_open_day"
FORM_FROM_KEY = "calendar_open_from"
FORM_TO_KEY = "calendar_open_to"
FILLED_FOR_KEY = "calendar_open_filled_for"
# Set by the form's button before the run of its press, which must never refill the fields.
OPEN_PRESSED_KEY = "calendar_open_pressed"
_HERE = Path(__file__).parent / "components"
# The component's root; the JavaScript fills it with elements and text only.
_HTML = '<div class="fk-calendar"></div>'
_COMPONENT = st.components.v2.component(
    COMPONENT_NAME,
    html=_HTML,
    css=(_HERE / "calendar.css").read_text(encoding="utf-8"),
    js=(_HERE / "calendar.mjs").read_text(encoding="utf-8"),
)
# Each store refusal's text.
_REFUSALS: dict[type[Exception], str] = {
    StoreValueError: "calendar.invalid_span",
    bookings.SlotOverlap: "calendar.overlap",
    bookings.TooManySlots: "calendar.too_many_slots",
    bookings.SlotBooked: "calendar.slot_booked",
    bookings.SlotTaken: "calendar.taken",
    bookings.TooLate: "calendar.too_late",
    bookings.TooManyBookings: "calendar.too_many_bookings",
    bookings.BookingClosed: "calendar.closed",
    NotFound: "calendar.gone",
    accounts.StoreUnavailable: "account.store_unavailable",
}


def _flash(outcome: str, key: str, where: str = FLASH_KEY) -> NoReturn:
    """Keep the outcome of the user's action for the next run, and rerun (never returns)."""
    st.session_state[where] = (outcome, key)
    st.rerun()


def _show_flash(where: str = FLASH_KEY) -> None:
    """Show the outcome of the user's last action once."""
    flash = st.session_state.pop(where, None)
    if flash is None:
        return
    outcome, key = flash
    if outcome == "saved":
        st.success(t(key), icon=":material/check_circle:")
    else:
        st.error(t(key), icon=":material/error:")


def _act(write: Callable[..., object], args: tuple, saved: str, where: str = FLASH_KEY) -> NoReturn:
    """Run one store write with the session's user; keep its outcome or refusal, and rerun."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            write(conn, *args)
    except tuple(_REFUSALS) as refused:
        key = next(key for kind, key in _REFUSALS.items() if isinstance(refused, kind))
        _flash("error", key, where)
    _flash("saved", saved, where)


def _month(today: date) -> tuple[int, int]:
    """Return the month shown: the one kept for the session, else today's."""
    kept = st.session_state.get(MONTH_KEY)
    return kept if kept is not None else (today.year, today.month)


def _picked(today: date) -> date:
    """Return the day picked: the one kept for the session, else today."""
    kept = st.session_state.get(DAY_KEY)
    return kept if isinstance(kept, date) else today


def _read(user_id: str, year: int, month: int) -> dict:
    """Return what the user may see in the grid's weeks (raises the store's errors)."""
    start, end = booking_calendar.window(year, month)
    with accounts.open_store(account.store_path()) as conn:
        return bookings.calendar(conn, user_id, start, end)


def _grid(year: int, month: int, today: date, picked: date, found: dict) -> None:
    """Draw the month grid, and take a pick or a month step it sends back."""
    marks = booking_calendar.day_marks(found)
    weeks = booking_calendar.grid(year, month, today, picked, marks)
    result = _COMPONENT(
        key=COMPONENT_KEY,
        data={
            "title": t("calendar.title", month=t(f"calendar.month.{month}"), year=str(year)),
            "weekdays": [t(f"calendar.weekday.{day}") for day in range(7)],
            "weeks": weeks,
            "labels": {
                "prev": t("calendar.prev"),
                "next": t("calendar.next"),
                **{mark: t(f"calendar.mark.{mark}") for mark in booking_calendar.MARKS},
            },
        },
        on_pick_change=lambda: None,
        on_month_change=lambda: None,
    )
    day = picked_day(result, weeks)
    if day is not None and day != picked:
        st.session_state[DAY_KEY] = day
        st.session_state[MONTH_KEY] = (day.year, day.month)
        st.rerun()
    step = month_step(result)
    if step is not None:
        st.session_state[MONTH_KEY] = booking_calendar.shift_month(year, month, step)
        st.rerun()


def picked_day(result: object, weeks: list) -> date | None:
    """Return the day the grid sent back, only if it is one of the days it shows; else None."""
    pick = getattr(result, "pick", None)
    shown = {day["date"] for week in weeks for day in week}
    return date.fromisoformat(pick) if isinstance(pick, str) and pick in shown else None


def month_step(result: object) -> int | None:
    """Return the month step the grid sent back, only if it is -1 or 1; else None."""
    step = getattr(result, "month", None)
    return step if type(step) is int and step in (-1, 1) else None


def _times(item: dict) -> str:
    """Return an item's start and end in Berlin time."""
    return t(
        "calendar.times", start=item["start"].strftime("%H:%M"), end=item["end"].strftime("%H:%M")
    )


def _heading(day: date, today: date) -> str:
    """Return the day list's heading: the weekday, the day and the month, and "today"."""
    text = t(
        "calendar.day_heading",
        weekday=t(f"calendar.weekday.{day.weekday()}"),
        day=str(day.day),
        month=t(f"calendar.month.{day.month}"),
    )
    return f"{text} · {t('calendar.today')}" if day == today else text


def _booking_row(user: dict, item: dict) -> None:
    """Show one booking: the times, the other side and the status, and its allowed actions."""
    name = item["other_name"] or t("calendar.unknown_name")
    status = t(f"calendar.status.{item['status']}")
    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        line = t("calendar.booking_line", name=chat.escape_markdown(name), status=status)
        st.markdown(f"**{_times(item)}**  \n{line}")
    with right:
        booking_id = item["id"]
        if item["can_decide"]:
            if st.button(
                t("calendar.confirm"), key=f"calendar_confirm_{booking_id}", type="primary"
            ):
                _act(bookings.confirm_booking, (user["id"], booking_id), "calendar.confirmed")
            if st.button(t("calendar.decline"), key=f"calendar_decline_{booking_id}"):
                _act(bookings.decline_booking, (user["id"], booking_id), "calendar.declined")
        if item["can_cancel"]:
            if st.button(t("calendar.cancel"), key=f"calendar_cancel_{booking_id}"):
                _act(bookings.cancel_booking, (user["id"], booking_id), "calendar.cancelled")


def _slot_row(user: dict, item: dict, coach_name: str | None) -> None:
    """Show one free time: Book for a gymer, Remove for its coach."""
    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        if user["role"] == "coach":
            label = t("calendar.free_coach")
        else:
            label = t("calendar.free_gymer", coach=chat.escape_markdown(coach_name or ""))
        st.markdown(f"**{_times(item)}**  \n{label}")
    with right:
        slot_id = item["id"]
        if user["role"] == "coach":
            if st.button(t("calendar.withdraw"), key=f"calendar_withdraw_{slot_id}"):
                _act(bookings.withdraw_slot, (user["id"], slot_id), "calendar.withdrawn")
        elif st.button(t("calendar.book"), key=f"calendar_book_{slot_id}", type="primary"):
            _act(bookings.book_slot, (user["id"], slot_id), "calendar.booked")


def _day_list(user: dict, found: dict, picked: date, today: date) -> None:
    """Show the picked day's bookings and free times in time order, with their actions."""
    st.markdown(f"#### {_heading(picked, today)}")
    items = booking_calendar.day_items(found, picked)
    if user["role"] == "gymer" and not found.get("has_coach"):
        st.info(t("calendar.no_coach"), icon=":material/person_search:")
        links.link(links.SHARING)
    if not items:
        st.caption(t("calendar.nothing"))
        return
    for item in items:
        with st.container(border=True):
            if item["type"] == "booking":
                _booking_row(user, item)
            else:
                _slot_row(user, item, found.get("coach_name"))


def _mark_open_pressed() -> None:
    """Note that the free-times form was pressed, before the run that handles the press."""
    st.session_state[OPEN_PRESSED_KEY] = True


def _fill_open_form(day: date, today: date, last: date, saved: bool) -> None:
    """Set the free-times form's day, from and to to the default span when they need it."""
    # The fields have keys, so a default that moves with the clock never replaces what the coach
    # typed (a field without a key is a new one when its value= changes, and the store would open
    # the new default). They are set here, before they are drawn: when the visit draws them first
    # (Streamlit drops a field's key in a run that does not draw it, so a later visit gets a span
    # still ahead), for another picked day, after times were opened, or when the day they hold has
    # left the days offered (after midnight).
    if st.session_state.pop(OPEN_PRESSED_KEY, False) and FORM_FROM_KEY in st.session_state:
        return  # a value set now would replace what the coach typed and pressed
    kept = st.session_state.get(FORM_DAY_KEY)
    if (
        not saved
        and FORM_FROM_KEY in st.session_state
        and st.session_state.get(FILLED_FOR_KEY) == day
        and kept is not None
        and today <= kept <= last
    ):
        return
    first_day, first, last_time = booking_calendar.default_span(day)
    st.session_state[FORM_DAY_KEY] = min(first_day, last)
    st.session_state[FORM_FROM_KEY] = first
    st.session_state[FORM_TO_KEY] = last_time
    st.session_state[FILLED_FOR_KEY] = day


def _open_form(user_id: str, picked: date, today: date) -> None:
    """Show the coach's form to open free times on a day: from, to and each time's length."""
    flash = st.session_state.get(OPEN_FLASH_KEY)
    if flash is not None:
        st.session_state[OPEN_KEY] = True  # its outcome is shown inside it
    # The last day offered is one before the horizon, so a time on it is within the store's
    # limit of now plus the horizon. The one exception: a late time on that day, opened just
    # after midnight with the autumn clock change in between, which the store then refuses
    # with the usual message.
    last = today + timedelta(days=config.BOOKING_HORIZON_DAYS - 1)
    saved = flash is not None and flash[0] == "saved"
    _fill_open_form(min(max(picked, today), last), today, last, saved)
    # On a press just after midnight the field still holds yesterday, which a min_value of today
    # would turn into an error; the store refuses the past span instead, and the next run fills
    # the field again from today.
    earliest = min(today, st.session_state.get(FORM_DAY_KEY) or today)
    with st.expander(
        t("calendar.open_title"), icon=":material/event_available:", key=OPEN_KEY, on_change="rerun"
    ):
        _show_flash(OPEN_FLASH_KEY)
        with st.form("calendar_open", border=False):
            day = st.date_input(
                t("calendar.open_day"),
                key=FORM_DAY_KEY,
                min_value=earliest,
                max_value=last,
                format="YYYY-MM-DD",
            )
            left, right = st.columns(2)
            with left:
                start = st.time_input(t("calendar.open_from"), key=FORM_FROM_KEY, step=900)
            with right:
                end = st.time_input(t("calendar.open_to"), key=FORM_TO_KEY, step=900)
            # The labels are made in the run: a widget's format_func may also be called outside
            # it, where the session's language cannot be read.
            lengths = {
                value: t("calendar.open_length_value", minutes=value)
                for value in config.BOOKING_SLOT_MINUTES
            }
            minutes = st.selectbox(
                t("calendar.open_length"),
                config.BOOKING_SLOT_MINUTES,
                index=len(config.BOOKING_SLOT_MINUTES) - 1,
                format_func=lengths.__getitem__,
            )
            st.caption(t("calendar.open_help"))
            submitted = st.form_submit_button(
                t("calendar.open_submit"),
                icon=":material/add:",
                type="primary",
                on_click=_mark_open_pressed,
            )
    if submitted:
        st.session_state[DAY_KEY] = day
        st.session_state[MONTH_KEY] = (day.year, day.month)
        # The fields already hold this day: a refusal keeps the span typed for it.
        st.session_state[FILLED_FOR_KEY] = day
        _act(
            bookings.add_slots,
            (user_id, day, start, end, minutes),
            "calendar.opened",
            OPEN_FLASH_KEY,
        )


def page() -> None:
    """Show the Calendar page: the month grid, the coach's form and the picked day's list."""
    with header.main_column():
        header.show()
        account.store_notice()
        user = account.current_user()
        if user is None or user["role"] not in ROLES:
            return  # not registered for them (views/navigation.py); never reached
        st.subheader(t("page.calendar"))
        st.caption(t(f"calendar.intro_{user['role']}"))
        _show_flash()
        today = booking_calendar.berlin_today()
        year, month = _month(today)
        picked = _picked(today)
        try:
            found = _read(user["id"], year, month)
        except accounts.StoreUnavailable:
            st.error(t("account.store_unavailable"), icon=":material/error:")
            return
        except NotFound, accounts.AccountError:
            return  # the account was deleted in another tab: the next run shows the welcome page
        _grid(year, month, today, picked, found)
        if user["role"] == "coach":
            _open_form(user["id"], picked, today)
        _day_list(user, found, picked, today)
        privacy = t("calendar.privacy")
        if user["role"] == "coach":
            privacy = f"{privacy} {t('calendar.privacy_coach')}"
        st.caption(f":material/lock: {privacy}")
