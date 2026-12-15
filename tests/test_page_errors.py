"""Tests for an uncaught error on a page: one page_error line, its diagnostic only (T11.74).

The AppTest runs share this process's loggers, so each test sends the app's JSON lines to a stream
of its own and reads them back; the canary stands for a value an error's message could quote.
"""

import ast
import io
import json
import logging
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import i18n, observability, page_errors

CANARY = "CANARY-page-error-5d1c"
APP = Path(__file__).resolve().parent.parent / "app.py"


@pytest.fixture
def lines():
    """Send the app's log lines to a stream, capture Streamlit's errors; return a line reader."""
    # conftest's app_logger_is_reset removes the handler and the filter after the test.
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    page_errors.capture()

    def read() -> list[dict]:
        """Return the lines written so far, each checked to hold no canary."""
        assert CANARY not in stream.getvalue()
        return [json.loads(text) for text in stream.getvalue().splitlines()]

    return read


def _page_errors(found: list[dict]) -> list[dict]:
    """Return the page_error lines among the log lines."""
    return [line for line in found if line["event"] == "page_error"]


@pytest.mark.page_error
def test_record_writes_the_diagnostic_and_not_the_message(lines):
    """record() writes one ERROR line: the event and the error's type and function, no text."""

    def broken() -> None:
        """Raise with the canary in the message."""
        raise ValueError(CANARY)

    try:
        broken()
    except ValueError as exc:
        page_errors.record(exc)
    [line] = lines()
    assert line["event"] == "page_error" and line["level"] == "ERROR"
    assert line["diagnostic"] == f"ValueError in {__name__}.broken"


@pytest.mark.page_error
def test_streamlit_s_record_becomes_a_page_error_and_prints_nothing(lines, capfd):
    """Streamlit's own record of an uncaught error leaves a page_error line, no traceback."""
    try:
        raise RuntimeError(CANARY)
    except RuntimeError as exc:
        logging.getLogger(page_errors.STREAMLIT_ERROR_LOGGER).error(
            "Uncaught app execution", exc_info=exc
        )
    [line] = lines()
    assert line["event"] == "page_error" and line["diagnostic"].startswith("RuntimeError in ")
    captured = capfd.readouterr()
    assert CANARY not in captured.out + captured.err
    assert "Traceback" not in captured.out + captured.err


@pytest.mark.page_error
def test_a_record_without_an_error_still_writes_the_line(lines):
    """A record with no error attached gives the line without a diagnostic."""
    logging.getLogger(page_errors.STREAMLIT_ERROR_LOGGER).warning("no error %s", CANARY)
    [line] = lines()
    assert line["event"] == "page_error" and "diagnostic" not in line


def test_capturing_twice_adds_one_filter(lines):
    """The filter is found by its marker, so a rerun of app.py adds no second one."""
    page_errors.capture()
    page_errors.capture()
    streamlit_logger = logging.getLogger(page_errors.STREAMLIT_ERROR_LOGGER)
    marked = [f for f in streamlit_logger.filters if getattr(f, "is_page_error_filter", False)]
    assert len(marked) == 1


def _navigation_script():
    """Run one page through run_page; the page does what session_state["mode"] says."""
    import streamlit as st

    from views import navigation

    st.session_state.setdefault("language", "en")
    st.session_state.setdefault("runs", 0)
    st.session_state["runs"] += 1

    @st.fragment
    def part() -> None:
        """A fragment that raises in the page's own run."""
        raise RuntimeError("CANARY-page-error-5d1c")

    def broken() -> None:
        """Raise, rerun, stop or switch, by the test's mode; then a box typed in."""
        mode = st.session_state.get("mode")
        if mode == "raise":
            raise RuntimeError("CANARY-page-error-5d1c")
        if mode == "fragment":
            part()
        if mode == "rerun" and st.session_state["runs"] == 1:
            st.rerun()
        if mode == "stop":
            st.stop()
        if mode == "switch":
            st.switch_page(other)
        st.write("page drawn")
        st.text_input("Note", key="note")

    def elsewhere() -> None:
        """The page st.switch_page() opens."""
        st.write("other page")

    home = st.Page(broken, title="Home", url_path="home", default=True)
    other = st.Page(elsewhere, title="Other", url_path="other")
    navigation.run_page(st.navigation([home, other]))
    st.write("after the page")


