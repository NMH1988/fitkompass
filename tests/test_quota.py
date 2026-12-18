"""The store's rate limit per signed-in or demo user (T11.68): kept over a reload, fails closed."""

import io
import logging
from datetime import UTC, datetime, timedelta

import pytest

from src import config, guard, observability, quota
from tests import store_world as world

NOW = datetime(2026, 12, 17, 10, 15, 42, tzinfo=UTC)


@pytest.fixture
def relationships(store_conn):
    """Build the store's made-up world in the test's own store file."""
    return world.build(store_conn)


def _limiter(user=world.SHARED, now=NOW, **limits):
    """Return a store limiter on the test's store file with a fixed clock."""
    return quota.StoreRateLimiter(config.STORE_PATH, user, clock=lambda: now, **limits)


def test_a_reload_is_no_new_quota(relationships):
    """A new limiter for the same user (a new session) reads the count the first one left."""
    first = _limiter(per_minute=2, per_day=10)
    assert first.try_acquire() is None
    assert first.try_acquire() is None
    again = _limiter(per_minute=2, per_day=10)
    refused = again.try_acquire()
    assert refused is not None and refused.reason is guard.Rejection.RATE_WINDOW


def test_the_minute_s_refusal_counts_the_seconds_to_the_next_minute(relationships):
    """At 10:15:42 the next minute starts in 18 seconds; the message and its numbers say so."""
    limiter = _limiter(per_minute=1, per_day=10)
    limiter.try_acquire()
    refused = limiter.try_acquire()
    assert refused.params == {"seconds": 18}
    assert refused.message == guard.RATE_WINDOW_MESSAGE.format(seconds=18)
    assert refused.code == "guard.rate_window"


def test_the_day_s_refusal_names_the_day_s_limit(relationships):
    """With the day full, the refusal is the day's, with its limit and no seconds."""
    for minute in range(2):
        _limiter(now=NOW + timedelta(minutes=minute), per_minute=5, per_day=2).try_acquire()
    refused = _limiter(now=NOW + timedelta(minutes=3), per_minute=5, per_day=2).try_acquire()
    assert refused.reason is guard.Rejection.RATE_DAY
    assert refused.params == {"limit": 2}
    assert refused.code == "guard.rate_day"


def test_two_users_keep_their_own_count(relationships):
    """One user's full minute leaves another user free."""
    _limiter(per_minute=1).try_acquire()
    assert _limiter(per_minute=1).try_acquire() is not None
    assert _limiter(user=world.COACH_A, per_minute=1).try_acquire() is None


def test_a_store_that_cannot_count_refuses_the_request(relationships, tmp_path):
    """An unopenable file or a user with no account fails closed with one fixed message."""
    folder = tmp_path / "a-folder"
    folder.mkdir()
    for limiter in (
        quota.StoreRateLimiter(folder, world.SHARED, clock=lambda: NOW),
        _limiter(user=world.MISSING),
    ):
        refused = limiter.try_acquire()
        assert refused.reason is guard.Rejection.LIMIT_UNAVAILABLE
        assert refused.message == guard.LIMIT_UNAVAILABLE_MESSAGE


def test_the_default_limits_are_config_s(relationships):
    """With no limits passed, the minute's and the day's come from config."""
    limiter = _limiter()
    assert (limiter.per_minute, limiter.per_day) == (
        config.RATE_LIMIT_PER_MINUTE,
        config.RATE_LIMIT_PER_DAY,
    )


def test_a_refusal_logs_its_code_and_never_the_user(relationships):
    """The log line is limit_refused with the kind and the code; the user's ID is not in it."""
    stream = io.StringIO()
    observability.configure_logging(level=logging.INFO, stream=stream)
    _limiter(per_minute=1).try_acquire()
    _limiter(per_minute=1).try_acquire()
    lines = [line for line in stream.getvalue().splitlines() if "limit_refused" in line]
    assert len(lines) == 1
    assert '"kind": "rate"' in lines[0] and '"code": "rate_window"' in lines[0]
    assert world.SHARED not in stream.getvalue()
