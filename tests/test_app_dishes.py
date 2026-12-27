"""UI tests for dish suggestions on the gymer's Meal plan page (T11.9, feature 34, AC-49).

The page offers consent (d) in one click, the day's AI suggestions left and a button per meal of
the plan. The dishes show the coach's recipes first and the AI's dishes labelled as AI-generated
(in English and German) with a YouTube search link built in code; nothing is logged before the
gymer picks a dish and then approves it. The run's tokens and cost show as in the chat.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from streamlit.testing.v1 import AppTest

from src import config, dishes, guard, i18n, meal_plans, metrics
from src import recipes as recipe_service
from src.store import ai_consents, db, dish_counts, recipe_comments, records, users
from src.store.access import NotFound
from src.tools.food import FoodTableError
from tests.fakes import ScriptedTranslator
from tests.test_app_account import USER_ID, button
from tests.test_app_meal_plan import (
    COACH,
    PECANS,
    _meal_plan_page,
    _page_text,
    coached,  # noqa: F401 (a fixture used by name)
)
from views import account as account_view
from views import resources

pytestmark = pytest.mark.usefixtures("no_env_key", "coached")

AI_DISH = "Candied pecans"
USAGE = {"input_tokens": 1200, "output_tokens": 300, "total_tokens": 1500}


def _reply(*names: str, grams: float = 150.0) -> str:
    """Return a model reply naming dishes of breakfast's pecans."""
    return json.dumps(
        {
            "dishes": [
                {"dish": name, "foods": [{"food": PECANS, "grams": grams}], "basics": ["salt"]}
                for name in names
            ]
        }
    )


@pytest.fixture
def prompt(monkeypatch, tmp_path):
    """Write the owner's instruction to a test file the page reads."""
    path = tmp_path / "dish_suggestions_system.md"
    path.write_text("Name well-known dishes. Test prompt.", encoding="utf-8")
    monkeypatch.setattr(config, "DISH_PROMPT_PATH", path)
    return path


@pytest.fixture
def fake_model(monkeypatch):
    """Replace the dish model with a scripted fake that records its requests."""
    fake = ScriptedTranslator(plans=[_reply(AI_DISH)], model_name=config.DISH_MODEL, usage=USAGE)
    monkeypatch.setattr(resources, "dish_model", lambda: fake)
    return fake


def _consent():
    """Give the signed-in gymer's consent (d) to the current text."""
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, dishes.PURPOSE, dishes.consent_version())


def _recipe(name="Pecan crunch", grams=100.0) -> int:
    """Save the coach's recipe of pecans; return its ID."""
    with db.connect() as conn:
        return recipe_service.save_recipe(
            conn, COACH, None, name=name, steps="Toast them.", rows=[(PECANS, grams)]
        )


def _logged() -> list[tuple]:
    """Return the gymer's meal items as (food, grams, recipe mark)."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT food_name, grams, from_recipe FROM meal_items WHERE user_id = ? ORDER BY id",
            (USER_ID,),
        )
        return [tuple(row) for row in rows]


def _press(at: AppTest, meal: str = "breakfast", label: str = "Suggest dishes") -> AppTest:
    """Pick a meal and press the button (its label in the page's language)."""
    (picker,) = [item for item in at.button_group if item.key == "dishes_meal"]
    picker.set_value(meal).run(timeout=30)
    return button(at, label).click().run(timeout=30)


def _links(at: AppTest) -> list:
    """Return the page's link buttons."""
    return list(at.get("link_button"))


# --- Consent (d) ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "consent", "give"),
    [
        ("en", "Consent (Art. 9 GDPR) to AI dish suggestions", "Give this consent"),
        ("de", "Einwilligung (Art. 9 DSGVO) in KI-Gerichtsvorschläge", "Einwilligung erteilen"),
    ],
)
def test_consent_d_names_its_purpose_and_recipients_and_is_given_in_one_click(
    monkeypatch, language, consent, give
):
    """The text names OpenRouter and the provider; one click stores it with its version."""
    at = _meal_plan_page(monkeypatch, language)
    text = _page_text(at)
    assert consent in text and "OpenRouter" in text and dishes.model_provider() in text
    button(at, give).click().run(timeout=30)
    with db.connect() as conn:
        stored = ai_consents.current(conn, USER_ID, dishes.PURPOSE)
    assert stored["text_version"] == dishes.consent_version()


