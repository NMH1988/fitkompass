"""Dish suggestions for a meal of the coach's plan, on the gymer's Meal plan page (T11.9).

Consent (d) is given or withdrawn here in one click, with its text (`src/dishes.py`); a consent to
an older text counts as none and asks again. Where no dish can be asked for (no profile, coach or
plan), an open consent still gets its withdraw button (`standing_consent()`). The gymer picks a
meal slot of the plan and presses the button: `src/agent/dishes.py` offers the coach's recipes
scaled in code and, only with consent (d) and within the day's limit, dishes an AI model names,
each checked in code. The page pauses twice: the gymer picks a dish, then approves logging it on
a day. A dish the AI named is labelled as such (a coach's recipe is not), lists its basics as not
counted, and shows a YouTube search button whose link is built in code from the dish's name only.
After the stars for a coach's recipe logged here, the gymer may add a comment for the coach or
leave it out (T11.25, the Recipes page's box and note). The run's tokens and cost show as in the
chat. The run lives in this session only (`Suggester`),
keyed by the acting user.
"""

from datetime import date, timedelta

import streamlit as st

from src import account as accounts
from src import chat, config, diary, dishes, guard, i18n, metrics, usage
from src import recipes as recipe_service
from src.agent import dishes as workflow
from src.agent import graph
from src.store import ai_consents, dish_counts, recipe_comments
from src.store import meal_plans as store_plans
from src.store.access import NotFound
from src.tools.food import source_for
from views import account, public_demo, resources, suggestions, usage_view
from views import recipes as recipes_view
from views.text import label_of, lang, plain, t

FLASH_KEY = "dishes_flash"
USAGE_KEY = "dishes_usage"
# The coach's recipe the gymer just logged from a suggestion, to rate (T11.8's rating).
RATE_KEY = "dishes_rate"
# The coach's recipe the gymer just rated here, to add a comment to or leave without one (T11.25).
COMMENT_KEY = "dishes_comment"


def _suggester(user_id: str) -> workflow.Suggester:
    """Return the session's dish runs of this user (demo mode can switch users)."""
    key = f"dishes_suggester_{user_id}"
    if key not in st.session_state:
        st.session_state[key] = workflow.Suggester()
    return st.session_state[key]


def _context() -> workflow.DishContext:
    """Return a run's context: the store file, the cached model, the instruction and limiter."""
    try:
        prompt = graph.load_prompt(
            config.DISH_PROMPT_PATH, config.DISH_PROMPT_MISSING_MESSAGE, "prompt.dishes_missing"
        )
    except chat.PromptMissingError:
        prompt = None  # the coach's recipes are still offered; the page says why no AI dish
    return workflow.DishContext(
        store_path=account.store_path(),
        prompt=prompt,
        chat_model=resources.dish_model,
        limiter=guard.session_limiter(st.session_state),
    )


def _set_consent(user_id: str, *, give: bool) -> None:
    """Give or withdraw consent (d); a withdrawal drops the run at once."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            if give:
                ai_consents.give(conn, user_id, dishes.PURPOSE, dishes.consent_version())
            else:
                ai_consents.withdraw(conn, user_id, dishes.PURPOSE)
    except accounts.StoreUnavailable, NotFound:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    if not give:
        _suggester(user_id).drop()
        st.session_state[FLASH_KEY] = [("info", "dishes.consent_withdrawn", {})]
    st.rerun()


def _consent(user_id: str) -> None:
    """Show consent (d) with its one-click button to give or withdraw it."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            current = ai_consents.current(conn, user_id, dishes.PURPOSE)
    except accounts.StoreUnavailable, NotFound:
        return
    given = current is not None and current["text_version"] == dishes.consent_version()
    with st.expander(t("dishes.consent_title"), icon=":material/shield_person:"):
        st.caption(dishes.consent_text(lang()))
        if given:
            st.caption(f":material/check_circle: {t('dishes.consent_given')}")
        if current is not None and not given:
            st.warning(t("dishes.consent_changed"), icon=":material/update:")
        if not given and st.button(t("dishes.consent_give"), key="dishes_give", type="primary"):
            _set_consent(user_id, give=True)
        # A consent to an older text still open is withdrawn here too, not only renewed.
        if current is not None and st.button(t("dishes.consent_withdraw"), key="dishes_withdraw"):
            _set_consent(user_id, give=False)


