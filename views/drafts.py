"""A gymer's AI drafts of log entries from their own messages, on the Messages page (T11.5).

Consent (a) is given or withdrawn here in one click, with its text (`src/drafting.py`); a consent
to an older text counts as none and asks again. Only with it, and only when the gymer presses the
button, does `src/agent/drafts.py` read the gymer's own undrafted messages of the diary's window
and pause on a message's
cards: each card says it was drafted by an AI model, and the gymer approves, edits or rejects every
card of the message, then saves them in one step. Withdrawing the consent drops the pending drafts
at once. The run lives in this session only (`Drafter`), keyed by the acting user.
"""

from collections.abc import Sequence
from datetime import date

import streamlit as st

from src import account as accounts
from src import chat, config, diary, drafting, exercises, guard, i18n, metrics, units
from src.agent import drafts as workflow
from src.agent import graph
from src.store import ai_consents, messages
from src.store.access import NotFound
from src.tools.food import food_names
from views import account, brand_motion, food_requests, public_demo, resources, tables
from views.text import label_of, lang, t

FLASH_KEY = "drafts_flash"
# The logo's keys (T11.27): in `working` while the AI drafts, and its moment on the next run. Two
# keys, so a press in a run that still shows a moment draws no element twice.
WORKING_KEY = "drafts_working"
LOGO_KEY = "drafts_logo"
# Set with the press or the decision that made new cards, for the one run that first shows them, so
# only cards just made fade in (T11.27).
NEW_CARDS_KEY = "drafts_new_cards"
# The keys' starts the stylesheet selects (T11.27): each card lifts on hover, and the cards just
# made fade in.
CARD_KEY_PREFIX = "draft_card_"
FADE_KEY_PREFIX = "fade_cards_"
# The page the drafts' moments play on.
PAGE = "messages"
# What the gymer picks on a card; an approved card whose values were changed is sent as an edit.
_CHOICES = ("approve", "reject")


def _drafter(user_id: str) -> workflow.Drafter:
    """Return the session's drafting runs of this user (demo mode can switch users)."""
    key = f"drafts_drafter_{user_id}"
    if key not in st.session_state:
        st.session_state[key] = workflow.Drafter()
    return st.session_state[key]


def _context(prompt: chat.Prompt | None = None) -> workflow.DraftContext:
    """Return a run's context: the store file, the cached model and the owner's instruction."""
    # A new run reads the instruction file; a decision passes the one its run started with.
    found = prompt or graph.load_prompt(
        config.DRAFT_PROMPT_PATH, config.DRAFT_PROMPT_MISSING_MESSAGE, "prompt.drafts_missing"
    )
    return workflow.DraftContext(
        store_path=account.store_path(), prompt=found, chat_model=resources.draft_model
    )


def _consent(user_id: str) -> bool:
    """Show consent (a) with its one-click button; return whether it holds for this text."""
    version = drafting.consent_version()
    try:
        with accounts.open_store(account.store_path()) as conn:
            current = ai_consents.current(conn, user_id, drafting.PURPOSE)
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return False
    except NotFound:
        return False
    given = current is not None and current["text_version"] == version
    st.caption(drafting.consent_text(lang()))
    if given:
        st.caption(f":material/check_circle: {t('drafts.consent_given')}")
        if st.button(t("drafts.consent_withdraw"), key="drafts_withdraw"):
            _set_consent(user_id, give=False)
        return True
    if current is not None:
        st.warning(t("drafts.consent_changed"), icon=":material/update:")
    give = withdraw = st.container(horizontal=True, gap="small")
    if give.button(t("drafts.consent_give"), key="drafts_give", type="primary"):
        _set_consent(user_id, give=True)
    # A consent to an older text still open is withdrawn here too, not only renewed.
    if current is not None and withdraw.button(t("drafts.consent_withdraw"), key="drafts_withdraw"):
        _set_consent(user_id, give=False)
    return False


