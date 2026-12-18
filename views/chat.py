"""The Ask tab: the chat history, the input and one chat turn with its progress (core 5).

In a coach's chat (T9.7) a turn may end with a proposed preference: the conversation is paused
(`Conversation.pending()`), and a card under the answer offers Save, Edit and Discard with a note
that a preference must not hold a client's personal or health data. The chat input is locked
until the coach answers (the page reruns after the turn, so at once); the answer resumes the
conversation (`Conversation.decide()`), which checks the text again and writes it to the store
only on Save, and a fixed line in the chat says what happened. The card is read from the
conversation on every run, so it survives a rerun, and "New chat" discards it with the thread.

A coach's chat also reads the coach's clients (T9.17): the model names a client by the chat's
reference (`client-1`), kept in the session with the user ID and display name it stands for, and
this page shows the display name in its place, in the answer as it streams, in the answer and in
the tool results; the conversation's memory keeps the reference. "New chat" forgets them.

A client's name the coach types in a question is read as that client's reference before any model
gets the question (T11.24, `src/client_names.py`): the page still shows the question as typed, and
under it, one line per word it read, naming the client it was read as. The lines are kept with the
question's message, so they stay after a rerun and follow the language; "New chat" forgets them
with the references.
"""

import streamlit as st

from src import account as accounts

# src.chat is imported as `turns`: this module is views.chat, and the name `chat` would hide it.
from src import chat as turns
from src import config, guard, preferences, recipes, usage
from src.store.access import NotFound
from src.tools import client_thread, coach_clients
from src.tools import food_api as fdc
from views import (
    account,
    brand_motion,
    public_demo,
    resources,
    sources,
    tables,
    tool_results,
    usage_view,
)
from views.text import lang, t

# The assistant speaks as the app: its avatar is the logo the sidebar and the working logo draw.
ASSISTANT_AVATAR = config.LOGO_PATH
# The proposal card's session keys (T9.7): Edit is open, the edited text, why an edit was refused.
EDITING_KEY = "memory_editing"
EDIT_TEXT_KEY = "memory_edit_text"
EDIT_REFUSED_KEY = "memory_edit_refused"
# The coach's client references for this chat (T9.17), with the coach they belong to.
CLIENT_REFS_KEY = "client_refs"


def status_label(result: turns.TurnResult) -> str:
    """Return the label a turn's status box ends with."""
    if result.kind == "answer" and not result.sources:
        return t("status.answer_uncited")
    return t(f"status.{result.kind}")


def final_state(result: turns.TurnResult) -> str:
    """Return the status state that ends a turn: error if rejected or failed, else complete."""
    # A guardrail redirect ends "complete": the app did what it should, nothing went wrong.
    return "error" if result.kind in ("rejected", "error") else "complete"


# The rate limits' refusals: a pause, not a failure, so the logo plays nothing for them (T11.27).
_PAUSES = frozenset(
    f"guard.{reason}"
    for reason in (
        guard.Rejection.RATE_WINDOW,
        guard.Rejection.RATE_SESSION,
        guard.Rejection.RATE_DAY,
    )
)
# The key of the logo beside a turn's status box.
LOGO_KEY = "chat_logo"
# The start of the key around the answer written in this run, which the stylesheet fades in.
FADE_KEY_PREFIX = "fade_answer_"


def plays_error(result: turns.TurnResult) -> bool:
    """Return whether a turn failed: an error, or the guard's refusal of what was asked."""
    # A guardrail's redirect is no error (AC-12), and a rate limit is a pause (T11.27).
    if result.kind == "error":
        return True
    return result.kind == "rejected" and result.code not in _PAUSES


def step_label(step: turns.Step) -> str:
    """Return the name of a turn's step in the session's language."""
    return t(f"step.{step.name.lower()}")


def step_box(step: turns.Step, state: str):
    """Show one step of a turn with a line on what it does, and return its status box."""
    box = st.status(step_label(step), type="step", state=state)
    # A step without content ends Streamlit's timeline and hides the steps after it.
    box.caption(t(f"step.{step.name.lower()}.detail"))
    return box


def show_steps(result: turns.TurnResult) -> None:
    """Show the steps of a past turn as a collapsed status, as they ended."""
    state = final_state(result)
    with st.status(status_label(result), type="compact", state=state):
        for number, step in enumerate(result.steps, start=1):
            step_box(step, state if number == len(result.steps) else "complete")


