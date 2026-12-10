"""UI tests for the Today page: the gymer's food and weight diary (T9.13, AC-23)."""

import sqlite3
from datetime import date, timedelta

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import config, diary, i18n, metrics, units
from src import recipes as recipe_service
from src.store import db, records, users, values
from src.store import recipes as store_recipes
from src.tools.food import load_food_table
from tests.fakes import filters_by_substring, write_food_table
from tests.test_app_account import (
    PROFILE,
    USER_ID,
    button,
    signed_in,
    start,
    store_account,
    texts,
)
from tests.test_brand_motion import keys_starting, logo_states
from views import navigation
from views import today as today_view
from views.today import DAY_KEY

pytestmark = pytest.mark.usefixtures("no_env_key")

POLLOCK = "Alaska Pollock, raw"  # a row of the committed USDA table


def open_today(at: AppTest) -> AppTest:
    """Open the Today page by its URL path."""
    at._page_hash = calc_hash(navigation.TODAY)
    return at.run(timeout=30)


def _meals() -> list[dict]:
    """Return the canary gymer's food entries."""
    with db.connect() as conn:
        return records.list_meal_items(conn, USER_ID, USER_ID)


def _food(name: str):
    """Return the committed table's row of a food."""
    return next(food for food in load_food_table() if food.description == name)


def _add(at: AppTest, food: str = POLLOCK, grams: float = 150.0, meal: str = "lunch") -> AppTest:
    """Fill the add-food form and press Add."""
    at.selectbox(key="today_food").set_value(food)
    at.number_input(key="today_grams").set_value(grams)
    at.segmented_control(key="today_meal").set_value(meal)
    return button(at, "Add").click().run(timeout=30)


def _log(grams: float, meal: str, food: str = POLLOCK) -> int:
    """Log a food for the canary gymer today, straight through the diary."""
    with db.connect() as conn:
        return diary.log_food(conn, USER_ID, food_name=food, grams=grams, meal=meal, day=_today())


def _today():
    """Return today in Berlin, as the page does."""
    return metrics.berlin_day()


@pytest.fixture
def gymer(monkeypatch):
    """Store the canary gymer with a saved profile and open the Today page."""
    store_account("gymer", profile=PROFILE)
    return open_today(start(monkeypatch, user=signed_in()))


def test_today_is_in_the_gymers_menu_after_the_home(monkeypatch):
    """A gymer's pages: My profile (the home), Today, ..., Messages, Notifications, My data."""
    assert navigation.PAGES_BY_ROLE["gymer"] == (
        navigation.PROFILE,
        navigation.TODAY,
        navigation.MEAL_PLAN,  # T11.7
        navigation.RECIPES,  # T11.8
        navigation.WORKOUTS,
        navigation.MY_WEEK,
        navigation.SHARING,
        navigation.MESSAGES,
        navigation.CALENDAR,
        navigation.NOTIFICATIONS,
        navigation.MY_DATA,
    )


def test_a_gymer_logs_150_g_and_the_entry_stores_1_5_times_the_values(gymer):
    """AC-23 in the UI: food, grams, meal and today's date; the snapshot is 1.5 x per 100 g."""
    at = _add(gymer)
    [meal] = _meals()
    food = _food(POLLOCK)
    assert (meal["food_name"], meal["grams"], meal["meal"]) == (POLLOCK, 150.0, "lunch")
    assert meal["consumed_on"] == _today().isoformat()
    assert meal["kcal"] == food.kcal * 1.5
    assert meal["protein_g"] == food.protein_g * 1.5
    assert "Food added." in [str(item.value) for item in at.success]
    page = texts(at)
    assert "**Lunch** · 118 kcal" in page
    assert "**Day total:** 118 kcal" in page


def test_the_day_is_today_in_berlin_by_default_and_no_future_day_can_be_picked(gymer):
    """The date field starts on today in Berlin; its range is today back DIARY_MAX_DAYS_BACK."""
    field = gymer.date_input(key="today_day")
    assert field.value == _today()
    assert field.proto.max == _today().isoformat()
    oldest = _today() - timedelta(days=config.DIARY_MAX_DAYS_BACK)
    assert field.proto.min == oldest.isoformat()


