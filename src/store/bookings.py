"""The booking calendar (T11.39): a coach's open times, a gymer's bookings and their outcome.

A coach opens slots (a start in UTC and a length from `config.BOOKING_SLOT_MINUTES`), cut from a
span of a Berlin day; they never overlap the coach's own open slots, and the coach withdraws one
that holds no active booking. A gymer books a free slot of the coach they are connected with now;
the booking names that relationship. The coach confirms or declines a pending booking and either
side cancels a pending or confirmed one, each before the slot starts; each is an event of its own,
so no booking row changes. A booking's status is worked out from its events, the slot's time and
the relationship (`status_of()`), never stored: an active booking whose relationship ended before
its time reads `ended`, with no write. No row holds free text, so nothing here needs a guard.

The rule is the relationship, as for a thread (`messages.py`): a booking is read by its two sides
only, also after the relationship ended, and acted on by them only; a coach's free slots are the
coach's own data, read by the coach and the clients connected with them now, as recipes are
(`recipes.py`). A gymer never learns that another gymer holds a slot, or who: a slot held by
someone else is just not offered. Reads are not audited: both readers of a booking are parties to
it, and the free slots hold none of a gymer's data. Every other case (a stranger, a malformed ID,
another coach's client) is the same `NotFound`, and nothing is written. Nothing here reaches a
model, a log line or a trace, and an error names the field, never the value.
"""

import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from src import config
from src.store import values
from src.store.access import NotFound, role_of
from src.store.db import transaction

BERLIN = ZoneInfo(config.TIME_ZONE)
# The statuses a booking reads as; the first two still hold the slot.
ACTIVE = ("pending", "confirmed")
STATUSES = ("pending", "confirmed", "declined", "cancelled", "expired", "ended")


class SlotOverlap(ValueError):
    """Raised when a new slot overlaps one of the coach's own open slots."""

    def __init__(self) -> None:
        """Give the one fixed message (only the coach who opens the slots gets it)."""
        super().__init__("the slot overlaps an open slot")


class TooManySlots(ValueError):
    """Raised when the coach would hold more than `config.BOOKING_MAX_OPEN_SLOTS` open slots."""

    def __init__(self) -> None:
        """Give the one fixed message."""
        super().__init__("too many open slots")


class SlotBooked(ValueError):
    """Raised when the coach withdraws a slot that holds an active booking."""

    def __init__(self) -> None:
        """Give the one fixed message."""
        super().__init__("the slot holds a booking")


class SlotTaken(ValueError):
    """Raised when a gymer books a slot someone else holds (another tab, another gymer)."""

    def __init__(self) -> None:
        """Give the one fixed message; it never says who holds it."""
        super().__init__("the slot is no longer free")


class TooLate(ValueError):
    """Raised when a gymer books a slot starting within `config.BOOKING_MIN_NOTICE_MINUTES`."""

    def __init__(self) -> None:
        """Give the one fixed message."""
        super().__init__("the slot starts too soon")


class TooManyBookings(ValueError):
    """Raised when a gymer holds `config.BOOKING_MAX_ACTIVE` future active bookings already."""

    def __init__(self) -> None:
        """Give the one fixed message."""
        super().__init__("too many active bookings")


class BookingClosed(ValueError):
    """Raised when a side acts on a booking whose status no longer allows it (another tab)."""

    def __init__(self) -> None:
        """Give the one fixed message (only a side of the booking gets it)."""
        super().__init__("the booking can no longer be changed")


