"""Dish suggestions for a meal of the coach's plan (T11.9, D27), with a scripted fake model."""

import json
import logging

import pytest

from src import account, chat, config, dishes, guard, llm, metrics
from src import meal_plans as plan_service
from src import recipes as recipe_service
from src.agent import dishes as workflow
from src.store import ai_consents, dish_counts
from src.store.access import NotFound
from src.tools.food import FoodTableError
from tests import store_world as world
from tests.fakes import FOODS, ScriptedTranslator, fake_server_model

PROMPT = "Name well-known dishes from the meal's foods. Test prompt."
OATS, CHICKEN, OTHER = FOODS[0].description, FOODS[1].description, FOODS[2].description
USAGE = {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150}


def _reply(*ideas) -> str:
    """Return a model reply in DishIdeas' JSON."""
    return json.dumps({"dishes": list(ideas)})


def _idea(name="Chicken porridge", foods=((OATS, 150.0), (CHICKEN, 100.0)), basics=("salt",)):
    """Return one dish the model names."""
    return {
        "dish": name,
        "foods": [{"food": food, "grams": grams} for food, grams in foods],
        "basics": list(basics),
    }


GOOD = _reply(_idea(), _idea(name="Oats with chicken", foods=((OATS, 200.0), (CHICKEN, 50.0))))


@pytest.fixture
def world_with_plan(store_conn):
    """Build the world with the sharing gymer's plan and consent (d)."""
    return build_plan_world(store_conn)


def build_plan_world(store_conn):
    """Build the world; coach A saves the sharing gymer's plan; the gymer gives consent (d)."""
    found = world.build(store_conn)
    # Breakfast: oats 200 g and chicken 300 g; dinner: oats 150 g and the third food 100 g.
    rows = [
        ("breakfast", OATS, 200.0),
        ("breakfast", CHICKEN, 300.0),
        ("dinner", OATS, 150.0),
        ("dinner", OTHER, 100.0),
    ]
    plan_service.save_meal_plan(store_conn, world.COACH_A, world.SHARED, rows, table=FOODS)
    ai_consents.give(store_conn, world.SHARED, dishes.PURPOSE, dishes.consent_version())
    return found


def _recipe(conn, name="Oat bowl", rows=((OATS, 100.0), (CHICKEN, 100.0)), coach=world.COACH_A):
    """Save a coach's recipe; return its ID."""
    return recipe_service.save_recipe(
        conn, coach, None, name=name, steps="Cook it.", rows=list(rows), table=FOODS
    )


def _model(*replies, usage=None) -> ScriptedTranslator:
    """Return a fake dish model that gives the replies in order and records each request."""
    return ScriptedTranslator(plans=list(replies), model_name=config.DISH_MODEL, usage=usage)


def _context(model, **changes) -> workflow.DishContext:
    """Return a run's context on the test's store, with the fake model and the test foods."""
    values = {
        "store_path": config.STORE_PATH,
        "prompt": chat.Prompt(PROMPT),
        "chat_model": lambda: model,
        "food_table": FOODS,
        **changes,
    }
    return workflow.DishContext(**values)


def _start(model, meal="breakfast", user=world.SHARED, suggester=None, **changes):
    """Press the button for a meal; return the suggester and the result."""
    suggester = suggester or workflow.Suggester()
    result = suggester.start(_context(model, **changes), user, meal, "en")
    return suggester, result


def _meals(conn, user=world.SHARED) -> list[tuple]:
    """Return the user's meal items logged today (food, grams, meal, recipe mark)."""
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT food_name, grams, meal, from_recipe FROM meal_items "
            "WHERE user_id = ? AND consumed_on = ? ORDER BY id",
            (user, metrics.berlin_day().isoformat()),
        )
    ]


def _used(conn, user=world.SHARED) -> int:
    """Return the user's AI suggestions counted today."""
    return dish_counts.used_on(conn, user, metrics.berlin_day())


def _names(result) -> list[str]:
    """Return the names of the dishes a result offers."""
    return [dish["dish_name"] for dish in result.dishes]


# --- The coach's recipes first, scaled in code, with no model call ------------------------------


