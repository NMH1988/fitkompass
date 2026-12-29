"""UI tests for a coach's AI draft of the suggested foods list (T11.15, AC-56).

The signed-in user is the coach; their client Alex shares nutrition and switches consent (b)'s
`foods` use on or not. The model is a scripted fake. The draft is loaded into the coach's editor on
Client week, edited there, and saved only on the coach's press; the gymer's Today page labels a list
saved from a draft.
"""

import json
from datetime import UTC, datetime

import pytest

from src import account, coach_thread, config, quota, suggested_foods
from src.store import ai_consents, db, messages, suggestions, users
from tests.fakes import ScriptedTranslator
from tests.test_app_account import PROFILE, USER_ID, button, signed_in, start, store_account
from tests.test_app_dashboards import (  # noqa: F401 (fixtures used by name)
    ALEX,
    BO,
    _client_week,
    coach_world,
    today,
)
from tests.test_app_suggestions import POLLOCK, _page_text, _suggest
from tests.test_app_today import open_today, sunday  # noqa: F401 (the fixture used by name)
from views import resources

pytestmark = pytest.mark.usefixtures("no_env_key")
# The tests of the coach's page store the canary coach and their clients; the gymer's do not.
coach = pytest.mark.usefixtures("coach_world")

CLIENT_TEXT = "CANARY-MSG I love oats and bananas"
OATS = "Oats, whole grain, rolled, old fashioned"
BANANA = "Bananas, ripe and slightly ripe, raw"
# A day of the week the fixture's "today" (Thursday 2026-10-29) is in.
SENT_AT = datetime(2026, 10, 27, 9, 0, tzinfo=UTC)
DRAFT_BUTTON = "Draft from the client's messages"


def _relationship() -> int:
    """Return the ID of the canary coach's relationship with Alex."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT id FROM coach_clients WHERE coach_id = ? AND client_id = ?", (USER_ID, ALEX)
        ).fetchone()
    return row["id"]


def _foods_on() -> None:
    """Switch Alex's foods use of consent (b) on to its current text."""
    with db.connect() as conn:
        ai_consents.give(
            conn,
            ALEX,
            "coach_thread",
            coach_thread.use_version("foods"),
            _relationship(),
            "foods",
        )


def _foods_off() -> None:
    """Withdraw Alex's foods use of consent (b)."""
    with db.connect() as conn:
        ai_consents.withdraw(conn, ALEX, "coach_thread", _relationship(), "foods")


def _alex_says(*texts: str) -> None:
    """Store messages Alex sent this week."""
    with db.connect() as conn:
        for text in texts:
            messages.send_message(conn, ALEX, _relationship(), text, sent_at=SENT_AT)


def _reply(*ideas: tuple[str, str, float]) -> str:
    """Return a model reply in FoodsDraft's JSON from (food, meal, grams)."""
    return json.dumps(
        {"foods": [{"food": food, "meal": meal, "grams": grams} for food, meal, grams in ideas]}
    )


@pytest.fixture
def model(monkeypatch, tmp_path):
    """Give the owner's test instruction and a scripted fake model; return the fake."""
    prompt = tmp_path / "foods_draft_system.md"
    prompt.write_text("Propose foods for the client's list. Test prompt.", encoding="utf-8")
    monkeypatch.setattr(config, "FOODS_PROMPT_PATH", prompt)
    fake = ScriptedTranslator(
        plans=[_reply((OATS, "breakfast", 60.0), (BANANA, "snack", 118.0))],
        model_name=config.DEFAULT_ANSWER_MODEL,
    )
    monkeypatch.setattr(resources, "foods_model", lambda: fake)
    return fake


def _list_count() -> int:
    """Return how many suggestion lists the store holds."""
    with db.connect() as conn:
        return conn.execute("SELECT count(*) FROM food_suggestion_lists").fetchone()[0]


def _item_count() -> int:
    """Return how many foods the stored suggestion lists hold in all."""
    with db.connect() as conn:
        return conn.execute("SELECT count(*) FROM food_suggestion_items").fetchone()[0]


def _drafted(monkeypatch, language="en"):
    """Open Alex's week, press the draft button and return the page after the run."""
    at = _client_week(monkeypatch, chosen=ALEX)
    return button(at, DRAFT_BUTTON).click().run(timeout=30)


