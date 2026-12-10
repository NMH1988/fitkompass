"""UI tests for the My data page (AC-34) and demo mode (AC-19, D18) (T9.5)."""

import json
import sqlite3
from datetime import date

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import config, demo, i18n, tracing
from src.store import db, records
from src.store import my_data as stored_data
from tests.store_world import no_threads
from tests.test_app_account import (
    APP,
    AUTH,
    PROFILE,
    SECRET,
    USER_ID,
    FakeUser,
    button,
    signed_in,
    start,
    store_account,
    texts,
)
from views import my_data as my_data_page
from views import navigation, resources

pytestmark = pytest.mark.usefixtures("no_env_key")

# The fixed message of a store that cannot be used (`account.store_unavailable`, English).
STORE_UNAVAILABLE = (
    "Your saved data cannot be opened right now, so nothing is read or saved. Try again later, "
    "or restart the app."
)


def open_my_data(at: AppTest) -> AppTest:
    """Open the My data page by its URL path."""
    at._page_hash = calc_hash(navigation.MY_DATA)
    return at.run(timeout=30)


def _rows(table: str) -> int:
    """Return how many rows of a table name the canary user."""
    queries = {
        "profile_entries": "SELECT COUNT(*) FROM profile_entries WHERE user_id = ?",
        "body_measurements": "SELECT COUNT(*) FROM body_measurements WHERE user_id = ?",
        "users": "SELECT COUNT(*) FROM users WHERE id = ?",
    }
    with db.connect() as conn:
        return conn.execute(queries[table], (USER_ID,)).fetchone()[0]


@pytest.fixture
def gymer_with_records():
    """Store the canary gymer with a saved profile and one older weight."""
    store_account("gymer", profile=PROFILE)
    with db.connect() as conn:
        records.add_body_measurement(conn, USER_ID, weight_kg=76.0, measured_on=date(2026, 10, 1))


# --- My data (AC-34) ------------------------------------------------------------------------------


def test_my_data_lists_what_is_stored(monkeypatch, gymer_with_records):
    """The page lists each kind of record with its count and a table of the stored ones."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    page = texts(at)
    assert "**Profile entries** · 1 stored" in page
    assert "**Weights** · 2 stored" in page
    assert "**Daily targets** · 1 stored" in page
    assert "**Food log** · 0 stored" in page
    assert "Sam · Gymer" in page
    assert len(at.dataframe) == 3


def test_my_data_in_german(monkeypatch, gymer_with_records):
    """The page speaks German when German is chosen."""
    at = open_my_data(start(monkeypatch, user=signed_in(), language="de"))
    page = texts(at)
    assert "**Gewichte** · 2 gespeichert" in page
    assert "Alles löschen" in page


def test_the_export_is_built_on_request_and_holds_the_users_rows(monkeypatch, gymer_with_records):
    """Prepare the export builds the JSON of every stored row; then it can be downloaded."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    assert not at.get("download_button")
    button(at, "Prepare the export").click().run(timeout=30)
    (download,) = at.get("download_button")
    assert download.proto.label == "Download my data (JSON)"
    document = json.loads(at.session_state["my_data_export"])
    assert document["user"]["id"] == USER_ID
    assert len(document["body_measurements"]) == 2
    assert len(document["profile_entries"]) == 1


def test_deleting_one_entry_removes_only_it(monkeypatch, gymer_with_records):
    """Picking the older weight and deleting it leaves the other records."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    picker = at.selectbox(key="my_data_entry")
    older = next(option for option in picker.options if "2026-10-01" in option)
    picker.set_value(("body_measurements", _older_weight_id())).run(timeout=30)
    assert "Weights" in older
    button(at, "Delete this entry").click().run(timeout=30)
    assert _rows("body_measurements") == 1
    assert _rows("profile_entries") == 1
    assert "**Weights** · 1 stored" in texts(at)


def test_deleting_one_entry_drops_a_prepared_export(monkeypatch, gymer_with_records):
    """An export prepared before a delete is dropped, so it cannot hand out the deleted entry."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    button(at, "Prepare the export").click().run(timeout=30)
    assert at.get("download_button")
    at.selectbox(key="my_data_entry").set_value(("body_measurements", _older_weight_id()))
    at.run(timeout=30)
    button(at, "Delete this entry").click().run(timeout=30)
    assert not at.get("download_button")
    assert "my_data_export" not in at.session_state