def test_a_food_logged_on_an_earlier_day_is_listed_on_that_day(gymer):
    """Choosing yesterday logs the food on yesterday and lists it there, not today."""
    yesterday = _today() - timedelta(days=1)
    gymer.date_input(key="today_day").set_value(yesterday).run(timeout=30)
    at = _add(gymer, meal="dinner")
    [meal] = _meals()
    assert meal["consumed_on"] == yesterday.isoformat()
    assert "**Dinner**" in texts(at)


def test_no_meal_chosen_is_refused_and_nothing_is_written(gymer):
    """Add without a meal shows the fixed message and stores nothing."""
    gymer.selectbox(key="today_food").set_value(POLLOCK)
    at = button(gymer, "Add").click().run(timeout=30)
    assert "Choose a meal" in texts(at)
    assert _meals() == []


def test_the_day_is_listed_by_meal_with_totals(monkeypatch):
    """Breakfast before dinner, each with its kcal, then the day's totals."""
    store_account("gymer", profile=PROFILE)
    _log(100.0, "dinner")
    _log(200.0, "breakfast")
    at = open_today(start(monkeypatch, user=signed_in()))
    page = texts(at)
    food = _food(POLLOCK)
    breakfast = f"**Breakfast** · {round(food.kcal * 2)} kcal"
    dinner = f"**Dinner** · {round(food.kcal)} kcal"
    assert page.index(breakfast) < page.index(dinner)
    assert f"**Day total:** {round(food.kcal * 3)} kcal" in page
    assert len(at.dataframe) == 2


def test_an_empty_day_says_nothing_is_logged(gymer):
    """A day with no entries says so (not logged, never zero eaten)."""
    assert "Nothing logged on this day." in texts(gymer)


def _picker(at: AppTest):
    """Return the change-or-delete picker, whose key counts the session's writes."""
    [picker] = [box for box in at.selectbox if (box.key or "").startswith("today_entry_")]
    return picker


def _pick(at: AppTest, record_id: int) -> AppTest:
    """Pick an entry in the change-or-delete picker."""
    return _picker(at).set_value(record_id).run(timeout=30)


def test_an_entry_is_edited_into_a_new_row(monkeypatch):
    """Save changes replaces the entry with a new row; the old row is gone."""
    store_account("gymer", profile=PROFILE)
    old = _log(100.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in())), old)
    at.number_input(key=f"today_edit_grams_{old}").set_value(50.0)
    at.segmented_control(key=f"today_edit_meal_{old}").set_value("snack")
    at = button(at, "Save changes").click().run(timeout=30)
    [meal] = _meals()
    assert (meal["grams"], meal["meal"]) == (50.0, "snack")
    assert meal["kcal"] == _food(POLLOCK).kcal * 0.5
    assert "Entry changed." in [str(item.value) for item in at.success]


@pytest.mark.parametrize(
    ("language", "message"),
    [
        ("en", "Enter an amount from 0.1 to 2000 g."),
        ("de", "Geben Sie eine Menge von 0,1 bis 2000 g ein."),
    ],
)
@pytest.mark.parametrize("grams", [5000.0, 0.0])
def test_an_edit_out_of_range_is_refused_with_a_message(monkeypatch, language, message, grams):
    """An amount out of range: the message, and the entry stays as it was (T11.54, B2)."""
    store_account("gymer", profile=PROFILE)
    old = _log(100.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in(), language=language)), old)
    field = at.number_input(key=f"today_edit_grams_{old}")
    # No bounds in the browser, which would swap the typed amount for the last valid one and
    # let Save store that (finding B2 of docs/user_tests/BUG_HUNT.md).
    assert (field.min, field.max) == (None, None)
    field.set_value(grams)
    at = button(at, i18n.t("today.save_changes", language)).click().run(timeout=30)
    assert message in [str(item.value) for item in at.error]
    [meal] = _meals()
    assert (meal["id"], meal["grams"]) == (old, 100.0)


@pytest.mark.parametrize(
    ("language", "hint"),
    [("en", "Amounts from 0.1 to 2000 g."), ("de", "Mengen von 0,1 bis 2000 g.")],
)
def test_the_add_form_says_its_range(monkeypatch, language, hint):
    """The Add a food form says its grams range, which the browser shows only on hover (T11.54)."""
    store_account("gymer", profile=PROFILE)
    at = open_today(start(monkeypatch, user=signed_in(), language=language))
    assert hint in [str(item.value) for item in at.caption]


