"""The app's JSON log lines: one record per chat turn and a warning per failure (T8.2).

Records go to stderr only, one JSON object per line, and hold only fields from `ALLOWED_FIELDS`:
ids, counts, codes, statuses and durations. Never the question, a rewrite, the answer, chunk text,
profile values, tool arguments or the key (.claude/rules/security-privacy.md). Two rules keep that
true even if a caller slips: the formatter drops every `extra` field that is not on the list, and it
ignores the message's arguments and any exception, so an error's text or a traceback cannot reach a
line. The event is a fixed name too: a message that is not one of `EVENTS` (an f-string, an
exception object, a word) is written as `unnamed_event`. A field's value must be plain (text, a
number, a boolean, None or a flat list of them): an object such as an exception is never turned
into text, and the record becomes a `log_failed` line instead.
"""

import json
import logging
import threading
from datetime import UTC, datetime
from typing import IO

from src import config, tracing

# The app's logger: every module's `logging.getLogger(__name__)` under `src.` reports through it.
LOGGER_NAME = "src"

# The app's events; a message that is not one of them is written as UNNAMED_EVENT. Add a name here
# when a new kind of record is added (docs/ARCHITECTURE.md section 10).
LOG_FAILED_EVENT = "log_failed"
EVENTS = frozenset(
    {
        "turn",
        # T11.6a: a thread check that could not read the store (it fails closed).
        "thread_check_failed",
        # T11.16: a notes check that could not read the store (it fails closed too).
        "notes_check_failed",
        "turn_error",
        "llm_error",
        "guard_rejected",
        # The chat's answer read as a written program and was replaced (T10.5); its only field is
        # the fixed message's code, never the answer.
        "program_blocked",
        "tool_failed",
        # The store could not be opened or used (T9.5); its only field is the error's class name.
        "store_unavailable",
        # The store's write-ahead log was not emptied after a delete (T11.3): busy (another
        # connection was reading) or error; its only field is that status.
        "store_checkpoint",
        # A gymer's invitation code was refused (T9.12); its only field is the reason.
        "invite_refused",
        # The coach's long-term memory (T9.7): a preference proposed, refused (the reason's code
        # only) or answered on the card (the choice's outcome code only); never the text.
        "preference_proposed",
        "preference_refused",
        "preference_decided",
        # A weekly review run or decision (T9.16): its outcome code, the drafts tried, the chunks
        # retrieved and the codes of the failed checks; never a metric, a text or a name.
        "weekly_review",
        # The chat's food tool asked the USDA FoodData Central API (T9.9): the outcome's code and
        # the tool status only; never the food's name or the key.
        "food_api",
        # The chat's memory did not keep an answer that reads like an instruction (T10.1): the
        # turn's ID only; never the question, the answer or the pattern that matched.
        "memory_answer_dropped",
        # The chat socket (T11.4a): a socket accepted, refused or closed (its status and a fixed
        # reason code), a message stored or refused (its status), and an error inside the
        # socket's handler (its diagnostic); never the text, the token, the user, the thread or
        # the client's address.
        "chat_connection",
        "chat_message",
        "chat_error",
        # The video button's redirect (T11.11): its status (counted, not_counted, not_found) or,
        # for an error inside it, its diagnostic; never the recipe, the link or the client.
        "video_redirect",
        "video_redirect_error",
        # A run or a decision of the drafts from a gymer's messages (T11.5): its outcome code and
        # counts (messages read, refused by the guard, cards, dropped entries, entries logged);
        # never a message, a food, a value or a user.
        "draft_entries",
        # A run or a decision of the drafts from a photo or a voice note (T11.10): the kind
        # (photo or voice), its outcome code and counts (refused by the guard, cards, dropped
        # entries, entries logged); never the file, its description or transcript, a food, a
        # value or a user.
        "media_draft",
        # A run or a step of the dish suggestions for a meal of the coach's plan (T11.9): its
        # outcome code, the note's code (why no model was asked) and counts (recipes offered,
        # model calls, dishes kept and dropped, entries logged); never a dish, a food or a value.
        "dish_suggestions",
        # A run or a decision of a coach's reply draft (T11.6b): its outcome code, the failed
        # check's code and counts (messages read, left out by the guard); never a message, the
        # coach's note, the draft, a name or a user.
        "reply_draft",
        # A run or a decision of a coach's client-note draft (T11.16): its outcome code, a failed
        # check's code and counts (messages read, left out by the guard, notes kept and dropped,
        # notes saved); never a message, a note, a name or a user.
        "note_draft",
        # A run or a decision of a coach's suggested foods draft (T11.15): its outcome code and
        # counts (messages read, left out by the guard, foods kept and dropped); never a message,
        # a food, a target, a name or a user.
        "foods_draft",
        # The public demo's download of its published index (T11.56): its status (unpacked, or
        # why it was refused) and duration, or an error's diagnostic; never a URL or a path.
        "index_fetch",
        # A failed timed sweep of the public demo's stores (T11.56): its status and the error's
        # diagnostic only; never a session ID or a path.
        "public_demo_sweep",
        # An error a page's code did not catch, in a page's run, a fragment or a widget's callback
        # (T11.74, src/page_errors.py): its diagnostic only; never its message or traceback.
        "page_error",
        # An error the API's routes did not catch (T12.3, src/api/errors.py): its diagnostic only;
        # never its message, its traceback, the request's path or the client's address.
        "api_error",
        # A request or a model call refused by a limit kept in the store (T11.68): the kind (rate,
        # a signed-in or demo user's request limit; spend, the app's daily spend ceiling) and the
        # refusal's code only; never the user, the day's count or the amount spent.
        "limit_refused",
        LOG_FAILED_EVENT,
    }
)
UNNAMED_EVENT = "unnamed_event"
_PLAIN = (str, int, float, bool, type(None))
# The libraries whose own loggers could write a prompt, the profile, a secret or a server's reply at
# DEBUG or INFO level (the HTTP libraries log URLs, response headers and errors, LangSmith its run
# IDs and error text, Authlib the sign-in's PKCE code_verifier); older or later versions may write
# more, such as request options, headers or the runs LangSmith sends. They bypass the allowlist,
# so configure_logging() keeps them at WARNING. The OpenAI SDK 3.x sends through httpx2 and
# httpcore2 (T1.12); httpx and httpcore are still pulled in by other libraries (e.g. chromadb,
# langchain-core). Each library's child loggers (e.g. httpcore2.http11) follow this level unless
# something sets a child's own level.
_CHATTY_LIBRARIES = ("openai", "httpx", "httpcore", "httpx2", "httpcore2", "langsmith", "authlib")