def _older_weight_id() -> int:
    """Return the ID of the canary user's weight of 2026-10-01."""
    with db.connect() as conn:
        weights = records.list_body_measurements(conn, USER_ID, USER_ID)
    return next(row["id"] for row in weights if row["measured_on"] == "2026-10-01")


def test_the_delete_button_needs_a_picked_entry(monkeypatch, gymer_with_records):
    """With no entry picked, Delete this entry is off."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    assert button(at, "Delete this entry").disabled


def test_delete_everything_needs_the_confirmation_then_signs_out(
    monkeypatch, gymer_with_records, login_calls
):
    """The button is off until confirmed; then every row goes and the user is signed out."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    assert button(at, "Delete everything").disabled
    at.checkbox(key="my_data_confirm").check().run(timeout=30)
    button(at, "Delete everything").click().run(timeout=30)
    assert login_calls == ["logout"]
    assert _rows("users") == 0
    assert _rows("profile_entries") == 0
    assert _rows("body_measurements") == 0


def test_a_coach_sees_the_account_and_the_export(monkeypatch):
    """A coach keeps no records: the page shows the account, the export and the delete."""
    store_account("coach", name="Alex")
    at = open_my_data(start(monkeypatch, user=signed_in()))
    page = texts(at)
    assert "Alex · Coach" in page
    assert "Profile entries" not in page
    # T9.34: where the foods the coach suggests are kept (compliance run 1).
    # T11.7: and the meal plans the coach sets for a client, the same way.
    assert (
        "The foods you suggest to a client and the meal plans you set for them are stored as the "
        "client's data" in page
    )
    assert "your export holds when you saved each list and plan" in page
    button(at, "Prepare the export").click().run(timeout=30)
    assert json.loads(at.session_state["my_data_export"])["user"]["role"] == "coach"


@pytest.mark.parametrize(
    ("language", "stored", "not_audited"),
    [
        (
            "en",
            "your messages with your coaches (both sides' messages, with the mark on a reply",
            "Reading your messages is not recorded, for you or your coach, so those reads are not "
            "in the export.",
        ),
        (
            "de",
            "Ihre Nachrichten mit Ihren Coachs (die beider Seiten, mit der",
            "Das Lesen Ihrer Nachrichten wird nicht aufgezeichnet, weder bei Ihnen noch bei Ihrem "
            "Coach, daher steht es nicht im Export.",
        ),
    ],
)
def test_a_gymer_s_intro_names_the_messages_and_their_unaudited_reads(
    monkeypatch, gymer_with_records, language, stored, not_audited
):
    """The gymer is told the messages are stored and exported, and reading them is not (T11.3)."""
    at = open_my_data(start(monkeypatch, user=signed_in(), language=language))
    page = texts(at)
    assert stored in page
    assert not_audited in page


@pytest.mark.parametrize(
    ("language", "stored"),
    [
        ("en", "with your clients (both sides' messages, former clients' too, with the mark on"),
        ("de", "mit Ihren Klienten (die beider Seiten, auch mit früheren Klienten, mit der"),
    ],
)
def test_a_coach_s_intro_names_the_messages(monkeypatch, language, stored):
    """The coach is told their threads with clients are stored and exported (T11.3)."""
    store_account("coach", name="Alex")
    at = open_my_data(start(monkeypatch, user=signed_in(), language=language))
    assert stored in texts(at)


@pytest.mark.parametrize(
    ("language", "both_sides"),
    [
        ("en", "every message thread and booking you are a side of, for both sides"),
        ("de", "jeden Nachrichtenverlauf und jede Buchung, an denen Sie beteiligt sind, für beide"),
    ],
)
def test_delete_everything_says_the_threads_go_for_both_sides(
    monkeypatch, gymer_with_records, language, both_sides
):
    """The delete note says the other side's messages in a shared thread go too (T11.3)."""
    at = open_my_data(start(monkeypatch, user=signed_in(), language=language))
    assert both_sides in texts(at)


