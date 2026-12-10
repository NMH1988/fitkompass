"""The coach's Recipe library (T11.8): their own recipes, written, edited, deleted and rated.

A coach writes a recipe in a draft: a name, the steps in their own words (Markdown, shown with
images and links as plain text) and rows of a USDA food with grams, added and taken out before
saving; Save looks every food up again in the USDA table, so the stored nutrients never come from
the session. An edit saves a new version that keeps the recipe's ratings and comments; Delete asks
first, and removes the recipe with its ratings and comments while the meals clients logged from it
stay. Each recipe shows its average and count, as stars beside its name and in a line inside it,
only once enough clients who share nutrition have rated it (`config.RATING_MIN_RATERS`), never
beside a client's name; the coach's current clients see the same figures beside the name on their
Recipes page (T11.29). A recipe may hold a link to the coach's own video (YouTube or Vimeo, https,
checked when the coach leaves the field and again when it is saved; T11.11); the form marks its
required fields and says what is still missing before Save; the coach sees how many times
clients' video buttons were clicked, and their own button opens the video directly, uncounted.
With "Show clients' comments" on (T11.25), each recipe shows the newest comment of each client
connected now who shares nutrition, with the client's name (so the coach sees that this client
rated it, as a comment needs a rating), as plain text, newest first and with no date, marked when
written about an earlier version; each run with the toggle on reads every such client through the
audited read, one audit row per client, and with it off no comment is read. Every read and write
goes through the store with the session's own user ID (`views/account.py`), and nothing here
reaches a model. From two recipes on, a search box above the list (T11.34,
`views/recipe_search.py`) shows one picked recipe alone and open.
"""

from typing import NoReturn

import streamlit as st

from src import account as accounts
from src import chat, config, diary
from src import recipes as recipe_service
from src.realtime import server as realtime_server
from src.store import ratings, recipe_comments, users, video_clicks
from src.store import recipes as store_recipes
from src.store.access import NotFound
from src.store.values import StoreValueError
from src.tools.food import food_names, source_for
from views import account, header, recipe_search, recipes, tables
from views.text import n, plain, t

URL_PATH = "recipe-library"
# The coach's draft: {"id": the recipe's ID or None for a new one, "rows": [...]}, each row a USDA
# food, its grams and the nutrients of its grams for the draft's totals. The name and steps live in
# their widgets' keys. Kept in a plain session key (no widget key holds an ID).
DRAFT_KEY = "recipe_draft"
NAME_KEY = "recipe_name"
STEPS_KEY = "recipe_steps"
VIDEO_KEY = "recipe_video"
# The recipe whose Edit the coach pressed, opened in the draft on the next run before its fields are
# drawn (a widget's value cannot be set once it is drawn in a run).
EDIT_KEY = "recipe_edit"
# Set when the draft was closed (saved, cancelled or deleted): the next run empties the name, steps
# and video fields before they are drawn. Removing their keys is not enough, as the browser keeps
# a field's last value and sends it back, so a second Save would store the recipe again (T11.54).
CLEARED_KEY = "recipe_cleared"
# The recipe whose Delete the coach pressed, waiting for the confirmation.
DELETE_KEY = "recipe_delete"
# The outcome of the coach's last change, shown once on the next run: ("saved" | "error", key).
FLASH_KEY = "recipe_library_flash"
# The coach's toggle that shows the clients' comments (T11.25): each run with it on reads every
# client who shares nutrition, one audited read each; off, no comment is read.
COMMENTS_KEY = "recipe_library_comments"
# The search box's keys start with this (views/recipe_search.py).
SEARCH_SCOPE = "recipe_library"
ADD_FORM_KEY = "recipe_add"
REMOVE_PICK_KEY = "recipe_remove_pick"
_ROW_KEYS = ("fdc_id", "food_name", "grams", *recipe_service.NUTRIENTS)


def _flash(outcome: str, key: str) -> NoReturn:
    """Keep the outcome of the coach's change for the next run, and rerun (never returns)."""
    st.session_state[FLASH_KEY] = (outcome, key)
    st.rerun()


