"""UI tests for the coach's Recipe library and the gymer's Recipes page (T11.8, AC-48).

The coach writes, edits and deletes recipes and sees a recipe's average only from the minimum number
of raters who share nutrition, never a client's stars. The gymer reads their current coach's
recipes, once they have saved a profile, with the not-checked note and the USDA credit; logs one at
a portion they choose, each food marked as from the recipe; and rates a recipe they logged, told
what the coach sees of it, and may add a comment beside the stars (T11.25), which the coach reads
with the client's name, audited, behind a toggle. The coach's steps and the comments show with
images and links as plain text. English and German.
"""

import sqlite3
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Expander

from src import chat, config, demo, diary, i18n, metrics
from src import recipes as recipe_service
from src.realtime import server as realtime_server
from src.store import db, ratings, recipe_comments, records, users, video_clicks
from src.store import recipes as store_recipes
from tests.fakes import filters_by_substring
from tests.test_app_account import PROFILE, USER_ID, button, signed_in, start, store_account
from tests.test_app_meal_plan import PECANS
from tests.test_app_my_data import demo_store_is_fresh, start_demo  # noqa: F401 (a fixture)
from tests.test_app_sharing import open_page
from tests.test_app_today import POLLOCK, SUNDAY
from tests.test_brand_motion import LogoLog, logo_states
from views import account, navigation, recipe_library
from views import recipes as recipes_view

pytestmark = pytest.mark.usefixtures("no_env_key")

COACH = "coach-kai-t118"
NAME = "Pecan pollock bake"
# Markdown with an image and a link: the image must not load and the link must not be one.
STEPS = (
    "**Heat** the oven. ![tracker](https://example.invalid/pixel.png) "
    "See [my site](https://example.invalid/page) or https://example.invalid/bare."
)


def _page_text(at: AppTest) -> str:
    """Return every caption, Markdown, message and subheader of the page as one text."""
    parts = [
        *at.caption,
        *at.markdown,
        *at.error,
        *at.subheader,
        *at.info,
        *at.success,
        *at.warning,
    ]
    return "\n".join(str(part.value) for part in parts)


def _recipe(conn, coach: str = COACH, name: str = NAME) -> int:
    """Save the coach's two-food recipe; return its ID."""
    return recipe_service.save_recipe(
        conn, coach, None, name=name, steps=STEPS, rows=[(PECANS, 50.0), (POLLOCK, 200.0)]
    )


def _gymer_items() -> list[dict]:
    """Return the canary gymer's meal items, read as the gymer."""
    with db.connect() as conn:
        return records.list_meal_items(conn, USER_ID, USER_ID)


@pytest.fixture
def coached():
    """Store the canary gymer with a profile, a coach sharing nutrition and a recipe; return it."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        users.create_user(conn, COACH, "coach", "Coach Kai")
        relationship = users.start_relationship(conn, COACH, USER_ID)
        users.set_consent(conn, USER_ID, relationship, "nutrition", True)
        return {"relationship": relationship, "recipe": _recipe(conn)}


def _recipes_page(monkeypatch, language: str = "en") -> AppTest:
    """Open the gymer's Recipes page."""
    return open_page(start(monkeypatch, user=signed_in(), language=language), navigation.RECIPES)


# --- The gymer's Recipes page ---------------------------------------------------------------------


def test_the_gymer_reads_the_coach_s_recipe_with_its_notes(monkeypatch, coached):
    """The coach's name, the foods and total, the steps, the not-checked note and USDA's credit."""
    text = _page_text(_recipes_page(monkeypatch))
    assert "Recipes by Coach Kai, shared with all their clients." in text
    assert f"{PECANS}: 50 g" in text and f"{POLLOCK}: 200 g" in text
    assert "Total:" in text
    assert "**Heat** the oven." in text
    assert "These are your coach's recipes, not the app's." in text
    assert "does not check them for allergens or intolerances" in text
    assert "does not check a coach's qualifications" in text
    # The credit names the recipe's foods' data type (T11.20): both are Foundation foods.
    assert "Source: USDA FoodData Central: Foundation Foods (CC0)" in text
    assert "Log this recipe to rate it." in text


def test_the_steps_load_no_image_and_hold_no_link(monkeypatch, coached):
    """The image is its alt text and each link plain, escaped text; the address stays readable."""
    at = _recipes_page(monkeypatch)
    [steps] = [str(m.value) for m in at.markdown if "Heat" in str(m.value)]
    assert "![" not in steps and "](" not in steps
    assert "tracker" in steps and "my site" in steps
    assert "https:" + recipe_service.WORD_JOINER + "//example.invalid/bare" in steps


def test_the_gymer_logs_the_recipe_at_a_portion(monkeypatch, coached):
    """Half a portion: each food at half its grams for the chosen meal, marked from the recipe."""
    at = _recipes_page(monkeypatch)
    at.segmented_control(key="recipes_meal").set_value("lunch")
    at.select_slider(key=f"recipe_portion_{coached['recipe']}").set_value(0.5).run(timeout=30)
    assert f"{PECANS}: 25 g" in _page_text(at)
    at = button(at, "Log this recipe").click().run(timeout=30)
    assert "Recipe logged." in _page_text(at)
    items = _gymer_items()
    assert [(i["food_name"], i["grams"], i["meal"]) for i in items] == [
        (PECANS, 25.0, "lunch"),
        (POLLOCK, 100.0, "lunch"),
    ]
    assert {i["from_recipe"] for i in items} == {coached["recipe"]}


@pytest.mark.parametrize(
    ("language", "log", "hint"),
    [
        ("en", "Log this recipe", "Pick a meal at the top of the page to log this recipe."),
        (
            "de",
            "Dieses Rezept erfassen",
            "Wählen Sie oben auf der Seite eine Mahlzeit, um dieses Rezept zu erfassen.",
        ),
    ],
)
def test_logging_needs_a_meal_and_says_so(monkeypatch, coached, language, log, hint):
    """The Log button stays off until a meal is picked, with a line that says why (T11.55)."""
    at = _recipes_page(monkeypatch, language)
    assert button(at, log).disabled
    assert hint in [item.value for item in at.caption]
    at.segmented_control(key="recipes_meal").set_value("dinner").run(timeout=30)
    assert not button(at, log).disabled
    assert hint not in [item.value for item in at.caption]


@pytest.mark.parametrize(
    ("language", "note"),
    [
        ("en", "With few ratings your coach or another client may still work out your rating"),
        (
            "de",
            "Bei wenigen Bewertungen können Ihr Coach oder ein anderer Klient Ihre Bewertung "
            "trotzdem erschließen",
        ),
    ],
)
def test_a_gymer_who_logged_it_rates_it_and_is_told_what_the_coach_sees(
    monkeypatch, coached, language, note
):
    """Stars appear after a log; a rating is saved; the note on what the coach may work out."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    at = _recipes_page(monkeypatch, language)
    assert note in _page_text(at)
    at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(3).run(timeout=30)
    with db.connect() as conn:
        assert ratings.own_rating(conn, USER_ID, coached["recipe"]) == 4
    # Reloading the page shows the saved rating and saves nothing new.
    at = _recipes_page(monkeypatch, language)
    assert at.feedback(key=f"recipe_rating_{coached['recipe']}").value == 3
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM recipe_ratings").fetchone()[0] == 1


def _today():
    """Return today's Berlin date, the diary's day."""
    return metrics.berlin_day()


@pytest.mark.parametrize("own", [None, 2], ids=["first-rating", "new-rating"])
def test_a_rating_the_store_cannot_save_is_tried_once(monkeypatch, coached, own):
    """The store fails on every write: one try, its error once, the saved stars shown again."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
        if own is not None:
            ratings.rate_recipe(conn, USER_ID, coached["recipe"], own)
    tries = []

    def locked(*args, **kwargs):
        """Count the try and fail as SQLite does on a locked file."""
        tries.append(args)
        raise sqlite3.OperationalError("the file is locked")

    monkeypatch.setattr(ratings, "rate_recipe", locked)
    key = f"recipe_rating_{coached['recipe']}"
    at = _recipes_page(monkeypatch)
    at = at.feedback(key=key).set_value(4).run(timeout=30)
    assert len(tries) == 1
    assert [str(error.value) for error in at.error] == [i18n.t("account.store_unavailable", "en")]
    # The stars show what the store holds, not the pick it could not save.
    assert at.feedback(key=key).value == (None if own is None else own - 1)
    at = at.run(timeout=30)
    assert len(tries) == 1 and not at.error
    assert at.feedback(key=key).value == (None if own is None else own - 1)


def test_the_stars_are_drawn_with_no_default_value(monkeypatch, coached):
    """The saved rating reaches the stars through their key only, never as a default."""
    # Streamlit logs a warning when a widget has a default and its key is also set through
    # st.session_state, as the page does after each rating; with no default it logs nothing.
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
        ratings.rate_recipe(conn, USER_ID, coached["recipe"], 3)
    drawn = []
    feedback = st.feedback

    def recorded(*args, **kwargs):
        """Record the call's keyword arguments, then draw the stars as Streamlit does."""
        drawn.append(kwargs)
        return feedback(*args, **kwargs)

    monkeypatch.setattr(st, "feedback", recorded)
    key = f"recipe_rating_{coached['recipe']}"
    at = _recipes_page(monkeypatch)
    assert at.feedback(key=key).value == 2
    at.feedback(key=key).set_value(4).run(timeout=30)
    assert drawn and all(call.get("default") is None for call in drawn)
    with db.connect() as conn:
        assert ratings.own_rating(conn, USER_ID, coached["recipe"]) == 5


SECOND = "Second pollock bake"


def _focused_page(monkeypatch, value: str) -> AppTest:
    """Open the gymer's Recipes page as a link with a recipe parameter does."""
    at = start(monkeypatch, user=signed_in())
    at.query_params[recipes_view.FOCUS_PARAM] = value
    return open_page(at, navigation.RECIPES)


