"""A coach's AI draft of the suggested foods list, in the editor on Client week (T11.15, AC-56).

On the coach's press, `src/agent/food_drafts.py` drafts a list from the client's own messages of the
current week and their target, only when the client's consent (b) has its `foods` use on and the
client shares nutrition; otherwise, or with no usable message, the page shows one neutral line, so
it never tells the coach which. The draft is loaded into the editor of `views/suggestions.py`,
labelled as AI-generated in English and German, with the count of messages the guards left out and
a note that the app checks no allergy or intolerance. The coach edits the rows as they like, then
saves them (the store checks the relationship, the nutrition share and the use again, and a list
saved this way carries the AI flag the gymer's page shows) or discards the draft. The run lives in
this session only (`FoodsDrafter`), keyed by the acting user; nothing about a draft is stored
before the save.
"""

import streamlit as st

from src import chat, coach_thread, config, guard
from src.agent import food_drafts as workflow
from src.agent import graph
from views import account, resources
from views.text import t

# The run's client while a draft is loaded in the editor, and the outcome of the last press.
STATE_KEY = "suggestions_ai"
FLASH_KEY = "suggestions_ai_flash"


def _drafter(user_id: str) -> workflow.FoodsDrafter:
    """Return the session's foods drafts of this user (demo mode can switch users)."""
    key = f"suggestions_ai_drafter_{user_id}"
    if key not in st.session_state:
        st.session_state[key] = workflow.FoodsDrafter()
    return st.session_state[key]


def _context(prompt: chat.Prompt | None = None) -> workflow.FoodsContext:
    """Return a run's context: the store file, the cached model and the owner's instruction."""
    found = prompt or graph.load_prompt(
        config.FOODS_PROMPT_PATH, config.FOODS_PROMPT_MISSING_MESSAGE, "prompt.foods_missing"
    )
    return workflow.FoodsContext(
        store_path=account.store_path(), prompt=found, chat_model=resources.foods_model
    )


def pending(user_id: str, client_id: str) -> workflow.RunResult | None:
    """Return the draft waiting for this client's list, or None when none is loaded."""
    drafter = _drafter(user_id)
    if drafter.client_id != client_id:
        return None
    return drafter.pending()


def leave_other_clients(user_id: str, client_id: str) -> None:
    """Drop a draft that belongs to another client than the one shown (the picker changed)."""
    drafter = st.session_state.get(f"suggestions_ai_drafter_{user_id}")
    if isinstance(drafter, workflow.FoodsDrafter) and drafter.client_id not in (None, client_id):
        drafter.drop()
        st.session_state.pop(STATE_KEY, None)


def _flash(result: workflow.RunResult) -> None:
    """Keep what the page says about a run until the next run shows it."""
    st.session_state[FLASH_KEY] = {
        "outcome": result.outcome,
        "left_out": result.left_out,
        "dropped": result.dropped,
        "error_code": result.error_code,
    }


def _show_flash() -> None:
    """Show the last run's outcome, then forget it."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if not isinstance(flash, dict):
        return
    outcome = flash["outcome"]
    if flash.get("left_out") and outcome != "pending":
        st.warning(
            t("suggestions.ai_left_out", count=flash["left_out"]), icon=":material/visibility_off:"
        )
    if outcome == "nothing":
        st.info(t("suggestions.ai_nothing"), icon=":material/info:")
    elif outcome == "empty":
        st.info(t("suggestions.ai_empty", count=flash["dropped"]), icon=":material/info:")
    elif outcome == "discarded":
        st.info(t("suggestions.ai_discarded"), icon=":material/delete:")
    elif outcome == "error":
        st.error(t(flash.get("error_code") or "llm.error"), icon=":material/error:")


def _start(user: dict, client_id: str, draft_key: str) -> None:
    """Run the workflow on the coach's press, then rerun to show the draft or the outcome."""
    try:
        context = _context()
    except chat.PromptMissingError as missing:
        st.error(t(missing.code), icon=":material/error:")
        return
    # A press may spend a model call on the owner's key, so it counts against the session's limit,
    # as a chat question, a weekly review and a reply draft do; a refusal makes no call.
    refused = guard.session_limiter(st.session_state).try_acquire()
    if refused is not None:
        st.warning(t(f"drafts.{refused.reason.value}", **refused.params), icon=":material/timer:")
        return
    with st.spinner(t("suggestions.ai_drafting")):
        result = _drafter(user["id"]).start(
            context,
            coach_id=user["id"],
            client_id=client_id,
            language=st.session_state.get("language", "en"),
        )
    _flash(result)
    if result.outcome == "pending":
        # The draft's rows become the editor's rows; the coach changes them there.
        st.session_state[draft_key] = {"for": client_id, "rows": result.rows}
        st.session_state[STATE_KEY] = {"user": user["id"], "client": client_id}
    st.rerun()


def section(user: dict, client_id: str, draft_key: str) -> None:
    """Show the draft button, or the waiting draft's label with its discard button."""
    # `draft_key` is the editor's session key (views/suggestions.py): a draft is loaded into it, and
    # a discarded one is dropped from it, so the editor shows the saved list again.
    leave_other_clients(user["id"], client_id)
    _show_flash()
    waiting = pending(user["id"], client_id)
    if waiting is None:
        st.caption(t("suggestions.ai_intro", provider=_provider()))
        if st.button(
            t("suggestions.ai_button"),
            icon=":material/smart_toy:",
            key=f"suggestions_ai_draft_{client_id}",
        ):
            _start(user, client_id, draft_key)
        return
    # Plain text elsewhere: the rows are shown by the editor from the USDA table's own names.
    st.info(t("suggestions.ai_label"), icon=":material/smart_toy:")
    st.caption(t("suggestions.ai_no_allergy_check"))
    if waiting.left_out:
        st.warning(
            t("suggestions.ai_left_out", count=waiting.left_out), icon=":material/visibility_off:"
        )
    if waiting.dropped:
        st.caption(t("suggestions.ai_dropped", count=waiting.dropped))
    if st.button(t("suggestions.ai_discard"), key=f"suggestions_ai_discard_{client_id}"):
        result = _drafter(user["id"]).decide(_context(_drafter(user["id"]).prompt), "discard")
        _flash(result)
        st.session_state.pop(STATE_KEY, None)
        st.session_state.pop(draft_key, None)
        st.rerun()


def _provider() -> str:
    """Return the name of the provider the draft's model is pinned to, as consent (b) names it."""
    return coach_thread.model_provider()


def save(user_id: str, client_id: str, rows: list[dict]) -> workflow.RunResult | None:
    """Save the editor's rows through the waiting run; None when no draft is loaded for them."""
    drafter = _drafter(user_id)
    if pending(user_id, client_id) is None:
        return None
    result = drafter.decide(_context(drafter.prompt), "save", rows)
    if result.outcome != "pending":
        st.session_state.pop(STATE_KEY, None)
    return result