def _show_flash() -> None:
    """Show the outcome of the coach's last change once."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is None:
        return
    outcome, key = flash
    if outcome == "saved":
        st.success(t(key), icon=":material/check:")
    else:
        st.error(t(key), icon=":material/error:")


def _draft() -> dict:
    """Return the coach's draft, a new recipe's when none is open."""
    draft = st.session_state.get(DRAFT_KEY)
    if draft is None:
        draft = {"id": None, "rows": []}
        st.session_state[DRAFT_KEY] = draft
    return draft


def _open_edit(recipe: dict) -> None:
    """Open the draft from a saved recipe's newest version, before its fields are drawn."""
    st.session_state[DRAFT_KEY] = {
        "id": recipe["id"],
        "rows": [{key: food[key] for key in _ROW_KEYS} for food in recipe["ingredients"]],
    }
    st.session_state[NAME_KEY] = recipe["name"]
    st.session_state[STEPS_KEY] = recipe["steps"]
    st.session_state[VIDEO_KEY] = recipe["video_url"] or ""
    # A pick of the last draft's foods could point past the end of this one's list.
    st.session_state.pop(REMOVE_PICK_KEY, None)


def _clear_draft() -> None:
    """Close the draft; its fields are emptied before they are next drawn."""
    for key in (DRAFT_KEY, REMOVE_PICK_KEY):
        st.session_state.pop(key, None)
    st.session_state[CLEARED_KEY] = True


def _empty_fields_if_cleared() -> None:
    """Empty the name, steps and video fields of a closed draft; call before they are drawn."""
    if st.session_state.pop(CLEARED_KEY, False):
        # A value set before the field is drawn is sent to the browser, which then shows it.
        for key in (NAME_KEY, STEPS_KEY, VIDEO_KEY):
            st.session_state[key] = ""


def _add(rows: list[dict], name: object, grams: object) -> NoReturn:
    """Add a food to the draft after checking it; keep why it was refused otherwise."""
    if len(rows) >= config.MAX_RECIPE_INGREDIENTS:
        _flash("error", "recipes.full")
    try:
        item = recipe_service.ingredient(name, grams)
    except diary.DiaryError as error:
        _flash("error", error.code)  # reruns: item is never read unset
    if any(row["fdc_id"] == item.fdc_id for row in rows):
        _flash("error", "recipes.twice")
    rows.append({key: getattr(item, key) for key in _ROW_KEYS})
    st.rerun()


def _save(user: dict, draft: dict, name: object, steps: object, video: object) -> NoReturn:
    """Save the draft as a new recipe or a new version of the one being edited."""
    try:
        with accounts.open_store(account.store_path()) as conn:
            recipe_service.save_recipe(
                conn,
                user["id"],
                draft["id"],
                name=name,
                steps=steps,
                rows=[(row["food_name"], row["grams"]) for row in draft["rows"]],
                video_url=video,
            )
    except accounts.StoreUnavailable:
        _flash("error", "account.store_unavailable")
    except NotFound:
        # Deleted in another tab, or not this coach's: one message for every case.
        _flash("error", "recipes.refused")
    except diary.DiaryError as error:
        _flash("error", error.code)
    except StoreValueError:
        _flash("error", "recipes.invalid")
    _clear_draft()
    _flash("saved", "recipes.saved")


def _delete(user: dict, recipe_id: int) -> NoReturn:
    """Delete one of the coach's recipes after the confirmation."""
    st.session_state.pop(DELETE_KEY, None)
    try:
        with accounts.open_store(account.store_path()) as conn:
            store_recipes.delete_recipe(conn, user["id"], recipe_id)
    except accounts.StoreUnavailable:
        _flash("error", "account.store_unavailable")
    except NotFound:
        _flash("error", "recipes.refused")
    if (st.session_state.get(DRAFT_KEY) or {}).get("id") == recipe_id:
        _clear_draft()
    _flash("saved", "recipes.deleted")


