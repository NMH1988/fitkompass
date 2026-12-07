"""The booking calendar in the store (T11.39): slots, bookings, their outcome and who sees what."""

import json
import sqlite3
from datetime import UTC, date, datetime, time, timedelta

import pytest

from src import booking_calendar, config
from src.store import bookings, my_data, notifications, users
from src.store.access import NotFound
from src.store.values import StoreValueError
from tests import store_world as world

# A fixed "now": Thursday 2026-12-03 09:00 UTC (10:00 in Berlin, winter time).
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
DAY = date(2026, 12, 7)  # the next Monday
MONTH = (datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store and return its relationship IDs."""
    return world.build(store_conn)


def _open(conn, coach=world.COACH_A, day=DAY, start=time(9), end=time(10), minutes=30):
    """Open the coach's slots on a Berlin day's span; return their IDs."""
    return bookings.add_slots(conn, coach, day, start, end, minutes, now=NOW)


def _rows(conn, table):
    """Return every row of a table as a dict."""
    return [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]


def _calendar(conn, user):
    """Return the user's calendar of December 2026 at NOW."""
    return bookings.calendar(conn, user, *MONTH, now=NOW)


def test_the_migration_adds_the_three_tables_and_refuses_changes(store_conn, relationships):
    """Slots change only when withdrawn, once; bookings and events never change."""
    [slot, _] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.SHARED, slot, now=NOW)
    bookings.confirm_booking(store_conn, world.COACH_A, booking, now=NOW)
    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute("UPDATE booking_slots SET minutes = 60 WHERE id = ?", (slot,))
    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute("UPDATE bookings SET client_id = ? WHERE id = ?", (world.ENDED, booking))
    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute("UPDATE booking_events SET kind = 'declined'")
    withdraw = "UPDATE booking_slots SET withdrawn_at = ? WHERE id = ?"
    store_conn.execute(withdraw, (NOW.isoformat(), slot))
    with pytest.raises(sqlite3.IntegrityError):
        store_conn.execute(withdraw, (NOW.isoformat(), slot))


def test_a_coach_opens_a_span_as_slots_in_utc(store_conn, relationships):
    """09:00-10:30 Berlin in 30-minute slots is three slots starting 08:00, 08:30, 09:00 UTC."""
    ids = _open(store_conn, end=time(10, 30))
    rows = _rows(store_conn, "booking_slots")
    assert [row["id"] for row in rows] == ids
    assert [row["starts_at"] for row in rows] == [
        "2026-12-07T08:00:00+00:00",
        "2026-12-07T08:30:00+00:00",
        "2026-12-07T09:00:00+00:00",
    ]
    assert {(row["coach_id"], row["minutes"], row["withdrawn_at"]) for row in rows} == {
        (world.COACH_A, 30, None)
    }


@pytest.mark.parametrize(
    ("day", "start", "end", "minutes", "field"),
    [
        (DAY, time(10), time(10), 30, "end"),  # empty
        (DAY, time(10), time(10, 20), 30, "end"),  # no whole slot
        (date(2026, 12, 3), time(9), time(10), 30, "start"),  # already past in Berlin
        (DAY + timedelta(days=config.BOOKING_HORIZON_DAYS), time(9), time(10), 30, "day"),
        (date(2027, 3, 28), time(2), time(3), 30, "start"),  # the spring gap
        (DAY, time(9), time(10), 20, "minutes"),
        (DAY, time(9), time(10), True, "minutes"),
        ("2026-12-07", time(9), time(10), 30, "day"),
    ],
)
def test_a_span_that_cannot_be_opened_writes_nothing(
    store_conn, relationships, day, start, end, minutes, field
):
    """Each refusal names the field and stores no slot."""
    with pytest.raises(StoreValueError) as refused:
        bookings.add_slots(store_conn, world.COACH_A, day, start, end, minutes, now=NOW)
    assert refused.value.field == field
    assert _rows(store_conn, "booking_slots") == []


def test_overlap_and_the_open_slot_limit_are_refused(store_conn, relationships, monkeypatch):
    """A slot overlapping an open one, or over the limit, is refused; a withdrawn one frees time."""
    [first, second] = _open(store_conn)
    with pytest.raises(bookings.SlotOverlap):
        _open(store_conn, start=time(9, 30), end=time(10, 15), minutes=45)
    # Another coach's slots never overlap this coach's.
    _open(store_conn, coach=world.COACH_B)
    bookings.withdraw_slot(store_conn, world.COACH_A, second, now=NOW)
    [again] = _open(store_conn, start=time(9, 30), end=time(10), minutes=30)
    assert again > second
    monkeypatch.setattr(config, "BOOKING_MAX_OPEN_SLOTS", 3)
    with pytest.raises(bookings.TooManySlots):
        _open(store_conn, start=time(11), end=time(12), minutes=30)
    assert first in [row["id"] for row in _rows(store_conn, "booking_slots")]


