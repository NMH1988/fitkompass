"""UI tests for a food the table lacks (T11.21): the gymer asks, the coach answers with a recipe.

The gymer asks from Today and from a draft card with no match (a message's draft and a photo's),
where the name starts with the card's words only after the press; a gymer with no coach, or who
does not share nutrition, sees no button. The coach answers on Client week with a recipe of theirs
or a reason; the gymer sees the answer, the recipe gone, or the request closed. The name and the
note are plain text. English and German.
"""

import ast
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src import config, drafting, media
from src import recipes as recipe_service
from src.store import ai_consents, db, food_requests, messages, recipes, users
from tests.fakes import ScriptedMediaModel, ScriptedTranslator
from tests.test_app_account import PROFILE, USER_ID, page_links, signed_in, start, store_account
from tests.test_app_dashboards import (
    ALEX,
    BO,
    coach_world,  # noqa: F401 (a fixture used by name)
)
from tests.test_app_media_drafts import _photo, _press_with
from tests.test_app_messages import _run
from tests.test_app_sharing import open_page
from tests.test_app_today import POLLOCK, open_today
from views import client_week, navigation, resources
from views import food_requests as food_requests_view
from views.tables import WORD_JOINER

pytestmark = pytest.mark.usefixtures("no_env_key")

ROOT = Path(__file__).resolve().parents[1]
COACH = "coach-ola-t1121"
# A food the USDA table has no row for, and the Markdown a name or a note must not render.
MISSING = "Banh xeo"
TRICKY = "Pho [tap](https://example.invalid/x) ![px](https://example.invalid/p.png)"
NOTE = "CANARY-NOTE **from** the corner shop"
# Bare links GitHub-flavoured Markdown makes whatever is escaped, each with the text it links from.
BARE_LINKS = [
    ("www.example.invalid", "www."),
    ("promo@example.invalid", "o@"),
    ("https://example.invalid/x", "https:"),
]


def _everything(at: AppTest) -> str:
    """Return every caption, Markdown, message, subheader and plain text of the page as one text."""
    parts = [
        *at.caption,
        *at.markdown,
        *at.error,
        *at.subheader,
        *at.info,
        *at.success,
        *at.warning,
        *at.text,
    ]
    return "\n".join(str(part.value) for part in parts)


def _requests(user_id: str = USER_ID) -> list[dict]:
    """Return the user's own requests, read from the store."""
    with db.connect() as conn:
        return food_requests.list_food_requests(conn, user_id, user_id)


def _coach(shares: tuple[str, ...] = ("nutrition",)) -> int:
    """Store the canary gymer with a profile and a coach they share these scopes with."""
    store_account("gymer", "Mia", profile=PROFILE)
    with db.connect() as conn:
        users.create_user(conn, COACH, "coach", "Coach Ola")
        relationship = users.start_relationship(conn, COACH, USER_ID)
        for scope in shares:
            users.set_consent(conn, USER_ID, relationship, scope, True)
    return relationship


def _today(monkeypatch, language: str = "en") -> AppTest:
    """Run the app signed in as the canary gymer and open Today."""
    return open_today(start(monkeypatch, user=signed_in(), language=language))


def _name_inputs(at: AppTest) -> list:
    """Return the request forms' name fields on the page."""
    return [item for item in at.text_input if item.label in ("Food name", "Name des Lebensmittels")]


def _send(at: AppTest, label: str = "Send to my coach") -> AppTest:
    """Press the one send button of a request form and run the page."""
    [send] = [item for item in at.button if item.label == label]
    return send.click().run(timeout=30)


def _ask_from_today(monkeypatch, name: str, note: str = "") -> AppTest:
    """Fill Today's request form and send it."""
    at = _today(monkeypatch)
    [field] = _name_inputs(at)
    field.set_value(name)
    [area] = [item for item in at.text_area if item.label == "Note for your coach (optional)"]
    area.set_value(note)
    return _send(at)


# --- The gymer on Today -----------------------------------------------------------------------


