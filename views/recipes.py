"""The gymer's Recipes page (T11.8): their current coach's recipes, logged in a click and rated.

The gymer reads the recipes of the coach they are connected with now, once they have saved a profile
(whose first Save carries the 18+ check), as the Meal plan page does. Each recipe shows its foods at
the portion the gymer chooses, its totals and the coach's steps (Markdown with images and links as
plain text, `src/recipes.steps_markdown()`), and logs to the day and meal the gymer picks: one diary
entry per food, marked as from the recipe, which the store checks. A gymer who logged a recipe rates
it from 1 to 5 stars and reads back only their own single rating, and then may add a comment for
the coach beside it (T11.25: read by the coach with the gymer's name, shown back as plain text, the
page saying so first); beside each recipe's name every
client sees the average and count the coach sees (T11.29, from the store's figures, from the
minimum number of raters), and the page says who sees what of a rating. A recipe with the coach's
own video link has a button naming its site (T11.11): under `streamlit run serve.py` it goes
through the counting redirect by a relative path, and its help says the coach sees the count;
without the redirect it opens the link directly, uncounted. A link from an answered food request
(T11.21) opens the page on that one recipe by a query parameter, which only picks among the
recipes the store returned, with a button back to the whole list. From two recipes on, a search
box above the list (T11.34, `views/recipe_search.py`) shows one picked recipe alone and open.
Every read and write goes through the store with the session's own user ID (`views/account.py`),
and nothing here reaches a model. The display helpers here are shared with the coach's Recipe
library.
"""

import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from typing import NoReturn

import streamlit as st

from src import account as accounts
from src import chat, config, diary, i18n, metrics
from src import recipes as recipe_service
from src.realtime import server as realtime_server
from src.store import ratings, recipe_comments, users
from src.store import recipes as store_recipes
from src.store.access import NotFound
from src.tools.food import source_for
from views import account, brand_motion, header, links, recipe_search, suggestions, tables
from views.text import label_of, lang, n, plain, t

URL_PATH = "recipes"
# The outcome of the gymer's last log or rating, shown once on the next run: ("saved" | "error",
# key, recipe ID or None). A log's outcome names its recipe and shows under that recipe's Log
# button, where the gymer looks (T11.51); the others show under the page's heading.
FLASH_KEY = "recipes_flash"
type Flash = tuple[str, str, int | None]
# The logo's moment on the Recipes page (T11.27).
LOGO_KEY = "recipes_logo"
PAGE = "recipes"
# The IDs of the recipes the gymer rated in this session, whose expanders stay open: a rating can
# change the label, and the browser draws an expander whose label changed afresh from `expanded`,
# so it would close. Kept, not popped, so the label and `expanded` stay the same on later runs.
OPEN_KEY = "recipes_open"
# The IDs of the recipes whose rating was just written, saved or not: on the next run their stars
# show again what the store holds. A write that failed would otherwise leave the pick in the stars,
# and every run would try it again and rerun, without end.
WRITTEN_KEY = "recipes_rating_written"
# The query parameter a link opens one recipe with (T11.21, from an answered food request): the
# recipe's ID only, which picks one of the recipes the store already returned for this gymer, so an
# unknown or foreign ID shows the whole list. Streamlit drops it when the gymer opens another page.
FOCUS_PARAM = "recipe"
# The search box's keys start with this (views/recipe_search.py).
SEARCH_SCOPE = "recipes"


def page_ref() -> st.Page:
    """Return the gymer's Recipes page as st.navigation registers it, for links to it (T11.21)."""
    # A link finds the page by its url_path (Streamlit hashes it), so a new st.Page works.
    return st.Page(page, title=t("page.recipes"), icon=":material/cooking:", url_path=URL_PATH)


def focus_params(recipe_id: int) -> dict[str, str]:
    """Return the query parameters of a link that opens the Recipes page on one recipe."""
    return {FOCUS_PARAM: str(recipe_id)}