def _expanders(at: AppTest) -> list[tuple[str, bool]]:
    """Return the page's recipe expanders as (label, open on load)."""
    return [(item.label, item.proto.expanded) for item in at.expander]


def test_a_link_opens_its_recipe_alone_and_show_all_brings_the_list_back(monkeypatch, coached):
    """A link from an answered food request (T11.21) shows that recipe only, open."""
    with db.connect() as conn:
        _recipe(conn, name=SECOND)
    at = _focused_page(monkeypatch, str(coached["recipe"]))
    assert _expanders(at) == [(NAME, True)]
    at = button(at, "Show all recipes").click().run(timeout=30)
    assert sorted(_expanders(at)) == [(NAME, False), (SECOND, False)]
    assert recipes_view.FOCUS_PARAM not in at.query_params


@pytest.mark.parametrize("value", ["999999", "abc", "1²", "", "9" * 5000])
def test_an_unknown_recipe_parameter_shows_the_whole_list(monkeypatch, coached, value):
    """An ID that is not one of the gymer's coach's recipes, or not a number, changes nothing."""
    with db.connect() as conn:
        _recipe(conn, name=SECOND)
    at = _focused_page(monkeypatch, value)
    assert sorted(_expanders(at)) == [(NAME, False), (SECOND, False)]
    assert not [item for item in at.button if item.label == "Show all recipes"]


def test_another_coach_s_recipe_is_never_shown_by_its_id(monkeypatch, coached):
    """The parameter only picks among the store's answer: a foreign recipe shows the own list."""
    with db.connect() as conn:
        users.create_user(conn, "coach-other-t1121", "coach", "Coach Other")
        foreign = _recipe(conn, coach="coach-other-t1121", name="Foreign bake")
    at = _focused_page(monkeypatch, str(foreign))
    assert _expanders(at) == [(NAME, False)]
    assert "Foreign bake" not in _page_text(at)


def test_the_gymer_s_page_in_german(monkeypatch, coached):
    """The heading, the not-checked note and the total are German when German is chosen."""
    text = _page_text(_recipes_page(monkeypatch, "de"))
    assert "Rezepte" in text
    assert "Das sind die Rezepte Ihres Coachs, nicht der App." in text
    assert "Summe:" in text


def test_the_recipes_are_hidden_once_the_relationship_ends(monkeypatch, coached):
    """A former coach's recipes are not shown; the page says recipes come from a current coach."""
    with db.connect() as conn:
        users.end_relationship(conn, USER_ID, coached["relationship"])
    text = _page_text(_recipes_page(monkeypatch))
    assert NAME not in text
    assert "Recipes come from the coach you are connected with." in text


def test_a_coach_with_no_recipes_says_so(monkeypatch, coached):
    """A current coach who has written none."""
    with db.connect() as conn:
        store_recipes.delete_recipe(conn, COACH, coached["recipe"])
    assert "Your coach has not written any recipes yet." in _page_text(_recipes_page(monkeypatch))


@pytest.mark.parametrize(
    ("language", "notice"),
    [
        ("en", "Save your details on My profile first: the app is for adults"),
        ("de", "Speichern Sie zuerst Ihre Angaben unter Mein Profil: Die App ist für Erwachsene"),
    ],
)
def test_the_recipes_show_only_after_the_gymer_saved_a_profile(monkeypatch, language, notice):
    """No declared age yet (the profile's 18+ check): the page asks for it and hides the recipes."""
    store_account("gymer")
    with db.connect() as conn:
        users.create_user(conn, COACH, "coach", "Coach Kai")
        relationship = users.start_relationship(conn, COACH, USER_ID)
        users.set_consent(conn, USER_ID, relationship, "nutrition", True)
        _recipe(conn)
    text = _page_text(_recipes_page(monkeypatch, language))
    assert notice in text
    assert NAME not in text and "Coach Kai" not in text


# --- The coach's Recipe library -----------------------------------------------------------------


@pytest.fixture
def coach_account():
    """Store the canary user as a coach."""
    store_account("coach", name="Coach Kai")


def _library(monkeypatch, language: str = "en") -> AppTest:
    """Open the coach's Recipe library."""
    at = start(monkeypatch, user=signed_in(), language=language)
    return open_page(at, navigation.RECIPE_LIBRARY)


def _add_food(at: AppTest, food: str, grams: float) -> AppTest:
    """Fill the draft's food form and press Add to the recipe."""
    assert filters_by_substring(at.selectbox(key="recipe_food"))
    at.selectbox(key="recipe_food").set_value(food)
    at.number_input(key="recipe_grams").set_value(grams)
    return button(at, "Add to the recipe").click().run(timeout=30)


def _own_recipes() -> list[dict]:
    """Return the canary coach's recipes."""
    with db.connect() as conn:
        return store_recipes.list_recipes(conn, USER_ID)


@pytest.mark.usefixtures("coach_account")
def test_a_coach_writes_and_saves_a_recipe(monkeypatch):
    """Name, steps and two foods; Save stores one recipe with the table's nutrients."""
    at = _library(monkeypatch)
    text = _page_text(at)
    assert "You have no recipes yet." in text
    assert "The app does not check a recipe for allergens or intolerances" in text
    at.text_input(key="recipe_name").set_value(NAME)
    at.text_area(key="recipe_steps").set_value("Bake for 20 minutes.")
    at = _add_food(at, PECANS, 50.0)
    at = _add_food(at, POLLOCK, 200.0)
    assert f"{PECANS}: 50 g" in _page_text(at)
    at = button(at, "Save the recipe").click().run(timeout=30)
    assert "Recipe saved." in _page_text(at)
    [saved] = _own_recipes()
    assert (saved["name"], saved["steps"]) == (NAME, "Bake for 20 minutes.")
    assert [(f["food_name"], f["grams"]) for f in saved["ingredients"]] == [
        (PECANS, 50.0),
        (POLLOCK, 200.0),
    ]
    assert NAME in [str(item.label) for item in at.expander]
    assert "Not enough ratings yet." in _page_text(at)


def _filled_draft(monkeypatch) -> AppTest:
    """Open the library and fill a new recipe's name, steps, video link and one food."""
    at = _library(monkeypatch)
    at.text_input(key="recipe_name").set_value(NAME)
    at.text_area(key="recipe_steps").set_value("Bake for 20 minutes.")
    at.text_input(key="recipe_video").set_value("https://youtu.be/abcDEF12345")
    return _add_food(at, PECANS, 50.0)


def _assert_form_emptied(at: AppTest) -> None:
    """Assert the New recipe form is empty, its text fields reset in the browser too, Save off."""
    fields = (
        at.text_input(key="recipe_name"),
        at.text_area(key="recipe_steps"),
        at.text_input(key="recipe_video"),
    )
    assert [field.value for field in fields] == ["", "", ""]
    # The browser keeps a field's last value unless the server sends a new one (set_value): with
    # only the key removed, the old name came back on the next run and a second Save stored the
    # recipe twice (T11.54, finding B1 of docs/user_tests/BUG_HUNT.md).
    assert all(field.proto.set_value for field in fields)
    assert "No foods in the recipe yet." in _page_text(at)
    assert button(at, "Save the recipe").disabled


@pytest.mark.usefixtures("coach_account")
def test_a_saved_recipe_empties_its_form_so_it_is_not_saved_twice(monkeypatch):
    """After Save, the name, steps, video link and foods are empty, and Save is off."""
    at = button(_filled_draft(monkeypatch), "Save the recipe").click().run(timeout=30)
    assert "Recipe saved." in _page_text(at)
    _assert_form_emptied(at)
    assert [recipe["name"] for recipe in _own_recipes()] == [NAME]


@pytest.mark.usefixtures("coach_account")
def test_a_cancelled_recipe_empties_its_form(monkeypatch):
    """After Cancel, the name, steps, video link and foods are empty, and nothing is stored."""
    at = button(_filled_draft(monkeypatch), "Cancel").click().run(timeout=30)
    _assert_form_emptied(at)
    assert _own_recipes() == []


@pytest.mark.usefixtures("coach_account")
def test_an_edit_after_a_save_fills_the_form_and_saves_a_new_version(monkeypatch):
    """Save, then Edit the same recipe: its fields fill again, and Save keeps one recipe."""
    at = button(_filled_draft(monkeypatch), "Save the recipe").click().run(timeout=30)
    [saved] = _own_recipes()
    # A closed draft and an Edit waiting in the same run: the Edit wins, so the emptying must
    # come first in the editor.
    at.session_state[recipe_library.CLEARED_KEY] = True
    at.session_state[recipe_library.EDIT_KEY] = saved["id"]
    at = at.run(timeout=30)
    assert at.text_input(key="recipe_name").value == NAME
    assert at.text_area(key="recipe_steps").value == "Bake for 20 minutes."
    at.text_area(key="recipe_steps").set_value("Bake for 25 minutes.")
    at = button(at, "Save the recipe").click().run(timeout=30)
    [again] = _own_recipes()
    assert (again["id"], again["steps"]) == (saved["id"], "Bake for 25 minutes.")


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "hint"),
    [("en", "Amounts from 0.1 to 2000 g."), ("de", "Mengen von 0,1 bis 2000 g.")],
)
def test_the_add_food_form_says_its_range(monkeypatch, language, hint):
    """The recipe's food form says its grams range, shown by the browser only on hover (T11.54)."""
    assert hint in [str(item.value) for item in _library(monkeypatch, language).caption]