def _add_form(rows: list[dict]) -> None:
    """Show the form that adds one food and its grams to the draft."""
    try:
        names = food_names()
    except Exception:
        # A missing or broken table: the fixed message, never the exception's text.
        st.error(t("diary.food_table"), icon=":material/error:")
        names = ()
    with st.form(ADD_FORM_KEY, clear_on_submit=True, border=True):
        food_column, grams_column = st.columns([3, 1], vertical_alignment="bottom")
        food = food_column.selectbox(
            t("today.food"),
            names,
            index=None,
            placeholder=t("today.food_placeholder"),
            key="recipe_food",
            filter_mode=config.FOOD_PICKER_FILTER_MODE,
        )
        grams = grams_column.number_input(
            t("today.grams"),
            min_value=config.FOOD_MIN_GRAMS,
            max_value=float(config.FOOD_MAX_GRAMS),
            value=config.DIARY_DEFAULT_GRAMS,
            step=config.DIARY_STEP_GRAMS,
            format="%.1f",
            key="recipe_grams",
        )
        st.caption(t("diary.grams_hint"))  # the browser says it only on hover (T11.54)
        added = st.form_submit_button(
            t("recipes.add_food"), icon=":material/add:", disabled=not names
        )
    if added:
        _add(rows, food, grams)


def _remove_row(rows: list[dict]) -> None:
    """Show the picker and button that take one food out of the draft."""
    remove_column, button_column = st.columns([3, 2], vertical_alignment="bottom")
    # Plain text (a selectbox renders no Markdown), so the name is not escaped here.
    labels = [f"{row['food_name']}, {plain(row['grams'])} g" for row in rows]
    picked = remove_column.selectbox(
        t("recipes.remove_pick"),
        range(len(rows)),
        format_func=labels.__getitem__,
        index=None,
        key=REMOVE_PICK_KEY,
    )
    if button_column.button(
        t("recipes.remove_food"), icon=":material/remove:", key="recipe_remove_food"
    ) and (picked is not None):
        rows.pop(picked)
        st.session_state.pop(REMOVE_PICK_KEY, None)
        st.rerun()


def _editor(user: dict, recipes_by_id: dict[int, dict]) -> None:
    """Show the draft: its name, steps and foods, and the buttons that save or cancel it."""
    # First: an Edit waiting in the same run (a closed draft whose run never reached the editor,
    # e.g. the store unavailable) then fills the fields again rather than being emptied.
    _empty_fields_if_cleared()
    pending = st.session_state.pop(EDIT_KEY, None)
    if pending in recipes_by_id:
        _open_edit(recipes_by_id[pending])
    draft = _draft()
    editing = recipes_by_id.get(draft["id"]) if draft["id"] is not None else None
    if draft["id"] is not None and editing is None:
        _clear_draft()  # deleted in another tab: start a new recipe instead
        _empty_fields_if_cleared()
        draft = _draft()
    heading = (
        t("recipes.new") if editing is None else t("recipes.editing", name=recipes.title(editing))
    )
    # Open while the coach is editing or has started a draft: an Add or a refusal reruns the
    # page, and a closed form would hide what they were filling in.
    started = draft["rows"] or any(
        str(st.session_state.get(key) or "").strip() for key in (NAME_KEY, STEPS_KEY, VIDEO_KEY)
    )
    with st.expander(
        heading, icon=":material/edit_note:", expanded=editing is not None or bool(started)
    ):
        st.caption(t("recipes.required_note"))
        name = st.text_input(
            t("recipes.name_required"), max_chars=config.RECIPE_NAME_MAX_CHARS, key=NAME_KEY
        )
        steps = st.text_area(
            t("recipes.steps_required"),
            max_chars=config.RECIPE_STEPS_MAX_CHARS,
            help=t("recipes.steps_help"),
            key=STEPS_KEY,
        )
        video = st.text_input(
            t("recipes.video_link"),
            max_chars=config.VIDEO_LINK_MAX_CHARS,
            help=t("recipes.video_link_help"),
            placeholder="https://",
            key=VIDEO_KEY,
        )
        rows = draft["rows"]
        # Worked out on every run, so leaving a field (Streamlit reruns the page then) shows what
        # is missing and a bad link at once, not only on Save.
        missing = recipe_service.missing_for_save(name, steps, rows, video)
        if "recipes.need_video" in missing:
            st.error(t("recipes.video_bad"), icon=":material/error:")
        # Escaped: the label's "*" right before the closing "**" would otherwise end no bold.
        st.markdown(f"**{chat.escape_markdown(t('recipes.foods_required'))}**")
        if rows:
            recipes.show_foods(rows)
        else:
            st.caption(t("recipes.draft_empty"))
        _add_form(rows)
        if rows:
            _remove_row(rows)
        row = st.container(horizontal=True, gap="small")
        if row.button(
            t("recipes.save"),
            type="primary",
            icon=":material/save:",
            key="recipe_save",
            disabled=bool(missing),
        ):
            _save(user, draft, name, steps, video)
        if missing:
            needed = ", ".join(t(key) for key in missing)
            st.caption(f":material/info: {t('recipes.still_needed', items=needed)}")
        if (editing is not None or rows) and row.button(
            t("recipes.cancel"), icon=":material/close:", key="recipe_cancel"
        ):
            _clear_draft()
            st.rerun()


