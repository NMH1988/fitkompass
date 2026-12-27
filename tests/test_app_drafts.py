"""UI tests for the AI drafts from a gymer's own messages on the Messages page (T11.5)."""

import json

import pytest
from streamlit.testing.v1 import AppTest

from src import account as account_service
from src import chat, config, diary, drafting, guard, llm, metrics
from src.store import ai_consents, db, messages, users
from src.store import drafts as store_drafts
from src.tools.food import load_food_table
from tests.fakes import ScriptedTranslator
from tests.test_app_account import PROFILE, USER_ID, store_account, texts
from tests.test_app_messages import _pair, _run, _user
from tests.test_brand_motion import LogoLog, WeekLog, keys_starting, logo_states
from views import account as account_view
from views import brand_motion, resources
from views import drafts as drafts_view

pytestmark = pytest.mark.usefixtures("no_env_key")

COACH = "coach-ola"
EGG = "Egg, whole, raw, frozen, pasteurized"


def _reply() -> str:
    """Return a model reply with one food and one weight."""
    return json.dumps(
        {
            "foods": [{"food": EGG, "grams": 100.0, "meal": "breakfast"}],
            "weight": {"value": 74.0, "unit": "kg"},
            "workout": [],
        }
    )


@pytest.fixture
def gymer_thread(monkeypatch, tmp_path):
    """Store the signed-in gymer with a profile, a coach, a thread and one message of theirs."""
    assert any(food.description == EGG for food in load_food_table())
    store_account("gymer", "Mia", profile=PROFILE)
    _user(COACH, "coach", "Coach Ola")
    thread = _pair(COACH, USER_ID)
    with db.connect() as conn:
        messages.send_message(conn, USER_ID, thread, "CANARY-MSG two eggs, 74 kg this morning")
    prompt = tmp_path / "draft_entries_system.md"
    prompt.write_text("Draft the client's log entries. Test prompt.", encoding="utf-8")
    monkeypatch.setattr(config, "DRAFT_PROMPT_PATH", prompt)
    return thread


@pytest.fixture
def fake_model(monkeypatch):
    """Replace the draft model with a scripted fake that records its requests."""
    fake = ScriptedTranslator(plans=[_reply()], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    return fake


def _consent():
    """Give the signed-in gymer's consent (a) to the current text."""
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, drafting.PURPOSE, drafting.consent_version())


def _logged(table: str) -> int:
    """Return how many rows of a record table the signed-in gymer has."""
    with db.connect() as conn:
        query = f"SELECT count(*) FROM {table} WHERE user_id = ?"
        return conn.execute(query, (USER_ID,)).fetchone()[0]


def _button(at: AppTest, label: str):
    """Return the one button with this label."""
    [found] = [item for item in at.button if item.label == label]
    return found


def _decide(at: AppTest, *choices: str) -> None:
    """Pick each card's choice, in order (no card has one before the gymer picks it)."""
    actions = [item for item in at.button_group if item.label in ("Decision", "Entscheidung")]
    assert len(actions) == len(choices)
    for action, choice in zip(actions, choices, strict=True):
        action.set_value(choice)


def _success(at: AppTest) -> str:
    """Return the page's success notes as one text."""
    return "\n".join(str(item.value) for item in at.success)


def _labels(at: AppTest) -> list[str]:
    """Return the labels of the page's buttons."""
    return [item.label for item in at.button]


@pytest.mark.parametrize(
    ("language", "consent", "give"),
    [
        ("en", "Consent (Art. 9 GDPR) to drafts", "Give this consent"),
        ("de", "Einwilligung (Art. 9 DSGVO) in Entwürfe", "Einwilligung erteilen"),
    ],
)
def test_the_consent_names_its_purpose_and_recipients_and_is_given_in_one_click(
    monkeypatch, gymer_thread, fake_model, language, consent, give
):
    """The text names OpenRouter and the provider; one click gives it; no draft button before."""
    at = _run(monkeypatch, language=language)
    page = texts(at)
    assert consent in page and "OpenRouter" in page and "OpenAI" in page
    assert give in _labels(at)
    assert not any("Draft entries" in label or "entwerfen" in label for label in _labels(at))
    _button(at, give).click()
    at.run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.is_given(conn, USER_ID, drafting.PURPOSE, drafting.consent_version())
    assert fake_model.calls == []  # giving consent drafts nothing on its own