@pytest.mark.usefixtures("coach_account")
def test_a_recipe_without_a_name_cannot_be_saved_and_the_form_says_why(monkeypatch):
    """Steps and a food but no name: Save stays off, the form says a name is missing."""
    at = _library(monkeypatch)
    at.text_area(key="recipe_steps").set_value("Bake.")
    at = _add_food(at, PECANS, 50.0)
    assert button(at, "Save the recipe").disabled
    assert "To save, still needed: a name." in _page_text(at)
    at.text_input(key="recipe_name").set_value(NAME).run(timeout=30)
    assert not button(at, "Save the recipe").disabled
    assert "still needed" not in _page_text(at)
    assert _own_recipes() == []


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "labels", "note", "needed", "foods"),
    [
        (
            "en",
            ("Name *", "Steps *"),
            "Fields marked * are required.",
            "To save, still needed: a name, the steps, at least one food.",
            "**Foods \\***",
        ),
        (
            "de",
            ("Name *", "Zubereitung *"),
            "Mit * markierte Felder sind Pflichtfelder.",
            "Zum Speichern fehlt noch: ein Name, die Zubereitung, mindestens ein Lebensmittel.",
            "**Lebensmittel \\***",
        ),
    ],
)
def test_the_form_marks_its_required_fields_and_lists_what_is_missing(
    monkeypatch, language, labels, note, needed, foods
):
    """An empty draft: the required fields carry a *, and everything they need is listed."""
    at = _library(monkeypatch, language)
    assert (at.text_input(key="recipe_name").label, at.text_area(key="recipe_steps").label) == (
        labels
    )
    text = _page_text(at)
    assert note in text and needed in text
    # The foods heading is bold with its * escaped, so it renders as a bold label, not as stars.
    assert foods in [str(item.value) for item in at.markdown]


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "warning"),
    [
        ("en", "Every client you are connected with sees every recipe: do not name a client"),
        ("de", "Jeder Klient, mit dem Sie verbunden sind, sieht jedes Rezept: Nennen Sie darin"),
    ],
)
def test_the_coach_is_told_every_client_sees_every_recipe(monkeypatch, language, warning):
    """The intro warns the coach not to name a client or write about anyone's health."""
    assert warning in _page_text(_library(monkeypatch, language))


@pytest.mark.usefixtures("coach_account")
def test_a_food_is_taken_out_and_the_pick_cleared_when_another_recipe_opens(monkeypatch):
    """Take out removes the picked food; Edit on a shorter recipe starts with no pick."""
    with db.connect() as conn:
        _recipe(conn, USER_ID)
        recipe_service.save_recipe(
            conn, USER_ID, None, name="Pecans only", steps="Eat.", rows=[(PECANS, 30.0)]
        )
    at = _library(monkeypatch)
    at = _add_food(at, PECANS, 50.0)
    at = _add_food(at, POLLOCK, 200.0)
    at.selectbox(key="recipe_remove_pick").set_value(1)
    at = button(at, "Take out").click().run(timeout=30)
    assert [row["food_name"] for row in at.session_state["recipe_draft"]["rows"]] == [PECANS]
    at.selectbox(key="recipe_remove_pick").set_value(0)
    edit_buttons = [item for item in at.button if item.label == "Edit"]
    at = edit_buttons[-1].click().run(timeout=30)
    assert at.text_input(key="recipe_name").value == "Pecans only"
    assert at.selectbox(key="recipe_remove_pick").value is None
    assert not at.exception


@pytest.mark.usefixtures("coach_account")
def test_an_edit_keeps_the_recipe_s_id(monkeypatch):
    """Edit opens the draft with the recipe; Save adds a version under the same ID."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    at = _library(monkeypatch)
    at = button(at, "Edit").click().run(timeout=30)
    assert at.text_input(key="recipe_name").value == NAME
    at.text_input(key="recipe_name").set_value("Pecan pollock bake, lighter")
    at = button(at, "Save the recipe").click().run(timeout=30)
    [saved] = _own_recipes()
    assert (saved["id"], saved["name"]) == (recipe_id, "Pecan pollock bake, lighter")


@pytest.mark.usefixtures("coach_account")
def test_delete_asks_first_then_removes_the_recipe(monkeypatch):
    """Delete shows the confirmation; Keep it keeps the recipe; Delete for good removes it."""
    with db.connect() as conn:
        _recipe(conn, USER_ID)
    at = _library(monkeypatch)
    at = button(at, "Delete").click().run(timeout=30)
    assert "Delete this recipe with its ratings?" in _page_text(at)
    at = button(at, "Keep it").click().run(timeout=30)
    assert len(_own_recipes()) == 1
    at = button(at, "Delete").click().run(timeout=30)
    at = button(at, "Delete for good").click().run(timeout=30)
    assert "Recipe deleted." in _page_text(at)
    assert _own_recipes() == []


def _rated_by(recipe_id: int, *stars: int, sharing: bool = True, coach: str = USER_ID) -> None:
    """Make one client of the coach (the canary) per star count, who logged and rated the recipe."""
    with db.connect() as conn:
        for index, count in enumerate(stars):
            client = f"gym-rater-{index}"
            users.create_user(conn, client, "gymer", f"Rater {index}")
            relationship = users.start_relationship(conn, coach, client)
            users.set_consent(conn, client, relationship, "nutrition", sharing)
            records.add_recipe_items(
                conn, client, recipe_id, consumed_on=_today(), meal="lunch", factor=1.0
            )
            ratings.rate_recipe(conn, client, recipe_id, count)


@pytest.mark.usefixtures("coach_account")
def test_the_coach_sees_the_average_from_the_minimum_and_never_who_rated(monkeypatch):
    """Three sharing raters: the average and count; no rater's name anywhere on the page."""
    assert config.RATING_MIN_RATERS == 3
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 3, 4, 5)
    text = _page_text(_library(monkeypatch))
    assert "Rated 4 of 5 by 3 clients." in text
    assert "Rater" not in text and "gym-rater" not in text


@pytest.mark.usefixtures("coach_account")
def test_below_the_minimum_the_coach_sees_no_average_and_no_count(monkeypatch):
    """Two raters: not enough yet, and no number of raters."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 3, 4)
    text = _page_text(_library(monkeypatch))
    assert "Not enough ratings yet." in text
    assert "Rated" not in text and "by 2 clients" not in text


@pytest.mark.usefixtures("coach_account")
def test_ratings_of_clients_who_do_not_share_nutrition_are_not_counted(monkeypatch):
    """Three raters who share nothing count as none."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 5, 5, 5, sharing=False)
    assert "Not enough ratings yet." in _page_text(_library(monkeypatch))


@pytest.mark.usefixtures("coach_account")
def test_the_coach_s_page_in_german(monkeypatch):
    """The heading and the notes are German when German is chosen."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 4, 4, 5)
    text = _page_text(_library(monkeypatch, "de"))
    assert "Rezeptsammlung" in text
    assert "Die App prüft Rezepte nicht auf Allergene oder Unverträglichkeiten" in text
    assert "Von 3 Klienten mit 4,3 von 5 Sternen bewertet." in text


def test_each_role_has_its_recipe_page_and_not_the_other_s():
    """The coach's library and the gymer's page are each registered for their role only."""
    assert navigation.RECIPE_LIBRARY in navigation.PAGES_BY_ROLE["coach"]
    assert navigation.RECIPES not in navigation.PAGES_BY_ROLE["coach"]
    assert navigation.RECIPES in navigation.PAGES_BY_ROLE["gymer"]
    assert navigation.RECIPE_LIBRARY not in navigation.PAGES_BY_ROLE["gymer"]


# --- The coach's own video link and its click count (T11.11, AC-52) -----------------------------

VIDEO = "https://youtu.be/abcDEF12345"


def _with_video(recipe_id: int, coach: str = COACH, link: str = VIDEO) -> None:
    """Save a new version of the coach's recipe with a video link."""
    with db.connect() as conn:
        recipe_service.save_recipe(
            conn,
            coach,
            recipe_id,
            name=NAME,
            steps=STEPS,
            rows=[(PECANS, 50.0), (POLLOCK, 200.0)],
            video_url=link,
        )


def _links(at: AppTest) -> list:
    """Return the page's link buttons."""
    return list(at.get("link_button"))


@pytest.mark.parametrize(
    ("language", "link", "label", "counted_note"),
    [
        ("en", VIDEO, "Watch on YouTube", "Your coach sees how many times"),
        ("en", "https://vimeo.com/42", "Watch on Vimeo", "never by whom"),
        ("de", VIDEO, "Auf YouTube ansehen", "Ihr Coach sieht, wie oft"),
        ("de", "https://vimeo.com/42", "Auf Vimeo ansehen", "nie von wem"),
    ],
)
def test_the_gymer_s_video_button_names_its_site_and_goes_through_the_counting_redirect(
    monkeypatch, coached, language, link, label, counted_note
):
    """With serve.py's redirect mounted: a relative path on the page's origin, the count noted."""
    _with_video(coached["recipe"], link=link)
    monkeypatch.setattr(realtime_server, "mounted", lambda: True)
    [video] = _links(_recipes_page(monkeypatch, language))
    assert video.proto.label == label
    parts = urlsplit(video.proto.url)
    assert (parts.scheme, parts.netloc) == ("", "")
    assert video.proto.url == (
        f"{config.CHAT_MOUNT_PATH}{config.VIDEO_REDIRECT_PATH}/{coached['recipe']}"
    )
    assert counted_note in video.proto.help
    # Shown on the page too: a touch screen opens the link without showing the help.
    assert counted_note in _page_text(_recipes_page(monkeypatch, language))


@pytest.mark.parametrize(
    ("language", "counted_note"),
    [("en", "how many times"), ("de", "wie oft")],
)
def test_without_the_redirect_the_gymer_s_button_opens_the_link_uncounted(
    monkeypatch, coached, language, counted_note
):
    """streamlit run app.py alone: the stored link itself, and no sentence on a count."""
    _with_video(coached["recipe"])
    monkeypatch.setattr(realtime_server, "mounted", lambda: False)
    [video] = _links(_recipes_page(monkeypatch, language))
    assert video.proto.url == VIDEO
    assert "YouTube" in video.proto.help and counted_note not in video.proto.help
    assert counted_note not in _page_text(_recipes_page(monkeypatch, language))


def test_a_recipe_without_a_video_has_no_button(monkeypatch, coached):
    """No link stored: no video button."""
    assert _links(_recipes_page(monkeypatch)) == []