def _set_consent(user_id: str, *, give: bool) -> None:
    """Give or withdraw consent (a); a withdrawal drops the pending drafts at once."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            if give:
                ai_consents.give(conn, user_id, drafting.PURPOSE, drafting.consent_version())
            else:
                ai_consents.withdraw(conn, user_id, drafting.PURPOSE)
    except accounts.StoreUnavailable, NotFound:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    if not give:
        _drafter(user_id).drop()
        st.session_state[FLASH_KEY] = ("info", "drafts.consent_withdrawn", {})
    st.rerun()


def _flash(result: workflow.RunResult) -> None:
    """Keep a run's outcome to show on the next run of the page, and the logo's moment."""
    counts = result.counts
    if result.last == "saved" and result.step_logged > 0:
        brand_motion.play(PAGE, "done")
    if result.outcome == "error":
        # Played after a save in the same press, so a press that saved and then failed wobbles.
        brand_motion.play(PAGE, "error")
    if result.outcome == "pending":
        st.session_state[NEW_CARDS_KEY] = True
    if result.outcome == "error":
        # The error's own fixed text (a bad key, no credit, a timeout, the store), then the note
        # that nothing more was logged.
        code = result.error_code if result.error_code in i18n.TEXT["en"] else "llm.error"
        found = [("error", code, {}), ("info", "drafts.error", {})]
    elif result.outcome == "nothing":
        found = ("info", "drafts.nothing", {})
    elif result.outcome == "no_consent":
        found = ("warning", "drafts.no_consent", {})
    elif result.outcome == "profile_first":
        found = ("warning", "diary.profile_first", {})
    elif result.outcome == "not_found":
        found = ("warning", "drafts.only_active", {})
    elif result.outcome == "done":
        params = {name: counts.get(name, 0) for name in ("cards", "refused", "dropped")}
        found = ("success", "drafts.done", params)
    else:
        found = None
    notes = []
    if result.last == "already":
        notes.append(("warning", "drafts.already", {}))
    elif result.last == "saved":
        notes.append(("success", "drafts.saved", {"count": result.step_logged}))
    if isinstance(found, tuple):
        found = [found]
    st.session_state[FLASH_KEY] = [*notes, *(found or [])]


def _show_flash() -> None:
    """Show the last action's outcome once, in the chosen language."""
    found = st.session_state.pop(FLASH_KEY, None)
    if not found:
        return
    for kind, key, params in [found] if isinstance(found, tuple) else found:
        getattr(st, kind)(t(key, **params))


def _press(user_id: str, thread_id: int) -> None:
    """Run the workflow up to the first message's cards (or its end) on the gymer's press."""
    try:
        context = _context()
    except chat.PromptMissingError as exc:
        st.session_state[FLASH_KEY] = ("error", exc.code, {})
        brand_motion.play(PAGE, "error")
        return
    # A press spends up to DRAFT_MAX_MESSAGES_PER_RUN model calls, so it counts against the
    # session's limit, as a chat question and a weekly review do; a refusal makes no call.
    refused = guard.session_limiter(st.session_state).try_acquire()
    if refused is not None:
        st.session_state[FLASH_KEY] = ("warning", f"drafts.{refused.reason.value}", refused.params)
        return
    with brand_motion.working(WORKING_KEY, "drafts.working"):
        result = _drafter(user_id).start(context, user_id, thread_id)
    _flash(result)


def _message_text(user_id: str, thread_id: int, message_id: int) -> str | None:
    """Return the gymer's own message the cards were drafted from, to show above them."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            rows = messages.list_messages(conn, user_id, thread_id)
    except accounts.StoreUnavailable, NotFound:
        return None
    return next((row["text"] for row in rows if row["id"] == message_id), None)


def _day_input(card: dict, key: str) -> date:
    """Show a card's day, within the diary's window."""
    today = metrics.berlin_day()
    low = date.fromordinal(today.toordinal() - config.DIARY_MAX_DAYS_BACK)
    value = min(max(date.fromisoformat(card["day"]), low), today)
    return st.date_input(t("drafts.day"), value=value, min_value=low, max_value=today, key=key)


def _summary(card: dict) -> str:
    """Return a card's grams and day as one labelled line, saying when the grams are missing."""
    parts = []
    if card["kind"] == "food":
        grams = card["grams"]
        if grams is None:
            parts.append(t("drafts.grams_missing"))
        else:
            parts.append(t("drafts.grams_line", grams=i18n.plain(grams, lang())))
    parts.append(t("drafts.day_line", day=card["day"]))
    return " · ".join(parts)