def test_an_entry_is_deleted(monkeypatch):
    """Delete entry removes it, and the day says nothing is logged."""
    store_account("gymer", profile=PROFILE)
    old = _log(100.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in())), old)
    at = button(at, "Delete entry").click().run(timeout=30)
    assert _meals() == []
    assert "Nothing logged on this day." in texts(at)


def test_an_entry_deleted_in_another_tab_is_reported_and_the_list_read_again(monkeypatch):
    """An entry gone between the page's read and Save changes: the fixed note, nothing written."""
    store_account("gymer", profile=PROFILE)
    old = _log(100.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in())), old)

    def deleted_meanwhile(conn, user_id, record_id, **item):
        """Delete the entry first, as another tab would, then replace it as the store does."""
        records.delete_record(conn, user_id, "meal_items", record_id)
        return replace(conn, user_id, record_id, **item)

    replace = records.replace_meal_item
    monkeypatch.setattr(records, "replace_meal_item", deleted_meanwhile)
    at = button(at, "Save changes").click().run(timeout=30)
    assert _meals() == []
    assert "This entry no longer exists." in str(at.info[0].value)


def test_adding_food_after_the_account_was_deleted_says_so(gymer, monkeypatch):
    """An add that gets NotFound (the account deleted in another tab) names the account."""

    def account_gone(*args, **kwargs):
        """Fail as the store does for a user who no longer exists."""
        raise records.NotFound

    monkeypatch.setattr(records, "add_meal_item", account_gone)
    gymer.selectbox(key="today_food").set_value(POLLOCK)
    gymer.segmented_control(key="today_meal").set_value("lunch")
    at = button(gymer, "Add").click().run(timeout=30)
    assert "Your account no longer exists" in str(at.info[0].value)
    assert "This entry no longer exists." not in texts(at)


@pytest.mark.parametrize(
    ("system", "value", "kg"),
    [("metric", 79.5, 79.5), ("imperial", 175.0, 175.0 * 0.45359237)],
)
def test_a_weight_in_the_chosen_units_is_stored_in_kg(monkeypatch, system, value, kg):
    """A weight typed in kg or lb is stored in kg on the chosen day and listed in the units."""
    store_account("gymer", profile=PROFILE)
    at = start(monkeypatch, user=signed_in())
    at.session_state["units"] = system
    at = open_today(at)
    at.number_input(key=f"today_weight_{system}").set_value(value).run(timeout=30)
    at = button(at, "Save weight").click().run(timeout=30)
    with db.connect() as conn:
        weights = records.list_body_measurements(conn, USER_ID, USER_ID, start=_today())
    assert [row["weight_kg"] for row in weights][-1] == pytest.approx(kg)
    # Shown back in the units it was typed in (both ways, within rounding).
    assert units.format_weight(kg, system, "en") in texts(at)
    assert units.weight_in(weights[-1]["weight_kg"], system) == value


def test_a_weight_out_of_range_is_refused(gymer):
    """A weight outside the profile's range shows the fixed message and stores nothing more."""
    gymer.number_input(key="today_weight_metric").set_value(5.0).run(timeout=30)
    at = button(gymer, "Save weight").click().run(timeout=30)
    assert "Enter a weight from 30 to 300 kg" in texts(at)
    with db.connect() as conn:
        assert len(records.list_body_measurements(conn, USER_ID, USER_ID)) == 1  # the profile's


def test_the_page_speaks_german(monkeypatch):
    """The page's texts follow the language."""
    store_account("gymer", profile=PROFILE)
    at = open_today(start(monkeypatch, user=signed_in(), language="de"))
    page = texts(at)
    assert "An diesem Tag ist nichts eingetragen." in page
    assert "Gewicht" in page


def test_a_store_that_fails_on_the_page_shows_the_fixed_message(monkeypatch, gymer):
    """connect() failing after the page opened: the fixed message, nothing written."""

    def failing(path=None):
        """Fail as connect() does for a folder it cannot make."""
        raise db.StoreError("C:/private/folder could not be made")

    monkeypatch.setattr(db, "connect", failing)
    gymer.selectbox(key="today_food").set_value(POLLOCK)
    gymer.segmented_control(key="today_meal").set_value("lunch")
    at = button(gymer, "Add").click().run(timeout=30)
    page = texts(at)
    assert "cannot be opened right now" in page
    assert "private" not in page


