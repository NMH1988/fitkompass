"""Tests for the API's foundation (T12.3): the health endpoint, the errors, the headers, the limits.

FastAPI's TestClient runs the app in this process, the guard (`src/api/security.py`) included;
`tests/test_api_server.py` runs it under uvicorn for what only a real server writes. A test adds
its own routes to a fresh app (an echo with a body model, one that raises), as the API has no
endpoint with a body yet.
"""

import io
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import Field

from src import config, observability
from src.api import deps
from src.api.app import create_app
from src.api.schemas import ApiModel
from tests.fakes import TEST_STORE_KEY

BASE = f"http://127.0.0.1:{config.API_PORT}"
V1 = config.API_PREFIX
CANARY = "CANARY-api-5b8e"


class Echo(ApiModel):
    """A test request body: a short name and a count in range."""

    name: str = Field(max_length=10)
    count: int = Field(ge=0, le=5)


def _app(tmp_path, *, docs: bool = False):
    """Return the API with a test store and two test routes: an echo and an error."""
    app = create_app(docs=docs)
    app.dependency_overrides[deps.store_path] = lambda: tmp_path / "store.sqlite3"

    @app.post(V1 + "/test/echo", operation_id="testEcho")
    def echo(body: Echo) -> Echo:
        """Return the body as it came."""
        return body

    @app.get(V1 + "/test/boom/{thread_id}", operation_id="testBoom")
    def boom(thread_id: str) -> dict:
        """Fail with the canary in the error's message."""
        raise RuntimeError(f"{CANARY} {thread_id}")

    return app


@pytest.fixture
def log():
    """Return the stream the app's JSON log lines are written to during the test."""
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    return stream


@pytest.fixture
def client(tmp_path, log):
    """Return a client of the API on its own port, with the server's lifespan run."""
    with TestClient(_app(tmp_path), base_url=BASE, raise_server_exceptions=False) as test_client:
        yield test_client


def test_health_answers_ok_and_opens_the_store_in_wal(client, tmp_path):
    """GET /api/v1/health is ok; the store file now exists, in write-ahead log mode."""
    answer = client.get(V1 + "/health")
    assert answer.status_code == 200 and answer.json() == {"status": "ok"}
    with open(tmp_path / "store.sqlite3", "rb") as stored:
        assert stored.read(20)[18:20] == b"\x02\x02"  # the header's read and write versions: WAL


def test_health_in_demo_mode_opens_no_store(tmp_path, log, monkeypatch):
    """In demo mode the API shares no store with the pages: no file is made, health is ok."""
    monkeypatch.setattr(config, "STORE_PATH", tmp_path / "real.sqlite3")
    monkeypatch.setenv(config.DEMO_MODE_NAME, "true")
    app = create_app()
    with TestClient(app, base_url=BASE) as test_client:
        assert test_client.get(V1 + "/health").json() == {"status": "ok"}
    assert not (tmp_path / "real.sqlite3").exists()
    monkeypatch.delenv(config.DEMO_MODE_NAME)
    assert deps.store_path() == tmp_path / "real.sqlite3"


def test_health_answers_503_when_the_store_cannot_open(tmp_path, log):
    """A store that cannot be opened: 503 with its code, and a log line with no path."""
    app = _app(tmp_path)
    blocked = tmp_path / "a-file"
    blocked.write_text("not a folder", encoding="utf-8")
    app.dependency_overrides[deps.store_path] = lambda: blocked / "store.sqlite3"
    with TestClient(app, base_url=BASE) as test_client:
        answer = test_client.get(V1 + "/health")
    assert answer.status_code == 503
    assert answer.json() == {"error": {"code": "store_unavailable"}}
    assert str(tmp_path) not in log.getvalue() and "store_unavailable" in log.getvalue()


