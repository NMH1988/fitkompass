"""The public demo's gate, banner and per-session stores on the pages (T11.56)."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import config, demo, i18n, llm, tracing
from src.realtime import server as realtime_server
from tests.fakes import patch_config
from tests.test_app_account import APP, FakeUser
from views import messages as messages_view
from views import navigation, resources, today

pytestmark = pytest.mark.usefixtures("no_env_key")

TIMEOUT = 60
SAM = demo.SHARING_GYMER.id


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """Start every test with no cached store, session stores or client, as a new process would."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _as_session(monkeypatch, session_id: str) -> None:
    """Make the next runs belong to this browser session (AppTest gives every test one ID)."""
    monkeypatch.setattr(resources, "_session_id", lambda: session_id)


def _app(monkeypatch, *, public=True, language="en", **secrets) -> AppTest:
    """Run app.py once in demo mode (public unless asked) with these extra secrets."""
    monkeypatch.setattr("streamlit.user", FakeUser())
    at = AppTest.from_file(str(APP))
    at.secrets["DEMO_MODE"] = True
    if public:
        at.secrets["PUBLIC_DEMO"] = True
    for name, value in secrets.items():
        at.secrets[name] = value
    at.session_state[i18n.SESSION_KEY] = language
    return at.run(timeout=TIMEOUT)


def _as_sam(at: AppTest, url_path: str) -> AppTest:
    """Pick Sam in the demo and open the page at this URL path."""
    at.selectbox(key="demo_user_start").set_value(SAM).run(timeout=TIMEOUT)
    at._page_hash = calc_hash(url_path)
    return at.run(timeout=TIMEOUT)


def _alerts(at: AppTest, kind: str) -> str:
    """Return the text of the page's alerts of this kind."""
    return "\n".join(str(item.value) for item in getattr(at, kind))


def _banner(language: str) -> str:
    """Return the public demo's banner in this language."""
    hours = config.PUBLIC_DEMO_SESSION_TTL_SECONDS // 3600
    return i18n.t("demo.public_banner", language, hours=hours)


@pytest.mark.parametrize("name", config.SERVER_KEY_NAMES)
def test_a_key_on_the_server_stops_every_page(monkeypatch, name):
    """With any of the three keys in the secrets, the app shows one line and draws no page."""
    at = _app(monkeypatch, **{name: "sk-test-not-a-real-key"})
    assert not at.exception
    assert i18n.t("demo.public_closed", "en") in _alerts(at, "error")
    assert not [box for box in at.selectbox if box.key == "demo_user_start"]
    assert len(resources.public_sessions()) == 0  # no store was even made


@pytest.mark.parametrize("name", config.SERVER_KEY_NAMES)
def test_a_key_in_the_environment_stops_every_page_too(monkeypatch, name):
    """The same key in the host's environment fails closed in the same way."""
    monkeypatch.setenv(name, "sk-test-not-a-real-key")
    at = _app(monkeypatch)
    assert i18n.t("demo.public_closed", "en") in _alerts(at, "error")
    assert not [box for box in at.selectbox if box.key == "demo_user_start"]


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_page_shows_the_banner_in_the_page_s_language(monkeypatch, language):
    """The start page and a gymer's page show the banner; the old demo note is not shown."""
    at = _app(monkeypatch, language=language)
    assert _banner(language) in _alerts(at, "warning")
    # The start page says nothing is sent to a model, not the ordinary demo's OpenRouter line.
    start = [m.value for m in at.markdown]
    assert i18n.t("start.public_demo", language) in start
    assert i18n.t("start.demo", language) not in start
    at = _as_sam(at, today.URL_PATH)
    assert not at.exception
    assert _banner(language) in _alerts(at, "warning")
    captions = "\n".join(c.value for c in at.caption)
    assert i18n.t("account.demo_note", language) not in captions


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_start_text_names_the_pages_buttons_and_users_it_sends_visitors_to(language):
    """The hint to switch Sam's consents on names labels the app really shows, in each language."""
    text = i18n.t("start.public_demo", language)
    for key in ("page.client_week", "page.messages", "coach_ai.turn_on", "client_notes.allow"):
        assert i18n.t(key, language) in text, key
    assert demo.SHARING_GYMER.display_name in text
    assert demo.COACH.display_name in text


def test_the_ordinary_demo_shows_no_banner(monkeypatch):
    """Without PUBLIC_DEMO, demo mode is as before: no banner, and the shared demo store."""
    at = _app(monkeypatch, public=False)
    assert _banner("en") not in _alerts(at, "warning")
    assert len(resources.public_sessions()) == 0


def test_two_sessions_never_see_each_other_s_writes(monkeypatch):
    """Sam's consent given in one session is not given in another session's store."""
    _as_session(monkeypatch, "visitor-a")
    first = _as_sam(_app(monkeypatch), messages_view.URL_PATH)
    first.button(key="drafts_give").click().run(timeout=TIMEOUT)
    assert not [b for b in first.button if b.key == "drafts_give"]
    _as_session(monkeypatch, "visitor-b")
    second = _as_sam(_app(monkeypatch), messages_view.URL_PATH)
    assert [b for b in second.button if b.key == "drafts_give"]
    assert len(resources.public_sessions()) == 2