def test_a_sharing_gymer_asks_from_today_and_only_name_and_note_are_stored(monkeypatch):
    """The form sends the name and the note; the list says it waits for the coach."""
    _coach()
    at = _ask_from_today(monkeypatch, MISSING, NOTE)
    assert "Sent to your coach." in _everything(at)
    [request] = _requests()
    assert (request["name"], request["note"], request["coach_id"]) == (MISSING, NOTE, COACH)
    assert "Waiting for your coach's answer." in _everything(at)
    # The fields start empty again, under new keys, so the browser drops what was sent.
    [field] = _name_inputs(at)
    assert (field.value, field.key) == ("", f"{food_requests_view.TODAY_FORM}_name_1")
    # The privacy line says who reads it and that it reaches no model or USDA.
    assert "never sent to an AI model or to USDA" in _everything(at)


@pytest.mark.parametrize("shares", [(), ("body", "training")])
def test_a_gymer_who_does_not_share_nutrition_sees_no_button(monkeypatch, shares):
    """A coach without the nutrition scope: no form, no button."""
    _coach(shares)
    at = _today(monkeypatch)
    assert _name_inputs(at) == []
    assert "A food not in the list? Ask your coach to add it" not in [e.label for e in at.expander]


def test_a_gymer_with_no_coach_sees_no_button(monkeypatch):
    """No current coach: no form."""
    store_account("gymer", "Mia", profile=PROFILE)
    assert _name_inputs(_today(monkeypatch)) == []


def test_a_bad_name_is_refused_with_a_message_and_nothing_stored(monkeypatch):
    """A name of spaces only is refused by the store; the page says why."""
    _coach()
    at = _ask_from_today(monkeypatch, "   ")
    assert "Write the food's name on one line" in _everything(at)
    assert _requests() == []
    [field] = _name_inputs(at)
    assert field.value == "   "  # a refused request keeps what was written, to fix it


def test_the_name_and_note_show_as_plain_text(monkeypatch):
    """A link or an image in the name is escaped; the note is plain text, never Markdown."""
    _coach()
    at = _ask_from_today(monkeypatch, TRICKY, NOTE)
    [line] = [str(m.value) for m in at.markdown if "Pho" in str(m.value)]
    assert "](" not in line.replace("\\]", "") and "\\[tap\\]" in line and "!\\[px\\]" in line
    assert NOTE in [str(item.value) for item in at.text]


@pytest.mark.parametrize(("name", "linked"), BARE_LINKS)
def test_a_bare_link_in_the_name_is_broken_for_the_gymer(monkeypatch, name, linked):
    """A bare web or e-mail address, which Markdown links whatever is escaped, is broken."""
    _coach()
    at = _ask_from_today(monkeypatch, name)
    [line] = [str(m.value) for m in at.markdown if "example" in str(m.value)]
    assert linked not in line and WORD_JOINER in line


def _answer(recipe: bool = True) -> int | None:
    """Answer the gymer's only request as the coach: with a new recipe, or closed as unclear."""
    with db.connect() as conn:
        [request] = food_requests.list_food_requests(conn, USER_ID, USER_ID)
        if not recipe:
            food_requests.answer_food_request(conn, COACH, request["id"], reason="unclear")
            return None
        recipe_id = recipe_service.save_recipe(
            conn, COACH, None, name="Pollock pancake", steps="Fry.", rows=[(POLLOCK, 150.0)]
        )
        food_requests.answer_food_request(conn, COACH, request["id"], recipe_id=recipe_id)
        return recipe_id


def test_the_gymer_sees_the_recipe_and_a_link_to_that_recipe(monkeypatch):
    """An answer names the coach's recipe and links to the Recipes page open on that recipe."""
    _coach()
    _ask_from_today(monkeypatch, MISSING)
    recipe_id = _answer()
    at = _today(monkeypatch)
    assert "Your coach added it as the recipe “Pollock pancake”. Log it from Recipes." in (
        _everything(at)
    )
    [link] = [item.proto for item in at.get("page_link") if item.proto.label == "Open this recipe"]
    assert link.query_string == f"recipe={recipe_id}"


def test_a_deleted_recipe_shows_as_no_longer_available(monkeypatch):
    """The coach's delete leaves the answer, without the recipe."""
    _coach()
    _ask_from_today(monkeypatch, MISSING)
    recipe_id = _answer()
    with db.connect() as conn:
        recipes.delete_recipe(conn, COACH, recipe_id)
    text = _everything(_today(monkeypatch))
    assert "Your coach answered with a recipe that is no longer available." in text
    assert "Pollock pancake" not in text


