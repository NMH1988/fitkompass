"""Tests for the video button's counting redirect (T11.11, D28, AC-52) on the chat app.

The redirect sends the browser only to the link stored on the recipe (no open redirect), counts a
request only when its `Sec-Fetch-Site` is `same-origin`, `same-site` or `none`, and redirects every
other one uncounted; an unknown recipe or any other target is a 404; an error is a fixed answer with
its diagnostic only in the log. FastAPI's TestClient runs the app on the test's own store file.
"""

import io
import json

import pytest
from fastapi.testclient import TestClient

from src import config, observability
from src.realtime import app as chat_app
from src.store import recipes, video_clicks
from tests import store_world as world

LINK = "https://www.youtube.com/watch?v=abcDEF12345"
OATS = recipes.Ingredient(1001, "Oats, rolled", 80.0, 304.8, 10.6, 54.1, 5.2, 8.0)
CANARY = "CANARY-video-9f3e"
# TestClient's own host: the allowed origin the requests' Host header must match.
ORIGIN = "http://testserver"


@pytest.fixture
def log_stream():
    """Send the app's JSON log lines to a buffer the test reads."""
    stream = io.StringIO()
    observability.configure_logging(stream=stream)
    return stream


@pytest.fixture
def recipe_id(store_conn):
    """Build the made-up world and save one of coach A's recipes with a video link."""
    world.build(store_conn)
    return recipes.save_recipe(
        store_conn,
        world.COACH_A,
        None,
        name="Overnight oats",
        steps="Mix and soak.",
        ingredients=(OATS,),
        video_url=LINK,
    )


@pytest.fixture
def client(recipe_id, log_stream):
    """Yield a TestClient on the chat app with the test's store file; redirects not followed."""
    app = chat_app.create_app(lambda: config.STORE_PATH, lambda: frozenset({ORIGIN}))
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


def _path(recipe: object) -> str:
    """Return the redirect's path inside the chat app for a recipe ID as text."""
    return f"{config.VIDEO_REDIRECT_PATH}/{recipe}"


def _clicks(store_conn) -> int:
    """Return coach A's total click count."""
    return sum(video_clicks.click_counts(store_conn, world.COACH_A).values())


def _lines(log_stream) -> list[dict]:
    """Return the JSON log lines written so far."""
    return [json.loads(line) for line in log_stream.getvalue().splitlines() if line]


@pytest.mark.parametrize(
    ("fetch_site", "counted"),
    [
        ("same-origin", True),
        ("same-site", True),
        ("none", True),
        ("cross-site", False),
        (None, False),  # an older browser sends no header
        ("Same-Origin", False),  # malformed: the values are lowercase
        ("same-origin, same-origin", False),
    ],
)
def test_every_request_is_redirected_to_the_stored_link_and_counted_only_from_the_app(
    client, store_conn, recipe_id, fetch_site, counted
):
    """Each header value gets the stored link; only the app's own and typed requests count."""
    headers = {} if fetch_site is None else {"sec-fetch-site": fetch_site}
    response = client.get(_path(recipe_id), headers=headers)
    assert response.status_code == 303
    assert response.headers["location"] == LINK
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert _clicks(store_conn) == (1 if counted else 0)


@pytest.mark.parametrize(
    "target",
    [
        "999",
        "0",
        "-1",
        "1.0",
        "abc",
        "１",  # a full-width digit
        "1" * 19,
        "https:%2F%2Fexample.org",
    ],
)
def test_an_unknown_recipe_or_any_other_target_is_a_404(client, store_conn, target):
    """Nothing but a stored recipe's ID redirects, and only to that recipe's own link."""
    response = client.get(_path(target), headers={"sec-fetch-site": "same-origin"})
    assert response.status_code == 404
    assert "location" not in response.headers
    assert _clicks(store_conn) == 0


def test_an_open_redirect_attempt_goes_nowhere_else(client, recipe_id):
    """A target or next parameter, or a path to another URL, never changes where it sends."""
    for path in (
        _path(recipe_id) + "?url=https://example.org",
        _path(recipe_id) + "/https://example.org",
        config.VIDEO_REDIRECT_PATH + "/https://example.org",
        config.VIDEO_REDIRECT_PATH + "//example.org",
    ):
        response = client.get(path)
        assert response.headers.get("location") in (None, LINK), path


@pytest.mark.parametrize("host", ["rebound.example", "testserver:8501", "127.0.0.1"])
def test_a_request_for_another_host_is_a_404_and_reads_nothing(client, store_conn, recipe_id, host):
    """A page that rebinds its own name to this machine sends that name: no redirect, no count."""
    response = client.get(_path(recipe_id), headers={"host": host, "sec-fetch-site": "same-origin"})
    assert response.status_code == 404 and "location" not in response.headers
    assert _clicks(store_conn) == 0


def test_a_recipe_without_a_link_is_a_404(client, store_conn):
    """A recipe whose newest version has no video link redirects nowhere."""
    plain = recipes.save_recipe(
        store_conn, world.COACH_A, None, name="Plain", steps="Cook.", ingredients=(OATS,)
    )
    assert client.get(_path(plain)).status_code == 404
    assert _clicks(store_conn) == 0


def test_only_get_is_served(client, store_conn, recipe_id):
    """A POST (another site's form, say) neither redirects nor counts."""
    assert (
        client.post(_path(recipe_id), headers={"sec-fetch-site": "same-origin"}).status_code == 405
    )
    assert _clicks(store_conn) == 0


def test_a_redirect_that_raises_answers_a_fixed_error_and_logs_the_diagnostic_only(
    client, store_conn, recipe_id, log_stream, monkeypatch
):
    """An error inside the redirect is a plain 500 with fixed text; its message is never logged."""

    def broken(*args, **kwargs):
        """Fail with the canary in the error's message."""
        raise RuntimeError("cannot open " + CANARY)

    monkeypatch.setattr(video_clicks, "open_video", broken)
    response = client.get(_path(recipe_id), headers={"sec-fetch-site": "same-origin"})
    assert (response.status_code, response.text) == (500, "error")
    assert "location" not in response.headers
    assert CANARY not in log_stream.getvalue()
    events = [line["event"] for line in _lines(log_stream)]
    assert "video_redirect_error" in events


def test_the_log_holds_the_status_only(client, recipe_id, log_stream):
    """A redirect's line names its status: never the recipe, the link or the client."""
    client.get(_path(recipe_id), headers={"sec-fetch-site": "same-origin"})
    client.get(_path(recipe_id), headers={"sec-fetch-site": "cross-site"})
    client.get(_path(999))
    statuses = [line["status"] for line in _lines(log_stream) if line["event"] == "video_redirect"]
    assert statuses == ["counted", "not_counted", "not_found"]
    text = log_stream.getvalue()
    assert "youtube" not in text and "testclient" not in text
