"""A visitor's own OpenRouter key in the public demo: kept per session, never shown (T11.56)."""

import logging

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src import coach_thread, config, dishes, drafting, i18n, llm, media, note_drafting, replay
from tests.fakes import ScriptedTranslator
from tests.test_app_public_demo import _app, _as_sam, _as_session
from tests.test_llm import Recorder, no_sleep  # noqa: F401 (no_sleep is a fixture)
from views import messages as messages_view
from views import public_demo, resources

pytestmark = pytest.mark.usefixtures("no_env_key")

# An obvious fake, so a hit in any output is this test's key and nothing else.
CANARY = "sk-or-v1-canary-visitor-key-0123456789"
TIMEOUT = 60


@pytest.fixture(autouse=True)
def fresh():
    """Start every test with no cached store, session, key or client, as a new process would."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _protos(node) -> list[str]:
    """Return the text of every element drawn under this node of the page."""
    found = []
    proto = getattr(node, "proto", None)
    if proto is not None:
        found.append(str(proto))
    for child in getattr(node, "children", {}).values():
        found.extend(_protos(child))
    return found


def _page_text(at: AppTest) -> str:
    """Return everything the page drew, in both the main area and the sidebar."""
    return "\n".join(_protos(at._tree))


def _session_values(at: AppTest) -> str:
    """Return the session state's values as text (widget values included)."""
    return repr(at.session_state._state.filtered_state)


def _submit_key(at: AppTest, text: str) -> AppTest:
    """Paste this text into the key box and press its button."""
    at.text_input(key=public_demo.KEY_FIELD).input(text)
    [button] = [b for b in at.button if b.label == i18n.t("demo.key_use", "en")]
    button.click()
    return at.run(timeout=TIMEOUT)


def _sam_with_key(monkeypatch, url_path: str = messages_view.URL_PATH) -> AppTest:
    """Open Sam's page in the public demo as session "visitor-a" and give the canary key."""
    _as_session(monkeypatch, "visitor-a")
    at = _as_sam(_app(monkeypatch), url_path)
    return _submit_key(at, CANARY)


def test_the_key_box_is_offered_only_in_the_public_demo(monkeypatch):
    """The public demo's sidebar has the key box; the ordinary demo has none."""
    public = _as_sam(_app(monkeypatch), messages_view.URL_PATH)
    assert [f for f in public.text_input if f.key == public_demo.KEY_FIELD]
    st.cache_resource.clear()
    ordinary = _as_sam(_app(monkeypatch, public=False), messages_view.URL_PATH)
    assert not [f for f in ordinary.text_input if f.key == public_demo.KEY_FIELD]


def test_a_pasted_key_is_kept_for_the_session_only_and_never_shown(monkeypatch, capfd, caplog):
    """The key leaves the field at once, is never drawn or logged, and Forget removes it."""
    caplog.set_level(logging.DEBUG)
    at = _sam_with_key(monkeypatch)
    assert not at.exception
    assert resources.public_sessions().key_for("visitor-a") == CANARY
    assert resources.public_sessions().key_for("visitor-b") is None
    assert i18n.t("demo.key_in_use", "en") in [c.value for c in at.caption]
    assert CANARY not in _page_text(at)
    assert CANARY not in _session_values(at)
    # With a key, the AI actions are live: no note that they are recorded examples.
    replay_note = i18n.t("demo.replay_note", "en", video=config.CAPSTONE_VIDEO_URL)
    assert replay_note.split(":")[0] not in "\n".join(c.value for c in at.caption)
    at.button(key="public_demo_forget_key").click()
    at = at.run(timeout=TIMEOUT)
    assert resources.public_sessions().key_for("visitor-a") is None
    assert [f for f in at.text_input if f.key == public_demo.KEY_FIELD]
    assert CANARY not in caplog.text
    assert CANARY not in "".join(capfd.readouterr())


@pytest.mark.parametrize("text", ["   ", "two words", "sk-" + "x" * config.VISITOR_KEY_MAX_CHARS])
def test_a_text_that_is_no_key_is_refused(monkeypatch, text):
    """A blank text, one with a space or one too long is refused and nothing is kept."""
    _as_session(monkeypatch, "visitor-a")
    at = _as_sam(_app(monkeypatch), messages_view.URL_PATH)
    at = _submit_key(at, text)
    assert i18n.t("demo.key_refused", "en") in [str(e.value) for e in at.error]
    assert resources.public_sessions().key_for("visitor-a") is None


def test_a_key_for_a_session_whose_store_is_gone_says_so(monkeypatch):
    """A key pasted after the session's store was deleted says the session expired, not "no key"."""
    _as_session(monkeypatch, "visitor-a")
    at = _as_sam(_app(monkeypatch), messages_view.URL_PATH)
    monkeypatch.setattr(resources, "keep_visitor_key", lambda key: False)
    at = _submit_key(at, CANARY)
    errors = [str(e.value) for e in at.error]
    assert i18n.t("demo.key_session_gone", "en") in errors
    assert i18n.t("demo.key_refused", "en") not in errors
    assert CANARY not in _page_text(at)