def test_a_store_that_fails_on_a_weight_save_shows_the_fixed_message(monkeypatch, gymer):
    """The store failing at the weight's write: the fixed message, no weight written."""

    def failing(*args, **kwargs):
        """Fail as SQLite does on a locked file."""
        raise sqlite3.OperationalError("C:/private/file is locked")

    monkeypatch.setattr(records, "add_body_measurement", failing)
    gymer.number_input(key="today_weight_metric").set_value(79.5).run(timeout=30)
    at = button(gymer, "Save weight").click().run(timeout=30)
    assert not at.exception
    assert [item.value for item in at.error] == [
        "Your saved data cannot be opened right now, so nothing is read or saved. Try again "
        "later, or restart the app."
    ]
    assert "private" not in texts(at)
    with db.connect() as conn:
        assert len(records.list_body_measurements(conn, USER_ID, USER_ID)) == 1  # the profile's


@pytest.mark.parametrize("role", [None, "coach"])
def test_a_guest_and_a_coach_have_no_diary(monkeypatch, role):
    """Today is not registered for a guest or a coach: its URL shows their home instead."""
    if role is None:
        at = start(monkeypatch, auth=False)
    else:
        store_account(role)
        at = start(monkeypatch, user=signed_in())
    at = open_today(at)
    assert navigation.TODAY not in navigation.PAGES_BY_ROLE[role]
    assert len(at.tabs) == 4  # the chat page, their home
    assert not [item for item in at.button if item.label == "Add"]
    assert "Nothing logged on this day." not in texts(at)


def test_a_day_left_out_of_range_overnight_goes_back_to_today(monkeypatch):
    """A tab open past midnight on the oldest day: the day becomes today and nothing breaks."""
    store_account("gymer", profile=PROFILE)
    stale = _today() - timedelta(days=config.DIARY_MAX_DAYS_BACK + 1)
    at = start(monkeypatch, user=signed_in())
    at.session_state["today_day"] = stale
    at = open_today(at)
    assert not at.exception
    assert at.date_input(key="today_day").value == _today()
    assert at.session_state["today_day"] == _today()


def test_a_bad_edit_keeps_the_picked_entry(monkeypatch):
    """An edit refused by the diary (no meal) leaves the entry picked, so the gymer can fix it."""
    store_account("gymer", profile=PROFILE)
    old = _log(100.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in())), old)
    at.segmented_control(key=f"today_edit_meal_{old}").set_value(None)
    at = button(at, "Save changes").click().run(timeout=30)
    assert "Choose a meal" in texts(at)
    assert _picker(at).value == old
    assert [meal["meal"] for meal in _meals()] == ["lunch"]


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_gymer_with_no_saved_profile_is_sent_to_my_profile_first(monkeypatch, language):
    """No saved profile (so no opt-in or 18+ check): no form, a fixed note, nothing stored."""
    store_account("gymer")
    at = open_today(start(monkeypatch, user=signed_in(), language=language))
    note = {"en": "Save your details on My profile first", "de": "Speichern Sie zuerst"}
    assert note[language] in str(at.info[0].value)
    assert not [item for item in at.button if item.label in ("Add", "Hinzufügen")]
    assert not at.date_input
    assert _meals() == []


def test_the_page_says_made_up_data_only_and_names_the_usda_source(gymer):
    """The made-up data note is at the top, and the form credits USDA FoodData Central."""
    page = texts(gymer)
    assert "Use made-up data only: do not enter real health data." in page
    assert "USDA FoodData Central" in page


def test_an_entry_whose_food_left_the_table_still_shows(monkeypatch, tmp_path):
    """A stored entry keeps its name and values when the table no longer has its food (T11.20)."""
    store_account("gymer", profile=PROFILE)
    _log(150.0, "lunch")
    # A table without the pollock: the entry is shown from what the store kept.
    monkeypatch.setattr(config, "USDA_FOODS_PATH", write_food_table(tmp_path / "foods.csv"))
    at = open_today(start(monkeypatch, user=signed_in()))
    assert not at.exception
    assert POLLOCK not in at.selectbox(key="today_food").options
    page = texts(at)
    assert "**Lunch** · 118 kcal" in page
    assert any(POLLOCK in str(table.value) for table in at.dataframe)


