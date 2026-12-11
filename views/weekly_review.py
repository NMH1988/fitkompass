"""The weekly review on the coach's Client week page, and a review's text on My week (T9.16).

Under the week the coach picked: a "Draft weekly review" button once the week is over, then the
draft with Approve, Edit and Reject (D17's human in the loop). The run and the decision go through
`src/agent/review.py`, which checks access in the store at every step; this page only shows what
`dashboard.client_week()` already read (the coach's reviews of this client whose every scope is
still shared) and the outcome of the last action. The texts are escaped onto plain lines
(`tables.review_sections()`), so neither the model nor a coach adds a link, image or HTML. The
gymer's My week shows an approved review's text the same way, read-only. Under an approved
review, the client's questions and the coach's answers (T9.25, views/questions.py).
"""

from datetime import date, timedelta

import streamlit as st

from src import account as accounts
from src import config, dashboard, guard, i18n
from src import weekly_review as wr
from src.agent import graph, review
from src.chat import PromptMissingError
from src.store import reviews as store_reviews
from views import account, brand_motion, public_demo, questions, resources, tables
from views.text import lang, t

# The outcome of the last start or decision, shown once on the next run.
FLASH_KEY = "weekly_review_flash"
# The logo's keys (T11.27): in `working` while the AI drafts, and its moment on the next run. Two
# keys, so a press in a run that still shows a moment draws no element twice.
WORKING_KEY = "weekly_review_working"
LOGO_KEY = "weekly_review_logo"
PAGE = "client_week"
# A decision that plays: an approval, as it is or edited (a rejection plays nothing).
_PLAYS = frozenset({"approve", "edit"})
# The ID of the review whose edit form is open.
EDIT_KEY = "weekly_review_editing"
START_KEY = "weekly_review_start"
_SUCCESS = frozenset({"pending", "approved", "edited", "rejected"})
# The sections the edit form shows; client_reported (T11.14) only when the draft has some.
_FIELDS = ("observations", "client_reported", "hypotheses", "recommendations")


def show_text(text: dict) -> None:
    """Show a review's text: its sections, then the sources its labels cite."""
    if not tables.has_review_fields(text):
        # A review saved before T9.16 fixed the fields: every text as an escaped list.
        st.markdown(tables.review_markdown(text))
        return
    for heading, body in tables.review_sections(text, lang()):
        st.markdown(f"**{heading}**")
        st.markdown(body)
    lines = tables.review_source_lines(text, resources.manifest(), lang())
    if lines:
        st.markdown(f"**{t('review.sources')}**")
        st.markdown("\n".join(f"- {line}" for line in lines))


def _context() -> review.ReviewContext:
    """Return the run's context: the store file, the cached index and model, the owner's prompt."""
    return review.ReviewContext(
        store_path=account.store_path(),
        chat_model=resources.review_model,
        open_index=resources.index,
        keyword_index=resources.keyword_index,
        prompt=graph.load_prompt(
            config.REVIEW_PROMPT_PATH, config.REVIEW_PROMPT_MISSING_MESSAGE, "prompt.review_missing"
        ),
    )


def _flash(result: review.RunResult) -> None:
    """Keep the outcome to show on the next run."""
    st.session_state[FLASH_KEY] = result


def _show_flash() -> None:
    """Show the last action's outcome once, in the chosen language."""
    result = st.session_state.pop(FLASH_KEY, None)
    if result is None:
        return
    if isinstance(result, guard.GuardResult):
        # The session's rate limit refused the run; its numbers fill the text in this language.
        st.warning(t(f"review.{result.reason.value}", **result.params), icon=":material/timer:")
        return
    if result.outcome == "error":
        # A fixed message in the chosen language (AC-30); never the service's own text.
        code = result.error_code if result.error_code in i18n.TEXT["en"] else "llm.error"
        st.error(t(code), icon=":material/error:")
    elif result.outcome in ("edit_invalid", "approve_invalid"):
        checks = " ".join(t(f"review.check.{code}") for code in result.errors)
        st.warning(t(f"review.outcome.{result.outcome}", checks=checks), icon=":material/warning:")
    elif result.outcome in _SUCCESS:
        st.success(t(f"review.outcome.{result.outcome}"), icon=":material/check_circle:")
    else:
        st.warning(t(f"review.outcome.{result.outcome}"), icon=":material/info:")


