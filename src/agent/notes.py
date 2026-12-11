"""A coach's note drafts about one client, as a fixed LangGraph workflow (T11.16, D31).

draft -> decide (interrupt) -> save -> (decide again | end). Each step is fixed and the workflow has
no tools, so no other client's data can reach it: the model reads one client's own messages and
proposes notes; the guards, the reads, the checks and the writes are code, and the coach decides
each card before anything is stored (D17's human-in-the-loop pattern, D26's shape).

- **draft** runs only when the coach pressed the button. It reads the client's own messages of the
  last `config.NOTE_DRAFT_DAYS` days through `messages.client_messages_for_notes()`, which checks in
  the read's own transaction that the coach's relationship with the client is active and the
  client's consent (e) holds under the current text; without them, or with no message, it ends with
  `nothing`, the one neutral outcome, so the page never tells the coach which. Each message passes
  the guards (a refused one is left out and counted for the page). Right before the one model call
  consent (e) is checked again; the reply, read with structured output, becomes cards in code
  (`src/note_drafting.py`: a note failing a check is dropped and counted). The messages' text
  never enters the run's state: it is read, sent and dropped inside this node, and a card keeps
  only the IDs of the messages it comes from.
- **decide** pauses with `interrupt()` on the cards; the coach's approve, edit or reject of every
  card resumes it.
- **save** stores the approved and edited notes, each through `notes.add_client_note()`, which
  checks the relationship and consent (e) again in its own transaction and writes the audit row,
  all in one step; an edit the checks refuse pauses again with its code, and nothing is stored.

The run is checkpointed in the session's memory only (`InMemorySaver`), as a draft is not data
until it is approved: a draft the coach leaves is never stored. A model error ends the run with no
card; the error is logged as a diagnostic and the page shows a fixed message.
"""

import dataclasses
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from src import account, chat, client_notes, config, llm, note_drafting, tracing
from src.store import notes, users
from src.store.access import NotFound

logger = logging.getLogger(__name__)

# How a run ended, or that it waits for the coach; the page shows a fixed text for each.
Outcome = Literal["pending", "saved", "nothing", "not_found", "error"]
_RUN_ERRORS = (llm.LLMError, config.MissingAPIKeyError)
_SETUP_CODES: dict[type, str] = {
    config.SecretsFileError: "key.secrets_file",
    config.MissingAPIKeyError: "key.missing",
}


class NoteState(TypedDict, total=False):
    """A run's state, in the session's memory: IDs, the cards, counts, the outcome."""

    coach_id: str
    client_id: str
    # The proposed cards ({topic, text, message_ids}): drafts, kept only while the run waits.
    cards: list[dict]
    decision: list | None
    # Why the last decision could not be saved (a note_drafting code); the cards ask again.
    error: str | None
    messages_read: int
    left_out: int
    dropped: dict[str, int]
    saved: int
    outcome: Outcome


@dataclass(frozen=True)
class NoteContext:
    """What the nodes use but never keep in state: the store file, the model, the prompt."""

    store_path: Path
    # The owner's instruction (O25) as read once for this run; its version goes on the trace.
    prompt: chat.Prompt
    # The version of consent (e)'s text now; a consent to another is none.
    consent_version: str = field(default_factory=client_notes.version)
    # Called only right before the model call, after the guards and the consent checks passed.
    chat_model: Callable[[], BaseChatModel] = field(default=lambda: note_drafting.build_model())
    # The moment the run counts as now (UTC); None for the real time. Tests set it.
    now: datetime | None = None
    # The ID of the run or decision in progress, for its log lines; set by NoteDrafter.
    turn_id: str = ""


@dataclass(frozen=True)
class RunResult:
    """How a run or decision ended (or waits), the cards to show while it waits, and its counts."""

    outcome: Outcome
    cards: tuple[dict, ...] = ()
    # A refused edit's code (a note_drafting code), while the cards wait again.
    error: str | None = None
    messages_read: int = 0
    left_out: int = 0
    dropped: Mapping[str, int] = field(default_factory=dict)
    saved: int = 0
    error_code: str | None = None


def _names(context: NoteContext, coach_id: str, client_id: str) -> list[str]:
    """Return the display names a note must not hold: the coach, and every client of any time."""
    with account.open_store(context.store_path) as conn:
        found = [row["other_name"] for row in users.list_relationships(conn, coach_id)]
        own = users.find_user(conn, coach_id)
    return [*found, *([own["display_name"]] if own else [])]