def _rating_line(summary: tuple[float, int] | None) -> str:
    """Return a recipe's rating as the coach sees it: the average and count, or not enough yet."""
    if summary is None:
        return t("recipes.rating_not_enough")
    average, count = summary
    # The same figure as the label's (T11.29), so the two never differ by a rounding.
    shown = recipe_service.shown_average(average)
    return t("recipes.rating_line", average=plain(shown), count=n(count))


def _newest_first(comment: dict) -> int:
    """Return a comment's sort key: its ID, as no date or time is shown."""
    return -comment["id"]


def _clients_comments(coach_id: str) -> dict[int, list[dict]]:
    """Read each sharing client's newest comments, one audited read per client; by recipe."""
    # Every client connected now who shares nutrition is read, commented or not, so the audit log
    # holds one row per client on each run and no unaudited read finds the commenters first.
    found: dict[int, list[dict]] = {}
    with accounts.open_store(account.store_path()) as conn:
        for row in users.list_relationships(conn, coach_id):
            if row["status"] != "active" or "nutrition" not in row["scopes"]:
                continue
            try:
                comments = recipe_comments.client_comments(conn, coach_id, row["other_id"])
            except NotFound:
                continue  # the client stopped sharing in another tab a moment ago
            for comment in comments:
                found.setdefault(comment["recipe_id"], []).append(
                    {**comment, "name": row["other_name"]}
                )
    # Newest first, with no date or time shown: a time beside an average that just moved would
    # show the coach that client's stars.
    return {key: sorted(rows, key=_newest_first) for key, rows in found.items()}


def _comments(recipe: dict, comments: list[dict]) -> None:
    """Show the clients' comments on one recipe: the name, the words as typed, an older version."""
    st.markdown(f"**{t('recipes.comments_title')}**")
    if not comments:
        st.caption(t("recipes.comments_none"))
        return
    for comment in comments:
        # A display name is checked when it is chosen; escaped all the same (the other side's).
        line = f":material/chat: **{tables.one_line(comment['name'])}**"
        if comment["version_id"] != recipe["version_id"]:
            line += f" · {t('recipes.comment_earlier')}"
        st.markdown(line)
        st.text(comment["text"])  # the client's own words, never read as Markdown


