"""Dish suggestions for a meal slot of the coach's plan, as a fixed LangGraph workflow (T11.9, D27).

load -> suggest -> pick (interrupt) -> confirm (interrupt) -> save. The model only names dishes;
the scaling, the nutrients and every check are code (`src/dishes.py`), and the gymer picks a dish
and then approves logging it before anything is written: the course's human-in-the-loop pattern
(D17), with two pauses.

- **load** reads the gymer's active plan (the current coach's) and the coach's recipes, and scales
  the recipes that fit the slot in code (no model call), at most `config.DISH_MAX_SUGGESTIONS`.
- **suggest** runs only when fewer recipes fit. It asks the model only if, in this order: consent
  (d) to the text the gymer reads now holds (read from the store right before the call), the
  owner's instruction is there, the day's count is below `config.DISH_DAILY_LIMIT`, the session's
  limiter allows a call, and the store counts this suggestion for the `Europe/Berlin` day
  (`dish_counts.try_count()`, which a second tab cannot pass at the limit). Any refusal leaves the
  recipes only, with a note why, and calls nothing. A counted call that fails, or whose dishes all
  fail the checks, still counts (it was paid for); its recipes are still offered.
- **pick** pauses with `interrupt()` on the dishes; the gymer picks one (or stops).
- **confirm** pauses again on the picked dish with the day to log it on; the gymer approves (or
  goes back to the list). **save** reads the plan and recipes again and logs only a dish that
  still fits: a coach's recipe through T11.8's path (`recipes.log_recipe()`, so its entries carry
  the `from_recipe` mark the store checks), a model's dish as plain entries in one transaction.

The run is checkpointed in the session's memory only (`InMemorySaver`): a suggestion is not data
until it is logged. Its state holds the plan's foods and the dishes, masked in a trace, and is
forgotten when the run ends. A run's token use is recorded in a `UsageRecorder` the page prices, as
the chat's is.
"""

import dataclasses
import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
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
    config,
    diary,
    dishes,
    guard,
    i18n,
    llm,
    metrics,
    spend,
    tracing,
    usage,
)
from src import recipes as recipe_service
from src.store import ai_consents, dish_counts, recipes, records
from src.store import meal_plans as store_plans
from src.store.access import NotFound
from src.store.values import StoreValueError
from src.tools.food import Food, FoodTableError

logger = logging.getLogger(__name__)

# How a run ended, or that it waits for the gymer; the page shows a fixed text for each.
Outcome = Literal[
    "pending", "logged", "stopped", "nothing", "no_plan", "profile_first", "changed", "not_found"
]
# Why no model was asked (or its call gave nothing); the page shows a fixed note for each.
Note = Literal[
    "",
    "no_consent",
    "prompt_missing",
    "daily_limit",
    "rate_window",
    "session_limit",
    "rate_day",
    "limit_unavailable",
    "model_setup",
    "model_error",
    "food_table",
    "all_dropped",
]
_RUN_ERRORS = (llm.LLMError, config.MissingAPIKeyError, config.SecretsFileError)
_SETUP_CODES: dict[type, str] = {
    config.SecretsFileError: "key.secrets_file",
    config.MissingAPIKeyError: "key.missing",
}


class DishState(TypedDict, total=False):
    """A run's state, kept in the session's memory: the slot, the dishes, the pick, counts."""

    user_id: str
    meal: str
    lang: str
    plan_items: list[dict]
    dishes: list[dict]
    picked: int | None
    decision: dict | None
    # The i18n key of why the approval could not be logged; the card asks again.
    error: str | None
    note: Note
    error_code: str | None
    recipe_dishes: int
    model_dishes: int
    model_calls: int
    dropped: int
    logged: int
    logged_recipe: int | None
    outcome: Outcome