@pytest.mark.parametrize(
    ("language", "label", "button", "save"),
    [
        ("en", "Drafted by an AI model", "Draft entries from my messages", "Save decisions"),
        (
            "de",
            "Von einem KI-Modell",
            "Einträge aus meinen Nachrichten entwerfen",
            "Entscheidungen speichern",
        ),
    ],
)
def test_cards_say_they_are_ai_drafts_and_log_only_when_saved(
    monkeypatch, gymer_thread, fake_model, language, label, button, save
):
    """The press shows labelled cards; nothing is logged until the step is saved."""
    _consent()
    meals, weights = _logged("meal_items"), _logged("body_measurements")
    at = _run(monkeypatch, language=language)
    assert fake_model.calls == []  # never on a page load
    _button(at, button).click()
    at.run(timeout=30)
    assert len(fake_model.calls) == 1
    assert any(label in str(box.value) for box in at.info)
    assert (_logged("meal_items"), _logged("body_measurements")) == (meals, weights)
    _decide(at, "approve", "approve")
    [form_button] = [item for item in at.button if item.label == save]
    form_button.click()
    at.run(timeout=30)
    assert (_logged("meal_items"), _logged("body_measurements")) == (meals + 1, weights + 1)


def test_a_rejected_card_is_not_logged(monkeypatch, gymer_thread, fake_model):
    """Rejecting the weight card logs only the food."""
    _consent()
    weights = _logged("body_measurements")
    at = _run(monkeypatch)
    _button(at, "Draft entries from my messages").click()
    at.run(timeout=30)
    _decide(at, "approve", "reject")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert _logged("body_measurements") == weights
    assert "Saved. Entries logged: 1." in _success(at)


def test_withdrawing_the_consent_drops_the_pending_cards(monkeypatch, gymer_thread, fake_model):
    """A withdrawal removes the cards at once and logs nothing."""
    _consent()
    meals = _logged("meal_items")
    at = _run(monkeypatch)
    _button(at, "Draft entries from my messages").click()
    at.run(timeout=30)
    assert "Save decisions" in _labels(at)
    _button(at, "Withdraw this consent").click()
    at.run(timeout=30)
    assert "Save decisions" not in _labels(at)
    assert "Give this consent" in _labels(at)
    assert _logged("meal_items") == meals


def test_a_coach_sees_no_drafts(monkeypatch):
    """The coach's Messages page has neither the consent nor the button."""
    store_account("coach", "Coach Sam")
    _user("gym-mia", "gymer", "Mia")
    _pair(USER_ID, "gym-mia")
    at = _run(monkeypatch)
    assert "Consent (Art. 9 GDPR)" not in texts(at)
    assert not any("Draft entries" in label for label in _labels(at))


def test_a_missing_instruction_says_so_and_calls_no_model(
    monkeypatch, gymer_thread, fake_model, tmp_path
):
    """Without the owner's instruction file the press shows the fixed message, with no call."""
    _consent()
    monkeypatch.setattr(config, "DRAFT_PROMPT_PATH", tmp_path / "missing.md")
    at = _run(monkeypatch)
    _button(at, "Draft entries from my messages").click()
    at.run(timeout=30)
    assert "draft_entries_system.md" in "\n".join(str(item.value) for item in at.error)
    assert fake_model.calls == []


def test_a_card_has_no_choice_until_the_gymer_picks_one(monkeypatch, gymer_thread, fake_model):
    """Saving with a card left undecided logs nothing and asks again, naming that card (T11.19)."""
    _consent()
    meals = _logged("meal_items")
    at = _run(monkeypatch)
    _button(at, "Draft entries from my messages").click()
    at.run(timeout=30)
    actions = [item for item in at.button_group if item.label == "Decision"]
    assert [action.value for action in actions] == [None, None]
    _decide(at, "approve", None)
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert _logged("meal_items") == meals
    named = "Card 2 (Weight): Choose Approve or Reject for this card."
    # Above the cards and again at the card itself.
    assert [str(item.value) for item in at.error].count(named) == 2
    assert "Save decisions" in _labels(at)