# The only fields a record may carry besides ts, level, logger and event. None of them holds text
# the user typed or the model wrote (docs/SECURITY.md, "What is logged").
ALLOWED_FIELDS = frozenset(
    {
        # The turn record.
        "turn_id",
        "kind",
        "code",
        "language",
        "chunks",
        "source_ids",
        "tools",
        "tool_statuses",
        "tokens",
        # Of the tokens, the turn's input and the part of it the prompt cache served (T11.75).
        "input_tokens",
        "cached_tokens",
        "cost_usd",
        "duration_ms",
        "searches",
        # The versions of the prompts a turn or a weekly review ran with (T10.4): IDs, a hash of
        # the owner's prompt text, never the text (tracing.PROMPT_VERSION_KEYS).
        "prompt_answer",
        "prompt_query",
        "prompt_review",
        "prompt_drafts",
        "prompt_media",
        "prompt_dishes",
        "prompt_reply",
        "prompt_notes",
        "prompt_foods",
        # The weekly review (T9.16): how many drafts were asked for, and the failed checks' codes.
        "attempts",
        "checks",
        # The drafts from a gymer's messages (T11.5): counts only (never "messages", the name a
        # graph's state gives its message list).
        "messages_read",
        "refused",
        "cards",
        "dropped",
        "logged",
        # The dish suggestions (T11.9): counts only (the coach's recipes offered, the model's dishes
        # kept, the model calls made); "dropped" and "logged" as above.
        "recipe_dishes",
        "model_dishes",
        "model_calls",
        # The warnings and the error line.
        "diagnostic",
        "status_code",
        "reason",
        "tool",
        "status",
    }
)


def _is_plain(value: object) -> bool:
    """Return True for text, a number, a boolean, None, or a flat list or tuple of them."""
    if isinstance(value, list | tuple):
        return all(isinstance(item, _PLAIN) for item in value)
    return isinstance(value, _PLAIN)


def _base_fields(record: logging.LogRecord) -> dict[str, object]:
    """Return the time, level and logger name every line starts with."""
    return {
        "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
        "level": record.levelname,
        "logger": record.name,
    }


class JsonFormatter(logging.Formatter):
    """Format a record as one line of JSON with ts, level, logger, event and allowed fields."""

    def format(self, record: logging.LogRecord) -> str:
        """Return the record as a JSON line, without unknown fields, arguments or exceptions."""
        entry = _base_fields(record)
        # The event is a fixed name; `args` are never applied, so a value put there stays out.
        entry["event"] = record.msg if record.msg in EVENTS else UNNAMED_EVENT
        for name in sorted(ALLOWED_FIELDS):
            if name in record.__dict__:
                value = record.__dict__[name]
                if not _is_plain(value):
                    # E.g. an exception passed instead of its diagnostic: its text could quote the
                    # question or a server's reply. The handler writes a log_failed line instead.
                    raise TypeError(f"log field {name} is not a plain value")
                entry[name] = value
        return json.dumps(entry)


