"""Tests for the chat socket mounted on Streamlit's own server (T11.4a, T11.4b, D24).

FastAPI's TestClient never runs uvicorn's protocol code, which writes the handshake lines (with the
client's address) and the tracebacks of uncaught errors. These tests start a real Streamlit server
with `streamlit run` in a child process, through a wrapper like serve.py that mounts the chat app
with `serving.chat_routes()`, bound to 127.0.0.1 on a free port, and talk to it with the
`websockets` client. The child's working folder and home are a temporary folder, and its page
script is a tiny one there, so it reads no secrets file of the repo; the secret comes from its
environment.
"""

import http.client
import io
import json
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from starlette.routing import Mount
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from src import config, observability
from src.realtime import page as realtime_page
from src.realtime import server as chat_server
from src.realtime import tokens
from src.store import recipes
from tests import store_world as world
from views import serving

ROOT = Path(__file__).resolve().parent.parent
SECRET = "test-chat-secret-" + "x" * 32
CANARY = "CANARY-uvicorn-7f3e"
PATH = config.CHAT_MOUNT_PATH + config.CHAT_SOCKET_PATH
# The child's wrapper: serve.py's call with a test store; with BROKEN set, a store write that fails
# with the canary in its message; with NO_RECAPTURE set, a lifespan that runs serve.py's and then
# removes its hook on Streamlit's config parse, so a parse leaves the loggers as Streamlit set them.
WRAPPER = """
import os
from contextlib import asynccontextmanager
from pathlib import Path

from src import config
from src.store import messages, video_clicks
from views import serving

# The test's store is the parent's real store (its config.STORE_PATH), sealed with the key in the
# environment: only the real store's key is shared by two processes (T11.77), a temporary store's
# lives in the process that made it, so the child takes the same path as its real store.
config.STORE_PATH = Path(os.environ["FITKOMPASS_TEST_STORE"])

if os.environ.get("FITKOMPASS_TEST_BROKEN"):
    def broken(*args, **kwargs):
        raise RuntimeError("cannot store " + os.environ["FITKOMPASS_TEST_CANARY"])
    messages.send_message = broken
    video_clicks.open_video = broken


@asynccontextmanager
async def without_recapture(app):
    \"\"\"Run serve.py's lifespan hook, then remove its hook on the config parse for good.\"\"\"
    async with serving.quiet_library_logs(app):
        serving._RECAPTURE["disconnect"]()
        serving._RECAPTURE["disconnect"] = lambda: None  # so nothing registers it again
        yield


lifespan = serving.quiet_library_logs
if os.environ.get("FITKOMPASS_TEST_NO_RECAPTURE"):
    lifespan = without_recapture

import streamlit as st

app = st.App(
    str(Path(__file__).with_name("page.py")),
    routes=serving.chat_routes(store_path=lambda: Path(os.environ["FITKOMPASS_TEST_STORE"])),
    lifespan=lifespan,
)
"""


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store; return its relationship IDs by gymer."""
    return world.build(store_conn)


def _free_port() -> int:
    """Return a port on 127.0.0.1 that is free now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def _streamlit(tmp_path: Path, *, broken: bool = False, recapture: bool = True):
    """Run `streamlit run` on a wrapper like serve.py in a child process; yield port and logs."""
    (tmp_path / "page.py").write_text('import streamlit as st\n\nst.write("page")\n', "utf-8")
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        config.CHAT_TOKEN_SECRET_ENV_NAME: SECRET,
        "FITKOMPASS_TEST_STORE": str(config.STORE_PATH),
        "FITKOMPASS_TEST_CANARY": CANARY,
    }
    env.pop("FITKOMPASS_TEST_BROKEN", None)
    env.pop("FITKOMPASS_TEST_NO_RECAPTURE", None)
    if broken:
        env["FITKOMPASS_TEST_BROKEN"] = "1"
    if not recapture:
        env["FITKOMPASS_TEST_NO_RECAPTURE"] = "1"
    out, err = tmp_path / "stdout.txt", tmp_path / "stderr.txt"
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(wrapper),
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
            logs = {"stdout": out, "stderr": err}
            yield port, logs
        finally:
            child.terminate()
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=20)