def _focused(found: list[dict]) -> list[dict]:
    """Return the one recipe the page's link names, if it is among the gymer's; else nothing."""
    # Compared as text, never converted: any value, however long or odd, just matches no recipe.
    value = st.query_params.get(FOCUS_PARAM, "")
    return [recipe for recipe in found if str(recipe["id"]) == value]


def portions() -> list[float]:
    """Return the portion factors the page offers, from the range in config by its step."""
    return recipe_service.portion_factors()


def portion_format() -> Callable[[float], str]:
    """Return the portion picker's format_func ("1.5×", "1,5×"), in today's language."""
    # The language is bound now: Streamlit (and AppTest) may call format_func outside the run.
    current = lang()
    return lambda factor: f"{i18n.plain(factor, current)}×"


def show_foods(foods: list[dict]) -> None:
    """Show a recipe's foods with their grams and energy, then the total."""
    lines = [
        "- "
        + t(
            "recipes.food_line",
            food=chat.escape_markdown(food["food_name"]),
            grams=suggestions.nutrient(food["grams"]),
            kcal=suggestions.nutrient(food["kcal"]),
        )
        for food in foods
    ]
    st.markdown("\n".join(lines))
    total = recipe_service.totals(foods)
    st.caption(
        t(
            "recipes.total",
            kcal=suggestions.nutrient(total["kcal"]),
            protein=suggestions.nutrient(total["protein_g"]),
            carbs=suggestions.nutrient(total["carbohydrate_g"]),
            fat=suggestions.nutrient(total["fat_g"]),
        )
    )


def show_steps(steps: str) -> None:
    """Show the coach's steps as Markdown that loads no image and links nowhere."""
    st.markdown(recipe_service.steps_markdown(steps))


def video_button(recipe: dict, *, coach: bool) -> None:
    """Show a recipe's video button, naming its site; a gymer's counts only through the redirect."""
    link = recipe.get("video_url")
    site = None if link is None else recipe_service.video_site(link)
    if site is None:
        return
    if coach:
        # The coach's own button opens the video directly, so a preview never raises the count.
        url, help_text = link, t("recipes.video_help_coach", site=site)
    elif realtime_server.mounted():
        # A path on the page's own origin (serve.py mounts the redirect there): `same-origin`.
        url = recipe_service.video_redirect_path(recipe["id"])
        help_text = t("recipes.video_help_counted", site=site)
    else:
        # streamlit run app.py serves no redirect: the stored link itself, not counted.
        url, help_text = link, t("recipes.video_help", site=site)
    st.link_button(
        t("recipes.video", site=site), url, help=help_text, icon=":material/open_in_new:"
    )
    if not coach and realtime_server.mounted():
        # Shown, not only in the help: a touch screen opens the link without showing the help.
        st.caption(t("recipes.video_counted_note"))


def title(recipe: dict) -> str:
    """Return a recipe's name, escaped, for an expander's label."""
    return chat.escape_markdown(recipe["name"])


def label(recipe: dict, summary: tuple[float, int] | None) -> str:
    """Return a recipe's expander label: its escaped name, then its stars, figure and count."""
    # The stars and numbers come only from the store's figures, never from text a person typed;
    # below the minimum (no summary) the label is the name alone.
    if summary is None:
        return title(recipe)
    average, count = summary
    shown = recipe_service.shown_average(average)
    return t(
        "recipes.stars_label",
        name=title(recipe),
        stars=recipe_service.star_text(shown),
        average=plain(shown),
        count=n(count),
    )


def _flash(outcome: str, key: str, recipe_id: int | None) -> NoReturn:
    """Keep the outcome of the gymer's action for the next run, and rerun (never returns)."""
    st.session_state[FLASH_KEY] = (outcome, key, recipe_id)
    st.rerun()


def _show_flash(flash: Flash | None) -> None:
    """Show the outcome of the gymer's last action, if there is one."""
    if flash is None:
        return
    outcome, key, _ = flash
    if outcome == "saved":
        st.success(t(key), icon=":material/check:")
    else:
        st.error(t(key), icon=":material/error:")