def _logged_on(user_id: str, days: set[str]) -> list[dict]:
    """Return the gymer's own food entries of the cards' days (empty if the store failed)."""
    found: list[dict] = []
    try:
        with accounts.open_store(account.store_path()) as conn:
            for day in sorted(days):
                found.extend(diary.day_items(conn, user_id, date.fromisoformat(day)))
    except accounts.StoreUnavailable, NotFound, ValueError:
        return []
    return found


def _food_card(
    card: dict, key: str, names: tuple[str, ...], logged: list[dict], meal_key: str
) -> dict:
    """Show a food card and its edit fields; return the edited card."""
    name = card["food_name"]
    st.markdown(f"**{t('drafts.card_food')}:** {chat.escape_markdown(name or '-')}")
    if card.get("asked"):
        # The model's own words for the food, so a wrong match shows.
        st.caption(t("drafts.read_as", food=chat.escape_markdown(card["asked"])))
    nutrients = drafting.food_nutrients(card)
    if nutrients is not None:
        st.caption(
            t(
                "drafts.nutrients",
                kcal=round(nutrients["kcal"]),
                protein=round(nutrients["protein_g"], 1),
                carbs=round(nutrients["carbohydrate_g"], 1),
                fat=round(nutrients["fat_g"], 1),
            )
        )
        st.caption(t("usda.source_line", source=drafting.food_source(card)))
    for item in drafting.already_logged(card, logged):
        st.warning(
            t(
                "drafts.already_logged",
                food=chat.escape_markdown(item["food_name"]),
                grams=i18n.plain(round(item["grams"], 1), lang()),
                meal=label_of("my_data.meal")(item["meal"]),
                day=card["day"],
            ),
            icon=":material/content_copy:",
        )
    # What Approve saves unless changed below: the grams and the day (the meal slot is picked
    # under it).
    st.caption(_summary(card))
    counted = card.get("from_portion")
    if counted:
        # A USDA portion name is plain text, never Markdown (docs/SECURITY.md).
        st.caption(
            t(
                "drafts.from_portion",
                count=i18n.plain(counted["count"], lang()),
                portion=chat.escape_markdown(counted["portion"]),
                grams=i18n.plain(counted["grams_each"], lang()),
            )
        )
    for missing, note in (
        (name is None, "drafts.no_match"),
        (card["grams"] is None, "drafts.no_grams"),
    ):
        if missing:
            st.caption(f":material/edit_note: {t(note)}")
    # The meal slot is picked on the card itself: a message often names none. Its value is in the
    # session state (set by card_form or the "for all" choice), so no index is passed here.
    meal = st.selectbox(
        t("drafts.meal"),
        tables.MEALS,
        format_func=label_of("my_data.meal"),
        placeholder=t("drafts.meal_placeholder"),
        key=meal_key,
    )
    with st.expander(t("drafts.change")):
        options = list(dict.fromkeys([*card["alternatives"], *names]))
        food = st.selectbox(
            t("drafts.food"),
            options,
            index=options.index(name) if name in options else None,
            key=f"{key}_food",
            filter_mode=config.FOOD_PICKER_FILTER_MODE,
        )
        grams = st.number_input(
            t("drafts.grams"),
            min_value=config.FOOD_MIN_GRAMS,
            max_value=float(config.FOOD_MAX_GRAMS),
            value=card["grams"],  # empty when the message names no amount
            step=config.DIARY_STEP_GRAMS,
            key=f"{key}_grams",
        )
        day = _day_input(card, f"{key}_day")
    return {**card, "food_name": food, "grams": grams, "meal": meal, "day": day.isoformat()}


