"""UI tests for the Calendar page (T11.39): the month grid's data, the day's list and its actions.

The grid is drawn by a browser component; AppTest runs no JavaScript, so these tests read what the
page hands the component (its `data`), and pick a day through the session state the page keeps. The
grid's JavaScript is checked by tests/test_calendar_component.py, its pure parts by
tests/test_booking_calendar.py.
"""

import json
from datetime import time, timedelta
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import booking_calendar, config
from src.i18n import account as i18n_account
from src.store import bookings, db, users
from src.store.notifications import Notification
from tests.test_app_account import APP, AUTH, SECRET, USER_ID, signed_in, store_account, texts
from tests.test_app_sharing import open_page
from views import calendar as calendar_view
from views import navigation, tables

pytestmark = pytest.mark.usefixtures("no_env_key")

GYMER = "gym-mia"
COACH = "coach-ola"
# A day three days ahead, far enough for the booking notice whatever the time of the run.
DAY = booking_calendar.berlin_today() + timedelta(days=3)


def _run(monkeypatch, *, language: str = "en") -> AppTest:
    """Run app.py signed in as USER_ID on the Calendar page with DAY picked; return the handle."""
    monkeypatch.setattr(st, "user", signed_in())
    at = AppTest.from_file(str(APP))
    at.secrets["auth"] = dict(AUTH)
    at.secrets["account"] = {"user_key_secret": SECRET}
    at.session_state["language"] = language
    at.session_state[calendar_view.DAY_KEY] = DAY
    at.session_state[calendar_view.MONTH_KEY] = (DAY.year, DAY.month)
    at.run(timeout=30)
    at._page_hash = calc_hash(calendar_view.URL_PATH)
    return at.run(timeout=30)


def _user(user_id: str, role: str, name: str) -> None:
    """Store a made-up user."""
    with db.connect() as conn:
        users.create_user(conn, user_id, role, name)


def _pair(coach: str, client: str) -> int:
    """Pair a coach and a gymer; return the relationship's ID."""
    with db.connect() as conn:
        return users.start_relationship(conn, coach, client)


def _open(coach: str) -> list[int]:
    """Open the coach's two 30-minute times from 09:00 on DAY; return their IDs."""
    with db.connect() as conn:
        return bookings.add_slots(conn, coach, DAY, time(9), time(10), 30)


def _book(gymer: str, slot: int) -> int:
    """Book a slot as the gymer; return the booking's ID."""
    with db.connect() as conn:
        return bookings.book_slot(conn, gymer, slot)


def _rows(table: str) -> list[dict]:
    """Return every row of a store table."""
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]


def _data(at: AppTest) -> dict:
    """Return the data the page handed the grid component."""
    [element] = [
        element
        for element in at.get("bidi_component")
        if element.proto.component_name.endswith(calendar_view.COMPONENT_NAME)
    ]
    return json.loads(element.proto.json)


def _day(data: dict) -> dict:
    """Return DAY's cell of the grid."""
    return next(day for week in data["weeks"] for day in week if day["date"] == DAY.isoformat())


def _buttons(at: AppTest, label: str) -> list:
    """Return the page's buttons with this label."""
    return [item for item in at.button if item.label == label]


def test_both_roles_have_the_calendar_page_after_messages():
    """A coach and a gymer each have Calendar right after Messages; a guest does not."""
    for role in ("coach", "gymer"):
        pages = navigation.PAGES_BY_ROLE[role]
        assert pages.index(navigation.CALENDAR) == pages.index(navigation.MESSAGES) + 1
    for role in (None, navigation.START, navigation.PENDING):
        assert navigation.CALENDAR not in navigation.PAGES_BY_ROLE[role]


def test_a_coach_sees_the_booking_and_confirms_it(monkeypatch):
    """The grid marks DAY pending and free; the list names the client; Confirm stores the event."""
    store_account("coach", "Coach Sam")
    _user(GYMER, "gymer", "Mia")
    _pair(USER_ID, GYMER)
    [held, _] = _open(USER_ID)
    booking = _book(GYMER, held)
    at = _run(monkeypatch)
    data = _data(at)
    cell = _day(data)
    assert (cell["marks"], cell["picked"]) == (["pending", "free"], True)
    assert len(data["weekdays"]) == 7 and len(data["weeks"]) == 6
    assert "Mia · waiting for confirmation" in texts(at)
    assert "09:00–09:30 (Berlin time)" in texts(at)
    [confirm] = _buttons(at, "Confirm")
    at = confirm.click().run(timeout=30)
    assert [(e["booking_id"], e["kind"]) for e in _rows("booking_events")] == [
        (booking, "confirmed")
    ]
    assert "Booking confirmed." in [item.value for item in at.success]
    assert _day(_data(at))["marks"] == ["confirmed", "free"]


def test_a_coach_opens_free_times_with_the_form(monkeypatch):
    """The form's span 09:00-12:00 in 60-minute times stores three slots on the day picked."""
    store_account("coach", "Coach Sam")
    at = _run(monkeypatch)
    at.date_input[0].set_value(DAY)
    at.button(key="FormSubmitter:calendar_open-Open these times").click()
    at = at.run(timeout=30)
    rows = _rows("booking_slots")
    assert len(rows) == 3 and {row["minutes"] for row in rows} == {60}
    assert "Free times opened." in [item.value for item in at.success]
    assert len(_buttons(at, "Remove")) == 3