@dataclass(frozen=True)
class DishContext:
    """What the nodes use but never keep in state: the store, the model, the prompt and checks."""

    store_path: Path
    # The owner's instruction (O20) as read once for this run; None when the file is missing, so
    # the coach's recipes are still offered.
    prompt: chat.Prompt | None
    # The version of consent (d)'s text the gymer reads now; a consent to another is none.
    consent_version: str = field(default_factory=dishes.consent_version)
    # Called only right before a model call, after every check passed.
    chat_model: Callable[[], BaseChatModel] = field(default=lambda: dishes.build_model())
    # The rate limit: the session's, or the user's in the store (T11.68); None in tests that do
    # not test it.
    limiter: guard.Limiter | None = None
    # The run's token use, priced by the page.
    recorder: usage.UsageRecorder | None = None
    # The USDA table; None reads the committed one. Tests pass their own.
    food_table: Sequence[Food] | None = None
    # The day the run counts as today (Europe/Berlin); None for the real day. Tests set it.
    today: date | None = None
    turn_id: str = ""


@dataclass(frozen=True)
class RunResult:
    """How a run or a step ended (or waits), what it waits on, its notes and counts."""

    outcome: Outcome
    meal: str | None = None
    # "pick" while it waits for a dish, "confirm" while it waits for the approval.
    waiting: str | None = None
    dishes: tuple[dict, ...] = ()
    picked: dict | None = None
    error: str | None = None
    note: Note = ""
    error_code: str | None = None
    logged: int = 0
    logged_recipe: int | None = None
    counts: Mapping[str, int] = field(default_factory=dict)


def _today(context: DishContext) -> date:
    """Return the run's today in Europe/Berlin."""
    return context.today or metrics.berlin_day()


def _read(runtime: Runtime[DishContext], user_id: str) -> tuple[list[dict], list[dict]] | str:
    """Return the gymer's active plan's items and their coach's recipes, or an outcome code."""
    with account.open_store(runtime.context.store_path) as conn:
        try:
            diary.check_profile_saved(conn, user_id)
        except diary.DiaryError:
            return "profile_first"
        except NotFound:
            return "not_found"
        plan = store_plans.current_meal_plan(conn, user_id, user_id)
        found = recipes.list_recipes(conn, user_id)
    if plan is None or not plan["items"]:
        return "no_plan"
    return plan["items"], found


def load(state: DishState, runtime: Runtime[DishContext]) -> dict[str, Any]:
    """Read the plan and the coach's recipes; scale the recipes that fit the slot, in code."""
    try:
        found = _read(runtime, state["user_id"])
    except NotFound:
        return {"outcome": "not_found"}
    if isinstance(found, str):
        return {"outcome": found}
    plan_items, coach_recipes = found
    if not dishes.slot_foods(plan_items, state["meal"]):
        return {"outcome": "no_plan"}
    fitting = dishes.recipe_dishes(coach_recipes, plan_items, state["meal"])
    chosen = fitting[: config.DISH_MAX_SUGGESTIONS]
    return {
        "plan_items": plan_items,
        "dishes": chosen,
        "recipe_dishes": len(chosen),
        "model_dishes": 0,
        "model_calls": 0,
        "dropped": 0,
        "logged": 0,
        "note": "",
    }


def _consented(runtime: Runtime[DishContext], user_id: str) -> bool:
    """Return whether the gymer's consent (d) to the current text holds, read from the store now."""
    with account.open_store(runtime.context.store_path) as conn:
        return ai_consents.is_given(conn, user_id, dishes.PURPOSE, runtime.context.consent_version)


def _refusal(state: DishState, runtime: Runtime[DishContext]) -> Note:
    """Return why no model may be asked now (consent, instruction, the day's limit), or ""."""
    context = runtime.context
    if not _consented(runtime, state["user_id"]):
        return "no_consent"
    if context.prompt is None:
        return "prompt_missing"
    with account.open_store(context.store_path) as conn:
        used = dish_counts.used_on(conn, state["user_id"], _today(context))
    return "daily_limit" if used >= config.DISH_DAILY_LIMIT else ""


def _limited(runtime: Runtime[DishContext]) -> dict[str, Any] | None:
    """Return the note of the run's limiter if it refuses a request now, else None."""
    limiter = runtime.context.limiter
    refused = None if limiter is None else limiter.try_acquire()
    if refused is None:
        return None
    if refused.reason == guard.Rejection.RATE_WINDOW:
        # A short wait, not the end of the session's or the day's requests. The page states the
        # window, not the seconds left, which would be stale while the dishes stay on the page.
        return {"note": "rate_window"}
    if refused.reason in (guard.Rejection.RATE_DAY, guard.Rejection.LIMIT_UNAVAILABLE):
        # The store's limit (T11.68): the day's requests used up, or a store that could not count.
        return {"note": refused.reason.value}
    return {"note": "session_limit"}