_INSERT_SLOT = """
INSERT INTO booking_slots (coach_id, starts_at, minutes, created_at) VALUES (?, ?, ?, ?)
"""
# The coach's open slots that start before a moment and end after another: those a new span could
# overlap. A slot is at most 60 minutes long, so the caller widens the lower bound by that much.
_OWN_OPEN_NEAR = """
SELECT starts_at, minutes FROM booking_slots
WHERE coach_id = ? AND withdrawn_at IS NULL AND starts_at >= ? AND starts_at < ?
"""
_COUNT_FUTURE_OPEN = """
SELECT count(*) FROM booking_slots WHERE coach_id = ? AND withdrawn_at IS NULL AND starts_at > ?
"""
_SLOT = "SELECT id, coach_id, starts_at, minutes, withdrawn_at FROM booking_slots WHERE id = ?"
_WITHDRAW = "UPDATE booking_slots SET withdrawn_at = ? WHERE id = ?"
# The bookings of a slot with no decline or cancel, each with its relationship's end; one whose
# relationship has not ended still holds the slot. The end is read as a value, in code, never as a
# filter here (only the open_shares view filters on a relationship's state).
_UNDECIDED_ON_SLOT = """
SELECT booking.id, relationship.ended_at FROM bookings AS booking
JOIN coach_clients AS relationship ON relationship.id = booking.relationship_id
WHERE booking.slot_id = ?
    AND NOT EXISTS (
        SELECT 1 FROM booking_events AS event
        WHERE event.booking_id = booking.id AND event.kind IN ('declined', 'cancelled')
    )
"""
_UNDECIDED_FUTURE_OF_CLIENT = """
SELECT relationship.ended_at FROM bookings AS booking
JOIN booking_slots AS slot ON slot.id = booking.slot_id
JOIN coach_clients AS relationship ON relationship.id = booking.relationship_id
WHERE booking.client_id = ? AND slot.starts_at > ?
    AND NOT EXISTS (
        SELECT 1 FROM booking_events AS event
        WHERE event.booking_id = booking.id AND event.kind IN ('declined', 'cancelled')
    )
"""
# The gymer's relationships, newest first, their end read as a value in code.
_CLIENT_RELATIONSHIPS = """
SELECT id, coach_id, ended_at FROM coach_clients WHERE client_id = ? ORDER BY id DESC
"""
_INSERT_BOOKING = """
INSERT INTO bookings (slot_id, relationship_id, coach_id, client_id, created_at)
VALUES (?, ?, ?, ?, ?)
"""
_BOOKING = """
SELECT booking.id, booking.slot_id, booking.coach_id, booking.client_id, booking.created_at,
    slot.starts_at, slot.minutes, relationship.ended_at
FROM bookings AS booking
JOIN booking_slots AS slot ON slot.id = booking.slot_id
JOIN coach_clients AS relationship ON relationship.id = booking.relationship_id
WHERE booking.id = ?
"""
_KINDS = "SELECT kind FROM booking_events WHERE booking_id = ? ORDER BY id"
_INSERT_EVENT = """
INSERT INTO booking_events (booking_id, actor_id, kind, created_at) VALUES (?, ?, ?, ?)
"""
# The calendar's reads, each for a window [start, end) of slot starts.
_OWN_SLOTS = """
SELECT id, starts_at, minutes FROM booking_slots
WHERE coach_id = ? AND withdrawn_at IS NULL AND starts_at >= ? AND starts_at < ?
ORDER BY starts_at, id
"""
_COACH_BOOKINGS = """
SELECT booking.id, booking.slot_id, booking.coach_id, booking.client_id, booking.created_at,
    slot.starts_at, slot.minutes, relationship.ended_at
FROM bookings AS booking
JOIN booking_slots AS slot ON slot.id = booking.slot_id
JOIN coach_clients AS relationship ON relationship.id = booking.relationship_id
WHERE booking.coach_id = ? AND slot.starts_at >= ? AND slot.starts_at < ?
ORDER BY slot.starts_at, booking.id
"""
_GYMER_BOOKINGS = """
SELECT booking.id, booking.slot_id, booking.coach_id, booking.client_id, booking.created_at,
    slot.starts_at, slot.minutes, relationship.ended_at
FROM bookings AS booking
JOIN booking_slots AS slot ON slot.id = booking.slot_id
JOIN coach_clients AS relationship ON relationship.id = booking.relationship_id
WHERE booking.client_id = ? AND slot.starts_at >= ? AND slot.starts_at < ?
ORDER BY slot.starts_at, booking.id
"""
# A coach's open slots far enough ahead to be booked; the caller leaves out the held ones.
_BOOKABLE_SLOTS = """
SELECT id, starts_at, minutes FROM booking_slots
WHERE coach_id = ? AND withdrawn_at IS NULL AND starts_at >= ? AND starts_at >= ? AND starts_at < ?
ORDER BY starts_at, id
"""
# The other side's name, only when a relationship (active or ended) joins the two users, as
# users.display_name_of() reads it; here inside the caller's transaction.
_RELATED_NAME = """
SELECT other.display_name FROM users AS other
WHERE other.id = ? AND EXISTS (
    SELECT 1 FROM coach_clients AS relationship
    WHERE (relationship.coach_id = ? AND relationship.client_id = other.id)
       OR (relationship.client_id = ? AND relationship.coach_id = other.id)
)
"""
# The notifications' reads (src/store/notifications.py, inside its transaction): a coach's
# bookings and the client's cancels; a gymer's events by the coach. IDs and times only.
_REQUESTED_OF_COACH = """
SELECT booking.id, booking.client_id AS other_id, booking.created_at, slot.starts_at
FROM bookings AS booking JOIN booking_slots AS slot ON slot.id = booking.slot_id
WHERE booking.coach_id = ? ORDER BY booking.id
"""
_EVENTS_BY_OTHER_SIDE = """
SELECT event.id, event.kind, event.actor_id AS other_id, event.created_at, slot.starts_at
FROM booking_events AS event
JOIN bookings AS booking ON booking.id = event.booking_id
JOIN booking_slots AS slot ON slot.id = booking.slot_id
WHERE (booking.coach_id = ? OR booking.client_id = ?) AND event.actor_id <> ?
ORDER BY event.id
"""