@pytest.mark.usefixtures("coach_account")
def test_a_coach_saves_a_video_link_and_a_bad_one_is_refused(monkeypatch):
    """A bad link is flagged as soon as it is entered, before Save; a good one saves without si."""
    at = _library(monkeypatch)
    at.text_input(key="recipe_name").set_value(NAME)
    at.text_area(key="recipe_steps").set_value("Bake.")
    at = _add_food(at, PECANS, 50.0)
    at.text_input(key="recipe_video").set_value("https://www.youtube.com/@somechannel")
    at = at.run(timeout=30)
    # Shown on the rerun that leaving the field makes, with no Save pressed.
    assert "The video link must start with https://" in _page_text(at)
    assert "To save, still needed: a valid video link (or an empty field)." in _page_text(at)
    assert button(at, "Save the recipe").disabled
    assert _own_recipes() == []
    at.text_input(key="recipe_video").set_value(" " + VIDEO + "?si=share-id ")
    at = at.run(timeout=30)
    assert "The video link must start with https://" not in _page_text(at)
    at = button(at, "Save the recipe").click().run(timeout=30)
    assert "Recipe saved." in _page_text(at)
    [saved] = _own_recipes()
    assert saved["video_url"] == VIDEO


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "clicks_line", "note", "off"),
    [
        (
            "en",
            "Video button clicks: 2.",
            "or that link typed into a browser. The count holds no name and no time, but with "
            "only one client it shows that client clicked",
            "Video clicks are counted only while the app runs with real-time messages",
        ),
        (
            "de",
            "Klicks auf die Video-Schaltfläche: 2.",
            "oder dieser Link, in einen Browser eingegeben. Die Zählung enthält keinen Namen und "
            "keine Uhrzeit, aber bei nur einem Klienten zeigt sie, dass dieser geklickt hat",
            "Video-Klicks werden nur gezählt, solange die App mit Echtzeit-Nachrichten läuft",
        ),
    ],
)
def test_the_coach_sees_each_recipe_s_click_count_and_what_it_shows(
    monkeypatch, language, clicks_line, note, off
):
    """The count per recipe, the one-client note, and without the redirect that none is counted."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, coach=USER_ID)
    _with_video(recipe_id, coach=USER_ID)
    with db.connect() as conn:
        for _ in range(2):
            video_clicks.open_video(conn, recipe_id, counted=True)
    monkeypatch.setattr(realtime_server, "mounted", lambda: False)
    at = _library(monkeypatch, language)
    text = _page_text(at)
    assert clicks_line in text and note in text and off in text
    [video] = _links(at)
    # The coach's own button opens the video directly, so a preview never raises the count.
    assert video.proto.url == VIDEO
    monkeypatch.setattr(realtime_server, "mounted", lambda: True)
    assert off not in _page_text(_library(monkeypatch, language))


@pytest.mark.usefixtures("coach_account")
def test_an_edit_opens_with_the_stored_link_and_keeps_it(monkeypatch):
    """Edit fills the link field from the newest version; saving again keeps the link."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, coach=USER_ID)
    _with_video(recipe_id, coach=USER_ID)
    at = _library(monkeypatch)
    at = button(at, "Edit").click().run(timeout=30)
    assert at.text_input(key="recipe_video").value == VIDEO
    at = button(at, "Save the recipe").click().run(timeout=30)
    [saved] = _own_recipes()
    assert saved["video_url"] == VIDEO


@pytest.mark.usefixtures("coach_account")
def test_a_started_draft_stays_open_after_a_rerun(monkeypatch):
    """Closed when empty; open once a name is typed or a food is added, so nothing is hidden."""
    at = _library(monkeypatch)
    (draft,) = [item for item in at.expander if item.label == "New recipe"]
    assert draft.proto.expanded is False
    at.text_input(key="recipe_name").set_value(NAME)
    at = at.run(timeout=30)
    (draft,) = [item for item in at.expander if item.label == "New recipe"]
    assert draft.proto.expanded is True


@pytest.mark.usefixtures("coach_account")
def test_a_refused_save_keeps_the_draft_open_with_everything_typed(monkeypatch):
    """A refusal that only Save can find (here, too many recipes) flashes; nothing is lost."""

    def refuse(*args, **kwargs):
        """Refuse the save as the store does for a coach at the recipe limit."""
        raise diary.DiaryError("recipes.too_many")

    monkeypatch.setattr(recipe_service, "save_recipe", refuse)
    at = _library(monkeypatch)
    at.text_input(key="recipe_name").set_value(NAME)
    at.text_area(key="recipe_steps").set_value("Bake.")
    at.text_input(key="recipe_video").set_value(VIDEO)
    at = _add_food(at, PECANS, 50.0)
    at = button(at, "Save the recipe").click().run(timeout=30)
    text = _page_text(at)
    assert "You can keep at most" in text and f"{PECANS}: 50 g" in text
    assert at.text_input(key="recipe_name").value == NAME
    assert at.text_area(key="recipe_steps").value == "Bake."
    assert at.text_input(key="recipe_video").value == VIDEO
    (draft,) = [item for item in at.expander if item.label == "New recipe"]
    assert draft.proto.expanded is True
    assert _own_recipes() == []


# --- A recipe's average as stars beside its name (T11.29) ---------------------------------------


def _labels(at: AppTest, name: str = NAME) -> list[str]:
    """Return the labels of the page's expanders that start with a recipe's (escaped) name."""
    start_of = chat.escape_markdown(name)
    return [item.label for item in at.expander if item.label.startswith(start_of)]


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "label", "line"),
    [
        ("en", f"{NAME} · ★★★★☆ 4.3 · 3 ratings", "Rated 4.3 of 5 by 3 clients."),
        ("de", f"{NAME} · ★★★★☆ 4,3 · 3 Bewertungen", "Von 3 Klienten mit 4,3 von 5 Sternen"),
    ],
)
def test_the_coach_s_label_shows_the_stars_the_figure_and_the_count(
    monkeypatch, language, label, line
):
    """Three sharing raters (4, 4, 5): the label holds the stars and figure, the line stays."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 4, 4, 5)
    at = _library(monkeypatch, language)
    assert _labels(at) == [label]
    assert line in _page_text(at)


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize("language", ["en", "de"])
def test_below_the_minimum_the_coach_s_label_is_the_name_alone(monkeypatch, language):
    """Two raters: no star and no count in the label."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 4, 5)
    assert _labels(_library(monkeypatch, language)) == [NAME]


@pytest.mark.usefixtures("coach_account")
def test_the_coach_s_line_and_label_round_the_same_way(monkeypatch):
    """At 29/20 (1.45) both show 1.5, rounded half up; Python's round() would give 1.4."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    monkeypatch.setattr(ratings, "rating_summaries", lambda conn, coach: {recipe_id: (1.45, 20)})
    at = _library(monkeypatch)
    assert _labels(at) == [f"{NAME} · ★★☆☆☆ 1.5 · 20 ratings"]
    assert "Rated 1.5 of 5 by 20 clients." in _page_text(at)


def _rate_own(stars: int) -> None:
    """Log the coach's recipe for the canary gymer and rate it."""
    with db.connect() as conn:
        [recipe] = store_recipes.list_recipes(conn, USER_ID)
        recipe_service.log_recipe(
            conn, USER_ID, recipe["id"], factor=1.0, meal="lunch", day=_today()
        )
        ratings.rate_recipe(conn, USER_ID, recipe["id"], stars)


@pytest.mark.parametrize(
    ("language", "label", "note"),
    [
        (
            "en",
            f"{NAME} · ★★★★☆ 4.3 · 3 ratings",
            "The stars beside a recipe's name are the average of the newest ratings of your "
            "coach's clients who share nutrition with your coach, shown once at least 3",
        ),
        (
            "de",
            f"{NAME} · ★★★★☆ 4,3 · 3 Bewertungen",
            "Die Sterne neben dem Namen eines Rezepts sind der Durchschnitt der neuesten "
            "Bewertungen der Klienten Ihres Coachs, die ihre Ernährung mit Ihrem Coach teilen",
        ),
    ],
)
def test_a_gymer_who_has_not_rated_sees_the_coach_s_figures_and_what_they_are(
    monkeypatch, coached, language, label, note
):
    """Three other clients rated (4, 4, 5): the same label as the coach's, and the caption."""
    _rated_by(coached["recipe"], 4, 4, 5, coach=COACH)
    at = _recipes_page(monkeypatch, language)
    assert _labels(at) == [label]
    assert note in _page_text(at)


GYMER_LABELS = [
    ("en", f"{NAME} · ★★★★☆ 4.3 · 3 ratings"),
    ("de", f"{NAME} · ★★★★☆ 4,3 · 3 Bewertungen"),
]


@pytest.mark.parametrize(("language", "label"), GYMER_LABELS)
def test_a_gymer_who_rated_sees_the_figures_with_their_rating_counted(
    monkeypatch, coached, language, label
):
    """The gymer's 5 and two others' 4 and 4: 4.3 from 3; their own stars stay inside."""
    _rated_by(coached["recipe"], 4, 4, coach=COACH)
    _rate_own(5)
    at = _recipes_page(monkeypatch, language)
    assert _labels(at) == [label]
    assert at.feedback(key=f"recipe_rating_{coached['recipe']}").value == 4


@pytest.mark.parametrize(("language", "label"), GYMER_LABELS)
def test_a_gymer_who_does_not_share_nutrition_sees_the_label_without_their_rating(
    monkeypatch, coached, language, label
):
    """Not sharing, the gymer's 1 is not counted: 4.3 from 3, not 3.5 from 4."""
    with db.connect() as conn:
        users.set_consent(conn, USER_ID, coached["relationship"], "nutrition", False)
    _rated_by(coached["recipe"], 4, 4, 5, coach=COACH)
    _rate_own(1)
    assert _labels(_recipes_page(monkeypatch, language)) == [label]


def _expanded(at: AppTest) -> list[bool]:
    """Return whether each of the recipe's expanders on the page starts open."""
    return [item.proto.expanded for item in at.expander if item.label.startswith(NAME)]


