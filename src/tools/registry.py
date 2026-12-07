"""The answer step's tools for LangChain, and the running of the model's tool calls (T4.4).

Each tool is a `StructuredTool` with an explicit `args_schema` that holds only what the model may
send: `lookup_food_nutrition` takes `food` and `grams` (`FoodLookupArgs`), `evaluate_meal_plan` a
list of them (`MealPlanArgs`, T4.5), the energy tools nothing (`NoArgs`): the app gives the energy
and meal plan tools the user's profile when the tools are built, so the model can neither read nor
change it. `run_tool_call()` checks the arguments against the schema itself
before a tool runs (LangChain skips the check for a schema without fields), and every refusal or
failure comes back as a fixed message the model reads as the tool result, never as an exception.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from langchain_core.messages import ToolCall, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, ValidationError

from src import config
from src.profile import UserProfile
from src.prompt_data import escape_prompt_data
from src.tools import client_notes, client_thread, coach_clients
from src.tools.client_notes import NotesResult
from src.tools.client_thread import ThreadResult
from src.tools.coach_clients import (
    ClientListResult,
    ClientNotice,
    ClientWeekResult,
    CoachClients,
)
from src.tools.energy import (
    MacroTargetsResult,
    TdeeResult,
    calculate_macro_targets,
    calculate_tdee,
)
from src.tools.food import (
    Food,
    FoodLookupArgs,
    FoodLookupResult,
    invalid_lookup_message,
    lookup_chosen_food,
)
from src.tools.food_api import FoodSearch, TurnBudget
from src.tools.food_api import lookup as lookup_with_api
from src.tools.meal_plan import (
    MealPlanArgs,
    MealPlanResult,
    evaluate_meal_plan,
    invalid_meal_plan_message,
)

TDEE_TOOL = "calculate_tdee"
MACRO_TOOL = "calculate_macro_targets"
FOOD_TOOL = "lookup_food_nutrition"
MEAL_PLAN_TOOL = "evaluate_meal_plan"
# Every tool here answers a nutrition question, so a training-only conversation is offered none of
# them (T10.5). No tool is training-only.
NUTRITION_TOOLS = frozenset({TDEE_TOOL, MACRO_TOOL, FOOD_TOOL, MEAL_PLAN_TOOL})

# What the model reads about each tool. The profile is never an argument.
TDEE_DESCRIPTION = (
    "Estimate the user's resting energy (BMR) and daily energy needs (TDEE) in kcal/day from the "
    "profile they entered in the app (Mifflin-St Jeor equation times an activity factor). Takes no "
    "arguments: the app supplies the profile. If the user has not added their details, the result "
    "says so."
)
MACRO_DESCRIPTION = (
    "Daily targets for the user's goal from the profile they entered in the app: kcal (never below "
    f"{config.CALORIE_FLOOR_KCAL} kcal/day), protein, carbohydrate and fat in g, % of kcal and "
    "g/kg, with the daily energy needs, the sources' ranges and notes. Takes no arguments: the app "
    "supplies the profile and the goal. If the user has not added their details, the result says "
    "so."
)
FOOD_DESCRIPTION = (
    "Nutrients (kcal, protein, carbohydrate, fat, fiber) in an amount of one food, from the USDA "
    "FoodData Central table (Foundation Foods, SR Legacy and Survey (FNDDS) foods and dishes), "
    "or, for a food not in it, from the USDA FoodData "
    "Central API when the app can reach it (source says which). Check matched_name before using "
    "the values: the closest USDA food may not be the one asked for (e.g. 'pasta' can match a "
    "pasta sauce); if it differs, say so or look up one of the alternatives by its exact name. "
    "The table's names are "
    "English: give the food in English, translating a name the user wrote in another language "
    "(e.g. 'Haferflocken' as 'rolled oats')."
)
MEAL_PLAN_DESCRIPTION = (
    "For a whole day's food only: for one meal or one food, use lookup_food_nutrition instead, as "
    "the comparison is with daily targets. "
    "Total the kcal, protein, carbohydrate, fat and fiber of one day's foods and amounts (USDA "
    "FoodData Central, as in the food lookup) and compare them with the user's "
    "daily targets for their goal from the profile they entered in the app: for each nutrient the "
    "plan's total, the target and the gap, and for kcal and protein whether the total is below, "
    "within or above the sources' range. Takes only the list of foods with grams: the app supplies "
    f"the profile and the goal. At most {config.MEAL_PLAN_MAX_ITEMS} foods. Check each food's "
    "matched_name; foods not found are left out of the totals. If the user has not added their "
    "details, the result says so."
)

# The heading of each tool's result in the app and the summary PDF; None is a refused call.
TOOL_TITLES: dict[str | None, str] = {
    TDEE_TOOL: "Daily energy needs",
    MACRO_TOOL: "Daily targets",
    FOOD_TOOL: "Food lookup",
    MEAL_PLAN_TOOL: "Meal plan check",
    # A coach's chat only (T9.17).
    coach_clients.LIST_TOOL: "Your clients this week",
    coach_clients.WEEK_TOOL: "A client's week",
    # A coach's chat only (T11.6a).
    client_thread.THREAD_TOOL: "A client's messages",
    # A coach's chat only (T11.16).
    client_notes.NOTES_TOOL: "Notes about a client",
    None: "Tool call not run",
}

ToolStatus = Literal["ok", "found", "not_found", "invalid", "profile_needed", "error"]


class NoArgs(BaseModel):
    """The arguments of a tool that takes none: any field the model sends is refused."""

    model_config = ConfigDict(extra="forbid")


class ToolNotice(BaseModel):
    """A tool result without values: the profile is needed, the call was invalid or failed."""

    status: Literal["profile_needed", "invalid", "error"]
    message: str


class MacroToolResult(BaseModel):
    """calculate_macro_targets' result: the daily energy needs and the targets for the goal."""

    status: Literal["ok", "invalid"]
    message: str
    energy_needs: TdeeResult
    targets: MacroTargetsResult