def draft(state: NoteState, runtime: Runtime[NoteContext]) -> dict[str, Any]:
    """Read and guard the client's messages, call the model once and turn its reply into cards."""
    context = runtime.context
    coach_id, client_id = state["coach_id"], state["client_id"]
    now = context.now or note_drafting.now()
    kept, left_out = note_drafting.read(context.store_path, coach_id, client_id, now)
    update: dict[str, Any] = {"left_out": left_out, "messages_read": len(kept)}
    if not kept:
        return {**update, "outcome": "nothing"}
    with account.open_store(context.store_path) as conn:
        still_open = notes.is_open(conn, coach_id, client_id, context.consent_version)
    if not still_open:
        return {"outcome": "nothing", "left_out": 0, "messages_read": 0}
    try:
        names = _names(context, coach_id, client_id)
    except NotFound:
        return {"outcome": "nothing", "left_out": 0, "messages_read": 0}
    structured = context.chat_model().with_structured_output(
        note_drafting.NoteDrafts, method="json_schema", include_raw=True
    )
    with llm.mapped_errors():
        reply = structured.invoke(note_drafting.build_messages(context.prompt.text, kept))
    if not isinstance(reply, Mapping):
        raise llm.InvalidReplyError(diagnostic="note draft off the schema")
    parsed = reply.get("parsed")
    if reply.get("parsing_error") is not None or not isinstance(parsed, note_drafting.NoteDrafts):
        raise llm.InvalidReplyError(diagnostic="note draft off the schema")
    cards, dropped = note_drafting.cards_from(parsed, kept, names)
    update["dropped"] = dropped
    if not cards:
        return {**update, "outcome": "nothing"}
    return {**update, "cards": cards, "error": None}


def decide(state: NoteState) -> dict[str, Any]:
    """Pause for the coach's decision on every card (approve, edit or reject)."""
    answer = interrupt({"cards": state["cards"], "error": state.get("error")})
    decisions = answer.get("decisions") if isinstance(answer, Mapping) else None
    return {"decision": decisions if isinstance(decisions, list) else []}


def save(state: NoteState, runtime: Runtime[NoteContext]) -> dict[str, Any]:
    """Store the approved and edited notes in one step; a refused edit asks again."""
    context = runtime.context
    try:
        names = _names(context, state["coach_id"], state["client_id"])
    except NotFound:
        return {"outcome": "not_found", "cards": [], "decision": None}
    chosen = note_drafting.decided_notes(state["cards"], state["decision"], names)
    if isinstance(chosen, str):
        return {"error": chosen, "decision": None}
    try:
        with account.open_store(context.store_path) as conn:
            for note in chosen:
                notes.add_client_note(
                    conn,
                    state["coach_id"],
                    state["client_id"],
                    note["topic"],
                    note["text"],
                    context.consent_version,
                    prompt_version=context.prompt.version,
                )
    except NotFound:
        # Consent (e) was withdrawn or the relationship ended while the cards waited: no note.
        return {"outcome": "not_found", "cards": [], "decision": None}
    return {"outcome": "saved", "saved": len(chosen), "cards": [], "decision": None, "error": None}


def after_draft(state: NoteState) -> str:
    """Pause on the cards, or end."""
    return "decide" if state.get("cards") and not state.get("outcome") else END


def after_save(state: NoteState) -> str:
    """Ask again after a decision the checks refused, else end."""
    return END if state.get("outcome") else "decide"


def _builder() -> StateGraph:
    """Return the workflow's graph before it is compiled."""
    builder = StateGraph(NoteState, context_schema=NoteContext)
    builder.add_node("draft", draft)
    builder.add_node("decide", decide)
    builder.add_node("save", save)
    builder.add_edge(START, "draft")
    builder.add_conditional_edges("draft", after_draft, ["decide", END])
    builder.add_edge("decide", "save")
    builder.add_conditional_edges("save", after_save, ["decide", END])
    return builder


def mermaid() -> str:
    """Return the workflow's diagram in Mermaid, for the docs."""
    return _builder().compile().get_graph().draw_mermaid()