def test_a_reason_and_a_stopped_share_show_on_the_gymer_s_list(monkeypatch):
    """A closed request shows the coach's reason; one left open closes when sharing stops."""
    relationship = _coach()
    _ask_from_today(monkeypatch, MISSING)
    _answer(recipe=False)
    _ask_from_today(monkeypatch, "Com tam")
    with db.connect() as conn:
        users.set_consent(conn, USER_ID, relationship, "nutrition", False)
    text = _everything(_today(monkeypatch))
    assert "Your coach closed it: It is not clear which food is meant." in text
    assert "Closed: you stopped sharing nutrition with this coach" in text


def test_the_gymer_s_texts_in_german(monkeypatch):
    """The form and the list in German."""
    _coach()
    with db.connect() as conn:
        food_requests.ask_food_request(conn, USER_ID, MISSING)
    at = _today(monkeypatch, "de")
    labels = [e.label for e in at.expander]
    assert "Ein Lebensmittel fehlt in der Liste? Bitten Sie Ihren Coach, es hinzuzufügen" in labels
    assert "Ihre Anfragen nach Lebensmitteln (1)" in labels
    assert "Wartet auf die Antwort Ihres Coachs." in _everything(at)


# --- The gymer on a draft card ----------------------------------------------------------------


def _unmatched_reply(food: str = MISSING) -> str:
    """Return a draft model reply with one food the table has no row for."""
    return json.dumps(
        {
            "foods": [{"food": food, "grams": 200.0, "meal": "lunch"}],
            "weight": None,
            "workout": [],
        }
    )


def _message_cards(monkeypatch, tmp_path, shares=("nutrition",), food=MISSING) -> AppTest:
    """Open the Messages page with one draft card the table had no match for."""
    relationship = _coach(shares)
    with db.connect() as conn:
        messages.send_message(conn, USER_ID, relationship, "CANARY-MSG banh xeo for lunch")
        ai_consents.give(conn, USER_ID, drafting.PURPOSE, drafting.consent_version())
    prompt = tmp_path / "draft_entries_system.md"
    prompt.write_text("Draft the client's log entries. Test prompt.", encoding="utf-8")
    monkeypatch.setattr(config, "DRAFT_PROMPT_PATH", prompt)
    fake = ScriptedTranslator(plans=[_unmatched_reply(food)], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "draft_model", lambda: fake)
    at = _run(monkeypatch)
    [press] = [item for item in at.button if item.label == "Draft entries from my messages"]
    press.click()
    return at.run(timeout=30)


def _card_button(at: AppTest):
    """Return the card's "Ask your coach" button, if there is one."""
    found = [item for item in at.button if item.label.startswith("Ask your coach to add")]
    return found[0] if found else None


def test_a_message_card_with_no_match_asks_the_coach_with_its_words_after_the_press(
    monkeypatch, tmp_path
):
    """The field starts with the card's words only once pressed; the gymer edits and sends."""
    at = _message_cards(monkeypatch, tmp_path)
    button = _card_button(at)
    assert button is not None and button.label == f"Ask your coach to add “{MISSING}”"
    assert _name_inputs(at) == []  # no field, and nothing stored, before the press
    assert _requests() == []
    at = button.click().run(timeout=30)
    [field] = _name_inputs(at)
    assert field.value == MISSING
    field.set_value(f"{MISSING} with shrimp")
    at = _send(at)
    assert [row["name"] for row in _requests()] == [f"{MISSING} with shrimp"]
    assert "Sent to your coach." in _everything(at)


@pytest.mark.parametrize(("name", "linked"), BARE_LINKS)
def test_a_bare_link_in_a_card_s_words_is_broken_on_its_button(monkeypatch, tmp_path, name, linked):
    """The button's label, read as Markdown, breaks a bare address in the model's words."""
    at = _message_cards(monkeypatch, tmp_path, food=name)
    button = _card_button(at)
    assert button is not None
    assert linked not in button.label and WORD_JOINER in button.label


def test_a_message_card_offers_nothing_without_a_nutrition_share(monkeypatch, tmp_path):
    """A gymer who shares nothing with the coach gets no button on the card."""
    at = _message_cards(monkeypatch, tmp_path, shares=())
    assert _card_button(at) is None


