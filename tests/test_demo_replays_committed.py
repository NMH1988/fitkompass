"""The committed recording still answers the public demo's actions on today's seed (T11.56).

`data/demo_replays.json` is the owner's recording. A change to the demo seed, a prompt or a model's
input changes a request's fingerprint, and the public demo would then show "replay missing" for
that action while every other test stays green. Each case presses an action in the public demo with
every real client refused and the committed file as it is, and fails if its answer is missing.
The coach's chat and the weekly review need the index (their query embeddings and the evidence
found), so the owner's `--check` run covers those (docs/DEPLOYMENT.md).
"""

import pytest
from streamlit.testing.v1 import AppTest

from src import config, demo, drafting, i18n
from src.store import ai_consents, db
from tests.test_app_replay_workflows import (
    SAM,
    _clear,
    _dishes,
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

pytestmark = pytest.mark.usefixtures("no_env_key")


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


def _drafts(at: AppTest) -> AppTest:
    """Draft entries from Sam's messages on the Messages page."""
    at = _open(at, messages_view.URL_PATH)
    at.button(key="drafts_start").click()
    return at.run(timeout=60)


CASES = (
    ("drafts", SAM, _drafts),
    ("dishes", SAM, _dishes),
    ("notes", demo.COACH.id, _notes),
    ("foods", demo.COACH.id, _foods),
)


@pytest.mark.parametrize(("name", "user", "press"), CASES, ids=[case[0] for case in CASES])
def test_the_committed_recording_answers_the_action(monkeypatch, name, user, press):
    """The action shows a recorded answer, not the replay-missing line, with no real client."""
    at = press(_start(monkeypatch, user, public=True, record=False))
    assert not at.exception
    page = _page(at)
    assert i18n.t("llm.replay_missing", "en") not in page, name
    assert i18n.t("demo.replay_note", "en", video=config.CAPSTONE_VIDEO_URL) in page, name