def _ask_model(
    state: DishState, runtime: Runtime[DishContext], model: BaseChatModel, wanted: int
) -> dishes.DishIdeas:
    """Send the slot's foods to the model and return its dishes, recording the call's tokens."""
    context = runtime.context
    structured = model.with_structured_output(
        dishes.DishIdeas, method="json_schema", include_raw=True
    )
    slot = dishes.slot_foods(state["plan_items"], state["meal"])
    lang = state["lang"] if state["lang"] in i18n.LANGUAGES else "en"
    with llm.mapped_errors():
        reply = structured.invoke(
            dishes.build_messages(context.prompt.text, state["meal"], slot, lang, wanted)
        )
    if not isinstance(reply, Mapping):
        raise llm.InvalidReplyError(diagnostic="dish reply off the schema")
    raw = reply.get("raw")
    if context.recorder is not None:
        context.recorder.add_chat(
            config.USAGE_STEP_DISHES, usage.model_name(model), getattr(raw, "usage_metadata", None)
        )
    parsed = reply.get("parsed")
    if reply.get("parsing_error") is not None or not isinstance(parsed, dishes.DishIdeas):
        raise llm.InvalidReplyError(diagnostic="dish reply off the schema")
    return parsed


def suggest(state: DishState, runtime: Runtime[DishContext]) -> dict[str, Any]:
    """Ask the model for dishes only if every check passes; check each dish in code."""
    found = list(state.get("dishes", ()))
    wanted = config.DISH_MAX_SUGGESTIONS - len(found)
    refusal = _refusal(state, runtime)
    if refusal:
        return {"note": refusal}
    try:
        # Built before anything counts: a missing key or a broken secrets file sends no request,
        # so it uses none of the day's suggestions.
        model = runtime.context.chat_model()
    except _RUN_ERRORS as exc:
        return {"note": "model_setup", "error_code": _failed(exc, runtime)}
    # The rate limit goes before the day's count on purpose: counting first would use up a
    # day's suggestion on a request the limiter then refuses. The other order's one cost: when two
    # tabs reach the day's limit together, the tab the store refuses below has spent one request of
    # the rate limit with no call made.
    limited = _limited(runtime)
    if limited is not None:
        return limited
    try:
        # The daily spend ceiling (T11.68) before the day's count, so a refused call uses none.
        spend.check_before_counting(model)
    except _RUN_ERRORS as exc:
        return {"note": "model_setup", "error_code": _failed(exc, runtime)}
    with account.open_store(runtime.context.store_path) as conn:
        # Counted right before the call, in the store's own check: a call that fails was paid
        # for too, and a second tab cannot pass the limit.
        if not dish_counts.try_count(
            conn, state["user_id"], _today(runtime.context), config.DISH_DAILY_LIMIT
        ):
            return {"note": "daily_limit"}
    update: dict[str, Any] = {"model_calls": state.get("model_calls", 0) + 1}
    try:
        ideas = _ask_model(state, runtime, model, wanted)
    except _RUN_ERRORS as exc:
        # The recipes found are still offered; the call counted, as it was made.
        return {**update, "note": "model_error", "error_code": _failed(exc, runtime)}
    taken = [dish["dish_name"] for dish in found]
    try:
        named, dropped = dishes.checked_model_dishes(
            ideas,
            state["plan_items"],
            state["meal"],
            wanted=wanted,
            taken=taken,
            table=runtime.context.food_table,
        )
    except FoodTableError, OSError, UnicodeDecodeError:
        # The USDA table could not be read, so no AI dish can be checked: none is shown, the
        # recipes still are, and the call made stays in the counts (this step does not raise).
        return {**update, "note": "food_table", "error_code": "diary.food_table"}
    return {
        **update,
        "dishes": [*found, *named],
        "model_dishes": len(named),
        "dropped": state.get("dropped", 0) + dropped,
        "note": "" if named else "all_dropped",
    }