def test_a_photo_card_with_no_match_asks_the_coach_too(monkeypatch, tmp_path):
    """A photo's draft card (T11.10) offers the same button, its words in the field once pressed."""
    _coach()
    for name, setting in (
        ("photo.md", "PHOTO_PROMPT_PATH"),
        ("voice.md", "VOICE_PROMPT_PATH"),
        ("draft.md", "DRAFT_PROMPT_PATH"),
    ):
        path = tmp_path / name
        path.write_text(f"Test prompt {name}.", encoding="utf-8")
        monkeypatch.setattr(config, setting, path)
    first = ScriptedMediaModel(replies=["A plate of banh xeo."])
    draft = ScriptedTranslator(plans=[_unmatched_reply()], model_name=config.DRAFT_MODEL)
    monkeypatch.setattr(resources, "media_model", lambda kind: first)
    monkeypatch.setattr(resources, "draft_model", lambda: draft)
    with db.connect() as conn:
        ai_consents.give(conn, USER_ID, media.PURPOSE, media.consent_version())
    at = _press_with(monkeypatch, _today(monkeypatch), "photo", _photo())
    # Today's own form is in its expander; the card's field appears only after the press.
    before = len(_name_inputs(at))
    at = _card_button(at).click().run(timeout=30)
    fields = _name_inputs(at)
    assert len(fields) == before + 1
    assert fields[-1].value == MISSING
    assert _requests() == []


# --- The coach on Client week -----------------------------------------------------------------


def _client_week(monkeypatch, client: str = ALEX, language: str = "en") -> AppTest:
    """Open Client week as the canary coach with the client picked."""
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.CLIENT_WEEK)
    return at.selectbox(key=client_week.PICK_KEY).set_value(client).run(timeout=30)


def _alex_asks(name: str = TRICKY, note: str | None = NOTE) -> int:
    """Store Alex's request to the canary coach; return its ID."""
    with db.connect() as conn:
        return food_requests.ask_food_request(conn, ALEX, name, note)


def _coach_recipe() -> int:
    """Save a recipe of the canary coach; return its ID."""
    with db.connect() as conn:
        return recipe_service.save_recipe(
            conn, USER_ID, None, name="Pollock pancake", steps="Fry.", rows=[(POLLOCK, 150.0)]
        )


@pytest.mark.usefixtures("coach_world")
def test_the_coach_sees_the_request_escaped_and_answers_with_a_recipe(monkeypatch):
    """The name escaped, the note as plain text; the answer links the coach's recipe, audited."""
    request_id = _alex_asks()
    recipe_id = _coach_recipe()
    at = _client_week(monkeypatch)
    assert "Foods the client asked you to add" in [str(s.value) for s in at.subheader]
    [line] = [str(m.value) for m in at.markdown if "Pho" in str(m.value)]
    assert "](" not in line.replace("\\]", "")
    assert NOTE in [str(item.value) for item in at.text]
    assert "Make a recipe from USDA foods in your Recipe library" in page_links(at)
    at.selectbox(key=f"food_answer_{request_id}_recipe").set_value(recipe_id)
    [send] = [item for item in at.button if item.label == "Send answer"]
    at = send.click().run(timeout=30)
    assert "Answer sent." in _everything(at)
    [request] = _requests(ALEX)
    assert (request["status"], request["recipe_id"]) == ("answered", recipe_id)
    assert "Answered with your recipe “Pollock pancake”." in _everything(at)
    with db.connect() as conn:
        actions = [row["action"] for row in conn.execute("SELECT action FROM audit_log")]
    assert "food_request_answered" in actions


@pytest.mark.usefixtures("coach_world")
@pytest.mark.parametrize(("name", "linked"), BARE_LINKS)
def test_a_bare_link_in_the_name_is_broken_for_the_coach(monkeypatch, name, linked):
    """The coach's row breaks a bare web or e-mail address in the client's name too."""
    _alex_asks(name=name, note=None)
    at = _client_week(monkeypatch)
    [line] = [str(m.value) for m in at.markdown if "example" in str(m.value)]
    assert linked not in line and WORD_JOINER in line


@pytest.mark.usefixtures("coach_world")
def test_the_coach_closes_a_request_with_a_reason(monkeypatch):
    """Close with a reason from the list; with neither chosen, nothing is sent."""
    request_id = _alex_asks()
    at = _client_week(monkeypatch)
    [send] = [item for item in at.button if item.label == "Send answer"]
    at = send.click().run(timeout=30)
    assert "Choose a recipe, or a reason to close the request." in _everything(at)
    assert _requests(ALEX)[0]["status"] == "open"
    at.radio(key=f"food_answer_{request_id}_how").set_value("close").run(timeout=30)
    at.selectbox(key=f"food_answer_{request_id}_reason").set_value("not_buildable")
    [send] = [item for item in at.button if item.label == "Send answer"]
    send.click().run(timeout=30)
    [request] = _requests(ALEX)
    assert (request["status"], request["reason"]) == ("closed_by_coach", "not_buildable")


