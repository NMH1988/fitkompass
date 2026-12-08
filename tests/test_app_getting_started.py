"""The getting started box on each role's home and the welcome dialog (T11.46, criteria A and C)."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import account as accounts
from src import demo, i18n, metrics, onboarding
from src.store import db, invitations, records, users
from src.store.access import SCOPES, NotFound
from tests.test_app_account import (
    APP,
    AUTH,
    PROFILE,
    SECRET,
    USER_ID,
    signed_in,
    start,
    store_account,
)
from tests.test_app_my_data import demo_store_is_fresh, start_demo  # noqa: F401  (a fixture)
from tests.test_app_today import open_today
from views import getting_started, links, navigation

pytestmark = pytest.mark.usefixtures("no_env_key")

COACH = "coach-t1146"
TITLE = {"en": "Getting started", "de": "Erste Schritte"}


def _box(at: AppTest):
    """Return the getting started box (an expander), or None when it is not drawn."""
    found = [item for item in at.expander if item.label.startswith(tuple(TITLE.values()))]
    return found[0] if found else None


def _box_links(at: AppTest) -> list[tuple[str, str]]:
    """Return the box's links as (label, target URL path)."""
    return [(item.proto.label, item.proto.page) for item in _box(at).get("page_link")]


def _gymer(*, profile: bool = True) -> None:
    """Store the canary user as a gymer, with a saved profile if asked, and a coach."""
    store_account("gymer", "Mia", profile=PROFILE if profile else None)
    with db.connect() as conn:
        users.create_user(conn, COACH, "coach", "Coach Ola")


def _connect_and_log() -> None:
    """Connect the gymer to the coach by a code and log a food today: every step done."""
    with db.connect() as conn:
        code = invitations.create_invitation(conn, COACH).code
        invitations.accept_invitation(conn, USER_ID, code, [])
        records.add_meal_item(
            conn,
            USER_ID,
            consumed_on=metrics.berlin_day(),
            meal="lunch",
            fdc_id=1,
            food_name="Test food",
            grams=100.0,
            kcal=100.0,
            protein_g=10.0,
            carbohydrate_g=10.0,
            fat_g=2.0,
            fiber_g=None,
        )


def _home(monkeypatch, language: str = "en", **kwargs) -> AppTest:
    """Run the app signed in, then once more with the welcome dialog closed, on the home."""
    at = start(monkeypatch, user=signed_in(), language=language, **kwargs)
    at.session_state[getting_started.WELCOME_OPEN_KEY] = False
    return at.run(timeout=30)


def _audit_rows() -> int:
    """Return the number of audit rows in the store."""
    with db.connect() as conn:
        return conn.execute("SELECT count(*) FROM audit_log").fetchone()[0]


@pytest.mark.parametrize(
    ("language", "labels", "progress"),
    [
        ("en", ["Go to My profile", "Go to Today", "Go to Coach and sharing"], "1 of 3 done"),
        ("de", ["Zu Mein Profil", "Zu Heute", "Zu Coach und Freigaben"], "1 von 3 erledigt"),
    ],
)
def test_a_new_gymer_sees_three_steps_with_their_links(monkeypatch, language, labels, progress):
    """The gymer's steps on My profile, their marks, links and count, in both languages."""
    _gymer()
    at = _home(monkeypatch, language)
    assert _box(at).label == f"{TITLE[language]} · {progress}"
    assert _box_links(at) == list(
        zip(labels, [links.PROFILE, links.TODAY, links.SHARING], strict=True)
    )
    done = "Done" if language == "en" else "Erledigt"
    todo = "To do" if language == "en" else "Offen"
    marks = [item.value for item in _box(at).markdown]
    assert [done in mark for mark in marks] == [True, False, False]
    assert all(todo in mark for mark in marks[1:])