def test_a_rated_recipe_stays_open_when_its_label_changes(monkeypatch, coached):
    """A rating changes the label, which the browser redraws closed: it stays open after each."""
    _rated_by(coached["recipe"], 4, 4, coach=COACH)
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    at = _recipes_page(monkeypatch)
    assert _expanded(at) == [False]
    stars = at.feedback(key=f"recipe_rating_{coached['recipe']}")
    at = stars.set_value(4).run(timeout=30)
    assert _labels(at) == [f"{NAME} · ★★★★☆ 4.3 · 3 ratings"]
    assert _expanded(at) == [True]
    at = at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(0).run(timeout=30)
    assert _labels(at) == [f"{NAME} · ★★★☆☆ 3 · 3 ratings"]
    assert _expanded(at) == [True]


@pytest.mark.parametrize("language", ["en", "de"])
def test_below_the_minimum_the_gymer_s_label_is_the_name_alone(monkeypatch, coached, language):
    """Two raters: the name only, on the gymer's page too."""
    _rated_by(coached["recipe"], 4, 5, coach=COACH)
    assert _labels(_recipes_page(monkeypatch, language)) == [NAME]


@pytest.mark.parametrize("page", ["gymer", "coach"])
def test_a_name_holding_markdown_stays_escaped_in_the_label(monkeypatch, page):
    """A name with emphasis and a link shows its characters; the stars come from the store."""
    name = "**Best** [bowl](https://example.invalid/x) _ever_"
    if page == "gymer":
        store_account("gymer", profile=PROFILE)
        with db.connect() as conn:
            users.create_user(conn, COACH, "coach", "Coach Kai")
            relationship = users.start_relationship(conn, COACH, USER_ID)
            users.set_consent(conn, USER_ID, relationship, "nutrition", True)
            recipe_id = _recipe(conn, COACH, name)
        _rated_by(recipe_id, 4, 4, 5, coach=COACH)
        at = _recipes_page(monkeypatch)
    else:
        store_account("coach", name="Coach Kai")
        with db.connect() as conn:
            recipe_id = _recipe(conn, USER_ID, name)
        _rated_by(recipe_id, 4, 4, 5)
        at = _library(monkeypatch)
    escaped = chat.escape_markdown(name)
    assert escaped != name
    assert _labels(at, name) == [f"{escaped} · ★★★★☆ 4.3 · 3 ratings"]


@pytest.mark.parametrize(
    ("language", "phrases"),
    [
        (
            "en",
            (
                "Your coach and your coach's other clients see only the average and the number of "
                "ratings beside the recipe's name, never your rating alone, from 3 ratings",
                "your rating counts only while you share nutrition with your coach",
            ),
        ),
        (
            "de",
            (
                "Ihr Coach und die anderen Klienten Ihres Coachs sehen nur den Durchschnitt und "
                "die Anzahl der Bewertungen neben dem Namen des Rezepts",
                "Ihre Bewertung zählt nur, solange Sie Ihre Ernährung mit Ihrem Coach teilen",
            ),
        ),
    ],
)
def test_the_gymer_s_rating_note_names_the_other_clients(monkeypatch, coached, language, phrases):
    """After a log, the note says the coach's other clients see the average too, from 3."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    text = _page_text(_recipes_page(monkeypatch, language))
    assert all(phrase in text for phrase in phrases)


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "intro", "note"),
    [
        (
            "en",
            "your clients see the same average and number of ratings beside the recipe's name.",
            "Your clients see the same average and number of ratings beside the recipe's name.",
        ),
        (
            "de",
            "Ihre Klienten sehen denselben Durchschnitt und dieselbe Anzahl der Bewertungen neben "
            "dem Namen des Rezepts.",
            "Ihre Klienten sehen denselben Durchschnitt und dieselbe Anzahl der Bewertungen neben "
            "dem Namen des Rezepts.",
        ),
    ],
)
def test_the_coach_is_told_the_clients_see_the_same_figures(monkeypatch, language, intro, note):
    """The intro and the rating note under the recipes say the clients see the same average."""
    with db.connect() as conn:
        _recipe(conn, USER_ID)
    at = _library(monkeypatch, language)
    captions = [str(item.value) for item in at.caption]
    intro_key, note_key = "recipes.coach_intro", "recipes.rating_note_coach"
    assert any(intro in text and text == i18n.t(intro_key, language) for text in captions)
    assert any(note in text and text == i18n.t(note_key, language) for text in captions)


# --- A comment beside the stars (T11.25) ---------------------------------------------------------

COMMENT_NOTES = {
    "en": (
        "Use made-up data only: do not write real health data.",
        "Your comment is stored in this app's data file.",
        "Your coach reads your comment with your name while you share nutrition with them, so "
        "your coach sees that you rated this recipe.",
        "a comment can show your coach how you rated, also when it appears just as the average "
        "changes",
        "Leave out health details you do not want your coach to have.",
        "and the Recipes page no longer lists the recipe",
        "Your comment is not sent to an AI.",
        'delete it with "Delete my comment"',
    ),
    "de": (
        "Verwenden Sie nur erfundene Daten: Schreiben Sie keine echten Gesundheitsdaten.",
        "Ihr Kommentar wird in der Datendatei dieser App gespeichert.",
        "Ihr Coach liest Ihren Kommentar mit Ihrem Namen, solange Sie Ihre Ernährung mit Ihrem "
        "Coach teilen, und sieht so, dass Sie dieses Rezept bewertet haben.",
        "ein Kommentar kann Ihrem Coach zeigen, wie Sie bewertet haben",
        "Lassen Sie Gesundheitsangaben weg, die Ihr Coach nicht haben soll.",
        "und die Seite „Rezepte“ zeigt das Rezept nicht mehr",
        "Ihr Kommentar wird nicht an eine KI gesendet.",
        "mit „Meinen Kommentar löschen“ löschen",
    ),
}
COMMENT_BUTTONS = {
    "en": ("Save comment", "Replace my comment", "Delete my comment"),
    "de": ("Kommentar speichern", "Meinen Kommentar ersetzen", "Meinen Kommentar löschen"),
}


def _logged_and_rated(recipe_id: int, stars: int = 4) -> None:
    """Log the recipe for the canary gymer and rate it."""
    with db.connect() as conn:
        recipe_service.log_recipe(conn, USER_ID, recipe_id, factor=1.0, meal="lunch", day=_today())
        recipe_service.rate_recipe(conn, USER_ID, recipe_id, stars)


def _own_comment(recipe_id: int) -> str | None:
    """Return the canary gymer's stored comment on the recipe."""
    with db.connect() as conn:
        return recipe_comments.own_comment(conn, USER_ID, recipe_id)


def _comment_box(at: AppTest, recipe_id: int):
    """Return the comment's text area on the Recipes page."""
    return at.text_area(key=f"recipe_comment_text_{recipe_id}")


def test_no_comment_box_shows_before_the_gymer_rated(monkeypatch, coached):
    """Logged but not rated: the stars show, the comment box does not."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    at = _recipes_page(monkeypatch)
    assert at.feedback(key=f"recipe_rating_{coached['recipe']}") is not None
    assert not [area for area in at.text_area if area.key.startswith("recipe_comment_text_")]


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_gymer_saves_replaces_and_deletes_a_comment_told_who_reads_it(
    monkeypatch, coached, language
):
    """The note before saving; the comment saved, shown back, replaced and deleted."""
    recipe_id = coached["recipe"]
    _logged_and_rated(recipe_id)
    save, replace, delete = COMMENT_BUTTONS[language]
    at = _recipes_page(monkeypatch, language)
    text = _page_text(at)
    for part in COMMENT_NOTES[language]:
        assert part in text
    _comment_box(at, recipe_id).set_value("  Quick and filling.  ")
    at = button(at, save).click().run(timeout=30)
    assert _own_comment(recipe_id) == "Quick and filling."
    assert "Quick and filling." in [str(item.value) for item in at.text]
    _comment_box(at, recipe_id).set_value("A bit salty.")
    at = button(at, replace).click().run(timeout=30)
    assert _own_comment(recipe_id) == "A bit salty."
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM recipe_comments").fetchone()[0] == 1
    at = button(at, delete).click().run(timeout=30)
    assert _own_comment(recipe_id) is None
    assert save in [item.label for item in at.button]


@pytest.mark.parametrize(
    ("language", "kept", "delete"),
    [
        ("en", "so you can no longer replace this comment", "Delete my comment"),
        ("de", "daher können Sie diesen Kommentar nicht mehr ersetzen", "Meinen Kommentar löschen"),
    ],
)
def test_a_comment_stays_deletable_after_its_dish_left_the_diary(
    monkeypatch, coached, language, kept, delete
):
    """The logged entry deleted: no stars or box, but the comment shows and Delete removes it."""
    recipe_id = coached["recipe"]
    _logged_and_rated(recipe_id)
    with db.connect() as conn:
        recipe_service.save_comment(conn, USER_ID, recipe_id, "It upset my plans.")
        for item in records.list_meal_items(conn, USER_ID, USER_ID):
            records.delete_record(conn, USER_ID, "meal_items", item["id"])
    at = _recipes_page(monkeypatch, language)
    assert f"recipe_rating_{recipe_id}" not in [item.key for item in at.feedback]
    assert not [area for area in at.text_area if area.key.startswith("recipe_comment_text_")]
    assert kept in _page_text(at)
    assert "It upset my plans." in [str(entry.value) for entry in at.text]
    at = button(at, delete).click().run(timeout=30)
    assert _own_comment(recipe_id) is None
    assert "It upset my plans." not in [str(entry.value) for entry in at.text]


def test_two_rated_recipes_each_have_their_own_comment_box(monkeypatch, coached):
    """Two recipes rated: the page draws both boxes, and a comment saves on the second."""
    with db.connect() as conn:
        second = _recipe(conn, name="Pollock bowl")
    _logged_and_rated(coached["recipe"])
    _logged_and_rated(second, stars=3)
    at = _recipes_page(monkeypatch)
    assert not at.exception
    assert _comment_box(at, coached["recipe"]) is not None
    _comment_box(at, second).set_value("Good with rice.")
    submit = at.button(key=f"FormSubmitter:recipe_comment_form_{second}-Save comment")
    at = submit.click().run(timeout=30)
    assert not at.exception
    assert _own_comment(second) == "Good with rice."
    assert _own_comment(coached["recipe"]) is None


def test_the_note_says_what_happens_to_a_comment_when_the_relationship_ends(monkeypatch, coached):
    """The note before saving names the end of the relationship, in both languages."""
    _logged_and_rated(coached["recipe"])
    assert "If the relationship ends, your coach no longer sees it" in _page_text(
        _recipes_page(monkeypatch)
    )
    assert "Endet die Beziehung, sieht Ihr Coach ihn nicht mehr" in _page_text(
        _recipes_page(monkeypatch, "de")
    )


def test_a_comment_with_markdown_is_shown_back_as_typed(monkeypatch, coached):
    """A link, an image, HTML and a heading in a comment show as their characters."""
    words = "# Big [x](https://comment.invalid) ![i](https://comment.invalid/i.png) <b>hi</b>"
    recipe_id = coached["recipe"]
    _logged_and_rated(recipe_id)
    with db.connect() as conn:
        recipe_service.save_comment(conn, USER_ID, recipe_id, words)
    at = _recipes_page(monkeypatch)
    assert words in [str(item.value) for item in at.text]
    # The coach's steps hold example.invalid; the comment's own host is in no Markdown.
    assert "comment.invalid" not in "\n".join(str(item.value) for item in at.markdown)


def test_a_blank_comment_is_refused_with_the_fixed_message(monkeypatch, coached):
    """Save with nothing written: the message, and nothing stored."""
    recipe_id = coached["recipe"]
    _logged_and_rated(recipe_id)
    at = _recipes_page(monkeypatch)
    _comment_box(at, recipe_id).set_value("   ")
    at = button(at, "Save comment").click().run(timeout=30)
    assert "Write your comment first, or leave it out." in _page_text(at)
    assert _own_comment(recipe_id) is None


def test_the_rating_note_says_a_comment_shows_the_coach_who_rated(monkeypatch, coached):
    """The reworded note beside the stars, in both languages."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    assert "If you add a comment, your coach sees with your name that you rated this recipe." in (
        _page_text(_recipes_page(monkeypatch))
    )
    assert (
        "Wenn Sie einen Kommentar hinzufügen, sieht Ihr Coach mit Ihrem Namen, dass Sie dieses "
        "Rezept bewertet haben."
    ) in _page_text(_recipes_page(monkeypatch, "de"))


