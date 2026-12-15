"""The public demo's own log holds no visitor's address (T11.62).

The public demo runs `streamlit run app.py`, without serve.py's lifespan hook. uvicorn writes a
line with the client's address when Streamlit accepts its own socket (`/_stcore/stream`) while its
logger has a handler: under Streamlit 1.66.1 and uvicorn 0.54.0 not on a fresh start, but from
Streamlit's next parse of its config on (e.g. after a config.toml it reads changed). In the public
demo, app.py routes uvicorn's and the web libraries' loggers through the JSON handler at WARNING on
every run and again right after each config parse. The child-process test runs app.py's code under
a real Streamlit server, as tests/test_realtime_server.py does for serve.py; the AppTest ones check
the loggers.
"""

import logging
import os
import re
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest
import streamlit as st
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ClientState_pb2 import ClientState
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.testing.v1 import AppTest
from websockets.sync.client import connect

from src import config, observability
from src.realtime import server
from tests.test_app_account import FakeUser
from tests.test_realtime_server import _free_port

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app.py"
STREAM = "/_stcore/stream"
# The child's page: app.py's own code, run on every rerun as `streamlit run app.py` runs it, with
# the published index's download stubbed (it leaves a mark and fails as a refused download would).
# The page lives in the test's folder, so Streamlit reads no config or secrets file of the repo.
PAGE = """
import os
import runpy
from pathlib import Path

from src.rag import fetch, store


def no_index_download(*args, **kwargs):
    \"\"\"Leave a mark instead of downloading the published index; fail as a refused download.\"\"\"
    Path(os.environ["FITKOMPASS_TEST_FETCH_MARK"]).write_text("reached", encoding="utf-8")
    raise store.IndexNotReadyError(store.UNAVAILABLE)


fetch.ensure_index = no_index_download
runpy.run_path(os.environ["FITKOMPASS_TEST_APP"], run_name="__main__")
"""
# The test's own config file in the script folder: Streamlit parses it again when it changes.
CONFIG = "[browser]\ngatherUsageStats = false\n"
# Settings the child must not inherit: a key would close the public demo, a secret or a tracing
# flag would change what it runs.
UNSET = (
    *config.SERVER_KEY_NAMES,
    config.CHAT_TOKEN_SECRET_ENV_NAME,
    "FITKOMPASS_TRACING",
    "FITKOMPASS_TRACING_DEMO_UNMASKED",
    "LANGSMITH_TRACING",
    "DEMO_RECORD",
)


@contextmanager
def _public_demo(tmp_path: Path, *, public: bool = True):
    """Run the public demo's app.py under `streamlit run` in a child; yield its port and logs."""
    page = tmp_path / "page.py"
    page.write_text(PAGE, encoding="utf-8")
    port = _free_port()
    env = {name: value for name, value in os.environ.items() if name not in UNSET}
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "HOME": str(tmp_path),
            "USERPROFILE": str(tmp_path),
            "DEMO_MODE": "true",
            "PUBLIC_DEMO": "true" if public else "false",
            "FITKOMPASS_TEST_APP": str(APP),
            "FITKOMPASS_TEST_FETCH_MARK": str(tmp_path / "fetched.txt"),
        }
    )
    out, err = tmp_path / "stdout.txt", tmp_path / "stderr.txt"
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(page),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(port),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
        "--global.developmentMode",
        "false",
    ]
    with out.open("w", encoding="utf-8") as stdout, err.open("w", encoding="utf-8") as stderr:
        child = subprocess.Popen(command, cwd=tmp_path, env=env, stdout=stdout, stderr=stderr)
        try:
            deadline = time.monotonic() + 90
            while True:
                assert child.poll() is None, err.read_text(encoding="utf-8")[-2000:]
                assert time.monotonic() < deadline, "streamlit did not start"
                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/_stcore/health", timeout=2
                    ):
                        break
                except OSError:
                    time.sleep(0.2)
            yield port, {"stdout": out, "stderr": err}
        finally:
            child.terminate()
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=20)


def _run_script(ws) -> int:
    """Ask Streamlit to run the page, as a browser does on connecting; return how the run ended."""
    rerun = BackMsg(rerun_script=ClientState(query_string="", page_script_hash=""))
    ws.send(rerun.SerializeToString())
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        message = ForwardMsg()
        message.ParseFromString(ws.recv(timeout=90))
        if message.WhichOneof("type") == "script_finished":
            return message.script_finished
    raise AssertionError("the script did not finish")