def _write(
    user: dict,
    action: Callable[[sqlite3.Connection, str], object],
    done: str,
    *,
    plays: bool = False,
    recipe_id: int | None = None,
) -> NoReturn:
    """Run one write for the gymer; keep its outcome, or why it failed, for the next run."""
    # plays: a recipe logged, whose store failure wobbles the logo and whose save may bring the
    # week to 7 of 7 days (T11.27); a rating or a comment plays nothing. recipe_id: the logged
    # recipe, under whose Log button the outcome shows.
    before = brand_motion.week_count(user["id"]) if plays else None
    try:
        with accounts.open_store(account.store_path()) as conn:
            action(conn, user["id"])
    except diary.DiaryError as error:
        _flash("error", error.code, recipe_id)  # a refused entry: no moment
    except accounts.StoreUnavailable:
        if plays:
            brand_motion.play(PAGE, "error")
        _flash("error", "account.store_unavailable", recipe_id)
    except NotFound:
        _flash("error", "account.gone", recipe_id)
    if plays:
        brand_motion.play_if_week_complete(PAGE, user["id"], before)
    _flash("saved", done, recipe_id)


def _read_own(user_id: str) -> tuple[list[dict], str | None, bool, dict, dict] | None:
    """Return the recipes, coach's name, if there is a coach, own ratings, comments, averages."""
    with accounts.open_store(account.store_path()) as conn:
        if not accounts.has_profile_entries(conn, user_id):
            return None  # the recipes show only after the 18+ check on My profile
        found = store_recipes.list_recipes(conn, user_id)
        has_coach = any(
            row["status"] == "active" for row in users.list_relationships(conn, user_id)
        )
        name = None if not found else users.display_name_of(conn, user_id, found[0]["coach_id"])
        rated = {
            recipe["id"]: (
                ratings.can_rate(conn, user_id, recipe["id"]),
                ratings.own_rating(conn, user_id, recipe["id"]),
                recipe_comments.own_comment(conn, user_id, recipe["id"]),
            )
            for recipe in found
        }
        # The average and count the coach sees, for every current client (T11.29).
        summaries = ratings.client_rating_summaries(conn, user_id)
    return found, name, has_coach, rated, summaries


def _log_form(user: dict, recipe: dict, day: date, meal: str | None, flash: Flash | None) -> None:
    """Show the portion picker, the foods at that portion, the Log button and the log's outcome."""
    factor = st.select_slider(
        t("recipes.portion"),
        portions(),
        value=1.0,
        format_func=portion_format(),
        help=t("recipes.portion_help"),
        key=f"recipe_portion_{recipe['id']}",
    )
    show_foods(recipe_service.scaled(recipe["ingredients"], factor))
    if st.button(
        t("recipes.log"),
        type="primary",
        icon=":material/add:",
        key=f"recipe_log_{recipe['id']}",
        disabled=meal is None,
    ):
        # Kept open, so the outcome under the button is in view on the next run.
        st.session_state[OPEN_KEY] = st.session_state.get(OPEN_KEY, frozenset()) | {recipe["id"]}
        _write(
            user,
            lambda conn, user_id: recipe_service.log_recipe(
                conn, user_id, recipe["id"], factor=factor, meal=meal, day=day
            ),
            "recipes.logged",
            plays=True,
            recipe_id=recipe["id"],
        )
    if meal is None:
        # Why the button is greyed out: the meal is picked once, above the recipes (T11.55).
        st.caption(t("recipes.pick_meal"))
    _show_flash(flash)