def test_consent_d_is_withdrawn_in_one_click(monkeypatch):
    """Withdraw: the store's consent is closed and the page says the plan stays with the app."""
    _consent()
    at = _meal_plan_page(monkeypatch)
    button(at, "Withdraw this consent").click().run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, dishes.PURPOSE) is None
    assert "Consent withdrawn" in "\n".join(str(item.value) for item in at.info)


def _lose_precondition(case: str) -> None:
    """Take away what dish suggestions need: the plan, the coach or the saved profile."""
    with db.connect() as conn:
        if case == "no_plan":
            meal_plans.remove_meal_plan(conn, COACH, USER_ID)
        elif case == "no_coach":
            (relationship,) = conn.execute(
                "SELECT id FROM coach_clients WHERE client_id = ? AND ended_at IS NULL", (USER_ID,)
            ).fetchone()
            users.end_relationship(conn, USER_ID, relationship)
        else:
            for entry in records.list_profile_entries(conn, USER_ID, USER_ID):
                records.delete_record(conn, USER_ID, "profile_entries", entry["id"])


@pytest.mark.parametrize("case", ["no_plan", "no_coach", "no_profile"])
def test_consent_d_can_still_be_withdrawn_in_one_click_where_no_dish_can_be_asked_for(
    monkeypatch, case
):
    """Without a plan, a coach or a profile, an open consent (d) keeps its withdraw button."""
    _consent()
    _lose_precondition(case)
    at = _meal_plan_page(monkeypatch)
    assert not [item for item in at.button_group if item.key == "dishes_meal"]
    button(at, "Withdraw this consent").click().run(timeout=30)
    with db.connect() as conn:
        assert ai_consents.current(conn, USER_ID, dishes.PURPOSE) is None
    assert "Consent withdrawn" in "\n".join(str(item.value) for item in at.info)
    assert "Withdraw this consent" not in {str(item.label) for item in at.button}


def test_no_withdraw_button_shows_where_no_dish_can_be_asked_for_without_consent(monkeypatch):
    """Without a plan and with no consent (d) open, the page offers no consent button at all."""
    _lose_precondition("no_plan")
    at = _meal_plan_page(monkeypatch)
    assert "Withdraw this consent" not in {str(item.label) for item in at.button}


# --- Without consent: the coach's recipes only, no model ----------------------------------------


def test_without_consent_only_the_coach_s_recipe_shows_and_no_model_is_called(
    monkeypatch, prompt, fake_model
):
    """The recipe, scaled to the plan's 150 g, unlabelled as AI; a note; no call; no link."""
    _recipe()
    at = _press(_meal_plan_page(monkeypatch))
    text = _page_text(at)
    assert "Pecan crunch" in text and "1.5× its amounts" in text
    assert "Without your consent above, no AI dish is suggested." in text
    assert "Named by an AI model" not in text
    assert fake_model.calls == [] and not _links(at)
    assert _logged() == []


# --- With consent: the AI's dishes, labelled, with a YouTube link built in code ------------------


@pytest.mark.parametrize(
    ("language", "label", "word", "credit"),
    [
        ("en", "Named by an AI model", "recipe", "The dishes' values come from the USDA table"),
        ("de", "Von einem KI-Modell", "Rezept", "Die Werte der Gerichte stammen aus der USDA"),
    ],
)
def test_an_ai_dish_is_labelled_and_links_to_a_youtube_search_built_in_code(
    monkeypatch, prompt, fake_model, language, label, word, credit
):
    """The AI label, the USDA credit, and the configured search URL with the name and word."""
    _consent()
    press = "Gerichte vorschlagen" if language == "de" else "Suggest dishes"
    at = _press(_meal_plan_page(monkeypatch, language), label=press)
    text = _page_text(at)
    assert AI_DISH in text and label in text and dishes.model_provider() in text
    # The AI dish's own label (not the intro above it) says the app checks no allergens, as its
    # basics and a recipe found on YouTube may add other ingredients.
    labels = "\n".join(str(item.value) for item in at.info)
    if language == "en":
        assert "not allergens or intolerances" in labels
        assert "YouTube may add other ingredients" in labels
    else:
        assert "keine Allergene oder Unverträglichkeiten" in labels
        assert "auf YouTube finden, können weitere Zutaten hinzufügen" in labels
    # The credit under the dishes, in the page's language and with the source line, not only the
    # plan's own caption above them.
    # The line names FoodData Central and, since T11.20, the data types of the dishes' foods: the
    # pecans are a Foundation food of the committed table.
    source = i18n.t("usda.source_line", language, source="USDA FoodData Central: Foundation Foods")
    assert any(credit in str(item.value) and source in str(item.value) for item in at.caption)
    (link,) = _links(at)
    parts = urlsplit(link.proto.url)
    assert link.proto.url.startswith(config.DISH_SEARCH_URL)
    assert parse_qs(parts.query) == {"search_query": [f"{AI_DISH} {word}"]}
    assert "YouTube (Google)" in link.proto.help and "new tab" in link.proto.help.replace(
        "neuen Tab", "new tab"
    )
    assert len(fake_model.calls) == 1