def test_the_coach_s_recipes_that_fill_the_list_need_no_model_and_no_count(
    store_conn, world_with_plan
):
    """Three fitting recipes fill the list: the model is never called and nothing counts."""
    for n in range(4):
        _recipe(store_conn, name=f"Bowl {n}", rows=((OATS, 100.0 - n), (CHICKEN, 100.0)))
    model = _model(GOOD)
    _, result = _start(model)
    assert result.outcome == "pending" and result.waiting == "pick"
    assert len(result.dishes) == config.DISH_MAX_SUGGESTIONS
    assert {dish["source"] for dish in result.dishes} == {"recipe"}
    assert model.calls == []
    assert _used(store_conn) == 0
    assert result.counts["model_calls"] == 0


def test_with_fewer_recipes_the_model_fills_the_list_after_them(store_conn, world_with_plan):
    """One recipe, then the model's dishes that pass the checks; the call counts once."""
    _recipe(store_conn)
    model = _model(GOOD, usage=USAGE)
    suggester, result = _start(model)
    assert [dish["source"] for dish in result.dishes] == ["recipe", "model", "model"]
    assert _names(result) == ["Oat bowl", "Chicken porridge", "Oats with chicken"]
    assert len(model.calls) == 1
    assert _used(store_conn) == 1
    assert "<count>\n2\n</count>" in model.calls[0][1].content
    # The run's tokens are recorded for the page to price, as the chat's are.
    (call,) = suggester.recorder.calls
    assert (call.step, call.input_tokens, call.output_tokens) == (
        config.USAGE_STEP_DISHES,
        120,
        30,
    )


def test_the_model_gets_no_recipe_and_no_other_meal(store_conn, world_with_plan):
    """Only the slot's foods and grams go out: not the recipe, not dinner's foods."""
    _recipe(store_conn, name="CANARY-RECIPE bowl")
    model = _model(GOOD)
    _start(model)
    sent = "\n".join(message.content for message in model.calls[0])
    assert "CANARY-RECIPE" not in sent and "Cook it." not in sent
    assert "200.0 g" in sent and "300.0 g" in sent and "150.0 g" not in sent


# --- Consent (d), the instruction and the limits, before any model call --------------------------


@pytest.mark.parametrize("given", ["none", "other_purpose", "other_text", "withdrawn"])
def test_without_consent_d_the_plan_reaches_no_model_and_only_recipes_show(
    store_conn, world_with_plan, given
):
    """No consent, another purpose's, another text's or a withdrawn one: no call, no count."""
    ai_consents.withdraw(store_conn, world.SHARED, dishes.PURPOSE)
    if given == "other_purpose":
        ai_consents.give(store_conn, world.SHARED, "message_drafts", dishes.consent_version())
    elif given == "other_text":
        ai_consents.give(store_conn, world.SHARED, dishes.PURPOSE, "0123456789ab")
    elif given == "withdrawn":
        ai_consents.give(store_conn, world.SHARED, dishes.PURPOSE, dishes.consent_version())
        ai_consents.withdraw(store_conn, world.SHARED, dishes.PURPOSE)
    _recipe(store_conn)
    model = _model(GOOD)
    _, result = _start(model)
    assert model.calls == []
    assert _names(result) == ["Oat bowl"]
    assert result.note == "no_consent"
    assert _used(store_conn) == 0


def test_consent_d_is_read_again_right_before_the_call(store_conn, world_with_plan):
    """A run whose consent version is not the stored one (a changed text) calls nothing."""
    model = _model(GOOD)
    _, result = _start(model, consent_version="abcdef012345")
    assert model.calls == [] and result.outcome == "nothing" and result.note == "no_consent"


def test_without_consent_and_without_recipes_nothing_is_offered(store_conn, world_with_plan):
    """No fitting recipe and no consent: the run ends with nothing, and nothing is called."""
    ai_consents.withdraw(store_conn, world.SHARED, dishes.PURPOSE)
    model = _model(GOOD)
    _, result = _start(model)
    assert (result.outcome, result.note, model.calls) == ("nothing", "no_consent", [])