@pytest.mark.parametrize(
    ("role", "language", "stored"),
    [
        ("gymer", "en", "your ratings of your coach's recipes"),
        ("gymer", "de", "Ihre Bewertungen der Rezepte Ihres Coachs"),
        ("coach", "en", "how many times each video button was clicked, are in the export"),
        ("coach", "de", "wie oft jede Video-Schaltfläche angeklickt wurde, stehen im Export"),
        # T11.29: the coach's clients see the same average beside the recipe's name.
        ("coach", "en", "and your clients see the same average beside the recipe's name"),
        (
            "coach",
            "de",
            "und Ihre Klienten sehen denselben Durchschnitt neben dem Namen des Rezepts",
        ),
        # T11.25: the gymer's comments are theirs; the coach reads them by name, never the stars.
        ("gymer", "en", "your ratings of your coach's recipes and your comments beside them"),
        ("gymer", "de", "Ihre Bewertungen der Rezepte Ihres Coachs und Ihre Kommentare dazu"),
        (
            "coach",
            "en",
            "never a client's stars, and your clients see the same average beside the recipe's "
            "name; it shows a comment with its client's name while that client shares nutrition "
            "with you, so you see who commented and so rated, and your export holds only the "
            "record of your reads of the comments.",
        ),
        (
            "coach",
            "de",
            "nie die Sterne eines Klienten, und Ihre Klienten sehen denselben Durchschnitt neben "
            "dem Namen des Rezepts; sie zeigt einen Kommentar mit dem Namen des Klienten, solange "
            "er Ernährung mit Ihnen teilt, so dass Sie sehen, wer kommentiert und damit bewertet "
            "hat, und Ihr Export enthält nur den Nachweis Ihrer Lesezugriffe auf die Kommentare.",
        ),
        ("gymer", "en", "counted without your name or the time, so they are not in your export"),
        ("gymer", "de", "ohne Ihren Namen und ohne Uhrzeit gezählt; sie stehen daher nicht"),
    ],
)
def test_the_intro_names_the_recipes_and_ratings(monkeypatch, role, language, stored):
    """A gymer is told of their ratings and video clicks, a coach of their recipes and counts."""
    store_account(role, name="Alex", profile=PROFILE if role == "gymer" else None)
    at = open_my_data(start(monkeypatch, user=signed_in(), language=language))
    assert stored in texts(at)


@pytest.mark.parametrize(
    ("language", "stored"),
    [
        ("en", "which of your messages the AI drafting has already handled"),
        ("de", "Ihre Einwilligungen, Ihre Nachrichten, Fotos und Sprachnachrichten oder eine"),
    ],
)
def test_the_gymer_intro_names_the_ai_consents_and_drafted_messages(monkeypatch, language, stored):
    """A gymer is told their AI consents and drafted messages are stored and exported (T11.5)."""
    store_account("gymer", name="Alex", profile=PROFILE)
    at = open_my_data(start(monkeypatch, user=signed_in(), language=language))
    assert stored in texts(at)


@pytest.mark.parametrize(
    ("language", "consent", "counts"),
    [
        (
            "en",
            "your consents to send your messages, photos and voice notes or a meal of your "
            "coach's plan to an AI model",
            "how many AI dish suggestions you asked for on the latest day you used them",
        ),
        (
            "de",
            "eine Mahlzeit aus dem Plan Ihres Coachs an ein KI-Modell zu senden",
            "wie viele KI-Gerichtsvorschläge Sie am letzten Tag angefragt haben",
        ),
    ],
)
def test_the_gymer_intro_names_the_dish_consent_and_the_dish_counts(
    monkeypatch, language, consent, counts
):
    """A gymer is told consent (d) and their AI dish suggestion counts are stored (T11.9)."""
    store_account("gymer", name="Alex", profile=PROFILE)
    text = " ".join(
        texts(open_my_data(start(monkeypatch, user=signed_in(), language=language))).split()
    )
    assert consent in text and counts in text