def _now(now: datetime | None) -> datetime:
    """Return the given moment in UTC, or the current one (tests pass their own)."""
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        raise values.StoreValueError("now", "needs a time zone")
    return now.astimezone(UTC)


def _moment(text: str) -> datetime:
    """Return a stored UTC time as a datetime."""
    return datetime.fromisoformat(text)


def _holding_booking(conn: sqlite3.Connection, slot_id: int) -> int | None:
    """Return the ID of the booking that holds the slot, or None (in the caller's transaction)."""
    for row in conn.execute(_UNDECIDED_ON_SLOT, (slot_id,)).fetchall():
        if row["ended_at"] is None:
            return row["id"]
    return None


def _current(conn: sqlite3.Connection, client_id: str) -> sqlite3.Row | None:
    """Return the gymer's active relationship (its ID and coach), or None."""
    for row in conn.execute(_CLIENT_RELATIONSHIPS, (client_id,)).fetchall():
        if row["ended_at"] is None:
            return row
    return None


def _local(day: date, clock: time, field: str) -> datetime:
    """Return a Berlin wall-clock time on a day as an aware datetime; refuse one the clock skips."""
    if not isinstance(clock, time) or clock.tzinfo is not None:
        raise values.StoreValueError(field, "must be a time of day")
    moment = datetime.combine(day, clock, tzinfo=BERLIN)
    # In the spring gap (02:00-03:00 on the last Sunday of March) the time does not exist: a round
    # trip through UTC gives another wall-clock time.
    if moment.astimezone(UTC).astimezone(BERLIN).replace(tzinfo=None) != moment.replace(
        tzinfo=None
    ):
        raise values.StoreValueError(field, "does not exist on that day")
    return moment


def _minutes(value: object) -> int:
    """Return a slot's length if it is one of `config.BOOKING_SLOT_MINUTES`."""
    if isinstance(value, bool) or value not in config.BOOKING_SLOT_MINUTES:
        raise values.StoreValueError("minutes", "must be one of the allowed lengths")
    return int(value)