def _url(port: int, path: str = PATH) -> str:
    """Return the socket's URL on the test server."""
    return f"ws://127.0.0.1:{port}{path}"


def _origin(port: int) -> str:
    """Return the page's origin on the test server."""
    return f"http://localhost:{port}"


def _auth(user: str, thread: int) -> str:
    """Return an auth frame for this user and thread as text."""
    token = tokens.mint(user, thread, SECRET)
    return json.dumps({"type": "auth", "token": token, "after_id": 0})


def _until_ready(ws) -> list[dict]:
    """Return the frames received before the next ready frame."""
    frames = []
    while (frame := json.loads(ws.recv(timeout=10)))["type"] != "ready":
        frames.append(frame)
    return frames


def _close_code(ws) -> int:
    """Return the close code the server sent next."""
    with pytest.raises(ConnectionClosed) as closed:
        ws.recv(timeout=10)
    return closed.value.rcvd.code


def test_a_message_crosses_streamlit_s_own_port_and_a_foreign_origin_is_refused(
    relationships, tmp_path
):
    """Through `streamlit run` on the wrapper: one port serves the page and the chat socket."""
    thread = relationships[world.SHARED]
    with _streamlit(tmp_path) as (port, _logs):
        origin = _origin(port)
        with connect(_url(port), origin=origin) as coach, connect(_url(port), origin=origin) as gym:
            coach.send(_auth(world.COACH_A, thread))
            gym.send(_auth(world.SHARED, thread))
            _until_ready(coach), _until_ready(gym)
            gym.send(json.dumps({"type": "send", "text": "Squats done"}))
            frame = json.loads(coach.recv(timeout=10))
        # The page's own port only: the default 8501 is another port here, so it is refused.
        for foreign in (
            "http://localhost:8501",
            "http://evil.example",
            f"http://localhost:{port}0",
        ):
            with pytest.raises(InvalidStatus):
                connect(_url(port), origin=foreign)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as answer:
            assert answer.status == 200  # the page itself is still served
    assert frame["items"][0]["text"] == "Squats done" and frame["items"][0]["mine"] is False


def _no_data_in(logs: dict, forbidden: tuple[str, ...]) -> list[dict]:
    """Assert no child output holds a forbidden value; return the JSON lines it wrote to stderr."""
    out = logs["stdout"].read_text(encoding="utf-8")
    err = logs["stderr"].read_text(encoding="utf-8")
    for value in forbidden:
        assert value not in out and value not in err, value
    assert "Traceback" not in err and "connection open" not in err
    lines = []
    for text in err.splitlines():
        if text.strip():
            lines.append(json.loads(text))  # only the app's JSON lines on stderr
    for line in lines:
        assert set(line) <= {"ts", "level", "logger", "event"} | observability.ALLOWED_FIELDS
    return lines


