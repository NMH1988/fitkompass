"""UI tests for the coach's Recipe library and the gymer's Recipes page (T11.8, AC-48).

The coach writes, edits and deletes recipes and sees a recipe's average only from the minimum number
of raters who share nutrition, never who rated. The gymer reads their current coach's recipes, once
they have saved a profile, with the not-checked note and the USDA credit; logs one at a portion they
choose, each food marked as from the recipe; and rates a recipe they logged, told what the coach
sees of it. The coach's steps show with images and links as plain text. English and German.
"""

import sqlite3
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from streamlit.testing.v1 import AppTest

from src import chat, config, diary, i18n, metrics
from src import recipes as recipe_service
from src.realtime import server as realtime_server
from src.store import db, ratings, records, users, video_clicks
from src.store import recipes as store_recipes
from tests.fakes import filters_by_substring
from tests.test_app_account import PROFILE, USER_ID, button, signed_in, start, store_account
from tests.test_app_meal_plan import PECANS
from tests.test_app_sharing import open_page
from tests.test_app_today import POLLOCK, SUNDAY
from tests.test_brand_motion import LogoLog, logo_states
from views import navigation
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


def test_logging_needs_a_meal(monkeypatch, coached):
    """The Log button stays off until a meal is picked."""
    at = _recipes_page(monkeypatch)
    assert button(at, "Log this recipe").disabled
    at.segmented_control(key="recipes_meal").set_value("dinner").run(timeout=30)
    assert not button(at, "Log this recipe").disabled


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


# --- The logo (T11.27) ---------------------------------------------------------------------------


def _locked(*args, **kwargs):
    """Fail as SQLite does on a locked file."""
    raise sqlite3.OperationalError("the file is locked")


def _log_lunch(at: AppTest, recipe_id: int) -> AppTest:
    """Pick lunch and log the recipe at one portion."""
    at.segmented_control(key="recipes_meal").set_value("lunch").run(timeout=30)
    return button(at, "Log this recipe").click().run(timeout=30)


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
    # The store fails once: the stars keep their value, so the rerun after the failure saves it
    # (with a store that keeps failing, the page reruns again and again: a known issue of the
    # rating's write, outside T11.27).
    with db.connect() as conn:
        recipe_service.log_recipe(
            conn, USER_ID, coached["recipe"], factor=1.0, meal="lunch", day=_today()
        )
    rate = ratings.rate_recipe
    failures = []

    def fails_once(*args, **kwargs):
        """Fail as a locked file does the first time, then rate as before."""
        if not failures:
            failures.append(True)
            raise sqlite3.OperationalError("the file is locked")
        return rate(*args, **kwargs)

    monkeypatch.setattr(ratings, "rate_recipe", fails_once)
    log = LogoLog(monkeypatch)
    at = _recipes_page(monkeypatch)
    at.feedback(key=f"recipe_rating_{coached['recipe']}").set_value(3).run(timeout=30)
    assert failures and log.drawn == []
    assert logo_states(at.run(timeout=30)) == []