@pytest.mark.parametrize("user", [world.SHARED, world.MISSING, "", None])
def test_only_a_coach_opens_slots(store_conn, relationships, user):
    """A gymer, a missing user or a malformed ID gets NotFound and nothing is written."""
    with pytest.raises(NotFound):
        _open(store_conn, coach=user)
    assert _rows(store_conn, "booking_slots") == []


def test_a_gymer_books_their_coachs_free_slot(store_conn, relationships):
    """The booking names the slot, the relationship, both sides and the time; it reads pending."""
    [slot, _] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.UNSHARED, slot, now=NOW)
    [row] = _rows(store_conn, "bookings")
    assert row == {
        "id": booking,
        "slot_id": slot,
        "relationship_id": relationships[world.UNSHARED],
        "coach_id": world.COACH_A,
        "client_id": world.UNSHARED,
        "created_at": "2026-12-03T09:00:00+00:00",
    }
    [seen] = _calendar(store_conn, world.UNSHARED)["bookings"]
    assert (seen["status"], seen["other_name"], seen["can_cancel"]) == ("pending", "Coach A", True)
    assert not seen["can_decide"]


@pytest.mark.parametrize("user", [world.ENDED, world.OTHERS, world.COACH_A, world.MISSING, ""])
def test_no_one_else_books_a_slot(store_conn, relationships, user):
    """A former client, another coach's client, a coach and a stranger get NotFound."""
    [slot, _] = _open(store_conn)
    with pytest.raises(NotFound):
        bookings.book_slot(store_conn, user, slot, now=NOW)
    assert _rows(store_conn, "bookings") == []


def test_a_held_withdrawn_or_too_soon_slot_is_refused(store_conn, relationships, monkeypatch):
    """A taken slot, a withdrawn one, one too soon and one over the gymer's limit are refused."""
    [first, second] = _open(store_conn)
    bookings.book_slot(store_conn, world.SHARED, first, now=NOW)
    with pytest.raises(bookings.SlotTaken):
        bookings.book_slot(store_conn, world.UNSHARED, first, now=NOW)
    with pytest.raises(bookings.SlotBooked):
        bookings.withdraw_slot(store_conn, world.COACH_A, first, now=NOW)
    bookings.withdraw_slot(store_conn, world.COACH_A, second, now=NOW)
    with pytest.raises(NotFound):
        bookings.book_slot(store_conn, world.UNSHARED, second, now=NOW)
    [soon] = bookings.add_slots(
        store_conn, world.COACH_A, date(2026, 12, 3), time(10, 30), time(11), 30, now=NOW
    )
    with pytest.raises(bookings.TooLate):
        bookings.book_slot(store_conn, world.UNSHARED, soon, now=NOW)
    monkeypatch.setattr(config, "BOOKING_MAX_ACTIVE", 1)
    [later, _] = _open(store_conn, day=DAY + timedelta(days=1))
    with pytest.raises(bookings.TooManyBookings):
        bookings.book_slot(store_conn, world.SHARED, later, now=NOW)
    assert len(_rows(store_conn, "bookings")) == 1


def test_a_past_slot_is_neither_free_nor_withdrawn(store_conn, relationships):
    """After its start no slot is offered or removable; a booking on it stays, read as expired."""
    [held, free] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.SHARED, held, now=NOW)
    later = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    seen = bookings.calendar(store_conn, world.COACH_A, *MONTH, now=later)
    assert seen["slots"] == []
    assert [(b["id"], b["status"]) for b in seen["bookings"]] == [(booking, "expired")]
    for slot in (held, free):
        with pytest.raises(NotFound):
            bookings.withdraw_slot(store_conn, world.COACH_A, slot, now=later)
    assert all(row["withdrawn_at"] is None for row in _rows(store_conn, "booking_slots"))


def test_a_declined_or_cancelled_booking_frees_the_slot(store_conn, relationships):
    """After a decline or a cancel the slot is free again and another gymer may book it."""
    [slot, _] = _open(store_conn)
    first = bookings.book_slot(store_conn, world.SHARED, slot, now=NOW)
    bookings.decline_booking(store_conn, world.COACH_A, first, now=NOW)
    second = bookings.book_slot(store_conn, world.UNSHARED, slot, now=NOW)
    bookings.cancel_booking(store_conn, world.UNSHARED, second, now=NOW)
    assert slot in [s["id"] for s in _calendar(store_conn, world.SHARED)["slots"]]
    statuses = {b["id"]: b["status"] for b in _calendar(store_conn, world.COACH_A)["bookings"]}
    assert statuses == {first: "declined", second: "cancelled"}


