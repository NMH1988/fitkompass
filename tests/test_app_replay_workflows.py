"""Each AI action of the public demo replays what was recorded on another demo seed (T11.56).

Every case records one press with a scripted model in recording mode, then forgets the demo store,
the replay book and the clients, as a new process would, and presses the same action in the public
demo with every real client refused: the recorded answer must come back on the fresh seed.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import pytest
from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import (
    chat,
    client_notes,
    coach_thread,
    config,
    demo,
    dishes,
    drafting,
    i18n,
    llm,
    metrics,
    note_drafting,
)
from src.agent import review
from src.rag import fetch, store
from src.store import ai_consents, db
from tests.fakes import (
    KeywordEmbeddings,
    ScriptedChatModel,
    ScriptedTranslator,
    build_fixture_index,
    separate_translation_model,
)
from tests.test_app_account import APP, FakeUser
from tests.test_ingest import make_source
from views import client_week, navigation, resources
from views import meal_plan as meal_plan_view

pytestmark = pytest.mark.usefixtures("no_env_key")

# The real opener, kept before a fixture replaces it with the fixture index.
REAL_OPEN_INDEX = store.open_index

TIMEOUT = 60
SAM = demo.SHARING_GYMER.id
OATS = "Oats, whole grain, rolled, old fashioned"
MILK = "Milk, whole, 3.25% milkfat, with added vitamin D"
BANANA = "Bananas, ripe and slightly ripe, raw"
NOTE = "Wants clean squats."
# The models' builders each case replaces: recording wraps what they build, replay builds none.
BUILDERS = (
    (llm, "build_chat_model"),
    (llm, "build_embeddings"),
    (drafting, "build_model"),
    (dishes, "build_model"),
    (note_drafting, "build_model"),
    (coach_thread, "build_review_model"),
    (coach_thread, "build_foods_model"),
    (coach_thread, "build_chat_model"),
)


@dataclass(frozen=True)
class Case:
    """One AI action: who presses it where, what the scripted model says and what then shows."""

    name: str
    user: str
    builder: tuple[object, str]
    reply: str
    press: Callable[[AppTest], AppTest]
    shown: str


@pytest.fixture(autouse=True)
def fresh_demo(monkeypatch, tmp_path):
    """Give each test an empty replay file, no evidence search and no cached store or client."""
    monkeypatch.setattr(config, "DEMO_REPLAYS_PATH", tmp_path / "demo_replays.json")
    # The review's evidence search needs the index; tests/test_replay.py covers the embeddings.
    monkeypatch.setattr(review, "_search", lambda context, topics: [])
    # Every new demo store, the shared one or a session's, starts with Sam's consents given.
    seed = resources.seed_store

    def seed_with_consents(path):
        """Seed the demo store, then give Sam's consents in it."""
        seed(path)
        _give_consents(path)

    monkeypatch.setattr(resources, "seed_store", seed_with_consents)
    _clear()
    yield
    _clear()


def _clear() -> None:
    """Forget every cached resource (the demo store, the replay book, the clients)."""
    import streamlit as st

    st.cache_resource.clear()


def _refuse_real_clients(monkeypatch) -> None:
    """Make building any real model or embeddings client fail the test."""

    def refuse(*_args, **_kwargs):
        """Fail: the public demo never builds a real client."""
        raise AssertionError("a real model client was built")

    for module, name in BUILDERS:
        monkeypatch.setattr(module, name, refuse)


def _give_consents(path) -> None:
    """Give Sam's consents the actions need, on a demo store, as Sam would on the pages."""
    with db.connect(path) as conn:
        relationship = conn.execute(
            "SELECT id FROM coach_clients"
            " WHERE coach_id = ? AND client_id = ? AND ended_at IS NULL",
            (demo.COACH.id, SAM),
        ).fetchone()["id"]
        ai_consents.give(conn, SAM, dishes.PURPOSE, dishes.consent_version())
        ai_consents.give(conn, SAM, client_notes.PURPOSE, client_notes.version(), relationship)
        for use in ("review", "foods"):
            ai_consents.give(
                conn, SAM, coach_thread.PURPOSE, coach_thread.use_version(use), relationship, use
            )


def _start(monkeypatch, user: str, *, public: bool, record: bool) -> AppTest:
    """Start the demo (public or recording) as this demo user, with the consents given."""
    monkeypatch.setattr("streamlit.user", FakeUser())
    at = AppTest.from_file(str(APP))
    at.secrets["DEMO_MODE"] = True
    if public:
        at.secrets["PUBLIC_DEMO"] = True
    if record:
        at.secrets["DEMO_RECORD"] = True
    at.session_state[i18n.SESSION_KEY] = "en"
    at.run(timeout=TIMEOUT)
    at.selectbox(key="demo_user_start").set_value(user).run(timeout=TIMEOUT)
    return at