def _weight_card(card: dict, key: str) -> dict:
    """Show a weight card and its edit fields; return the edited card."""
    st.markdown(f"**{t('drafts.card_weight')}:** {card['weight_kg']} kg")
    st.caption(_summary(card))
    low, high = config.PROFILE_WEIGHT_KG_RANGE
    with st.expander(t("drafts.change")):
        weight = st.number_input(
            t("drafts.weight_kg"),
            min_value=float(low),
            max_value=float(high),
            value=float(card["weight_kg"]),
            step=10**-units.WEIGHT_DECIMALS,
            key=f"{key}_kg",
        )
        day = _day_input(card, f"{key}_day")
    return {**card, "weight_kg": weight, "day": day.isoformat()}


def _workout_card(card: dict, key: str) -> dict:
    """Show a workout card and its edit fields; return the edited card."""
    current = lang()
    st.markdown(f"**{t('drafts.card_workout')}**")
    st.caption(_summary(card))
    for number, one in enumerate(card["sets"], start=1):
        label = tables.exercise_label(one["exercise_id"], current)
        st.caption(
            f"{t('drafts.set', number=number)}: {label} · {one['reps']} × {one['weight_kg']} kg"
        )
    edited = []
    low, high = config.WORKOUT_REPS_RANGE
    kg_low, kg_high = config.WORKOUT_WEIGHT_KG_RANGE
    ids = list(exercises.exercise_ids())
    with st.expander(t("drafts.change")):
        for number, one in enumerate(card["sets"], start=1):
            name, reps, load = st.columns([3, 1, 1])
            exercise = name.selectbox(
                t("drafts.set", number=number),
                ids,
                index=ids.index(one["exercise_id"]),
                format_func=lambda exercise_id: tables.exercise_label(exercise_id, current),
                key=f"{key}_{number}_exercise",
            )
            count = reps.number_input(
                t("drafts.reps"),
                min_value=low,
                max_value=high,
                value=one["reps"],
                key=f"{key}_{number}_reps",
            )
            weight = load.number_input(
                t("drafts.load_kg"),
                min_value=float(kg_low),
                max_value=float(kg_high),
                value=float(one["weight_kg"]),
                step=config.WORKOUT_WEIGHT_STEP["metric"],
                key=f"{key}_{number}_kg",
            )
            edited.append({"exercise_id": exercise, "reps": count, "weight_kg": weight})
        day = _day_input(card, f"{key}_day")
    return {**card, "sets": edited, "day": day.isoformat()}


def _progress(pending: workflow.RunResult) -> str:
    """Return where the run stands: this message's number, and how many were passed over."""
    line = t("drafts.progress", position=pending.position, total=pending.total)
    if pending.skipped:
        line += " · " + t("drafts.skipped", count=pending.skipped)
    return line


def _meal_key(form_key: str, index: int, turn: int) -> str:
    """Return the key of a food card's meal selector in this round of "for all" choices."""
    return f"{form_key}_{index}_meal_{turn}"


def _meal_for_all(form_key: str, foods: Sequence[int]) -> None:
    """Set every food card's meal to the "for all" choice, under new keys (a widget callback)."""
    choice = st.session_state.get(f"{form_key}_meal_all")
    if choice not in tables.MEALS:
        return  # cleared: the cards keep their own slots
    # New keys, not new values under the old ones: a card's meal changed in the form and not yet
    # submitted would otherwise be sent on Save while the card shows the choice for all (seen in
    # the browser in T11.19's Question phase; AppTest does not keep such a pending value).
    # The round is a plain key (one number per run's form, never a value of the gymer's), so it
    # stays in the session's memory after the cards are saved.
    turn = st.session_state.get(f"{form_key}_meal_round", 0) + 1
    st.session_state[f"{form_key}_meal_round"] = turn
    for index in foods:
        st.session_state[_meal_key(form_key, index, turn)] = choice
    # Emptied again, so the same slot can be chosen for all once more after a card changed.
    st.session_state[f"{form_key}_meal_all"] = None