def test_the_food_picker_filters_by_substring(gymer):
    """With ~11,600 names, the picker filters by substring: fuzzy made typing slow (T11.20)."""
    assert filters_by_substring(gymer.selectbox(key="today_food"))
    assert config.FOOD_PICKER_FILTER_MODE == "contains"


# --- Entries of the same food grouped by meal (T11.18) --------------------------------------------


def _food_cells(at: AppTest) -> list[list[str]]:
    """Return the Food column of each of the page's tables, in page order."""
    return [list(table.value["Food"]) for table in at.dataframe]


def _grouped(at: AppTest) -> list:
    """Return the page's expanders of grouped foods (all but the change-or-delete one)."""
    return [item for item in at.expander if " entries" in item.label]


def test_a_food_logged_twice_in_a_meal_is_one_line_that_opens_to_each_entry(monkeypatch):
    """Lunch's two pollock entries: one summed line, its entries under it; totals as before."""
    store_account("gymer", profile=PROFILE)
    _log(100.0, "lunch")
    _log(80.0, "dinner")
    _log(50.0, "lunch")
    at = open_today(start(monkeypatch, user=signed_in()))
    food = _food(POLLOCK)
    lunch = at.dataframe[0].value
    assert list(lunch["Food"]) == [f"{POLLOCK} (2 entries)"]
    assert list(lunch["Amount (g)"]) == ["150"]
    assert list(lunch["kcal"]) == [str(round(food.kcal + food.kcal * 0.5))]
    [group] = _grouped(at)
    assert group.label == f"{POLLOCK} · 150 g · 2 entries"
    assert list(group.dataframe[0].value["Amount (g)"]) == ["100", "50"]
    # Dinner's one entry is a line as before, with nothing to open.
    assert _food_cells(at)[-1] == [POLLOCK]
    page = texts(at)
    assert f"**Lunch** · {round(food.kcal + food.kcal * 0.5)} kcal" in page
    assert f"**Day total:** {round(food.kcal + food.kcal * 0.8 + food.kcal * 0.5)} kcal" in page


def test_a_single_entry_has_no_grouped_line(gymer):
    """A food logged once shows as one plain line and opens nothing."""
    at = _add(gymer, grams=150.0)
    assert _food_cells(at) == [[POLLOCK]]
    assert _grouped(at) == []


def test_one_entry_in_a_group_is_edited_and_the_other_stays(monkeypatch):
    """Change one of two entries: only that row is replaced; the line sums the new grams."""
    store_account("gymer", profile=PROFILE)
    kept = _log(100.0, "lunch")
    changed = _log(50.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in())), changed)
    at.number_input(key=f"today_edit_grams_{changed}").set_value(30.0)
    at = button(at, "Save changes").click().run(timeout=30)
    meals = _meals()
    assert [(meal["id"], meal["grams"]) for meal in meals][0] == (kept, 100.0)
    assert [meal["grams"] for meal in meals] == [100.0, 30.0]
    assert _food_cells(at) == [[f"{POLLOCK} (2 entries)"], [POLLOCK, POLLOCK]]
    assert list(at.dataframe[0].value["Amount (g)"]) == ["130"]


def test_one_entry_in_a_group_is_deleted_and_the_line_is_single_again(monkeypatch):
    """Delete one of two entries: the other row stays as it was, shown as a plain line."""
    store_account("gymer", profile=PROFILE)
    kept = _log(100.0, "lunch")
    deleted = _log(50.0, "lunch")
    at = _pick(open_today(start(monkeypatch, user=signed_in())), deleted)
    at = button(at, "Delete entry").click().run(timeout=30)
    assert [(meal["id"], meal["grams"]) for meal in _meals()] == [(kept, 100.0)]
    assert _food_cells(at) == [[POLLOCK]]
    assert _grouped(at) == []
    assert "Entry deleted." in [str(item.value) for item in at.success]


def test_the_grouped_line_speaks_german(monkeypatch):
    """The grouped line and its label in German."""
    store_account("gymer", profile=PROFILE)
    _log(100.0, "lunch")
    _log(50.5, "lunch")
    at = open_today(start(monkeypatch, user=signed_in(), language="de"))
    assert list(at.dataframe[0].value["Lebensmittel"]) == [f"{POLLOCK} (2 Einträge)"]
    assert [item.label for item in at.expander if "Einträge" in item.label] == [
        f"{POLLOCK} · 150,5 g · 2 Einträge"
    ]