def pick(state: DishState) -> dict[str, Any]:
    """Pause for the gymer's pick of one dish (or a stop)."""
    answer = interrupt({"waiting": "pick", "dishes": state["dishes"]})
    index = answer.get("pick") if isinstance(answer, Mapping) else None
    valid = (
        isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(state["dishes"])
    )
    if not valid:
        return {"picked": None, "outcome": "stopped"}
    return {"picked": index, "error": None}


def confirm(state: DishState) -> dict[str, Any]:
    """Pause for the gymer's approval to log the picked dish (or a step back to the list)."""
    answer = interrupt(
        {
            "waiting": "confirm",
            "picked": state["dishes"][state["picked"]],
            "error": state.get("error"),
        }
    )
    return {"decision": answer if isinstance(answer, Mapping) else {}}


def _day(value: object, today: date) -> date:
    """Return the day to log on if it is a date (or ISO text) within the diary's window."""
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            raise diary.DiaryError("diary.day_range") from None
    return diary.check_day(value, today)


def _still_offered(dish: Mapping, plan_items: list[dict], found: list[dict], meal: str) -> bool:
    """Return True if a picked dish still fits the plan (and, for a recipe, is still the same)."""
    if dish["source"] == "model":
        return dishes.still_fits(dish, plan_items, meal)
    now = next(
        (
            d
            for d in dishes.recipe_dishes(found, plan_items, meal)
            if d["recipe_id"] == dish["recipe_id"]
        ),
        None,
    )
    same = [(f["fdc_id"], f["grams"]) for f in dish["foods"]]
    return now is not None and [(f["fdc_id"], f["grams"]) for f in now["foods"]] == same


def _log(conn, state: DishState, dish: Mapping, day: date, today: date, table) -> int:
    """Log the dish: a recipe through T11.8's path, a model's dish as plain entries."""
    if dish["source"] == "recipe":
        ids = recipe_service.log_recipe(
            conn,
            state["user_id"],
            dish["recipe_id"],
            factor=dish["factor"],
            meal=state["meal"],
            day=day,
        )
        return len(ids)
    diary.check_profile_saved(conn, state["user_id"])
    entries = dishes.meal_entries(dish, state["meal"], day, today, table)
    return len(records.add_meal_items(conn, state["user_id"], entries))


def save(state: DishState, runtime: Runtime[DishContext]) -> dict[str, Any]:
    """Log the picked dish if the gymer approved and it still fits; back to the list if not."""
    decision = state.get("decision") or {}
    if decision.get("approve") is not True:
        return {"picked": None, "decision": None, "error": None}
    dish = state["dishes"][state["picked"]]
    today = _today(runtime.context)
    try:
        day = _day(decision.get("day"), today)
        found = _read(runtime, state["user_id"])
        if isinstance(found, str):
            return {"outcome": "changed" if found == "no_plan" else found, "decision": None}
        plan_items, coach_recipes = found
        if not _still_offered(dish, plan_items, coach_recipes, state["meal"]):
            return {"outcome": "changed", "decision": None}
        with account.open_store(runtime.context.store_path) as conn:
            logged = _log(conn, state, dish, day, today, runtime.context.food_table)
    except diary.DiaryError as exc:
        if exc.code == "recipes.gone":
            return {"outcome": "changed", "decision": None}
        return {"error": exc.code, "decision": None}
    except StoreValueError:
        return {"error": "dishes.log_invalid", "decision": None}
    except NotFound:
        return {"outcome": "not_found", "decision": None}
    return {
        "outcome": "logged",
        "decision": None,
        "logged": logged,
        "logged_recipe": dish["recipe_id"],
    }


def after_load(state: DishState) -> str:
    """Pick from the recipes when they fill the list, else try the model; end on an outcome."""
    if state.get("outcome"):
        return END
    return "pick" if len(state["dishes"]) >= config.DISH_MAX_SUGGESTIONS else "suggest"


def after_suggest(state: DishState) -> str:
    """Pause on the dishes, or end when there is none."""
    if not state.get("dishes"):
        return END
    return "pick"


def after_pick(state: DishState) -> str:
    """Ask for the approval of the picked dish, or end."""
    return END if state.get("outcome") else "confirm"