def test_no_line_the_server_writes_holds_a_canary_token_or_address(relationships, tmp_path):
    """Normal and refused traffic on a real Streamlit server: no text, token or client address."""
    thread = relationships[world.SHARED]
    token = tokens.mint(world.SHARED, thread, SECRET)
    client_ports = []
    with _streamlit(tmp_path) as (port, logs):
        origin = _origin(port)
        with connect(_url(port), origin=origin) as coach, connect(_url(port), origin=origin) as gym:
            client_ports += [coach.local_address[1], gym.local_address[1]]
            coach.send(_auth(world.COACH_A, thread))
            gym.send(json.dumps({"type": "auth", "token": token, "after_id": 0}))
            _until_ready(coach), _until_ready(gym)
            gym.send(json.dumps({"type": "send", "text": CANARY}))
            coach.recv(timeout=10)
            gym.recv(timeout=10)
        # Refused traffic: a forged token, a token in the query string, a foreign origin, an
        # oversized frame, a plain HTTP request with the canary in its path and query string.
        with connect(_url(port), origin=origin) as bad:
            client_ports.append(bad.local_address[1])
            bad.send(json.dumps({"type": "auth", "token": token[:-2] + CANARY, "after_id": 0}))
            assert _close_code(bad) == config.CHAT_CLOSE_REFUSED
        with pytest.raises(InvalidStatus):
            connect(_url(port, f"{PATH}?token={token}"), origin=origin)
        with pytest.raises(InvalidStatus):
            connect(_url(port), origin=f"http://{CANARY}.example")
        with connect(_url(port), origin=origin) as big:
            big.send(CANARY * (config.CHAT_MAX_FRAME_BYTES // len(CANARY) + 10))
            with pytest.raises(ConnectionClosed):
                big.recv(timeout=10)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/{CANARY}?q={CANARY}", timeout=10)
        except OSError:
            pass
        time.sleep(0.5)  # the child writes its last lines
    forbidden = (CANARY, token, token.split(".")[2], world.SHARED, world.COACH_A)
    _no_data_in(logs, forbidden + tuple(f":{number}" for number in client_ports))


def test_a_handler_error_is_logged_by_its_diagnostic_only(relationships, tmp_path):
    """A store write that fails with the canary in its message: closed with 1011, no traceback."""
    thread = relationships[world.SHARED]
    token = tokens.mint(world.SHARED, thread, SECRET)
    with _streamlit(tmp_path, broken=True) as (port, logs):
        with connect(_url(port), origin=_origin(port)) as gym:
            gym.send(json.dumps({"type": "auth", "token": token, "after_id": 0}))
            _until_ready(gym)
            gym.send(json.dumps({"type": "send", "text": CANARY}))
            assert _close_code(gym) == config.CHAT_CLOSE_ERROR
        time.sleep(0.5)
    lines = _no_data_in(logs, (CANARY, token, world.SHARED))
    assert any(line["event"] == "chat_error" for line in lines)


def _get(port: int, path: str, headers: dict[str, str]) -> http.client.HTTPResponse:
    """Send one GET to the child server without following a redirect; return the response."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    response.read()
    connection.close()
    return response


def _video_recipe(store_conn, link: str) -> int:
    """Save one of coach A's recipes with a video link in the test's store; return its ID."""
    oats = recipes.Ingredient(1001, "Oats, rolled", 80.0, 304.8, 10.6, 54.1, 5.2, 8.0)
    return recipes.save_recipe(
        store_conn,
        world.COACH_A,
        None,
        name="Oats",
        steps="Soak.",
        ingredients=(oats,),
        video_url=link,
    )


def test_the_video_redirect_on_a_real_server_writes_no_link_recipe_or_address(
    relationships, store_conn, tmp_path
):
    """A counted and an uncounted redirect and a 404: the logs hold their statuses only."""
    # An 11-character video ID made of the canary's letters, which the logs must not hold.
    link = "https://youtu.be/CANARYvid7f"
    recipe_id = _video_recipe(store_conn, link)
    path = f"{config.CHAT_MOUNT_PATH}{config.VIDEO_REDIRECT_PATH}/{recipe_id}"
    with _streamlit(tmp_path) as (port, logs):
        counted = _get(port, path, {"Sec-Fetch-Site": "same-origin"})
        uncounted = _get(port, path, {"Sec-Fetch-Site": "cross-site"})
        missing = _get(port, path + "9", {"Sec-Fetch-Site": "same-origin"})
        time.sleep(0.5)
    assert (counted.status, counted.getheader("location")) == (303, link)
    assert (uncounted.status, uncounted.getheader("location")) == (303, link)
    assert missing.status == 404
    lines = _no_data_in(logs, ("CANARYvid7f",))
    statuses = [line["status"] for line in lines if line["event"] == "video_redirect"]
    assert statuses == ["counted", "not_counted", "not_found"]


def test_a_video_redirect_error_is_logged_by_its_diagnostic_only(relationships, tmp_path):
    """A redirect whose store call fails with the canary: a fixed 500, no traceback, no canary."""
    path = f"{config.CHAT_MOUNT_PATH}{config.VIDEO_REDIRECT_PATH}/1"
    with _streamlit(tmp_path, broken=True) as (port, logs):
        response = _get(port, path, {"Sec-Fetch-Site": "same-origin"})
        time.sleep(0.5)
    assert response.status == 500 and response.getheader("location") is None
    lines = _no_data_in(logs, (CANARY,))
    assert any(line["event"] == "video_redirect_error" for line in lines)


def test_serve_py_mounts_the_chat_beside_app_py(tmp_path):
    """serve.py builds Streamlit's app for app.py with the chat mounted, on the pages' store."""
    # In a child process: building an st.App pins the process's script folder for config files.
    code = (
        "import serve; from src.realtime import server; from views import serving;"
        "routes = serve.app._user_routes;"
        "print(serve.app._script_path.name, [r.path for r in routes], server.mounted(),"
        " serve.app._user_lifespan is serving.quiet_library_logs)"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
    }
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == f"app.py ['{config.CHAT_MOUNT_PATH}'] True True"


def test_chat_routes_mount_the_chat_and_mark_the_process(monkeypatch):
    """The chat app is mounted at the mount path; mounted() turns true only then."""
    monkeypatch.setitem(chat_server._MOUNTED, "chat", False)
    assert chat_server.mounted() is False
    [route] = chat_server.chat_routes(store_path=lambda: config.STORE_PATH, port=lambda: 8501)
    assert isinstance(route, Mount) and route.path == config.CHAT_MOUNT_PATH
    assert chat_server.mounted() is True


def test_serve_py_is_found_by_streamlit_run_as_an_asgi_app():
    """`streamlit run serve.py` reads the file for `app = st.App(...)`: it must find it there."""
    from streamlit.web.server.app_discovery import discover_asgi_app

    found = discover_asgi_app(ROOT / "serve.py")
    assert found.is_asgi_app and found.app_name == "app"


def test_the_allowed_origins_follow_the_port_streamlit_serves(monkeypatch):
    """Both local hosts on the served port, plus the public origins; nothing else."""
    assert realtime_page.allowed_origins(8502) == {"http://localhost:8502", "http://127.0.0.1:8502"}
    monkeypatch.setattr(config, "CHAT_PUBLIC_ORIGINS", frozenset({"https://app.example"}))
    assert "https://app.example" in realtime_page.allowed_origins(8501)
    monkeypatch.setattr(serving.st, "get_option", lambda name: 8503)
    assert serving.serving_port() == 8503


def test_the_socket_reads_the_port_at_each_check_not_when_mounted(monkeypatch):
    """serve.py mounts before Streamlit binds: the origins must follow a port that moves later."""
    captured = {}

    def fake_create_app(store_path, origins):
        """Keep the origins callable the chat app would check each handshake against."""
        captured["origins"] = origins
        return object()

    monkeypatch.setattr(chat_server, "create_app", fake_create_app)
    current = [8501]
    chat_server.chat_routes(store_path=lambda: config.STORE_PATH, port=lambda: current[0])
    assert captured["origins"]() == realtime_page.allowed_origins(8501)
    current[0] = 8502  # 8501 was taken, and Streamlit moved on
    assert captured["origins"]() == realtime_page.allowed_origins(8502)


def test_uvicorn_s_loggers_write_only_warnings_through_the_json_formatter():
    """After uvicorn sets its loggers up, the lifespan hook routes them through the JSON handler."""
    # conftest's app_logger_is_reset puts the library loggers back after the test.
    import asyncio

    stream = io.StringIO()
    uvicorn.Config(lambda scope, receive, send: None)  # uvicorn's own logging config, at INFO
    observability.configure_logging(stream=stream)

    async def run_hook() -> None:
        """Enter and leave the lifespan hook."""
        async with serving.quiet_library_logs(None):
            pass

    asyncio.run(run_hook())
    for name in chat_server.LIBRARY_LOGGERS:
        library = logging.getLogger(name)
        assert library.level == logging.WARNING and library.propagate is False
        assert [getattr(h, "is_app_handler", False) for h in library.handlers] == [True]
    # A uvicorn handshake line at INFO is dropped; an error line keeps neither text nor traceback.
    logging.getLogger("uvicorn.error").info('%s - "WebSocket /ws" [accepted]', ("127.0.0.1", 5))
    try:
        raise RuntimeError(CANARY)
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application %s", CANARY)
    [line] = [json.loads(text) for text in stream.getvalue().splitlines()]
    assert line == {**line, "event": observability.UNNAMED_EVENT, "logger": "uvicorn.error"}
    assert CANARY not in stream.getvalue() and "127.0.0.1" not in stream.getvalue()


def test_a_config_parse_after_the_lifespan_hook_leaves_the_loggers_captured(monkeypatch, capsys):
    """Streamlit's config-parsed receivers run as a parse runs them: the loggers stay captured."""
    # conftest's app_logger_is_reset puts the library loggers back and removes the hook afterwards.
    import asyncio

    from streamlit import config as streamlit_config

    seen = []
    capture_again = serving._capture_again

    def spy() -> None:
        """Record uvicorn's logger as Streamlit's receiver left it, then capture again."""
        error_logger = logging.getLogger("uvicorn.error")
        seen.append((error_logger.level, error_logger.propagate, len(error_logger.handlers)))
        capture_again()

    monkeypatch.setattr(serving, "_capture_again", spy)
    stream = io.StringIO()
    uvicorn.Config(lambda scope, receive, send: None)  # uvicorn's own logging config, at INFO
    observability.configure_logging(stream=stream)

    async def run_hook() -> None:
        """Enter and leave the lifespan hook."""
        async with serving.quiet_library_logs(None):
            pass

    asyncio.run(run_hook())
    registered = serving._RECAPTURE["disconnect"]
    assert registered is not None
    # The public demo's call on the pages and a second start register no second receiver.
    serving.quiet_library_logs_on_pages()
    asyncio.run(run_hook())
    assert serving._RECAPTURE["disconnect"] is registered
    capsys.readouterr()
    streamlit_config._on_config_parsed.send()  # what Streamlit's parse calls when it is done
    # Streamlit's own receiver ran first and gave uvicorn's logger its console handler at INFO;
    # the hook ran once, right after it.
    [(level, propagate, handlers)] = seen
    assert level == logging.INFO and propagate is False and handlers == 2
    for name in chat_server.LIBRARY_LOGGERS:
        library = logging.getLogger(name)
        assert library.level == logging.WARNING and library.propagate is False, name
        assert [getattr(h, "is_app_handler", False) for h in library.handlers] == [True], name
    logging.getLogger("uvicorn.error").info('%s - "WebSocket /ws" [accepted]', ("127.0.0.1", 5))
    written = capsys.readouterr()
    assert stream.getvalue() == "" and written.err == "" and written.out == ""


def test_during_a_config_parse_the_level_filter_drops_an_address_line(capsys):
    """Streamlit's parse without the capture after it: INFO lines with an address write nothing."""
    # conftest's app_logger_is_reset puts the library loggers back and removes the filters.
    from streamlit import logger as streamlit_logger

    address = ("203.0.113.79", 50179)  # a documentation address, as a canary
    stream = io.StringIO()
    uvicorn.Config(lambda scope, receive, send: None)  # uvicorn's own logging config, at INFO
    observability.configure_logging(stream=stream)
    # A child logger of the web socket library, made before the capture as using the library makes
    # it; a filter on its parent alone would not see its records.
    child = logging.getLogger("websockets.server")
    observability.capture_library_logs(chat_server.LIBRARY_LOGGERS)
    capsys.readouterr()
    try:
        # The three steps of Streamlit's own receiver on a config parse, with no capture after it:
        # the window between Streamlit's receiver and the app's hook, held open.
        streamlit_logger.set_log_level("INFO")
        streamlit_logger.update_formatter()
        streamlit_logger.init_uvicorn_logs()
        error_logger = logging.getLogger("uvicorn.error")
        assert error_logger.getEffectiveLevel() == logging.INFO
        assert len(error_logger.handlers) == 2  # the app's JSON handler and Streamlit's console
        assert child.getEffectiveLevel() == logging.INFO
        error_logger.info('%s - "WebSocket %s" [accepted]', address, "/_stcore/stream")
        child.info("connection open from %s", address)
        written = capsys.readouterr()
        assert stream.getvalue() == "" and written.err == "" and written.out == ""
        # A warning still reaches the JSON handler, as a line with no text; in the window,
        # Streamlit's console handler writes it too, as the library wrote it (a known limit in
        # docs/SECURITY.md, which the re-capture hook ends).
        error_logger.warning("closing %s", address)
        [line] = [json.loads(text) for text in stream.getvalue().splitlines()]
        assert line == {**line, "event": observability.UNNAMED_EVENT, "logger": "uvicorn.error"}
        assert address[0] not in stream.getvalue()
        assert f"closing {address}" in capsys.readouterr().err
    finally:
        # Streamlit's console handlers write to the stream the test captured: give them stderr.
        with capsys.disabled():
            streamlit_logger.update_formatter()


@pytest.mark.parametrize("recapture", [True, False], ids=["with_hook", "without_hook"])
def test_a_config_parse_on_the_wrapper_brings_no_client_address_back(
    relationships, tmp_path, recapture
):
    """Streamlit's socket, a config parse, then both sockets: no client's port in any line."""
    # Without the hook (T11.79) the loggers stay as Streamlit's parse left them (its console
    # handler at INFO), as in the window before the hook runs: only the level filter keeps the
    # accept lines out.
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

    from tests.test_public_demo_logs import (
        CONFIG,
        STREAM,
        _config_parsed_again,
        _holds_port,
        _run_script,
    )

    config_file = tmp_path / ".streamlit" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(CONFIG, encoding="utf-8")
    finished = (ForwardMsg.FINISHED_SUCCESSFULLY, ForwardMsg.FINISHED_EARLY_FOR_RERUN)
    thread = relationships[world.SHARED]
    client_ports = []
    with _streamlit(tmp_path, recapture=recapture) as (port, logs):
        with connect(f"ws://127.0.0.1:{port}{STREAM}") as first:
            client_ports.append(first.local_address[1])
            assert _run_script(first) in finished
        _config_parsed_again(port, config_file)
        with connect(f"ws://127.0.0.1:{port}{STREAM}") as second:
            client_ports.append(second.local_address[1])
            assert _run_script(second) in finished
            with connect(_url(port), origin=_origin(port)) as chat:
                client_ports.append(chat.local_address[1])
                chat.send(_auth(world.SHARED, thread))
                _until_ready(chat)
        time.sleep(0.5)  # the child writes its last lines (the sockets' close)
    text = logs["stderr"].read_text(encoding="utf-8") + logs["stdout"].read_text(encoding="utf-8")
    assert "[accepted]" not in text
    for number in client_ports:
        assert not _holds_port(text, number), number


def test_reading_the_secret_outside_streamlit_writes_nothing_to_stderr(tmp_path):
    """No secrets.toml, the secret in the environment: read with no Streamlit warning printed."""
    # In a fresh process whose working folder and home have no .streamlit/, as a script would.
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        config.CHAT_TOKEN_SECRET_ENV_NAME: SECRET,
    }
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "from src import config; print(config.chat_token_secret() is not None)",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0 and done.stdout.strip() == "True"
    assert done.stderr == ""
