"""A coach's suggested foods draft from one client's messages, as a fixed workflow (T11.15).

draft -> decide (interrupt) -> finish -> (decide again | end). Each step is fixed and the workflow
has no tools, so no other client's data can reach it: the model reads one client's own messages and
target and proposes foods; the guards, the reads and the checks are code, and the coach decides
before anything is saved (D17's human-in-the-loop pattern, as the reply drafts).

- **draft** runs only when the coach pressed the button. It reads the client's own messages of the
  current week (Monday to Sunday, Berlin) through `review_messages.read()` under the `foods` use:
  the store checks in the read's own transaction that the coach's relationship with the client is
  active and that the client's consent (b) has the use on under the current text (a refused read
  looks like a week with no message). It then reads the client's current target as the coach (an
  audited read of nutrition, which also fails when the client no longer shares it). Without
  messages, consent or the share the run ends with `nothing`, the one neutral outcome, so the page
  never tells the coach which. Right before the one model call the use is checked again; the
  reply, read with structured output, goes through `foods_draft.resolve()`, so the model only
  proposes. The messages and the target never enter the run's state: they are read, sent and
  dropped inside this node.
- **decide** pauses with `interrupt()` on the draft rows; the coach's save (the rows as they edited
  them) or discard resumes it.
- **finish** ends a discard with nothing kept; a save writes the rows as the client's new list
  through `suggested_foods.save_suggestions()` with the `foods` use's version, so the store checks
  the relationship, the nutrition share and the use again in the write's own transaction, and a
  failed check saves nothing and ends with `not_saved`, the same neutral line whatever failed.

The run is checkpointed in the session's memory only (`InMemorySaver`), as a draft is not data
until it is saved: a draft not saved is never stored. A model error ends the run with no draft; the
error is logged as a diagnostic and the page shows a fixed message.
"""

import dataclasses
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from src import (
    account,
    chat,
    coach_thread,
    config,
    diary,
    foods_draft,
    llm,
    metrics,
    review_messages,
    suggested_foods,
    tracing,
)
from src.store import messages, records
from src.store.access import NotFound
from src.store.values import StoreValueError
from src.tools.food import FoodTableError, load_food_table

logger = logging.getLogger(__name__)

# How a run ended, or that it waits for the coach; the page shows a fixed text for each.
Outcome = Literal["pending", "saved", "discarded", "nothing", "empty", "not_saved", "error"]
ACTIONS: tuple[str, ...] = ("save", "discard")
_RUN_ERRORS = (llm.LLMError, config.MissingAPIKeyError)
_SETUP_CODES: dict[type, str] = {
    config.SecretsFileError: "key.secrets_file",
    config.MissingAPIKeyError: "key.missing",
}
_ROW_KEYS = ("meal", "fdc_id", "food_name", "grams")


class FoodsState(TypedDict, total=False):
    """A run's state, in the session's memory: IDs, the draft rows, counts, the outcome."""

    coach_id: str
    client_id: str
    language: str
    # The draft's rows (meal, USDA food, grams): a food's name and amount, in memory only.
    draft: list[dict] | None
    decision: dict | None
    # The i18n key of why the last save was refused as invalid; the page shows its fixed text.
    error: str | None
    messages_read: int
    left_out: int
    dropped: int
    outcome: Outcome


@dataclass(frozen=True)
class FoodsContext:
    """What the nodes use but never keep in state: the store file, the model, the prompt."""

    store_path: Path
    # The owner's instruction (O25) as read once for this run; its version goes on the trace.
    prompt: chat.Prompt
    # The version of consent (b)'s `foods` text now; a consent to another is none.
    consent_version: str = field(default_factory=lambda: coach_thread.use_version(foods_draft.USE))
    # Called only right before the model call, after the guards and the consent checks passed.
    chat_model: Callable[[], BaseChatModel] = field(
        default=lambda: coach_thread.build_foods_model()
    )
    # The moment the run counts as now (UTC); None for the real time. Tests set it.
    now: datetime | None = None
    # The ID of the run or decision in progress, for its log lines; set by FoodsDrafter.
    turn_id: str = ""


@dataclass(frozen=True)
class RunResult:
    """How a run or decision ended (or waits), the rows to show while it waits, and its counts."""

    outcome: Outcome
    rows: list[dict] | None = None
    # A refused save's i18n key (an invalid row), shown while the run waits again.
    error: str | None = None
    messages_read: int = 0
    left_out: int = 0
    dropped: int = 0
    error_code: str | None = None


def _monday(context: FoodsContext) -> date:
    """Return the Monday of the Berlin week the run counts as now."""
    today = metrics.berlin_day(context.now or datetime.now(UTC))
    return today - timedelta(days=today.weekday())


def _target(conn, coach_id: str, client_id: str, today: date) -> dict[str, float] | None:
    """Return the client's target active today as the model reads it, or None when none is set."""
    active = metrics.active_target(records.list_targets(conn, coach_id, client_id), today)
    if active is None:
        return None
    return {
        "kcal": active.kcal,
        "protein_g": active.protein_g,
        "carbohydrate_g": active.carbohydrate_g,
        "fat_g": active.fat_g,
    }