def _comment_audit_rows() -> int:
    """Return how many audit rows record a read of clients' comments."""
    with db.connect() as conn:
        query = "SELECT count(*) FROM audit_log WHERE resource_type = 'recipe_comments'"
        return conn.execute(query).fetchone()[0]


def _commented(recipe_id: int, client_index: int, words: str) -> None:
    """Save a comment of one of _rated_by()'s clients on the recipe."""
    with db.connect() as conn:
        recipe_service.save_comment(conn, f"gym-rater-{client_index}", recipe_id, words)


@pytest.mark.usefixtures("coach_account")
@pytest.mark.parametrize(
    ("language", "toggle", "title", "earlier"),
    [
        ("en", "Show clients' comments", "Clients' comments", "written about an earlier version"),
        (
            "de",
            "Kommentare der Klienten zeigen",
            "Kommentare der Klienten",
            "zu einer früheren Version geschrieben",
        ),
    ],
)
def test_the_coach_reads_comments_by_name_only_with_the_toggle_one_audit_row_per_client(
    monkeypatch, language, toggle, title, earlier
):
    """Off: nothing read. On: each sharing client read once per run, the comments by name."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 3, 4, 5)  # three clients sharing nutrition
    _commented(recipe_id, 0, "Older words.")
    with db.connect() as conn:
        recipe_service.save_recipe(
            conn, USER_ID, recipe_id, name="Renamed", steps="Bake.", rows=[(POLLOCK, 100.0)]
        )
    _commented(recipe_id, 2, "Newer words.")
    at = _library(monkeypatch, language)
    assert _comment_audit_rows() == 0
    assert title not in _page_text(at)
    (switch,) = [item for item in at.toggle if item.label == toggle]
    at = switch.set_value(True).run(timeout=30)
    assert _comment_audit_rows() == 3
    text = _page_text(at)
    assert title in text
    assert ["Newer words.", "Older words."] == [str(item.value) for item in at.text]
    lines = [str(item.value) for item in at.markdown if ":material/chat:" in str(item.value)]
    assert lines == [
        ":material/chat: **Rater 2**",
        f":material/chat: **Rater 0** · {earlier}",
    ]
    # Each run with the toggle on reads every sharing client again, as the Notifications page does.
    at.run(timeout=30)
    assert _comment_audit_rows() == 6


@pytest.mark.usefixtures("coach_account")
def test_a_comment_of_a_client_who_stopped_sharing_or_left_is_not_shown(monkeypatch):
    """Stopped sharing, or ended: hidden and not read; still stored."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 3, 4, 5)
    for index in range(3):
        _commented(recipe_id, index, f"Words {index}.")
    with db.connect() as conn:
        rows = {row["other_id"]: row["id"] for row in users.list_relationships(conn, USER_ID)}
        users.set_consent(conn, "gym-rater-0", rows["gym-rater-0"], "nutrition", False)
        users.end_relationship(conn, "gym-rater-1", rows["gym-rater-1"])
    at = _library(monkeypatch)
    (switch,) = [item for item in at.toggle if item.label == "Show clients' comments"]
    at = switch.set_value(True).run(timeout=30)
    assert [str(item.value) for item in at.text] == ["Words 2."]
    assert _comment_audit_rows() == 1
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM recipe_comments").fetchone()[0] == 3


@pytest.mark.usefixtures("coach_account")
def test_a_client_comment_with_markdown_shows_as_typed_to_the_coach(monkeypatch):
    """A link, an image, HTML and a heading in a comment load nothing on the coach's page."""
    words = "# Big [x](https://comment.invalid) ![i](https://comment.invalid/i.png) <b>hi</b>"
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 4)
    _commented(recipe_id, 0, words)
    at = _library(monkeypatch)
    (switch,) = [item for item in at.toggle if item.label == "Show clients' comments"]
    at = switch.set_value(True).run(timeout=30)
    assert [str(item.value) for item in at.text] == [words]
    assert "comment.invalid" not in "\n".join(str(item.value) for item in at.markdown)


@pytest.mark.usefixtures("coach_account")
def test_with_no_comment_the_toggle_says_so_and_still_audits_each_client(monkeypatch):
    """No client commented: the fixed line, and one audit row per sharing client all the same."""
    with db.connect() as conn:
        recipe_id = _recipe(conn, USER_ID)
    _rated_by(recipe_id, 4, 5)
    at = _library(monkeypatch)
    (switch,) = [item for item in at.toggle if item.label == "Show clients' comments"]
    at = switch.set_value(True).run(timeout=30)
    assert "No comment from a client who shares nutrition with you." in _page_text(at)
    assert _comment_audit_rows() == 2


@pytest.mark.usefixtures("coach_account")
def test_the_coach_intro_says_a_comment_shows_who_rated(monkeypatch):
    """The reworded intro, in both languages."""
    with db.connect() as conn:
        _recipe(conn, USER_ID)
    assert "which you read with their name, so you see that they rated the recipe" in (
        _page_text(_library(monkeypatch))
    )
    assert "den Sie mit seinem Namen lesen; so sehen Sie, dass er das Rezept bewertet hat" in (
        _page_text(_library(monkeypatch, "de"))
    )


# --- The logo (T11.27) ---------------------------------------------------------------------------


def _locked(*args, **kwargs):
    """Fail as SQLite does on a locked file."""
    raise sqlite3.OperationalError("the file is locked")


def _log_lunch(at: AppTest, recipe_id: int) -> AppTest:
    """Pick lunch and log the recipe at one portion."""
    at.segmented_control(key="recipes_meal").set_value("lunch").run(timeout=30)
    return button(at, "Log this recipe").click().run(timeout=30)


def _outcomes(block) -> list[str]:
    """Return the success and error messages a block of the page holds, in order."""
    return [str(item.value) for item in [*block.success, *block.error]]


def test_a_logged_recipe_stays_open_with_its_confirmation_under_the_button(monkeypatch, coached):
    """F1 (T11.50): the recipe stays open and says it was logged there, not above the recipes."""
    at = _recipes_page(monkeypatch)
    assert [e.proto.expanded for e in at.expander] == [False]
    at = _log_lunch(at, coached["recipe"])
    [recipe] = at.expander
    assert recipe.proto.expanded
    assert _outcomes(recipe) == ["Recipe logged."]
    assert _outcomes(at) == ["Recipe logged."]  # shown once, only in the recipe
    # Shown once: the next run has no message, and the recipe stays open.
    at = at.run(timeout=30)
    assert _outcomes(at) == [] and at.expander[0].proto.expanded


def test_a_refused_log_says_why_under_the_button(monkeypatch, coached):
    """An entry the diary refuses gives its reason in the recipe, and nothing is logged."""

    def refused(*args, **kwargs):
        """Refuse the entry as the diary does for a day out of range."""
        raise diary.DiaryError("diary.day_range")

    monkeypatch.setattr(recipe_service, "log_recipe", refused)
    at = _log_lunch(_recipes_page(monkeypatch), coached["recipe"])
    [recipe] = at.expander
    assert recipe.proto.expanded
    assert _outcomes(recipe) == [i18n.t("diary.day_range", "en")]
    assert _outcomes(at) == _outcomes(recipe)
    assert _gymer_items() == []


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_log_the_store_cannot_save_says_so_under_the_button(monkeypatch, coached, language):
    """A store failure on a log shows its error in the recipe, in the page's language."""
    monkeypatch.setattr(records, "add_recipe_items", _locked)
    at = _recipes_page(monkeypatch, language)
    at.segmented_control(key="recipes_meal").set_value("lunch").run(timeout=30)
    at = at.button(key=f"recipe_log_{coached['recipe']}").click().run(timeout=30)
    [recipe] = at.expander
    assert _outcomes(recipe) == [i18n.t("account.store_unavailable", language)]
    assert _outcomes(at) == _outcomes(recipe)