def comment_box(recipe_id: int, own: str | None, *, key: str) -> tuple[str, str | None] | None:
    """Show the gymer's comment box; return ("save", text), ("delete", None) or None."""
    # The gymer's own words, shown back with st.text, never read as Markdown (T11.25). The note
    # says who reads it before anything is saved. The caller writes, as each page has its own flash.
    st.markdown(f"**{t('recipes.comment')}**")
    if own is not None:
        st.caption(t("recipes.comment_yours"))
        st.text(own)
    st.caption(f":material/visibility: {t('recipes.comment_note')}")
    # Every recipe has a box on one run, so each key holds the recipe.
    with st.form(f"{key}_form_{recipe_id}", clear_on_submit=True, border=False):
        text = st.text_area(
            t("recipes.comment_label"),
            max_chars=config.RATING_COMMENT_MAX_CHARS,
            key=f"{key}_text_{recipe_id}",
        )
        label = t("recipes.comment_save") if own is None else t("recipes.comment_replace")
        if st.form_submit_button(label, icon=":material/save:"):
            return ("save", text)
    if own is not None and st.button(
        t("recipes.comment_delete"), icon=":material/delete:", key=f"{key}_delete_{recipe_id}"
    ):
        return ("delete", None)
    return None


def _comment(user: dict, recipe: dict, own: str | None) -> None:
    """Show the comment box under the gymer's stars and save or delete what they chose."""
    chosen = comment_box(recipe["id"], own, key="recipe_comment")
    if chosen is None:
        return
    st.session_state[OPEN_KEY] = st.session_state.get(OPEN_KEY, frozenset()) | {recipe["id"]}
    action, text = chosen
    if action == "save":
        _write(
            user,
            lambda conn, user_id: recipe_service.save_comment(conn, user_id, recipe["id"], text),
            "recipes.comment_saved",
        )
    elif action == "delete":
        _delete_comment(user, recipe)


def _delete_comment(user: dict, recipe: dict) -> None:
    """Delete the gymer's comments on a recipe and keep its card open."""
    st.session_state[OPEN_KEY] = st.session_state.get(OPEN_KEY, frozenset()) | {recipe["id"]}
    _write(
        user,
        lambda conn, user_id: recipe_service.delete_comment(conn, user_id, recipe["id"]),
        "recipes.comment_deleted",
    )


def _kept_comment(user: dict, recipe: dict, comment: str) -> None:
    """Show a comment the gymer may no longer replace, as the dish left their diary, to delete."""
    # The coach still reads it while the gymer shares nutrition, so the gymer always sees it and
    # can take it back, whether or not they may rate the recipe now.
    st.markdown(f"**{t('recipes.comment')}**")
    st.caption(t("recipes.comment_kept"))
    st.text(comment)
    if st.button(
        t("recipes.comment_delete"),
        icon=":material/delete:",
        key=f"recipe_comment_kept_{recipe['id']}",
    ):
        _delete_comment(user, recipe)


def _rating(user: dict, recipe: dict, may_rate: bool, own: int | None, comment: str | None) -> None:
    """Show the gymer's rating of a recipe they logged, who sees it, and their comment."""
    if not may_rate:
        st.caption(t("recipes.rate_after_log"))
        if comment is not None:
            _kept_comment(user, recipe, comment)
        return
    st.markdown(f"**{t('recipes.rate')}**")
    key = f"recipe_rating_{recipe['id']}"
    written = st.session_state.get(WRITTEN_KEY, frozenset())
    if key not in st.session_state or recipe["id"] in written:
        # Set through the key, not as st.feedback's default: Streamlit logs a warning when a widget
        # has a default and its key is also set here.
        st.session_state[key] = None if own is None else own - 1
        st.session_state[WRITTEN_KEY] = written - {recipe["id"]}
    picked = st.feedback("stars", key=key)
    st.caption(t("recipes.rating_counts_note"))
    if picked is not None and picked + 1 != own:
        stars = picked + 1
        st.session_state[OPEN_KEY] = st.session_state.get(OPEN_KEY, frozenset()) | {recipe["id"]}
        st.session_state[WRITTEN_KEY] = st.session_state.get(WRITTEN_KEY, frozenset()) | {
            recipe["id"]
        }
        _write(
            user,
            lambda conn, user_id: recipe_service.rate_recipe(conn, user_id, recipe["id"], stars),
            "recipes.rated",
        )
    if own is not None:
        # A comment needs a rating of the same recipe first.
        _comment(user, recipe, comment)