def test_confirm_decline_and_cancel_follow_the_rules(store_conn, relationships):
    """Only the coach decides a pending booking; either side cancels, once, before the start."""
    [slot, _] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.SHARED, slot, now=NOW)
    for actor in (world.SHARED, world.COACH_B, world.UNSHARED, world.MISSING):
        with pytest.raises(NotFound):
            bookings.confirm_booking(store_conn, actor, booking, now=NOW)
    with pytest.raises(NotFound):
        bookings.cancel_booking(store_conn, world.OTHERS, booking, now=NOW)
    bookings.confirm_booking(store_conn, world.COACH_A, booking, now=NOW)
    with pytest.raises(bookings.BookingClosed):
        bookings.decline_booking(store_conn, world.COACH_A, booking, now=NOW)
    after_start = datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    with pytest.raises(bookings.BookingClosed):
        bookings.cancel_booking(store_conn, world.SHARED, booking, now=after_start)
    bookings.cancel_booking(store_conn, world.COACH_A, booking, now=NOW)
    with pytest.raises(bookings.BookingClosed):
        bookings.cancel_booking(store_conn, world.SHARED, booking, now=NOW)
    assert [row["kind"] for row in _rows(store_conn, "booking_events")] == [
        "confirmed",
        "cancelled",
    ]
    with pytest.raises(NotFound):
        bookings.cancel_booking(store_conn, world.SHARED, "1", now=NOW)


@pytest.mark.parametrize(
    ("kinds", "ended", "now", "status"),
    [
        ([], None, NOW, "pending"),
        ([], None, datetime(2026, 12, 7, 8, 0, tzinfo=UTC), "expired"),
        (["confirmed"], None, datetime(2026, 12, 8, tzinfo=UTC), "confirmed"),
        (["confirmed", "cancelled"], None, NOW, "cancelled"),
        (["declined"], None, NOW, "declined"),
        (["confirmed"], "2026-12-05T10:00:00+00:00", NOW, "ended"),
        (["confirmed"], "2026-12-09T10:00:00+00:00", NOW, "confirmed"),
    ],
)
def test_the_status_is_worked_out(kinds, ended, now, status):
    """Events win, then a relationship ended before the time, then confirmed, expired or pending."""
    assert bookings.status_of(kinds, "2026-12-07T08:00:00+00:00", ended, now) == status


def test_an_ended_relationship_closes_its_future_bookings(store_conn, relationships):
    """The end reads `ended` for both sides, frees the slot and allows no more actions."""
    # end_relationship() stamps the end with the real clock, so this test's times follow it too:
    # the booking stays in the future of the end on any date the suite runs (T11.41).
    current = datetime.now(UTC)
    day = booking_calendar.berlin_today(current) + timedelta(days=7)
    [slot, _] = bookings.add_slots(
        store_conn, world.COACH_A, day, time(9), time(10), 30, now=current
    )
    booking = bookings.book_slot(store_conn, world.SHARED, slot, now=current)
    users.end_relationship(store_conn, world.SHARED, relationships[world.SHARED])
    window = (current, current + timedelta(days=14))

    def calendar(user):
        """Return the user's calendar of the next two weeks at the real clock's time."""
        return bookings.calendar(store_conn, user, *window, now=current)

    [seen] = calendar(world.SHARED)["bookings"]
    assert (seen["status"], seen["can_cancel"], seen["other_name"]) == ("ended", False, "Coach A")
    assert calendar(world.SHARED)["slots"] == []
    coach = calendar(world.COACH_A)
    assert [s["booking_id"] for s in coach["slots"]] == [None, None]
    with pytest.raises(bookings.BookingClosed):
        bookings.cancel_booking(store_conn, world.COACH_A, booking, now=current)