def standing_consent(user_id: str) -> None:
    """Offer consent (d)'s withdrawal where no dish can be asked for, while (d) is open."""
    # The consent is the gymer's: it can be withdrawn in one click wherever Meal plan shows (GDPR
    # Art. 7(3)), also when the profile, the coach or the plan it needs is gone since; an open
    # consent would count again once a coach saves a plan.
    _show_flash()
    try:
        with accounts.open_store(account.store_path()) as conn:
            current = ai_consents.current(conn, user_id, dishes.PURPOSE)
    except accounts.StoreUnavailable, NotFound:
        return
    if current is None:
        return
    st.divider()
    st.markdown(f"**{t('dishes.title')}**")
    if st.button(t("dishes.consent_withdraw"), key="dishes_withdraw_standing"):
        _set_consent(user_id, give=False)


def _limit_line(user_id: str) -> None:
    """Show how many AI suggestions are left today and what counts as one."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            used = dish_counts.used_on(conn, user_id, metrics.berlin_day())
    except accounts.StoreUnavailable, NotFound:
        return
    left = max(0, config.DISH_DAILY_LIMIT - used)
    st.caption(t("dishes.limit_line", left=left, limit=config.DISH_DAILY_LIMIT))


def _flash(result: workflow.RunResult, suggester: workflow.Suggester) -> None:
    """Keep a run's outcome, notes and cost to show on the next run of the page."""
    found: list[tuple[str, str, dict]] = []
    if result.outcome == "not_found" and not result.note and result.error_code in i18n.TEXT["en"]:
        # An error ended the run (the store or the USDA table could not be used): its own fixed
        # text. Such a run has no note; a note's error code belongs to the suggestion step and is
        # shown with that note, never in place of a later "not found".
        found.append(("error", result.error_code, {}))
    elif result.outcome == "logged":
        found.append(("success", "dishes.logged", {"count": result.logged}))
        if result.logged_recipe is not None:
            st.session_state[RATE_KEY] = result.logged_recipe
    elif result.outcome in ("nothing", "no_plan", "changed", "not_found"):
        found.append(("info", f"dishes.{result.outcome}", {}))
    elif result.outcome == "profile_first":
        found.append(("info", "meal_plan.profile_first", {}))
    if result.outcome == "nothing":
        # Why no AI dish was asked for or shown, as the list would say it.
        found.extend(("caption", key, params) for key, params in _note_lines(result))
    st.session_state[FLASH_KEY] = found
    calls = suggester.recorder.calls
    if calls:
        st.session_state[USAGE_KEY] = usage.price_turn(calls, usage.PRICES.get())


def _show_flash() -> None:
    """Show the last action's outcome once, in the chosen language."""
    for kind, key, params in st.session_state.pop(FLASH_KEY, None) or []:
        getattr(st, kind)(t(key, limit=config.DISH_DAILY_LIMIT, **params))


def _usda_credit(shown: list[dict]) -> None:
    """Credit the USDA data under the dishes, with the data types of their foods (T11.20)."""
    source = source_for(food["fdc_id"] for dish in shown for food in dish["foods"])
    st.caption(f"{t('dishes.usda_note')} {t('usda.source_line', source=source)}")


def _note_lines(result: workflow.RunResult) -> list[tuple[str, dict]]:
    """Return the keys and values of why no AI dish is shown (if so) and how many were dropped."""
    lines: list[tuple[str, dict]] = []
    if result.note:
        window = round(config.RATE_LIMIT_WINDOW_SECONDS)
        lines.append((f"dishes.note.{result.note}", {"window": window}))
    if result.note in ("model_setup", "model_error", "food_table") and (
        result.error_code in i18n.TEXT["en"]
    ):
        lines.append((result.error_code, {}))  # the error's own fixed text (a bad key, ...)
    dropped = result.counts.get("dropped", 0)
    if dropped:
        lines.append(("dishes.dropped", {"count": dropped}))
    return lines


