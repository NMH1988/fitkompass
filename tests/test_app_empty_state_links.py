"""Empty states that lead on: each links to the page where the next step is done (T11.46, B)."""

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from tests.test_app_account import PROFILE, signed_in, start, store_account
from views import getting_started, links, navigation

pytestmark = pytest.mark.usefixtures("no_env_key")

LABELS = {
    "en": {
        links.PROFILE: "Go to My profile",
        links.SHARING: "Go to Coach and sharing",
        links.CLIENTS: "Go to Clients",
    },
    "de": {
        links.PROFILE: "Zu Mein Profil",
        links.SHARING: "Zu Coach und Freigaben",
        links.CLIENTS: "Zu Klienten",
    },
}
# The empty states' texts, in English and German.
PROFILE_FIRST = ("Save your details on My profile first", "Speichern Sie zuerst Ihre Angaben")
NO_PLAN = ("You have no meal plan.", "Sie haben keinen Ernährungsplan.")
NO_RECIPES = ("You have no recipes.", "Sie haben keine Rezepte.")
NO_BOOKING = ("Connect with a coach to book a time.", "Verbinden Sie sich mit einem Coach")
NO_TALK = ("No conversations yet", "Noch keine Gespräche")
NO_CLIENTS = ("You have no active clients.", "Sie haben keine aktiven Klienten.")
# (role, has a saved profile, page, the empty state's texts, link target)
ROWS = [
    ("gymer", False, navigation.TODAY, PROFILE_FIRST, links.PROFILE),
    ("gymer", False, navigation.MEAL_PLAN, PROFILE_FIRST, links.PROFILE),
    ("gymer", False, navigation.RECIPES, PROFILE_FIRST, links.PROFILE),
    ("gymer", False, navigation.MY_WEEK, PROFILE_FIRST, links.PROFILE),
    ("gymer", True, navigation.MEAL_PLAN, NO_PLAN, links.SHARING),
    ("gymer", True, navigation.RECIPES, NO_RECIPES, links.SHARING),
    ("gymer", True, navigation.CALENDAR, NO_BOOKING, links.SHARING),
    ("gymer", True, navigation.MESSAGES, NO_TALK, links.SHARING),
    ("coach", False, navigation.MESSAGES, NO_TALK, links.CLIENTS),
    ("coach", False, navigation.CLIENT_WEEK, NO_CLIENTS, links.CLIENTS),
]


def _open(monkeypatch, role: str, profile: bool, page: str, language: str) -> AppTest:
    """Store the user, sign in with the welcome dialog closed and open the page."""
    store_account(role, "Sam", profile=PROFILE if profile and role == "gymer" else None)
    at = start(monkeypatch, user=signed_in(), language=language)
    at.session_state[getting_started.WELCOME_OPEN_KEY] = False
    at._page_hash = calc_hash(page)
    return at.run(timeout=30)


def _text(at: AppTest) -> str:
    """Return every caption, message and Markdown text of the page as one text."""
    parts = [*at.caption, *at.markdown, *at.info, *at.warning]
    return "\n".join(str(part.value) for part in parts)


def _links(at: AppTest) -> list[tuple[str, str]]:
    """Return the page's links in its main area as (label, target URL path)."""
    return [(item.proto.label, item.proto.page) for item in at.main.get("page_link")]


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize(("role", "profile", "page", "texts", "target"), ROWS)
def test_each_empty_state_links_to_the_next_step(
    monkeypatch, language, role, profile, page, texts, target
):
    """The empty state keeps its text and gains a link to the page where the next step is done."""
    at = _open(monkeypatch, role, profile, page, language)
    assert not at.exception
    assert texts[0 if language == "en" else 1] in _text(at)
    assert (LABELS[language][target], target) in _links(at)


@pytest.mark.parametrize("page", [navigation.MEAL_PLAN, navigation.RECIPES])
def test_the_no_coach_texts_say_the_next_step(monkeypatch, page):
    """Both texts now say where to connect with the coach."""
    at = _open(monkeypatch, "gymer", True, page, "en")
    assert "Connect with your coach on Coach and sharing." in _text(at)


@pytest.mark.parametrize("page", [navigation.WORKOUTS, navigation.SHARING])
def test_pages_that_already_linked_to_my_profile_show_one_link(monkeypatch, page):
    """Workouts and Coach and sharing keep their own link, so it is not shown twice."""
    at = _open(monkeypatch, "gymer", False, page, "en")
    profile_links = [link for link in _links(at) if link[1] == links.PROFILE]
    assert len(profile_links) == 1