def test_approving_a_changed_card_logs_the_values_shown(monkeypatch, gymer_thread, fake_model):
    """Grams changed under Change the values and then approved are logged as changed."""
    _consent()
    at = _run(monkeypatch)
    _button(at, "Draft entries from my messages").click()
    at.run(timeout=30)
    [grams] = [item for item in at.number_input if item.label == "Grams"]
    grams.set_value(150.0)
    _decide(at, "approve", "reject")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT food_name, grams FROM meal_items WHERE user_id = ? ORDER BY id DESC",
            (USER_ID,),
        ).fetchone()
    assert (row["food_name"], row["grams"]) == (EGG, 150.0)
    assert "Saved. Entries logged: 1." in _success(at)


def _press(at: AppTest) -> None:
    """Press the draft button and run the page."""
    _button(at, "Draft entries from my messages").click()
    at.run(timeout=30)


def test_a_press_counts_against_the_session_limit(monkeypatch, gymer_thread, fake_model):
    """With the session's limit reached, a press says so and calls no model."""
    _consent()
    limiter = guard.RateLimiter(per_session=1)
    assert limiter.try_acquire() is None
    monkeypatch.setattr(account_view, "limiter", lambda: limiter)
    at = _run(monkeypatch)
    _press(at)
    assert fake_model.calls == []
    assert "limit of 1 requests" in "\n".join(str(item.value) for item in at.warning)