def test_a_visitor_above_the_cap_is_told_to_come_back_later(monkeypatch):
    """With the cap reached, a new session shows the full line and draws no page."""
    monkeypatch.setattr(config, "PUBLIC_DEMO_MAX_SESSIONS", 1)
    _as_session(monkeypatch, "visitor-a")
    _app(monkeypatch)
    _as_session(monkeypatch, "visitor-b")
    at = _app(monkeypatch)
    assert i18n.t("demo.public_full", "en") in _alerts(at, "info")
    assert not [box for box in at.selectbox if box.key == "demo_user_start"]


def test_the_public_demo_never_opens_the_real_store(monkeypatch, tmp_path):
    """The session's store is a temporary one, never config.STORE_PATH or data/store/."""
    real = tmp_path / "real" / "store.sqlite3"
    monkeypatch.setattr(config, "STORE_PATH", real)
    _as_sam(_app(monkeypatch), today.URL_PATH)
    assert not real.parent.exists()


def test_the_photo_and_the_voice_note_are_not_offered(monkeypatch):
    """Sam's Today page has no photo or voice section in the public demo, and has one otherwise."""
    title = i18n.t("media.title", "en")
    public = _as_sam(_app(monkeypatch), today.URL_PATH)
    assert title not in "\n".join(m.value for m in public.markdown)
    st.cache_resource.clear()
    ordinary = _as_sam(_app(monkeypatch, public=False), today.URL_PATH)
    assert title in "\n".join(m.value for m in ordinary.markdown)


@pytest.fixture
def no_key_or_client(monkeypatch):
    """Make every key reader, model builder and tracer fail loudly, and record each call."""
    calls: list[str] = []

    def refuse(name: str):
        """Return a stand-in that records its name and fails."""

        def call(*args, **kwargs):
            """Record the call and fail it."""
            calls.append(name)
            raise AssertionError(f"{name} called in the public demo")

        return call

    for name in ("get_api_key", "get_food_api_key", "get_langsmith_api_key"):
        patch_config(monkeypatch, name, refuse(name))
    monkeypatch.setattr(llm, "build_chat_model", refuse("build_chat_model"))
    monkeypatch.setattr(llm, "build_embeddings", refuse("build_embeddings"))
    monkeypatch.setattr(tracing, "build_client", refuse("tracing.build_client"))
    monkeypatch.setattr(tracing, "build_demo_client", refuse("tracing.build_demo_client"))
    return calls


@pytest.mark.parametrize("user", [demo.COACH, demo.SHARING_GYMER], ids=["coach", "gymer"])
def test_no_page_reads_a_key_or_builds_a_client(monkeypatch, no_key_or_client, user):
    """Every page of the role opens in the public demo with no key read and no client built."""
    at = _app(monkeypatch)
    at = at.selectbox(key="demo_user_start").set_value(user.id).run(timeout=TIMEOUT)
    for page in navigation.PAGES_BY_ROLE[user.role]:
        at._page_hash = calc_hash(page)
        at = at.run(timeout=TIMEOUT)
        assert not at.exception, page
        assert not at.error, page
    assert no_key_or_client == []


def test_public_demo_without_demo_mode_starts_no_page(monkeypatch):
    """PUBLIC_DEMO with demo mode off never falls back to the ordinary app, key or not."""
    monkeypatch.setattr("streamlit.user", FakeUser())
    at = AppTest.from_file(str(APP))
    at.secrets["PUBLIC_DEMO"] = True
    at.session_state[i18n.SESSION_KEY] = "en"
    at.run(timeout=TIMEOUT)
    assert i18n.t("demo.public_misconfigured", "en") in _alerts(at, "error")
    assert not at.chat_input
    assert not [box for box in at.selectbox if box.key == "demo_user_start"]


def test_public_demo_with_sign_in_configured_starts_no_page(monkeypatch):
    """An [auth] section turns demo mode off, so the public demo refuses to start."""
    patch_config(monkeypatch, "auth_configured", lambda: True)
    at = _app(monkeypatch)
    assert i18n.t("demo.public_misconfigured", "en") in _alerts(at, "error")
    assert not [box for box in at.selectbox if box.key == "demo_user_start"]


def test_public_demo_under_the_chat_server_starts_no_page(monkeypatch):
    """Run through serve.py (the chat socket mounted), the public demo refuses to start."""
    monkeypatch.setattr(realtime_server, "mounted", lambda: True)
    at = _app(monkeypatch)
    assert i18n.t("demo.public_misconfigured", "en") in _alerts(at, "error")
    assert not [box for box in at.selectbox if box.key == "demo_user_start"]
