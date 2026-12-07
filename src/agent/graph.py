"""One chat turn as a LangGraph `StateGraph` (T9.2, D9), with agentic retrieval (T9.3, D10).

guard -> prepare -> plan -> agent <-> tools -> end_round -> finish. The guard runs first and a
rejected input goes straight to the end, so it opens no index and calls no model
(security-privacy.md, "Guards"). The plan node makes the query plan of the user's question on every
turn and reads the question's domain from its topics (T10.5): a training-only conversation is not
offered the nutrition tools, and every answer but a nutrition one is checked for a written program
in `finish()` and is not streamed, so a program the check catches is never shown. The agent node
and a `ToolNode` loop for at most `MAX_TOOL_ROUNDS` rounds; the
`ToolNode` runs each call within the per-round limits, a knowledge base search through
`search.run_search()` and every other call through `registry.run_tool_call()` (validated
arguments, fixed messages). The agent decides whether to search: a food or calculator question
needs no research passage (the Sprint 2 review, point 3).

Its replies stay hidden until the answer has a basis: a search found a relevant chunk or a tool gave
a result (`config.BASIS_TOOL_STATUSES`). A reply with no tool call before that, or a round whose
searches found nothing with no tool result, ends the turn with the "not covered" message and no
further model call (AC-2; T9.3). In a coach's chat (T9.7) a `remember_preference` call is no basis
either; a turn that proposed (or was refused) and then gave no answer with a basis ends with a fixed
line about the proposal (kind `memory`) instead, unless its searches found nothing.

In a coach's chat, the guard node also reads each client's name the coach typed as the chat's
reference (T11.24, `read_client_names()`), after the guard passed the cleaned text and before any
model gets it; a question the references make too long is refused with a fixed message.

In a coach's chat, a client's thread (`get_client_thread`, T11.6a) reaches the model only while the
relationship is active and the client's consent (b) has its `chat` use on, checked again before
every model call (`visible_messages()`): when either fails, the earlier questions and answers marked
with that client are left out of what the model receives, and within the turn the thread's result
is replaced by the tool's fixed notice (its call ID kept) and every later model reply goes with its
tool results, as a reply or a further call's arguments may quote the thread. The state is never
changed for this, so the page still shows what the coach has already read, with no line about it.

The caller passes the text and the conversation's earlier messages (T9.4), and gets back only the
`TurnResult` and the question the guard accepted: the messages and the tool runs are private state.
The graph is never checkpointed (`src/agent/memory.py` keeps the conversation). What cannot live
in state (the index, the model clients, the UI's callbacks, the rate limiter, the turn's
`UsageRecorder` and its `SearchLog`) is the run's context (`TurnContext`).
The recorder is there, not in state, because a node that raises loses its state update, and an
error result must keep the tokens spent before it (T5.1, T1.8); the search log, because a round's
searches must number their chunks one after another before the round's updates are applied. The
profile is in neither: only the tools have it (`TurnContext.tools`). Errors are raised as before
and mapped to a fixed message by `chat.run_turn()`.
"""

import copy
import logging
import operator
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache, partial
from pathlib import Path
from typing import Annotated, Any, NotRequired, TypedDict

from langchain_chroma import Chroma
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langchain_core.tools.base import ToolCall
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command

from src import (
    chat,
    client_names,
    config,
    guard,
    guardrails,
    i18n,
    llm,
    preferences,
    tracing,
    usage,
)
from src.agent import search
from src.agent.search import SearchLog, TurnPlan
from src.chat import Step, TurnResult
from src.rag import hybrid, query_translation
from src.rag.hybrid import KeywordIndex
from src.rag.query_translation import Domain
from src.rag.retriever import RetrievedChunk
from src.rag.sources import Source
from src.tools import client_notes, client_thread, coach_clients, registry
from src.tools.coach_clients import ClientRefs
from src.tools.registry import ToolRun
from src.usage import UsageRecorder

logger = logging.getLogger(__name__)

# The most supersteps a turn can take: guard, prepare and plan, then one agent call more than there
# are tool rounds, a tools and an end_round step per round, and finish. A graph that loops past it
# is a bug, which the turn's catch-all reports (T1.8).
MAX_STEPS = 3 * config.MAX_TOOL_ROUNDS + 5
# The fixed message's key when finish() replaces an answer that reads as a program (T10.5).
PROGRAM_CODE = "answer.program"
# The fixed message's key when a question gets too long once client names are read (T11.24).
TOO_LONG_NAMES_CODE = "guard.too_long_names"


class TurnInput(TypedDict):
    """What the caller gives the graph: the raw text and the conversation's earlier messages."""

    # The profile is the tools' alone (T9.3).
    text: str
    # The earlier questions and answers of the conversation (T9.4); the model gets the latest that
    # fit config.HISTORY_MAX_TOKENS. Empty or left out for a turn on its own (the evaluation run).
    history: NotRequired[list[AnyMessage]]
    # The domain of each earlier answered turn, by its question message's id (T10.5); a question
    # with none counts as "unknown", which keeps every tool.
    history_domains: NotRequired[Mapping[str, Domain]]
    # The client references whose thread each earlier answered turn may hold, by its question
    # message's id (T11.6a).
    history_threads: NotRequired[Mapping[str, Sequence[str]]]