def test_a_model_error_shows_its_own_text_and_that_nothing_was_logged(monkeypatch, gymer_thread):
    """A rejected key shows the key's text and the note that nothing more was logged."""
    fake = ScriptedTranslator(plans=[llm.InvalidAPIKeyError(401)], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    _consent()
    at = _run(monkeypatch)
    _press(at)
    assert "API key was rejected" in "\n".join(str(item.value) for item in at.error)
    assert "Nothing more was logged" in "\n".join(str(item.value) for item in at.info)


def test_a_card_shows_what_approve_saves(monkeypatch, gymer_thread, fake_model):
    """The food card shows its grams, day, meal slot and the AI's reading, and the run's place."""
    _consent()
    at = _run(monkeypatch)
    _press(at)
    captions = "\n".join(str(item.value) for item in at.caption)
    assert "100 g · Day:" in captions
    assert "Read by the AI as: Egg, whole, raw, frozen, pasteurized" in captions
    assert "Message 1 of 1 in this run" in captions
    [meal] = [item for item in at.selectbox if item.label == "Meal"]
    assert meal.value == "breakfast"


def test_a_workout_card_is_logged_as_shown_or_as_changed(monkeypatch, gymer_thread):
    """An unchanged workout card logs its sets; changed reps are logged as changed."""
    workout = [{"exercise_id": "squat", "sets": 2, "reps": 5, "weight": 100.0, "unit": "kg"}]
    reply = json.dumps({"foods": [], "weight": None, "workout": workout})
    fake = ScriptedTranslator(plans=[reply, reply], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    _consent()
    sessions = _logged("workout_sessions")
    at = _run(monkeypatch)
    _press(at)
    _decide(at, "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert _logged("workout_sessions") == sessions + 1
    with db.connect() as conn:
        thread = conn.execute("SELECT id FROM coach_clients").fetchone()[0]
        messages.send_message(conn, USER_ID, thread, "Squats again, 2 x 8.")
    _press(at)
    [first, *_] = [item for item in at.number_input if item.label == "Reps"]
    first.set_value(8)
    _decide(at, "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    with db.connect() as conn:
        reps = conn.execute(
            "SELECT exercise_set.reps FROM exercise_sets AS exercise_set"
            " JOIN workout_sessions AS session ON session.id = exercise_set.session_id"
            " WHERE session.user_id = ? ORDER BY exercise_set.id DESC LIMIT 2",
            (USER_ID,),
        ).fetchall()
    assert sorted(row[0] for row in reps) == [5, 8]


def test_a_run_of_an_ended_relationship_is_dropped_on_the_page(
    monkeypatch, gymer_thread, fake_model
):
    """Once the coach ends it and the gymer has a new coach, the old run's cards are gone."""
    _consent()
    at = _run(monkeypatch)
    _press(at)
    assert "Save decisions" in _labels(at)
    _user("coach-new", "coach", "Coach New")
    with db.connect() as conn:
        users.end_relationship(conn, COACH, gymer_thread)
        users.start_relationship(conn, "coach-new", USER_ID)
    at.run(timeout=30)
    assert "Save decisions" not in _labels(at)
    assert "Draft entries from my messages" in _labels(at)


def test_cards_already_drafted_are_saved_if_the_instruction_file_is_gone(
    monkeypatch, gymer_thread, fake_model, tmp_path
):
    """A decision resumes with the run's own instruction, so a missing file blocks no save."""
    _consent()
    meals = _logged("meal_items")
    at = _run(monkeypatch)
    _press(at)
    monkeypatch.setattr(config, "DRAFT_PROMPT_PATH", tmp_path / "missing.md")
    _decide(at, "approve", "reject")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert _logged("meal_items") == meals + 1


def test_a_run_is_dropped_when_the_page_shows_its_ended_thread(
    monkeypatch, gymer_thread, fake_model
):
    """With no other coach, the ended thread's page forgets the paused run and its messages."""
    _consent()
    at = _run(monkeypatch)
    _press(at)
    assert "Save decisions" in _labels(at)
    drafter = at.session_state[f"drafts_drafter_{USER_ID}"]
    thread_id = drafter.thread_id
    with db.connect() as conn:
        users.end_relationship(conn, COACH, gymer_thread)
    at.run(timeout=30)
    assert "Save decisions" not in _labels(at)
    assert drafter.thread_id is None and drafter.relationship_id is None
    saved = drafter.checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
    assert saved is None


def test_a_meal_picked_on_the_card_is_logged(monkeypatch, gymer_thread):
    """A food with no meal named gets its slot from the card's own picker, no expander needed."""
    reply = json.dumps(
        {"foods": [{"food": EGG, "grams": 100.0, "meal": None}], "weight": None, "workout": []}
    )
    fake = ScriptedTranslator(plans=[reply], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    _consent()
    at = _run(monkeypatch)
    _press(at)
    [meal] = [item for item in at.selectbox if item.label == "Meal"]
    assert meal.value is None
    meal.set_value("dinner")
    _decide(at, "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT meal FROM meal_items WHERE user_id = ? ORDER BY id DESC", (USER_ID,)
        ).fetchone()
    assert row["meal"] == "dinner"


def test_the_progress_line_counts_the_messages_passed_over(monkeypatch, gymer_thread):
    """A message with no entry before the one shown is counted as passed over."""
    empty = json.dumps({"foods": [], "weight": None, "workout": []})
    fake = ScriptedTranslator(plans=[empty, _reply()], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    with db.connect() as conn:
        messages.send_message(conn, USER_ID, gymer_thread, "Two eggs and 74 kg again.")
    _consent()
    at = _run(monkeypatch)
    _press(at)
    captions = "\n".join(str(item.value) for item in at.caption)
    assert "Message 2 of 2 in this run · 1 passed over" in captions


def test_the_ai_reading_of_a_food_is_shown_escaped(monkeypatch, gymer_thread):
    """The model's food name is shown on one line with Markdown escaped, never as a link."""
    asked = "oats [tap](https://example.com) $x$\n# Big"
    reply = json.dumps(
        {"foods": [{"food": asked, "grams": 80.0, "meal": None}], "weight": None, "workout": []}
    )
    fake = ScriptedTranslator(plans=[reply], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    _consent()
    at = _run(monkeypatch)
    _press(at)
    [line] = [str(item.value) for item in at.caption if "Read by the AI as" in str(item.value)]
    assert "\\[tap\\]" in line and "\\$x\\$" in line
    assert "\n" not in line and "](https" not in line.replace("\\]", "")


def test_the_consent_can_be_withdrawn_with_only_an_ended_thread(monkeypatch, gymer_thread):
    """With no active coach the consent still shows with its withdraw button, and it works."""
    _consent()
    with db.connect() as conn:
        users.end_relationship(conn, COACH, gymer_thread)
    at = _run(monkeypatch)
    assert "Draft entries from my messages" not in _labels(at)
    _button(at, "Withdraw this consent").click()
    at.run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, drafting.PURPOSE) is None
    assert "Withdraw this consent" not in _labels(at)


def test_the_consent_can_be_withdrawn_with_no_conversation(monkeypatch):
    """A gymer with no relationship at all still sees and withdraws a consent they gave."""
    store_account("gymer", "Mia", profile=PROFILE)
    _consent()
    at = _run(monkeypatch)
    _button(at, "Withdraw this consent").click()
    at.run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, drafting.PURPOSE) is None


@pytest.mark.parametrize(
    ("language", "phrases"),
    [
        (
            "en",
            (
                "other people's names included",
                "your conversation with your current coach",
                "including those you sent before giving",
                "today and up to 30 days back",
            ),
        ),
        (
            "de",
            (
                "auch Namen anderer Personen",
                "im Gespräch mit Ihrem aktuellen Coach",
                "auch der vor dieser Einwilligung gesendeten",
                "von heute und bis zu 30 Tagen zurück",
            ),
        ),
    ],
)
def test_the_consent_text_names_what_it_covers(
    monkeypatch, gymer_thread, fake_model, language, phrases
):
    """Consent (a) names other people's names, the current coach, earlier messages, the window."""
    at = _run(monkeypatch, language=language)
    page = texts(at)
    for phrase in phrases:
        assert phrase in page, phrase


def test_a_food_already_logged_that_day_is_flagged_on_its_card(
    monkeypatch, gymer_thread, fake_model
):
    """The same food logged by hand in the same meal and day shows a note; nothing is merged."""
    with db.connect() as conn:
        diary.log_food(
            conn, USER_ID, food_name=EGG, grams=50.0, meal="breakfast", day=metrics.berlin_day()
        )
    _consent()
    at = _run(monkeypatch)
    _press(at)
    notes = "\n".join(str(item.value) for item in at.warning)
    assert "Already logged on" in notes and "50 g (Breakfast)" in notes
    assert _logged("meal_items") == 1  # the note merges or changes nothing


def test_a_consent_to_an_older_text_can_be_withdrawn_on_the_thread(monkeypatch, gymer_thread):
    """With the text changed, the thread offers Withdraw beside Give, and it closes the row."""
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, drafting.PURPOSE, "0123456789ab")  # an older text
    at = _run(monkeypatch)
    assert "Give this consent" in _labels(at) and "Withdraw this consent" in _labels(at)
    _button(at, "Withdraw this consent").click()
    at.run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, drafting.PURPOSE) is None
    assert "Withdraw this consent" not in _labels(at)


# --- One meal for all the food cards, and the refused card named (T11.19) ------------------------

KALE = "Kale, frozen, cooked, boiled, drained, with salt"


def _two_foods(monkeypatch, *, egg_meal=None, kale_grams=150.0, foods=2) -> ScriptedTranslator:
    """Replace the draft model with one whose reply has the foods, a weight and a workout."""
    found = [
        {"food": EGG, "grams": 100.0, "meal": egg_meal},
        {"food": KALE, "grams": kale_grams, "meal": None},
    ]
    reply = json.dumps(
        {
            "foods": found[:foods],
            "weight": {"value": 74.0, "unit": "kg"},
            "workout": [
                {"exercise_id": "squat", "sets": 2, "reps": 5, "weight": 60.0, "unit": "kg"}
            ],
        }
    )
    fake = ScriptedTranslator(plans=[reply], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    return fake


def _drafted(monkeypatch, language: str = "en") -> AppTest:
    """Give consent (a), open Messages and press the draft button; return the page with cards."""
    _consent()
    at = _run(monkeypatch, language=language)
    label = "Draft entries from my messages" if language == "en" else "Einträge aus meinen"
    [button] = [item for item in at.button if item.label.startswith(label)]
    button.click()
    return at.run(timeout=30)


def _meal_choices(at: AppTest, label: str = "Meal") -> list:
    """Return the cards' own meal selectors, in card order."""
    return [item for item in at.selectbox if item.label == label]


def _for_all(at: AppTest, label: str = "Meal for all food cards"):
    """Return the one meal selector for all the food cards, or None when it is not shown."""
    found = [item for item in at.selectbox if item.label == label]
    return found[0] if found else None


def _logged_meals() -> list[tuple[str, str]]:
    """Return the gymer's food entries as (food, meal), oldest first."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT food_name, meal FROM meal_items WHERE user_id = ? ORDER BY id", (USER_ID,)
        ).fetchall()
    return [(row["food_name"], row["meal"]) for row in rows]


def _newest_workout() -> list[tuple[str, int, float]]:
    """Return the sets of the gymer's newest workout as (exercise, reps, kg)."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT exercise_id, reps, weight_kg FROM exercise_sets WHERE session_id = "
            "(SELECT max(id) FROM workout_sessions WHERE user_id = ?) ORDER BY set_no",
            (USER_ID,),
        ).fetchall()
    return [(row["exercise_id"], row["reps"], row["weight_kg"]) for row in rows]


def test_one_meal_choice_fills_every_food_card_and_each_card_still_changes_alone(
    monkeypatch, gymer_thread
):
    """One choice sets both food cards; a later change on one leaves the other; Save keeps each."""
    _two_foods(monkeypatch)
    at = _drafted(monkeypatch)
    assert [item.value for item in _meal_choices(at)] == [None, None]
    keys = [item.key for item in _meal_choices(at)]
    _for_all(at).set_value("dinner")
    at.run(timeout=30)
    assert [item.value for item in _meal_choices(at)] == ["dinner", "dinner"]
    # New keys on each choice: a meal changed in the form and not saved cannot outlive it (the
    # browser keeps such a pending value under its key; the ticket's Question phase).
    renewed = [item.key for item in _meal_choices(at)]
    assert len(renewed) == 2 and not set(renewed) & set(keys)
    assert _for_all(at).value is None  # ready for the same choice again
    # A form widget's change counts only with Save (as in the browser): change card 2 and save.
    _meal_choices(at)[1].set_value("snack")
    before = _logged_meals()
    _decide(at, "approve", "approve", "approve", "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert _logged_meals()[len(before) :] == [(EGG, "dinner"), (KALE, "snack")]
    with db.connect() as conn:
        weight = conn.execute(
            "SELECT weight_kg FROM body_measurements WHERE user_id = ? ORDER BY id DESC",
            (USER_ID,),
        ).fetchone()[0]
    # The weight and workout cards are not changed by the choice for all.
    assert weight == 74.0
    assert _newest_workout() == [("squat", 5, 60.0), ("squat", 5, 60.0)]


def test_the_ais_slot_stays_until_the_gymer_picks_one_for_all(monkeypatch, gymer_thread):
    """A slot read from the message shows on its card until the choice for all replaces it."""
    _two_foods(monkeypatch, egg_meal="breakfast")
    at = _drafted(monkeypatch)
    assert [item.value for item in _meal_choices(at)] == ["breakfast", None]
    assert _for_all(at).value is None
    _for_all(at).set_value("lunch")
    at.run(timeout=30)
    assert [item.value for item in _meal_choices(at)] == ["lunch", "lunch"]


@pytest.mark.parametrize("foods", [1, 0])
def test_the_choice_for_all_is_not_shown_with_one_food_card_or_none(
    monkeypatch, gymer_thread, foods
):
    """One food card or none (with a weight and a workout): no choice for all."""
    _two_foods(monkeypatch, egg_meal="breakfast", foods=foods)
    at = _drafted(monkeypatch)
    assert len([item for item in at.button_group if item.label == "Decision"]) == foods + 2
    assert _for_all(at) is None
    assert [item.value for item in _meal_choices(at)] == ["breakfast"] * foods


def test_the_ais_words_are_escaped_when_a_refused_card_has_no_match(monkeypatch, gymer_thread):
    """An unmatched food is named by the AI's words, escaped, so no Markdown in them renders."""
    words = "zzqx **bold** :red[y]"
    reply = json.dumps(
        {"foods": [{"food": words, "grams": 80.0, "meal": "lunch"}], "weight": None, "workout": []}
    )
    fake = ScriptedTranslator(plans=[reply], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    at = _drafted(monkeypatch)
    _decide(at, "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    escaped = chat.escape_markdown(words)
    assert escaped != words
    named = f"Card 1 ({escaped}): Choose a food from the list."
    assert [str(item.value) for item in at.error].count(named) == 2


def test_a_food_card_with_no_grams_is_named_above_the_cards_and_at_the_card(
    monkeypatch, gymer_thread
):
    """Card 2 of three, approved with no grams: named by number and food twice; nothing saved."""
    _two_foods(monkeypatch, egg_meal="breakfast", kale_grams=None)
    at = _drafted(monkeypatch)
    _for_all(at).set_value("lunch")
    at.run(timeout=30)
    before = (_logged("meal_items"), _logged("body_measurements"))
    _decide(at, "approve", "approve", "approve", "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    named = f"Card 2 ({chat.escape_markdown(KALE)}): Enter an amount from 0.1 to 2000 g."
    assert [str(item.value) for item in at.error].count(named) == 2
    assert (_logged("meal_items"), _logged("body_measurements")) == before


def test_a_weight_out_of_range_is_named_by_its_kind(monkeypatch, gymer_thread):
    """Card 3, a weight the check refuses: "Card 3 (Weight)" above and at it; nothing saved."""
    _two_foods(monkeypatch)
    at = _drafted(monkeypatch)
    _for_all(at).set_value("lunch")
    at.run(timeout=30)

    def out_of_range(*_args, **_kwargs):
        """Refuse the weight as the range check does (the card's own input keeps to the range)."""
        raise diary.DiaryError("diary.weight_range")

    monkeypatch.setattr(drafting, "_weight", out_of_range)
    before = (_logged("meal_items"), _logged("body_measurements"))
    _decide(at, "approve", "approve", "approve", "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    errors = [str(item.value) for item in at.error]
    assert sum(text.startswith("Card 3 (Weight): Enter a weight from") for text in errors) == 2
    assert (_logged("meal_items"), _logged("body_measurements")) == before


def test_the_choice_for_all_and_the_named_card_in_german(monkeypatch, gymer_thread):
    """The choice for all and the refused card's name read in German."""
    _two_foods(monkeypatch, kale_grams=None)
    at = _drafted(monkeypatch, language="de")
    choice = _for_all(at, "Mahlzeit für alle Essenskarten")
    choice.set_value("dinner")
    at.run(timeout=30)
    assert [item.value for item in _meal_choices(at, "Mahlzeit")] == ["dinner", "dinner"]
    _decide(at, "approve", "approve", "approve", "approve")
    [save] = [item for item in at.button if item.label == "Entscheidungen speichern"]
    save.click()
    at.run(timeout=30)
    errors = [str(item.value) for item in at.error]
    assert sum(text.startswith(f"Karte 2 ({chat.escape_markdown(KALE)}):") for text in errors) == 2


# --- The logo (T11.27) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "button", "working"),
    [
        ("en", "Draft entries from my messages", "Reading your messages and drafting entries…"),
        ("de", "Einträge aus meinen Nachrichten entwerfen", "Ihre Nachrichten werden gelesen"),
    ],
)
def test_the_logo_works_while_the_model_drafts_and_goes_after(
    monkeypatch, gymer_thread, fake_model, language, button, working
):
    """The model is called with the logo in working, labelled; the next run shows no logo."""
    log = LogoLog(monkeypatch)
    log.on_structured_calls(ScriptedTranslator)
    _consent()
    at = _run(monkeypatch, language=language)
    _button(at, button).click()
    at.run(timeout=30)
    assert log.at_call == ["working"]
    assert working in log.labels[0]
    assert logo_states(at) == []  # the cards' run: no moment, no spinner left


def test_saving_a_draft_s_entries_plays_done_once(monkeypatch, gymer_thread, fake_model):
    """The save's rerun draws done beside its success note; the run after draws nothing."""
    _consent()
    at = _run(monkeypatch)
    _press(at)
    _decide(at, "approve", "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert logo_states(at) == ["done"] and "Saved. Entries logged: 2." in _success(at)
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_save_with_every_card_rejected_plays_nothing(monkeypatch, gymer_thread, fake_model):
    """Nothing logged is no success to celebrate."""
    _consent()
    at = _run(monkeypatch)
    _press(at)
    _decide(at, "reject", "reject")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_model_error_plays_error_once(monkeypatch, gymer_thread):
    """A rejected key: error in the run that shows its box, nothing in the next."""
    fake = ScriptedTranslator(plans=[llm.InvalidAPIKeyError(401)], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    _consent()
    at = _run(monkeypatch)
    _press(at)
    assert logo_states(at) == ["error"] and at.error
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_missing_instruction_plays_error(monkeypatch, gymer_thread, fake_model, tmp_path):
    """The press that finds no instruction file wobbles the logo."""
    _consent()
    monkeypatch.setattr(config, "DRAFT_PROMPT_PATH", tmp_path / "missing.md")
    at = _run(monkeypatch)
    _press(at)
    assert logo_states(at) == ["error"]


def test_a_store_failure_in_the_run_plays_error(monkeypatch, gymer_thread, fake_model):
    """The store failing inside the drafting run is the press's failure."""

    def unavailable(*args, **kwargs):
        """Fail as the store does when its file cannot be opened."""
        raise account_service.StoreUnavailable

    _consent()
    at = _run(monkeypatch)
    monkeypatch.setattr(store_drafts, "undrafted_messages", unavailable)
    _press(at)
    assert logo_states(at) == ["error"]


def test_the_rate_limit_plays_nothing(monkeypatch, gymer_thread, fake_model):
    """A pause, not a failure: the warning only."""
    _consent()
    limiter = guard.RateLimiter(per_session=1)
    assert limiter.try_acquire() is None
    monkeypatch.setattr(account_view, "limiter", lambda: limiter)
    at = _run(monkeypatch)
    _press(at)
    assert at.warning and logo_states(at) == []


def test_a_save_then_a_failed_draft_plays_error(monkeypatch, gymer_thread):
    """One message's cards saved, then the model fails on the next: error, both texts shown."""
    fake = ScriptedTranslator(
        plans=[_reply(), llm.InvalidAPIKeyError(401)], model_name=config.DRAFT_MODEL
    )
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    with db.connect() as conn:
        messages.send_message(conn, USER_ID, gymer_thread, "Two more eggs at lunch")
    _consent()
    at = _run(monkeypatch)
    _press(at)
    _decide(at, "approve", "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert "Saved. Entries logged: 2." in _success(at)
    assert "API key was rejected" in "\n".join(str(item.value) for item in at.error)
    assert logo_states(at) == ["error"]


def test_a_draft_save_that_completes_the_week_draws_one_done(monkeypatch, gymer_thread, fake_model):
    """Two moments of one save, the entries and the seventh day: both played, one logo drawn."""
    week = WeekLog(monkeypatch)
    _consent()
    at = _run(monkeypatch)
    _press(at)
    _decide(at, "approve", "approve")
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert week.played == [("messages", "done"), ("messages", "done")]
    assert logo_states(at) == ["done"]
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_save_whose_write_fails_plays_error(monkeypatch, gymer_thread, fake_model):
    """The store failing on the save is the save's failure: error, and nothing logged."""

    def unavailable(*args, **kwargs):
        """Fail as the store does when its file cannot be opened."""
        raise account_service.StoreUnavailable

    _consent()
    at = _run(monkeypatch)
    _press(at)
    _decide(at, "approve", "approve")
    monkeypatch.setattr(store_drafts, "save_step", unavailable)
    _button(at, "Save decisions").click()
    at.run(timeout=30)
    assert at.error and logo_states(at) == ["error"]
    assert _logged("meal_items") == 0


def test_a_press_while_a_moment_still_shows_draws_both(monkeypatch, gymer_thread, fake_model):
    """A moment waiting in the press's run: the working logo has a key of its own."""
    log = LogoLog(monkeypatch)
    log.on_structured_calls(ScriptedTranslator)
    _consent()
    at = _run(monkeypatch)
    at.session_state[brand_motion._moment_key(drafts_view.PAGE)] = "done"
    _press(at)
    assert not at.exception
    assert {"done", "working"} <= set(log.drawn)
    assert log.at_call == ["working"]


def test_cards_just_made_fade_in_once_and_lift_on_hover(monkeypatch, gymer_thread, fake_model):
    """The run that first shows the cards keys them to fade, a rerun not; each card is keyed."""
    _consent()
    at = _run(monkeypatch)
    _press(at)
    assert len(keys_starting(at, drafts_view.FADE_KEY_PREFIX)) == 1
    assert len(keys_starting(at, drafts_view.CARD_KEY_PREFIX)) == 2
    at.run(timeout=30)
    assert keys_starting(at, drafts_view.FADE_KEY_PREFIX) == []
    assert len(keys_starting(at, drafts_view.CARD_KEY_PREFIX)) == 2