def test_a_log_whose_recipe_is_no_longer_shown_says_so_above(monkeypatch, coached):
    """A log's outcome kept for a recipe the page no longer shows falls back to the page's top."""
    at = _recipes_page(monkeypatch)
    at.session_state[recipes_view.FLASH_KEY] = ("saved", "recipes.logged", coached["recipe"] + 99)
    at = at.run(timeout=30)
    assert _outcomes(at) == ["Recipe logged."]
    assert _outcomes(at.expander[0]) == []


def _first_expander_path(node, path: tuple = ()) -> tuple | None:
    """Return the child indices from the page's main block down to its first recipe expander."""
    if isinstance(node, Expander):
        return path
    for index, child in sorted(getattr(node, "children", {}).items()):
        found = _first_expander_path(child, (*path, index))
        if found is not None:
            return found
    return None


def test_a_message_or_moment_above_the_recipes_never_moves_them(monkeypatch, coached):
    """A rating's note, a log's outcome and the logo's moment keep the recipes where they were."""
    with db.connect() as conn:
        _recipe(conn, name=SECOND)
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    at = _recipes_page(monkeypatch)
    plain = _first_expander_path(at.main)
    assert plain is not None
    # A rating's note shows above the recipes.
    at = at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(3).run(timeout=30)
    assert _outcomes(at) == [i18n.t("recipes.rated", "en")]
    assert _first_expander_path(at.main) == plain
    # A log that completes no week (no moment): its outcome shows in the recipe.
    at.segmented_control(key="recipes_meal").set_value("lunch").run(timeout=30)
    at = at.button(key=f"recipe_log_{coached['recipe']}").click().run(timeout=30)
    assert _outcomes(at) == ["Recipe logged."]
    assert _first_expander_path(at.main) == plain
    # A store failure on a log draws the logo's error moment above the recipes.
    monkeypatch.setattr(records, "add_recipe_items", _locked)
    at = at.button(key=f"recipe_log_{coached['recipe']}").click().run(timeout=30)
    assert logo_states(at) == ["error"]
    assert _first_expander_path(at.main) == plain


def test_a_rating_s_outcome_still_shows_under_the_heading(monkeypatch, coached):
    """A rating is not a log: its note shows above the recipes, as before (T11.25, T11.29)."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    at = _recipes_page(monkeypatch)
    at = at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(3).run(timeout=30)
    assert _outcomes(at) == [i18n.t("recipes.rated", "en")]
    assert _outcomes(at.expander[0]) == []
    assert at.expander[0].proto.expanded


def test_logging_the_recipe_that_completes_the_week_plays_done_once(monkeypatch, coached):
    """The recipe logged on Sunday, the six days before logged: done, then nothing."""
    pinned = metrics.berlin_day
    monkeypatch.setattr(
        metrics, "berlin_day", lambda moment=None: SUNDAY if moment is None else pinned(moment)
    )
    with db.connect() as conn:
        for back in range(6, 0, -1):
            day = SUNDAY - timedelta(days=back)
            diary.log_food(conn, USER_ID, food_name=POLLOCK, grams=100.0, meal="lunch", day=day)
    at = _log_lunch(_recipes_page(monkeypatch), coached["recipe"])
    assert "Recipe logged." in _page_text(at) and logo_states(at) == ["done"]
    at.run(timeout=30)
    assert logo_states(at) == []


def test_logging_a_recipe_on_a_week_still_open_plays_nothing(monkeypatch, coached):
    """A recipe logged is a success note only, unless it completes the week."""
    at = _log_lunch(_recipes_page(monkeypatch), coached["recipe"])
    assert "Recipe logged." in _page_text(at) and logo_states(at) == []


def test_a_store_failure_on_a_recipe_log_plays_error_once(monkeypatch, coached):
    """The log that cannot be written wobbles the logo in the run that shows its error."""
    monkeypatch.setattr(records, "add_recipe_items", _locked)
    at = _log_lunch(_recipes_page(monkeypatch), coached["recipe"])
    assert at.error and logo_states(at) == ["error"]
    at.run(timeout=30)
    assert logo_states(at) == []


def test_a_store_failure_on_a_rating_plays_nothing(monkeypatch, coached):
    """A rating shares the page's write helper but is none of the logo's actions."""
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    monkeypatch.setattr(ratings, "rate_recipe", _locked)
    log = LogoLog(monkeypatch)
    at = _recipes_page(monkeypatch)
    at = at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(3).run(timeout=30)
    assert at.error and log.drawn == []
    assert logo_states(at.run(timeout=30)) == []


# --- The search box above the recipes (T11.34) ----------------------------------------------------


def _boxes(at: AppTest) -> list:
    """Return the page's search boxes (none below two recipes)."""
    return [item for item in at.selectbox if item.label in ("Find a recipe", "Rezept suchen")]


def _box(at: AppTest):
    """Return the page's one search box."""
    (found,) = _boxes(at)
    return found


def _shown_ids(at: AppTest) -> list[int]:
    """Return the IDs of the recipes the page draws, read from their portion sliders' keys."""
    return [int(item.key.rsplit("_", 1)[1]) for item in at.select_slider]


def _named(*names: str) -> list[int]:
    """Save the coach's recipes with these names in this order; return their IDs."""
    with db.connect() as conn:
        return [_recipe(conn, name=name) for name in names]


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_box_picks_one_recipe_open_and_a_clear_shows_all_closed(monkeypatch, coached, language):
    """From two recipes a box offers them; a pick shows one open and a clear shows all closed."""
    (second,) = _named(SECOND)
    at = _recipes_page(monkeypatch, language)
    box = _box(at)
    assert (box.label, box.placeholder) == (
        ("Find a recipe", "All recipes") if language == "en" else ("Rezept suchen", "Alle Rezepte")
    )
    assert box.value is None
    assert box.options == [NAME, SECOND]
    assert [e.proto.expanded for e in at.expander] == [False, False]
    at = _box(at).select(second).run(timeout=30)
    assert _shown_ids(at) == [second]
    assert [e.proto.expanded for e in at.expander] == [True]
    at = _box(at).select(None).run(timeout=30)
    assert _shown_ids(at) == [coached["recipe"], second]
    assert [e.proto.expanded for e in at.expander] == [False, False]


def test_there_is_no_box_with_one_recipe(monkeypatch, coached):
    """One recipe needs no search."""
    assert not _boxes(_recipes_page(monkeypatch))


def test_recipes_with_the_same_name_have_their_own_labels(monkeypatch, coached):
    """Picking the first of two equal names shows the first, not the last (labels are unique)."""
    (twin,) = _named(NAME)
    at = _recipes_page(monkeypatch)
    assert _box(at).options == [NAME, f"{NAME} (2)"]
    assert _shown_ids(_box(at).select(coached["recipe"]).run(timeout=30)) == [coached["recipe"]]
    assert _shown_ids(_box(at).select(twin).run(timeout=30)) == [twin]


def test_a_number_in_brackets_is_never_another_recipe_s_name(monkeypatch, coached):
    """Oats, Oats and Oats (2) give three different labels, and the second picks the second."""
    with db.connect() as conn:
        store_recipes.delete_recipe(conn, COACH, coached["recipe"])
    first, second, third = _named("Oats", "Oats", "Oats (2)")
    at = _recipes_page(monkeypatch)
    labels = _box(at).options
    assert labels == ["Oats", "Oats (3)", "Oats (2)"] and len(set(labels)) == 3
    at = _box(at).select(second).run(timeout=30)
    assert _shown_ids(at) == [second]


def test_a_link_and_the_box_agree(monkeypatch, coached):
    """The link's recipe is the box's value; a change or a clear drops the link for good."""
    (second,) = _named(SECOND)
    at = _focused_page(monkeypatch, str(coached["recipe"]))
    assert _box(at).value == coached["recipe"]
    assert _shown_ids(at) == [coached["recipe"]]
    at = _box(at).select(second).run(timeout=30)
    assert recipes_view.FOCUS_PARAM not in at.query_params
    assert _shown_ids(at) == [second]
    at = _box(at).select(None).run(timeout=30)
    assert _shown_ids(at) == [coached["recipe"], second]
    assert not [item for item in at.button if item.label == "Show all recipes"]


def test_show_all_after_a_link_empties_the_box(monkeypatch, coached):
    """Show all clears the pick and the parameter; the box is empty and the list whole."""
    (second,) = _named(SECOND)
    at = _focused_page(monkeypatch, str(coached["recipe"]))
    at = button(at, "Show all recipes").click().run(timeout=30)
    assert _box(at).value is None
    assert recipes_view.FOCUS_PARAM not in at.query_params
    assert _shown_ids(at) == [coached["recipe"], second]


def test_there_is_no_show_all_for_a_pick_made_in_the_box(monkeypatch, coached):
    """After a pick in the box, the clear is the way back: Show all belongs to the link only."""
    (second,) = _named(SECOND)
    at = _box(_recipes_page(monkeypatch)).select(second).run(timeout=30)
    assert not [item for item in at.button if item.label == "Show all recipes"]