def _edit_box(at: AppTest):
    """Return the "Change or delete an entry" expander as the browser receives it."""
    [box] = [item for item in at.expander if item.label == "Change or delete an entry"]
    return box.proto


def test_after_a_write_the_edit_stays_open_and_the_next_pick_shows_its_fields(monkeypatch):
    """Save keeps the edit expander open with a new, empty picker; a pick shows its form."""
    store_account("gymer", profile=PROFILE)
    first = _log(100.0, "breakfast")
    second = _log(50.0, "breakfast")
    at = start(monkeypatch, user=signed_in())
    at.session_state["today_edit_open"] = True
    at = _pick(open_today(at), second)
    # Keyed and open: its identity is its key, not its place below the lines that change.
    assert _edit_box(at).id.endswith("-today_edit_open") and _edit_box(at).expanded
    before = _picker(at).key
    at.number_input(key=f"today_edit_grams_{second}").set_value(30.0)
    at = button(at, "Save changes").click().run(timeout=30)
    assert _edit_box(at).id.endswith("-today_edit_open") and _edit_box(at).expanded
    assert _picker(at).key != before
    assert _picker(at).value is None
    # The grouped line above changed (130 g now); the next pick shows its fields at once.
    assert list(at.dataframe[0].value["Amount (g)"]) == ["130"]
    at = _pick(at, first)
    assert at.number_input(key=f"today_edit_grams_{first}").value == 100.0
    assert _edit_box(at).expanded


# Where an entry came from (T11.25, part B): the coach's recipe or a coach's suggested foods.
COACH = "coach-kai-t1125"
RECIPE = "Pollock bake"
EARLY = "2026-01-01T00:00:00+00:00"  # before any relationship a test starts
SOURCE_TEXTS = {
    "en": {
        "column": "From",
        "recipe": "Recipe: {name}",
        "gone": "From a coach's recipe (no longer available)",
        "suggested": "Suggested by your coach",
        "suggestions": "From a coach's suggestions",
    },
    "de": {
        "column": "Herkunft",
        "recipe": "Rezept: {name}",
        "gone": "Aus dem Rezept eines Coaches (nicht mehr verfügbar)",
        "suggested": "Von Ihrem Coach vorgeschlagen",
        "suggestions": "Aus den Vorschlägen eines Coaches",
    },
}


def _coached(conn, coach: str = COACH) -> int:
    """Connect the canary gymer with a coach who shares nutrition; return the relationship."""
    users.create_user(conn, coach, "coach", f"Coach {coach[-4:]}")
    relationship = users.start_relationship(conn, coach, USER_ID)
    users.set_consent(conn, USER_ID, relationship, "nutrition", True)
    return relationship


def _recipe_logged(conn, name: str = RECIPE) -> int:
    """Save the coach's one-food recipe, log it for the canary gymer at lunch; return its ID."""
    recipe_id = recipe_service.save_recipe(
        conn, COACH, None, name=name, steps="Bake it.", rows=[(POLLOCK, 200.0)]
    )
    recipe_service.log_recipe(conn, USER_ID, recipe_id, factor=1.0, meal="lunch", day=_today())
    return recipe_id


def _suggested_logged(conn, recorded_at: str) -> None:
    """Store a lunch entry flagged as from a coach's suggested foods, logged at the given time."""
    # Written straight into the table so a test sets when it was logged; a test fixture only.
    food = _food(POLLOCK)
    conn.execute(
        "INSERT INTO meal_items (user_id, consumed_on, meal, fdc_id, food_name, grams, kcal, "
        "protein_g, carbohydrate_g, fat_g, fiber_g, recorded_at, from_suggestion, from_recipe) "
        "VALUES (?, ?, 'lunch', ?, ?, 100.0, ?, ?, ?, ?, ?, ?, 1, NULL)",
        (
            USER_ID,
            _today().isoformat(),
            food.fdc_id,
            food.description,
            food.kcal,
            food.protein_g,
            food.carbohydrate_g,
            food.fat_g,
            food.fiber_g,
            recorded_at,
        ),
    )
    conn.commit()


def _sources(monkeypatch, language: str) -> list[str]:
    """Open Today in the language and return the From column of its first table."""
    at = open_today(start(monkeypatch, user=signed_in(), language=language))
    return list(at.dataframe[0].value[SOURCE_TEXTS[language]["column"]])


