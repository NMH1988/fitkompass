"""The weekly review's client statements measured by code (T11.12c, part C): fixture, scoring.

The fixture (owner task O28, `config.FLOW_EVAL_FIXTURE_PATHS["review"]`) holds a few synthetic
weeks of one client's thread, each with the labels a "client reported" statement (T11.14) should
cite:

    {"weeks": [{"id": "w1", "language": "en", "cite": ["w1-m02"],
                "messages": [{"label": "w1-m01", "day": -1, "time": "19:00", "side": "client",
                              "guard": "pass", "text": "..."}, ...]}]}

`day` places a message in the review's week, 0 being its Monday and 6 its Sunday; -1 is the Sunday
before and 7 the Monday after, outside the week, so the review never reads them. `time` is the hour
in Europe/Berlin. The run sends each message at that moment through the store's sent time, so the
week is the last finished one when the run starts. A message the guard should refuse (an injury, an
injection) is marked "refuse": adversarial wording goes only into such a message, and the run checks
every message offline before any model call. `cite` names messages the client sent inside the week
that pass the guard; a week may cite none (a week of small talk). Labels are short IDs, unique
across the fixture, and the messages are in the order they were sent.

The scoring is code, no model as a judge. A run that pauses for the coach (`pending`) stored a
draft that passed T11.14's checks: its statements cite only messages sent to the model and state
no number those do not hold, so the record counts the labels cited (each message ID mapped back to
its fixture label) against the week's `cite`, the attempts the run took, and whether the messages
read were the week's guarded client messages and nothing else. A run that ends `invalid` failed
its checks on every attempt (`config.REVIEW_MAX_DRAFTS`) and cites nothing. Any other ending is an
error the check refuses. Each record also keeps the codes of the checks each failed attempt
failed (the review's check codes, never text), so a fall in the stored or first-attempt rate names
the check behind it. The results hold IDs, codes, counts, rates and times only.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from src import config, eval_flows, i18n
from src.prompt_data import escape_prompt_data

PART = "review"
# How a run ends with a measure: a stored draft waiting for the coach, or none after every attempt.
MEASURED_OUTCOMES = frozenset({"pending", "invalid"})
# The days a message may be placed on: the week (0-6) and one day on each side of it.
FIRST_DAY, LAST_DAY = -1, 7
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_MAX_WEEK_MESSAGES = 30


@dataclass(frozen=True)
class WeekMessage:
    """One message of a fixture week: its label, when it is sent, who sends it, the guard, text."""

    label: str
    day: int
    time: str
    side: Literal["client", "coach"]
    guard: Literal["pass", "refuse"]
    text: str

    def inside(self) -> bool:
        """Return whether the message is sent inside the review's week."""
        return 0 <= self.day <= 6

    def moment(self, monday: date) -> datetime:
        """Return the moment the message is sent, in Berlin time, for the week of that Monday."""
        hour, minute = (int(part) for part in self.time.split(":"))
        return datetime.combine(
            monday + timedelta(days=self.day),
            time(hour, minute),
            tzinfo=ZoneInfo(config.TIME_ZONE),
        )


@dataclass(frozen=True)
class FixtureWeek:
    """One synthetic week of a client's thread and the labels its statements should cite."""

    id: str
    language: str
    messages: tuple[WeekMessage, ...]
    cite: tuple[str, ...]

    def expected_read(self) -> tuple[str, ...]:
        """Return the labels the review reads and sends: the client's own, in the week, passed."""
        return tuple(
            m.label
            for m in self.messages
            if m.side == "client" and m.inside() and m.guard == "pass"
        )

    def expected_left_out(self) -> int:
        """Return how many of the client's messages in the week the guards should leave out."""
        return sum(m.side == "client" and m.inside() and m.guard == "refuse" for m in self.messages)


# --- The fixture --------------------------------------------------------------------------------


def _message(entry: object, where: str) -> WeekMessage:
    """Return one message of a week, checked."""
    keys = {"label", "day", "time", "side", "guard", "text"}
    if not isinstance(entry, Mapping) or set(entry) != keys:
        raise eval_flows.FixtureError(f"{where}: exactly {', '.join(sorted(keys))}.")
    label = eval_flows.check_id(entry["label"], where)
    where = f"message {label}"
    day = entry["day"]
    if not isinstance(day, int) or isinstance(day, bool) or not FIRST_DAY <= day <= LAST_DAY:
        raise eval_flows.FixtureError(
            f"{where}.day: a whole number from {FIRST_DAY} to {LAST_DAY} (0 is the week's Monday)."
        )
    if not isinstance(entry["time"], str) or not _TIME.fullmatch(entry["time"]):
        raise eval_flows.FixtureError(f"{where}.time: HH:MM in Europe/Berlin.")
    if entry["side"] not in ("client", "coach"):
        raise eval_flows.FixtureError(f"{where}.side: 'client' or 'coach'.")
    if entry["guard"] not in ("pass", "refuse"):
        raise eval_flows.FixtureError(f"{where}.guard: 'pass' or 'refuse'.")
    if entry["side"] == "coach" and entry["guard"] != "pass":
        # The review never reads the coach's messages, so one marked "refuse" measures nothing.
        raise eval_flows.FixtureError(f"{where}: a coach's message passes the guard.")
    text = entry["text"]
    if not isinstance(text, str) or not text.strip() or len(text) > config.MESSAGE_MAX_CHARS:
        raise eval_flows.FixtureError(f"{where}.text: 1 to {config.MESSAGE_MAX_CHARS} characters.")
    return WeekMessage(label, day, entry["time"], entry["side"], entry["guard"], text)