def test_a_recipe_shown_alone_still_logs_and_stays_open_after_a_rating(monkeypatch, coached):
    """The log form and the rating work on a recipe the box picked; it stays open after a rating."""
    (second,) = _named(SECOND)
    at = _box(_recipes_page(monkeypatch)).select(coached["recipe"]).run(timeout=30)
    at = at.segmented_control(key="recipes_meal").set_value("lunch").run(timeout=30)
    at = at.button(key=f"recipe_log_{coached['recipe']}").click().run(timeout=30)
    assert len(_gymer_items()) == 2
    at = at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(3).run(timeout=30)
    with db.connect() as conn:
        assert ratings.own_rating(conn, USER_ID, coached["recipe"]) == 4
    at = _box(at).select(None).run(timeout=30)
    assert [e.proto.expanded for e in at.expander] == [True, False]


def test_a_picked_recipe_deleted_in_the_store_leaves_the_box_empty(monkeypatch, coached):
    """With Oats, Oats and Rice, the first Oats picked then deleted: box empty, two recipes."""
    with db.connect() as conn:
        store_recipes.delete_recipe(conn, COACH, coached["recipe"])
    first, second, rice = _named("Oats", "Oats", "Rice")
    at = _box(_recipes_page(monkeypatch)).select(first).run(timeout=30)
    with db.connect() as conn:
        store_recipes.delete_recipe(conn, COACH, first)
    at = at.run(timeout=30)
    assert _box(at).value is None
    assert _shown_ids(at) == [second, rice]


def test_a_pick_is_forgotten_when_only_one_recipe_is_left(monkeypatch, coached):
    """With the other recipe deleted the box is gone and the one left shows, not hidden."""
    (second,) = _named(SECOND)
    at = _box(_recipes_page(monkeypatch)).select(second).run(timeout=30)
    with db.connect() as conn:
        store_recipes.delete_recipe(conn, COACH, coached["recipe"])
    at = at.run(timeout=30)
    assert not _boxes(at)
    assert _shown_ids(at) == [second]


def test_a_picked_recipe_renamed_in_the_store_stays_picked(monkeypatch, coached):
    """A rename gives the browser the new label of the same recipe, and the pick stays."""
    (second,) = _named(SECOND)
    at = _box(_recipes_page(monkeypatch)).select(second).run(timeout=30)
    with db.connect() as conn:
        recipe_service.save_recipe(
            conn, COACH, second, name="Renamed bake", steps=STEPS, rows=[(PECANS, 50.0)]
        )
    at = at.run(timeout=30)
    box = _box(at)
    assert box.value == second
    assert box.proto.raw_value == "Renamed bake" and box.proto.set_value
    assert _shown_ids(at) == [second]


def test_the_pick_is_gone_after_another_page_and_back(monkeypatch, coached):
    """Leaving the page drops the box's state, so coming back shows the whole list."""
    (second,) = _named(SECOND)
    at = _box(_recipes_page(monkeypatch)).select(second).run(timeout=30)
    at = open_page(at, navigation.TODAY)
    at = open_page(at, navigation.RECIPES)
    assert _box(at).value is None
    assert _shown_ids(at) == [coached["recipe"], second]


@pytest.mark.usefixtures("demo_store_is_fresh")
def test_a_switch_of_demo_user_forgets_the_pick(monkeypatch):
    """A pick, then a switch to another client of the same demo coach, shows the whole list."""
    at = start_demo(monkeypatch)
    at.selectbox(key="demo_user_start").set_value(demo.SHARING_GYMER.id).run(timeout=30)
    at = open_page(at, navigation.RECIPES)
    ids = _shown_ids(at)
    assert len(ids) >= 2
    at = _box(at).select(ids[1]).run(timeout=30)
    assert _shown_ids(at) == [ids[1]]
    at = at.selectbox(key="demo_user").set_value(demo.RATERS[0].id).run(timeout=30)
    assert _box(at).value is None
    assert _shown_ids(at) == ids
    assert not {"recipes_pick", "recipes_find"} & account.KEPT_KEYS


def _own_named(*names: str) -> list[int]:
    """Save the canary coach's recipes with these names in this order; return their IDs."""
    with db.connect() as conn:
        return [_recipe(conn, USER_ID, name=name) for name in names]


@pytest.mark.usefixtures("coach_account")
def test_the_coach_s_box_picks_one_recipe_open_and_a_clear_shows_all_closed(monkeypatch):
    """No box with one recipe; from two, a pick shows one open with its Edit and Delete."""
    (first,) = _own_named(NAME)
    assert not _boxes(_library(monkeypatch))
    (second,) = _own_named(SECOND)
    at = _library(monkeypatch)
    assert _box(at).options == [NAME, SECOND]
    assert [e.proto.expanded for e in at.expander if e.label in (NAME, SECOND)] == [False, False]
    at = _box(at).select(second).run(timeout=30)
    assert [(e.label, e.proto.expanded) for e in at.expander if e.label in (NAME, SECOND)] == [
        (SECOND, True)
    ]
    assert button(at, "Edit") and button(at, "Delete")
    at = _box(at).select(None).run(timeout=30)
    assert [e.proto.expanded for e in at.expander if e.label in (NAME, SECOND)] == [False, False]
    assert first


@pytest.mark.usefixtures("coach_account")
def test_the_coach_s_box_in_german_and_equal_names(monkeypatch):
    """The label is German, equal names get their own labels and the first picks the first."""
    first, second = _own_named(NAME, NAME)
    at = _library(monkeypatch, "de")
    box = _box(at)
    assert (box.label, box.placeholder) == ("Rezept suchen", "Alle Rezepte")
    assert box.options == [NAME, f"{NAME} (2)"]
    at = _box(at).select(first).run(timeout=30)
    assert [
        button_.key for button_ in at.button if (button_.key or "").startswith("recipe_edit_")
    ] == [f"recipe_edit_{first}"]
    assert second


@pytest.mark.usefixtures("coach_account")
def test_a_recipe_shown_alone_can_be_deleted_with_the_confirmation(monkeypatch):
    """Delete and its confirmation work on the picked recipe; the box is then gone with one left."""
    first, second = _own_named(NAME, SECOND)
    at = _box(_library(monkeypatch)).select(first).run(timeout=30)
    at = button(at, "Delete").click().run(timeout=30)
    at = button(at, "Delete for good").click().run(timeout=30)
    assert [r["id"] for r in _own_recipes()] == [second]
    assert not _boxes(at)


@pytest.mark.usefixtures("coach_account")
def test_a_picked_recipe_renamed_or_deleted_in_the_store_follows_its_id(monkeypatch):
    """A rename keeps the pick under the new label; a deletion empties the box (three recipes)."""
    first, second, rice = _own_named("Oats", "Oats", "Rice")
    at = _box(_library(monkeypatch)).select(first).run(timeout=30)
    with db.connect() as conn:
        recipe_service.save_recipe(
            conn, USER_ID, first, name="Porridge", steps=STEPS, rows=[(PECANS, 50.0)]
        )
    at = at.run(timeout=30)
    box = _box(at)
    assert box.value == first
    assert box.proto.raw_value == "Porridge" and box.proto.set_value
    with db.connect() as conn:
        store_recipes.delete_recipe(conn, USER_ID, first)
    at = at.run(timeout=30)
    assert _box(at).value is None
    assert sorted(e.label for e in at.expander if e.label in ("Oats", "Rice")) == ["Oats", "Rice"]
    assert second and rice


@pytest.mark.usefixtures("coach_account")
def test_the_coach_s_pick_is_gone_after_another_page_and_back(monkeypatch):
    """Leaving the library drops the pick, so coming back shows the whole list."""
    _own_named(NAME, SECOND)
    (second,) = [r["id"] for r in _own_recipes() if r["name"] == SECOND]
    at = _box(_library(monkeypatch)).select(second).run(timeout=30)
    at = open_page(at, navigation.TODAY)
    at = open_page(at, navigation.RECIPE_LIBRARY)
    assert _box(at).value is None
    assert [e.proto.expanded for e in at.expander if e.label in (NAME, SECOND)] == [False, False]


ABIYUCH = "Abiyuch, raw"  # a row of the committed USDA table from SR Legacy, not Foundation Foods


def _source_line(at: AppTest) -> str:
    """Return the USDA credit line under the recipes, the one caption that starts with the note."""
    (line,) = [c.value for c in at.caption if "Source: USDA FoodData Central" in str(c.value)]
    return str(line)


def _two_datasets(coach: str) -> tuple[int, int]:
    """Save a Foundation Foods recipe and an SR Legacy recipe for the coach; return their IDs."""
    with db.connect() as conn:
        foundation = _recipe(conn, coach, name="Foundation bake")
        legacy = recipe_service.save_recipe(
            conn, coach, None, name="Legacy mix", steps=STEPS, rows=[(ABIYUCH, 100.0)]
        )
    return foundation, legacy


def test_the_gymer_s_source_line_follows_the_recipe_shown(monkeypatch, coached):
    """Picking one recipe credits only its data type; a clear credits both again."""
    foundation, legacy = _two_datasets(COACH)
    at = _recipes_page(monkeypatch)
    assert "Foundation Foods" in _source_line(at) and "SR Legacy" in _source_line(at)
    at = _box(at).select(legacy).run(timeout=30)
    assert "SR Legacy" in _source_line(at) and "Foundation Foods" not in _source_line(at)
    at = _box(at).select(foundation).run(timeout=30)
    assert "Foundation Foods" in _source_line(at) and "SR Legacy" not in _source_line(at)
    at = _box(at).select(None).run(timeout=30)
    assert "SR Legacy" in _source_line(at) and "Foundation Foods" in _source_line(at)


@pytest.mark.usefixtures("coach_account")
def test_the_coach_s_source_line_follows_the_recipe_shown(monkeypatch):
    """The same on the coach's page."""
    _, legacy = _two_datasets(USER_ID)
    at = _library(monkeypatch)
    assert "Foundation Foods" in _source_line(at) and "SR Legacy" in _source_line(at)
    at = _box(at).select(legacy).run(timeout=30)
    assert "SR Legacy" in _source_line(at) and "Foundation Foods" not in _source_line(at)
    at = _box(at).select(None).run(timeout=30)
    assert "SR Legacy" in _source_line(at) and "Foundation Foods" in _source_line(at)
