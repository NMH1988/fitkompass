"""Today's hint that a dish from the coach's recipes is logged on the Recipes page (T11.33)."""

import pytest
from streamlit.testing.v1 import AppTest

from src import account as accounts
from src import recipes as recipe_service
from src.store import db, records, users
from src.store import recipes as store_recipes
from tests.test_app_account import PROFILE, USER_ID, signed_in, start, store_account
from tests.test_app_today import POLLOCK, open_today
from views import food_requests as food_requests_view

pytestmark = pytest.mark.usefixtures("no_env_key")

COACH = "coach-ola-t1133"
HINT_EN = "A dish from your coach's recipes is logged on the Recipes page"
HINT_DE = "Ein Gericht aus den Rezepten Ihres Coachs tragen Sie auf der Seite Rezepte ein"


def _gymer(recipe: bool = True, profile: bool = True) -> int:
    """Store the gymer, a coach connected with them and, if asked, one recipe of the coach."""
    store_account("gymer", "Mia", profile=PROFILE if profile else None)
    with db.connect() as conn:
        users.create_user(conn, COACH, "coach", "Coach Ola")
        relationship = users.start_relationship(conn, COACH, USER_ID)
        users.set_consent(conn, USER_ID, relationship, "nutrition", True)
        if recipe:
            recipe_service.save_recipe(
                conn, COACH, None, name="Pollock pancake", steps="Fry.", rows=[(POLLOCK, 150.0)]
            )
    return relationship


def _today(monkeypatch, language: str = "en") -> AppTest:
    """Run the app signed in as the gymer and open Today."""
    return open_today(start(monkeypatch, user=signed_in(), language=language))


def _text(at: AppTest) -> str:
    """Return every caption, message and Markdown text of the page as one text."""
    parts = [*at.caption, *at.markdown, *at.info, *at.success, *at.error, *at.warning]
    return "\n".join(str(part.value) for part in parts)


def _links(at: AppTest) -> list:
    """Return the page links of the page that open the Recipes page."""
    return [item.proto for item in at.get("page_link") if item.proto.page.endswith("recipes")]


def _page_order(node) -> list[str]:
    """Return the text, label or value of each element under the node, in the page's order."""
    found = []
    for child in getattr(node, "children", {}).values():
        label = getattr(child, "label", None) or getattr(getattr(child, "proto", None), "label", "")
        found.append(str(label or getattr(child, "value", "")))
        found.extend(_page_order(child))
    return found


@pytest.mark.parametrize(
    ("language", "hint", "label"),
    [("en", HINT_EN, "Open Recipes"), ("de", HINT_DE, "Rezepte öffnen")],
)
def test_a_gymer_whose_coach_has_a_recipe_sees_the_hint_and_the_link(
    monkeypatch, language, hint, label
):
    """The line and a link to the Recipes page, in both languages."""
    _gymer()
    at = _today(monkeypatch, language)
    assert hint in _text(at)
    [link] = _links(at)
    assert link.label == label


def test_the_hint_comes_after_the_form_and_before_the_request_flash_and_section(monkeypatch):
    """The line sits below Add a food and above T11.21's flash and its section."""
    _gymer()
    at = start(monkeypatch, user=signed_in())
    at.session_state[food_requests_view.FLASH_KEY] = ("saved", "food_requests.sent")
    at = open_today(at)
    order = _page_order(at.main)

    def at_position(fragment: str) -> int:
        """Return where the first element of the page that holds the fragment is drawn."""
        return next(index for index, text in enumerate(order) if fragment in text)

    assert at_position("Foods from the USDA table") < at_position(HINT_EN)
    assert at_position(HINT_EN) < at_position("Open Recipes")
    assert at_position("Open Recipes") < at_position("Sent to your coach.")
    assert at_position("Sent to your coach.") < at_position("A food not in the list?")


def test_a_gymer_with_no_coach_sees_no_hint(monkeypatch):
    """No coach, so the Recipes page would be empty."""
    store_account("gymer", "Mia", profile=PROFILE)
    at = _today(monkeypatch)
    assert HINT_EN not in _text(at) and _links(at) == []


def test_a_gymer_whose_relationship_ended_sees_no_hint(monkeypatch):
    """An ended relationship hides the coach's recipes."""
    relationship = _gymer()
    with db.connect() as conn:
        users.end_relationship(conn, USER_ID, relationship)
    assert HINT_EN not in _text(_today(monkeypatch))


def test_a_coach_with_no_recipe_gives_no_hint(monkeypatch):
    """Connected, but nothing to open."""
    _gymer(recipe=False)
    at = _today(monkeypatch)
    assert HINT_EN not in _text(at) and _links(at) == []


def test_a_gymer_with_no_profile_sees_the_profile_notice_and_no_hint(monkeypatch):
    """The profile notice stays as it is and the hint does not appear."""
    _gymer(profile=False)
    at = _today(monkeypatch)
    assert HINT_EN not in _text(at)
    assert "profile" in "\n".join(str(item.value) for item in at.info).lower()


@pytest.mark.parametrize("failure", ["unavailable", "gone"])
def test_a_failing_recipe_read_leaves_the_hint_out_with_no_message(monkeypatch, failure):
    """A store that cannot be read, or an account gone, drops the line and adds no message."""
    _gymer()
    error = accounts.StoreUnavailable() if failure == "unavailable" else records.NotFound()

    def fail(*_args, **_kwargs):
        """Fail as a store read does."""
        raise error

    monkeypatch.setattr(store_recipes, "list_recipes", fail)
    at = _today(monkeypatch)
    assert HINT_EN not in _text(at) and _links(at) == []
    assert not at.exception
    # Only Today's own message of its day-list read shows (the hint adds none): one for a store
    # that cannot be read, none for an account that is gone.
    assert len(at.error) == (1 if failure == "unavailable" else 0)