def _meal_keys(form_key: str, cards: Sequence[dict]) -> dict[int, str]:
    """Return each food card's meal key, its value set to the AI's slot the first time it shows."""
    turn = st.session_state.get(f"{form_key}_meal_round", 0)
    keys = {}
    for index, card in enumerate(cards):
        if card["kind"] != "food":
            continue
        keys[index] = _meal_key(form_key, index, turn)
        st.session_state.setdefault(
            keys[index], card["meal"] if card["meal"] in tables.MEALS else None
        )
    return keys


def _meal_all(form_key: str, foods: Sequence[int]) -> None:
    """Show the one meal choice for every food card, above the form, when there are two or more."""
    # Outside the form: Streamlit allows no callback on a widget inside one but its submit button.
    if len(foods) < 2:
        return
    st.selectbox(
        t("drafts.meal_all"),
        tables.MEALS,
        index=None,
        format_func=label_of("my_data.meal"),
        placeholder=t("drafts.meal_all_placeholder"),
        help=t("drafts.meal_all_help"),
        key=f"{form_key}_meal_all",
        on_change=_meal_for_all,
        args=(form_key, tuple(foods)),
    )


def _card_name(card: dict) -> str:
    """Return the escaped name in a card's heading: the food, the AI's words, or the kind."""
    if card["kind"] == "food":
        return chat.escape_markdown(card.get("food_name") or card.get("asked") or "-")
    return t("drafts.card_weight" if card["kind"] == "weight" else "drafts.card_workout")


def _card_error(cards: Sequence[dict], error: str, error_card: int | None) -> str | None:
    """Return a refusal's text naming its card, or None when no one card in range refused it."""
    if not isinstance(error_card, int) or not 0 <= error_card < len(cards):
        return None
    # An undecided card is the only one decision_invalid names: say what is missing on it.
    reason = t("drafts.card_undecided" if error == "drafts.decision_invalid" else error)
    return t(
        "drafts.card_error",
        number=error_card + 1,
        name=_card_name(cards[error_card]),
        error=reason,
    )


def card_form(
    user_id: str,
    cards: Sequence[dict],
    form_key: str,
    error: str | None = None,
    error_card: int | None = None,
    *,
    new: bool = False,
) -> list[dict] | None:
    """Show cards with a decision each, saved in one step; return the decisions once saved."""
    # Shared with the drafts from a photo or a voice note (T11.10, views/media_drafts.py).
    named = None if error is None else _card_error(cards, error, error_card)
    if error is not None:
        st.error(named or t(error), icon=":material/error:")
    names = food_names()
    # The gymer's own entries of the cards' days, read once, for the "already logged" notes.
    logged = _logged_on(user_id, {card["day"] for card in cards if card["kind"] == "food"})
    meal_keys = _meal_keys(form_key, cards)
    _meal_all(form_key, list(meal_keys))
    # Cards just made fade in, once (new: the run their press or decision started; T11.27). The
    # container is always drawn, only its key changes, so the form keeps its place.
    fade = f"{FADE_KEY_PREFIX}{form_key}" if new else f"cards_{form_key}"
    with st.container(key=fade), st.form(form_key):
        choices = []
        for index, card in enumerate(cards):
            key = f"{form_key}_{index}"
            with st.container(border=True, key=f"{CARD_KEY_PREFIX}{key}"):
                if named is not None and index == error_card:
                    st.error(named, icon=":material/error:")  # where the gymer has to look
                if card["kind"] == "food":
                    edited = _food_card(card, key, names, logged, meal_keys[index])
                elif card["kind"] == "weight":
                    edited = _weight_card(card, key)
                else:
                    edited = _workout_card(card, key)
                # No choice is made for the gymer: every card needs its own Approve or Reject.
                action = st.segmented_control(
                    t("drafts.action"),
                    _CHOICES,
                    format_func=label_of("drafts.action"),
                    key=f"{key}_action",
                )
            choices.append((action, card, edited))
        saved = st.form_submit_button(t("drafts.save"), type="primary", icon=":material/save:")
    # A food card the table had no match for: ask the coach to add it (T11.21), outside the form,
    # as a form holds no button but its own submit.
    food_requests.card_buttons(user_id, list(cards), form_key)
    if not saved:
        return None
    # Approve saves what the card shows: changed values go as an edit, which the workflow checks
    # again like every decision.
    return [
        {"action": "edit", "card": edited}
        if action == "approve" and edited != card
        else {"action": action}
        for action, card, edited in choices
    ]