class TurnOutput(TypedDict):
    """What the caller gets back: the turn's result, and the question the guard accepted."""

    result: TurnResult
    # Only when the guard accepted the text: the conversation keeps it with the answer (T9.4).
    question: NotRequired[str]
    # A coach's preference that passed the checks (T9.7): the conversation graph pauses for the
    # coach's answer once the turn is over. Never written by the turn.
    proposal: NotRequired[str]
    # The question's domain (T10.5), once the plan node ran: the conversation keeps it with an
    # answered turn, for the turns after it.
    domain: NotRequired[Domain]
    # The client references whose thread this turn's answer may hold (T11.6a): its own thread
    # results and the marks of the earlier turns it was given. The conversation keeps them with
    # the answer.
    threads: NotRequired[list[str]]


class LoopInput(TypedDict):
    """What the answer loop starts from: the messages and whether replies wait for a basis."""

    messages: Annotated[list[AnyMessage], add_messages]
    # True: replies stay hidden until a search finds a relevant chunk or a tool gives a result
    # (T4.4, T9.3). A whole turn always starts so; the answer loop alone may not.
    tools_only: bool


class LoopOutput(TypedDict):
    """What the answer loop ends with: the answer (None: not covered) and the tool runs."""

    answer: str | None
    runs: Annotated[list[ToolRun], operator.add]


class TurnState(TurnInput, TurnOutput, LoopInput, LoopOutput, total=False):
    """The whole state of a turn; every key but text, history, result and question is private."""

    # question (TurnOutput): the cleaned text the guard accepted; the model gets it, never a
    # search's rewrites.
    system_prompt: str
    # The query translation prompt, read before any API call and used by every search.
    translation_prompt: str
    # The domains of the earlier turns the model sees (T10.5), and whether there are none.
    earlier_domains: tuple[Domain, ...]
    first_question: bool
    # The plan of the user's question, for the first search, only on a conversation's first
    # question (T10.5); None on a follow-up, whose searches translate the agent's query.
    turn_plan: TurnPlan | None
    # True only when this question and every earlier turn the model sees are training: the
    # nutrition tools are then not offered (T10.5).
    training_only: bool
    # True unless the question is about nutrition alone: the answer is then checked for a written
    # program in finish() and not streamed (T10.5). Left out in the answer loop alone.
    check_program: bool
    # Tool rounds done so far.
    rounds: int
    # True when a round's searches found nothing and nothing else gave the answer a basis (AC-2).
    stopped: bool
    # The earlier turns the model sees that hold a client's thread (T11.6a): the ids of the
    # question and its answer, with the client references they are marked with.
    thread_marks: list[tuple[tuple[str, ...], tuple[str, ...]]]


@dataclass(frozen=True)
class TurnContext:
    """What a turn's nodes use but never keep in state: clients, callbacks, limiter, recorder."""

    # Each factory is called once per turn (run_turn() caches them), only after the guard.
    chat_model: Callable[[], BaseChatModel]
    tools: Callable[[], Mapping[str, StructuredTool]]
    on_step: Callable[[Step], None]
    on_text: Callable[[str], None] | None = None
    recorder: UsageRecorder | None = None
    on_tool_run: Callable[[ToolRun], None] | None = None
    # Only the whole turn uses these; the answer loop alone (chat.answer_with_tools()) does not.
    limiter: guard.RateLimiter | None = None
    open_index: Callable[[], Chroma] | None = None
    translation_model: Callable[[], BaseChatModel] | None = None
    manifest: Mapping[str, Source] | None = None
    keyword_index: Callable[[Chroma], KeywordIndex] = hybrid.build_keyword_index
    language: i18n.Language = "en"
    on_chunks: Callable[[Sequence[RetrievedChunk]], None] | None = None
    # Each model reply's tool calls, before they run (the evaluation only; chat.TurnCallbacks).
    on_tool_calls: Callable[[Sequence[Mapping[str, Any]]], None] | None = None
    # The turn's searches and their labelled chunks (T9.3); None for the answer loop alone, which
    # is then not offered the search tool.
    search_log: SearchLog | None = None
    turn_id: str = ""
    # A coach's chat (T9.7): the client names the proposals are checked against, and the saved
    # preferences for <memories>. None for a guest, who is not offered remember_preference.
    coach: preferences.CoachMemory | None = None
    proposals: preferences.Proposals = field(default_factory=preferences.Proposals)
    # A coach's chat (T11.6a): whether a client's thread may reach the model now, by reference
    # (the relationship active and consent (b)'s chat use on), asked before every model call;
    # None for a guest, whose chat has no thread tool.
    thread_open: Callable[[str], bool] | None = None
    # This turn's thread results the model received: their tool call id and client reference.
    # A set per id: a provider that reuses an id must not let a later read hide an earlier one.
    thread_log: dict[str, set[str]] = field(default_factory=dict)
    # The client references of every thread the turn holds: each get_client_thread call's, any
    # result (a notice too, so nothing differs by what the client chose), and the marks of the
    # earlier turns it is given. While it holds any, the knowledge base search and the USDA API
    # are off, as consent (b) names neither's services (the caller's food tool reads it too).
    thread_calls: set[str] = field(default_factory=set)
    # A coach's chat (T11.24): the chat's client references, which a client's name the coach types
    # in the question is read as, and the names read, for the page's lines. Kept here, never in
    # state, so no trace holds them. None for a guest, or when the store could not be read.
    refs: ClientRefs | None = None
    names_read: list[client_names.NameRead] = field(default_factory=list)
    # The turn's prompts, read by run_turn() before the graph runs so the run's metadata carries
    # their versions (T10.4), or the error reading them raised (a PromptMissingError, or a bug),
    # which the prepare node raises after the guard. None: the prepare node reads them itself (a
    # graph run without run_turn()).
    prompts: TurnPrompts | Exception | None = None