def after_save(state: DishState) -> str:
    """End once logged (or refused); ask again on a bad day; go back to the list on a no."""
    if state.get("outcome"):
        return END
    if state.get("error"):
        return "confirm"
    return "pick"


def _builder() -> StateGraph:
    """Return the workflow's graph before it is compiled."""
    builder = StateGraph(DishState, context_schema=DishContext)
    builder.add_node("load", load)
    builder.add_node("suggest", suggest)
    builder.add_node("pick", pick)
    builder.add_node("confirm", confirm)
    builder.add_node("save", save)
    builder.add_edge(START, "load")
    builder.add_conditional_edges("load", after_load, ["pick", "suggest", END])
    builder.add_conditional_edges("suggest", after_suggest, ["pick", END])
    builder.add_conditional_edges("pick", after_pick, ["confirm", END])
    builder.add_edge("confirm", "save")
    builder.add_conditional_edges("save", after_save, ["confirm", "pick", END])
    return builder


def mermaid() -> str:
    """Return the workflow's diagram in Mermaid, for the docs."""
    return _builder().compile().get_graph().draw_mermaid()


def _counts(values: Mapping) -> dict[str, int]:
    """Return a run's counts under their log names."""
    return {
        "recipe_dishes": values.get("recipe_dishes", 0),
        "model_dishes": values.get("model_dishes", 0),
        "model_calls": values.get("model_calls", 0),
        "dropped": values.get("dropped", 0),
        "logged": values.get("logged", 0),
    }


