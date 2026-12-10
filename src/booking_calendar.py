"""The booking calendar's month grid and day list, worked out from the store's calendar (T11.39).

Pure functions with no Streamlit, so they are unit-tested alone: the six Monday-first weeks a
month is drawn in, the UTC window those weeks cover in Berlin time, each day's dots (a pending
booking, a confirmed one, a free slot) and a day's items in time order. The page
(`views/calendar.py`) hands the grid to its browser component and draws the day's list itself.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from src import config

BERLIN = ZoneInfo(config.TIME_ZONE)
# The dots a day can show, in the order they are drawn.
MARKS = ("pending", "confirmed", "free")
WEEKS = 6


def berlin_today(now: datetime | None = None) -> date:
    """Return today's date in Berlin."""
    return (now or datetime.now(UTC)).astimezone(BERLIN).date()


def default_span(day: date, now: datetime | None = None) -> tuple[date, time, time]:
    """Return the free-times form's day, start and end: the usual span, or one still ahead today."""
    first, last = (time(hour) for hour in config.BOOKING_DEFAULT_HOURS)
    local = (now or datetime.now(UTC)).astimezone(BERLIN)
    if day != local.date() or local.time() < first:
        return day, first, last
    # The usual start has passed: from the next full hour, so the store does not refuse the whole
    # span for its past part. The form's times step by 15 minutes, so a day's span ends by 23:45.
    start = local.hour + 1
    length = last.hour - first.hour
    if start + max(config.BOOKING_SLOT_MINUTES) / 60 > 23.75:
        return day + timedelta(days=1), first, last  # too late for a time today: tomorrow
    end = time(start + length) if start + length <= 23 else time(23, 45)
    return day, time(start), end


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    """Return the month `delta` months after (or before) the given one."""
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def grid_days(year: int, month: int) -> list[list[date]]:
    """Return six Monday-first weeks that hold the month, with the days around it."""
    first = date(year, month, 1)
    start = first - timedelta(days=first.weekday())
    return [[start + timedelta(days=7 * week + day) for day in range(7)] for week in range(WEEKS)]


def window(year: int, month: int) -> tuple[datetime, datetime]:
    """Return the UTC moments from the grid's first Berlin midnight to the one after its end."""
    weeks = grid_days(year, month)
    first = datetime.combine(weeks[0][0], time(), tzinfo=BERLIN)
    after = datetime.combine(weeks[-1][-1] + timedelta(days=1), time(), tzinfo=BERLIN)
    return first.astimezone(UTC), after.astimezone(UTC)


def local_start(stamp: str) -> datetime:
    """Return a stored UTC time in Berlin."""
    return datetime.fromisoformat(stamp).astimezone(BERLIN)


def _free_slots(found: dict) -> list[dict]:
    """Return the slots no active booking holds (a coach's held slots show as their booking)."""
    return [slot for slot in found["slots"] if slot.get("booking_id") is None]


def day_marks(found: dict) -> dict[date, list[str]]:
    """Return each day's dots, in MARKS' order: an active booking's status and a free slot."""
    kinds: dict[date, set[str]] = {}
    for booking in found["bookings"]:
        if booking["status"] in ("pending", "confirmed"):
            kinds.setdefault(local_start(booking["starts_at"]).date(), set()).add(booking["status"])
    for slot in _free_slots(found):
        kinds.setdefault(local_start(slot["starts_at"]).date(), set()).add("free")
    return {
        day: [mark for mark in MARKS if mark in found_kinds] for day, found_kinds in kinds.items()
    }


def day_items(found: dict, day: date) -> list[dict]:
    """Return a Berlin day's bookings and free slots in time order, each with its local times."""
    items = [{"type": "booking", **booking} for booking in found["bookings"]] + [
        {"type": "slot", **slot} for slot in _free_slots(found)
    ]
    on_day = []
    for item in items:
        start = local_start(item["starts_at"])
        if start.date() == day:
            end = start + timedelta(minutes=item["minutes"])
            on_day.append({**item, "start": start, "end": end})
    # A slot before a booking at the same time, which cannot happen for one coach but keeps the
    # order fixed whatever the store returns.
    return sorted(on_day, key=lambda item: (item["start"], item["type"] == "booking", item["id"]))


def grid(year: int, month: int, today: date, picked: date, marks: dict[date, list[str]]) -> list:
    """Return the month's weeks as the component draws them: each day's facts and its dots."""
    return [
        [
            {
                "date": day.isoformat(),
                "day": day.day,
                "in_month": day.month == month,
                "today": day == today,
                "picked": day == picked,
                "marks": marks.get(day, []),
            }
            for day in week
        ]
        for week in grid_days(year, month)
    ]
