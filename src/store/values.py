"""Checks and formats for the values the store writes (T9.6).

The tables check types, ranges and enums too (`schema.py`); these checks run first so a bad value
fails with a fixed message that names the field, never the value: a message can reach a traceback,
and a stored value must not appear in one (AC-33).
"""

import math
import re
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

from src import config

# SQLite's largest INTEGER; a larger Python int would raise OverflowError when bound.
SQLITE_INTEGER_MAX = 2**63 - 1


class StoreValueError(ValueError):
    """Raised when a value cannot be stored; the message names the field, never the value."""

    def __init__(self, field: str, problem: str) -> None:
        """Keep the field's name and a fixed description of the problem."""
        super().__init__(field, problem)
        self.field = field
        self.problem = problem

    def __str__(self) -> str:
        """Return e.g. "grams must be above zero"."""
        # Joined, not formatted: src/store/ builds no strings with f-strings, % or + (the SQL scan).
        return " ".join((self.field, self.problem))


def utc_text(moment: datetime | None = None) -> str:
    """Return a moment (now by default) as UTC ISO 8601 text ending in +00:00 (D21)."""
    moment = datetime.now(UTC) if moment is None else moment
    if moment.tzinfo is None:
        # A naive time could be any zone; storing it as UTC would shift it silently.
        raise StoreValueError("moment", "needs a time zone")
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def date_text(day: date, field: str) -> str:
    """Return a calendar day as ISO text (YYYY-MM-DD)."""
    if not isinstance(day, date) or isinstance(day, datetime):
        raise StoreValueError(field, "must be a date")
    return day.isoformat()


def is_utf8(value: str) -> bool:
    """Return True if the text encodes as UTF-8 (a lone surrogate, e.g. "\\ud800", does not)."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # its .object would hold the whole value
        return False
    return True


def user_id(value: object, field: str = "user_id") -> str:
    """Return a user ID if it is non-empty text within the length limit."""
    if not isinstance(value, str) or not 0 < len(value) <= config.STORE_ID_MAX_CHARS:
        raise StoreValueError(field, "is not a valid user ID")
    if not is_utf8(value):
        raise StoreValueError(field, "is not a valid user ID")
    return value


def text(value: object, field: str, max_chars: int | None = None) -> str:
    """Return text with something besides spaces in it, within the length limit."""
    limit = config.STORE_TEXT_MAX_CHARS if max_chars is None else max_chars
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise StoreValueError(field, "must be non-empty text within the length limit")
    if not is_utf8(value):
        raise StoreValueError(field, "must be text the store can encode")
    return value


def video_link(value: object, field: str = "video_url") -> str:
    """Return a coach's video link if it is an https video page on an allowed host."""
    # Printable ASCII only (a browser sends a pasted link percent-encoded): no space, tab, newline,
    # backslash or control character a browser would parse differently from urlsplit() or that
    # could split the redirect's Location header. The host must be exactly one of config's, with
    # no user name, password or port: "https://youtube.com@other.example" has another host. The
    # path and query must be one of that host's video pages, so the button opens the video it names
    # and never another page on the host (YouTube's own /redirect included).
    if not isinstance(value, str) or not 0 < len(value) <= config.VIDEO_LINK_MAX_CHARS:
        raise StoreValueError(field, "must be a link within the length limit")
    if not value.startswith("https://") or any(not "!" <= c <= "~" or c == "\\" for c in value):
        raise StoreValueError(field, "must be an https link")
    try:
        parts = urlsplit(value)
    except ValueError:
        raise StoreValueError(field, "must be an https link") from None
    if parts.scheme != "https" or parts.netloc not in config.VIDEO_LINK_HOSTS:
        raise StoreValueError(field, "must be on an allowed video host")
    # Joined, not concatenated: src/store/ builds no strings with f-strings, % or + (the SQL scan).
    page = "?".join((parts.path, parts.query)) if parts.query else parts.path
    if re.fullmatch(config.VIDEO_LINK_PAGES[parts.netloc], page) is None:
        raise StoreValueError(field, "must be a video page")
    return value


def _finite(value: int | float) -> bool:
    """Return True if the number is finite and fits in a float (SQLite's REAL)."""
    try:
        return math.isfinite(value)
    except OverflowError:  # an int too large for a float
        return False


def number(value: object, field: str, *, positive: bool = False) -> float:
    """Return a finite number that is not negative (or above zero when `positive`)."""
    # bool is an int in Python; True would be stored as 1.
    if isinstance(value, bool) or not isinstance(value, int | float) or not _finite(value):
        raise StoreValueError(field, "must be a finite number")
    if positive and value <= 0:
        raise StoreValueError(field, "must be above zero")
    if value < 0:
        raise StoreValueError(field, "must be zero or more")
    return float(value)


def whole_number(value: object, field: str, *, minimum: int = 0, maximum: int | None = None) -> int:
    """Return an integer from `minimum` to `maximum` (SQLite's largest when it is None)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise StoreValueError(field, "must be a whole number within its range")
    if value > (SQLITE_INTEGER_MAX if maximum is None else maximum):
        raise StoreValueError(field, "must be a whole number within its range")
    return value


def is_row_id(value: object) -> bool:
    """Return True for an integer that can be a row ID (1 to SQLite's largest INTEGER)."""
    return (
        isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= SQLITE_INTEGER_MAX
    )


def in_range(value: object, field: str, bounds: tuple[float, float]) -> float:
    """Return a finite number from bounds[0] to bounds[1], both included."""
    number_ = number(value, field)
    if not bounds[0] <= number_ <= bounds[1]:
        raise StoreValueError(field, "is outside its allowed range")
    return number_


def choice(value: object, field: str, allowed: tuple[str, ...]) -> str:
    """Return the value if it is one of the allowed texts."""
    if value not in allowed:
        raise StoreValueError(field, "is not one of the allowed values")
    return value


def prompt_version(value: object, field: str = "prompt_version") -> str:
    """Return the value if it is a prompt's version: hex characters of a SHA-256 (T10.4)."""
    # Never config.PROMPT_VERSION_UNKNOWN: that marks only the rows written before migration 7.
    if (
        not isinstance(value, str)
        or len(value) != config.PROMPT_VERSION_LENGTH
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise StoreValueError(field, "is not a prompt version")
    return value