class Suggester:
    """One browser session's dish runs: its own InMemorySaver, graph and current thread."""

    def __init__(self) -> None:
        """Start with no run; each press of a meal's button starts a new thread."""
        self.checkpointer = InMemorySaver()
        self.graph = _builder().compile(checkpointer=self.checkpointer)
        self.thread_id: str | None = None
        self.meal: str | None = None
        self.prompt: chat.Prompt | None = None
        # The run's token use, kept for the page to price after each step.
        self.recorder = usage.UsageRecorder()

    def _config(self, turn_id: str) -> RunnableConfig:
        """Return the run's config: its thread, the turn_id and prompt version, the step limit."""
        prompts = {tracing.PROMPT_DISHES_KEY: self.prompt.version} if self.prompt else {}
        return {
            "configurable": {"thread_id": self.thread_id},
            "metadata": tracing.run_metadata(turn_id, prompts),
            "recursion_limit": config.DISH_MAX_STEPS,
        }

    def _result(self, turn_id: str) -> RunResult:
        """Return where the run stands: waiting on a pick or an approval, or how it ended."""
        snapshot = self.graph.get_state(self._config(turn_id))
        values = snapshot.values
        common = {
            "meal": values.get("meal"),
            "note": values.get("note") or "",
            "error_code": values.get("error_code"),
            "counts": _counts(values),
        }
        for paused in snapshot.interrupts:
            found = paused.value
            return RunResult(
                outcome="pending",
                waiting=found["waiting"],
                dishes=tuple(values.get("dishes", ())),
                picked=found.get("picked"),
                error=found.get("error"),
                **common,
            )
        return RunResult(
            outcome=values.get("outcome") or "nothing",
            dishes=tuple(values.get("dishes", ())),
            logged=values.get("logged", 0),
            logged_recipe=values.get("logged_recipe"),
            **common,
        )

    def _run(self, update: object, context: DishContext, kind: str) -> RunResult:
        """Invoke the graph with a start or a resume; the store's failure ends the run."""
        turn_id = str(uuid.uuid4())
        context = dataclasses.replace(context, turn_id=turn_id, recorder=self.recorder)
        try:
            self.graph.invoke(update, self._config(turn_id), context=context)
        except account.StoreUnavailable:
            return self._ended(turn_id, kind, "account.store_unavailable")
        except NotFound:
            # The account was deleted (in another tab) while the run went on: nothing to show.
            return self._ended(turn_id, kind, None)
        except FoodTableError, OSError, UnicodeDecodeError:
            # The USDA table could not be read (as the diary says): nothing is shown. The table is
            # the only file a node reads: the store's errors arrive as StoreUnavailable (a
            # RuntimeError) and the model's are mapped to LLMError, so an OSError is the table's.
            return self._ended(turn_id, kind, "diary.food_table")
        result = self._result(turn_id)
        if result.outcome != "pending":
            self._forget()
        # The note is the suggest step's, so only the run that made it names it: a pick or a
        # decision that ends later is not about that step.
        reason = (result.note or None) if kind == "run" else None
        _log_run(result, turn_id, kind, self.prompt.version if self.prompt else None, reason)
        return result

    def _ended(self, turn_id: str, kind: str, error_code: str | None) -> RunResult:
        """End a run an error stopped: forget it, log its line as every ending does, return it."""
        # The counts are those of the last step that finished. No error stops a step after its
        # model call: suggest checks the AI's dishes against the USDA table inside its own step,
        # so a call made is always in the counts.
        values = self.graph.get_state(self._config(turn_id)).values
        self._forget()
        result = RunResult(outcome="not_found", error_code=error_code, counts=_counts(values))
        prompt_version = self.prompt.version if self.prompt else None
        _log_run(result, turn_id, kind, prompt_version, error_code)
        return result

    def _forget(self) -> None:
        """Delete the current thread's checkpoints (the plan's foods, the dishes) from memory."""
        if self.thread_id is not None:
            self.checkpointer.delete_thread(self.thread_id)
        self.thread_id = None
        self.meal = None

    def start(self, context: DishContext, user_id: str, meal: str, lang: str) -> RunResult:
        """Start a run on the gymer's press for a meal slot: up to the dishes, or its end."""
        self._forget()
        self.thread_id = str(uuid.uuid4())
        self.meal = meal
        self.prompt = context.prompt
        self.recorder = usage.UsageRecorder()
        start: DishState = {"user_id": user_id, "meal": meal, "lang": lang}
        return self._run(start, context, "run")

    def pending(self) -> RunResult | None:
        """Return what the run waits on, or None when no run waits."""
        if self.thread_id is None:
            return None
        result = self._result("")
        return result if result.outcome == "pending" else None

    def _resume(self, context: DishContext, answer: Mapping, kind: str) -> RunResult:
        """Resume the waiting run with the gymer's answer."""
        if self.pending() is None:
            return RunResult(outcome="stopped")
        context = dataclasses.replace(context, prompt=self.prompt)
        return self._run(Command(resume=dict(answer)), context, kind)

    def choose(self, context: DishContext, index: int | None) -> RunResult:
        """Resume the run with the gymer's pick (an index into the dishes), or stop on None."""
        return self._resume(context, {"pick": index}, "pick")

    def decide(self, context: DishContext, *, approve: bool, day: date | None = None) -> RunResult:
        """Resume the run with the gymer's approval to log the dish on a day, or a step back."""
        answer = {"approve": approve, "day": None if day is None else day.isoformat()}
        return self._resume(context, answer, "decision")

    def drop(self) -> None:
        """Forget the run at once (consent withdrawn, the account gone)."""
        self._forget()


def _failed(exc: Exception, runtime: Runtime[DishContext]) -> str:
    """Log a failed model call by its codes only and return the error's i18n key."""
    code = getattr(exc, "code", None) or _SETUP_CODES.get(type(exc), "llm.error")
    logger.warning(
        "llm_error",
        extra={
            "turn_id": runtime.context.turn_id,
            "kind": "dish_suggestions",
            "code": code,
            "status_code": getattr(exc, "status_code", None),
            "diagnostic": getattr(exc, "diagnostic", None) or llm.error_diagnostic(exc),
        },
    )
    return code


def _log_run(
    result: RunResult, turn_id: str, kind: str, prompt_version: str | None, reason: str | None
) -> None:
    """Write one line per run or step: its ID, outcome, reason and counts, never a value."""
    logger.info(
        "dish_suggestions",
        extra={
            "turn_id": turn_id,
            "kind": kind,
            "code": result.outcome,
            # The caller's fixed code: the suggest step's note on a run's line, the error's key on
            # a line an error ended; never a text, and never repeated on a later step's line.
            "reason": reason,
            **result.counts,
            tracing.PROMPT_DISHES_KEY: prompt_version,
        },
    )