@pytest.mark.page_error
@pytest.mark.parametrize("language", ["en", "de"])
def test_a_page_that_raises_shows_the_fixed_text_and_logs_one_line(lines, language):
    """The page's error becomes the fixed text in the session's language; the run stops."""
    at = AppTest.from_function(_navigation_script)
    at.session_state["mode"] = "raise"
    at.session_state["language"] = language
    at.run(timeout=60)
    assert not at.exception
    assert [error.value for error in at.error] == [i18n.t("app.page_error", language)]
    # Stopped, as the uncaught error stopped it: nothing after the page is drawn.
    assert [text.value for text in at.markdown] == []
    [line] = _page_errors(lines())
    assert line["diagnostic"] == "RuntimeError in __main__.broken"


@pytest.mark.parametrize(
    ("mode", "shown"),
    [("rerun", "page drawn"), ("stop", None), ("switch", "other page")],
)
def test_streamlit_s_control_flow_passes_through_run_page(lines, mode, shown):
    """st.rerun(), st.stop() and st.switch_page() work as without the wrapper, with no error."""
    at = AppTest.from_function(_navigation_script)
    at.session_state["mode"] = mode
    at.run(timeout=60)
    assert not at.exception and not at.error
    texts = [text.value for text in at.markdown]
    if shown is None:
        assert texts == []
    else:
        assert texts == [shown, "after the page"]
    assert _page_errors(lines()) == []


@pytest.mark.page_error
def test_a_fragment_that_raises_logs_one_line_and_shows_streamlit_s_error(lines):
    """A fragment's error is shown by Streamlit, with no details, and logged as one line."""

    def script():
        """Draw a fragment that raises."""
        import streamlit as st

        @st.fragment
        def part() -> None:
            """Raise with the canary."""
            raise RuntimeError("CANARY-page-error-5d1c")

        part()

    at = AppTest.from_function(script).run(timeout=60)
    assert len(at.exception) == 1
    [line] = _page_errors(lines())
    assert line["diagnostic"] == "RuntimeError in __main__.part"


@pytest.mark.page_error
def test_a_callback_that_raises_logs_one_line_and_shows_streamlit_s_error(lines):
    """A widget's callback runs before the script; its error is logged as one line too."""

    def script():
        """Draw a button whose callback raises."""
        import streamlit as st

        def press() -> None:
            """Raise with the canary."""
            raise RuntimeError("CANARY-page-error-5d1c")

        st.button("Press", on_click=press)

    at = AppTest.from_function(script).run(timeout=60)
    assert not at.exception and _page_errors(lines()) == []
    at.button[0].click().run(timeout=60)
    assert len(at.exception) == 1
    [line] = _page_errors(lines())
    assert line["diagnostic"] == "RuntimeError in __main__.press"


@pytest.mark.page_error
def test_a_box_below_a_failed_page_keeps_what_was_typed(lines):
    """A failed run stops, so Streamlit keeps the state of the widgets the page did not reach."""
    at = AppTest.from_function(_navigation_script).run(timeout=60)
    at.text_input(key="note").input("typed").run(timeout=60)
    at.session_state["mode"] = "raise"
    at.run(timeout=60)
    assert [error.value for error in at.error] == [i18n.t("app.page_error", "en")]
    at.session_state["mode"] = None
    at.run(timeout=60)
    assert at.text_input(key="note").value == "typed"


@pytest.mark.page_error
def test_a_fragment_in_a_page_s_run_is_logged_once_by_streamlit_s_path(lines):
    """A fragment that raises inside run_page: Streamlit's error, one line, no fixed text."""
    at = AppTest.from_function(_navigation_script)
    at.session_state["mode"] = "fragment"
    at.run(timeout=60)
    assert len(at.exception) == 1 and not at.error
    [line] = _page_errors(lines())
    assert line["diagnostic"] == "RuntimeError in __main__.part"


def test_app_py_captures_streamlit_s_errors_and_runs_the_page_through_run_page():
    """app.py calls page_errors.capture() and navigation.run_page(), never a page's run()."""
    calls = [
        ast.unparse(node.func)
        for node in ast.walk(ast.parse(APP.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
    ]
    assert "page_errors.capture" in calls and "navigation.run_page" in calls
    assert not [call for call in calls if call.endswith(".run")]
    # capture() comes right after the log handler is set up, before any page code runs.
    assert calls.index("page_errors.capture") == calls.index("observability.configure_logging") + 1