def draft(state: FoodsState, runtime: Runtime[FoodsContext]) -> dict[str, Any]:
    """Read and guard the messages, ask the model once and keep the foods that pass the checks."""
    context = runtime.context
    coach_id, client_id = state["coach_id"], state["client_id"]
    found, left_out = review_messages.read(
        context.store_path, coach_id, client_id, _monday(context), foods_draft.USE
    )
    counts: dict[str, Any] = {"messages_read": len(found), "left_out": left_out}
    if not found:
        # No consent with the use on, an older text, an ended relationship, or a week with no
        # message of the client's (or every one left out): the neutral line.
        return {**counts, "outcome": "nothing"}
    today = metrics.berlin_day(context.now or datetime.now(UTC))
    try:
        with account.open_store(context.store_path) as conn:
            target = _target(conn, coach_id, client_id, today)
            still_open = messages.is_open_for_coach_ai(
                conn, coach_id, client_id, foods_draft.USE, context.consent_version
            )
    except NotFound:
        # The client no longer shares nutrition with this coach: the same neutral line.
        return {"outcome": "nothing", "messages_read": 0, "left_out": 0}
    if not still_open:
        return {"outcome": "nothing", "messages_read": 0, "left_out": 0}
    try:
        table = load_food_table()
    except FoodTableError, OSError, UnicodeDecodeError:
        return {**counts, "outcome": "error", "error": "diary.food_table"}
    model = context.chat_model()
    structured = model.with_structured_output(
        foods_draft.FoodsDraft, method="json_schema", include_raw=True
    )
    with llm.mapped_errors():
        reply = structured.invoke(
            foods_draft.build_messages(
                context.prompt.text, found, target, state.get("language", "en")
            )
        )
    if not isinstance(reply, Mapping):
        raise llm.InvalidReplyError(diagnostic="foods draft off the schema")
    parsed = reply.get("parsed")
    if reply.get("parsing_error") is not None or not isinstance(parsed, foods_draft.FoodsDraft):
        raise llm.InvalidReplyError(diagnostic="foods draft off the schema")
    resolved = foods_draft.resolve(parsed, table)
    counts["dropped"] = resolved.dropped
    if not resolved.rows:
        return {**counts, "outcome": "empty"}
    return {**counts, "draft": resolved.rows, "error": None}


def decide(state: FoodsState) -> dict[str, Any]:
    """Pause for the coach's decision on the draft: save the rows as edited, or discard."""
    answer = interrupt({"rows": state["draft"], "error": state.get("error")})
    return {"decision": answer if isinstance(answer, Mapping) else {}}


def _rows(value: object) -> list[tuple[object, object, object]] | None:
    """Return the coach's rows as (meal, food name, grams), or None if they are no list of rows."""
    if not isinstance(value, list):
        return None
    rows = []
    for row in value:
        if not isinstance(row, Mapping) or not all(key in row for key in _ROW_KEYS):
            return None
        rows.append((row["meal"], row["food_name"], row["grams"]))
    return rows


def finish(state: FoodsState, runtime: Runtime[FoodsContext]) -> dict[str, Any]:
    """End a discard; save the coach's rows after the store's checks, else ask again or end."""
    decision = state.get("decision") or {}
    action = decision.get("action")
    if action == "discard":
        return {"outcome": "discarded", "draft": None, "decision": None}
    rows = _rows(decision.get("rows")) if action == "save" else None
    if rows is None:
        return {"error": "suggestions.invalid", "decision": None}
    context = runtime.context
    try:
        with account.open_store(context.store_path) as conn:
            suggested_foods.save_suggestions(
                conn,
                state["coach_id"],
                state["client_id"],
                rows,
                ai_use_version=context.consent_version,
                prompt_version=context.prompt.version,
            )
    except NotFound:
        # The relationship ended, nutrition is no longer shared or the use is off: nothing is
        # saved and the coach reads the same line whichever it was.
        return {"outcome": "not_saved", "draft": None, "decision": None, "error": None}
    except diary.DiaryError as error:
        return {"error": error.code, "decision": None}
    except StoreValueError:
        return {"error": "suggestions.invalid", "decision": None}
    return {"outcome": "saved", "draft": None, "decision": None, "error": None}


def after_draft(state: FoodsState) -> str:
    """Pause on the draft, or end."""
    return "decide" if state.get("draft") and not state.get("outcome") else END


def after_finish(state: FoodsState) -> str:
    """Ask again after a save the checks refused as invalid, else end."""
    return END if state.get("outcome") else "decide"


def _builder() -> StateGraph:
    """Return the workflow's graph before it is compiled."""
    builder = StateGraph(FoodsState, context_schema=FoodsContext)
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