class _JsonHandler(logging.StreamHandler):
    """The handler configure_logging() installs, so a second call finds it again."""

    # Found by this marker, not by class: Streamlit's reloader can define the class again.
    is_app_handler = True

    def handleError(self, record: logging.LogRecord) -> None:
        """Write a fixed line when a record cannot be written, never the record or its arguments."""
        # The default prints the message, its arguments and a traceback to stderr, outside the
        # allowlist; a value json.dumps cannot write (e.g. an integer of 5,000 digits) lands here.
        try:
            line = json.dumps({**_base_fields(record), "event": LOG_FAILED_EVENT})
            self.stream.write(line + "\n")
        except Exception:  # noqa: BLE001 - nothing more can be done for a broken stream
            pass


# Streamlit runs the script of every session in its own thread, on every rerun.
_LOCK = threading.Lock()


def configure_logging(level: str | int | None = None, stream: IO[str] | None = None) -> None:
    """Send the app's log lines to stderr as JSON, and set up masked tracing or turn it off."""
    # No file handler: the lines go to the process's stderr and the host decides where they land.
    # `stream` is for tests. propagate is off, so a handler on the root logger cannot print the
    # same record in its own format.
    logger = logging.getLogger(LOGGER_NAME)
    with _LOCK:
        handler = next((h for h in logger.handlers if getattr(h, "is_app_handler", False)), None)
        if handler is None:
            handler = _JsonHandler(stream)
            handler.setFormatter(JsonFormatter())
            logger.addHandler(handler)
        elif stream is not None and isinstance(handler, logging.StreamHandler):
            handler.setStream(stream)
        logger.setLevel(config.LOG_LEVEL if level is None else level)
        logger.propagate = False
        for name in _CHATTY_LIBRARIES:
            logging.getLogger(name).setLevel(logging.WARNING)
    # Here because the page and every script call this first (T9.8): tracing is off unless the
    # app's flag and the LangSmith key are set, whatever LangSmith's own environment flag says.
    tracing.configure_tracing()


class _LevelFilter(logging.Filter):
    """Drop a library logger's records below a level, whatever level the logger itself has."""

    # Found by this marker, not by class: Streamlit's reloader can define the class again.
    is_app_filter = True

    def __init__(self, level: int) -> None:
        """Keep the records from `level` up."""
        super().__init__()
        self.level = level

    def filter(self, record: logging.LogRecord) -> bool:
        """Return True for a record at or above the filter's level."""
        return record.levelno >= self.level


def _with_children(names: tuple[str, ...]) -> list[logging.Logger]:
    """Return these loggers and every logger under them that exists now."""
    # A logger's own filters see only the records created on it, not those a child logger
    # propagates to it, so each child gets the filter too. A copy of the manager's dict, as another
    # thread may add a logger meanwhile; a PlaceHolder is a name no logger has been made for yet.
    prefixes = tuple(f"{name}." for name in names)
    existing = list(logging.Logger.manager.loggerDict.items())
    children = [
        logger
        for name, logger in existing
        if isinstance(logger, logging.Logger) and name.startswith(prefixes)
    ]
    named = [logging.getLogger(name) for name in names]
    return named + [child for child in children if child not in named]


# Every logger uvicorn and the libraries under it write to: its server and protocol lines, the
# WebSocket library's, FastAPI's and Starlette's, and asyncio's "exception was never retrieved".
# Both servers capture them: the pages' with the chat socket (views/serving.py) and the API's.
LIBRARY_LOGGERS = (
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "uvicorn.asgi",
    "websockets",
    "fastapi",
    "starlette",
    "asyncio",
)


def _drop_below(logger: logging.Logger, level: int) -> None:
    """Give the logger the app's level filter once, at this level."""
    found = next((f for f in logger.filters if getattr(f, "is_app_filter", False)), None)
    if found is None:
        logger.addFilter(_LevelFilter(level))
    else:
        found.level = level


def capture_library_logs(names: tuple[str, ...], level: int = logging.WARNING) -> None:
    """Send these libraries' records, from `level` up, through the app's JSON handler only."""
    # For the server under the chat socket (T11.4a, T11.4b): uvicorn's and asyncio's own lines could
    # quote a client's address, a request line or an error's traceback. Through the JSON formatter
    # each becomes a line with its level and logger name only (the event `unnamed_event`), never its
    # text or arguments; propagate is off, so no other handler (Python's last resort) prints them.
    # Streamlit's parse of its config sets uvicorn's and the WebSocket library's loggers' levels and
    # handlers again (its console handler at INFO) until the caller's hook captures them again, but
    # leaves their filters: the level filter on them and on their child loggers drops what is below
    # `level` in between (T11.79). Call configure_logging() first.
    app_logger = logging.getLogger(LOGGER_NAME)
    handler = next((h for h in app_logger.handlers if getattr(h, "is_app_handler", False)), None)
    if handler is None:
        raise RuntimeError("configure_logging() must run before capture_library_logs()")
    with _LOCK:
        for name in names:
            library = logging.getLogger(name)
            library.handlers = [handler]
            library.setLevel(level)
            library.propagate = False
        for logger in _with_children(names):
            _drop_below(logger, level)