def test_health_needs_the_real_stores_key(log, monkeypatch, file_secrets):
    """The pages' store opens only with its key (T11.77): 503 without it, ok from secrets.toml."""
    monkeypatch.delenv(config.STORE_KEY_ENV_NAME, raising=False)
    monkeypatch.delenv(config.DEMO_MODE_NAME, raising=False)
    file_secrets("")
    with TestClient(create_app(), base_url=BASE) as test_client:
        assert test_client.get(V1 + "/health").status_code == 503
        file_secrets(f'[{config.STORE_SECTION}]\n{config.STORE_KEY_NAME} = "{TEST_STORE_KEY}"\n')
        assert test_client.get(V1 + "/health").json() == {"status": "ok"}
    assert TEST_STORE_KEY not in log.getvalue()


def test_an_unknown_path_and_a_wrong_method_get_fixed_bodies(client):
    """A 404 and a 405 answer their code only; the path sent is not echoed."""
    missing = client.get(V1 + f"/threads/{CANARY}")
    assert missing.status_code == 404
    assert missing.json() == {"error": {"code": "not_found"}}
    wrong = client.post(V1 + "/health")
    assert wrong.status_code == 405
    assert wrong.json() == {"error": {"code": "method_not_allowed"}}
    assert wrong.headers["allow"] == "GET"
    assert CANARY not in missing.text


def test_an_invalid_body_names_its_fields_and_never_their_values(client):
    """422: the fields by place and type; neither the values nor an unknown field's name."""
    answer = client.post(
        V1 + "/test/echo",
        json={"name": CANARY * 3, "count": 99, f"extra-{CANARY}": CANARY},
    )
    assert answer.status_code == 422
    assert answer.json() == {
        "error": {
            "code": "invalid_request",
            "fields": [
                {"field": "body.name", "type": "string_too_long"},
                {"field": "body.count", "type": "less_than_equal"},
                {"field": "body", "type": "extra_forbidden"},
            ],
        }
    }
    assert CANARY not in answer.text


def test_a_body_that_is_not_json_is_refused_without_quoting_it(client):
    """Broken JSON: 422 with the body's place, never its text."""
    broken = f'{{"name": "{CANARY}"'
    answer = client.post(
        V1 + "/test/echo", content=broken, headers={"content-type": "application/json"}
    )
    assert answer.status_code == 422 and CANARY not in answer.text
    assert answer.json()["error"]["code"] == "invalid_request"


def test_an_unexpected_error_logs_its_diagnostic_only_and_answers_500(client, log):
    """An error nothing caught: one api_error line with the diagnostic, a fixed 500 body."""
    answer = client.get(V1 + f"/test/boom/{CANARY}-thread")
    assert answer.status_code == 500
    assert answer.json() == {"error": {"code": "internal_error"}}
    assert CANARY not in answer.text
    lines = [json.loads(line) for line in log.getvalue().splitlines()]
    [line] = [line for line in lines if line["event"] == "api_error"]
    assert line["level"] == "ERROR"
    diagnostic = line["diagnostic"]
    assert diagnostic.startswith("RuntimeError in ") and diagnostic.endswith(".boom")
    assert CANARY not in log.getvalue() and "Traceback" not in log.getvalue()


def test_every_answer_carries_the_security_headers(client):
    """An ok answer, a refusal and a 500 all carry section 7.3's headers and no-store."""
    big = b"x" * (config.API_MAX_BODY_BYTES + 1)
    for answer in (
        client.get(V1 + "/health"),
        client.get(V1 + "/nowhere"),
        client.post(V1 + "/health"),
        client.post(V1 + "/test/echo", json={"name": 1}),
        client.post(V1 + "/test/echo", content=big, headers={"content-type": "application/json"}),
        client.get(V1 + "/test/boom/x"),
        client.get(V1 + "/health", headers={"host": "evil.example"}),
    ):
        for name, value in config.API_SECURITY_HEADERS:
            assert answer.headers[name] == value, (answer.status_code, name)
    assert "camera=(self)" in config.API_PERMISSIONS_POLICY
    assert "geolocation=()" in config.API_PERMISSIONS_POLICY


