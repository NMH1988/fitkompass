"""A food the table lacks (T11.21): the gymer asks their coach to add it, the coach answers.

A gymer who shares nutrition with the coach they are connected with now asks from Today (under the
food form) or from a draft card with no match (`views/drafts.py`, for messages, photos and voice
notes alike): there the name field starts with the card's own words only once the gymer presses the
button, and the gymer edits it before sending. The request holds the name and an optional note,
nothing else, and only what the gymer sends is stored. The coach sees the open requests on Client
week and answers with a recipe of theirs (the gymer logs it from Recipes, with the store's check
that it is their current coach's and the portion factor) or closes it with a reason from a fixed
list. Both sides see the name and note as plain text (`tables.one_line()`, which also breaks the
bare links Markdown makes whatever is escaped, and `st.text`), so a link or an image in them is
shown as written and never loaded or followed. Every read and write goes through the store with the
session's own user ID (`views/account.py`); nothing here reaches a model or the USDA API.
"""

from typing import NoReturn

import streamlit as st

from src import account as accounts
from src import config
from src.store import food_requests
from src.store import recipes as store_recipes
from src.store.access import NotFound
from src.store.values import StoreValueError
from views import account, recipe_library, recipes
from views.tables import berlin_time, one_line
from views.text import label_of, t

# The outcome of the last send or answer, shown once on the next run: ("saved" | "error", key).
FLASH_KEY = "food_requests_flash"
# The draft card whose "Ask your coach" button was pressed: its form is open with the card's words.
OPEN_KEY = "food_requests_open"
TODAY_FORM = "food_request_today"
# How many requests each form has stored this session: a part of its fields' keys, so a stored
# request starts the next one with empty fields.
SENT_KEY = "food_requests_sent"


def _flash(outcome: str, key: str) -> NoReturn:
    """Keep the outcome of the user's action for the next run, and rerun (never returns)."""
    st.session_state[FLASH_KEY] = (outcome, key)
    st.rerun()


def show_flash() -> None:
    """Show the outcome of the user's last send or answer once."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is None:
        return
    outcome, key = flash
    if outcome == "saved":
        st.success(t(key), icon=":material/check_circle:")
    else:
        st.error(t(key), icon=":material/error:")


def _send(user_id: str, key: str, name: str, note: str) -> NoReturn:
    """Store the gymer's request; keep its outcome, or why it was refused, for the next run."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            food_requests.ask_food_request(conn, user_id, name, note)
    except StoreValueError:
        _flash("error", "food_requests.invalid")
    except food_requests.TooManyOpen:
        _flash("error", "food_requests.too_many")
    except NotFound:
        # No current coach sharing nutrition any more (or the account is gone).
        _flash("error", "food_requests.no_coach")
    except accounts.StoreUnavailable:
        _flash("error", "account.store_unavailable")
    # Only a stored request empties the form, a refused one keeping what the gymer wrote to fix it.
    # The fields get new keys rather than deleted ones: the browser keeps a widget's own value when
    # its key is only deleted, and would show the sent name again.
    sent = st.session_state.setdefault(SENT_KEY, {})
    sent[key] = sent.get(key, 0) + 1
    st.session_state.pop(OPEN_KEY, None)
    _flash("saved", "food_requests.sent")


def _one_line(words: str) -> str:
    """Return a card's words on one line, cut to the name's length limit, for the name field."""
    return " ".join(words.split())[: config.FOOD_REQUEST_NAME_MAX_CHARS]


def ask_form(user_id: str, key: str, prefill: str = "") -> None:
    """Show the request's form: the food's name (from `prefill`), an optional note and Send."""
    sends = st.session_state.get(SENT_KEY, {}).get(key, 0)
    with st.form(key, border=False):
        name = st.text_input(
            t("food_requests.name"),
            value=_one_line(prefill),
            max_chars=config.FOOD_REQUEST_NAME_MAX_CHARS,
            key=f"{key}_name_{sends}",
        )
        note = st.text_area(
            t("food_requests.note"),
            max_chars=config.FOOD_REQUEST_NOTE_MAX_CHARS,
            key=f"{key}_note_{sends}",
        )
        st.caption(f":material/lock: {t('food_requests.privacy')}")
        sent = st.form_submit_button(
            t("food_requests.send"), icon=":material/send:", type="primary"
        )
    if sent:
        _send(user_id, key, name, note)