def test_a_missing_instruction_leaves_the_recipes_and_calls_nothing(store_conn, world_with_plan):
    """No prompt file: the coach's recipes are still offered, no model call, no count."""
    _recipe(store_conn)
    model = _model(GOOD)
    _, result = _start(model, prompt=None)
    assert model.calls == [] and _names(result) == ["Oat bowl"]
    assert result.note == "prompt_missing" and _used(store_conn) == 0


def test_at_the_daily_limit_no_model_is_called(store_conn, world_with_plan, monkeypatch):
    """The day's limit reached: the recipes only, a note, no call and no new count."""
    monkeypatch.setattr(config, "DISH_DAILY_LIMIT", 2)
    for _ in range(2):
        dish_counts.try_count(store_conn, world.SHARED, metrics.berlin_day(), 2)
    _recipe(store_conn)
    model = _model(GOOD)
    _, result = _start(model)
    assert model.calls == [] and result.note == "daily_limit" and _used(store_conn) == 2


def test_each_model_backed_suggestion_counts_until_the_limit(
    store_conn, world_with_plan, monkeypatch
):
    """With a limit of 2, the first two presses call the model, the third does not."""
    monkeypatch.setattr(config, "DISH_DAILY_LIMIT", 2)
    model = _model(GOOD, GOOD, GOOD)
    notes = [_start(model)[1].note for _ in range(3)]
    assert notes == ["", "", "daily_limit"]
    assert len(model.calls) == 2 and _used(store_conn) == 2


def test_the_session_limiter_stops_the_call_and_nothing_counts(store_conn, world_with_plan):
    """A session at its limit of model requests: no call, and the day's count is untouched."""
    limiter = guard.RateLimiter(per_session=1)
    assert limiter.try_acquire() is None  # the session's one request, spent elsewhere
    model = _model(GOOD)
    _, result = _start(model, limiter=limiter)
    assert model.calls == [] and result.note == "session_limit" and _used(store_conn) == 0


def test_a_short_burst_waits_for_the_window_and_is_not_the_session_s_end(
    store_conn, world_with_plan
):
    """The limiter's per-minute window refused: its own note, no call and no count."""
    limiter = guard.RateLimiter(per_window=1, window_seconds=60)
    assert limiter.try_acquire() is None  # one request a moment ago
    model = _model(GOOD)
    _, result = _start(model, limiter=limiter)
    assert model.calls == [] and _used(store_conn) == 0
    assert result.note == "rate_window"


class _StoreLimiter:
    """The store's limiter (T11.68) refusing with the given reason."""

    def __init__(self, reason: guard.Rejection):
        """Keep the reason to refuse with."""
        self.reason = reason

    def try_acquire(self) -> guard.GuardResult:
        """Refuse, as the store's limiter does."""
        params = {"limit": 1} if self.reason is guard.Rejection.RATE_DAY else {}
        return guard.reject_rate(self.reason, **params)


@pytest.mark.parametrize("reason", [guard.Rejection.RATE_DAY, guard.Rejection.LIMIT_UNAVAILABLE])
def test_the_store_s_limiter_stops_the_call_and_nothing_counts(store_conn, world_with_plan, reason):
    """The day used up, or the limit unreadable: its own note, no call and no count (T11.68)."""
    model = _model(GOOD)
    _, result = _start(model, limiter=_StoreLimiter(reason))
    assert model.calls == [] and _used(store_conn) == 0
    assert result.note == reason.value


def test_the_spend_ceiling_stops_the_call_before_the_day_s_count(store_conn, world_with_plan):
    """At the ceiling the metered client refuses before the dish count: none of it is used."""
    from src import spend
    from src.store import spend as spend_store

    spend_store.add(store_conn, metrics.berlin_day(), 0, spend.ceiling_micro_usd())
    model = _model(GOOD)
    metered = spend.MeteredChatModel(model, spend.SpendMeter(lambda: config.STORE_PATH))
    _, result = _start(model, chat_model=lambda: metered)
    assert model.calls == [] and _used(store_conn) == 0
    assert result.note == "model_setup" and result.error_code == "llm.spend_ceiling"