def _cards(user_id: str, thread_id: int, pending: workflow.RunResult) -> None:
    """Show one message's cards with a decision each, saved together in one step."""
    st.info(t("drafts.ai_label", provider=drafting.model_provider()), icon=":material/smart_toy:")
    text = _message_text(user_id, thread_id, pending.message_id)
    st.caption(_progress(pending))
    st.markdown(f"**{t('drafts.your_message', day=pending.message_day)}**")
    if text is not None:
        st.text(text)
    decisions = card_form(
        user_id,
        pending.cards,
        f"drafts_form_{pending.message_id}",
        pending.error,
        pending.error_card,
        new=st.session_state.pop(NEW_CARDS_KEY, False),
    )
    if decisions is not None:
        drafter = _drafter(user_id)
        try:
            # The run resumes with the instruction it started with, so cards already drafted can
            # be saved even if the file is missing now.
            context = _context(drafter.prompt)
        except chat.PromptMissingError as exc:
            st.session_state[FLASH_KEY] = ("error", exc.code, {})
            brand_motion.play(PAGE, "error")
            st.rerun()
        before = brand_motion.week_count(user_id)
        result = drafter.decide(context, decisions)
        # Before _flash, so a failure after the save still wins (error over done).
        if result.last == "saved" and result.step_logged > 0:
            brand_motion.play_if_week_complete(PAGE, user_id, before)
        _flash(result)
        st.rerun()


def standing_consent(user_id: str) -> None:
    """Show consent (a) with its withdraw button where no draft runs, if it is still given."""
    # The consent is the gymer's, not a thread's: it stays given after a relationship ends, so it
    # can be withdrawn in one click with no active thread too (GDPR Art. 7(3)).
    try:
        with accounts.open_store(account.store_path()) as conn:
            current = ai_consents.current(conn, user_id, drafting.PURPOSE)
    except accounts.StoreUnavailable, NotFound:
        return
    if current is None:
        _show_flash()
        return
    st.divider()
    st.markdown(f"**{t('drafts.title')}**")
    _show_flash()
    st.caption(t("drafts.consent_standing"))
    if st.button(t("drafts.consent_withdraw"), key="drafts_withdraw_standing"):
        _drafter(user_id).drop()
        _set_consent(user_id, give=False)


def section(user_id: str, thread: dict) -> None:
    """Show consent (a), the button and the cards on an active thread; drop an ended one's run."""
    if thread["status"] != "active":
        if _drafter(user_id).relationship_id == thread["id"]:
            _drafter(user_id).drop()  # the run's relationship ended: its drafts go at once
        standing_consent(user_id)
        return
    st.divider()
    st.markdown(f"**{t('drafts.title')}**")
    public_demo.replay_note()
    _show_flash()
    brand_motion.show_moment(PAGE, LOGO_KEY)
    if not _consent(user_id):
        _drafter(user_id).drop()  # e.g. withdrawn in another tab: no draft is kept
        return
    drafter = _drafter(user_id)
    if drafter.relationship_id not in (None, thread["id"]):
        drafter.drop()  # a run of an earlier relationship: none of its messages goes further
    pending = drafter.pending()
    if pending is not None:
        _cards(user_id, thread["id"], pending)
        return
    help_text = t(
        "drafts.button_help",
        count=config.DRAFT_MAX_MESSAGES_PER_RUN,
        days=config.DIARY_MAX_DAYS_BACK,
    )
    if st.button(
        t("drafts.button"), key="drafts_start", icon=":material/auto_awesome:", help=help_text
    ):
        _press(user_id, thread["id"])
        st.rerun()