ToolResult = (
    TdeeResult
    | MacroToolResult
    | FoodLookupResult
    | MealPlanResult
    | ToolNotice
    | ClientListResult
    | ClientWeekResult
    | ClientNotice
    | ThreadResult
    | NotesResult
)


@dataclass(frozen=True)
class ToolRun:
    """One tool call of the model and its result, as the UI shows it."""

    # The tool's name, or None when the model named a tool that does not exist.
    name: str | None
    status: ToolStatus
    result: ToolResult


def _profile_needed() -> ToolNotice:
    """Return the result of an energy tool called before the user added their details."""
    return ToolNotice(status="profile_needed", message=config.PROFILE_NEEDED_MESSAGE)


def _energy_needs(profile: UserProfile) -> TdeeResult:
    """Return calculate_tdee's result for the profile."""
    return calculate_tdee(
        profile.weight_kg, profile.height_cm, profile.age, profile.sex, profile.activity
    )


def macro_targets(profile: UserProfile) -> MacroToolResult | ToolNotice:
    """Return the daily targets for the profile's goal with its energy needs; no model call."""
    # Shared by calculate_macro_targets, evaluate_meal_plan (T4.5) and the app's own views (the
    # summary PDF, T5.2; the sidebar card and the My targets tab, T4.7), so they always agree.
    needs = _energy_needs(profile)
    if needs.tdee_kcal is None:
        # Not reached for a validated profile: its ranges are the tools' ranges.
        return ToolNotice(status="error", message=config.TOOL_FAILED_MESSAGE)
    targets = calculate_macro_targets(profile.weight_kg, profile.goal, needs.tdee_kcal)
    return MacroToolResult(
        status=targets.status, message=targets.message, energy_needs=needs, targets=targets
    )


def _no_arguments_message(_: ValidationError) -> str:
    """Return the fixed message for an energy tool called with any argument."""
    return config.NO_ARGUMENTS_MESSAGE


def build_tools(
    profile: UserProfile | None,
    table: Sequence[Food] | None = None,
    food_api: FoodSearch | None = None,
    client_names: Sequence[str] = (),
    clients: CoachClients | None = None,
    api_open: Callable[[], bool] | None = None,
) -> dict[str, StructuredTool]:
    """Return the tools by name, bound to this profile (or None) and a coach's clients (T9.17)."""
    # `table` replaces the committed foods table (tests); the model can never set it. Run the
    # model's calls only through run_tool_call(): LangChain's own `tool.invoke()` skips the check
    # for the NoArgs tools and would run them with the model's extra fields dropped. `food_api`
    # (T9.9) is the FoodData Central search the food tool asks when the table has no match; None (no
    # key, the evaluation run, the tests) keeps the table alone. The tools are built once per turn,
    # so the budget bounds one turn's searches. The meal plan tool never asks the API: T9.9 limits
    # it to the chat's food tool. `client_names` are a coach's clients' names (T9.7): a food name
    # holding one is not sent to the API. `api_open` is asked at each lookup (T11.6a): False
    # while the turn holds a client's thread, as consent (b) names no USDA, so the table alone.
    budget = TurnBudget()

    def tdee() -> TdeeResult | ToolNotice:
        """Return the energy needs of the profile, or "profile needed"."""
        return _profile_needed() if profile is None else _energy_needs(profile)

    def macros() -> MacroToolResult | ToolNotice:
        """Return the daily targets for the profile's goal, or "profile needed"."""
        return _profile_needed() if profile is None else macro_targets(profile)

    def food(food: str, grams: float) -> FoodLookupResult:
        """Return the nutrients of the food for the grams: the table, then the API if not found."""
        api = food_api if api_open is None or api_open() else None
        return lookup_with_api(food, grams, api, budget, table, client_names)

    def meal_plan(items: list[dict]) -> MealPlanResult | ToolNotice:
        """Return the foods' totals against the profile's daily targets, or "profile needed"."""
        if profile is None:
            return _profile_needed()
        daily = macro_targets(profile)
        if not isinstance(daily, MacroToolResult) or daily.status != "ok":
            # Not reached for a validated profile, as above.
            return ToolNotice(status="error", message=config.TOOL_FAILED_MESSAGE)
        return evaluate_meal_plan(items, daily.targets, table)

    tools = {
        TDEE_TOOL: StructuredTool.from_function(
            func=tdee,
            name=TDEE_TOOL,
            description=TDEE_DESCRIPTION,
            args_schema=NoArgs,
            handle_validation_error=_no_arguments_message,
        ),
        MACRO_TOOL: StructuredTool.from_function(
            func=macros,
            name=MACRO_TOOL,
            description=MACRO_DESCRIPTION,
            args_schema=NoArgs,
            handle_validation_error=_no_arguments_message,
        ),
        FOOD_TOOL: StructuredTool.from_function(
            func=food,
            name=FOOD_TOOL,
            description=FOOD_DESCRIPTION,
            args_schema=FoodLookupArgs,
            handle_validation_error=invalid_lookup_message,
        ),
        MEAL_PLAN_TOOL: StructuredTool.from_function(
            func=meal_plan,
            name=MEAL_PLAN_TOOL,
            description=MEAL_PLAN_DESCRIPTION,
            args_schema=MealPlanArgs,
            handle_validation_error=invalid_meal_plan_message,
        ),
    }
    if clients is not None:
        # Only a coach's chat reads the coach's clients, through the coach's session (T9.17), and
        # their threads, with each client's consent (b) for the chat (T11.6a).
        tools.update(coach_clients.build_tools(clients, _no_arguments_message))
        tools[client_thread.THREAD_TOOL] = client_thread.build_tool(clients)
        # The coach's approved notes about a client, with the client's consent (e) (T11.16).
        tools[client_notes.NOTES_TOOL] = client_notes.build_tool(clients)
    return tools