@pytest.mark.parametrize(
    ("error", "code"),
    [(config.MissingAPIKeyError(), "key.missing"), (config.SecretsFileError(), "key.secrets_file")],
)
def test_a_client_that_cannot_be_built_sends_nothing_and_counts_nothing(
    store_conn, world_with_plan, error, code
):
    """A missing key or a broken secrets file: no request left the app, so no suggestion counts."""
    _recipe(store_conn)

    def broken():
        """Fail as building the real client does without a usable key."""
        raise error

    _, result = _start(_model(GOOD), chat_model=broken)
    assert _used(store_conn) == 0 and result.counts["model_calls"] == 0
    assert (result.note, result.error_code) == ("model_setup", code)
    assert _names(result) == ["Oat bowl"]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (llm.LLMError(diagnostic="boom"), "llm.error"),
        (llm.InvalidReplyError(diagnostic="off"), "llm.invalid_reply"),
    ],
)
def test_a_failed_call_still_counts_and_the_recipes_are_still_offered(
    store_conn, world_with_plan, error, code
):
    """The call was made (and paid for): it counts; the run offers the recipes with a note."""
    _recipe(store_conn)
    model = _model(error)
    _, result = _start(model)
    assert len(model.calls) == 1 and _used(store_conn) == 1
    assert _names(result) == ["Oat bowl"] and result.note == "model_error"
    assert result.error_code == code


def test_grams_outside_the_schema_s_bounds_are_an_invalid_reply(store_conn, world_with_plan):
    """The real client's SDK refuses the whole reply: counted, recipes offered, invalid reply."""
    _recipe(store_conn)
    reply = _reply(_idea(foods=((OATS, config.SCHEMA_GRAMS_RANGE[1] + 1),)), _idea(name="Other"))
    _, result = _start(fake_server_model(reply, model=config.DISH_MODEL))
    assert _used(store_conn) == 1 and _names(result) == ["Oat bowl"]
    assert (result.note, result.error_code) == ("model_error", "llm.invalid_reply")


def test_a_call_whose_dishes_all_fail_the_checks_counts_and_shows_none(store_conn, world_with_plan):
    """A food outside the plan and a made-up amount: both dropped, the call still counted."""
    reply = _reply(
        _idea(foods=(("Beef, ground, raw", 100.0),)),
        _idea(name="Big oats", foods=((OATS, 900.0),)),
    )
    model = _model(reply)
    _, result = _start(model)
    assert (result.outcome, result.note, result.counts["dropped"]) == (
        "nothing",
        "all_dropped",
        2,
    )
    assert _used(store_conn) == 1


def test_a_dish_name_with_a_medical_condition_is_dropped(store_conn, world_with_plan):
    """The domain guardrails run on the model's names: a diabetic dish is never shown."""
    model = _model(_reply(_idea(name="Diabetic oat porridge"), _idea(name="Plain porridge")))
    _, result = _start(model)
    assert _names(result) == ["Plain porridge"] and result.counts["dropped"] == 1


# --- Two pauses: the pick, then the approval; nothing logged without it -------------------------


def test_a_recipe_is_logged_through_its_path_only_after_the_pick_and_the_approval(
    store_conn, world_with_plan
):
    """Pick, then approve: the recipe's foods at the scaled portion, marked from_recipe."""
    recipe_id = _recipe(store_conn)
    model = _model(GOOD)
    suggester, result = _start(model)
    before = _meals(store_conn)
    picked = suggester.choose(_context(model), 0)
    assert picked.outcome == "pending" and picked.waiting == "confirm"
    assert picked.picked["recipe_id"] == recipe_id
    assert _meals(store_conn) == before  # the pick logs nothing
    done = suggester.decide(_context(model), approve=True, day=metrics.berlin_day())
    assert (done.outcome, done.logged, done.logged_recipe) == ("logged", 2, recipe_id)
    assert _meals(store_conn)[len(before) :] == [
        (OATS, 200.0, "breakfast", recipe_id),
        (CHICKEN, 200.0, "breakfast", recipe_id),
    ]
    assert suggester.pending() is None