def _open(at: AppTest, url_path: str) -> AppTest:
    """Open a page by its URL path, as a browser would."""
    at._page_hash = calc_hash(url_path)
    return at.run(timeout=TIMEOUT)


def _button(at: AppTest, key: str) -> AppTest:
    """Press the button with this key and run the page again."""
    at.button(key=key).click()
    return at.run(timeout=TIMEOUT)


def _sams_week(at: AppTest, *, last: bool = False) -> AppTest:
    """Open Sam's week on Client week as the coach (last week's, the finished one, if asked)."""
    at = _open(at, navigation.CLIENT_WEEK)
    at.selectbox(key=client_week.PICK_KEY).set_value(SAM).run(timeout=TIMEOUT)
    if last:
        today = metrics.berlin_day()
        monday = today - timedelta(days=today.weekday() + 7)
        at.date_input(key=client_week.WEEK_KEY).set_value(monday).run(timeout=TIMEOUT)
    return at


def _dishes(at: AppTest) -> AppTest:
    """Ask for dishes for breakfast of Sam's plan."""
    at = _open(at, meal_plan_view.URL_PATH)
    (picker,) = [item for item in at.button_group if item.key == "dishes_meal"]
    picker.set_value("breakfast").run(timeout=TIMEOUT)
    return _button(at, "dishes_start")


def _notes(at: AppTest) -> AppTest:
    """Draft notes from Sam's messages on Client week."""
    return _button(_sams_week(at), "client_notes_draft")


def _foods(at: AppTest) -> AppTest:
    """Draft suggested foods for Sam on Client week."""
    at = _sams_week(at)
    (key,) = [b.key for b in at.button if (b.key or "").startswith("suggestions_ai_draft_")]
    return _button(at, key)


def _review(at: AppTest) -> AppTest:
    """Draft the review of Sam's last, finished week on Client week."""
    return _button(_sams_week(at, last=True), "weekly_review_start")


CASES = (
    Case(
        "dishes",
        SAM,
        (dishes, "build_model"),
        json.dumps(
            {
                "dishes": [
                    {
                        "dish": "Banana porridge",
                        "foods": [
                            {"food": OATS, "grams": 80.0},
                            {"food": MILK, "grams": 250.0},
                            {"food": BANANA, "grams": 100.0},
                        ],
                        "basics": ["salt"],
                    }
                ]
            }
        ),
        _dishes,
        "Banana porridge",
    ),
    Case(
        "notes",
        demo.COACH.id,
        (note_drafting, "build_model"),
        json.dumps(
            {
                "notes": [
                    {"topic": "goal_context", "text": "Wants clean squats.", "messages": ["m1"]}
                ]
            }
        ),
        _notes,
        NOTE,
    ),
    Case(
        "foods",
        demo.COACH.id,
        (coach_thread, "build_foods_model"),
        json.dumps({"foods": [{"food": OATS, "meal": "breakfast", "grams": 60.0}]}),
        _foods,
        OATS,
    ),
    Case(
        "review",
        demo.COACH.id,
        (coach_thread, "build_review_model"),
        json.dumps(
            {
                "observations": [{"text": "Sam logged food on most days.", "evidence": []}],
                "hypotheses": [{"text": "Eating out may make protein harder.", "evidence": []}],
                "recommendations": [
                    {
                        "kind": "nutrition",
                        "text": "Plan one protein-rich meal for eating out.",
                        "evidence": [],
                        "model_suggestion": True,
                        "direction": None,
                        "source_range": None,
                        "population": None,
                        "target_kcal": None,
                        "kcal_change": None,
                    }
                ],
                "client_reported": [],
            }
        ),
        _review,
        "Plan one protein-rich meal for eating out.",
    ),
)


def _page(at: AppTest) -> str:
    """Return the page's text: markdown, captions, alerts and text areas."""
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [
        str(item.value) for kind in ("info", "warning", "error") for item in getattr(at, kind)
    ]
    parts += [str(area.value) for area in at.text_area] + [str(box.value) for box in at.text_input]
    parts += [str(table.value) for table in at.dataframe]
    return "\n".join(parts)


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_a_recorded_action_is_replayed_on_a_fresh_demo_with_no_client(monkeypatch, case):
    """Recorded once on one seed, the action's answer comes back on another with no real client."""
    module, name = case.builder
    fake = ScriptedTranslator(plans=[case.reply] * 3, model_name=config.DEFAULT_ANSWER_MODEL)
    monkeypatch.setattr(module, name, lambda *args, **kwargs: fake)
    recorded = case.press(_start(monkeypatch, case.user, public=False, record=True))
    assert not recorded.exception
    assert fake.calls, "the scripted model was not called"
    assert case.shown in _page(recorded)
    assert config.DEMO_REPLAYS_PATH.exists()
    _clear()
    _refuse_real_clients(monkeypatch)
    replayed = case.press(_start(monkeypatch, case.user, public=True, record=False))
    assert not replayed.exception
    page = _page(replayed)
    assert i18n.t("llm.replay_missing", "en") not in page
    assert case.shown in page
    assert i18n.t("demo.replay_note", "en", video=config.CAPSTONE_VIDEO_URL) in page


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_an_action_with_no_recording_says_so_and_builds_no_client(monkeypatch, case):
    """With nothing recorded, the press shows the fixed message and no real client is built."""
    _refuse_real_clients(monkeypatch)
    at = case.press(_start(monkeypatch, case.user, public=True, record=False))
    assert not at.exception
    assert i18n.t("llm.replay_missing", "en") in _page(at)