def run_config(
    turn_id: str = "",
    trace: tracing.RunTrace | None = None,
    prompts: Mapping[str, str] | None = None,
) -> RunnableConfig:
    """Return the config every turn runs with: the step limit, one tool call at a time, turn_id."""
    # ToolNode runs a round's calls in worker threads; one at a time keeps them in order, as before.
    # LangGraph counts the input as a step too, so the limit is one more than the node steps. The
    # turn_id goes on every run of the turn as metadata, so a trace matches its log lines (T9.8),
    # with the versions of the turn's prompts (`TurnPrompts.versions()`, T10.4).
    # `trace` is an evaluation experiment's (T9.33): its tracer and the root run's ID, so the
    # script can attach the run's scores to it. The app never passes one.
    run: RunnableConfig = {"recursion_limit": MAX_STEPS + 1, "max_concurrency": 1}
    if turn_id:
        run["metadata"] = tracing.run_metadata(turn_id, prompts)
    if trace is not None:
        run["callbacks"] = list(trace.callbacks)
        run["run_id"] = trace.run_id
    return run


def load_prompt(path: Path, message: str, code: str) -> chat.Prompt:
    """Return a prompt file's text with its version; raise PromptMissingError if it is unusable."""
    try:
        return chat.Prompt(chat.load_system_prompt(path))
    except OSError, ValueError:
        raise chat.PromptMissingError(message, code) from None


@dataclass(frozen=True)
class TurnPrompts:
    """The two system prompts a chat turn sends, read once before the turn runs (T10.4)."""

    # The owner's answer prompt with the language part, then a coach's part, joined as the model
    # receives it, so its version names that exact text.
    answer: chat.Prompt
    translation: chat.Prompt

    def versions(self) -> dict[str, str]:
        """Return the prompts' versions by their trace and log keys."""
        return {
            tracing.PROMPT_ANSWER_KEY: self.answer.version,
            tracing.PROMPT_QUERY_KEY: self.translation.version,
        }


def load_turn_prompts(language: i18n.Language, *, coach: bool) -> TurnPrompts:
    """Read a turn's prompt files; raise PromptMissingError for the first that is unusable."""
    # In the order the prepare node read them before T10.4, so the same file is reported first.
    answer = load_prompt(
        config.ANSWER_PROMPT_PATH, config.PROMPT_MISSING_MESSAGE, "prompt.answer_missing"
    )
    translation = load_prompt(
        config.QUERY_TRANSLATION_PROMPT_PATH,
        config.QUERY_PROMPT_MISSING_MESSAGE,
        "prompt.query_missing",
    )
    language_part = load_prompt(
        config.ANSWER_LANGUAGE_PROMPT_PATHS[language],
        config.LANGUAGE_PROMPT_MISSING_MESSAGE,
        "prompt.language_missing",
    )
    coach_part = None
    if coach:
        # Only a coach's chat names remember_preference and <memories> (T9.7, O8).
        coach_part = load_prompt(
            config.ANSWER_COACH_PROMPT_PATH,
            config.COACH_PROMPT_MISSING_MESSAGE,
            "prompt.coach_missing",
        ).text
    system = chat.answer_system_prompt(answer.text, language_part.text, coach_part)
    return TurnPrompts(answer=chat.Prompt(system), translation=translation)


def _last_reply(messages: Sequence[AnyMessage]) -> AIMessage:
    """Return the latest model reply in the messages."""
    return next(message for message in reversed(messages) if isinstance(message, AIMessage))


def _has_basis(runs: Sequence[ToolRun], log: SearchLog | None) -> bool:
    """Return True once an answer has something to rest on: a relevant chunk or a tool result."""
    # A refused call (an unknown tool, bad arguments, over a limit) or a failed tool does not count
    # (config.BASIS_TOOL_STATUSES).
    return any(run.status in config.BASIS_TOOL_STATUSES for run in runs) or bool(
        log is not None and log.chunks
    )