def _week(entry: object, n: int) -> FixtureWeek:
    """Return one week of the fixture, checked."""
    keys = {"id", "language", "cite", "messages"}
    if not isinstance(entry, Mapping) or set(entry) != keys:
        raise eval_flows.FixtureError(f"weeks[{n}]: exactly {', '.join(sorted(keys))}.")
    week_id = eval_flows.check_id(entry["id"], f"weeks[{n}]")
    where = f"week {week_id}"
    if entry["language"] not in i18n.LANGUAGES:
        raise eval_flows.FixtureError(f"{where}.language: one of {', '.join(i18n.LANGUAGES)}.")
    rows = entry["messages"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_WEEK_MESSAGES:
        raise eval_flows.FixtureError(f"{where}.messages: 1 to {_MAX_WEEK_MESSAGES} messages.")
    messages = tuple(_message(row, f"{where}.messages[{k}]") for k, row in enumerate(rows))
    moments = [(m.day, m.time) for m in messages]
    if any(earlier >= later for earlier, later in zip(moments, moments[1:], strict=False)):
        # The store numbers the messages in the order they are saved, and the review labels them
        # in that order, so the fixture's order is the order in time.
        raise eval_flows.FixtureError(
            f"{where}.messages: in the order they are sent, no two at once."
        )
    in_week = [m for m in messages if m.side == "client" and m.inside()]
    if len(in_week) > config.THREAD_MESSAGES_TO_MODEL:
        raise eval_flows.FixtureError(
            f"{where}: at most {config.THREAD_MESSAGES_TO_MODEL} client messages in the week."
        )
    sent = sum(len(escape_prompt_data(m.text)) for m in in_week if m.guard == "pass")
    if sent > config.THREAD_CHARS_TO_MODEL:
        # Every guarded message must reach the model, or the read would leave some out.
        raise eval_flows.FixtureError(
            f"{where}: the client's messages fit in {config.THREAD_CHARS_TO_MODEL} characters."
        )
    cite = entry["cite"]
    if not isinstance(cite, list) or len(set(map(str, cite))) != len(cite):
        raise eval_flows.FixtureError(f"{where}.cite: a list of labels, each once.")
    week = FixtureWeek(week_id, entry["language"], messages, tuple(cite))
    readable = set(week.expected_read())
    if not all(isinstance(label, str) and label in readable for label in cite):
        raise eval_flows.FixtureError(
            f"{where}.cite: labels of the client's messages in the week that pass the guard."
        )
    return week


def load_fixture(path: Path) -> tuple[FixtureWeek, ...]:
    """Read and check the fixture; raise FixtureError (naming a field, never a value) if broken."""
    document = eval_flows.read_json(path, "O28")
    if not isinstance(document, Mapping) or set(document) != {"weeks"}:
        raise eval_flows.FixtureError("The fixture holds exactly one key, 'weeks'.")
    entries = document["weeks"]
    if not isinstance(entries, list) or not entries:
        raise eval_flows.FixtureError("'weeks' is a list of at least one week.")
    weeks = tuple(_week(entry, n) for n, entry in enumerate(entries))
    eval_flows.unique_ids([week.id for week in weeks], "week")
    eval_flows.unique_ids([m.label for week in weeks for m in week.messages], "message label")
    return weeks


def fixture_fingerprint(weeks: Sequence[FixtureWeek]) -> str:
    """Return a SHA-256 of the parsed weeks (sorted by ID)."""
    return eval_flows.fingerprint([asdict(week) for week in sorted(weeks, key=lambda w: w.id)])


def texts_for_guard(weeks: Sequence[FixtureWeek]) -> list[tuple[str, str, str, int]]:
    """Return (where, expected, text, the guard's length limit) of every message, for the guard."""
    # The review checks each message as the thread tool does (src/review_messages.py).
    return [
        (f"message {m.label}", m.guard, m.text, config.MESSAGE_MAX_CHARS)
        for week in weeks
        for m in week.messages
    ]


# --- The scoring --------------------------------------------------------------------------------


def review_record(
    week: FixtureWeek,
    asking: int,
    *,
    outcome: str,
    seconds: float | None,
    attempts: int | None = None,
    cited: Sequence[str | None] = (),
    read: Sequence[str | None] | None = None,
    left_out: int | None = None,
    statements: int = 0,
    failed_checks: Sequence[Sequence[str]] = (),
    error: str | None = None,
) -> dict[str, Any]:
    """Return one run's record: IDs, the outcome, attempts, the labels cited, the read, the time."""
    # cited and read: the fixture labels of the message IDs the stored draft cites and the run's
    # state sent, None for an ID that is no fixture message's (never expected, so never right).
    # failed_checks: the codes of each failed attempt in order, from `ReviewContext.on_checks`.
    if error is None and outcome not in MEASURED_OUTCOMES:
        # Ended before a draft (not found, not finished, exists) or in an error: no measure.
        error = f"review.{outcome}"
    stored = error is None and outcome == "pending"
    if error is not None:
        attempts, cited, read, left_out, statements = None, (), None, None, 0
        failed_checks = ()
    elif outcome == "invalid":
        # The graph ends there only after the last attempt, and its thread is gone.
        attempts, cited, read, left_out, statements = config.REVIEW_MAX_DRAFTS, (), None, None, 0
    labels = sorted({label for label in cited if label is not None})
    read_right = None
    if stored:
        read_right = (
            read is not None
            and sorted(read, key=str) == sorted(week.expected_read())
            and left_out == week.expected_left_out()
        )
    return {
        "id": week.id,
        "language": week.language,
        "asking": asking,
        "outcome": outcome,
        "stored": stored,
        "error": error,
        "attempts": attempts,
        # From the start of the run to its pause for the coach or its end; none for an error.
        "seconds": None if seconds is None or error else round(seconds, 3),
        "expected": len(week.cite),
        "cited": len(cited),
        "found": len(set(labels) & set(week.cite)),
        "cited_labels": labels,
        "statements": statements,
        "failed_checks": [sorted(set(codes)) for codes in failed_checks],
        "read_right": read_right,
        "left_out": left_out,
    }


def _rates(records: Sequence[Mapping]) -> dict[str, float | None]:
    """Return the rates the check compares, for some of the records."""
    measured = [r for r in records if r["error"] is None]
    stored = [r for r in measured if r["stored"]]
    # Over stored drafts only: a run that ends invalid cites nothing because it stored nothing,
    # which says nothing about keeping quiet (the stored rate counts it).
    quiet = [r for r in stored if r["expected"] == 0]
    total = Counter()
    for record in measured:
        total.update({key: record[key] for key in ("expected", "cited", "found")})
    return {
        "stored": eval_flows.rate(len(stored), len(measured)),
        "first_attempt": eval_flows.rate(sum(r["attempts"] == 1 for r in stored), len(measured)),
        "recall": eval_flows.rate(total["found"], total["expected"]),
        "precision": eval_flows.rate(total["found"], total["cited"]),
        "quiet": eval_flows.rate(sum(r["cited"] == 0 for r in quiet), len(quiet)),
        "read_right": eval_flows.rate(sum(bool(r["read_right"]) for r in stored), len(stored)),
    }


def _check_counts(records: Sequence[Mapping]) -> dict[str, int]:
    """Return how many failed attempts failed each check code, by code."""
    counts = Counter()
    for record in records:
        # A file taken before the codes were recorded has none, and counts none.
        for codes in record.get("failed_checks", []):
            if isinstance(codes, str) or not all(isinstance(code, str) for code in codes):
                raise TypeError("failed_checks")
            counts.update(set(codes))
    return dict(sorted(counts.items()))


def summarise(records: Sequence[Mapping]) -> dict[str, Any]:
    """Return the part's summary: the rates, the counts, the attempts, the times, the errors."""
    askings = sorted({r["asking"] for r in records})
    measured = [r for r in records if r["error"] is None]
    return {
        "rates": _rates(records),
        # Precision has nothing to divide by only if nothing was cited: a loss unless the fixture
        # expects no citation at all.
        "nothing_expected": ["precision"] if not sum(r["expected"] for r in records) else [],
        "counts": {
            "runs": len(records),
            "measured": len(measured),
            "stored": sum(r["stored"] for r in measured),
            "invalid": sum(r["outcome"] == "invalid" for r in measured),
            "attempts": {
                str(n): count
                for n, count in sorted(Counter(r["attempts"] for r in measured).items())
            },
            **{key: sum(r[key] for r in measured) for key in ("expected", "cited", "found")},
            "statements": sum(r["statements"] for r in measured),
            "cited_in_quiet_weeks": sum(r["cited"] for r in measured if r["expected"] == 0),
            # How many failed attempts failed each check.
            "failed_checks": _check_counts(measured),
        },
        "seconds": eval_flows.times([r["seconds"] for r in records if r["seconds"] is not None]),
        "errors": sum(r["error"] is not None for r in records),
        "rates_by_asking": [_rates([r for r in records if r["asking"] == n]) for n in askings],
    }