def test_a_model_dish_is_logged_as_plain_entries_with_the_usda_values(store_conn, world_with_plan):
    """The model's dish: its foods at its grams, no recipe mark, the basics never logged."""
    model = _model(GOOD)
    suggester, _ = _start(model)
    before = _meals(store_conn)
    suggester.choose(_context(model), 0)
    done = suggester.decide(_context(model), approve=True, day=metrics.berlin_day())
    assert (done.outcome, done.logged, done.logged_recipe) == ("logged", 2, None)
    assert _meals(store_conn)[len(before) :] == [
        (OATS, 150.0, "breakfast", None),
        (CHICKEN, 100.0, "breakfast", None),
    ]
    kcal = store_conn.execute(
        "SELECT kcal FROM meal_items WHERE user_id = ? ORDER BY id DESC LIMIT 2", (world.SHARED,)
    ).fetchall()
    assert sorted(row[0] for row in kcal) == pytest.approx([120.0, 570.0])


def test_going_back_or_stopping_logs_nothing(store_conn, world_with_plan):
    """Back from the approval returns to the list; stopping ends the run; nothing is logged."""
    model = _model(GOOD)
    suggester, _ = _start(model)
    before = _meals(store_conn)
    suggester.choose(_context(model), 1)
    back = suggester.decide(_context(model), approve=False)
    assert (back.outcome, back.waiting) == ("pending", "pick")
    stopped = suggester.choose(_context(model), None)
    assert stopped.outcome == "stopped" and suggester.pending() is None
    assert _meals(store_conn) == before
    assert len(model.calls) == 1  # going back asks the model nothing


@pytest.mark.parametrize("index", [-1, 3, 99, True, "0", 0.0])
def test_a_pick_that_is_not_one_of_the_dishes_stops_the_run(store_conn, world_with_plan, index):
    """Only an index of a dish shown picks it; anything else ends the run with nothing logged."""
    model = _model(GOOD)
    suggester, _ = _start(model)
    before = _meals(store_conn)
    result = suggester._resume(_context(model), {"pick": index}, "pick")
    assert result.outcome == "stopped" and _meals(store_conn) == before


def test_a_day_outside_the_diary_s_window_asks_again(store_conn, world_with_plan):
    """A day too far back: the approval pauses again with the diary's message, nothing logged."""
    model = _model(GOOD)
    suggester, _ = _start(model)
    before = _meals(store_conn)
    suggester.choose(_context(model), 0)
    old = metrics.berlin_day().replace(year=2000)
    result = suggester.decide(_context(model), approve=True, day=old)
    assert (result.outcome, result.waiting, result.error) == (
        "pending",
        "confirm",
        "diary.day_range",
    )
    assert _meals(store_conn) == before


def test_a_plan_changed_after_the_pick_logs_nothing(store_conn, world_with_plan):
    """The coach lowers breakfast's oats before the approval: the dish no longer fits."""
    model = _model(GOOD)
    suggester, _ = _start(model)
    suggester.choose(_context(model), 0)
    rows = [
        ("breakfast", OATS, 100.0),
        ("breakfast", CHICKEN, 300.0),
        ("dinner", OATS, 250.0),
        ("dinner", OTHER, 300.0),
    ]
    plan_service.save_meal_plan(store_conn, world.COACH_A, world.SHARED, rows, table=FOODS)
    before = _meals(store_conn)
    result = suggester.decide(_context(model), approve=True, day=metrics.berlin_day())
    assert result.outcome == "changed" and _meals(store_conn) == before


def test_a_recipe_edited_after_the_pick_logs_nothing(store_conn, world_with_plan):
    """The coach changes the recipe's foods before the approval: nothing is logged."""
    recipe_id = _recipe(store_conn)
    model = _model(GOOD)
    suggester, _ = _start(model)
    suggester.choose(_context(model), 0)
    recipe_service.save_recipe(
        store_conn,
        world.COACH_A,
        recipe_id,
        name="Oat bowl",
        steps="Cook it.",
        rows=[(OATS, 50.0)],
        table=FOODS,
    )
    before = _meals(store_conn)
    result = suggester.decide(_context(model), approve=True, day=metrics.berlin_day())
    assert result.outcome == "changed" and _meals(store_conn) == before