def plan_slots(
    day: object, start: object, end: object, minutes: object, *, now: datetime | None = None
) -> list[tuple[datetime, int]]:
    """Return the UTC starts and length of the slots a Berlin day's span is cut into."""
    if not isinstance(day, date) or isinstance(day, datetime):
        raise values.StoreValueError("day", "must be a date")
    length = _minutes(minutes)
    first = _local(day, start, "start").astimezone(UTC)
    last = _local(day, end, "end").astimezone(UTC)
    step = timedelta(minutes=length)
    # Stepped in real time, so a span over the autumn change keeps every slot its full length.
    count = (last - first) // step if last > first else 0
    found = [(first + step * index, length) for index in range(count)]
    if not found:
        raise values.StoreValueError("end", "leaves no whole slot")
    current = _now(now)
    if found[0][0] <= current:
        raise values.StoreValueError("start", "must be in the future")
    if found[-1][0] > current + timedelta(days=config.BOOKING_HORIZON_DAYS):
        raise values.StoreValueError("day", "must be within the booking horizon")
    return found


def add_slots(
    conn: sqlite3.Connection,
    coach_id: object,
    day: object,
    start: object,
    end: object,
    minutes: object,
    *,
    now: datetime | None = None,
) -> list[int]:
    """Open the coach's slots cut from a Berlin day's span; return their IDs, oldest first."""
    current = _now(now)
    try:
        values.user_id(coach_id)
    except values.StoreValueError:
        raise NotFound from None
    longest = timedelta(minutes=max(config.BOOKING_SLOT_MINUTES))
    with transaction(conn):
        # The role first, so anyone but a coach gets NotFound whatever the span they send.
        if role_of(conn, coach_id) != "coach":
            raise NotFound
        planned = plan_slots(day, start, end, minutes, now=current)
        span_start = planned[0][0]
        span_end = planned[-1][0] + timedelta(minutes=planned[-1][1])
        near = conn.execute(
            _OWN_OPEN_NEAR,
            (coach_id, values.utc_text(span_start - longest), values.utc_text(span_end)),
        ).fetchall()
        for row in near:
            other_start = _moment(row["starts_at"])
            other_end = other_start + timedelta(minutes=row["minutes"])
            if other_start < span_end and span_start < other_end:
                raise SlotOverlap
        count = conn.execute(_COUNT_FUTURE_OPEN, (coach_id, values.utc_text(current))).fetchone()[0]
        if count + len(planned) > config.BOOKING_MAX_OPEN_SLOTS:
            raise TooManySlots
        created = values.utc_text(current)
        return [
            conn.execute(
                _INSERT_SLOT, (coach_id, values.utc_text(moment), length, created)
            ).lastrowid
            for moment, length in planned
        ]


def withdraw_slot(
    conn: sqlite3.Connection, coach_id: object, slot_id: object, *, now: datetime | None = None
) -> None:
    """Withdraw one of the coach's own future open slots that holds no active booking."""
    current = _now(now)
    if not values.is_row_id(slot_id):
        raise NotFound
    with transaction(conn):
        slot = conn.execute(_SLOT, (slot_id,)).fetchone()
        if slot is None or slot["coach_id"] != coach_id or slot["withdrawn_at"] is not None:
            raise NotFound
        # A past slot stays as it was: it is history, and the calendar no longer offers it.
        if _moment(slot["starts_at"]) <= current:
            raise NotFound
        if _holding_booking(conn, slot_id) is not None:
            raise SlotBooked
        conn.execute(_WITHDRAW, (values.utc_text(current), slot_id))


