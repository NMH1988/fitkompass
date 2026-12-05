"""The booking calendar's month grid and day list, pure Python (T11.39, src/booking_calendar.py)."""

from datetime import UTC, date, datetime

import pytest

from src import booking_calendar as cal


def test_the_grid_is_six_monday_first_weeks_holding_the_month():
    """December 2026 starts on a Tuesday: the grid starts on Monday 30 November."""
    weeks = cal.grid_days(2026, 12)
    assert len(weeks) == 6 and all(len(week) == 7 for week in weeks)
    assert weeks[0][0] == date(2026, 11, 30)
    assert all(day.weekday() == 0 for day in (week[0] for week in weeks))
    days = [day for week in weeks for day in week]
    assert date(2026, 12, 1) in days and date(2026, 12, 31) in days


def test_the_window_runs_from_berlin_midnight_to_berlin_midnight():
    """In winter Berlin is UTC+1, so the window starts and ends at 23:00 UTC."""
    start, end = cal.window(2026, 12)
    assert start == datetime(2026, 11, 29, 23, 0, tzinfo=UTC)
    assert end == datetime(2027, 1, 10, 23, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("year", "month", "delta", "expected"),
    [(2026, 12, 1, (2027, 1)), (2026, 1, -1, (2025, 12)), (2026, 6, 0, (2026, 6))],
)
def test_months_step_across_years(year, month, delta, expected):
    """A step past December or before January changes the year."""
    assert cal.shift_month(year, month, delta) == expected


FOUND = {
    "slots": [
        {"id": 1, "starts_at": "2026-12-07T08:00:00+00:00", "minutes": 30, "booking_id": 9},
        {"id": 2, "starts_at": "2026-12-07T08:30:00+00:00", "minutes": 30, "booking_id": None},
        {"id": 3, "starts_at": "2026-12-08T23:30:00+00:00", "minutes": 60, "booking_id": None},
    ],
    "bookings": [
        {"id": 9, "starts_at": "2026-12-07T08:00:00+00:00", "minutes": 30, "status": "pending"},
        {"id": 8, "starts_at": "2026-12-07T10:00:00+00:00", "minutes": 30, "status": "declined"},
    ],
}


def test_each_day_gets_its_dots_in_a_fixed_order():
    """A held slot shows as its booking; a declined booking has no dot; days are Berlin days."""
    assert cal.day_marks(FOUND) == {
        date(2026, 12, 7): ["pending", "free"],
        # 23:30 UTC on the 8th is 00:30 on the 9th in Berlin.
        date(2026, 12, 9): ["free"],
    }


def test_a_day_s_items_are_in_time_order_with_berlin_times():
    """The booking at 09:00, the free slot at 09:30, the declined booking at 11:00 (Berlin)."""
    items = cal.day_items(FOUND, date(2026, 12, 7))
    assert [(item["type"], item["id"]) for item in items] == [
        ("booking", 9),
        ("slot", 2),
        ("booking", 8),
    ]
    assert [item["start"].strftime("%H:%M") for item in items] == ["09:00", "09:30", "11:00"]
    assert items[0]["end"].strftime("%H:%M") == "09:30"


def test_the_grid_marks_today_the_pick_and_the_month():
    """Each cell says its date, day, month, today, picked and dots."""
    weeks = cal.grid(2026, 12, date(2026, 12, 5), date(2026, 12, 7), cal.day_marks(FOUND))
    cells = {cell["date"]: cell for week in weeks for cell in week}
    assert cells["2026-11-30"]["in_month"] is False
    assert cells["2026-12-05"]["today"] is True
    assert cells["2026-12-07"] == {
        "date": "2026-12-07",
        "day": 7,
        "in_month": True,
        "today": False,
        "picked": True,
        "marks": ["pending", "free"],
    }