def page() -> None:
    """Show the gymer's Recipes page: their current coach's recipes, to log and rate."""
    with header.main_column():
        header.show()
        account.store_notice()
        user = account.current_user()
        if user is None or user["role"] != "gymer":
            return  # not registered for them (views/navigation.py); never reached
        st.subheader(t("page.recipes"))
        # Both slots are drawn on every run, filled or not: an element that appeared above the
        # recipes would move them, and the browser would draw them again closed (T11.51).
        top = st.container()
        with st.container():
            brand_motion.show_moment(PAGE, LOGO_KEY)
        flash = st.session_state.pop(FLASH_KEY, None)
        if flash is not None and flash[2] is None:
            with top:
                _show_flash(flash)  # a rating's or a comment's outcome
            flash = None
        if not _recipes(user, flash):
            with top:
                _show_flash(flash)  # a log's outcome whose recipe is not shown


def _recipes(user: dict, flash: Flash | None) -> bool:
    """Show the coach's recipes; return whether a log's outcome showed under its recipe."""
    try:
        found = _read_own(user["id"])
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return False
    except NotFound, accounts.AccountError:
        return False  # the account was deleted in another tab: the next run shows the welcome page
    if found is None:
        st.info(t("recipes.profile_first"), icon=":material/person:")
        links.link(links.PROFILE)
        return False
    recipes, coach_name, has_coach, rated, summaries = found
    if not has_coach:
        st.caption(t("recipes.no_coach"))
        links.link(links.SHARING)
        return False
    if not recipes:
        st.caption(t("recipes.none_gymer"))
        return False
    # A display name is checked when it is chosen; escaped all the same (the other side's).
    st.markdown(t("recipes.gymer_intro", coach=chat.escape_markdown(coach_name)))
    st.info(t("recipes.gymer_not_checked"), icon=":material/info:")
    st.caption(f":material/star: {t('recipes.stars_note')}")
    today = metrics.berlin_day()
    day_column, meal_column = st.columns([1, 2], vertical_alignment="bottom")
    day = day_column.date_input(
        t("recipes.day"),
        value=today,
        min_value=today - timedelta(days=config.DIARY_MAX_DAYS_BACK),
        max_value=today,
        format="YYYY-MM-DD",
        key="recipes_day",
    )
    meal = meal_column.segmented_control(
        t("recipes.meal"),
        tables.MEALS,
        format_func=label_of("my_data.meal"),
        key="recipes_meal",
        width="stretch",
    )
    link = _focused(recipes)
    link_id = link[0]["id"] if link else None
    picked = recipe_search.picker(recipes, scope=SEARCH_SCOPE, link_id=link_id, param=FOCUS_PARAM)
    if link_id is not None and picked == link_id:
        st.button(
            t("recipes.show_all"),
            icon=":material/list:",
            key="recipes_show_all",
            on_click=recipe_search.show_all,
            args=(SEARCH_SCOPE, FOCUS_PARAM),
        )
    # A recipe a link opened or the box picked stays open while it is the only one shown; a
    # single recipe has no box, so a link still opens it.
    alone = picked is not None or (len(recipes) < 2 and link_id is not None)
    shown = recipes if picked is None else [r for r in recipes if r["id"] == picked]
    placed = flash is not None and flash[2] in {recipe["id"] for recipe in shown}
    kept_open = st.session_state.get(OPEN_KEY, frozenset())
    for recipe in shown:
        with st.expander(
            label(recipe, summaries.get(recipe["id"])),
            expanded=alone or recipe["id"] in kept_open,
            icon=":material/menu_book:",
        ):
            own = flash if placed and flash[2] == recipe["id"] else None
            _log_form(user, recipe, day, meal, own)
            show_steps(recipe["steps"])
            video_button(recipe, coach=False)
            _rating(user, recipe, *rated[recipe["id"]])
    source = source_for(item["fdc_id"] for recipe in shown for item in recipe["ingredients"])
    st.caption(f"{t('recipes.usda_note')} {t('usda.source_line', source=source)}")
    return placed
