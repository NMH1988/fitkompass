"""A coach's reply draft from one client's thread, as a fixed LangGraph workflow (T11.6b, D30).

draft -> decide (interrupt) -> finish -> (decide again | end). Each step is fixed and the workflow
has no tools, so no other client's data can reach it: the model reads one thread and writes one
reply; the guards, the reads and the checks are code, and the coach decides before anything is
sent (D17's human-in-the-loop pattern, D26's shape).

- **draft** runs only when the coach pressed the button. It runs the coach's optional note through
  the input guard and the domain guardrails (a refused note makes no read and no call), then reads
  the thread's messages of the last `config.REPLY_DAYS` days through
  `messages.thread_for_coach_ai()`, which checks in the read's own transaction that the coach's
  relationship with the client is active and the client's consent (b) has its `reply` use on under
  the current text; without them, or with no message of the client to answer, it ends with
  `nothing`, the one neutral outcome, so the page never tells the coach which. Each message passes
  the guards (`client_thread.guarded_messages()`: a refused one is left out and counted for the
  page). Right before the one model call the use is checked again; the reply, read with structured
  output, passes `reply_drafting.check_reply()`, else the run ends with `refused` and its code.
  The thread's text never enters the run's state: it is read, sent and dropped inside this node.
  While a client message the guards refused is still unanswered (after the coach's last message),
  the run ends `answer_yourself` (or `answer_pain`, when every such message is about pain or an
  injury) with no model call, so no draft answers around a message the model never saw.
- **decide** pauses with `interrupt()` on the draft; the coach's approve, edit or discard
  resumes it.
- **finish** ends a discard with nothing kept; an approve or an edit passes the same checks again
  (an edit failing one pauses again with its code), and the run ends `approved` with the text the
  page hands to the chat socket with its approval mark (`src/realtime/approvals.py`). A draft
  already shown may still be sent after the `reply` use goes off: the reply is the coach's own
  message in a thread that already holds what it answers.

The run is checkpointed in the session's memory only (`InMemorySaver`), as a draft is not data
until it is sent: a draft not sent is never stored. A model error ends the run with no draft; the
error is logged as a diagnostic and the page shows a fixed message.
"""

import dataclasses
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from src import account, chat, coach_thread, config, llm, reply_drafting, tracing
from src.store import messages, users
from src.store.access import NotFound
from src.tools import client_thread

logger = logging.getLogger(__name__)

# How a run ended, or that it waits for the coach; the page shows a fixed text for each.
Outcome = Literal[
    "pending",
    "approved",
    "discarded",
    "nothing",
    "answer_yourself",
    "answer_pain",
    "refused",
    "note_refused",
    "not_found",
    "error",
]
Action = Literal["approve", "edit", "discard"]
ACTIONS: tuple[str, ...] = ("approve", "edit", "discard")
_RUN_ERRORS = (llm.LLMError, config.MissingAPIKeyError)
_SETUP_CODES: dict[type, str] = {
    config.SecretsFileError: "key.secrets_file",
    config.MissingAPIKeyError: "key.missing",
}


class ReplyState(TypedDict, total=False):
    """A run's state, in the session's memory: IDs, the note, the draft, counts, the outcome."""

    coach_id: str
    client_id: str
    language: str
    # The coach's note, until the draft node has read it; never kept past that node.
    note: str | None
    draft: str | None
    decision: dict | None
    # Why the last draft or edit cannot be sent with the label (a reply_drafting.REFUSALS code),
    # or the guard's code of a refused note.
    error: str | None
    approved: str | None
    messages_read: int
    left_out: int
    outcome: Outcome