def _notes(result: workflow.RunResult) -> None:
    """Show why no AI dish is shown (if so), how many were dropped, and the run's cost."""
    for key, params in _note_lines(result):
        st.caption(t(key, limit=config.DISH_DAILY_LIMIT, **params))
    usage_view.caption(st.session_state.get(USAGE_KEY))


def _foods(dish: dict) -> None:
    """Show a dish's foods with their grams, its basics and its totals."""
    lines = [
        "- "
        + t(
            "dishes.food_line",
            food=chat.escape_markdown(food["food_name"]),
            grams=plain(round(food["grams"], 1)),
        )
        for food in dish["foods"]
    ]
    st.markdown("\n".join(lines))
    if dish["basics"]:
        basics = ", ".join(t(f"dishes.basic.{basic}") for basic in dish["basics"])
        st.caption(t("dishes.basics_line", basics=basics))
    totals = dish["totals"]
    st.caption(
        t(
            "dishes.totals",
            kcal=suggestions.nutrient(totals["kcal"]),
            protein=suggestions.nutrient(totals["protein_g"]),
            carbs=suggestions.nutrient(totals["carbohydrate_g"]),
            fat=suggestions.nutrient(totals["fat_g"]),
        )
    )


def _dish(dish: dict, plan_items: list[dict], meal: str) -> None:
    """Show one dish: its name, whose it is (the AI's labelled), its foods and the day's total."""
    st.markdown(f"**{chat.escape_markdown(dish['dish_name'])}**")
    if dish["source"] == "recipe":
        st.caption(t("dishes.recipe_label", portion=plain(dish["factor"])))
    else:
        st.info(t("dishes.ai_label", provider=dishes.model_provider()), icon=":material/smart_toy:")
    _foods(dish)
    day = dishes.day_kcal_with(plan_items, meal, dish["totals"]["kcal"])
    st.caption(t("dishes.day_with", kcal=suggestions.nutrient(day)))
    if dish["source"] == "model":
        # Built in code from the dish's name only (D28); the model never writes a URL.
        st.link_button(
            t("dishes.youtube"),
            dishes.youtube_url(dish["dish_name"], lang()),
            help=t("dishes.youtube_help"),
            icon=":material/open_in_new:",
        )


def _pick(user_id: str, pending: workflow.RunResult, plan_items: list[dict]) -> None:
    """Show the dishes with a Pick button each, and a button to close the suggestions."""
    meal = pending.meal
    st.markdown(f"**{label_of('my_data.meal')(meal)}**")
    for index, dish in enumerate(pending.dishes):
        with st.container(border=True):
            _dish(dish, plan_items, meal)
            if st.button(t("dishes.pick"), key=f"dishes_pick_{index}", type="primary"):
                suggester = _suggester(user_id)
                _flash(suggester.choose(_context(), index), suggester)
                st.rerun()
    _usda_credit(pending.dishes)
    _notes(pending)
    if st.button(t("dishes.stop"), key="dishes_stop"):
        suggester = _suggester(user_id)
        _flash(suggester.choose(_context(), None), suggester)
        st.rerun()


def _confirm(user_id: str, pending: workflow.RunResult, plan_items: list[dict]) -> None:
    """Show the picked dish with the day to log it on, and the buttons to log it or go back."""
    st.markdown(f"**{t('dishes.confirm_title')}**")
    with st.container(border=True):
        _dish(pending.picked, plan_items, pending.meal)
    _usda_credit([pending.picked])
    if pending.error is not None:
        st.error(t(pending.error), icon=":material/error:")
    today = metrics.berlin_day()
    day: date = st.date_input(
        t("dishes.day"),
        value=today,
        min_value=today - timedelta(days=config.DIARY_MAX_DAYS_BACK),
        max_value=today,
        format="YYYY-MM-DD",
        key="dishes_day",
    )
    # One row with the log button at the left edge and going back at the right edge.
    with st.container(horizontal=True, horizontal_alignment="distribute"):
        approved = st.button(
            t("dishes.approve"), key="dishes_approve", type="primary", icon=":material/add:"
        )
        went_back = st.button(t("dishes.back"), key="dishes_back")
    suggester = _suggester(user_id)
    if approved:
        _flash(suggester.decide(_context(), approve=True, day=day), suggester)
        st.rerun()
    if went_back:
        _flash(suggester.decide(_context(), approve=False), suggester)
        st.rerun()