def test_the_guard_is_the_outermost_middleware():
    """A middleware added outside the guard would answer before the Host check, without headers."""
    from src.api.security import ApiGuard

    middleware = create_app(docs=False).user_middleware
    assert middleware and middleware[0].cls is ApiGuard


def test_a_preflight_from_a_foreign_host_gets_400_with_the_headers(client):
    """An OPTIONS request is guarded like any other: refused by Host, with every header."""
    answer = client.options(V1 + "/health", headers={"host": "evil.example"})
    assert answer.status_code == 400 and answer.json() == {"error": {"code": "bad_host"}}
    for name, value in config.API_SECURITY_HEADERS:
        assert answer.headers[name] == value


def test_a_body_over_the_limit_is_refused_declared_or_streamed(client, monkeypatch):
    """A declared size over the limit and a body that grows past it both get 413."""
    big = b'{"name": "' + b"x" * (config.API_MAX_BODY_BYTES + 1) + b'", "count": 1}'
    declared = client.post(
        V1 + "/test/echo", content=big, headers={"content-type": "application/json"}
    )
    assert declared.status_code == 413
    assert declared.json() == {"error": {"code": "body_too_large"}}

    def chunks():
        """Send the body in pieces, with no declared length."""
        yield big[:1000]
        yield big[1000:]

    streamed = client.post(
        V1 + "/test/echo", content=chunks(), headers={"content-type": "application/json"}
    )
    assert streamed.status_code == 413
    assert streamed.json() == {"error": {"code": "body_too_large"}}
    within = client.post(V1 + "/test/echo", json={"name": "ok", "count": 1})
    assert within.status_code == 200 and within.json() == {"name": "ok", "count": 1}


def test_a_broken_content_length_is_refused(client):
    """A Content-Length that is not a number: 400, before the body is read."""
    answer = client.post(
        V1 + "/test/echo", content=b"{}", headers={"content-length": "-1", "content-type": "x"}
    )
    assert answer.status_code == 400 and answer.json() == {"error": {"code": "bad_request"}}


@pytest.mark.parametrize(
    "host", ["evil.example", "localhost:8501", "127.0.0.1", "127.0.0.1:8000.evil.example", ""]
)
def test_a_foreign_host_is_refused_before_any_route_runs(client, host):
    """Only the local hosts on the API's own port: a rebound name or another port gets 400."""
    answer = client.get(V1 + "/health", headers={"host": host})
    assert answer.status_code == 400 and answer.json() == {"error": {"code": "bad_host"}}


def test_both_local_hosts_and_a_public_origin_are_answered(tmp_path, log, monkeypatch):
    """localhost and 127.0.0.1 on the API's port, and a public origin's host, reach the routes."""
    monkeypatch.setattr(config, "CHAT_PUBLIC_ORIGINS", frozenset({"https://app.example"}))
    with TestClient(_app(tmp_path), base_url=BASE) as test_client:
        for host in (f"localhost:{config.API_PORT}", f"127.0.0.1:{config.API_PORT}", "app.example"):
            assert test_client.get(V1 + "/health", headers={"host": host}).status_code == 200


def test_the_openapi_document_and_the_docs_pages_are_off_by_default(client):
    """No /openapi.json, /docs or /redoc without the development flag."""
    for path in ("/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404, path


def test_the_development_flag_serves_the_openapi_document_only(tmp_path, log, monkeypatch):
    """With FITKOMPASS_API_DOCS: /openapi.json is served; /docs never (it loads a CDN script)."""
    monkeypatch.setenv(config.API_DOCS_FLAG_NAME, "true")
    with TestClient(create_app(), base_url=BASE) as test_client:
        document = test_client.get("/openapi.json")
        assert document.status_code == 200
        assert "getHealth" in document.text
        assert test_client.get("/docs").status_code == 404