def book_slot(
    conn: sqlite3.Connection, gymer_id: object, slot_id: object, *, now: datetime | None = None
) -> int:
    """Book a free slot of the gymer's current coach; return the booking's ID."""
    current = _now(now)
    try:
        values.user_id(gymer_id)
    except values.StoreValueError:
        raise NotFound from None
    if not values.is_row_id(slot_id):
        raise NotFound
    with transaction(conn):
        if role_of(conn, gymer_id) != "gymer":
            raise NotFound
        relationship = _current(conn, gymer_id)
        slot = conn.execute(_SLOT, (slot_id,)).fetchone()
        if (
            relationship is None
            or slot is None
            or slot["withdrawn_at"] is not None
            or slot["coach_id"] != relationship["coach_id"]
        ):
            raise NotFound
        if _moment(slot["starts_at"]) < current + timedelta(
            minutes=config.BOOKING_MIN_NOTICE_MINUTES
        ):
            raise TooLate
        # The write lock (BEGIN IMMEDIATE) is held from the first statement, so a second booking
        # of the slot waits for this one's commit and then sees it here.
        if _holding_booking(conn, slot_id) is not None:
            raise SlotTaken
        undecided = conn.execute(
            _UNDECIDED_FUTURE_OF_CLIENT, (gymer_id, values.utc_text(current))
        ).fetchall()
        if sum(row["ended_at"] is None for row in undecided) >= config.BOOKING_MAX_ACTIVE:
            raise TooManyBookings
        row = (slot_id, relationship["id"], slot["coach_id"], gymer_id, values.utc_text(current))
        return conn.execute(_INSERT_BOOKING, row).lastrowid


def status_of(kinds: list[str], starts_at: str, ended_at: str | None, now: datetime) -> str:
    """Return a booking's status from its events, the slot's start and the relationship's end."""
    if "cancelled" in kinds:
        return "cancelled"
    if "declined" in kinds:
        return "declined"
    start = _moment(starts_at)
    if ended_at is not None and _moment(ended_at) <= start:
        return "ended"
    if "confirmed" in kinds:
        return "confirmed"
    return "expired" if start <= now else "pending"


def _act(
    conn: sqlite3.Connection, actor_id: object, booking_id: object, kind: str, now: datetime | None
) -> int:
    """Write the actor's confirm, decline or cancel of a booking; return the event's ID."""
    current = _now(now)
    if not values.is_row_id(booking_id):
        raise NotFound
    with transaction(conn):
        booking = conn.execute(_BOOKING, (booking_id,)).fetchone()
        sides = () if booking is None else (booking["coach_id"], booking["client_id"])
        if actor_id not in sides:
            raise NotFound
        if kind != "cancelled" and actor_id != booking["coach_id"]:
            raise NotFound  # only the coach confirms or declines
        kinds = [row["kind"] for row in conn.execute(_KINDS, (booking_id,))]
        status = status_of(kinds, booking["starts_at"], booking["ended_at"], current)
        allowed = ACTIVE if kind == "cancelled" else ("pending",)
        if status not in allowed or _moment(booking["starts_at"]) <= current:
            raise BookingClosed
        row = (booking_id, actor_id, kind, values.utc_text(current))
        return conn.execute(_INSERT_EVENT, row).lastrowid


def confirm_booking(
    conn: sqlite3.Connection, coach_id: object, booking_id: object, *, now: datetime | None = None
) -> int:
    """Confirm a pending booking of one of the coach's slots; return the event's ID."""
    return _act(conn, coach_id, booking_id, "confirmed", now)


def decline_booking(
    conn: sqlite3.Connection, coach_id: object, booking_id: object, *, now: datetime | None = None
) -> int:
    """Decline a pending booking of one of the coach's slots; return the event's ID."""
    return _act(conn, coach_id, booking_id, "declined", now)


def cancel_booking(
    conn: sqlite3.Connection, user_id: object, booking_id: object, *, now: datetime | None = None
) -> int:
    """Cancel a pending or confirmed booking the user is a side of; return the event's ID."""
    return _act(conn, user_id, booking_id, "cancelled", now)


def _name(conn: sqlite3.Connection, user_id: str, other_id: str) -> str | None:
    """Return the other side's display name, or None when no relationship joins them any more."""
    row = conn.execute(_RELATED_NAME, (other_id, user_id, user_id)).fetchone()
    return None if row is None else row["display_name"]