@pytest.mark.parametrize(
    ("language", "ratings_go", "clicks_stay"),
    [
        (
            "en",
            "a coach's recipes go with every client's rating of and comment on them and the click "
            "counts of their videos, while the meals",
            "Clicks on a coach's video buttons hold no name, so they stay in that coach's count.",
        ),
        (
            "de",
            "die Rezepte eines Coachs gehen mit allen Bewertungen und Kommentaren der Klienten "
            "und den Klickzahlen ihrer Videos",
            "Klicks auf die Video-Schaltflächen eines Coachs enthalten keinen Namen",
        ),
    ],
)
def test_delete_everything_says_a_coach_s_recipes_take_the_ratings(
    monkeypatch, language, ratings_go, clicks_stay
):
    """The delete note: ratings and click counts go with the recipes, nameless clicks stay."""
    store_account("coach", name="Alex")
    at = open_my_data(start(monkeypatch, user=signed_in(), language=language))
    text = " ".join(texts(at).split())
    assert ratings_go in text and clicks_stay in text


def test_my_data_shows_the_fixed_message_when_the_store_fails_later(monkeypatch):
    """A store that fails after sign-in shows the fixed message, never the error's text."""
    store_account("gymer", profile=PROFILE)
    at = open_my_data(start(monkeypatch, user=signed_in()))

    def failing(path=None):
        """Fail as connect() does for a broken file."""
        raise db.StoreError("C:/private/folder")

    monkeypatch.setattr(db, "connect", failing)
    button(at, "Prepare the export").click().run(timeout=30)
    assert "cannot be opened right now" in texts(at)
    assert "private" not in texts(at)


def _failing_store(*args, **kwargs):
    """Fail as a locked store file does, with a text that must never be shown."""
    raise sqlite3.OperationalError("CANARY C:/private/fitcoach.sqlite3 is locked")


def _errors(at: AppTest) -> list[str]:
    """Return the text of the page's error messages."""
    return [str(item.value) for item in at.error]


def test_a_store_that_fails_on_deleting_one_entry_shows_the_fixed_message(
    monkeypatch, gymer_with_records
):
    """T9.11: a delete that fails in the store shows the fixed message; the entry stays stored."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    at.selectbox(key="my_data_entry").set_value(("body_measurements", _older_weight_id()))
    at.run(timeout=30)
    monkeypatch.setattr(records, "delete_record", _failing_store)
    button(at, "Delete this entry").click().run(timeout=30)
    assert _errors(at) == [STORE_UNAVAILABLE]
    assert "CANARY" not in texts(at)
    assert _rows("body_measurements") == 2
    assert "**Weights** · 2 stored" in texts(at)


def test_a_store_that_fails_on_delete_everything_shows_the_fixed_message(
    monkeypatch, gymer_with_records, login_calls
):
    """T9.11: a failed Delete everything shows the fixed message and signs no one out."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    at.checkbox(key="my_data_confirm").check().run(timeout=30)
    monkeypatch.setattr(stored_data, "delete_user_data", _failing_store)
    button(at, "Delete everything").click().run(timeout=30)
    assert _errors(at) == [STORE_UNAVAILABLE]
    assert "CANARY" not in texts(at)
    assert login_calls == []
    assert _rows("users") == 1
    assert _rows("profile_entries") == 1
    assert _rows("body_measurements") == 2


# --- Demo mode (AC-19, D18) -----------------------------------------------------------------------


@pytest.fixture
def demo_store_is_fresh(monkeypatch):
    """Clear the cached demo database before and after, so each test seeds its own."""
    monkeypatch.delenv(config.DEMO_MODE_NAME, raising=False)
    resources.demo_store.clear()
    yield
    resources.demo_store.clear()


def start_demo(monkeypatch, *, auth=False, language=None) -> AppTest:
    """Run app.py with DEMO_MODE on (and an [auth] section or a language if asked)."""
    monkeypatch.setattr("streamlit.user", FakeUser())
    at = AppTest.from_file(str(APP))
    at.secrets["DEMO_MODE"] = True
    if language is not None:
        at.session_state[i18n.SESSION_KEY] = language
    if auth:
        at.secrets["auth"] = dict(AUTH)
        at.secrets["account"] = {"user_key_secret": SECRET}
    at.run(timeout=30)
    return at


