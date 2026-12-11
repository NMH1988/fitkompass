"""The committed recording still answers the public demo's actions on today's seed (T11.56).

`data/demo_replays.json` is the owner's recording. A change to the demo seed, a prompt or a model's
input changes a request's fingerprint, and a change to a check can refuse what was recorded; either
way the public demo would show visitors no answer while every other test stays green. Each case
presses an action in the public demo with every real client refused and the committed file as it
is, and checks that the recorded answer itself is on the page. The coach's chat and the weekly
review need the index (their query embeddings and the evidence found), so the owner's `--check`
run covers those (docs/DEPLOYMENT.md).
"""

import json

import pytest
from streamlit.testing.v1 import AppTest

from src import config, demo, drafting, i18n
from src.store import ai_consents, db
from tests.test_app_replay_workflows import (
    SAM,
    TIMEOUT,
    _clear,
    _foods,
    _give_consents,
    _notes,
    _open,
    _page,
    _refuse_real_clients,
    _start,
)
from views import messages as messages_view
from views import resources
from views.meal_plan import URL_PATH as MEAL_PLAN_PATH

pytestmark = pytest.mark.usefixtures("no_env_key")


def _recorded(key: str) -> list[dict]:
    """Return every item under this key in the recording's structured replies."""
    book = json.loads(config.DEMO_REPLAYS_PATH.read_text(encoding="utf-8"))
    items = []
    for reply in book["replies"].values():
        if reply.get("kind") == "structured":
            items.extend((reply.get("parsed") or {}).get(key) or [])
    return items


@pytest.fixture(autouse=True)
def committed_recording(monkeypatch):
    """Use the committed recording, with Sam's consents given as the recording run gave them."""
    assert config.DEMO_REPLAYS_PATH.is_file(), "data/demo_replays.json is not committed"
    seed = resources.seed_store

    def seed_with_consents(path):
        """Seed the demo store, then give Sam's consents, drafting's included."""
        seed(path)
        _give_consents(path)
        with db.connect(path) as conn:
            ai_consents.give(conn, SAM, drafting.PURPOSE, drafting.consent_version())

    monkeypatch.setattr(resources, "seed_store", seed_with_consents)
    _refuse_real_clients(monkeypatch)
    _clear()
    yield
    _clear()


def _replayed(at: AppTest) -> str:
    """Check the press raised nothing and found its recording; return the page's text."""
    assert not at.exception
    page = _page(at)
    assert i18n.t("llm.replay_missing", "en") not in page
    return page


def test_the_recording_drafts_entries_from_sams_messages(monkeypatch):
    """One press walks Sam's messages and shows the recorded draft cards of the one with food."""
    at = _open(_start(monkeypatch, SAM, public=True, record=False), messages_view.URL_PATH)
    at.button(key="drafts_start").click()
    page = _replayed(at.run(timeout=TIMEOUT))
    assert "Drafted by an AI model" in page


def test_the_recording_suggests_dishes_for_every_meal_of_the_plan(monkeypatch):
    """Each meal of Sam's plan shows one of the recorded dishes, none refused by the checks."""
    names = {dish["dish"] for dish in _recorded("dishes")}
    at = _open(_start(monkeypatch, SAM, public=True, record=False), MEAL_PLAN_PATH)
    (picker,) = [item for item in at.button_group if item.key == "dishes_meal"]
    meals = list(picker.options)
    assert meals
    for meal in meals:
        _clear()
        at = _open(_start(monkeypatch, SAM, public=True, record=False), MEAL_PLAN_PATH)
        (picker,) = [item for item in at.button_group if item.key == "dishes_meal"]
        picker.set_value(meal).run(timeout=TIMEOUT)
        at.button(key="dishes_start").click()
        page = _replayed(at.run(timeout=TIMEOUT))
        assert i18n.t("dishes.nothing", "en") not in page, meal
        assert any(name in page for name in names), meal


def test_the_recording_drafts_notes_about_sam(monkeypatch):
    """The coach's notes draft shows the recorded notes."""
    page = _replayed(_notes(_start(monkeypatch, demo.COACH.id, public=True, record=False)))
    assert i18n.t("client_notes.nothing", "en") not in page
    texts = [note["text"] for note in _recorded("notes")]
    assert texts and all(text in page for text in texts)


def test_the_recording_drafts_suggested_foods_for_sam(monkeypatch):
    """The coach's suggested foods draft is waiting for the coach, with no food dropped."""
    page = _replayed(_foods(_start(monkeypatch, demo.COACH.id, public=True, record=False)))
    assert i18n.t("suggestions.ai_label", "en") in page
    assert i18n.t("suggestions.ai_nothing", "en") not in page