class NoteDrafter:
    """One browser session's note drafts: its own InMemorySaver, graph and current run."""

    def __init__(self) -> None:
        """Start with no run; each press of the button starts a new thread."""
        self.checkpointer = InMemorySaver()
        self.graph = _builder().compile(checkpointer=self.checkpointer)
        self.thread_id: str | None = None
        # The client the run is about and the instruction it started with.
        self.client_id: str | None = None
        self.prompt: chat.Prompt | None = None

    def _config(self, turn_id: str) -> RunnableConfig:
        """Return the run's config: its thread, the turn_id and prompt version, the step limit."""
        prompts = {tracing.PROMPT_NOTES_KEY: self.prompt.version} if self.prompt else {}
        return {
            "configurable": {"thread_id": self.thread_id},
            "metadata": tracing.run_metadata(turn_id, prompts),
            "recursion_limit": config.NOTE_MAX_STEPS,
        }

    def _result(self, turn_id: str) -> RunResult:
        """Return where the run stands: waiting on the cards, or how it ended."""
        snapshot = self.graph.get_state(self._config(turn_id))
        values = snapshot.values
        counts = {
            "messages_read": values.get("messages_read", 0),
            "left_out": values.get("left_out", 0),
            "dropped": values.get("dropped", {}),
        }
        for paused in snapshot.interrupts:
            found = paused.value
            return RunResult(
                outcome="pending",
                cards=tuple(found["cards"]),
                error=found.get("error"),
                **counts,
            )
        return RunResult(
            outcome=values.get("outcome") or "nothing", saved=values.get("saved", 0), **counts
        )

    def _run(self, update: object, context: NoteContext, kind: str) -> RunResult:
        """Invoke the graph with a start or a resume; a model error ends the run with no card."""
        turn_id = str(uuid.uuid4())
        context = dataclasses.replace(context, turn_id=turn_id)
        try:
            self.graph.invoke(update, self._config(turn_id), context=context)
        except (*_RUN_ERRORS, account.StoreUnavailable) as exc:
            self._forget()
            if isinstance(exc, account.StoreUnavailable):
                result = RunResult(outcome="error", error_code="account.store_unavailable")
            else:
                result = _failed(exc, turn_id)
            _log(result, turn_id, kind, self.prompt.version if self.prompt else None)
            return result
        result = self._result(turn_id)
        if result.outcome != "pending":
            self._forget()
        _log(result, turn_id, kind, self.prompt.version if self.prompt else None)
        return result

    def _forget(self) -> None:
        """Delete the current run's checkpoints (the cards among them) from memory."""
        if self.thread_id is not None:
            self.checkpointer.delete_thread(self.thread_id)
        self.thread_id = None
        self.client_id = None

    def start(self, context: NoteContext, *, coach_id: str, client_id: str) -> RunResult:
        """Start a run on the coach's press: up to the cards to decide on, or its end."""
        self._forget()
        self.thread_id = str(uuid.uuid4())
        self.client_id = client_id
        self.prompt = context.prompt
        start: NoteState = {"coach_id": coach_id, "client_id": client_id}
        return self._run(start, context, "run")

    def pending(self) -> RunResult | None:
        """Return the cards the run waits on, or None when no run waits."""
        if self.thread_id is None:
            return None
        result = self._result("")
        return result if result.outcome == "pending" else None

    def decide(self, context: NoteContext, decisions: list[dict]) -> RunResult:
        """Resume the waiting run with one decision per card."""
        if self.pending() is None:
            return RunResult(outcome="nothing")
        if self.prompt is not None:
            context = dataclasses.replace(context, prompt=self.prompt)
        resume = Command(resume={"decisions": decisions})
        return self._run(resume, context, "decision")

    def drop(self) -> None:
        """Forget the run and its cards at once (the coach left the client's page)."""
        self._forget()


def _failed(exc: Exception, turn_id: str) -> RunResult:
    """Log a failed run by its codes only and return the error outcome with the message's key."""
    code = getattr(exc, "code", None) or _SETUP_CODES.get(type(exc), "llm.error")
    logger.warning(
        "llm_error",
        extra={
            "turn_id": turn_id,
            "kind": "note_draft",
            "code": code,
            "status_code": getattr(exc, "status_code", None),
            "diagnostic": getattr(exc, "diagnostic", None) or llm.error_diagnostic(exc),
        },
    )
    return RunResult(outcome="error", error_code=code)


def _log(result: RunResult, turn_id: str, kind: str, prompt_version: str | None) -> None:
    """Write one line per run or decision: its ID, outcome, check code and counts, never a value."""
    logger.info(
        "note_draft",
        extra={
            "turn_id": turn_id,
            "kind": kind,
            "code": result.outcome,
            "checks": [result.error] if result.outcome == "pending" and result.error else [],
            "messages_read": result.messages_read,
            "refused": result.left_out,
            "cards": len(result.cards),
            "dropped": sum(result.dropped.values()),
            "logged": result.saved,
            tracing.PROMPT_NOTES_KEY: prompt_version,
        },
    )
