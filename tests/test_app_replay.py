"""The public demo's AI actions replay recorded replies with no model client (T11.56)."""

import json

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import config, demo, drafting, i18n, llm
from tests.fakes import ScriptedTranslator
from tests.test_app_account import APP, FakeUser
from views import messages as messages_view

pytestmark = pytest.mark.usefixtures("no_env_key")

EGG = "Egg, whole, raw, frozen, pasteurized"
TIMEOUT = 60


def _reply() -> str:
    """Return a draft model reply with one food and one weight."""
    return json.dumps(
        {
            "foods": [{"food": EGG, "grams": 100.0, "meal": "breakfast"}],
            "weight": {"value": 74.0, "unit": "kg"},
            "workout": [],
        }
    )


@pytest.fixture(autouse=True)
def fresh_demo(monkeypatch, tmp_path):
    """Give each test a new demo store, an empty replay file of its own and no cached client."""
    monkeypatch.setattr(config, "DEMO_REPLAYS_PATH", tmp_path / "demo_replays.json")
    _clear()
    yield
    _clear()


def _clear() -> None:
    """Forget every cached resource (the demo stores, replay book, clients), as a new process."""
    st.cache_resource.clear()


def _no_real_client(monkeypatch) -> None:
    """Make building any real model or embeddings client fail the test."""

    def refuse(*_args, **_kwargs):
        """Fail: the public demo never builds a real client."""
        raise AssertionError("a real model client was built")

    monkeypatch.setattr(llm, "build_chat_model", refuse)
    monkeypatch.setattr(llm, "build_embeddings", refuse)
    monkeypatch.setattr(drafting, "build_model", refuse)


def _sam_messages(monkeypatch, *, public=False, record=False, language="en") -> AppTest:
    """Start the demo as Sam (public or recording if asked) and open the Messages page."""
    monkeypatch.setattr("streamlit.user", FakeUser())
    at = AppTest.from_file(str(APP))
    at.secrets["DEMO_MODE"] = True
    if public:
        at.secrets["PUBLIC_DEMO"] = True
    if record:
        at.secrets["DEMO_RECORD"] = True
    at.session_state[i18n.SESSION_KEY] = language
    at.run(timeout=TIMEOUT)
    at.selectbox(key="demo_user_start").set_value(demo.SHARING_GYMER.id).run(timeout=TIMEOUT)
    at._page_hash = calc_hash(messages_view.URL_PATH)
    return at.run(timeout=TIMEOUT)


def _press(at: AppTest, key: str) -> AppTest:
    """Press the button with this key and run the page again."""
    at.button(key=key).click()
    return at.run(timeout=TIMEOUT)


def _cards(at: AppTest) -> str:
    """Return the page's text, where the draft cards are shown."""
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [
        str(item.value) for kind in ("info", "warning", "error") for item in getattr(at, kind)
    ]
    return "\n".join(parts)


def _record_drafts(monkeypatch) -> str:
    """Record Sam's first draft with a scripted model in recording mode; return the page text."""
    fake = ScriptedTranslator(plans=[_reply()] * 4, model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(drafting, "build_model", lambda: fake)
    at = _press(_press(_sam_messages(monkeypatch, record=True), "drafts_give"), "drafts_start")
    assert len(fake.calls) == 1
    assert not at.exception
    return _cards(at)


def test_a_recorded_draft_is_replayed_in_the_public_demo_with_no_client(monkeypatch):
    """Recorded once, Sam's drafts come back on a fresh demo store with no real model client."""
    recorded = _record_drafts(monkeypatch)
    assert "Egg" in recorded
    assert config.DEMO_REPLAYS_PATH.exists()
    _clear()
    _no_real_client(monkeypatch)
    at = _press(_press(_sam_messages(monkeypatch, public=True), "drafts_give"), "drafts_start")
    assert not at.exception
    replayed = _cards(at)
    assert "Egg" in replayed and "74" in replayed
    assert i18n.t("llm.replay_missing", "en") not in replayed


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_draft_with_no_recording_says_a_key_is_needed(monkeypatch, language):
    """With no recorded reply, the press shows the fixed message and builds no real client."""
    _no_real_client(monkeypatch)
    at = _sam_messages(monkeypatch, public=True, language=language)
    at = _press(_press(at, "drafts_give"), "drafts_start")
    assert not at.exception
    assert i18n.t("llm.replay_missing", language) in _cards(at)