# --- The coach's chat --------------------------------------------------------------------------

CHAT_ANSWER = "About 1.6 g per kg of body weight a day [S1]."


@pytest.fixture
def chat_index(monkeypatch, tmp_path):
    """Open the fixture index (with whichever embeddings the app gives) and a small manifest."""
    path = build_fixture_index(tmp_path / "chroma")

    def open_index(embeddings=None, persist_dir=None):
        """Open the fixture index with the app's embeddings, the keyword ones by default."""
        return REAL_OPEN_INDEX(embeddings or KeywordEmbeddings(), path)

    monkeypatch.setattr(store, "open_index", open_index)
    # The public demo downloads the published index first; a checkout with none (CI) would
    # try the network, so the fixture index stands in for the download too.
    monkeypatch.setattr(fetch, "ensure_index", lambda *args, **kwargs: None)
    monkeypatch.setattr(chat, "manifest_by_id", lambda: {"1": make_source()})
    monkeypatch.setattr(config, "ANSWER_WORDS_PER_SECOND", 0)


def _chat_page(at: AppTest) -> AppTest:
    """Open the coach's chat with no question asked yet."""
    return _open(at, navigation.CHAT)


def _record_chat(monkeypatch) -> ScriptedChatModel:
    """Record the first demo question as the coach, with scripted models and keyword embeddings."""
    model = ScriptedChatModel(replies=[AIMessage(CHAT_ANSWER)])
    translator = ScriptedTranslator()

    separate_translation_model(monkeypatch)

    def build(name: str = config.DEFAULT_ANSWER_MODEL, *args, **kwargs):
        """Return the fake translator for the query translation model, else the answer fake."""
        return translator if name == config.QUERY_TRANSLATION_MODEL else model

    monkeypatch.setattr(llm, "build_chat_model", build)
    monkeypatch.setattr(llm, "build_embeddings", lambda **_: KeywordEmbeddings())
    at = _chat_page(_start(monkeypatch, demo.COACH.id, public=False, record=True))
    at.chat_input(key="chat_input").set_value(demo.CHAT_QUESTIONS[0]).run(timeout=TIMEOUT)
    assert not at.exception
    assert CHAT_ANSWER.split(" [")[0] in _page(at)
    return model


def test_a_recorded_chat_question_is_replayed_from_its_button(monkeypatch, chat_index):
    """The public demo offers the recorded questions; pressed, the recorded answer comes back."""
    model = _record_chat(monkeypatch)
    assert len(model.calls) >= 2  # the search, then the answer
    _clear()
    _refuse_real_clients(monkeypatch)
    at = _chat_page(_start(monkeypatch, demo.COACH.id, public=True, record=False))
    page = _page(at)
    assert i18n.t("demo.replay_note", "en", video=config.CAPSTONE_VIDEO_URL) in page
    assert i18n.t("demo.recorded_questions", "en") in page
    at = _button(at, "demo_question_0")
    assert not at.exception
    page = _page(at)
    assert i18n.t("llm.replay_missing", "en") not in page
    assert CHAT_ANSWER.split(" [")[0] in page


def test_a_question_with_no_recording_says_a_key_is_needed(monkeypatch, chat_index):
    """A question typed in the public demo with nothing recorded shows the fixed message."""
    _refuse_real_clients(monkeypatch)
    at = _chat_page(_start(monkeypatch, demo.COACH.id, public=True, record=False))
    at.chat_input(key="chat_input").set_value("Is creatine safe?").run(timeout=TIMEOUT)
    assert not at.exception
    assert i18n.t("llm.replay_missing", "en") in _page(at)


def test_the_recorded_questions_show_only_in_the_public_demo(monkeypatch, chat_index):
    """In the ordinary demo the chat offers no recorded questions and no recorded-example note."""
    at = _chat_page(_start(monkeypatch, demo.COACH.id, public=False, record=False))
    page = _page(at)
    assert i18n.t("demo.recorded_questions", "en") not in page
    assert i18n.t("demo.replay_note", "en", video=config.CAPSTONE_VIDEO_URL) not in page
    assert not [b for b in at.button if (b.key or "").startswith("demo_question_")]