def _may_ask(user_id: str) -> bool:
    """Return whether the gymer shares nutrition with their coach now (False if the store fails)."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            return food_requests.can_ask(conn, user_id)
    except accounts.StoreUnavailable, NotFound:
        return False


def card_buttons(user_id: str, cards: list[dict], form_key: str) -> None:
    """Under a draft's cards, offer to ask the coach for each food card with no match."""
    # The outcome of a send from here (the Messages page shows no other flash of this module).
    show_flash()
    unmatched = [
        (index, card.get("asked") or "")
        for index, card in enumerate(cards)
        if card["kind"] == "food" and card["food_name"] is None
    ]
    if not unmatched or not _may_ask(user_id):
        return
    st.markdown(f"**{t('food_requests.card_title')}**")
    for index, words in unmatched:
        key = f"{form_key}_ask_{index}"
        if st.session_state.get(OPEN_KEY) == key:
            # Only now, after the press, does the name field start with the card's words.
            with st.container(border=True):
                ask_form(user_id, key, prefill=words)
            continue
        label = (
            t("food_requests.card_button", food=one_line(words))
            if words.strip()
            else t("food_requests.card_button_unnamed")
        )
        if st.button(label, key=f"{key}_button", icon=":material/add_circle:"):
            st.session_state[OPEN_KEY] = key
            st.rerun()


def _reason(reason: str) -> str:
    """Return a closing reason's label in the session's language."""
    return t(f"food_requests.reason.{reason}")


def _gymer_row(request: dict) -> None:
    """Show one of the gymer's requests: the name, the note, when, and where it stands."""
    st.markdown(f"**{one_line(request['name'])}** · {berlin_time(request['created_at'])}")
    if request["note"]:
        st.text(request["note"])  # the gymer's own words, never read as Markdown
    status = request["status"]
    if status == "answered" and request["recipe_name"] is not None:
        # The coach's recipe name is the coach's own text: escaped, with no link of its own.
        recipe = one_line(request["recipe_name"])
        st.caption(t("food_requests.status.answered", recipe=recipe))
        st.page_link(
            recipes.page_ref(),
            label=t("food_requests.recipes_link"),
            icon=":material/cooking:",
            query_params=recipes.focus_params(request["recipe_id"]),
        )
    elif status == "answered":
        st.caption(t("food_requests.status.removed"))
    elif status == "closed_by_coach":
        st.caption(t("food_requests.status.closed_by_coach", reason=_reason(request["reason"])))
    else:
        st.caption(t(f"food_requests.status.{status}"))


def gymer_section(user: dict) -> None:
    """Show Today's request form, if the gymer may ask, and the gymer's own requests."""
    user_id = user["id"]
    try:
        with accounts.open_store(account.store_path()) as conn:
            may_ask = food_requests.can_ask(conn, user_id)
            mine = food_requests.list_food_requests(conn, user_id, user_id)
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        return  # the account was deleted in another tab; the next run signs it out
    if may_ask:
        with st.expander(t("food_requests.ask_title"), icon=":material/add_circle:"):
            st.caption(t("food_requests.ask_intro"))
            ask_form(user_id, TODAY_FORM)
    if mine:
        title = t("food_requests.mine_title", count=len(mine))
        with st.expander(title, icon=":material/live_help:"):
            for request in reversed(mine):  # the newest first
                with st.container(border=True):
                    _gymer_row(request)