def _recipe(
    user: dict,
    recipe: dict,
    summary: tuple[float, int] | None,
    clicks: int | None,
    comments: list[dict] | None,
    *,
    expanded: bool = False,
) -> None:
    """Show one of the coach's recipes with its rating, clicks, comments, Edit and Delete."""
    with st.expander(
        recipes.label(recipe, summary), expanded=expanded, icon=":material/menu_book:"
    ):
        st.caption(f":material/star: {_rating_line(summary)}")
        if recipe["video_url"] is not None:
            st.caption(f":material/ads_click: {t('recipes.video_clicks', count=n(clicks or 0))}")
        recipes.show_foods(recipe["ingredients"])
        recipes.show_steps(recipe["steps"])
        recipes.video_button(recipe, coach=True)
        if comments is not None:
            _comments(recipe, comments)
        if st.session_state.get(DELETE_KEY) == recipe["id"]:
            st.warning(t("recipes.delete_confirm"), icon=":material/warning:")
            row = st.container(horizontal=True, gap="small")
            if row.button(
                t("recipes.delete_yes"), type="primary", key=f"recipe_delete_yes_{recipe['id']}"
            ):
                _delete(user, recipe["id"])
            if row.button(t("recipes.delete_no"), key=f"recipe_delete_no_{recipe['id']}"):
                st.session_state.pop(DELETE_KEY, None)
                st.rerun()
            return
        row = st.container(horizontal=True, gap="small")
        if row.button(t("recipes.edit"), icon=":material/edit:", key=f"recipe_edit_{recipe['id']}"):
            st.session_state[EDIT_KEY] = recipe["id"]
            st.rerun()
        if row.button(
            t("recipes.delete"), icon=":material/delete:", key=f"recipe_delete_{recipe['id']}"
        ):
            st.session_state[DELETE_KEY] = recipe["id"]
            st.rerun()


def page_ref() -> st.Page:
    """Return the coach's Recipe library as st.navigation registers it, for links (T11.21)."""
    # A link finds the page by its url_path (Streamlit hashes it), so a new st.Page works.
    return st.Page(
        page, title=t("page.recipe_library"), icon=":material/cooking:", url_path=URL_PATH
    )


def page() -> None:
    """Show the coach's Recipe library: their recipes with ratings, and the draft."""
    with header.main_column():
        header.show()
        account.store_notice()
        user = account.current_user()
        if user is None or user["role"] != "coach":
            return  # not registered for them (views/navigation.py); never reached
        st.subheader(t("page.recipe_library"))
        _show_flash()
        st.caption(t("recipes.coach_intro"))
        st.info(t("recipes.coach_not_checked"), icon=":material/info:")
        try:
            with accounts.open_store(account.store_path()) as conn:
                found = store_recipes.list_recipes(conn, user["id"])
                summaries = ratings.rating_summaries(conn, user["id"])
                clicks = video_clicks.click_counts(conn, user["id"])
        except accounts.StoreUnavailable:
            st.error(t("account.store_unavailable"), icon=":material/error:")
            return
        except NotFound:
            return  # the account was deleted in another tab: the next run shows the welcome page
        _editor(user, {recipe["id"]: recipe for recipe in found})
        if not found:
            st.caption(t("recipes.none_coach"))
        else:
            st.caption(t("recipes.rating_note_coach"))
        if any(recipe["video_url"] is not None for recipe in found):
            st.caption(t("recipes.video_clicks_note"))
            if not realtime_server.mounted():
                st.caption(t("recipes.video_clicks_off"))
        comments = None
        if found and st.toggle(
            t("recipes.comments_toggle"), key=COMMENTS_KEY, help=t("recipes.comments_toggle_help")
        ):
            try:
                comments = _clients_comments(user["id"])
            except accounts.StoreUnavailable:
                st.error(t("account.store_unavailable"), icon=":material/error:")
            except NotFound:
                return  # the account was deleted in another tab
        picked = recipe_search.picker(found, scope=SEARCH_SCOPE)
        shown_recipes = found if picked is None else [r for r in found if r["id"] == picked]
        for recipe in shown_recipes:
            shown = None if comments is None else comments.get(recipe["id"], [])
            _recipe(
                user,
                recipe,
                summaries.get(recipe["id"]),
                clicks.get(recipe["id"]),
                shown,
                expanded=picked is not None,
            )
        source = source_for(
            item["fdc_id"] for recipe in shown_recipes for item in recipe["ingredients"]
        )
        st.caption(f"{t('recipes.usda_note')} {t('usda.source_line', source=source)}")