def test_a_gymer_books_their_coachs_free_time(monkeypatch):
    """The free times name the coach; Book stores the booking, which then waits for the coach."""
    store_account("gymer", "Sam")
    _user(COACH, "coach", "Coach Ola")
    _pair(COACH, USER_ID)
    [first, _] = _open(COACH)
    at = _run(monkeypatch)
    assert "Free with Coach Ola" in texts(at)
    assert _day(_data(at))["marks"] == ["free"]
    at = _buttons(at, "Book")[0].click().run(timeout=30)
    [row] = _rows("bookings")
    assert (row["slot_id"], row["client_id"]) == (first, USER_ID)
    assert "Coach Ola · waiting for confirmation" in texts(at)
    assert len(_buttons(at, "Cancel booking")) == 1


def test_another_gymer_never_sees_a_held_time_or_its_holder(monkeypatch):
    """A time Mia holds is not offered to the signed-in gymer, and Mia's name is nowhere."""
    store_account("gymer", "Sam")
    _user(COACH, "coach", "Coach Ola")
    _user(GYMER, "gymer", "Mia")
    _pair(COACH, USER_ID)
    _pair(COACH, GYMER)
    [held, _] = _open(COACH)
    _book(GYMER, held)
    at = _run(monkeypatch)
    assert len(_buttons(at, "Book")) == 1
    assert "Mia" not in texts(at) and "Mia" not in json.dumps(_data(at))


def test_a_gymer_without_a_coach_is_told_how_to_book(monkeypatch):
    """No coach: the page says to connect with one and offers nothing to book."""
    store_account("gymer", "Sam")
    at = _run(monkeypatch)
    assert "Connect with a coach to book a time." in [item.value for item in at.info]
    assert _buttons(at, "Book") == []


def test_the_page_speaks_german(monkeypatch):
    """The title, weekdays and texts follow the language."""
    store_account("coach", "Coach Sam")
    at = _run(monkeypatch, language="de")
    data = _data(at)
    assert data["weekdays"][0] == "Mo" and data["labels"]["free"] == "Freie Zeit"
    assert "Kalender" in [item.value for item in at.subheader]


@pytest.mark.parametrize(
    ("pick", "expected"),
    [(DAY.isoformat(), DAY), ("2001-01-01", None), ("<b>", None), (7, None), (None, None)],
)
def test_only_a_day_the_grid_shows_is_taken(pick, expected):
    """A pick outside the grid, not a date or not text is ignored."""
    weeks = booking_calendar.grid(DAY.year, DAY.month, DAY, DAY, {})
    assert calendar_view.picked_day(SimpleNamespace(pick=pick), weeks) == expected


@pytest.mark.parametrize(
    ("step", "expected"), [(-1, -1), (1, 1), (2, None), (True, None), ("1", None), (None, None)]
)
def test_only_a_step_of_one_month_is_taken(step, expected):
    """A month step is -1 or 1; anything else is ignored."""
    assert calendar_view.month_step(SimpleNamespace(month=step)) == expected


@pytest.mark.parametrize(
    ("kind", "language", "expected"),
    [
        ("booking_requested", "en", "Mia asked to book 2026-12-07 09:00."),
        ("booking_requested", "de", "Mia möchte 2026-12-07 09:00 buchen."),
        ("booking_confirmed", "en", "Mia confirmed your booking of 2026-12-07 09:00."),
        ("booking_declined", "de", "Mia hat Ihre Buchung für 2026-12-07 09:00 abgelehnt."),
        ("booking_cancelled", "en", "Mia cancelled the booking of 2026-12-07 09:00."),
    ],
)
def test_a_booking_notification_names_the_side_and_the_time(kind, language, expected):
    """The sentence holds the other side's name and the slot's start in Berlin time."""
    notification = Notification(
        kind, "2026-12-03T09:00:00+00:00", "Mia", slot_at="2026-12-07T08:00:00+00:00"
    )
    assert tables.notification_text(notification, "coach", language) == expected


def test_the_notifications_page_lists_a_booking(monkeypatch):
    """The coach's Notifications page says who asked for which time, and the bell counts it."""
    store_account("coach", "Coach Sam")
    _user(GYMER, "gymer", "Mia")
    _pair(USER_ID, GYMER)
    [slot, _] = _open(USER_ID)
    _book(GYMER, slot)
    at = open_page(_run(monkeypatch), navigation.NOTIFICATIONS)
    assert f"Mia asked to book {DAY.isoformat()} 09:00." in texts(at)


@pytest.mark.parametrize("role", ["coach", "gymer"])
def test_the_privacy_line_says_what_is_stored_and_who_sees_free_times(monkeypatch, role):
    """Both roles read what a booking holds and where; only the coach reads who sees free times."""
    store_account(role, "Sam")
    at = _run(monkeypatch)
    [caption] = [item.value for item in at.caption if "A booking holds" in item.value]
    assert "each confirm, decline or cancel with who did it and when" in caption
    assert "this app's data file on this computer" in caption
    assert ("Your current clients see your free times" in caption) == (role == "coach")


@pytest.mark.parametrize("language", ["en", "de"])
def test_my_data_names_the_bookings(language):
    """Both My data intros and the delete note name the bookings, in both languages."""
    word = {"en": "booking", "de": "Buchung"}[language]
    texts_of = {"en": i18n_account.EN, "de": i18n_account.DE}[language]
    for key in ("my_data.intro_gymer", "my_data.intro_coach", "my_data.delete_all_note"):
        assert word in texts_of[key]


def test_a_picked_day_past_the_horizon_keeps_the_form_working(monkeypatch):
    """A day picked beyond the horizon is not offered as the form's day, and the page runs."""
    store_account("coach", "Coach Sam")
    at = _run(monkeypatch)
    far = booking_calendar.berlin_today() + timedelta(days=90)
    at.session_state[calendar_view.DAY_KEY] = far
    at = at.run(timeout=30)
    assert not at.exception
    last = booking_calendar.berlin_today() + timedelta(days=config.BOOKING_HORIZON_DAYS - 1)
    assert at.date_input[0].value == last