def test_a_rejected_visitor_key_names_the_visitor_s_key(monkeypatch, capfd, caplog):
    """A 401 on the visitor's key shows the visitor's wording; the builder got that key."""
    caplog.set_level(logging.DEBUG)
    keys = []

    def build(*, api_key=None):
        """Record the key the draft model is built with; the model rejects it."""
        keys.append(api_key)
        return ScriptedTranslator(plans=[llm.InvalidAPIKeyError(401)], model_name="fake")

    monkeypatch.setattr(drafting, "build_model", build)
    at = _sam_with_key(monkeypatch)
    at.button(key="drafts_give").click()
    at = at.run(timeout=TIMEOUT)
    at.button(key="drafts_start").click()
    at = at.run(timeout=TIMEOUT)
    assert not at.exception
    assert keys == [CANARY]
    errors = "\n".join(str(e.value) for e in at.error)
    assert i18n.t("llm.invalid_visitor_key", "en") in errors
    assert "secrets.toml" not in errors
    assert CANARY not in _page_text(at)
    assert CANARY not in caplog.text
    assert CANARY not in "".join(capfd.readouterr())


def test_a_failing_call_s_error_never_holds_the_key(no_sleep, caplog):  # noqa: F811
    """Even when OpenRouter quotes the key back, the error and the log lines do not hold it."""
    caplog.set_level(logging.DEBUG)
    server = Recorder(status=401, echo_auth=True)
    model = llm.build_chat_model(api_key=CANARY, http_client=server.client())
    with pytest.raises(llm.InvalidAPIKeyError) as caught, llm.mapped_errors():
        model.invoke("hello")
    error = caught.value
    assert server.requests  # the call was made, with the key in its header only
    for text in (str(error), repr(error), str(error.args), str(error.diagnostic)):
        assert CANARY not in text
    assert CANARY not in caplog.text


# --- The clients: built with the session's key, never shared (no page needed) ---

ROLES = {
    "chat_model": (llm, "build_chat_model"),
    "coach_chat_model": (coach_thread, "build_chat_model"),
    "note_model": (note_drafting, "build_model"),
    "translation_model": (llm, "build_chat_model"),
    "review_model": (coach_thread, "build_review_model"),
    "foods_model": (coach_thread, "build_foods_model"),
    "draft_model": (drafting, "build_model"),
    "dish_model": (dishes, "build_model"),
}


@pytest.fixture
def two_sessions(monkeypatch):
    """Turn the public demo on and give sessions "a" and "b" a store each, unseeded."""
    monkeypatch.setenv(config.DEMO_MODE_NAME, "1")
    monkeypatch.setenv(config.PUBLIC_DEMO_NAME, "1")
    monkeypatch.setattr(resources, "seed_store", lambda path: None)
    built = []

    def builder(*_args, api_key=None, **_kwargs):
        """Return a new stand-in client and record the key it was built with."""
        client = object()
        built.append((api_key, client))
        return client

    for module, name in set(ROLES.values()) | {(media, "build_model")}:
        monkeypatch.setattr(module, name, builder)
    for session in ("a", "b"):
        _as_session(monkeypatch, session)
        resources.session_store()
    return built


@pytest.mark.parametrize("accessor", sorted(ROLES))
def test_every_model_gets_the_session_s_key_and_no_session_shares_one(
    monkeypatch, two_sessions, accessor
):
    """Each session's client is built with its own key, once, and is not the other's."""
    get = getattr(resources, accessor)
    _as_session(monkeypatch, "a")
    assert isinstance(get(), replay.ReplayChatModel)  # no key yet: the recorded replies
    assert resources.keep_visitor_key("sk-test-key-of-a")
    first = get()
    assert get() is first
    _as_session(monkeypatch, "b")
    assert isinstance(get(), replay.ReplayChatModel)
    assert resources.keep_visitor_key("sk-test-key-of-b")
    second = get()
    assert second is not first
    assert [key for key, _ in two_sessions] == ["sk-test-key-of-a", "sk-test-key-of-b"]
    # The visitor's own clients as built, never metered against the owner's ceiling (T11.68).
    assert [first, second] == [client for _, client in two_sessions]
    resources.forget_visitor_key()
    assert isinstance(get(), replay.ReplayChatModel)


def test_the_photo_and_voice_models_get_the_session_s_key(monkeypatch, two_sessions):
    """The media clients follow the same path (the page hides them, the seam does not)."""
    _as_session(monkeypatch, "a")
    resources.keep_visitor_key("sk-test-key-of-a")
    resources.media_model("photo")
    resources.media_model("voice")
    assert [key for key, _ in two_sessions] == ["sk-test-key-of-a"] * 2


def test_the_index_gets_an_embeddings_client_of_the_session_s_own(monkeypatch, two_sessions):
    """With a key, a session opens the index with its own embeddings, never the shared one."""
    opened = []
    monkeypatch.setattr(
        resources.store, "open_index", lambda embeddings=None: opened.append(embeddings) or object()
    )
    monkeypatch.setattr(llm, "build_embeddings", lambda *, api_key=None: ("embeddings", api_key))
    # No download: a checkout with no index (CI) would otherwise try the network first.
    monkeypatch.setattr(resources.fetch, "ensure_index", lambda *args, **kwargs: None)
    _as_session(monkeypatch, "a")
    resources.keep_visitor_key("sk-test-key-of-a")
    first = resources.index()
    assert resources.index() is first
    _as_session(monkeypatch, "b")
    resources.keep_visitor_key("sk-test-key-of-b")
    assert resources.index() is not first
    assert opened == [("embeddings", "sk-test-key-of-a"), ("embeddings", "sk-test-key-of-b")]
    resources.forget_index()
    resources.index()
    assert opened[-1] == ("embeddings", "sk-test-key-of-b")


def test_outside_the_public_demo_no_key_is_kept_and_clients_are_shared(monkeypatch):
    """The ordinary app has no visitor key and builds each client once per process."""
    built = []
    monkeypatch.setattr(drafting, "build_model", lambda: built.append(1) or object())
    assert resources.visitor_key() is None
    assert resources.draft_model() is resources.draft_model()
    assert built == [1]