@coach
def test_the_button_is_offered_only_while_nutrition_is_shared(monkeypatch, model):
    """Alex shares nutrition: the button is there; Bo shares training only: no button, no form."""
    at = _client_week(monkeypatch, chosen=ALEX)
    assert [item for item in at.button if item.label == DRAFT_BUTTON]
    # The note before the press names everything that is sent (compliance run 1).
    assert "The client's messages and their target are sent through OpenRouter" in _page_text(at)
    at = _client_week(monkeypatch, chosen=BO)
    assert not [item for item in at.button if item.label == DRAFT_BUTTON]


@pytest.mark.parametrize("case", ["use_off", "no_message"])
@coach
def test_the_neutral_line_is_the_same_with_the_use_off_and_nothing_to_draft_from(
    monkeypatch, model, case
):
    """No model call and one line that says neither which (en)."""
    if case == "no_message":
        _foods_on()
    else:
        _alex_says(CLIENT_TEXT)
    at = _drafted(monkeypatch)
    assert "No draft was made: there is nothing to draft from this week." in _page_text(at)
    assert model.calls == []
    assert not [item for item in at.button if item.label == "Discard the AI draft"]


@coach
def test_the_draft_fills_the_editor_labelled_as_ai_with_the_allergy_note(monkeypatch, model):
    """The proposals become the editor's rows, labelled, with the left-out count, nothing saved."""
    _foods_on()
    _alex_says(CLIENT_TEXT, "CANARY-INJURY my knee hurts badly when I squat")
    at = _drafted(monkeypatch)
    text = _page_text(at)
    assert "AI-generated draft." in text
    assert "The app checks no allergy or intolerance in a draft" in text
    warnings = " ".join(str(item.value) for item in at.warning)
    assert "1 message(s) of the client were left out" in warnings
    assert f"{OATS}, 60 g" in text and f"{BANANA}, 118 g" in text
    assert _list_count() == 0
    assert "CANARY-INJURY" not in "\n".join(
        message.text for call in model.calls for message in call
    )


@coach
def test_the_draft_is_labelled_in_german(monkeypatch, model):
    """The label, the allergy note and the button are in German when the page is."""
    _foods_on()
    _alex_says(CLIENT_TEXT)
    at = start(monkeypatch, user=signed_in(), language="de")
    from tests.test_app_sharing import open_page
    from views import client_week, navigation

    at = open_page(at, navigation.CLIENT_WEEK)
    at.selectbox(key=client_week.PICK_KEY).set_value(ALEX).run(timeout=30)
    assert "Die Nachrichten des Klienten und sein Ziel werden über OpenRouter" in _page_text(at)
    at = button(at, "Aus den Nachrichten des Klienten entwerfen").click().run(timeout=30)
    text = _page_text(at)
    assert "KI-generierter Entwurf." in text
    assert "Die App prüft in einem Entwurf keine Allergie und keine Unverträglichkeit" in text


@coach
def test_an_edited_draft_is_saved_with_the_ai_flag_and_the_editor_goes_back_to_normal(
    monkeypatch, model
):
    """Removing a row and saving writes one flagged list, with one audit row."""
    _foods_on()
    _alex_says(CLIENT_TEXT)
    at = _drafted(monkeypatch)
    at.selectbox(key="suggestions_remove_pick").set_value(1)
    at = button(at, "Remove from the list").click().run(timeout=30)
    at = button(at, "Save the list").click().run(timeout=30)
    assert "The suggested foods were saved; the client sees them on Today." in _page_text(at)
    with db.connect() as conn:
        saved = suggestions.current_suggestions(conn, ALEX, ALEX)
        actions = [row[0] for row in conn.execute("SELECT action FROM audit_log")]
    assert saved["from_ai_draft"] is True
    assert [(i["meal"], i["food_name"], i["grams"]) for i in saved["items"]] == [
        ("breakfast", OATS, 60.0)
    ]
    assert actions.count("suggestions_set") == 1
    # The run is over: the button is back, no AI label stays on the editor.
    assert [item for item in at.button if item.label == DRAFT_BUTTON]
    assert "AI-generated draft." not in _page_text(at)


@coach
def test_discarding_the_draft_saves_nothing_and_restores_the_saved_list(monkeypatch, model):
    """The editor shows the saved list again; the store holds only that list."""
    _foods_on()
    _alex_says(CLIENT_TEXT)
    with db.connect() as conn:
        _suggest(conn, USER_ID, ALEX, ("lunch", POLLOCK, 100.0))
    at = _drafted(monkeypatch)
    assert f"{OATS}, 60 g" in _page_text(at)
    at = button(at, "Discard the AI draft").click().run(timeout=30)
    text = _page_text(at)
    assert "The AI draft was discarded; nothing was saved." in text
    assert f"{POLLOCK}, 100 g" in text and OATS not in text
    assert _list_count() == 1