def _answer_fields(at: AppTest, request_id: int) -> set[str]:
    """Return which of the answer's two pickers the page shows: recipe, reason or both."""
    keys = {item.key for item in at.selectbox}
    shown = {
        "recipe": f"food_answer_{request_id}_recipe",
        "reason": f"food_answer_{request_id}_reason",
    }
    return {field for field, key in shown.items() if key in keys}


@pytest.mark.usefixtures("coach_world")
def test_only_the_chosen_answer_s_picker_shows(monkeypatch):
    """With a recipe, only the recipe picker shows; closing, only the reason picker."""
    request_id = _alex_asks()
    _coach_recipe()
    at = _client_week(monkeypatch)
    assert _answer_fields(at, request_id) == {"recipe"}
    at = at.radio(key=f"food_answer_{request_id}_how").set_value("close").run(timeout=30)
    assert _answer_fields(at, request_id) == {"reason"}
    at = at.radio(key=f"food_answer_{request_id}_how").set_value("recipe").run(timeout=30)
    assert _answer_fields(at, request_id) == {"recipe"}


@pytest.mark.usefixtures("coach_world")
def test_a_client_who_does_not_share_nutrition_shows_no_requests(monkeypatch):
    """Bo shares training only: no section, as the store refuses the read."""
    at = _client_week(monkeypatch, BO)
    assert "Foods the client asked you to add" not in [str(s.value) for s in at.subheader]


@pytest.mark.usefixtures("coach_world")
def test_the_coach_s_section_in_german(monkeypatch):
    """The heading, the reasons and the button in German."""
    _alex_asks()
    at = _client_week(monkeypatch, language="de")
    assert "Lebensmittel, um die der Klient Sie bittet" in [str(s.value) for s in at.subheader]
    assert [item for item in at.button if item.label == "Antwort senden"]


@pytest.mark.usefixtures("coach_world")
def test_the_coach_is_told_of_the_request(monkeypatch):
    """The coach's notification names the client, never the food."""
    _alex_asks(name="CANARY-FOOD pho", note=None)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.NOTIFICATIONS)
    lines = [str(m.value) for m in at.markdown]
    assert any("Alex asked you to add a food." in line for line in lines)
    assert not any("CANARY-FOOD" in line for line in lines)


@pytest.mark.parametrize(
    ("language", "told"),
    [
        ("en", "The same holds when you ask them to add a food, while you share nutrition"),
        ("de", "Dasselbe gilt, wenn Sie ihn bitten, ein Lebensmittel hinzuzufügen"),
    ],
)
def test_the_sharing_page_says_the_coach_is_told_of_a_request(monkeypatch, language, told):
    """The sharing text names the coach's notification of a request and the nutrition scope."""
    _coach()
    at = open_page(start(monkeypatch, user=signed_in(), language=language), navigation.SHARING)
    assert told in _everything(at)


@pytest.mark.parametrize("recipe", [True, False])
def test_the_gymer_is_told_of_the_answer(monkeypatch, recipe):
    """The gymer's notification names the coach, never the food or the recipe."""
    _coach()
    with db.connect() as conn:
        food_requests.ask_food_request(conn, USER_ID, "CANARY-FOOD pho")
    _answer(recipe=recipe)
    at = open_page(start(monkeypatch, user=signed_in()), navigation.NOTIFICATIONS)
    lines = [str(m.value) for m in at.markdown]
    assert any("Coach Ola answered your request for a food." in line for line in lines)
    assert not any("CANARY-FOOD" in line or "Pollock" in line for line in lines)


# --- Nothing reaches a model or the USDA API --------------------------------------------------


@pytest.mark.parametrize("path", ["src/store/food_requests.py", "views/food_requests.py"])
def test_the_request_modules_import_no_model_or_food_api(path):
    """Neither the store nor the page module imports a model client, LangChain or the USDA API."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names}
    banned = ("llm", "langchain", "openai", "food_api", "agent", "resources", "drafting", "media")
    assert not [name for name in imported if any(word in name for word in banned)], imported
