"""An uncaught error on a page becomes one `page_error` log line with its diagnostic only (T11.74).

Streamlit catches every error a page's code does not (in a page's run, a fragment's own rerun and
a widget's callback) and logs it through its `streamlit.error_util` logger with the traceback,
whose message may quote a value, straight to the server's console, past the app's allowlisted
JSON log. `capture()` puts a filter on that logger: it writes one `page_error` line through the
app's logger, holding `llm.error_diagnostic()` of the error (its type and the function that raised
it, never its message), and drops Streamlit's own record. A filter on the logger, not a handler,
so Streamlit setting up its console handler again after a config parse cannot undo it.

Streamlit prints the traceback itself, past every logger, when `logger.enableRich` is on (its
default when rich is installed); `.streamlit/config.toml` turns it off
(tests/test_streamlit_config.py).
"""

import logging

from src import llm

logger = logging.getLogger(__name__)

# Streamlit's logger for uncaught errors in a page's code (streamlit/error_util.py).
STREAMLIT_ERROR_LOGGER = "streamlit.error_util"


def record(exc: BaseException | None) -> None:
    """Write one page_error line with the error's diagnostic, never its message or traceback."""
    if exc is None:
        # A Streamlit record with no error attached (none is written today): the line alone.
        logger.error("page_error")
    else:
        logger.error("page_error", extra={"diagnostic": llm.error_diagnostic(exc)})


class _PageErrorFilter(logging.Filter):
    """Turn Streamlit's record of an uncaught error into a page_error line, and drop the record."""

    # Found by this marker, not by class: Streamlit's reloader can define the class again.
    is_page_error_filter = True

    def filter(self, entry: logging.LogRecord) -> bool:
        """Write the page_error line for this record; return False so no handler prints it."""
        record(entry.exc_info[1] if entry.exc_info else None)
        return False


def capture() -> None:
    """Put the page_error filter on Streamlit's error logger, once per process."""
    streamlit_logger = logging.getLogger(STREAMLIT_ERROR_LOGGER)
    # No lock: two sessions' first runs at once may add two filters, which is harmless, as the
    # logger stops at the first filter that returns False and so writes one line.
    if not any(getattr(f, "is_page_error_filter", False) for f in streamlit_logger.filters):
        streamlit_logger.addFilter(_PageErrorFilter())