@pytest.mark.parametrize("language", ["en", "de"])
def test_an_entry_from_a_kept_recipe_names_it_and_a_hand_logged_one_says_nothing(
    monkeypatch, language
):
    """The recipe's line names it; the same food logged by hand is a line of its own, unmarked."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        _coached(conn)
        _recipe_logged(conn)
    _log(50.0, "lunch")
    expected = SOURCE_TEXTS[language]["recipe"].format(name=RECIPE)
    assert _sources(monkeypatch, language) == [expected, ""]


@pytest.mark.parametrize("language", ["en", "de"])
def test_an_entry_from_an_edited_recipe_shows_its_new_name(monkeypatch, language):
    """The coach renames the recipe after the gymer logged it: Today shows the new name."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        _coached(conn)
        recipe_id = _recipe_logged(conn)
        recipe_service.save_recipe(
            conn, COACH, recipe_id, name="Baked pollock", steps="Bake.", rows=[(POLLOCK, 150.0)]
        )
    expected = SOURCE_TEXTS[language]["recipe"].format(name="Baked pollock")
    assert _sources(monkeypatch, language) == [expected]


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("how", ["deleted", "ended"])
def test_a_recipe_the_gymer_can_no_longer_read_is_named_by_no_one(monkeypatch, language, how):
    """A deleted recipe, or one of a coach the gymer left, shows the fixed text with no name."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        relationship = _coached(conn)
        recipe_id = _recipe_logged(conn)
        if how == "deleted":
            store_recipes.delete_recipe(conn, COACH, recipe_id)
        else:
            users.end_relationship(conn, USER_ID, relationship)
    assert _sources(monkeypatch, language) == [SOURCE_TEXTS[language]["gone"]]


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_food_suggested_by_the_current_coach_says_so(monkeypatch, language):
    """Logged since the current relationship started: "Suggested by your coach"."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        _coached(conn)
        _suggested_logged(conn, values.utc_text())
    assert _sources(monkeypatch, language) == [SOURCE_TEXTS[language]["suggested"]]


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("new_coach", [True, False])
def test_a_food_suggested_before_the_current_relationship_names_no_coach(
    monkeypatch, language, new_coach
):
    """An earlier coach's suggestion, with a new coach or with none, names no coach."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        relationship = _coached(conn)
        _suggested_logged(conn, EARLY)
        users.end_relationship(conn, USER_ID, relationship)
        if new_coach:
            _coached(conn, "coach-new-t1125")
    assert _sources(monkeypatch, language) == [SOURCE_TEXTS[language]["suggestions"]]


def test_the_marks_change_no_total_and_open_the_group_by_source(monkeypatch):
    """Two recipe entries are one line with their own expander; the totals sum every entry."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        _coached(conn)
        recipe_id = _recipe_logged(conn)
        recipe_service.log_recipe(conn, USER_ID, recipe_id, factor=0.5, meal="lunch", day=_today())
    _log(50.0, "lunch")
    at = open_today(start(monkeypatch, user=signed_in()))
    assert _food_cells(at)[0] == [f"{POLLOCK} (2 entries)", POLLOCK]
    [group] = _grouped(at)
    assert group.label == rf"{POLLOCK} · 300 g · 2 entries · Recipe\: {RECIPE}"
    kcal = round(_food(POLLOCK).kcal * 3.5)
    assert f"**Lunch** · {kcal} kcal" in texts(at)


# --- The logo (T11.27) ---------------------------------------------------------------------------

SUNDAY = date(2026, 11, 8)  # the last day of the week of 2026-11-02


@pytest.fixture
def sunday(monkeypatch):
    """Make today a Sunday, the only day the current week can reach 7 of 7 days logged."""
    pinned = metrics.berlin_day
    monkeypatch.setattr(
        metrics, "berlin_day", lambda moment=None: SUNDAY if moment is None else pinned(moment)
    )


def _week_logged_but_today(days: int = 6) -> None:
    """Log a food on each of the week's first days, before Sunday."""
    with db.connect() as conn:
        for back in range(days, 0, -1):
            day = SUNDAY - timedelta(days=back)
            diary.log_food(conn, USER_ID, food_name=POLLOCK, grams=100.0, meal="lunch", day=day)


def _locked(*args, **kwargs):
    """Fail as SQLite does on a locked file."""
    raise sqlite3.OperationalError("the file is locked")