class FoodsDrafter:
    """One browser session's foods drafts: its own InMemorySaver, graph and current run."""

    def __init__(self) -> None:
        """Start with no run; each press of the button starts a new thread."""
        self.checkpointer = InMemorySaver()
        self.graph = _builder().compile(checkpointer=self.checkpointer)
        self.thread_id: str | None = None
        # The client the run is for and the instruction it started with.
        self.client_id: str | None = None
        self.prompt: chat.Prompt | None = None

    def _config(self, turn_id: str) -> RunnableConfig:
        """Return the run's config: its thread, the turn_id and prompt version, the step limit."""
        prompts = {tracing.PROMPT_FOODS_KEY: self.prompt.version} if self.prompt else {}
        return {
            "configurable": {"thread_id": self.thread_id},
            "metadata": tracing.run_metadata(turn_id, prompts),
            "recursion_limit": config.FOODS_MAX_STEPS,
        }

    def _result(self, turn_id: str) -> RunResult:
        """Return where the run stands: waiting on the draft, or how it ended."""
        snapshot = self.graph.get_state(self._config(turn_id))
        values = snapshot.values
        counts = {
            "messages_read": values.get("messages_read", 0),
            "left_out": values.get("left_out", 0),
            "dropped": values.get("dropped", 0),
        }
        for paused in snapshot.interrupts:
            found = paused.value
            return RunResult(
                outcome="pending", rows=found["rows"], error=found.get("error"), **counts
            )
        outcome = values.get("outcome") or "nothing"
        return RunResult(
            outcome=outcome,
            error_code=values.get("error") if outcome == "error" else None,
            **counts,
        )

    def _run(self, update: object, context: FoodsContext, kind: str) -> RunResult:
        """Invoke the graph with a start or a resume; a model error ends the run with no draft."""
        turn_id = str(uuid.uuid4())
        context = dataclasses.replace(context, turn_id=turn_id)
        version = self.prompt.version if self.prompt else None
        try:
            self.graph.invoke(update, self._config(turn_id), context=context)
        except (*_RUN_ERRORS, account.StoreUnavailable) as exc:
            self._forget()
            if isinstance(exc, account.StoreUnavailable):
                result = RunResult(outcome="error", error_code="account.store_unavailable")
            else:
                result = _failed(exc, turn_id)
            _log(result, turn_id, kind, version)
            return result
        result = self._result(turn_id)
        if result.outcome != "pending":
            self._forget()
        _log(result, turn_id, kind, version)
        return result

    def _forget(self) -> None:
        """Delete the current run's checkpoints (the draft among them) from memory."""
        if self.thread_id is not None:
            self.checkpointer.delete_thread(self.thread_id)
        self.thread_id = None
        self.client_id = None

    def start(
        self, context: FoodsContext, *, coach_id: str, client_id: str, language: str
    ) -> RunResult:
        """Start a run on the coach's press: up to the draft to decide on, or its end."""
        self._forget()
        self.thread_id = str(uuid.uuid4())
        self.client_id = client_id
        self.prompt = context.prompt
        start: FoodsState = {"coach_id": coach_id, "client_id": client_id, "language": language}
        return self._run(start, context, "run")

    def pending(self) -> RunResult | None:
        """Return the draft the run waits on, or None when no run waits."""
        if self.thread_id is None:
            return None
        result = self._result("")
        return result if result.outcome == "pending" else None

    def decide(
        self, context: FoodsContext, action: str, rows: list[dict] | None = None
    ) -> RunResult:
        """Resume the waiting run with the coach's save (with the rows as edited) or discard."""
        if self.pending() is None:
            return RunResult(outcome="nothing")
        if self.prompt is not None:
            context = dataclasses.replace(context, prompt=self.prompt)
        resume = Command(resume={"action": action, "rows": rows})
        return self._run(resume, context, "decision")

    def drop(self) -> None:
        """Forget the run and its draft at once (the coach picked another client)."""
        self._forget()


def _failed(exc: Exception, turn_id: str) -> RunResult:
    """Log a failed run by its codes only and return the error outcome with the message's key."""
    code = getattr(exc, "code", None) or _SETUP_CODES.get(type(exc), "llm.error")
    logger.warning(
        "llm_error",
        extra={
            "turn_id": turn_id,
            "kind": "foods_draft",
            "code": code,
            "status_code": getattr(exc, "status_code", None),
            "diagnostic": getattr(exc, "diagnostic", None) or llm.error_diagnostic(exc),
        },
    )
    return RunResult(outcome="error", error_code=code)


def _log(result: RunResult, turn_id: str, kind: str, prompt_version: str | None) -> None:
    """Write one line per run or decision: its ID, outcome and counts, never a value."""
    logger.info(
        "foods_draft",
        extra={
            "turn_id": turn_id,
            "kind": kind,
            "code": result.outcome,
            "messages_read": result.messages_read,
            "refused": result.left_out,
            "dropped": result.dropped,
            tracing.PROMPT_FOODS_KEY: prompt_version,
        },
    )