def test_demo_mode_offers_the_synthetic_users(monkeypatch, demo_store_is_fresh):
    """With DEMO_MODE on and no [auth], the start picker lists the demo users only, none picked."""
    at = start_demo(monkeypatch)
    picker = at.selectbox(key="demo_user_start")
    assert picker.options == [u.display_name for u in demo.DEMO_USERS]
    assert picker.value is None
    assert not [item for item in at.button if item.label == "Sign in with Google"]
    assert "Demo mode" in texts(at)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_demo_warns_while_traces_go_unmasked(monkeypatch, demo_store_is_fresh, language):
    """With the demo gate open (T9.35) the start page warns, in the chosen language."""
    monkeypatch.setattr(tracing, "demo_gate_open", lambda: True)
    page = texts(start_demo(monkeypatch, language=language))
    assert i18n.TEXT[language]["account.demo_trace_note"] in page


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_demo_does_not_warn_while_traces_are_masked(monkeypatch, demo_store_is_fresh, language):
    """With the gate closed (the default) the warning is not on the page; the demo note is."""
    monkeypatch.setattr(tracing, "demo_gate_open", lambda: False)
    page = texts(start_demo(monkeypatch, language=language))
    assert i18n.TEXT[language]["account.demo_trace_note"] not in page
    assert i18n.TEXT[language]["account.demo_note"] in page


def test_the_picked_demo_user_still_sees_the_warning_in_the_sidebar(
    monkeypatch, demo_store_is_fresh
):
    """After a demo user is picked, the sidebar keeps the warning (T9.35)."""
    monkeypatch.setattr(tracing, "demo_gate_open", lambda: True)
    at = start_demo(monkeypatch)
    at.selectbox(key="demo_user_start").set_value(demo.COACH.id).run(timeout=30)
    assert i18n.TEXT["en"]["account.demo_trace_note"] in texts(at)


def test_picking_a_demo_gymer_loads_their_profile_from_the_demo_database(
    monkeypatch, demo_store_is_fresh
):
    """Sam's profile comes from the seeded temporary database; the real store file is untouched."""
    at = start_demo(monkeypatch)
    at.selectbox(key="demo_user_start").set_value(demo.SHARING_GYMER.id).run(timeout=30)
    assert at.session_state["profile"] == demo.PROFILES[demo.SHARING_GYMER.id]
    assert "Demo gymer Sam · Gymer" in texts(at)
    assert resources.demo_store() != config.STORE_PATH
    assert not config.STORE_PATH.exists()


def test_a_demo_coach_reaches_my_data(monkeypatch, demo_store_is_fresh):
    """The demo coach has the coach's pages."""
    at = start_demo(monkeypatch)
    at.selectbox(key="demo_user_start").set_value(demo.COACH.id).run(timeout=30)
    at = open_my_data(at)
    assert "Demo coach Alex · Coach" in texts(at)


def test_demo_mode_is_off_by_default(monkeypatch, demo_store_is_fresh):
    """Without DEMO_MODE there is no picker."""
    at = start(monkeypatch, auth=False)
    assert not [box for box in at.selectbox if box.key == "demo_user"]


def test_demo_mode_is_ignored_when_auth_exists(monkeypatch, demo_store_is_fresh):
    """With an [auth] section the picker is gone and sign-in is offered instead (D18)."""
    at = start_demo(monkeypatch, auth=True)
    assert not [box for box in at.selectbox if box.key == "demo_user"]
    assert button(at, "Sign in with Google")


def test_a_deleted_demo_user_stays_on_the_start_page(monkeypatch, demo_store_is_fresh):
    """After a demo user is deleted, picking them shows the start page, never an account form."""
    at = start_demo(monkeypatch)
    from src.store import my_data

    with db.connect(resources.demo_store()) as conn:
        my_data.delete_user_data(conn, demo.OTHER_GYMER.id, no_threads)
    at.selectbox(key="demo_user_start").set_value(demo.OTHER_GYMER.id).run(timeout=30)
    assert "Set up your account" not in texts(at)
    assert "pick a made-up user below to try" in texts(at)
    assert not at.tabs
    assert "Demo gymer Kim** ·" not in texts(at)
    assert at.session_state["demo_user"] is None  # the deleted pick is dropped