def fixed_text(result: turns.TurnResult) -> str:
    """Return a turn's fixed message in the language chosen now, or the model's own answer."""
    # Past turns follow the language too; the answer stays in the language it was written in.
    text = turns.fixed_text(result, lang())
    return with_client_names(text) if result.kind == "answer" else text


def client_refs() -> coach_clients.ClientRefs | None:
    """Return the session coach's client references for this chat; None for anyone else."""
    user_id = coach_id()
    if user_id is None:
        return None
    kept = st.session_state.get(CLIENT_REFS_KEY)
    if kept is None or kept[0] != user_id:
        # Another user in this session (clear_session() drops them too): start again.
        kept = (user_id, coach_clients.ClientRefs())
        st.session_state[CLIENT_REFS_KEY] = kept
    return kept[1]


def breaks_links() -> bool:
    """Return whether this chat is a coach's, whose answers are shown with links broken."""
    # client_refs() keeps the key for a coach this run works out. A run that cannot (the store
    # failed, or the account was deleted in another tab) reads as a guest's but still shows the
    # coach's earlier answers, which may word a client's messages (T11.6a): the key the chat
    # still holds keeps their links broken. Only new_chat() and clear_session() drop it, each
    # with the answers.
    client_refs()
    return CLIENT_REFS_KEY in st.session_state


def with_client_names(text: str) -> str:
    """Return the model's text with each client reference shown as the client's display name."""
    if not breaks_links():
        return text
    # A coach's chat may hold a client's messages (T11.6a), text a third party wrote: no link,
    # image, autolink or LaTeX is shown, so a click or a load can never carry another client's
    # data to an outside host. Bold, lists and headings stay.
    text = tables.dollars(recipes.unlinked_markdown(text))
    refs = client_refs()
    if refs is None:
        # The coach is not worked out in this run: the references stay, with no name.
        return text
    # A display name is a user's own text: shown as written, never as Markdown or a link.
    return coach_clients.name_references(text, refs.names(), tables.one_line)


def coach_clients_for_turn() -> coach_clients.CoachClients | None:
    """Return what a coach's client tools need for one turn; None for anyone else (T9.17)."""
    user_id = coach_id()
    refs = client_refs()
    if user_id is None or refs is None:
        return None
    path = account.store_path()
    return coach_clients.CoachClients(
        coach_id=user_id,
        open_store=lambda: accounts.open_store(path),
        refs=refs,
        today=accounts.today,
    )


def show_left_out(result: turns.TurnResult) -> None:
    """Say how many of a client's messages the guards kept from the AI, and where to read them."""
    # Written by the page from the tool results, never left to the model (T11.6a): a left-out
    # message may be about an injury the coach must read.
    count = sum(client_thread.left_out(run.result) for run in result.tool_runs)
    if count:
        st.warning(t("coach_ai.left_out", count=count), icon=":material/visibility_off:")


def show_result(result: turns.TurnResult, turn: int) -> None:
    """Show a turn's answer with its sources and tool results, or its fixed message."""
    if result.kind == "rejected":
        st.warning(fixed_text(result), icon=":material/block:")
    elif result.kind == "guardrail":
        # A refusal or a pointer to a professional (AC-12), not an error.
        st.info(fixed_text(result), icon=":material/health_and_safety:")
        # A program caught after a thread read keeps its tool runs (T11.6a).
        show_left_out(result)
    elif result.kind == "error":
        st.error(fixed_text(result), icon=":material/error:")
    elif result.kind == "memory":
        # A coach's turn that only proposed a preference, or said why it could not (T9.7).
        st.info(fixed_text(result), icon=":material/bookmark:")
        show_left_out(result)
    else:
        # Model output as Markdown, never with unsafe_allow_html (docs/SECURITY.md).
        st.markdown(fixed_text(result))
        show_left_out(result)
        if result.not_remembered:
            # The chat's memory did not keep it (T10.1); the answer already read stays shown.
            st.caption(t("ask.not_remembered"))
        if result.sources:
            with st.expander(
                t("sources.count", count=len(result.sources)), icon=":material/menu_book:"
            ):
                for index, card in enumerate(result.sources):
                    sources.card(card, f"{turn}_{index}")
        if result.tool_runs:
            refs = client_refs()
            names = refs.names() if refs is not None else None
            tool_results.show_tool_runs(result.tool_runs, turn, names)