def test_who_sees_what(store_conn, relationships):
    """The coach sees the client's name; another gymer sees neither the held slot nor its holder."""
    [held, free] = _open(store_conn)
    _open(store_conn, coach=world.COACH_B)
    booking = bookings.book_slot(store_conn, world.SHARED, held, now=NOW)
    coach = _calendar(store_conn, world.COACH_A)
    assert [(s["id"], s["booking_id"]) for s in coach["slots"]] == [(held, booking), (free, None)]
    [seen] = coach["bookings"]
    allowed = (seen["can_decide"], seen["can_cancel"])
    assert (seen["other_name"], allowed) == (world.SHARED, (True, True))
    other = _calendar(store_conn, world.UNSHARED)
    assert [s["id"] for s in other["slots"]] == [free]
    assert other["bookings"] == []
    assert world.SHARED not in json.dumps(other)
    # Coach B's client sees only coach B's slots; a former client none.
    assert held not in [s["id"] for s in _calendar(store_conn, world.OTHERS)["slots"]]
    ended = _calendar(store_conn, world.ENDED)
    assert (ended["slots"], ended["has_coach"]) == ([], False)
    for stranger in (world.MISSING, "", None):
        with pytest.raises(NotFound):
            _calendar(store_conn, stranger)


def test_reads_write_no_audit_row(store_conn, relationships):
    """Both sides are parties to a booking: no read, booking or decision is audited."""
    [slot, _] = _open(store_conn)
    before = _rows(store_conn, "audit_log")
    booking = bookings.book_slot(store_conn, world.SHARED, slot, now=NOW)
    bookings.confirm_booking(store_conn, world.COACH_A, booking, now=NOW)
    _calendar(store_conn, world.COACH_A)
    _calendar(store_conn, world.SHARED)
    assert _rows(store_conn, "audit_log") == before


def test_exports_hold_the_bookings_and_deletion_takes_them(store_conn, relationships):
    """Both exports hold the booking and its events, the coach's its slots; a delete takes them."""
    [slot, _] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.SHARED, slot, now=NOW)
    bookings.confirm_booking(store_conn, world.COACH_A, booking, now=NOW)
    coach = json.loads(my_data.export_user_data(store_conn, world.COACH_A))
    gymer = json.loads(my_data.export_user_data(store_conn, world.SHARED))
    assert len(coach["booking_slots"]) == 2 and gymer["booking_slots"] == []
    for document in (coach, gymer):
        assert [b["id"] for b in document["bookings"]] == [booking]
        # The time booked is in both exports, though only the coach's holds the slot itself.
        [held] = document["bookings"]
        assert (held["starts_at"], held["minutes"]) == ("2026-12-07T08:00:00+00:00", 30)
        assert [e["kind"] for e in document["booking_events"]] == ["confirmed"]
    other = json.loads(my_data.export_user_data(store_conn, world.UNSHARED))
    assert other["bookings"] == [] and other["booking_events"] == []
    my_data.delete_user_data(store_conn, world.SHARED, world.no_threads)
    assert _rows(store_conn, "bookings") == [] and _rows(store_conn, "booking_events") == []
    assert len(_rows(store_conn, "booking_slots")) == 2
    my_data.delete_user_data(store_conn, world.COACH_A, world.no_threads)
    assert _rows(store_conn, "booking_slots") == []


def test_a_coachs_delete_takes_their_clients_bookings(store_conn, relationships):
    """A coach's delete takes every booking of their slots, and its events."""
    [slot, _] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.SHARED, slot, now=NOW)
    bookings.cancel_booking(store_conn, world.SHARED, booking, now=NOW)
    my_data.delete_user_data(store_conn, world.COACH_A, world.no_threads)
    for table in ("booking_slots", "bookings", "booking_events"):
        assert _rows(store_conn, table) == []


def test_notifications_tell_the_other_side(store_conn, relationships):
    """The coach is told of the booking and the client's cancel; the client of the coach's acts."""
    [first, second] = _open(store_conn)
    booking = bookings.book_slot(store_conn, world.SHARED, first, now=NOW)
    bookings.confirm_booking(store_conn, world.COACH_A, booking, now=NOW)
    other = bookings.book_slot(store_conn, world.SHARED, second, now=NOW)
    bookings.cancel_booking(store_conn, world.SHARED, other, now=NOW)

    def booking_kinds(user):
        """Return the user's booking notifications as (kind, other side, slot start)."""
        return sorted(
            (n.kind, n.other_name, n.slot_at)
            for n in notifications.list_notifications(store_conn, user)
            if n.kind.startswith("booking_")
        )

    assert booking_kinds(world.COACH_A) == [
        ("booking_cancelled", world.SHARED, "2026-12-07T08:30:00+00:00"),
        ("booking_requested", world.SHARED, "2026-12-07T08:00:00+00:00"),
        ("booking_requested", world.SHARED, "2026-12-07T08:30:00+00:00"),
    ]
    assert booking_kinds(world.SHARED) == [
        ("booking_confirmed", "Coach A", "2026-12-07T08:00:00+00:00")
    ]
    assert booking_kinds(world.UNSHARED) == []