def test_the_suggestion_s_tokens_and_cost_show_and_the_count_goes_down(
    monkeypatch, prompt, fake_model
):
    """The run's tokens show as in the chat, and the day's AI suggestions left drop by one."""
    _consent()
    at = _meal_plan_page(monkeypatch)
    assert f"AI suggestions left today: {config.DISH_DAILY_LIMIT} of" in _page_text(at)
    at = _press(at)
    text = _page_text(at)
    assert "1,500 tokens" in text
    assert f"AI suggestions left today: {config.DISH_DAILY_LIMIT - 1} of" in text


def test_a_dish_that_fails_the_checks_is_not_shown(monkeypatch, prompt, fake_model):
    """140 g of pecans drops the plan's day below the floor: the dish is dropped and counted."""
    fake_model.plans[:] = [_reply("Too few pecans", grams=140.0)]
    _consent()
    at = _press(_meal_plan_page(monkeypatch))
    text = _page_text(at)
    assert "Too few pecans" not in text
    assert "None of the AI's dishes passed the app's checks" in text
    assert "did not pass the app's checks and are not shown: 1" in text


def test_at_the_daily_limit_the_page_says_so_and_calls_nothing(monkeypatch, prompt, fake_model):
    """The day's suggestions used: a note, no model call, and the recipe still offered."""
    _consent()
    _recipe()
    with db.connect() as conn:
        for _ in range(config.DISH_DAILY_LIMIT):
            dish_counts.try_count(conn, USER_ID, metrics.berlin_day(), config.DISH_DAILY_LIMIT)
    at = _press(_meal_plan_page(monkeypatch))
    assert "You have used today's" in _page_text(at)
    assert fake_model.calls == []


# --- Two pauses: the pick, then the approval -----------------------------------------------------


def test_nothing_is_logged_before_the_pick_and_the_approval(monkeypatch, prompt, fake_model):
    """Pick the AI's dish, then Log it: its pecans are logged as a plain entry, no recipe mark."""
    _consent()
    at = _press(_meal_plan_page(monkeypatch))
    assert _logged() == []
    button(at, "Pick this dish").click().run(timeout=30)
    assert "Log this dish?" in _page_text(at) and _logged() == []
    button(at, "Log it").click().run(timeout=30)
    assert _logged() == [(PECANS, 150.0, None)]
    assert "Entries logged for the dish: 1." in "\n".join(str(i.value) for i in at.success)


def test_back_and_close_log_nothing(monkeypatch, prompt, fake_model):
    """Back to the dishes, then Close: the run ends and nothing is logged."""
    _consent()
    at = _press(_meal_plan_page(monkeypatch))
    button(at, "Pick this dish").click().run(timeout=30)
    button(at, "Back to the dishes").click().run(timeout=30)
    assert "Pick this dish" in [item.label for item in at.button]
    button(at, "Close the suggestions").click().run(timeout=30)
    assert _logged() == []
    assert "Suggest dishes" in [item.label for item in at.button]