def _turn_tools(context: TurnContext, training_only: bool) -> dict[str, StructuredTool]:
    """Return the turn's own tools, without the nutrition ones in a training-only conversation."""
    # The registry runs a call only through this mapping, so a tool that was not offered is
    # refused like an unknown one, whatever name the model writes (T10.5).
    return {
        name: tool
        for name, tool in context.tools().items()
        if not (training_only and name in registry.NUTRITION_TOOLS)
    }


def _tools(context: TurnContext, training_only: bool = False) -> list[StructuredTool]:
    """Return the tools the model is given: the turn's own, and the search for a whole turn."""
    tools = list(_turn_tools(context, training_only).values())
    if context.search_log is not None and not context.thread_calls:
        # Not offered while the turn holds a client's thread (T11.6a).
        tools.append(search.search_tool_definition())
    if context.coach is not None and not context.thread_calls:
        # Not offered while the turn holds a client's thread (T11.6a): a saved preference would
        # carry what the model read into every later chat.
        tools.append(preferences.tool_definition())
    return tools


def _answer_text(reply: AIMessage) -> str:
    """Return the text of the model's reply; raise LLMError if it is empty."""
    text = chat.remove_images(reply.text).strip()
    if not text:
        raise llm.LLMError(diagnostic="empty answer")
    return text


def _thread_marks(
    history: Sequence[AnyMessage], marks: Mapping[str, Sequence[str]]
) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Return each marked earlier question with its answer's id and its client references."""
    found = []
    for place, message in enumerate(history):
        refs = marks.get(message.id or "") if isinstance(message, HumanMessage) else None
        if not refs:
            continue
        # The conversation keeps a question and its answer together (memory.first_kept()).
        ids = [message.id or ""]
        if place + 1 < len(history) and not isinstance(history[place + 1], HumanMessage):
            ids.append(history[place + 1].id or "")
        found.append((tuple(ids), tuple(refs)))
    return found


def _notice(message: ToolMessage) -> ToolMessage:
    """Return the fixed notice for a thread's or notes' result, its call id and tool kept."""
    # The call keeps an answer, so the request stays valid; the answer holds no message or note.
    name = message.name or client_thread.THREAD_TOOL
    return registry.tool_message(message.tool_call_id, client_thread.not_available(), name)


def _closed_result(message: ToolMessage, context: TurnContext, closed: set[str]) -> bool:
    """Return True if a thread result under this call id read any client now closed."""
    return bool(context.thread_log.get(message.tool_call_id, set()) & closed)


def visible_messages(state: TurnState, context: TurnContext) -> list[AnyMessage]:
    """Return the messages the model may receive now, with closed clients' threads left out."""
    messages = list(state["messages"])
    if context.thread_open is None:
        return messages
    marks = state.get("thread_marks", [])
    logged = {ref for refs in context.thread_log.values() for ref in refs}
    refs = {ref for _, found in marks for ref in found} | logged
    # Asked once per model call for each client, right before it (AC-50).
    closed = {ref for ref in refs if not context.thread_open(ref)}
    if not closed:
        return messages
    hidden = {message_id for ids, found in marks if set(found) & closed for message_id in ids}
    kept: list[AnyMessage] = [
        message for message in messages if message.id is None or message.id not in hidden
    ]
    for place, message in enumerate(kept):
        if isinstance(message, ToolMessage) and _closed_result(message, context, closed):
            # Every model reply after a closed thread's result goes, with its tool results: its text
            # or a further call's arguments may quote the thread. The results of the same round
            # stay, as the reply that asked for them came before the thread.
            later = range(place + 1, len(kept))
            cut = next((at for at in later if isinstance(kept[at], AIMessage)), len(kept))
            round_results = [
                _notice(other)
                if isinstance(other, ToolMessage) and _closed_result(other, context, closed)
                else other
                for other in kept[place + 1 : cut]
            ]
            return [*kept[:place], _notice(message), *round_results]
    return kept


# --- Nodes -----------------------------------------------------------------------------------


def read_client_names(question: str, context: TurnContext) -> dict[str, Any]:
    """Read each client's name the coach typed as the chat's reference; refuse it if too long."""
    # After the guard and the domain guardrails passed the cleaned text, and before any model gets
    # it (T11.24). The guard is not run again: the only change is a reference made of "client-" and
    # digits in place of a name. With no coach's session (a guest, or a store that could not be
    # read) nothing is read and the question goes as typed.
    if context.coach is None or context.refs is None:
        return {"question": question}
    mapped = client_names.read_names(question, context.coach.clients, context.refs)
    if len(mapped.text) > config.MAX_INPUT_CHARS:
        # A short name replaced by a longer reference: no reference is kept and no model is asked.
        logger.warning(
            "guard_rejected",
            extra={"turn_id": context.turn_id, "reason": "too_long", "code": TOO_LONG_NAMES_CODE},
        )
        result = TurnResult("rejected", guard.TOO_LONG_NAMES_MESSAGE, code=TOO_LONG_NAMES_CODE)
        return {"result": result}
    context.refs.keep(mapped.refs)
    context.names_read.extend(mapped.read)
    return {"question": mapped.text}


