"""Shared pytest fixtures."""

import functools
import logging
import os
import uuid

import pytest
import streamlit as st
from streamlit import config as st_config
from streamlit.runtime.secrets import Secrets

from src import chat, config, i18n, metrics, observability, page_errors, tracing, usage
from src.config import environment
from src.realtime import approvals, server
from src.store import db
from src.tools import food_api
from tests.fakes import TEST_COACH_PART, TEST_LANGUAGE_PARTS, TEST_STORE_KEY, patch_config
from views import serving


@pytest.fixture(autouse=True)
def one_berlin_day_per_test(monkeypatch):
    """Pin "today in Berlin" for the whole test, so a test running across midnight sees one day."""
    # Without it, a test that logs for today and then opens a page can straddle midnight in
    # Europe/Berlin: the entry lands on one day and the page lists the next (CI failed so at
    # 23:00 UTC on 2026-11-19). A given moment still converts as before; tests that pin their
    # own day patch over this one.
    real = metrics.berlin_day
    today = real()

    def berlin_day(moment=None):
        """Return the pinned day for "now", and the real Berlin day of a given moment."""
        return today if moment is None else real(moment)

    monkeypatch.setattr(metrics, "berlin_day", berlin_day)


@pytest.fixture
def no_env_key(monkeypatch):
    """Remove the API key env var so tests only see the key they set up."""
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)


@pytest.fixture(autouse=True)
def no_local_secrets(monkeypatch, tmp_path_factory):
    """Hide the developer's secrets.toml and demo and chat env vars, as in CI (T11.4b)."""
    # AppTest given no secrets of its own, and code run outside AppTest, read the global
    # st.secrets: on a machine whose .streamlit/secrets.toml turns DEMO_MODE on, a page then
    # opened the demo store instead of the test's (code review round 8 of T11.4b). A test that
    # needs a file uses secrets_from_file, which sets its own path over this one.
    # The tests read secrets through st.secrets, as the pages do (views/serving.py); a test of the
    # API's or a script's own reader of the files uses file_secrets (T12.3).
    original = st_config.get_option("secrets.files")
    missing = tmp_path_factory.mktemp("no_secrets") / "secrets.toml"
    st_config.set_option("secrets.files", [str(missing)])
    monkeypatch.setattr(st, "secrets", Secrets())
    monkeypatch.setattr(environment, "secrets_files", lambda: [missing])
    serving.use_streamlit_secrets()
    for name in (
        config.DEMO_MODE_NAME,
        config.PUBLIC_DEMO_NAME,
        config.DEMO_RECORD_NAME,
        config.CHAT_TOKEN_SECRET_ENV_NAME,
    ):
        monkeypatch.delenv(name, raising=False)
    yield
    environment.use_secrets_source(None)
    st_config.set_option("secrets.files", original)


@pytest.fixture
def file_secrets(monkeypatch, tmp_path):
    """Return a helper that makes the secrets.toml files' own reader read the given text."""
    # The reader the API and the scripts use (src/config/environment.py, T12.3), with no page to
    # set st.secrets; the files are the test's own, never the developer's.
    path = tmp_path / "file_secrets" / "secrets.toml"
    monkeypatch.setattr(environment, "secrets_files", lambda: [path])
    environment.use_secrets_source(None)

    def use(text):
        """Write `text` as the only secrets.toml the reader finds."""
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    return use


@pytest.fixture
def secrets_from_file(monkeypatch, tmp_path):
    """Return a helper that points a real st.secrets at a secrets.toml with the given text."""
    original = st_config.get_option("secrets.files")
    # Streamlit copies parsed string secrets into os.environ, so restore the key afterwards.
    saved_env = os.environ.get(config.API_KEY_NAME)

    def use(text):
        """Write `text` as secrets.toml and install a fresh Secrets object that reads it."""
        path = tmp_path / "secrets.toml"
        path.write_text(text, encoding="utf-8")
        st_config.set_option("secrets.files", [str(path)])
        monkeypatch.setattr(st, "secrets", Secrets())

    yield use
    st_config.set_option("secrets.files", original)
    if saved_env is None:
        os.environ.pop(config.API_KEY_NAME, None)
    else:
        os.environ[config.API_KEY_NAME] = saved_env


def _no_price_network():
    """Fail as an offline price read does, so no test reaches OpenRouter."""
    raise usage.PriceError("no network in tests")