def _rating(user_id: str) -> None:
    """Offer the star rating of the coach's recipe the gymer just logged (T11.8)."""
    recipe_id = st.session_state.get(RATE_KEY)
    if recipe_id is None:
        return
    st.markdown(f"**{t('dishes.rate')}**")
    picked = st.feedback("stars", key=f"dishes_rating_{recipe_id}")
    st.caption(t("recipes.rating_counts_note"))
    if picked is None:
        return
    try:
        with accounts.open_store(account.store_path()) as conn:
            recipe_service.rate_recipe(conn, user_id, recipe_id, picked + 1)
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except diary.DiaryError as exc:
        st.error(t(exc.code), icon=":material/error:")
        return
    st.session_state.pop(RATE_KEY, None)
    st.session_state[COMMENT_KEY] = recipe_id
    st.session_state[FLASH_KEY] = [("success", "recipes.rated", {})]
    st.rerun()


def _comment(user_id: str) -> None:
    """Offer a comment beside the stars the gymer just gave here, or none (T11.25)."""
    recipe_id = st.session_state.get(COMMENT_KEY)
    if recipe_id is None:
        return
    try:
        with accounts.open_store(account.store_path()) as conn:
            # Shown back, so a save here says it replaces the words written on the Recipes page.
            own = recipe_comments.own_comment(conn, user_id, recipe_id)
    except accounts.StoreUnavailable, NotFound:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    chosen = recipes_view.comment_box(recipe_id, own, key="dishes_comment")
    if st.button(t("dishes.comment_skip"), key=f"dishes_comment_skip_{recipe_id}"):
        st.session_state.pop(COMMENT_KEY, None)
        st.rerun()
    if chosen is None:
        return
    action, text = chosen
    try:
        with accounts.open_store(account.store_path()) as conn:
            if action == "save":
                recipe_service.save_comment(conn, user_id, recipe_id, text)
            else:
                recipe_service.delete_comment(conn, user_id, recipe_id)
    except accounts.StoreUnavailable, NotFound:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except diary.DiaryError as exc:
        st.error(t(exc.code), icon=":material/error:")
        return
    st.session_state.pop(COMMENT_KEY, None)
    done = "recipes.comment_saved" if action == "save" else "recipes.comment_deleted"
    st.session_state[FLASH_KEY] = [("success", done, {})]
    st.rerun()


def _start(user_id: str, meals: list[str]) -> None:
    """Show the meal picker and the button that starts a run for that meal."""
    meal = st.segmented_control(
        t("dishes.meal"), meals, format_func=label_of("my_data.meal"), key="dishes_meal"
    )
    help_text = t("dishes.button_help", count=config.DISH_MAX_SUGGESTIONS)
    if st.button(
        t("dishes.button"),
        key="dishes_start",
        icon=":material/restaurant:",
        help=help_text,
        disabled=meal is None,
    ):
        suggester = _suggester(user_id)
        st.session_state.pop(USAGE_KEY, None)
        st.session_state.pop(RATE_KEY, None)
        st.session_state.pop(COMMENT_KEY, None)
        with st.spinner(t("dishes.button")):
            result = suggester.start(_context(), user_id, meal, lang())
        _flash(result, suggester)
        st.rerun()


def section(user_id: str, plan_items: list[dict]) -> None:
    """Show consent (d), the day's AI suggestions left, and the dishes for a meal of the plan."""
    st.divider()
    st.markdown(f"**{t('dishes.title')}**")
    st.caption(t("dishes.intro"))
    public_demo.replay_note()
    _show_flash()
    _rating(user_id)
    _comment(user_id)
    _consent(user_id)
    _limit_line(user_id)
    suggester = _suggester(user_id)
    pending = suggester.pending()
    if pending is not None and pending.waiting == "pick":
        _pick(user_id, pending, plan_items)
    elif pending is not None:
        _confirm(user_id, pending, plan_items)
    else:
        # The cost of the run that just ended (nothing waits), as the chat shows a turn's.
        usage_view.caption(st.session_state.get(USAGE_KEY))
        meals = [m for m in store_plans.MEALS if any(i["meal"] == m for i in plan_items)]
        _start(user_id, meals)