@coach
def test_a_use_switched_off_before_the_save_saves_nothing_and_says_one_thing(monkeypatch, model):
    """The store refuses the AI save: nothing written, the same line as any refused save."""
    _foods_on()
    _alex_says(CLIENT_TEXT)
    at = _drafted(monkeypatch)
    _foods_off()
    at = button(at, "Save the list").click().run(timeout=30)
    assert "The list was not saved: you cannot suggest foods to this client now." in _page_text(at)
    assert _list_count() == 0
    # The refused draft's rows left the editor (back to the saved list, here none): a second Save
    # stores none of the AI's foods as an unlabelled list.
    assert OATS not in _page_text(at)
    at = button(at, "Save the list").click().run(timeout=30)
    assert _item_count() == 0


@coach
def test_a_failed_ai_save_leaves_no_rows_a_second_save_could_store(monkeypatch, model):
    """A store failure at the AI save ends the run; its rows leave the editor too."""
    _foods_on()
    _alex_says(CLIENT_TEXT)
    at = _drafted(monkeypatch)

    def unavailable(*args, **kwargs):
        """Fail as a store that cannot be opened does."""
        raise account.StoreUnavailable

    working = suggested_foods.save_suggestions
    monkeypatch.setattr(suggested_foods, "save_suggestions", unavailable)
    at = button(at, "Save the list").click().run(timeout=30)
    assert _list_count() == 0
    assert OATS not in _page_text(at)
    monkeypatch.setattr(suggested_foods, "save_suggestions", working)
    at = button(at, "Save the list").click().run(timeout=30)
    assert _item_count() == 0


@coach
def test_a_missing_instruction_shows_its_fixed_message_and_calls_no_model(monkeypatch, model):
    """Without the owner's instruction file no draft is made."""
    monkeypatch.setattr(config, "FOODS_PROMPT_PATH", config.PROJECT_ROOT / "no-such-file.md")
    _foods_on()
    _alex_says(CLIENT_TEXT)
    at = _drafted(monkeypatch)
    shown = "\n".join(str(item.value) for item in at.error)
    assert "foods_draft_system.md" in shown
    assert model.calls == []


@coach
def test_a_hand_made_list_carries_no_ai_label(monkeypatch):
    """A list the coach wrote by hand shows the gymer no AI label (no draft was ever made)."""
    with db.connect() as conn:
        _suggest(conn, USER_ID, ALEX, ("lunch", POLLOCK, 100.0))
        saved = suggestions.current_suggestions(conn, ALEX, ALEX)
    assert saved["from_ai_draft"] is False


# --- The gymer's label ------------------------------------------------------------------------


@pytest.fixture
def coached():
    """Store the canary gymer with a coach sharing nutrition and a list saved from an AI draft."""
    store_account("gymer", profile=PROFILE)
    coach = "coach-kai-t1115"
    with db.connect() as conn:
        users.create_user(conn, coach, "coach", "Coach Kai")
        relationship = users.start_relationship(conn, coach, USER_ID)
        users.set_consent(conn, USER_ID, relationship, "nutrition", True)
        version = coach_thread.use_version("foods")
        ai_consents.give(conn, USER_ID, "coach_thread", version, relationship, "foods")
        item = suggestions.SuggestedFood("lunch", 1, POLLOCK, 120.0)
        suggestions.add_client_suggestions(
            conn, coach, USER_ID, [item], ai_use_version=version, prompt_version="0123456789ab"
        )
    return relationship


def test_the_gymer_sees_the_label_on_a_list_saved_from_an_ai_draft(monkeypatch, coached):
    """Today says the list is an AI draft the coach approved, in English and German."""
    at = open_today(start(monkeypatch, user=signed_in()))
    assert "AI draft approved by the coach" in _page_text(at)
    at = open_today(start(monkeypatch, user=signed_in(), language="de"))
    assert "KI-Entwurf, vom Coach freigegeben" in _page_text(at)


@coach
def test_the_coach_s_day_used_up_in_the_store_makes_no_model_call(monkeypatch, model):
    """The store's limit (T11.68) counts the coach's requests of the day: no model is called."""
    _foods_on()
    monkeypatch.setattr(config, "RATE_LIMIT_PER_DAY", 1)
    assert quota.StoreRateLimiter(config.STORE_PATH, USER_ID).try_acquire() is None
    at = _drafted(monkeypatch)
    warnings = "\n".join(str(item.value) for item in at.warning)
    assert "You have reached today's limit of 1 requests to the AI model" in warnings
    assert model.calls == [] and _list_count() == 0