@pytest.fixture(autouse=True)
def no_price_fetch(monkeypatch):
    """Give every test a fresh price cache that never goes online (T5.1); prices are unknown."""
    cache = usage.PriceCache(_no_price_network)
    monkeypatch.setattr(usage, "PRICES", cache)
    return cache


# LangSmith's own flags: tracing must stay off in tests even if the machine sets them (T9.8).
LANGSMITH_ENV_FLAGS = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_TRACING",
)


@pytest.fixture(autouse=True)
def tracing_is_off(monkeypatch):
    """Keep LangSmith tracing off in every test, whatever the owner's secrets or env say (T9.8)."""
    # The tracing tests set the flag again and use a fake LangSmith session (tests/test_tracing.py).
    patch_config(monkeypatch, "tracing_requested", lambda: False)
    for name in (*LANGSMITH_ENV_FLAGS, config.LANGSMITH_API_KEY_NAME, config.TRACING_FLAG_NAME):
        monkeypatch.delenv(name, raising=False)
    tracing.configure_tracing()
    yield
    # A test may have set the flag again on this same monkeypatch, which is undone only after
    # this teardown: turn it off first, so tracing never stays on into the next test.
    patch_config(monkeypatch, "tracing_requested", lambda: False)
    tracing.configure_tracing()


class _NoFoodApiNetwork:
    """An opener for the FoodData Central client that records any request and never sends it."""

    def __init__(self) -> None:
        """Start with no request seen."""
        self.requests = 0

    def open(self, request, timeout):
        """Record the request and fail it as an offline network would."""
        self.requests += 1
        raise OSError("no network in tests")


@pytest.fixture(autouse=True)
def no_food_api_network(monkeypatch):
    """Keep every test off the FoodData Central API (T9.9); fail one that tried to reach it."""
    # The key's env var is removed too, so the app's own tools are built without the API unless a
    # test sets a key. A request that still gets through fails the test at teardown, as the tool
    # turns the error into a "not found" that could pass unnoticed. Yields the real opener, which
    # the redirect test checks.
    monkeypatch.delenv(config.FOOD_API_KEY_NAME, raising=False)
    original = food_api._OPENER
    fake = _NoFoodApiNetwork()
    monkeypatch.setattr(food_api, "_OPENER", fake)
    yield original
    assert fake.requests == 0, "a test sent a request to the FoodData Central API"


@pytest.fixture(autouse=True)
def no_approval_marks():
    """Start and end every test with no approved reply draft mark in the process (T11.6b)."""
    approvals.clear()
    yield
    approvals.clear()


