"""The API under a real uvicorn writes no client address, path or ID (T12.3).

FastAPI's TestClient never runs uvicorn's own code, which writes the access line (the client's
address and the request line, whose path carries thread and run IDs) and the traceback of an
uncaught error. These tests run `python -m src.api`'s `main()` in a child process, through a small
wrapper that can make the health check fail with the canary in its message, bound to 127.0.0.1 on
a free port, and read every line the child writes. The child's working folder and home are a
temporary folder, so it reads no secrets file of the repo, and it runs in demo mode, so it opens no
store.
"""

import http.client
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from src import config, observability
from tests.test_realtime_server import _free_port

ROOT = Path(__file__).resolve().parent.parent
CANARY = "CANARY-api-path-41d2"
THREAD_ID = "8813377"
RUN_ID = "run-6f0c2a9e1d"
# The child: the API's own main(), with the health check broken when the test asks.
WRAPPER = """
import os
import sys

from src.services import health

if os.environ.get("FITKOMPASS_TEST_BROKEN"):
    def broken(store_path):
        \"\"\"Fail the health check with the canary in the error's message.\"\"\"
        raise RuntimeError("cannot check " + os.environ["FITKOMPASS_TEST_CANARY"])
    health.store_ready = broken

from src.api.__main__ import main

main(sys.argv[1:])
"""


def _request(port: int, method: str, path: str, *, host: str | None = None, body: bytes = b""):
    """Send one request with http.client (any Host, any path); return the status and our port."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        headers = {"Host": host or f"127.0.0.1:{port}"}
        connection.request(method, path, body=body or None, headers=headers)
        answer = connection.getresponse()
        answer.read()
        return answer.status, connection.sock.getsockname()[1] if connection.sock else None
    finally:
        connection.close()


@contextmanager
def _api(tmp_path: Path, *, broken: bool = False):
    """Run the API in a child process on a free port; yield the port and its two output files."""
    wrapper = tmp_path / "api_wrapper.py"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        config.DEMO_MODE_NAME: "true",
        "FITKOMPASS_TEST_CANARY": CANARY,
    }
    for name in ("FITKOMPASS_TEST_BROKEN", config.API_DOCS_FLAG_NAME, config.PUBLIC_DEMO_NAME):
        env.pop(name, None)
    if broken:
        env["FITKOMPASS_TEST_BROKEN"] = "1"
    out, err = tmp_path / "stdout.txt", tmp_path / "stderr.txt"
    command = [sys.executable, str(wrapper), "--port", str(port)]
    with out.open("w", encoding="utf-8") as stdout, err.open("w", encoding="utf-8") as stderr:
        child = subprocess.Popen(command, cwd=tmp_path, env=env, stdout=stdout, stderr=stderr)
        try:
            deadline = time.monotonic() + 60
            while True:
                assert child.poll() is None, err.read_text(encoding="utf-8")[-2000:]
                assert time.monotonic() < deadline, "the API did not start"
                try:
                    _request(port, "GET", config.API_PREFIX + "/health")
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


def _lines(logs: dict, forbidden: tuple[str, ...]) -> list[dict]:
    """Assert no output holds a forbidden value or a traceback; return the JSON lines on stderr."""
    out = logs["stdout"].read_text(encoding="utf-8")
    err = logs["stderr"].read_text(encoding="utf-8")
    for value in forbidden:
        assert value not in out and value not in err, value
    assert "Traceback" not in err and "Uvicorn running" not in err and out == ""
    lines = [json.loads(text) for text in err.splitlines() if text.strip()]
    for line in lines:
        assert set(line) <= {"ts", "level", "logger", "event"} | observability.ALLOWED_FIELDS
    return lines


def test_no_line_the_api_writes_holds_an_address_a_path_or_an_id(tmp_path):
    """Served, refused and missing requests: no client address, path, thread or run ID."""
    client_ports = []
    with _api(tmp_path) as (port, logs):
        prefix = config.API_PREFIX
        for method, path, host, body in (
            ("GET", f"{prefix}/health", None, b""),
            ("GET", f"{prefix}/messages/threads/{THREAD_ID}/{CANARY}?q={CANARY}", None, b""),
            ("GET", f"{prefix}/drafts/replies/runs/{RUN_ID}", None, b""),
            ("POST", f"{prefix}/health", None, CANARY.encode()),
            ("GET", f"{prefix}/health", f"{CANARY}.example", b""),
            ("POST", f"{prefix}/{CANARY}", None, b"x" * (config.API_MAX_BODY_BYTES + 1)),
        ):
            status, client_port = _request(port, method, path, host=host, body=body)
            assert status in {200, 400, 404, 405, 413}, (path, status)
            client_ports.append(client_port)
        time.sleep(0.5)  # the child writes its last lines
    forbidden = (CANARY, THREAD_ID, RUN_ID, "127.0.0.1", "/api/v1", "GET ", "POST ")
    lines = _lines(logs, forbidden + tuple(f":{number}" for number in client_ports if number))
    assert all(line["level"] in {"WARNING", "ERROR", "CRITICAL"} for line in lines), lines


def test_an_error_under_uvicorn_is_one_api_error_line_with_its_diagnostic(tmp_path):
    """The health check raising with the canary: a 500, and only the api_error line about it."""
    with _api(tmp_path, broken=True) as (port, logs):
        status, client_port = _request(port, "GET", f"{config.API_PREFIX}/health?run={RUN_ID}")
        assert status == 500
        time.sleep(0.5)
    lines = _lines(logs, (CANARY, RUN_ID, "127.0.0.1", f":{client_port}"))
    errors = [line for line in lines if line["event"] == "api_error"]
    assert len(errors) >= 1  # the probe while starting also failed
    assert {line["diagnostic"] for line in errors} == {"RuntimeError in __main__.broken"}
    assert [line for line in lines if line["event"] != "api_error"] == []
