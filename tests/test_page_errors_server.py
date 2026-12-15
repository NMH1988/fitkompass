"""The canary under `streamlit run`: an uncaught page error leaves no trace of its message (T11.74).

AppTest runs the script in this process; only a real server shows what Streamlit writes to the
console. This test starts `streamlit run` in a child process on a tiny page that uses the app's
own pieces (`page_errors.capture()`, `navigation.run_page()`) and the repo's
`.streamlit/config.toml`, then drives it over Streamlit's own socket as a browser would, with the
messages Streamlit's protobufs define: a page's run that raises, a widget's callback that raises,
and a fragment's own rerun that raises, each error's message holding the canary. No line the
child writes, on stdout or stderr, and no message it sends the browser may hold the canary.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
CANARY = "CANARY-page-error-9b2e"
# The child's page: the app's filter and page wrapper, a callback, a fragment and a page that
# raise with the canary in their messages.
PAGE = """
import os

import streamlit as st

from src import observability, page_errors
from views import navigation

observability.configure_logging()
page_errors.capture()
st.session_state.setdefault("language", "en")
CANARY = os.environ["FITKOMPASS_TEST_CANARY"]


def press():
    '''Raise in the button's callback.'''
    raise RuntimeError("callback " + CANARY)


def home():
    '''Draw the button and the fragment, then raise in the page's run.'''
    st.button("Callback", key="callback", on_click=press)

    @st.fragment
    def part():
        '''Raise in the fragment's own rerun, once its button is pressed.'''
        if st.button("Fragment", key="fragment"):
            raise RuntimeError("fragment " + CANARY)

    part()
    raise RuntimeError("page " + CANARY)


navigation.run_page(st.navigation([st.Page(home, title="Home", default=True)]))
"""


def _free_port() -> int:
    """Return a port on 127.0.0.1 that is free now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def _streamlit(tmp_path: Path):
    """Run `streamlit run` on the page with the repo's config; yield its port and log files."""
    (tmp_path / "page.py").write_text(PAGE, encoding="utf-8")
    # Streamlit reads ./.streamlit/config.toml from its working folder: the repo's own file.
    (tmp_path / ".streamlit").mkdir()
    shutil.copy(ROOT / ".streamlit" / "config.toml", tmp_path / ".streamlit" / "config.toml")
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "FITKOMPASS_TEST_CANARY": CANARY,
    }
    out, err = tmp_path / "stdout.txt", tmp_path / "stderr.txt"
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(tmp_path / "page.py"),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(port),
        "--server.headless",
        "true",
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
            yield port, (out, err)
        finally:
            child.terminate()
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=20)


def _rerun(ws, *, trigger: str | None = None, fragment_id: str = "") -> list[ForwardMsg]:
    """Ask for a run (a widget's trigger, a fragment's own rerun); return its messages."""
    message = BackMsg()
    state = message.rerun_script
    state.page_script_hash = ""
    if trigger is not None:
        widget = state.widget_states.widgets.add()
        widget.id = trigger
        widget.trigger_value = True
    if fragment_id:
        state.fragment_id = fragment_id
    ws.send(message.SerializeToString())
    received = []
    while True:
        raw = ws.recv(timeout=30)
        assert CANARY.encode() not in raw
        forward = ForwardMsg()
        forward.ParseFromString(raw)
        received.append(forward)
        if forward.WhichOneof("type") == "script_finished":
            return received


def _button(messages: list[ForwardMsg], label: str) -> ForwardMsg:
    """Return the message that drew the button with this label."""
    for forward in messages:
        if forward.WhichOneof("type") == "delta":
            element = forward.delta.new_element
            if element.WhichOneof("type") == "button" and element.button.label == label:
                return forward
    raise AssertionError(f"no button {label}")


def _page_error_lines(*paths: Path) -> list[dict]:
    """Return the page_error lines the child wrote, after checking no line holds the canary."""
    found = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert CANARY not in text
        assert "Traceback" not in text
        for line in text.splitlines():
            if line.startswith("{"):
                entry = json.loads(line)
                if entry.get("event") == "page_error":
                    found.append(entry)
    return found


def test_no_line_holds_the_canary_of_a_page_a_callback_or_a_fragment_error(tmp_path):
    """Three uncaught errors under streamlit run: three page_error lines, no canary anywhere."""
    with _streamlit(tmp_path) as (port, logs):
        origin = f"http://127.0.0.1:{port}"
        with connect(
            f"ws://127.0.0.1:{port}/_stcore/stream",
            origin=origin,
            subprotocols=["streamlit"],
            open_timeout=30,
        ) as ws:
            first = _rerun(ws)
            callback_id = _button(first, "Callback").delta.new_element.button.id
            fragment_button = _button(first, "Fragment")
            fragment_id = fragment_button.delta.fragment_id
            assert fragment_id
            _rerun(ws, trigger=callback_id)
            _rerun(
                ws,
                trigger=fragment_button.delta.new_element.button.id,
                fragment_id=fragment_id,
            )
        # The child writes its lines as the errors happen; give the last one a moment.
        time.sleep(1)
        lines = _page_error_lines(*logs)
    assert [line["diagnostic"] for line in lines] == [
        "RuntimeError in __main__.home",
        "RuntimeError in __main__.press",
        "RuntimeError in __main__.part",
    ]