def names_read(result: turns.TurnResult) -> list[tuple[str, str]]:
    """Return each word the turn read as a client, with the display name the page shows for it."""
    refs = client_refs()
    names = refs.names() if refs is not None else {}
    return [
        (read.word, names[read.reference]) for read in result.names_read if read.reference in names
    ]


def show_names_read(read: list[tuple[str, str]]) -> None:
    """Show one line per word the chat read as a client, written by the page, never the model."""
    # The coach's own word and a user's display name, each escaped on one line with links broken.
    for word, name in read:
        st.caption(t("ask.read_as", word=tables.one_line(word), name=tables.one_line(name)))


def show_note(code: str) -> None:
    """Show the fixed line that follows the coach's answer to a proposal, in the language now."""
    if code == "memory.saved":
        st.success(t(code), icon=":material/bookmark_added:")
    elif code == "memory.failed":
        st.error(t(code), icon=":material/error:")
    else:
        st.info(t(code), icon=":material/bookmark_remove:")


def show_message(message: dict, turn: int) -> None:
    """Show one message of the chat history; `turn` is its place, for unique widget keys."""
    if message["role"] == "note":
        with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
            show_note(message["code"])
        return
    if message["role"] == "user":
        with st.chat_message("user"):
            # Plain text: the user's own words are shown as typed, not read as Markdown. A coach's
            # question keeps the names typed; the model got the chat's references (T11.24).
            st.text(message["text"])
            show_names_read(message.get("read", []))
        return
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        show_steps(message["result"])
        show_result(message["result"], turn)
        usage_view.caption(message.get("usage"))


def coach_id() -> str | None:
    """Return the session's user ID if they are a coach (the only role with long-term memory)."""
    user = account.current_user()
    return user["id"] if user is not None and user["role"] == "coach" else None


def coach_memory() -> preferences.CoachMemory | None:
    """Read a coach's client names and saved preferences for one turn; None for anyone else."""
    user_id = coach_id()
    if user_id is None:
        return None
    try:
        with accounts.open_store(account.store_path()) as conn:
            return preferences.load(conn, user_id)
    except accounts.StoreUnavailable, NotFound:
        # The turn runs without the tool and <memories>; nothing is proposed without the names.
        return None


def _save(text: str) -> preferences.PreferenceCheck:
    """Check a preference against the coach's clients again and save it for the coach."""
    user_id = coach_id()
    if user_id is None:
        raise NotFound
    with accounts.open_store(account.store_path()) as conn:
        return preferences.save(conn, user_id, text)


def _note(code: str) -> None:
    """Add the fixed line about the coach's answer to the chat history."""
    st.session_state["messages"].append({"role": "note", "code": code})


def _open_edit() -> None:
    """Open the card's Edit field."""
    st.session_state[EDITING_KEY] = True


def _close_edit() -> None:
    """Close the card's Edit field and forget its text and refusal."""
    for key in (EDITING_KEY, EDIT_TEXT_KEY, EDIT_REFUSED_KEY):
        st.session_state.pop(key, None)


def decide(choice: str, text: str | None) -> None:
    """Resume the conversation with the coach's answer and add the line that says what happened."""
    _close_edit()
    try:
        outcome = st.session_state["conversation"].decide(choice, text, _save)
    except accounts.StoreUnavailable, NotFound:
        # The proposal is answered and nothing was written (the store is down, or the account
        # was deleted in another tab).
        _note("memory.failed")
        return
    if outcome is not None:
        _note(f"memory.{outcome}")


def save_proposal(text: str) -> None:
    """Save the proposed text as it was shown."""
    decide("save", text)


def save_edited() -> None:
    """Check the edited text before resuming; a refused edit keeps the card with the reason."""
    text = st.session_state.get(EDIT_TEXT_KEY)
    memory = coach_memory()
    names = memory.client_names if memory is not None else ()
    checked = preferences.check_preference(text, names)
    if not checked.allowed:
        st.session_state[EDIT_REFUSED_KEY] = checked.code
        return
    # Checked again at the save, against the names read then (src/agent/memory.py).
    decide("save", checked.text)


def discard_proposal() -> None:
    """Discard the proposal: nothing is written."""
    decide("discard", None)