def _answer(user: dict, request_id: int, recipe_id: int | None, reason: str | None) -> NoReturn:
    """Store the coach's answer; keep its outcome, or why it was refused, for the next run."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            food_requests.answer_food_request(
                conn, user["id"], request_id, recipe_id=recipe_id, reason=reason
            )
    except StoreValueError:
        _flash("error", "food_requests.pick_one")
    except food_requests.AlreadyAnswered:
        _flash("error", "food_requests.already_answered")
    except NotFound:
        _flash("error", "food_requests.gone")
    except accounts.StoreUnavailable:
        _flash("error", "account.store_unavailable")
    _flash("saved", "food_requests.answered")


@st.fragment
def _answer_choice(user: dict, request: dict, own: list[dict]) -> None:
    """Show the coach's answer to one open request: one of their recipes, or a closing reason."""
    # Not a form: only the field of the answer chosen shows, which needs a rerun when the choice
    # changes. A fragment reruns this answer alone, not the page's audited reads.
    key = f"food_answer_{request['id']}"
    names = {recipe["id"]: recipe["name"] for recipe in own}
    how = st.radio(
        t("food_requests.answer_how"),
        ("recipe", "close"),
        format_func=label_of("food_requests.answer"),
        horizontal=True,
        key=f"{key}_how",
    )
    recipe_id = reason = None
    if how == "recipe":
        # A selectbox shows its options as plain text, so a recipe's name needs no escaping.
        recipe_id = st.selectbox(
            t("food_requests.recipe"),
            list(names),
            index=None,
            format_func=names.__getitem__,
            placeholder=t("food_requests.recipe_placeholder"),
            disabled=not names,
            key=f"{key}_recipe",
        )
        if not names:
            st.caption(t("food_requests.no_recipes"))
    else:
        reason = st.selectbox(
            t("food_requests.reason"),
            config.FOOD_REQUEST_REASONS,
            index=None,
            format_func=label_of("food_requests.reason"),
            key=f"{key}_reason",
        )
    if st.button(t("food_requests.answer_send"), icon=":material/send:", key=f"{key}_send"):
        if recipe_id is None and reason is None:
            _flash("error", "food_requests.pick_one")
        _answer(user, request["id"], recipe_id, reason)


def _coach_row(request: dict) -> None:
    """Show a client's request as they wrote it: the name, the note and when."""
    st.markdown(f"**{one_line(request['name'])}**")
    if request["note"]:
        st.text(request["note"])  # the client's own words, never read as Markdown
    st.caption(t("food_requests.asked_at", time=berlin_time(request["created_at"])))


def _answered_line(request: dict) -> str:
    """Return how the coach answered a request, as one escaped line."""
    if request["status"] == "closed_by_coach":
        return t("food_requests.coach_status.closed_by_coach", reason=_reason(request["reason"]))
    if request["recipe_name"] is None:
        return t("food_requests.coach_status.removed")
    recipe = one_line(request["recipe_name"])
    return t("food_requests.coach_status.answered", recipe=recipe)


def coach_section(user: dict, client_id: str) -> None:
    """Show the client's requests on Client week while they share nutrition, to answer them."""
    show_flash()
    try:
        with accounts.open_store(account.store_path()) as conn:
            # An audited read of the client's requests, as each read on this page is.
            found = food_requests.list_food_requests(conn, user["id"], client_id)
            own = store_recipes.list_recipes(conn, user["id"]) if found else []
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        return  # nutrition is not shared (any more): the client's requests are not the coach's
    if not found:
        return
    st.subheader(t("food_requests.coach_title"))
    st.caption(t("food_requests.coach_intro"))
    waiting = [request for request in found if request["status"] == "open"]
    if not waiting:
        st.caption(t("food_requests.coach_none"))
    for request in waiting:
        with st.container(border=True):
            _coach_row(request)
            _answer_choice(user, request, own)
    if waiting:
        st.page_link(
            recipe_library.page_ref(),
            label=t("food_requests.library_link"),
            icon=":material/cooking:",
        )
    answered = [request for request in found if request["status"] != "open"]
    if answered:
        title = t("food_requests.coach_answered_title", count=len(answered))
        with st.expander(title, icon=":material/task_alt:"):
            for request in reversed(answered):
                _coach_row(request)
                st.caption(_answered_line(request))
