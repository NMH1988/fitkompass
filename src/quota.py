"""A signed-in or demo user's rate limit, counted in the store so a reload keeps it (T11.68).

`StoreRateLimiter` has the session limiter's interface (`guard.Limiter`): `try_acquire()` counts
one accepted request and returns None, or returns the guard's rejection. It allows
`config.RATE_LIMIT_PER_MINUTE` requests in each UTC minute (a fixed window, where the session's
limiter rolls one) and `config.RATE_LIMIT_PER_DAY` per `Europe/Berlin` day, through
`src/store/request_counts.py`. A store it cannot open or use refuses the request (it fails
closed), with one fixed message. A refusal logs its code only, never the user.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from src import account, config, guard, metrics
from src.store import request_counts
from src.store.access import NotFound
from src.store.values import StoreValueError

logger = logging.getLogger(__name__)

# Seconds in the fixed window the minute limit counts in.
_MINUTE = 60


def _now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


class StoreRateLimiter:
    """The store's per-user limit: a request count per UTC minute and per Berlin day."""

    def __init__(
        self,
        store_path: Path,
        user_id: str,
        per_minute: int | None = None,
        per_day: int | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        """Keep the store's file, the acting user, the limits (config's) and the clock."""
        self.store_path = store_path
        self.user_id = user_id
        self.per_minute = config.RATE_LIMIT_PER_MINUTE if per_minute is None else per_minute
        self.per_day = config.RATE_LIMIT_PER_DAY if per_day is None else per_day
        self._clock = clock

    def try_acquire(self) -> guard.GuardResult | None:
        """Count one request in the store and return None, or return the rejection."""
        now = self._clock()
        try:
            with account.open_store(self.store_path) as conn:
                refused = request_counts.try_acquire(
                    conn,
                    self.user_id,
                    now,
                    metrics.berlin_day(now),
                    self.per_minute,
                    self.per_day,
                )
        except account.StoreUnavailable, NotFound, StoreValueError:
            return _refuse(guard.Rejection.LIMIT_UNAVAILABLE)
        if refused == "day":
            return _refuse(guard.Rejection.RATE_DAY, limit=self.per_day)
        if refused == "minute":
            # The window ends at the next minute's start; never less than a second's wait.
            seconds = max(1, _MINUTE - now.astimezone(UTC).second)
            return _refuse(guard.Rejection.RATE_WINDOW, seconds=seconds)
        return None


def _refuse(reason: guard.Rejection, **params: int) -> guard.GuardResult:
    """Log a refusal by its code only and return the guard's rejection."""
    # No turn_id: every workflow shares the limiter, which knows no turn; a chat turn's own
    # guard_rejected line carries the turn_id with the same code.
    logger.info("limit_refused", extra={"kind": "rate", "code": reason.value})
    return guard.reject_rate(reason, **params)