@dataclass(frozen=True)
class ReplyContext:
    """What the nodes use but never keep in state: the store file, the model, the prompt."""

    store_path: Path
    # The owner's instruction (O21) as read once for this run; its version goes on the trace.
    prompt: chat.Prompt
    # The version of consent (b)'s `reply` text now; a consent to another is none.
    consent_version: str = field(
        default_factory=lambda: coach_thread.use_version(reply_drafting.USE)
    )
    # Called only right before the model call, after the guards and the consent checks passed.
    chat_model: Callable[[], BaseChatModel] = field(default=lambda: coach_thread.build_chat_model())
    # The moment the run counts as now (UTC); None for the real time. Tests set it.
    now: datetime | None = None
    # The ID of the run or decision in progress, for its log lines; set by Replier for each one.
    turn_id: str = ""


@dataclass(frozen=True)
class RunResult:
    """How a run or decision ended (or waits), the draft to show while it waits, and its counts."""

    outcome: Outcome
    draft: str | None = None
    # A refused draft's or edit's code, or the guard's code of a refused note.
    error: str | None = None
    # The text to send, once the coach approved it.
    approved: str | None = None
    messages_read: int = 0
    left_out: int = 0
    error_code: str | None = None


def _other_names(conn, coach_id: str, client_id: str) -> list[str]:
    """Return the display names of the coach's other clients, of any relationship."""
    return [
        row["other_name"]
        for row in users.list_relationships(conn, coach_id)
        if row["other_id"] != client_id
    ]


def _is_open(runtime: Runtime[ReplyContext], coach_id: str, client_id: str) -> bool:
    """Return whether the client's `reply` use holds now, read from the store before a call."""
    with account.open_store(runtime.context.store_path) as conn:
        return messages.is_open_for_coach_ai(
            conn, coach_id, client_id, reply_drafting.USE, runtime.context.consent_version
        )


def draft(state: ReplyState, runtime: Runtime[ReplyContext]) -> dict[str, Any]:
    """Guard the note, read and guard the thread, call the model once and check its reply."""
    context = runtime.context
    coach_id, client_id = state["coach_id"], state["client_id"]
    note = reply_drafting.check_note(state.get("note"))
    if note is not None and not note.allowed:
        # Refused (an injection, or a guardrail topic): no read and no model call.
        logger.info(
            "guard_rejected",
            extra={"turn_id": context.turn_id, "reason": note.reason, "code": note.code},
        )
        return {"outcome": "note_refused", "error": note.code, "note": None}
    if note is not None:
        try:
            with account.open_store(context.store_path) as conn:
                names = [row["other_name"] for row in users.list_relationships(conn, coach_id)]
        except NotFound:
            return {"outcome": "nothing", "note": None}
        if reply_drafting.note_names_a_client(note.text, names):
            # A client's name, this one's or another's: no read and no model call.
            return {"outcome": "note_refused", "error": "replies.note_name", "note": None}
    now = context.now or datetime.now(UTC)
    try:
        with account.open_store(context.store_path) as conn:
            rows = messages.thread_for_coach_ai(
                conn,
                coach_id,
                client_id,
                reply_drafting.USE,
                context.consent_version,
                start=now - timedelta(days=config.REPLY_DAYS),
                # The end is exclusive: a message sent in this very second is read too.
                end=now + timedelta(seconds=1),
                limit=config.THREAD_MESSAGES_TO_MODEL + 1,
            )
            others = _other_names(conn, coach_id, client_id)
    except NotFound:
        # No consent (b) with the use on, an older text, an ended relationship: the neutral line.
        return {"outcome": "nothing", "note": None}
    kept, left_out, _ = client_thread.guarded_messages(rows, client_id)
    update: dict[str, Any] = {"note": None, "left_out": left_out, "messages_read": len(kept)}
    refused = reply_drafting.unanswered_left_out(rows, client_id)
    if refused:
        # The client wrote something the guards keep from the model and the coach has not
        # answered since: a draft that cannot see it would answer around it, so the coach
        # replies themself and no model is called. Pain gets its own outcome: only then does
        # the page offer its fixed text.
        outcome = "answer_pain" if reply_drafting.is_about_pain(refused) else "answer_yourself"
        return {**update, "outcome": outcome}
    if not any(message.side == "client" for message in kept):
        # Nothing of the client's to answer (or every message of theirs left out by the guards).
        return {**update, "outcome": "nothing"}
    if not _is_open(runtime, coach_id, client_id):
        return {"outcome": "nothing", "note": None, "left_out": 0, "messages_read": 0}
    model = context.chat_model()
    structured = model.with_structured_output(
        reply_drafting.ReplyDraft, method="json_schema", include_raw=True
    )
    with llm.mapped_errors():
        reply = structured.invoke(
            reply_drafting.build_messages(
                context.prompt.text,
                kept,
                note.text if note is not None else None,
                state.get("language", "en"),
            )
        )
    if not isinstance(reply, Mapping):
        raise llm.InvalidReplyError(diagnostic="reply draft off the schema")
    parsed = reply.get("parsed")
    if reply.get("parsing_error") is not None or not isinstance(parsed, reply_drafting.ReplyDraft):
        raise llm.InvalidReplyError(diagnostic="reply draft off the schema")
    text = reply_drafting.cleaned(parsed.reply)
    code = reply_drafting.check_reply(text, others)
    if code is not None:
        return {**update, "outcome": "refused", "error": code}
    return {**update, "draft": text, "error": None}


