"""A gymer's My week page (T9.15): their own week and the weekly reviews a coach approved.

Read-only (T9.24): the page has no chat and no control that edits or decides a review or changes a
target, whoever set it; only the week picker is a control, and, under an approved review that holds
statements drawn from the gymer's own messages (T11.14), a confirmed button that deletes that whole
review, as consent (b)'s review use says; such reviews show with their delete even before a profile
is saved, though the week does not. The week comes from
`dashboard.own_week()`, the same views as the coach's Client week, every scope. A review shows only
when the coach approved it (the store never gives a gymer a pending or rejected review, or the
model's draft), labelled as an AI draft the coach approved (AC-41); a former coach's approved
reviews show too, so no text says "your coach". Under each review, T9.25's questions to the coach
(views/questions.py): the thread, still readable once the relationship has ended, and a box to ask
while the coach may read the review. The page shows only once the gymer has saved a profile (whose
first Save carries the 18+ check), as the week holds the active target, a coach's too (T11.7);
before that, only the statements drawn from the gymer's own messages in an approved review show,
with its questions read-only and its delete (T11.14), never the rest of the review, which may hold
a target.
"""

import streamlit as st

from src import account as accounts
from src import dashboard
from src.store import questions as store_questions
from src.store import reviews as store_reviews
from src.store.access import NotFound
from views import account, header, links, questions, tables, week_view, weekly_review
from views.text import lang, t

URL_PATH = "my-week"
WEEK_KEY = "my_week_week"
FLASH_KEY = "my_week_flash"


def _confirm_key(review: dict) -> str:
    """Return the key of a review's delete confirmation box."""
    return f"my_week_confirm_delete_{review['id']}"


def _deletable(review: dict) -> bool:
    """Return whether the gymer may delete this approved review whole (T11.14, T11.16)."""
    final = review["final"]
    return store_reviews.holds_reports(final) or store_reviews.holds_notes(final)


def _delete(user: dict, review: dict) -> None:
    """Offer to delete a review drawn from the gymer's messages or notes, once confirmed."""
    if store_reviews.holds_reports(review["final"]):
        st.caption(t("my_week.delete_note"))
    if store_reviews.holds_notes(review["final"]):
        # T11.16: a review drafted with the coach's notes about the gymer may word one of them.
        st.caption(t("my_week.delete_note_notes"))
    confirmed = st.checkbox(t("my_week.confirm_delete"), key=_confirm_key(review))
    if not st.button(
        t("my_week.delete_button"),
        icon=":material/delete:",
        disabled=not confirmed,
        key=f"my_week_delete_{review['id']}",
    ):
        return
    try:
        with accounts.open_store(account.store_path()) as conn:
            store_reviews.delete_own_review(conn, user["id"], review["id"])
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        pass  # deleted in another tab: the next run shows the page as it is now
    st.session_state.pop(_confirm_key(review), None)
    st.session_state[FLASH_KEY] = "my_week.deleted"
    st.rerun()


def _reviews(
    user: dict, week: dashboard.DashboardWeek, rows: list[dict], askable: frozenset[int]
) -> None:
    """Show the approved reviews, newest first, each with its week, the AI label and its thread."""
    st.subheader(t("my_week.reviews"))
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is not None:
        st.success(t(flash), icon=":material/check_circle:")
    if not week.reviews:
        st.caption(t("my_week.no_reviews"))
        return
    for review in sorted(week.reviews, key=lambda item: (item["period_start"], item["id"]))[::-1]:
        with st.container(border=True):
            st.markdown(f"**{tables.review_heading(review, lang())}**")
            st.caption(f":material/smart_toy: {tables.review_label(review, lang())}")
            weekly_review.show_text(review["final"] or {})
            st.divider()
            thread = [row for row in rows if row["review_id"] == review["id"]]
            questions.gymer_thread(user, review, thread, askable)
            if _deletable(review):
                st.divider()
                _delete(user, review)


def _reported_without_profile(user: dict) -> None:
    """Show a gymer with no saved profile their messages' statements in approved reviews."""
    # Consent (b)'s review text says such a review is read and deleted here (T11.14); a gymer
    # who deleted every profile entry keeps the relationship and the review. The week, and the
    # rest of the review (its recommendations may hold the coach's kcal target), wait for a
    # profile as T11.7 decided, so only the statements drawn from the gymer's own messages, the
    # questions and answers the delete would remove (read-only), and the delete are shown.
    try:
        with accounts.open_store(account.store_path()) as conn:
            found = store_reviews.list_reviews(conn, user["id"], user["id"])
            rows = store_questions.list_questions(conn, user["id"], user["id"])
            askable = store_questions.askable_reviews(conn, user["id"])
    except accounts.StoreUnavailable:
        st.error(t("account.store_unavailable"), icon=":material/error:")
        return
    except NotFound:
        return  # the account was deleted in another tab: the next run shows the welcome page
    reported = [row for row in found if _deletable(row)]
    if reported:
        st.subheader(t("my_week.reviews"))
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is not None:
        st.success(t(flash), icon=":material/check_circle:")
    for review in sorted(reported, key=lambda item: (item["period_start"], item["id"]))[::-1]:
        with st.container(border=True):
            st.markdown(f"**{tables.review_heading(review, lang())}**")
            st.caption(f":material/smart_toy: {tables.review_label(review, lang())}")
            statements = {
                "observations": [],
                "hypotheses": [],
                "recommendations": [],
                "client_reported": review["final"].get("client_reported", []),
            }
            weekly_review.show_text(statements)
            st.divider()
            thread = [row for row in rows if row["review_id"] == review["id"]]
            questions.gymer_thread(user, review, thread, askable, profile_saved=False)
            st.divider()
            _delete(user, review)


def page() -> None:
    """Show the My week page: the week picker, the week's views and the approved reviews."""
    with header.main_column():
        header.show()
        account.store_notice()
        user = account.current_user()
        if user is None or user["role"] != "gymer":
            return  # not registered for them (views/navigation.py); never reached
        st.subheader(t("page.my_week"))
        st.markdown(t("my_week.intro"))
        try:
            with accounts.open_store(account.store_path()) as conn:
                saved = accounts.has_profile_entries(conn, user["id"])
        except accounts.StoreUnavailable:
            st.error(t("account.store_unavailable"), icon=":material/error:")
            return
        except accounts.AccountError:
            return  # the account was deleted in another tab: the next run shows the welcome page
        if not saved:
            # The week holds the active target, a coach's too: shown only to a gymer who has saved
            # a profile, whose first Save carries the 18+ check, as Today and the meal plan (T11.7).
            st.info(t("my_week.profile_first"), icon=":material/person:")
            links.link(links.PROFILE)
            _reported_without_profile(user)
            return
        monday = week_view.week_picker(WEEK_KEY)
        try:
            with accounts.open_store(account.store_path()) as conn:
                week = dashboard.own_week(conn, user["id"], monday)
                rows = store_questions.list_questions(conn, user["id"], user["id"])
                askable = store_questions.askable_reviews(conn, user["id"])
        except accounts.StoreUnavailable:
            st.error(t("account.store_unavailable"), icon=":material/error:")
            return
        except NotFound:
            return  # the account was deleted in another tab: the next run shows the welcome page
        week_view.show(week, st.session_state["units"])
        st.divider()
        _reviews(user, week, rows, askable)