# The fixed message for arguments that fail a tool's schema; none repeats what was sent.
_INVALID_MESSAGES: dict[str, Callable[[ValidationError], str]] = {
    TDEE_TOOL: _no_arguments_message,
    MACRO_TOOL: _no_arguments_message,
    FOOD_TOOL: invalid_lookup_message,
    MEAL_PLAN_TOOL: invalid_meal_plan_message,
    coach_clients.LIST_TOOL: _no_arguments_message,
    coach_clients.WEEK_TOOL: coach_clients.invalid_week_message,
    client_thread.THREAD_TOOL: client_thread.invalid_thread_message,
    client_notes.NOTES_TOOL: client_notes.invalid_notes_message,
}


def _run(tool: StructuredTool, args: object) -> ToolResult:
    """Check the arguments against the tool's schema, then run it; refuse or fail with a notice."""
    # Every tool from build_tools() has a Pydantic schema and a function.
    schema = cast(type[BaseModel], tool.args_schema)
    func = cast(Callable[..., ToolResult], tool.func)
    try:
        checked = schema.model_validate(args)
    except ValidationError as exc:
        return ToolNotice(status="invalid", message=_INVALID_MESSAGES[tool.name](exc))
    try:
        result = func(**checked.model_dump())
    except Exception:
        # A missing or broken foods table (FoodTableError) or a bug: the model and the user get
        # the fixed message, never the exception's text.
        return ToolNotice(status="error", message=config.TOOL_FAILED_MESSAGE)
    return result


def run_chosen_food_lookup(
    food: object, grams: object, table: Sequence[Food] | None = None
) -> FoodLookupResult | ToolNotice:
    """Look up a food chosen in the Food lookup tab's dropdown: exact, never an exception."""
    # Not a tool call: no model and no schema of the model's; the name must be one of the table's.
    try:
        return lookup_chosen_food(food, grams, table)
    except Exception:
        # A missing or broken foods table: the fixed message, never the exception's text.
        return ToolNotice(status="error", message=config.TOOL_FAILED_MESSAGE)


def tool_message(call_id: str, result: ToolResult, name: str | None = None) -> ToolMessage:
    """Return the message that gives the model a tool result as JSON, escaped like the blocks."""
    failed = result.status in ("invalid", "error")
    # A USDA name could hold a delimiter look-alike ("</user_input>"): escaped as in the prompt's
    # blocks (T3.4), so no tool result can look like a block. The JSON stays valid.
    return ToolMessage(
        escape_prompt_data(result.model_dump_json()),
        tool_call_id=call_id,
        name=name,
        status="error" if failed else "success",
    )


def run_tool_call(
    tools: Mapping[str, StructuredTool], call: ToolCall
) -> tuple[ToolMessage, ToolRun]:
    """Run one tool call of the model; return the message for the model and the run for the UI."""
    tool = tools.get(call["name"])
    if tool is None:
        result: ToolResult = ToolNotice(status="invalid", message=config.UNKNOWN_TOOL_MESSAGE)
    else:
        result = _run(tool, call["args"])
    name = tool.name if tool is not None else None
    return tool_message(call["id"] or "", result, name), ToolRun(name, result.status, result)


def refused_call(call_id: str, message: str) -> tuple[ToolMessage, ToolRun]:
    """Answer a tool call that is not run (bad JSON, too many calls) with a fixed message."""
    result = ToolNotice(status="invalid", message=message)
    return tool_message(call_id, result), ToolRun(None, "invalid", result)