@pytest.fixture(autouse=True)
def app_logger_is_reset():
    """Undo configure_logging(), the library loggers' capture and its config hook after a test."""
    # The public demo's app.py and serve.py's lifespan hook also route the web libraries' loggers
    # (capture_library_logs()); they are put back as they were too, and the hook that either one
    # registers on Streamlit's config parse is removed, so a later test's parse never captures them
    # again. The capture's level filter (T11.79) is removed from their child loggers, and the
    # library loggers get their own filters back.
    saved = {}
    for name in server.LIBRARY_LOGGERS:
        library = logging.getLogger(name)
        saved[name] = (
            list(library.handlers),
            library.level,
            library.propagate,
            list(library.filters),
        )
    yield
    disconnect = serving._RECAPTURE["disconnect"]
    if disconnect is not None:
        disconnect()
        serving._RECAPTURE["disconnect"] = None
    for child in observability._with_children(server.LIBRARY_LOGGERS):
        for added in list(child.filters):
            if getattr(added, "is_app_filter", False):
                child.removeFilter(added)
    for name, (handlers, level, propagate, filters) in saved.items():
        library = logging.getLogger(name)
        library.handlers, library.propagate, library.filters = handlers, propagate, filters
        library.setLevel(level)  # also empties the logger's cache of enabled levels
    logger = logging.getLogger(observability.LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    logger.setLevel(logging.NOTSET)
    logger.propagate = True
    # configure_logging() also keeps these libraries' loggers at WARNING.
    for name in observability._CHATTY_LIBRARIES:
        logging.getLogger(name).setLevel(logging.NOTSET)
    # page_errors.capture()'s filter on Streamlit's error logger, put there by a test or by app.py
    # (T11.74), so no later test depends on the order the tests ran in.
    streamlit_logger = logging.getLogger(page_errors.STREAMLIT_ERROR_LOGGER)
    for added in list(streamlit_logger.filters):
        if getattr(added, "is_page_error_filter", False):
            streamlit_logger.removeFilter(added)


@pytest.fixture(autouse=True)
def page_errors_fail_the_test(monkeypatch, request):
    """Fail a test whose page, fragment or callback raised, unless it is marked page_error."""
    # A bug in a page now shows app.page_error instead of an at.exception (T11.74), so a test
    # that checks only `not at.exception` (the button sweep, T11.53) would pass over it.
    record = page_errors.record
    raised = []

    def counted(exc):
        """Write the line as the app does, and count it."""
        raised.append(None if exc is None else type(exc).__name__)
        record(exc)

    monkeypatch.setattr(page_errors, "record", counted)
    yield
    if raised and request.node.get_closest_marker("page_error") is None:
        pytest.fail(f"A page's code raised {raised}: an unexpected page_error (T11.74).")


@pytest.fixture(autouse=True)
def turn_codes_are_keys(monkeypatch, request):
    """Check every turn's fixed message (T7.1), and fail a hidden unexpected error (T1.8)."""
    run_turn = chat.run_turn
    expects_turn_error = request.node.get_closest_marker("turn_error") is not None

    # Wrapped, so inspect.signature(chat.run_turn) still reads run_turn()'s own parameters (T10.7).
    @functools.wraps(run_turn)
    def checked(*args, **kwargs):
        """Run the turn; unless the model answered, its message must fill in both languages."""
        result = run_turn(*args, **kwargs)
        # The catch-all would turn a fake's AssertionError or a regression into a plain error
        # result; only the tests marked turn_error expect it.
        if result.code == "turn.error" and not expects_turn_error:
            pytest.fail("The turn ended in turn.error: an unexpected error was caught (T1.8).")
        if result.kind != "answer":
            # A missing key or a {placeholder} the params do not fill would break every later
            # run of the session, as the chat history is drawn again each time.
            for lang in i18n.LANGUAGES:
                assert i18n.t(result.code, lang, **result.params), (result.kind, result.code)
        return result

    monkeypatch.setattr(chat, "run_turn", checked)


@pytest.fixture(autouse=True)
def welcome_dialog_off(monkeypatch, request):
    """Keep the welcome dialog (T11.46) out of page tests not marked welcome_dialog."""
    # The dialog stays open on every page until it is closed, so its text would reach every
    # test that reads a whole page's text; only the tests that check the dialog draw it.
    if request.node.get_closest_marker("welcome_dialog") is not None:
        return
    from views import getting_started

    monkeypatch.setattr(getting_started, "welcome", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def language_part_files(tmp_path_factory, monkeypatch):
    """Point the answer's language and coach parts at test files, not the owner's text."""
    # A folder of their own: some tests check that their tmp_path stays empty.
    folder = tmp_path_factory.mktemp("language_parts")
    paths = {}
    for lang, text in TEST_LANGUAGE_PARTS.items():
        paths[lang] = folder / f"answer_language_{lang}.md"
        paths[lang].write_text(text, encoding="utf-8")
    monkeypatch.setattr(config, "ANSWER_LANGUAGE_PROMPT_PATHS", paths)
    coach_part = folder / "answer_coach.md"
    coach_part.write_text(TEST_COACH_PART, encoding="utf-8")
    monkeypatch.setattr(config, "ANSWER_COACH_PROMPT_PATH", coach_part)
    return paths


@pytest.fixture
def login_calls(monkeypatch):
    """Replace st.login and st.logout with recorders and return the list of calls (T9.5)."""
    made = []
    monkeypatch.setattr(st, "login", lambda *args: made.append("login"))
    monkeypatch.setattr(st, "logout", lambda: made.append("logout"))
    return made


@pytest.fixture(scope="session")
def store_root(tmp_path_factory):
    """Return one temporary folder for all the tests' store files."""
    return tmp_path_factory.mktemp("store")


@pytest.fixture(autouse=True)
def store_file_is_temporary(store_root, monkeypatch):
    """Point the store at a fresh temporary file, so no test writes data/store/ (T9.6)."""
    # Only the path is set; the folder is made when a test opens the store.
    folder = store_root / uuid.uuid4().hex
    monkeypatch.setattr(config, "STORE_DIR", folder)
    monkeypatch.setattr(config, "STORE_PATH", folder / "test.sqlite3")
    # The real store opens only with its key (T11.77): an obvious fake one, from the environment.
    monkeypatch.setenv(config.STORE_KEY_ENV_NAME, TEST_STORE_KEY)
    return config.STORE_PATH


@pytest.fixture
def store_conn():
    """Yield an open, migrated connection to the test's own store file."""
    with db.connect() as conn:
        yield conn