def _start(user: dict, client_id: str, monday: date) -> None:
    """Run a new review of the week with the working logo and keep its outcome."""
    try:
        context = _context()
    except PromptMissingError as exc:
        _flash(review.RunResult(outcome="error", error_code=exc.code))
        brand_motion.play(PAGE, "error")
        return
    # A run spends model and embedding calls, so it counts against the session's limit, as a chat
    # question does; a refusal makes no call.
    refused = guard.session_limiter(st.session_state).try_acquire()
    if refused is not None:
        st.session_state[FLASH_KEY] = refused
        return
    try:
        with brand_motion.working(WORKING_KEY, "review.running"):
            result = review.start_review(context, user["id"], client_id, monday, lang())
    except accounts.StoreUnavailable:
        # Shown on the next run, as the caller reruns the page at once.
        _flash(review.RunResult(outcome="error", error_code="account.store_unavailable"))
        brand_motion.play(PAGE, "error")
        return
    if result.error_code and result.error_code.startswith("index."):
        # Open the index again next time, e.g. once the owner has rebuilt it.
        resources.forget_index()
    if result.outcome == "error":
        brand_motion.play(PAGE, "error")
    _flash(result)


def _decide(user: dict, row: dict, decision: str, final: dict | None = None) -> None:
    """Resume the waiting run with the coach's decision and keep its outcome."""
    context = review.ReviewContext(store_path=account.store_path())
    try:
        result = review.decide_review(
            context, user["id"], row["id"], row.get("thread_id") or "", decision, final
        )
    except accounts.StoreUnavailable:
        _flash(review.RunResult(outcome="error", error_code="account.store_unavailable"))
        if decision in _PLAYS:
            brand_motion.play(PAGE, "error")
        return
    if result.outcome != "edit_invalid":
        st.session_state.pop(EDIT_KEY, None)
    if decision in _PLAYS and result.outcome in ("approved", "edited"):
        brand_motion.play(PAGE, "done")
    elif decision in _PLAYS and result.outcome == "error":
        brand_motion.play(PAGE, "error")
    _flash(result)


def _edit_key(row: dict, section: str, index: int, field: str) -> str:
    """Return the widget key of one text in the edit form."""
    return f"weekly_review_edit_{row['id']}_{section}_{index}_{field}"


def edited_text(draft: dict, values: dict) -> dict:
    """Return the draft with the coach's texts and kcal figures; an emptied text drops its item."""
    # Kind, evidence, the suggestion label and the source's range stay as drafted (the form shows
    # no field for them); the store keeps the result as the coach's final text.
    found = {name: [] for name in _FIELDS}
    for name in _FIELDS:
        for index, item in enumerate(draft.get(name, [])):
            text = values.get((name, index, "text"), item["text"]).strip()
            if not text:
                continue
            changed = {**item, "text": text}
            for field in ("direction", "population"):
                if (name, index, field) in values:
                    changed[field] = values[(name, index, field)].strip() or None
            # The kcal fields (T10.2): a number, or None when the coach clears the box. The edit's
            # checks then run the floor arithmetic on them (src/agent/review.py).
            for field in wr.KCAL_FIELDS:
                if (name, index, field) in values:
                    value = values[(name, index, field)]
                    changed[field] = None if value is None else int(value)
            found[name].append(changed)
    return found


def _kcal_inputs(row: dict, index: int, item: dict) -> None:
    """Show a recommendation's two kcal fields as number boxes the coach may change or clear."""
    # Every kind gets them, so the coach can clear a figure the model put on a training item; a
    # draft stored before T10.2 starts with both empty.
    limits = {
        "target_kcal": config.REVIEW_TARGET_KCAL_RANGE,
        "kcal_change": config.REVIEW_KCAL_CHANGE_RANGE,
    }
    left, right = st.columns(2)
    for column, field in zip((left, right), wr.KCAL_FIELDS, strict=True):
        current = tables.review_kcal_value(item, field)
        low, high = limits[field]
        if current is not None and not low <= current <= high:
            current = None  # never stored (the schema refuses it), but a box cannot show it
        column.number_input(
            t(f"review.{field}_input"),
            min_value=low,
            max_value=high,
            value=current,
            step=1,
            help=t("review.kcal_input_help"),
            key=_edit_key(row, "recommendations", index, field),
        )


