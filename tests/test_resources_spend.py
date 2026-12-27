"""Each owner-key client is metered at the one seam (T11.68); the public demo's are not."""

import pytest
import streamlit as st

from src import config, llm, replay, spend
from tests.test_app_visitor_key import ROLES
from views import resources


@pytest.fixture(autouse=True)
def fresh_caches():
    """Start and end each test with no cached client, index or meter."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


@pytest.fixture
def owner_builders(monkeypatch):
    """Make every role's builder return a new stand-in client; return the built ones."""
    built = []

    def builder(*_args, api_key=None, **_kwargs):
        """Return a new stand-in client, built with the owner's key (no visitor key)."""
        assert api_key is None
        client = object()
        built.append(client)
        return client

    for module, name in set(ROLES.values()):
        monkeypatch.setattr(module, name, builder)
    return built


@pytest.mark.parametrize("accessor", sorted(ROLES))
def test_every_shared_client_is_metered(monkeypatch, owner_builders, accessor):
    """Outside the public demo each role's client is the real one inside the metered wrapper."""
    monkeypatch.delenv(config.PUBLIC_DEMO_NAME, raising=False)
    client = getattr(resources, accessor)()
    assert isinstance(client, spend.MeteredChatModel)
    assert client._inner is owner_builders[-1]
    assert client._meter is resources.spend_meter()


def test_the_shared_index_is_opened_with_the_meter(monkeypatch):
    """The shared index's embeddings client gets the same meter, built after the index check."""
    monkeypatch.delenv(config.PUBLIC_DEMO_NAME, raising=False)
    opened = []
    monkeypatch.setattr(
        resources.store, "open_index", lambda **kwargs: opened.append(kwargs) or object()
    )
    resources.index()
    assert opened == [{"meter": resources.spend_meter()}]


def test_the_public_demo_s_replays_are_not_metered(monkeypatch):
    """With no visitor key the public demo replays: no meter, no client of a key, no store."""
    monkeypatch.setenv(config.DEMO_MODE_NAME, "1")
    monkeypatch.setenv(config.PUBLIC_DEMO_NAME, "1")
    monkeypatch.setattr(resources, "visitor_key", lambda: None)
    monkeypatch.setattr(resources.fetch, "ensure_index", lambda *args, **kwargs: None)
    opened = []
    monkeypatch.setattr(
        resources.store, "open_index", lambda **kwargs: opened.append(kwargs) or object()
    )
    monkeypatch.setattr(llm, "build_embeddings", lambda **kwargs: pytest.fail("a real client"))
    assert isinstance(resources.chat_model(), replay.ReplayChatModel)
    resources.index()
    [kwargs] = opened
    assert "meter" not in kwargs
    assert isinstance(kwargs["embeddings"], replay.ReplayEmbeddings)


def test_the_meter_keeps_the_spend_in_the_demo_store_in_demo_mode(monkeypatch, tmp_path):
    """In demo mode the spend goes to the demo's own store, never the real one."""
    demo = tmp_path / "demo.sqlite3"
    monkeypatch.setenv(config.DEMO_MODE_NAME, "1")
    monkeypatch.setattr(resources, "demo_store", lambda: demo)
    assert resources._spend_store() == demo
    monkeypatch.delenv(config.DEMO_MODE_NAME)
    assert resources._spend_store() == config.STORE_PATH