@pytest.mark.parametrize(
    ("language", "labels"),
    [
        ("en", ["Go to Clients", "Go to Clients", "Go to Recipe library"]),
        ("de", ["Zu Klienten", "Zu Klienten", "Zur Rezeptsammlung"]),
    ],
)
def test_a_new_coach_sees_three_steps_on_the_chat_page(monkeypatch, language, labels):
    """The coach's steps on their home, with links to Clients and the Recipe library."""
    store_account("coach", "Ola")
    at = _home(monkeypatch, language)
    progress = "0 of 3 done" if language == "en" else "0 von 3 erledigt"
    assert _box(at).label == f"{TITLE[language]} · {progress}"
    paths = [links.CLIENTS, links.CLIENTS, links.RECIPE_LIBRARY]
    assert _box_links(at) == list(zip(labels, paths, strict=True))


def test_the_box_is_on_the_home_only(monkeypatch):
    """Today, another page of the gymer's, has no box."""
    _gymer()
    at = _home(monkeypatch)
    assert _box(at) is not None
    assert _box(open_today(at)) is None


def test_the_links_point_at_the_pages_navigation_registers():
    """Each link's URL path is the page's own."""
    assert (links.PROFILE, links.TODAY, links.SHARING) == (
        navigation.PROFILE,
        navigation.TODAY,
        navigation.SHARING,
    )
    assert (links.CLIENTS, links.RECIPE_LIBRARY) == (navigation.CLIENTS, navigation.RECIPE_LIBRARY)
    assert set(getting_started.STEP_PAGES) == {*onboarding.GYMER_STEPS, *onboarding.COACH_STEPS}


def test_a_gymer_with_every_step_done_sees_no_box(monkeypatch):
    """Details, a food today and a coach: the box is not drawn."""
    _gymer()
    _connect_and_log()
    assert _box(_home(monkeypatch)) is None


def test_hide_hides_the_box_for_the_rest_of_the_session(monkeypatch):
    """After Hide the box stays away on the next runs, and nothing is stored."""
    _gymer()
    at = _home(monkeypatch)
    [hide] = [item for item in at.button if item.key == "getting_started_hide"]
    at = hide.click().run(timeout=30)
    assert _box(at) is None
    assert _box(at.run(timeout=30)) is None
    assert at.session_state[getting_started.HIDDEN_KEY] is True


@pytest.mark.parametrize(
    "error",
    [accounts.StoreUnavailable(), NotFound(), accounts.AccountError("account.gone")],
)
def test_a_failing_read_leaves_the_box_out_with_no_message(monkeypatch, error):
    """A store that cannot be read, or an account gone, drops the box and adds no message."""
    _gymer()
    clean = _home(monkeypatch)
    messages = (len(clean.error), len(clean.warning), len(clean.info))

    def fail(*_args, **_kwargs):
        """Fail as the checklist's reads do."""
        raise error

    monkeypatch.setattr(onboarding, "read_steps", fail)
    at = _home(monkeypatch)
    assert _box(at) is None and not at.exception
    assert (len(at.error), len(at.warning), len(at.info)) == messages


def test_the_home_with_the_box_writes_no_audit_row(monkeypatch):
    """The box reads only the user's own data."""
    _gymer()
    with db.connect() as conn:
        code = invitations.create_invitation(conn, COACH).code
        invitations.accept_invitation(conn, USER_ID, code, [])
    before = _audit_rows()
    at = _home(monkeypatch)
    assert _box(at) is not None
    assert _audit_rows() == before


def test_a_guest_sees_no_box(monkeypatch):
    """With no [auth] the app runs as a guest on the chat page."""
    at = start(monkeypatch, auth=False)
    assert _box(at) is None and not at.exception


def test_a_new_account_on_the_welcome_page_sees_no_box(monkeypatch):
    """Signed in with no account yet: only the welcome page."""
    at = start(monkeypatch, user=signed_in())
    assert _box(at) is None and not at.exception


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_box_s_texts_name_no_consent_or_scope(language):
    """No step asks for an AI consent or a sharing scope."""
    texts = [
        i18n.t(key, language, done=1, total=3)
        for key in i18n.TEXT[language]
        if key.startswith("getting_started.")
    ]
    scopes = [i18n.t(f"scope.{scope}", language).lower() for scope in SCOPES]
    words = ["consent", "einwillig", "ai ", "ki-", "scope", *scopes]
    for text in texts:
        assert not any(word in text.lower() for word in words), text


# The welcome dialog (criterion C).