def guard_node(state: TurnState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
    """Check the input before anything else; a rejected one ends the turn with its message."""
    context = runtime.context
    context.on_step(Step.CHECK)
    decision = guard.check_message(state["text"], context.limiter)
    if decision.allowed:
        return read_client_names(decision.text, context)
    reason = decision.reason.value if decision.reason is not None else None
    logger.warning(
        "guard_rejected",
        extra={"turn_id": context.turn_id, "reason": reason, "code": decision.code},
    )
    kind = "guardrail" if decision.reason is guard.Rejection.GUARDRAIL else "rejected"
    result = TurnResult(kind, decision.message or "", code=decision.code, params=decision.params)
    return {"result": result}


def prepare(state: TurnState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
    """Read the prompts, open the index and the clients, and build the request's messages."""
    context = runtime.context
    # Before any API call, so a missing or empty prompt file costs nothing. run_turn() read them
    # before the graph ran (T10.4); they are never read again here, so the versions on the run's
    # metadata name the text this turn sends.
    prompts = context.prompts
    if isinstance(prompts, Exception):
        raise prompts
    if prompts is None:
        prompts = load_turn_prompts(context.language, coach=context.coach is not None)
    # The index is opened first: a missing index is reported even when the key is missing. All
    # three are opened before the first model call, as before T9.3, so a turn that would search
    # meets a missing index or key before it spends anything.
    context.open_index()
    context.translation_model()
    context.chat_model()
    context.on_step(Step.PLAN)
    system = prompts.answer.text
    memories = context.coach.preferences if context.coach is not None else ()
    history = chat.trim_history(state.get("history") or [])
    marks = _thread_marks(history, state.get("history_threads") or {})
    # A marked earlier answer may hold a thread: the search and the USDA API are off (T11.6a).
    context.thread_calls.update(ref for _, refs in marks for ref in refs)
    # The domains of the earlier turns the model sees (T10.5); a question kept with none is
    # "unknown", which keeps every tool.
    domains = state.get("history_domains") or {}
    earlier: tuple[Domain, ...] = tuple(
        domains.get(message.id or "", "unknown")
        for message in history
        if isinstance(message, HumanMessage)
    )
    return {
        "thread_marks": marks,
        "system_prompt": system,
        "translation_prompt": prompts.translation.text,
        # The conversation's latest questions and answers (T9.4), then the user's own question; the
        # chunks come in a search's tool message (T9.3).
        "messages": chat.build_messages(state["question"], system, history, memories),
        "tools_only": True,
        "earlier_domains": earlier,
        "first_question": not history,
    }


def plan(state: TurnState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
    """Make the plan of the user's question and read its domain, before any tool is bound."""
    # One query translation call on every turn (T10.5, D10): the agent still decides whether to
    # search. The question goes only inside <user_input>; a reply that cannot be used gives no
    # plan, and the domain is then "unknown": every tool, and the program check.
    context = runtime.context
    if context.translation_model is None:
        raise RuntimeError("The plan needs the turn's translation model.")
    model = context.translation_model()
    made = query_translation.translate(
        state["question"], model, state["translation_prompt"], context.recorder
    )
    domain = query_translation.domain_of(made)
    earlier = state.get("earlier_domains", ())
    return {
        "domain": domain,
        # A follow-up misread as training after a nutrition (or unknown) turn keeps its tools.
        "training_only": domain == "training" and all(d == "training" for d in earlier),
        "check_program": domain != "nutrition",
        # Only the plan of a first question goes to the search; a follow-up may not stand alone.
        "turn_plan": TurnPlan(made) if state.get("first_question") else None,
    }


def agent(state: TurnState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
    """Ask the model; keep its tool calls for the tools node, or its text as the answer."""
    # tools_only: replies are not shown until the answer has a basis (a search found a relevant
    # chunk or a tool gave a result; _has_basis()), and a reply with no tool call before that gives
    # None, so the turn shows NO_SOURCES_MESSAGE, never an answer with no basis (AC-2).
    context = runtime.context
    round_number = state.get("rounds", 0)
    last = round_number >= config.MAX_TOOL_ROUNDS
    hidden = state.get("tools_only", False) and not _has_basis(
        state.get("runs", []), context.search_log
    )
    chat_model = context.chat_model()
    # Only the tools are bound (never the model or max_tokens; security-privacy.md). After the
    # last round the model must answer from the results it has.
    tools = _tools(context, state.get("training_only", False))
    bound = chat_model.bind_tools(tools, tool_choice="none" if last else None)
    record = None
    if context.recorder is not None:
        step = config.USAGE_STEP_ANSWER.format(round=round_number + 1)
        record = partial(context.recorder.add_chat, step, usage.model_name(chat_model))
    # An answer finish() checks for a program is shown only once it has passed (T10.5).
    on_text = None if hidden or state.get("check_program", False) else context.on_text
    try:
        reply = chat.stream_reply(bound, visible_messages(state, context), on_text, record)
    except llm.ReplyCutOffError:
        if hidden:
            # Nothing was shown and no tool gave a result: the turn ends as "not covered".
            return {"answer": None}
        raise
    if not reply.tool_calls and not reply.invalid_tool_calls:
        return {"answer": None if hidden else _answer_text(reply)}
    if context.on_tool_calls is not None:
        # Copies, so the caller can never change the calls the tools node runs.
        context.on_tool_calls(
            [
                {"name": call["name"], "args": copy.deepcopy(call["args"])}
                for call in reply.tool_calls
            ]
            + [{"name": call.get("name"), "args": None} for call in reply.invalid_tool_calls]
        )
    if last:
        raise chat.ToolLoopError(diagnostic="tool calls after the last round")
    if on_text is not None:
        # Text written before the tool calls is not the answer (a hidden reply showed none).
        on_text("")
    # Reported here, on the caller's thread: the ToolNode runs the calls in a worker thread, and
    # Streamlit draws only from the script's thread.
    names = [call["name"] for call in (*reply.tool_calls, *reply.invalid_tool_calls)]
    if search.SEARCH_TOOL in names:
        context.on_step(Step.SEARCH)
    if any(name != search.SEARCH_TOOL for name in names):
        context.on_step(Step.TOOLS)
    request = AIMessage(
        reply.content, tool_calls=reply.tool_calls, invalid_tool_calls=reply.invalid_tool_calls
    )
    return {"messages": [request]}


def round_refusal(calls: Sequence[ToolCall], position: int) -> str | None:
    """Return the fixed message for a call over a round's limits, or None if it may run."""
    if position >= config.MAX_TOOL_CALLS_PER_ROUND:
        return config.TOO_MANY_TOOL_CALLS_MESSAGE
    # A thread's result is long and its size a gymer's (T11.6a): one per round.
    if calls[position]["name"] == client_thread.THREAD_TOOL:
        threads = sum(call["name"] == client_thread.THREAD_TOOL for call in calls[: position + 1])
        if threads > config.MAX_THREAD_CALLS_PER_ROUND:
            return config.TOO_MANY_THREAD_CALLS_MESSAGE
    # A meal plan's result is long (up to MEAL_PLAN_MAX_ITEMS foods), so fewer of them run (T4.5).
    if calls[position]["name"] == registry.MEAL_PLAN_TOOL:
        meal_plans = sum(call["name"] == registry.MEAL_PLAN_TOOL for call in calls[: position + 1])
        if meal_plans > config.MAX_MEAL_PLAN_CALLS_PER_ROUND:
            return config.TOO_MANY_MEAL_PLANS_MESSAGE
    return None


def run_checked_call(request: ToolCallRequest, execute: Callable[..., Any]) -> Command:
    """Run one call of the ToolNode's round through the registry, within the round's limits."""
    # `execute` (LangChain's own tool.invoke()) is never used: it skips the argument check for
    # tools without fields, and its error messages repeat what the model sent. run_tool_call()
    # validates every call and answers a failure with a fixed message (T4.4).
    context: TurnContext = request.runtime.context
    call = request.tool_call
    calls = _last_reply(request.state["messages"]).tool_calls
    # ToolNode passes the reply's own call objects, so the call's place in the round is found by
    # identity (two calls may share an id). A call not found there (a ToolNode that passed a copy)
    # is a bug the turn's catch-all reports, named here rather than as a StopIteration.
    position = next((number for number, other in enumerate(calls) if other is call), None)
    if position is None:
        raise RuntimeError("The tool call is not in the model's last reply.")
    refusal = round_refusal(calls, position)
    offered = _turn_tools(context, request.state.get("training_only", False))
    # A round that runs a thread call holds that thread from its first call on, whichever the
    # ToolNode runs first (T11.6a): the search, the USDA API and a proposal in it are off.
    for place, other in enumerate(calls):
        if (
            other["name"] == client_thread.THREAD_TOOL
            and client_thread.THREAD_TOOL in offered
            and round_refusal(calls, place) is None
        ):
            context.thread_calls.add(client_thread.reference_of(other["args"]))
        elif other["name"] == client_notes.NOTES_TOOL and client_notes.NOTES_TOOL in offered:
            # Notes are held like a thread: the same tools are off, and consent (e) is checked
            # again before every later call, by the mark (T11.16).
            context.thread_calls.add(
                client_notes.mark_of(client_thread.reference_of(other["args"]))
            )
    if refusal is None and call["name"] == search.SEARCH_TOOL and context.thread_calls:
        # Not offered then; a call all the same is refused before its query goes anywhere.
        refusal = config.THREAD_SEARCH_OFF_MESSAGE
    elif (
        refusal is None
        and call["name"] == preferences.PREFERENCE_TOOL
        and context.coach is not None
        and context.thread_calls
    ):
        # Not offered then either; a call all the same proposes nothing, and the coach reads
        # why (memory.refused.thread). A thread call of the same round counts too, whichever
        # runs first.
        refusal = config.THREAD_NO_PREFERENCE_MESSAGE
        context.proposals.refused.append("thread")
    run: ToolRun | None
    if refusal is not None:
        # OpenAI models always send call ids; a call without one gets "", which the API would
        # refuse on the next request (shown as a service error).
        message, run = registry.refused_call(call["id"] or "", refusal)
    elif call["name"] == search.SEARCH_TOOL and context.search_log is not None:
        # A search that runs is no tool run: it goes into the turn's SearchLog (T9.3).
        message, run = search.run_search(
            context,
            call,
            request.state["translation_prompt"],
            request.state.get("turn_plan"),
        )
    elif call["name"] == preferences.PREFERENCE_TOOL and context.coach is not None:
        # A proposal is no tool run either: it waits for the coach's answer (T9.7). For a guest the
        # name is unknown, as the tool is not theirs (registry.run_tool_call() refuses it).
        message = preferences.propose(context.coach, context.proposals, call, context.turn_id)
        run = None
    else:
        message, run = registry.run_tool_call(offered, call)
        if isinstance(run.result, client_thread.ThreadResult):
            # Its messages reached the model: checked again before every later call (T11.6a).
            context.thread_log.setdefault(call["id"] or "", set()).add(run.result.client)
        elif isinstance(run.result, client_notes.NotesResult):
            # The notes reached the model: checked again before every later call (T11.16).
            context.thread_log.setdefault(call["id"] or "", set()).add(
                client_notes.mark_of(run.result.client, run.result.note_ids)
            )
    if run is None:
        return Command(update={"messages": [message]})
    # Each run is reported as it ends, so a turn that fails later still logs it (T8.2).
    if context.on_tool_run is not None:
        context.on_tool_run(run)
    return Command(update={"messages": [message], "runs": [run]})


def tool_node() -> ToolNode:
    """Return the ToolNode of the loop: every call goes through run_checked_call()."""
    # The tools it is built with give it the names and schemas; the turn's own tools (bound to
    # its profile) come from the context. handle_tool_errors=False: an error of ours is raised
    # to the turn's catch-all (T1.8), never written to the model.
    definitions = [
        *registry.build_tools(None).values(),
        search.search_tool_definition(),
        preferences.tool_definition(),
        # A coach's client tools (T9.17): named here, run through the registry with the session's.
        *coach_clients.tool_definitions(),
        # A coach's thread tool (T11.6a): the same.
        client_thread.tool_definition(),
        # A coach's notes tool (T11.16): the same.
        client_notes.tool_definition(),
    ]
    return ToolNode(definitions, wrap_tool_call=run_checked_call, handle_tool_errors=False)


def end_round(state: TurnState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
    """Answer the round's calls that were not valid JSON; stop if a search found no basis (AC-2)."""
    # Every call needs an answer; ToolNode reads only the parsed calls, so these come after the
    # round's results, as before.
    context = runtime.context
    refused = [
        registry.refused_call(call["id"] or "", config.INVALID_TOOL_JSON_MESSAGE)
        for call in _last_reply(state["messages"]).invalid_tool_calls
    ]
    if context.on_tool_run is not None:
        for _, run in refused:
            context.on_tool_run(run)
    update: dict[str, Any] = {
        "messages": [message for message, _ in refused],
        "runs": [run for _, run in refused],
        "rounds": state.get("rounds", 0) + 1,
    }
    log = context.search_log
    runs = [*state.get("runs", []), *update["runs"]]
    if state.get("tools_only", False) and log is not None and log.searches:
        if not _has_basis(runs, log):
            # The searches found nothing and no tool gave a result: "not covered", with no
            # further model call (AC-2). A round of refused calls alone goes back to the model
            # instead.
            return {**update, "stopped": True, "answer": None}
    context.on_step(Step.ANSWER)
    return update


def finish(state: TurnState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
    """Build the turn's result: the answer with its sources, the memory line or "not covered"."""
    answer = state.get("answer")
    log = runtime.context.search_log or SearchLog()
    searches = tuple(log.searches)
    runs = tuple(state.get("runs", []))
    proposals = runtime.context.proposals
    # The proposal waits for the coach after the turn, whatever the turn's answer (T9.7).
    pending: dict[str, Any] = {"proposal": proposals.texts[0]} if proposals.texts else {}
    # The clients whose thread the answer may hold (T11.6a): this turn's thread results and
    # every earlier turn's marks it was given, so an answer built on an earlier one keeps them.
    logged = {ref for refs in runtime.context.thread_log.values() for ref in refs}
    threads = set(runtime.context.thread_calls) | logged
    if threads:
        pending["threads"] = sorted(threads)
    if answer is None and (proposals.texts or proposals.refused) and not state.get("stopped"):
        # The model was asked again after the proposal (T9.7) and gave no answer with a basis: "keep
        # answers short" asked for nothing else, so a fixed line about the proposal (or why none was
        # made) stands in for "not covered" (AC-2 still holds).
        code = "memory.proposed" if proposals.texts else f"memory.refused.{proposals.refused[0]}"
        result = TurnResult(
            "memory", chat.memory_text(code, "en"), searches=searches, tool_runs=runs, code=code
        )
        return {"result": result, **pending}
    if answer is None:
        # The tool runs stay with "not covered", so a tool that failed or a call that was refused
        # shows in Tool results rather than being hidden behind it (T9.3). A turn that holds a
        # client's thread had no search (T11.6a), so it says that instead; it says so whatever
        # the client chose, as any call of the thread tool holds the thread.
        search_off = bool(runtime.context.thread_calls)
        result = TurnResult(
            "no_sources",
            config.SEARCH_OFF_MESSAGE if search_off else config.NO_SOURCES_MESSAGE,
            searches=searches,
            tool_runs=runs,
            code="answer.search_off" if search_off else "answer.no_sources",
        )
        return {"result": result, **pending}
    if state.get("check_program", False) and guardrails.reads_as_program_schedule(answer):
        # A day-by-day or weekday schedule is a program, which the app never writes (PRD feature
        # 26). The fixed sentence stands in for it, shown in the chosen language by its code, and
        # the conversation does not keep the turn (T10.5). The log line holds no text.
        logger.warning(
            "program_blocked", extra={"turn_id": runtime.context.turn_id, "code": PROGRAM_CODE}
        )
        result = TurnResult(
            "guardrail",
            config.NO_PROGRAM_SENTENCE["en"],
            searches=searches,
            tool_runs=runs,
            code=PROGRAM_CODE,
        )
        return {"result": result, **pending}
    manifest = runtime.context.manifest or {}
    cards = chat.source_cards(log.chunks, chat.cited_labels(answer, len(log.chunks)), manifest)
    result = TurnResult(
        "answer",
        answer,
        cards,
        searches=searches,
        tool_runs=runs,
    )
    return {"result": result, **pending}


# --- Edges -----------------------------------------------------------------------------------


def after_guard(state: TurnState) -> str:
    """Go on with an accepted question; end the turn for a rejected one."""
    return END if "result" in state else "prepare"


def after_agent(state: TurnState) -> str:
    """Run the tools when the model's last reply called any (even with bad JSON); else finish."""
    # Like LangGraph's tools_condition, but a reply whose only calls are not valid JSON is a
    # round too: each still gets a fixed answer (end_round).
    last = state["messages"][-1] if state.get("messages") else None
    if isinstance(last, AIMessage) and (last.tool_calls or last.invalid_tool_calls):
        return "tools"
    return "finish"


def after_round(state: TurnState) -> str:
    """Go back to the model after a round, unless its searches ended the turn (AC-2)."""
    return "finish" if state.get("stopped") else "agent"


def _add_answer_loop(builder: StateGraph, done: str) -> None:
    """Add the agent, the ToolNode and end_round in a loop that leaves to `done`."""
    builder.add_node("agent", agent)
    builder.add_node("tools", tool_node())
    builder.add_node("end_round", end_round)
    builder.add_conditional_edges("agent", after_agent, {"tools": "tools", "finish": done})
    builder.add_edge("tools", "end_round")
    builder.add_conditional_edges("end_round", after_round, {"agent": "agent", "finish": done})


@cache
def chat_graph() -> CompiledStateGraph:
    """Return the compiled graph of one chat turn; the caller gets only its result."""
    builder = StateGraph(
        TurnState, context_schema=TurnContext, input_schema=TurnInput, output_schema=TurnOutput
    )
    builder.add_node("guard", guard_node)
    builder.add_node("prepare", prepare)
    builder.add_node("plan", plan)
    builder.add_node("finish", finish)
    builder.add_edge(START, "guard")
    builder.add_conditional_edges("guard", after_guard, ["prepare", END])
    builder.add_edge("prepare", "plan")
    builder.add_edge("plan", "agent")
    _add_answer_loop(builder, "finish")
    builder.add_edge("finish", END)
    # Never checkpointed, even inside the conversation graph that has a checkpointer (T9.4): the
    # turn's text, tool calls, tool results (some hold profile values) and <sources> stay out of
    # memory; the conversation keeps only the question and the answer (src/agent/memory.py).
    return builder.compile(checkpointer=False)


@cache
def answer_loop_graph() -> CompiledStateGraph:
    """Return the compiled answer loop alone (the agent and the tools), for given messages."""
    builder = StateGraph(
        TurnState, context_schema=TurnContext, input_schema=LoopInput, output_schema=LoopOutput
    )
    builder.add_edge(START, "agent")
    _add_answer_loop(builder, END)
    return builder.compile()


def mermaid() -> str:
    """Return the chat graph as a Mermaid diagram, as docs/ARCHITECTURE.md shows it."""
    return chat_graph().get_graph().draw_mermaid()