def proposal_card(text: str) -> None:
    """Show the proposed preference with Save, Edit and Discard and the note on what it may hold."""
    with st.container(border=True, key="memory_card"):
        # The text is the model's: shown as written, never read as Markdown (docs/SECURITY.md).
        # Escaped on one line with every link broken: a proposal may word a client's message.
        st.markdown(t("memory.remember", text=tables.one_line(text)))
        st.caption(t("memory.note"))
        if st.session_state.get(EDITING_KEY):
            st.text_area(
                t("memory.edit_label"),
                value=text,
                max_chars=config.PREFERENCE_MAX_CHARS,
                key=EDIT_TEXT_KEY,
            )
            refused = st.session_state.get(EDIT_REFUSED_KEY)
            if refused is not None:
                st.warning(t(f"memory.refused.{refused}"), icon=":material/block:")
            save = cancel = st.container(horizontal=True, gap="small")
            save.button(
                t("memory.save_edited"),
                key="memory_save_edited",
                icon=":material/bookmark_added:",
                type="primary",
                on_click=save_edited,
            )
            cancel.button(t("memory.cancel_edit"), key="memory_cancel_edit", on_click=_close_edit)
            return
        save = edit = discard = st.container(horizontal=True, gap="small")
        save.button(
            t("memory.save"),
            key="memory_save",
            icon=":material/bookmark_added:",
            type="primary",
            on_click=save_proposal,
            args=(text,),
        )
        edit.button(
            t("memory.edit"),
            key="memory_edit",
            icon=":material/edit:",
            on_click=_open_edit,
        )
        discard.button(
            t("memory.discard"),
            key="memory_discard",
            icon=":material/bookmark_remove:",
            on_click=discard_proposal,
        )


def pending_proposal() -> str | None:
    """Return the proposal waiting for the session's coach, or None."""
    if coach_id() is None:
        return None
    return st.session_state["conversation"].pending()


def run_turn(question: str, turn: int, asked: dict | None = None) -> None:
    """Run one chat turn: steps in a status box, the answer as it streams in, then the result."""
    # asked: the question's message in the history, which keeps the names the turn read (T11.24).
    # Over the status box: the logo while the turn runs, and its wobble if the turn failed (T11.27).
    logo_slot = st.empty()
    with logo_slot:
        brand_motion.show("working", LOGO_KEY)
    status = st.status(f":shimmer[{step_label(turns.Step.CHECK)}]", type="compact")
    # Below the status: the answer while it streams, replaced by the full result at the end.
    answer_slot = st.empty()
    # Under the answer: the turn's tokens and cost, once it is priced (T5.1).
    usage_slot = st.empty()
    boxes = []

    def on_step(step: turns.Step) -> None:
        """Close the previous step and show the one starting now (core 5, AC-10)."""
        if boxes:
            boxes[-1].update(state="complete")
        with status:
            boxes.append(step_box(step, "running"))
        status.update(label=f":shimmer[{step_label(step)}]")

    def show_text(text: str) -> None:
        """Show the answer so far, so the user reads it while the model is still writing."""
        # Model output as Markdown, never with unsafe_allow_html (docs/SECURITY.md); a client's
        # reference shows as their name (T9.17).
        answer_slot.markdown(with_client_names(text))

    # The model sends its answer in fast bursts; reveal it at a steady, readable pace.
    on_text = turns.PacedWriter(show_text, config.ANSWER_WORDS_PER_SECOND)
    memory = coach_memory()

    deps = turns.TurnDeps(
        # A coach's chat may read a client's thread (T11.6a), so its model is pinned to the
        # provider consent (b) names; a guest's chat is not.
        chat_model=resources.coach_chat_model if coach_id() is not None else resources.chat_model,
        translation_model=resources.translation_model,
        open_index=resources.index,
        keyword_index=resources.keyword_index,
        manifest=resources.manifest(),
        # Only the prices already read, so the turn's log line never waits for the network.
        prices=usage.PRICES.peek,
        # The USDA FoodData Central API for foods the table lacks (T9.9); None without the key.
        # Read each turn, so a key added to the secrets works without a restart.
        food_api=fdc.build_food_api(),
        # A coach's client names and saved preferences (T9.7); None for a guest.
        coach=memory,
        # A coach's client tools and this chat's references (T9.17); None for a guest. Offered
        # only with the coach's part of the prompt, which explains them: when the store fails and
        # the coach's memory cannot be read, the turn has neither.
        clients=coach_clients_for_turn() if memory is not None else None,
    )
    result = turns.run_turn(
        question,
        account.limiter(),
        deps=deps,
        # The answer is written in the language chosen in the sidebar when the question is asked
        # (T7.2); the question's own language does not change it.
        language=lang(),
        # The energy tools read the session's profile; the model cannot change it.
        user=st.session_state.get("profile"),
        # The session's own memory: the turn sees this chat's earlier questions and answers (T9.4).
        conversation=st.session_state["conversation"],
        callbacks=turns.TurnCallbacks(on_step=on_step, on_text=on_text),
    )
    if result.index_not_ready:
        # Open the index again on the next turn, e.g. once the owner has rebuilt it.
        resources.forget_index()
    state = final_state(result)
    if boxes:
        boxes[-1].update(state=state)
    status.update(label=status_label(result), state=state)
    if plays_error(result):
        with logo_slot:
            brand_motion.show("error", f"{LOGO_KEY}_error")
    else:
        logo_slot.empty()
    with answer_slot.container():
        show_result(result, turn)
    if asked is not None:
        # Kept with the question, so its lines stay after a rerun and follow the language.
        asked["read"] = names_read(result)
    # In the history before the price read: a click during that network call reruns the script,
    # which would otherwise drop the answer from the chat.
    message = {"role": "assistant", "result": result, "usage": None}
    st.session_state["messages"].append(message)
    # Priced once, after the answer is shown, when the turn ends: a rerun shows the stored cost
    # and makes no network call. Its own slot, as a slot drawn twice in one run keeps stale parts.
    message["usage"] = usage_view.price(result)
    with usage_slot.container():
        usage_view.caption(message["usage"])