def decide(state: ReplyState) -> dict[str, Any]:
    """Pause for the coach's decision on the draft: approve, edit or discard."""
    answer = interrupt({"draft": state["draft"], "error": state.get("error")})
    return {"decision": answer if isinstance(answer, Mapping) else {}}


def finish(state: ReplyState, runtime: Runtime[ReplyContext]) -> dict[str, Any]:
    """End a discard; check an approved or edited text again and end with it, else ask again."""
    decision = state.get("decision") or {}
    action = decision.get("action")
    if action == "discard":
        return {"outcome": "discarded", "draft": None, "decision": None}
    if action not in ("approve", "edit"):
        return {"error": "empty", "decision": None}
    text = state["draft"] if action == "approve" else decision.get("text")
    if not isinstance(text, str):
        return {"error": "empty", "decision": None}
    text = reply_drafting.cleaned(text)
    try:
        with account.open_store(runtime.context.store_path) as conn:
            others = _other_names(conn, state["coach_id"], state["client_id"])
    except NotFound:
        return {"outcome": "not_found", "draft": None, "decision": None}
    # The same checks as the model's draft: the sent message carries the AI label either way.
    code = reply_drafting.check_reply(text, others)
    if code is not None:
        return {"error": code, "decision": None}
    return {"outcome": "approved", "approved": text, "draft": None, "decision": None, "error": None}


def after_draft(state: ReplyState) -> str:
    """Pause on the draft, or end."""
    return "decide" if state.get("draft") and not state.get("outcome") else END


def after_finish(state: ReplyState) -> str:
    """Ask again after an edit the checks refused, else end."""
    return END if state.get("outcome") else "decide"


def _builder() -> StateGraph:
    """Return the workflow's graph before it is compiled."""
    builder = StateGraph(ReplyState, context_schema=ReplyContext)
    builder.add_node("draft", draft)
    builder.add_node("decide", decide)
    builder.add_node("finish", finish)
    builder.add_edge(START, "draft")
    builder.add_conditional_edges("draft", after_draft, ["decide", END])
    builder.add_edge("decide", "finish")
    builder.add_conditional_edges("finish", after_finish, ["decide", END])
    return builder


def mermaid() -> str:
    """Return the workflow's diagram in Mermaid, for the docs."""
    return _builder().compile().get_graph().draw_mermaid()