@pytest.mark.parametrize(
    ("language", "press", "pick", "log", "rate", "note"),
    [
        (
            "en",
            "Suggest dishes",
            "Pick this dish",
            "Log it",
            "How did you like your coach's recipe?",
            "Your coach and your coach's other clients see only the average and the number of "
            "ratings beside the recipe's name",
        ),
        (
            "de",
            "Gerichte vorschlagen",
            "Dieses Gericht wählen",
            "Eintragen",
            "Wie hat Ihnen das Rezept Ihres Coachs geschmeckt?",
            "Ihr Coach und die anderen Klienten Ihres Coachs sehen nur den Durchschnitt und die "
            "Anzahl der Bewertungen neben dem Namen des Rezepts",
        ),
    ],
)
def test_a_logged_recipe_is_marked_and_offers_a_rating(
    monkeypatch, prompt, fake_model, language, press, pick, log, rate, note
):
    """The recipe goes through its own path (marked); the stars and the reworded note show."""
    recipe_id = _recipe()
    at = _press(_meal_plan_page(monkeypatch, language), label=press)
    button(at, pick).click().run(timeout=30)
    button(at, log).click().run(timeout=30)
    assert _logged() == [(PECANS, 150.0, recipe_id)]
    text = _page_text(at)
    assert rate in text
    # T11.29: the note beside the rating names the coach's other clients as readers too.
    assert note in text
    assert fake_model.calls == []


def test_the_session_limiter_is_the_page_s_own(monkeypatch, prompt, fake_model):
    """The run uses the session's limiter, so a session at its limit makes no AI call."""
    limiter = guard.RateLimiter(per_session=1)
    limiter.try_acquire()
    monkeypatch.setattr(account_view, "limiter", lambda: limiter)
    _consent()
    at = _press(_meal_plan_page(monkeypatch))
    assert fake_model.calls == []
    assert "This session's limit of AI requests is reached" in _page_text(at)


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_short_burst_shows_the_window_s_own_note(monkeypatch, prompt, fake_model, language):
    """The limiter's per-minute window refused: its whole note with the window filled, no call."""
    limiter = guard.RateLimiter(per_window=1, window_seconds=config.RATE_LIMIT_WINDOW_SECONDS)
    limiter.try_acquire()
    monkeypatch.setattr(account_view, "limiter", lambda: limiter)
    _consent()
    _recipe()
    press = "Gerichte vorschlagen" if language == "de" else "Suggest dishes"
    at = _press(_meal_plan_page(monkeypatch, language), label=press)
    text = _page_text(at)
    window = round(config.RATE_LIMIT_WINDOW_SECONDS)
    assert i18n.t("dishes.note.rate_window", language, window=window) in text
    assert fake_model.calls == []


def test_an_unreadable_food_table_shows_its_fixed_text(monkeypatch, prompt, fake_model):
    """The USDA table cannot be read while the AI's dishes are checked: the diary's own text."""

    def unreadable(path=None):
        """Fail as reading a broken table does."""
        raise FoodTableError("broken")

    monkeypatch.setattr(dishes, "load_food_table", unreadable)
    _consent()
    at = _press(_meal_plan_page(monkeypatch))
    text = _page_text(at)
    assert i18n.t("diary.food_table", "en") in text
    # The model answered: the note says the app could not check its dishes, not that it failed.
    assert i18n.t("dishes.note.food_table", "en") in text
    assert i18n.t("dishes.note.model_error", "en") not in text
    assert AI_DISH not in text and _logged() == []
    assert "Suggest dishes" in [item.label for item in at.button]


def test_an_account_gone_at_the_approval_says_so_not_the_suggestion_s_error(
    monkeypatch, prompt, fake_model
):
    """After a table note, the save finds the account gone: "not found", not the table's text."""

    def unreadable(path=None):
        """Fail as reading a broken table does."""
        raise FoodTableError("broken")

    def gone(*args, **kwargs):
        """Answer as the store does for an account deleted in another tab."""
        raise NotFound

    monkeypatch.setattr(dishes, "load_food_table", unreadable)
    _consent()
    _recipe()
    at = _press(_meal_plan_page(monkeypatch))
    assert i18n.t("dishes.note.food_table", "en") in _page_text(at)
    button(at, "Pick this dish").click().run(timeout=30)
    monkeypatch.setattr(recipe_service, "log_recipe", gone)
    button(at, "Log it").click().run(timeout=30)
    assert i18n.t("dishes.not_found", "en") in "\n".join(str(item.value) for item in at.info)
    assert i18n.t("diary.food_table", "en") not in "\n".join(str(item.value) for item in at.error)
    assert _logged() == []