def new_chat() -> None:
    """Forget the conversation and clear the chat, so the summary and the cost start again."""
    # The old thread is deleted from the session's checkpointer (T9.4, AC-31); the rate limit is
    # kept, so a new chat is no way around it.
    st.session_state["conversation"].new_chat()
    st.session_state["messages"].clear()
    # A pending proposal went with the thread (T9.7), and its Edit field goes with it.
    _close_edit()
    # The client references go with the chat (T9.17): the next chat lists the clients again.
    st.session_state.pop(CLIENT_REFS_KEY, None)


def tab() -> None:
    """Show the chat: the history, then the input; a new question runs one turn."""
    history = st.session_state["messages"]
    # Filled once, after a new question's turn, so the button is on as soon as the chat has one.
    button_slot = st.empty()
    box = st.container(height=config.CHAT_HEIGHT_PX)
    with box:
        invitation = st.empty()
        if not history:
            invitation.caption(t("ask.invitation"))
        for turn, message in enumerate(history):
            show_message(message, turn)
    pending = pending_proposal()
    if pending is not None:
        # Locked until the coach answers the proposal (T9.7). Streamlit ignores what a disabled
        # widget sends, so no question reaches a paused conversation from here (should one come
        # all the same, Conversation.run() discards the proposal first).
        st.caption(t("memory.locked"))
    public_demo.replay_note()
    question = st.chat_input(t("ask.placeholder"), key="chat_input", disabled=pending is not None)
    if not question and not history:
        # The public demo's recorded questions, each the first of a new chat as it was recorded.
        question = public_demo.recorded_question()
    if question:
        invitation.empty()
        asked = {"role": "user", "text": question}
        history.append(asked)
        with box:
            with st.chat_message("user"):
                st.text(question)
                # Filled once the turn has read the names, under the question (T11.24).
                read_slot = st.empty()
            # Only the answer written in this run fades in, with its status box from the turn's
            # start; the same message drawn again on a later run has no such key (T11.27).
            with (
                st.container(key=f"{FADE_KEY_PREFIX}{len(history)}"),
                st.chat_message("assistant", avatar=ASSISTANT_AVATAR),
            ):
                run_turn(question, len(history), asked)
            with read_slot.container():
                show_names_read(asked.get("read", []))
        if pending_proposal() is not None:
            # Drawn again at once, so the chat input is locked while the card waits (the turn's
            # result and its cost are in the history already, and the input was drawn before it).
            st.rerun()
    if pending is not None:
        # Under the last message: the answer of the turn that proposed it.
        with box, st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
            proposal_card(pending)
    button_slot.button(
        t("ask.new_chat"),
        key="new_chat",
        icon=":material/add_comment:",
        help=t("ask.new_chat_help"),
        on_click=new_chat,
        disabled=not history,
    )