class Replier:
    """One browser session's reply drafts: its own InMemorySaver, graph and current run."""

    def __init__(self) -> None:
        """Start with no run; each press of the button starts a new thread."""
        self.checkpointer = InMemorySaver()
        self.graph = _builder().compile(checkpointer=self.checkpointer)
        self.thread_id: str | None = None
        # The run's conversation (the relationship) and the instruction it started with.
        self.relationship_id: int | None = None
        self.prompt: chat.Prompt | None = None

    def _config(self, turn_id: str) -> RunnableConfig:
        """Return the run's config: its thread, the turn_id and prompt version, the step limit."""
        prompts = {tracing.PROMPT_REPLY_KEY: self.prompt.version} if self.prompt else {}
        return {
            "configurable": {"thread_id": self.thread_id},
            "metadata": tracing.run_metadata(turn_id, prompts),
            "recursion_limit": config.REPLY_MAX_STEPS,
        }

    def _result(self, turn_id: str) -> RunResult:
        """Return where the run stands: waiting on the draft, or how it ended."""
        snapshot = self.graph.get_state(self._config(turn_id))
        values = snapshot.values
        counts = {
            "messages_read": values.get("messages_read", 0),
            "left_out": values.get("left_out", 0),
        }
        for paused in snapshot.interrupts:
            found = paused.value
            return RunResult(
                outcome="pending", draft=found["draft"], error=found.get("error"), **counts
            )
        return RunResult(
            outcome=values.get("outcome") or "nothing",
            error=values.get("error"),
            approved=values.get("approved"),
            **counts,
        )

    def _run(self, update: object, context: ReplyContext, kind: str) -> RunResult:
        """Invoke the graph with a start or a resume; a model error ends the run with no draft."""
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
        """Delete the current run's checkpoints (the draft among them) from memory."""
        if self.thread_id is not None:
            self.checkpointer.delete_thread(self.thread_id)
        self.thread_id = None
        self.relationship_id = None

    def start(
        self,
        context: ReplyContext,
        *,
        coach_id: str,
        client_id: str,
        relationship_id: int,
        note: str | None,
        language: str,
    ) -> RunResult:
        """Start a run on the coach's press: up to the draft to decide on, or its end."""
        self._forget()
        self.thread_id = str(uuid.uuid4())
        self.relationship_id = relationship_id
        self.prompt = context.prompt
        start: ReplyState = {
            "coach_id": coach_id,
            "client_id": client_id,
            "language": language,
            "note": note,
        }
        return self._run(start, context, "run")

    def pending(self) -> RunResult | None:
        """Return the draft the run waits on, or None when no run waits."""
        if self.thread_id is None:
            return None
        result = self._result("")
        return result if result.outcome == "pending" else None

    def decide(self, context: ReplyContext, action: str, text: str | None = None) -> RunResult:
        """Resume the waiting run with the coach's approve, edit (with its text) or discard."""
        if self.pending() is None:
            return RunResult(outcome="nothing")
        if self.prompt is not None:
            context = dataclasses.replace(context, prompt=self.prompt)
        resume = Command(resume={"action": action, "text": text})
        return self._run(resume, context, "decision")

    def drop(self) -> None:
        """Forget the run and its draft at once (the coach left the thread)."""
        self._forget()


def _failed(exc: Exception, turn_id: str) -> RunResult:
    """Log a failed run by its codes only and return the error outcome with the message's key."""
    code = getattr(exc, "code", None) or _SETUP_CODES.get(type(exc), "llm.error")
    logger.warning(
        "llm_error",
        extra={
            "turn_id": turn_id,
            "kind": "reply_draft",
            "code": code,
            "status_code": getattr(exc, "status_code", None),
            "diagnostic": getattr(exc, "diagnostic", None) or llm.error_diagnostic(exc),
        },
    )
    return RunResult(outcome="error", error_code=code)


def _log(result: RunResult, turn_id: str, kind: str, prompt_version: str | None) -> None:
    """Write one line per run or decision: its ID, outcome, check code and counts, never a value."""
    logger.info(
        "reply_draft",
        extra={
            "turn_id": turn_id,
            "kind": kind,
            "code": result.outcome,
            "checks": [result.error]
            if result.outcome in ("refused", "pending") and result.error
            else [],
            "messages_read": result.messages_read,
            "refused": result.left_out,
            tracing.PROMPT_REPLY_KEY: prompt_version,
        },
    )