# --- Who may ask ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("user", "outcome"),
    [(world.UNSHARED, "no_plan"), (world.ENDED, "no_plan"), (world.COACH_A, "profile_first")],
)
def test_only_a_gymer_with_a_plan_gets_dishes(store_conn, world_with_plan, user, outcome):
    """A gymer with no plan (or an ended coach's) gets none; a coach has no profile; no call."""
    model = _model(GOOD)
    _, result = _start(model, user=user)
    assert result.outcome == outcome and model.calls == []


def test_a_meal_with_no_food_in_the_plan_gets_no_dishes(store_conn, world_with_plan):
    """Lunch is not in the plan: the run ends at once with nothing called."""
    model = _model(GOOD)
    _, result = _start(model, meal="lunch")
    assert result.outcome == "no_plan" and model.calls == []


class _UnreadableTable:
    """A USDA table that fails when read, as a missing or broken file does."""

    def __iter__(self):
        """Fail as the table's loader does."""
        raise FoodTableError("broken")


def test_an_unreadable_food_table_drops_the_ai_s_dishes_and_keeps_the_call_counted(
    store_conn, world_with_plan
):
    """The table cannot be read to check the AI's dishes: none shown, the recipe kept, counted."""
    _recipe(store_conn)
    suggester, result = _start(_model(GOOD), food_table=_UnreadableTable())
    assert (result.note, result.error_code) == ("food_table", "diary.food_table")
    assert _names(result) == ["Oat bowl"] and result.counts["model_calls"] == 1
    assert _used(store_conn) == 1


def test_an_unreadable_food_table_with_no_recipe_ends_the_run(store_conn, world_with_plan):
    """No recipe fits and the table cannot be read: the run ends with nothing and is forgotten."""
    suggester, result = _start(_model(GOOD), food_table=_UnreadableTable())
    assert (result.outcome, result.error_code) == ("nothing", "diary.food_table")
    assert suggester.thread_id is None and suggester.pending() is None
    assert _meals(store_conn) == []


def test_an_account_gone_meanwhile_ends_the_run_with_its_log_line(
    store_conn, world_with_plan, monkeypatch, caplog
):
    """The store no longer knows the gymer at the consent's read: not_found, logged, forgotten."""

    def gone(*args, **kwargs):
        """Answer as the store does for a user deleted in another tab."""
        raise NotFound

    monkeypatch.setattr(ai_consents, "is_given", gone)
    caplog.set_level(logging.INFO, logger="src.agent.dishes")
    model = _model(GOOD)
    suggester, result = _start(model)
    assert (result.outcome, result.error_code) == ("not_found", None)
    assert suggester.thread_id is None and model.calls == []
    (line,) = [record for record in caplog.records if record.msg == "dish_suggestions"]
    assert (line.code, line.kind, line.model_calls) == ("not_found", "run", 0)


def test_a_store_failure_ends_the_run_with_its_log_line(
    store_conn, world_with_plan, monkeypatch, caplog
):
    """The store cannot be opened mid-run: not_found with its code, one log line with the code."""

    def unavailable(*args, **kwargs):
        """Fail as opening a broken store does."""
        raise account.StoreUnavailable

    monkeypatch.setattr(ai_consents, "is_given", unavailable)
    caplog.set_level(logging.INFO, logger="src.agent.dishes")
    suggester, result = _start(_model(GOOD))
    assert (result.outcome, result.error_code) == ("not_found", "account.store_unavailable")
    assert suggester.thread_id is None
    (line,) = [record for record in caplog.records if record.msg == "dish_suggestions"]
    assert (line.code, line.reason) == ("not_found", "account.store_unavailable")


def test_the_run_is_forgotten_once_it_ends(store_conn, world_with_plan):
    """After logging, the thread's checkpoints (the plan's foods, the dishes) leave memory."""
    model = _model(GOOD)
    suggester, _ = _start(model)
    thread = suggester.thread_id
    suggester.choose(_context(model), 0)
    suggester.decide(_context(model), approve=True, day=metrics.berlin_day())
    assert suggester.thread_id is None
    assert list(suggester.checkpointer.list({"configurable": {"thread_id": thread}})) == []