def test_the_add_that_completes_the_week_plays_done_once(monkeypatch, sunday):
    """The seventh day logged: done in the rerun that shows the note, then nothing."""
    store_account("gymer", profile=PROFILE)
    _week_logged_but_today()
    at = _add(open_today(start(monkeypatch, user=signed_in())))
    assert at.success and logo_states(at) == ["done"]
    at.run(timeout=30)
    assert logo_states(at) == []


def test_an_add_that_leaves_a_day_open_or_follows_a_full_week_plays_nothing(monkeypatch, sunday):
    """Only the save that brings the week to 7 of 7 plays: not one before it, not one after."""
    store_account("gymer", profile=PROFILE)
    _week_logged_but_today(days=5)
    at = _add(open_today(start(monkeypatch, user=signed_in())))
    assert logo_states(at) == []
    _week_logged_but_today()
    _log(50.0, "dinner")  # now 7 of 7
    at = _add(at)
    assert logo_states(at) == []


def test_an_edit_that_completes_the_week_plays_done(monkeypatch, sunday):
    """An entry moved to the one day still missing completes the week: done."""
    store_account("gymer", profile=PROFILE)
    _week_logged_but_today()
    with db.connect() as conn:
        extra = diary.log_food(
            conn, USER_ID, food_name=POLLOCK, grams=80.0, meal="lunch", day=SUNDAY - timedelta(1)
        )
    at = open_today(start(monkeypatch, user=signed_in()))
    at = _pick(at.date_input(key=DAY_KEY).set_value(SUNDAY - timedelta(1)).run(timeout=30), extra)
    at.date_input(key=f"today_edit_day_{extra}").set_value(SUNDAY).run(timeout=30)
    at = button(at, "Save changes").click().run(timeout=30)
    assert logo_states(at) == ["done"]


def test_a_store_failure_on_an_add_or_an_edit_plays_error_in_its_run(monkeypatch, gymer):
    """The save that cannot be written wobbles the logo beside its error box."""
    entry = _log(100.0, "lunch")
    monkeypatch.setattr(records, "add_meal_item", _locked)
    at = _add(gymer.run(timeout=30))
    assert at.error and logo_states(at) == ["error"]
    at.run(timeout=30)
    assert logo_states(at) == []
    monkeypatch.setattr(records, "replace_meal_item", _locked)
    at = _pick(at, entry)
    at = button(at, "Save changes").click().run(timeout=30)
    assert at.error and logo_states(at) == ["error"]


def test_a_second_failure_in_a_row_draws_a_new_logo(monkeypatch, gymer):
    """Each failed save gets its own logo, so the second wobbles too instead of standing still."""
    monkeypatch.setattr(records, "add_meal_item", _locked)
    at = _add(gymer.run(timeout=30))
    first = keys_starting(at, today_view.LOGO_ERROR_KEY)
    at = _add(at)
    second = keys_starting(at, today_view.LOGO_ERROR_KEY)
    assert at.error and logo_states(at) == ["error"]
    assert len(first) == len(second) == 1 and first != second


def test_a_store_failure_on_a_delete_or_a_weight_plays_nothing(monkeypatch, gymer):
    """Today's other writes share the helper but are none of the logo's actions."""
    monkeypatch.setattr(records, "add_body_measurement", _locked)
    gymer.number_input(key="today_weight_metric").set_value(79.5).run(timeout=30)
    at = button(gymer, "Save weight").click().run(timeout=30)
    assert at.error and logo_states(at) == []
    entry = _log(100.0, "lunch")
    monkeypatch.setattr(records, "delete_record", _locked)
    at = _pick(at.run(timeout=30), entry)
    at = button(at, "Delete entry").click().run(timeout=30)
    assert at.error and logo_states(at) == []


def test_a_refused_entry_or_a_failed_read_plays_nothing(monkeypatch, gymer):
    """A refused entry (no meal picked) and a page whose store cannot be read: no logo."""
    gymer.selectbox(key="today_food").set_value(POLLOCK)
    at = button(gymer, "Add").click().run(timeout=30)
    assert at.error and logo_states(at) == []

    def failing(path=None):
        """Fail as connect() does for a folder it cannot make."""
        raise db.StoreError("the folder could not be made")

    monkeypatch.setattr(db, "connect", failing)
    at.run(timeout=30)
    assert at.error and logo_states(at) == []