def _edit_form(user: dict, row: dict) -> None:
    """Show the draft's texts in a form; Approve my edit sends it, Cancel closes the form."""
    draft = row["draft"]
    st.caption(t("review.edit_help"))
    with st.form(f"weekly_review_form_{row['id']}"):
        for name in _FIELDS:
            items = draft.get(name, [])
            if not items:
                continue
            st.markdown(f"**{t(f'review.{name}')}**")
            for index, item in enumerate(items):
                st.text_area(
                    t(f"review.kind.{item['kind']}") if name == "recommendations" else " ",
                    value=item["text"],
                    max_chars=config.REVIEW_TEXT_MAX_CHARS,
                    key=_edit_key(row, name, index, "text"),
                    label_visibility="visible" if name == "recommendations" else "collapsed",
                )
                if name == "recommendations" and item.get("kind") == "training":
                    for field in ("direction", "population"):
                        st.text_input(
                            t(f"review.{field}"),
                            value=item.get(field) or "",
                            max_chars=config.REVIEW_FIELD_MAX_CHARS,
                            key=_edit_key(row, name, index, field),
                        )
                if name == "recommendations":
                    _kcal_inputs(row, index, item)
        save = cancel = st.container(horizontal=True, gap="small")
        submitted = save.form_submit_button(t("review.save_edit"), type="primary")
        cancelled = cancel.form_submit_button(t("review.cancel_edit"))
    if cancelled:
        st.session_state.pop(EDIT_KEY, None)
        st.rerun()
    if submitted:
        values = {}
        for name in _FIELDS:
            for index in range(len(draft.get(name, []))):
                for field in ("text", "direction", "population", *wr.KCAL_FIELDS):
                    key = _edit_key(row, name, index, field)
                    if key in st.session_state:
                        values[(name, index, field)] = st.session_state[key]
        _decide(user, row, "edit", edited_text(draft, values))
        st.rerun()


def _message_lines(draft: dict) -> None:
    """Under a draft: the neutral line when it used no client message, and the count left out."""
    # Written by the page, never by the model (T11.14). The same line when the client's review use
    # is off and when the week had no message the draft drew on, so the page never says which
    # choice the client made.
    if not store_reviews.holds_reports(draft):
        st.caption(f":material/chat_bubble_outline: {t('review.no_messages')}")
    left_out = draft.get("messages_left_out")
    if isinstance(left_out, int) and not isinstance(left_out, bool) and left_out > 0:
        key = "review.messages_left_out_one" if left_out == 1 else "review.messages_left_out"
        st.warning(t(key, count=left_out), icon=":material/visibility_off:")


def _pending(user: dict, row: dict) -> None:
    """Show a draft waiting for the coach, with Approve, Edit and Reject."""
    st.markdown(f"**{t('review.pending', week=row['period_start'])}**")
    if st.session_state.get(EDIT_KEY) == row["id"]:
        _edit_form(user, row)
        return
    show_text(row["draft"])
    _message_lines(row["draft"])
    approve = edit = reject = st.container(horizontal=True, gap="small")
    if approve.button(
        t("review.approve"), type="primary", key=f"weekly_review_approve_{row['id']}"
    ):
        _decide(user, row, "approve")
        st.rerun()
    if edit.button(t("review.edit"), key=f"weekly_review_edit_{row['id']}"):
        st.session_state[EDIT_KEY] = row["id"]
        st.rerun()
    if reject.button(t("review.reject"), key=f"weekly_review_reject_{row['id']}"):
        _decide(user, row, "reject")
        st.rerun()


def coach_section(
    user: dict,
    client_id: str,
    monday: date,
    week: dashboard.DashboardWeek,
    threads: list[dict] | None = None,
) -> None:
    """Show the weekly review of the picked client's week: start it, decide it, or read it."""
    st.subheader(t("review.section"))
    st.caption(f":material/smart_toy: {t('review.intro')}")
    public_demo.replay_note()
    _show_flash()
    brand_motion.show_moment(PAGE, LOGO_KEY)
    if week.reviews is None:
        st.caption(t("review.needs_nutrition"))
        return
    threads = threads or []
    # The other weeks with a question waiting: the picked week's shows its own box below.
    picked = monday.isoformat()
    waiting = [day for day in tables.waiting_weeks(week.reviews, threads) if day != picked]
    if waiting:
        st.info(t("questions.open_weeks", weeks=", ".join(waiting)), icon=":material/help:")
    this_week = [row for row in week.reviews if row["period_start"] == monday.isoformat()]
    by_status = {row["status"]: row for row in this_week}
    if "APPROVED" in by_status:
        row = by_status["APPROVED"]
        st.markdown(f"**{tables.review_heading(row, lang())}**")
        st.caption(f":material/smart_toy: {tables.review_label(row, lang())}")
        show_text(row["final"] or {})
        # The client's questions under it and the coach's answers (T9.25), apart from the AI draft.
        thread = [item for item in threads if item["review_id"] == row["id"]]
        questions.coach_thread(user, row, thread)
        return
    if "PENDING_REVIEW" in by_status:
        _pending(user, by_status["PENDING_REVIEW"])
        return
    if "REJECTED" in by_status:
        st.caption(t("review.rejected_note"))
    if monday + timedelta(days=6) >= accounts.today():
        st.caption(t("review.not_finished"))
        return
    if st.button(t("review.start"), type="primary", key=START_KEY):
        _start(user, client_id, monday)
        st.rerun()