def test_a_model_that_cannot_be_built_shows_why_and_counts_nothing(monkeypatch, prompt):
    """No key: the note that nothing counted, the missing key's own text, the count untouched."""

    def broken():
        """Fail as building the real client does without a key."""
        raise config.MissingAPIKeyError

    monkeypatch.setattr(resources, "dish_model", broken)
    _consent()
    at = _press(_meal_plan_page(monkeypatch))
    text = _page_text(at)
    assert "this did not count as one of today's AI suggestions" in text
    assert i18n.t("key.missing", "en") in text
    with db.connect() as conn:
        assert dish_counts.used_on(conn, USER_ID, metrics.berlin_day()) == 0


def _rated_here(
    monkeypatch, language: str = "en", recipe_id: int | None = None
) -> tuple[AppTest, int]:
    """Log the coach's recipe from a suggestion and rate it 4 on the page; return it and its ID."""
    recipe_id = _recipe() if recipe_id is None else recipe_id
    labels = {
        "en": ("Suggest dishes", "Pick this dish", "Log it"),
        "de": ("Gerichte vorschlagen", "Dieses Gericht wählen", "Eintragen"),
    }[language]
    at = _press(_meal_plan_page(monkeypatch, language), label=labels[0])
    button(at, labels[1]).click().run(timeout=30)
    button(at, labels[2]).click().run(timeout=30)
    at.feedback(key=f"dishes_rating_{recipe_id}").set_value(3).run(timeout=30)
    return at, recipe_id


@pytest.mark.parametrize(
    ("language", "save", "note"),
    [
        ("en", "Save comment", "Your coach reads your comment with your name"),
        ("de", "Kommentar speichern", "Ihr Coach liest Ihren Kommentar mit Ihrem Namen"),
    ],
)
def test_after_the_stars_a_comment_is_offered_and_saved(
    monkeypatch, prompt, fake_model, language, save, note
):
    """T11.25: the comment box with its note follows the stars; a comment is saved for the coach."""
    at, recipe_id = _rated_here(monkeypatch, language)
    assert note in _page_text(at)
    at.text_area(key=f"dishes_comment_text_{recipe_id}").set_value("Crunchy, a bit sweet.")
    at = button(at, save).click().run(timeout=30)
    with db.connect() as conn:
        assert recipe_comments.own_comment(conn, USER_ID, recipe_id) == "Crunchy, a bit sweet."
    assert not [area for area in at.text_area if area.key.startswith("dishes_comment_text_")]
    assert fake_model.calls == []


def test_an_earlier_comment_shows_and_a_save_here_says_it_replaces_it(
    monkeypatch, prompt, fake_model
):
    """A comment written on the Recipes page shows here, with Replace and Delete, not Save."""
    recipe_id = _recipe()
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, recipe_id, factor=1.0, meal="lunch", day=metrics.berlin_day()
        )
        recipe_service.rate_recipe(conn, USER_ID, recipe_id, 5)
        recipe_service.save_comment(conn, USER_ID, recipe_id, "Great after training.")
    at, _ = _rated_here(monkeypatch, recipe_id=recipe_id)
    assert "Great after training." in [str(item.value) for item in at.text]
    labels = [item.label for item in at.button]
    assert "Replace my comment" in labels and "Delete my comment" in labels
    assert "Save comment" not in labels
    at = button(at, "Delete my comment").click().run(timeout=30)
    with db.connect() as conn:
        assert recipe_comments.own_comment(conn, USER_ID, recipe_id) is None
    assert "Comment deleted." in _page_text(at)


def test_a_new_suggestion_run_closes_an_open_comment_box(monkeypatch, prompt, fake_model):
    """T11.25: pressing "Suggest dishes" again leaves no earlier recipe's comment box open."""
    at, _ = _rated_here(monkeypatch)
    assert [area for area in at.text_area if area.key.startswith("dishes_comment_text_")]
    at = _press(at)
    assert not [area for area in at.text_area if area.key.startswith("dishes_comment_text_")]


def test_no_comment_closes_the_box_and_stores_nothing(monkeypatch, prompt, fake_model):
    """T11.25: "No comment" leaves the stars as they are and stores no comment."""
    at, recipe_id = _rated_here(monkeypatch)
    at = button(at, "No comment").click().run(timeout=30)
    assert not [area for area in at.text_area if area.key.startswith("dishes_comment_text_")]
    with db.connect() as conn:
        assert recipe_comments.own_comment(conn, USER_ID, recipe_id) is None
        assert conn.execute("SELECT count(*) FROM recipe_ratings").fetchone()[0] == 1