def _welcome(at: AppTest) -> bool:
    """Return True when the welcome dialog is drawn in this run."""
    return any(item.key == "welcome_start" for item in at.button)


def _button(at: AppTest, key: str):
    """Return the button with this key."""
    [found] = [item for item in at.button if item.key == key]
    return found


@pytest.mark.parametrize(
    ("language", "role", "intro"),
    [
        ("en", "gymer", "Here you keep your details"),
        ("de", "gymer", "Hier führen Sie Ihre Angaben"),
        ("en", "coach", "Here you coach your clients"),
        ("de", "coach", "Hier betreuen Sie Ihre Klienten"),
    ],
)
def test_the_first_run_opens_the_welcome_dialog(monkeypatch, language, role, intro):
    """The dialog opens on the first run, with the role's text and the AI sentence."""
    store_account(role, "Sam", profile=PROFILE if role == "gymer" else None)
    at = start(monkeypatch, user=signed_in(), language=language)
    assert _welcome(at)
    page = "\n".join(str(item.value) for item in at.markdown)
    assert intro in page
    assert i18n.TEXT[language]["welcome.ai"] in page


def test_skip_closes_the_dialog_for_the_session(monkeypatch):
    """After Skip the dialog never opens again in this session, and the page stays."""
    _gymer()
    at = start(monkeypatch, user=signed_in())
    at = open_today(at)
    assert _welcome(at)  # it stays until the user closes it
    at = _button(at, "welcome_skip").click().run(timeout=30)
    assert not _welcome(at)
    assert not _welcome(at.run(timeout=30))
    assert not _welcome(open_today(at))
    assert at.session_state[getting_started.WELCOME_SHOWN_KEY] is True


def test_start_closes_the_dialog_and_opens_the_home(monkeypatch):
    """Start from Today lands on My profile, where the box is."""
    _gymer()
    at = open_today(start(monkeypatch, user=signed_in()))
    at = _button(at, "welcome_start").click().run(timeout=30)
    assert not _welcome(at)
    assert _box(at) is not None


def test_the_dialog_waits_while_the_profile_form_is_open(monkeypatch):
    """With the profile form's dialog open, the welcome opens on a later run instead."""
    _gymer()
    monkeypatch.setattr(st, "user", signed_in())
    at = AppTest.from_file(str(APP))
    at.secrets["auth"] = dict(AUTH)
    at.secrets["account"] = {"user_key_secret": SECRET}
    at.session_state["language"] = "en"
    at.session_state[getting_started.PROFILE_FORM_OPEN_KEY] = True
    at._page_hash = calc_hash(navigation.TODAY)  # Today draws no profile form of its own
    at = at.run(timeout=30)
    assert not _welcome(at) and not at.exception
    at.session_state[getting_started.PROFILE_FORM_OPEN_KEY] = False
    assert _welcome(at.run(timeout=30))


@pytest.mark.usefixtures("demo_store_is_fresh")
def test_a_demo_switch_opens_the_dialog_once_more(monkeypatch):
    """A switch clears the session as a sign-out does: the other user's dialog opens once."""
    at = start_demo(monkeypatch)
    at = at.selectbox(key="demo_user_start").set_value(demo.COACH.id).run(timeout=30)
    assert _welcome(at)
    at = _button(at, "welcome_skip").click().run(timeout=30)
    assert not _welcome(at)
    at = at.selectbox(key="demo_user").set_value(demo.SHARING_GYMER.id).run(timeout=30)
    assert _welcome(at)
    at = _button(at, "welcome_skip").click().run(timeout=30)
    assert not _welcome(at.run(timeout=30))


def test_a_guest_and_a_new_account_get_no_dialog(monkeypatch):
    """No dialog for a guest, nor on the welcome page of a first sign-in."""
    assert not _welcome(start(monkeypatch, auth=False))
    assert not _welcome(start(monkeypatch, user=signed_in()))


def test_the_about_button_opens_nothing_while_the_welcome_is_open(monkeypatch):
    """Streamlit opens one dialog per run: About waits for the welcome to close."""
    _gymer()
    at = start(monkeypatch, user=signed_in())
    at = at.sidebar.button(key="about_open").click().run(timeout=30)
    assert _welcome(at) and not at.exception