def _config_parsed_again(port: int, config_file: Path) -> None:
    """Change the config file Streamlit reads and wait until its server has parsed it again."""
    # A made-up allowed origin, which Streamlit's host-config route reports once parsed; nothing
    # opens a page there. The loggers are set up in the same parse, so a short wait follows.
    marker = "https://reparsed.example"
    config_file.write_text(f'{CONFIG}\n[client]\nallowedOrigins = ["{marker}"]\n', encoding="utf-8")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        url = f"http://127.0.0.1:{port}/_stcore/host-config"
        with urllib.request.urlopen(url, timeout=5) as answer:
            if marker in answer.read().decode("utf-8"):
                time.sleep(0.5)
                return
        time.sleep(0.2)
    raise AssertionError("streamlit did not parse its config again")


def _holds_port(text: str, port: int) -> bool:
    """Return whether the text holds this port as a number of its own, in any form of address."""
    return re.search(rf"(?<!\d){port}(?!\d)", text) is not None


@pytest.mark.parametrize("public", [True, False], ids=["public_demo", "local_run"])
def test_no_line_holds_a_visitor_s_address_in_the_public_demo(tmp_path, public):
    """Two sockets, Streamlit's config parsed again between them: no client's address in the log."""
    config_file = tmp_path / ".streamlit" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(CONFIG, encoding="utf-8")
    finished = (ForwardMsg.FINISHED_SUCCESSFULLY, ForwardMsg.FINISHED_EARLY_FOR_RERUN)
    with _public_demo(tmp_path, public=public) as (port, logs):
        with connect(f"ws://127.0.0.1:{port}{STREAM}") as first:
            first_port = first.local_address[1]
            assert _run_script(first) in finished
        _config_parsed_again(port, config_file)
        with connect(f"ws://127.0.0.1:{port}{STREAM}") as second:
            second_port = second.local_address[1]
            assert _run_script(second) in finished
        time.sleep(0.5)  # the child writes its last lines (the sockets' close)
    text = logs["stderr"].read_text(encoding="utf-8") + logs["stdout"].read_text(encoding="utf-8")
    # On a fresh start Streamlit's uvicorn writes no address line, public demo or not. Were a later
    # Streamlit to write it, the first connections before the first run would keep theirs.
    assert not _holds_port(text, first_port)
    if public:
        assert not _holds_port(text, second_port)
    else:
        # Outside the public demo the config parse brings Streamlit's own line back: the test
        # reaches the real accept line, and local runs keep Streamlit's logging.
        assert f'127.0.0.1:{second_port} - "WebSocket {STREAM}" [accepted]' in text
    # The published index was neither downloaded nor reached.
    assert not (tmp_path / "fetched.txt").exists()


@pytest.fixture
def no_cached_resources():
    """Start and end with no cached store, session stores or client, as a new process would."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _library_state() -> dict:
    """Return each library logger's handlers, level and propagate flag."""
    return {
        name: (
            list(logging.getLogger(name).handlers),
            logging.getLogger(name).level,
            logging.getLogger(name).propagate,
        )
        for name in server.LIBRARY_LOGGERS
    }


def _run_app(monkeypatch, *, public: bool) -> AppTest:
    """Run app.py once in demo mode, the public demo or not."""
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    monkeypatch.setattr("streamlit.user", FakeUser())
    at = AppTest.from_file(str(APP))
    at.secrets["DEMO_MODE"] = True
    if public:
        at.secrets["PUBLIC_DEMO"] = True
    return at.run(timeout=60)


@pytest.mark.usefixtures("no_cached_resources")
def test_the_public_demo_routes_the_library_loggers_through_the_json_handler(monkeypatch):
    """In the public demo, app.py sends uvicorn's and the web libraries' lines through JSON."""
    at = _run_app(monkeypatch, public=True)
    assert not at.exception
    for name in server.LIBRARY_LOGGERS:
        library = logging.getLogger(name)
        assert library.level == logging.WARNING and library.propagate is False, name
        assert [getattr(h, "is_app_handler", False) for h in library.handlers] == [True], name
    assert (
        logging.getLogger(observability.LOGGER_NAME).handlers
        == logging.getLogger("uvicorn.error").handlers
    )


@pytest.mark.usefixtures("no_cached_resources")
def test_outside_the_public_demo_the_library_loggers_are_left_as_they_were(monkeypatch):
    """Local runs of app.py keep Streamlit's own logging: no library logger is touched."""
    before = _library_state()
    at = _run_app(monkeypatch, public=False)
    assert not at.exception
    assert _library_state() == before