def test_deleting_an_entry_reloads_the_profile_from_the_store(monkeypatch, gymer_with_records):
    """After the last profile entry is deleted, the sidebar no longer shows the deleted profile."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    with db.connect() as conn:
        (entry,) = records.list_profile_entries(conn, USER_ID, USER_ID)
    at.selectbox(key="my_data_entry").set_value(("profile_entries", entry["id"])).run(timeout=30)
    button(at, "Delete this entry").click().run(timeout=30)
    assert at.session_state["profile"] is None


def test_a_delete_then_a_store_failure_leaves_no_stored_profile(monkeypatch, gymer_with_records):
    """If the store fails on the rerun after a delete, no stored profile is left for the chat."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    with db.connect() as conn:
        weights = records.list_body_measurements(conn, USER_ID, USER_ID)
    at.selectbox(key="my_data_entry").set_value(("body_measurements", weights[0]["id"]))
    at.run(timeout=30)
    real = db.connect
    count = {"opens": 0}

    def failing_after_the_delete(path=None):
        """Let the delete's own opening work, then fail as connect() does."""
        count["opens"] += 1
        # This run's resolve(), the sidebar's notification bell (T9.29), the page's list and the
        # delete.
        if count["opens"] > 4:
            raise db.StoreError("C:/private/folder")
        return real(path)

    monkeypatch.setattr(db, "connect", failing_after_the_delete)
    button(at, "Delete this entry").click().run(timeout=30)
    assert "profile" not in at.session_state


def test_my_data_says_where_the_relationships_are(monkeypatch, gymer_with_records):
    """The gymer's intro: relationships, sharing, questions, the coach's reads, the read mark."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    page = texts(at)
    assert "relationships, sharing choices, the foods your coaches suggested to you" in page
    # T11.7: the coaches' meal plans for the gymer are in the export too.
    assert "the meal plans your coaches set for you, your ratings" in page
    assert "your coach's reads of your data and your notification read mark" in page


def test_demo_mode_opens_on_the_start_page(monkeypatch, demo_store_is_fresh):
    """A new demo session sees the start page: the picker, no Google button and no guest."""
    at = start_demo(monkeypatch)
    assert "pick a made-up user below to try" in texts(at)
    assert not at.tabs
    assert [item.label for item in at.button] == ["Deutsch"]  # only the language link
    assert "go to the AI model through OpenRouter" in texts(at)
    assert "guest" not in texts(at).lower()


def test_leaving_a_demo_user_returns_to_the_start_page(monkeypatch, demo_store_is_fresh):
    """Picking a demo user, then none in the sidebar, shows the start page (the pick is cleared)."""
    at = start_demo(monkeypatch)
    at.selectbox(key="demo_user_start").set_value(demo.SHARING_GYMER.id).run(timeout=30)
    assert "Demo gymer Sam · Gymer" in texts(at)
    picker = at.selectbox(key="demo_user")
    assert picker.options[0] == "None (back to the start page)"
    picker.set_value(None).run(timeout=30)
    assert not at.tabs
    assert "pick a made-up user below to try" in texts(at)


@pytest.mark.parametrize(
    ("language", "placeholder"), [("en", "Choose a demo user"), ("de", "Demo-Nutzer wählen")]
)
def test_the_sidebar_demo_picker_has_the_app_s_own_placeholder(
    monkeypatch, demo_store_is_fresh, language, placeholder
):
    """The sidebar's picker shows the app's text while one types, not Streamlit's English one."""
    at = start_demo(monkeypatch, language=language)
    at.selectbox(key="demo_user_start").set_value(demo.SHARING_GYMER.id).run(timeout=30)
    assert at.selectbox(key="demo_user").proto.placeholder == placeholder


def test_a_prepared_export_leaves_the_session_when_the_account_is_gone(
    monkeypatch, gymer_with_records
):
    """An export prepared before the account was deleted in another tab is not kept (T9.14)."""
    at = open_my_data(start(monkeypatch, user=signed_in()))
    button(at, "Prepare the export").click().run(timeout=30)
    assert at.session_state[my_data_page.EXPORT_KEY]
    with db.connect() as conn:
        stored_data.delete_user_data(conn, USER_ID, no_threads)
    at.run(timeout=30)
    assert my_data_page.EXPORT_KEY not in at.session_state