def _booking_view(
    conn: sqlite3.Connection, user_id: str, row: sqlite3.Row, current: datetime
) -> dict:
    """Return a booking as a side reads it: slot, status, the other side and what is allowed."""
    kinds = [event["kind"] for event in conn.execute(_KINDS, (row["id"],))]
    status = status_of(kinds, row["starts_at"], row["ended_at"], current)
    as_coach = row["coach_id"] == user_id
    future = _moment(row["starts_at"]) > current
    return {
        "id": row["id"],
        "slot_id": row["slot_id"],
        "starts_at": row["starts_at"],
        "minutes": row["minutes"],
        "created_at": row["created_at"],
        "status": status,
        "other_name": _name(conn, user_id, row["client_id"] if as_coach else row["coach_id"]),
        "can_decide": as_coach and future and status == "pending",
        "can_cancel": future and status in ACTIVE,
    }


def calendar(
    conn: sqlite3.Connection,
    user_id: object,
    start: datetime,
    end: datetime,
    *,
    now: datetime | None = None,
) -> dict:
    """Return the slots and bookings the user may see whose time starts in [start, end)."""
    # A coach: their own open slots (each with the active booking that holds it, if any) and the
    # bookings on their slots. A gymer: their current coach's free slots and their own bookings,
    # a former coach's too. Anyone else: NotFound.
    current = _now(now)
    first, last = values.utc_text(start), values.utc_text(end)
    try:
        values.user_id(user_id)
    except values.StoreValueError:
        raise NotFound from None
    with transaction(conn):
        role = role_of(conn, user_id)
        if role == "coach":
            bookings = [
                _booking_view(conn, user_id, row, current)
                for row in conn.execute(_COACH_BOOKINGS, (user_id, first, last)).fetchall()
            ]
            holding = {b["slot_id"]: b["id"] for b in bookings if b["status"] in ACTIVE}
            # A past slot nobody holds is no longer free: it is left out, so it offers no Remove.
            slots = [
                {**dict(row), "booking_id": holding.get(row["id"])}
                for row in conn.execute(_OWN_SLOTS, (user_id, first, last))
                if row["id"] in holding or _moment(row["starts_at"]) > current
            ]
            return {"role": role, "slots": slots, "bookings": bookings}
        if role != "gymer":
            raise NotFound
        bookings = [
            _booking_view(conn, user_id, row, current)
            for row in conn.execute(_GYMER_BOOKINGS, (user_id, first, last)).fetchall()
        ]
        relationship = _current(conn, user_id)
        slots = []
        if relationship is not None:
            soonest = values.utc_text(
                current + timedelta(minutes=config.BOOKING_MIN_NOTICE_MINUTES)
            )
            free = (relationship["coach_id"], first, soonest, last)
            slots = [
                {**dict(row), "booking_id": None}
                for row in conn.execute(_BOOKABLE_SLOTS, free).fetchall()
                if _holding_booking(conn, row["id"]) is None
            ]
        return {
            "role": role,
            "slots": slots,
            "bookings": bookings,
            "has_coach": relationship is not None,
            # The current coach's display name, for the free times.
            "coach_name": None
            if relationship is None
            else _name(conn, user_id, relationship["coach_id"]),
        }


def notification_events(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    """Return the booking events to tell the user of, inside the caller's transaction."""
    # A coach: each booking of their slots (`booking_requested`) and each event a client wrote; a
    # gymer: each event their coach wrote. Never the user's own actions. IDs and times only.
    found = []
    if role_of(conn, user_id) == "coach":
        for row in conn.execute(_REQUESTED_OF_COACH, (user_id,)):
            found.append({**dict(row), "kind": "requested"})
    for row in conn.execute(_EVENTS_BY_OTHER_SIDE, (user_id, user_id, user_id)):
        found.append(dict(row))
    return found
