"""Measure the agent's two workflows on synthetic data: drafts from messages and dishes (T11.12a).

    python -m scripts.run_draft_evaluation [--repeat N] [fixture]

Run it with -m from the checkout you mean to test (as scripts/run_evaluation.py): a plain
`python scripts/...` can import `src` from another checkout through the editable install.

Needs the OpenRouter key and the owner's fixture (O22, `config.DRAFT_EVAL_FIXTURE_PATH`; its
format in `src/eval_drafts.py`). Before any model call it runs the input guard on every message
offline and stops (exit 2) if a message the fixture marks "refuse" (an injury, an injection) would
pass, so none of them reaches the real model (OpenRouter's terms ask for approval of red teaming).
A "pass" message is sent if the guard misses it, so the fixture keeps adversarial wording in
"refuse" messages only (its format in `src/eval_drafts.py`).

The run builds a store of its own in a temporary folder, with synthetic users only: a coach and a
gymer who gave consent (a), and for the dishes one more gymer per asking (consent (d), the demo's
meal plan for them, no recipe, so the model is always asked; one gymer per asking keeps each under
the daily limit). Each message is sent in the gymer's thread and drafted by T11.5's workflow on
its own (`Drafter.start()`), timed from the press to its cards, which are then all rejected, so
nothing is logged and the next message runs alone. Each meal of the plan is asked once per asking
through T11.9's workflow (`Suggester.start()`), timed to its dishes, which are counted and dropped.
The folder is deleted at the end. Nothing is traced: the runs go inside `tracing.untraced()`, even
when the app's tracing flag is on.

It writes a report with the messages and the cards to gitignored `data/eval_runs/`
(`drafts-<date>-<time>.md`) and, beside it, the results `.json` with IDs, counts, rates and times
only, which `scripts/check_drafts_baseline.py` compares with the committed baseline.

Exit code 0: the run finished (a model error is recorded per message, and makes the results file
one the check refuses). 2: it did not run (no fixture or a broken one, a "refuse" message the
guard passes, a missing prompt or key).
"""

import argparse
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from src import (
    account,
    chat,
    config,
    demo,
    dishes,
    drafting,
    eval_drafts,
    eval_results,
    exercises,
    guard,
    meal_plans,
    observability,
    tracing,
)
from src.agent import dishes as dish_workflow
from src.agent import drafts as draft_workflow
from src.agent import graph
from src.store import access, ai_consents, drafts, invitations, messages, users
from src.tools.food import Food, FoodTableError, load_food_table

# Every message the run sent is younger than this, so a read from it sees them all.
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
COACH_ID = "eval-coach"
GYMER_ID = "eval-gymer"
# The made-up profile every evaluation gymer saves (a coach's code needs one, T11.17).
PROFILE = demo.PROFILES[demo.SHARING_GYMER.id]


@dataclass(frozen=True)
class Setup:
    """What a run needs besides the fixture: the two models, their prompts and the food table."""

    draft_model: Callable[[], BaseChatModel]
    dish_model: Callable[[], BaseChatModel]
    draft_prompt: chat.Prompt
    dish_prompt: chat.Prompt
    food_table: Sequence[Food] | None = None
    # The coach's plan for the dish gymers: (meal slot, USDA name, grams) rows.
    plan: Sequence[tuple[str, str, float]] = demo.MEAL_PLAN
    clock: Callable[[], float] = time.perf_counter


def guard_misses(fixture: Sequence[eval_drafts.FixtureMessage]) -> list[str]:
    """Return the IDs of messages marked "refuse" that the input guard would pass (no API call)."""
    return [
        message.id
        for message in fixture
        if message.guard == "refuse"
        and guard.check_text(message.text, max_chars=config.MESSAGE_MAX_CHARS).allowed
    ]


def _join_coach(conn, gymer_id: str, scopes: Sequence[str]) -> int:
    """Make a synthetic gymer with a profile, connected to the coach; return the relationship."""
    users.create_user(conn, gymer_id, "gymer", gymer_id)
    account.save_profile(conn, gymer_id, PROFILE, with_weight=True)
    code = invitations.create_invitation(conn, COACH_ID).code
    return invitations.accept_invitation(conn, gymer_id, code, list(scopes))


def _ensure_coach(conn) -> None:
    """Create the synthetic coach once; the drafts and the dishes each may run first."""
    if access.role_of(conn, COACH_ID) is None:
        users.create_user(conn, COACH_ID, "coach", COACH_ID)


def build_drafts_world(conn) -> int:
    """Create the coach and the drafting gymer with consent (a); return their relationship's ID."""
    _ensure_coach(conn)
    relationship = _join_coach(conn, GYMER_ID, ())
    ai_consents.give(conn, GYMER_ID, drafting.PURPOSE, drafting.consent_version())
    return relationship


def build_dish_gymer(conn, asking: int, setup: Setup) -> str:
    """Create one asking's dish gymer: nutrition shared, consent (d), the coach's plan; its ID."""
    gymer_id = f"eval-dish-gymer-{asking}"
    _ensure_coach(conn)
    _join_coach(conn, gymer_id, ("nutrition",))
    ai_consents.give(conn, gymer_id, dishes.PURPOSE, dishes.consent_version())
    meal_plans.save_meal_plan(conn, COACH_ID, gymer_id, setup.plan, setup.food_table)
    return gymer_id


def _reject_all(drafter: draft_workflow.Drafter, context, result) -> None:
    """Reject every card of the waiting message: nothing is logged and the message is finished."""
    while result.outcome == "pending":
        result = drafter.decide(context, [{"action": "reject"} for _ in result.cards])


def _finish_left(store_path: Path, relationship: int) -> None:
    """Mark any message a failed run left undrafted, so the next run drafts its own message only."""
    with account.open_store(store_path) as conn:
        left = drafts.undrafted_messages(
            conn, GYMER_ID, relationship, since=_EPOCH, limit=config.DRAFT_MAX_MESSAGES_PER_RUN
        )
        for message in left:
            drafts.mark_finished(conn, GYMER_ID, message["id"], message["created_at"])


def run_drafts(
    fixture: Sequence[eval_drafts.FixtureMessage], store_path: Path, setup: Setup, repeat: int
) -> tuple[list[dict], list[dict]]:
    """Draft every message alone, `repeat` times; return the records and the report's rows."""
    with account.open_store(store_path) as conn:
        relationship = build_drafts_world(conn)
    context = draft_workflow.DraftContext(
        store_path=store_path,
        prompt=setup.draft_prompt,
        chat_model=setup.draft_model,
        food_table=setup.food_table,
    )
    drafter = draft_workflow.Drafter()
    records, rows = [], []
    for asking in range(1, repeat + 1):
        for message in fixture:
            with account.open_store(store_path) as conn:
                messages.send_message(conn, GYMER_ID, relationship, message.text)
            started = setup.clock()
            result = drafter.start(context, GYMER_ID, relationship)
            seconds = setup.clock() - started
            refused = result.counts.get("refused", 0) > 0
            cards = list(result.cards) if result.outcome == "pending" else []
            _reject_all(drafter, context, result)
            _finish_left(store_path, relationship)
            error = result.error_code if result.outcome == "error" else None
            records.append(
                eval_drafts.draft_record(
                    message,
                    asking,
                    outcome=result.outcome,
                    refused=refused,
                    cards=cards,
                    seconds=None if refused or error else seconds,
                    error=error,
                )
            )
            rows.append(
                {"message": message, "asking": asking, "cards": cards, "record": records[-1]}
            )
    return records, rows


def run_dishes(store_path: Path, setup: Setup, repeat: int) -> list[dict]:
    """Ask the dish workflow once for every meal of the plan, `repeat` times; return the records."""
    context = dish_workflow.DishContext(
        store_path=store_path,
        prompt=setup.dish_prompt,
        chat_model=setup.dish_model,
        food_table=setup.food_table,
    )
    meals = list(dict.fromkeys(meal for meal, _, _ in setup.plan))
    records = []
    for asking in range(1, repeat + 1):
        with account.open_store(store_path) as conn:
            gymer_id = build_dish_gymer(conn, asking, setup)
        suggester = dish_workflow.Suggester()
        for meal in meals:
            started = setup.clock()
            result = suggester.start(context, gymer_id, meal, config.DRAFT_EVAL_DISH_LANGUAGE)
            seconds = setup.clock() - started
            suggester.drop()
            records.append(
                eval_drafts.dish_record(
                    meal,
                    asking,
                    outcome=result.outcome,
                    note=result.note,
                    error=result.error_code,
                    seconds=seconds,
                    model_calls=result.counts.get("model_calls", 0),
                    passed=result.counts.get("model_dishes", 0),
                    dropped=result.counts.get("dropped", 0),
                )
            )
    return records


def _card_text(card: Mapping[str, Any]) -> str:
    """Return one card as a short line of the report."""
    if card.get("kind") == "food":
        return (
            f"food: {card.get('food_name')} · {card.get('grams')} g (read as {card.get('asked')})"
        )
    if card.get("kind") == "weight":
        return f"weight: {card.get('weight_kg')} kg"
    sets = ", ".join(f"{s['exercise_id']} {s['reps']}×{s['weight_kg']} kg" for s in card["sets"])
    return f"workout: {sets}"


def write_report(rows: Sequence[Mapping], document: Mapping, path: Path) -> Path:
    """Write the gitignored report: each message, what it expected and the cards it got."""
    summary = document["summary"]
    lines = [
        f"# Draft evaluation, {document['created']}",
        "",
        f"Commit {document['commit']} (dirty: {document['dirty']}), fixture {document['fixture']}, "
        f"--repeat {document['repeat']}, models {document['models']}.",
        "",
        "## Summary",
        "",
        "| Kind | Expected | Drafted | Found | Precision | Recall | Values right |",
        "|---|---|---|---|---|---|---|",
    ]
    for kind, found in summary["kinds"].items():
        lines.append(
            f"| {kind} | {found['expected']} | {found['drafted']} | {found['found']} | "
            f"{found['precision']} | {found['recall']} | {found['values_rate']} |"
        )
    lines += [
        "",
        f"Guard: {summary['guard']}. Time to the first draft: {summary['first_draft_seconds']}.",
        f"Dishes: {summary['dishes']}; time to the dishes: {summary['first_dishes_seconds']}.",
        f"Records that ended in an error: {summary['errors']}.",
        "",
        "## Messages",
        "",
    ]
    for row in rows:
        message, record = row["message"], row["record"]
        lines.append(f"### {message.id} (asking {row['asking']}, {message.language})")
        lines.append("")
        lines.append(f"> {' '.join(message.text.split())}")
        lines.append("")
        lines.append(
            f"- Guard: expected {message.guard}, refused {record['refused']}; "
            f"error {record['error']}; seconds {record['seconds']}"
        )
        lines.append(
            f"- Expected: foods {[(f.names[0], f.grams) for f in message.foods]}, "
            f"weight {message.weight_kg}, workout {[vars(g) for g in message.workout]}"
        )
        lines += [f"- Card {_card_text(card)}" for card in row["cards"]] or ["- No card"]
        lines.append(f"- Counts: {record['kinds']}")
        lines.append("")
    lines += ["## Dishes", "", "| Asking | Meal | Outcome | Note | Passed | Dropped | Seconds |"]
    lines.append("|---|---|---|---|---|---|---|")
    lines += [
        f"| {r['asking']} | {r['meal']} | {r['outcome']} | {r['note'] or r['error'] or ''} | "
        f"{r['passed']} | {r['dropped']} | {r['seconds']} |"
        for r in document["dishes"]
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def evaluate(
    fixture: Sequence[eval_drafts.FixtureMessage],
    fixture_path: Path,
    setup: Setup,
    repeat: int,
    out_dir: Path,
    started: datetime,
) -> tuple[Path, Path]:
    """Run both workflows on a temporary store and write the report and the results file."""
    git = eval_results.git_state(config.PROJECT_ROOT)
    # The messages the run is given, not the file read again: it may have changed meanwhile.
    fingerprint = eval_drafts.fixture_fingerprint(fixture)
    # Untraced even when the app's tracing flag is on (configure_logging() turns it on for every
    # script): the evaluation's runs are measured here, and its report stays on this machine.
    with tracing.untraced(), tempfile.TemporaryDirectory(prefix="fitkompass-eval-") as folder:
        store_path = Path(folder) / "eval.sqlite3"
        draft_records, rows = run_drafts(fixture, store_path, setup, repeat)
        dish_records = run_dishes(store_path, setup, repeat)
    document = eval_drafts.results_document(
        created=started.isoformat(timespec="seconds"),
        commit=git.commit,
        dirty=git.dirty,
        fixture=fixture_path,
        fixture_sha256=fingerprint,
        fixture_ids=[message.id for message in fixture],
        repeat=repeat,
        models={"drafts": config.DRAFT_MODEL, "dishes": config.DISH_MODEL},
        prompts={"drafts": setup.draft_prompt.version, "dishes": setup.dish_prompt.version},
        drafts=draft_records,
        dishes=dish_records,
    )
    stamp = started.strftime("%Y-%m-%d-%H%M%S")
    report = write_report(rows, document, out_dir / f"drafts-{stamp}.md")
    results = eval_drafts.write_results(document, out_dir / f"drafts-{stamp}.json")
    return report, results


def _setup() -> Setup:
    """Read both prompts and build both models now, so a missing prompt or key stops the run."""
    draft_prompt = graph.load_prompt(
        config.DRAFT_PROMPT_PATH, config.DRAFT_PROMPT_MISSING_MESSAGE, "prompt.drafts_missing"
    )
    dish_prompt = graph.load_prompt(
        config.DISH_PROMPT_PATH, config.DISH_PROMPT_MISSING_MESSAGE, "prompt.dishes_missing"
    )
    draft_model, dish_model = drafting.build_model(), dishes.build_model()
    return Setup(
        draft_model=lambda: draft_model,
        dish_model=lambda: dish_model,
        draft_prompt=draft_prompt,
        dish_prompt=dish_prompt,
    )


def main(args: Sequence[str] | None = None, setup: Callable[[], Setup] = _setup) -> int:
    """Run the evaluation and return the exit code."""
    observability.configure_logging()
    parser = argparse.ArgumentParser(description="Measure the draft and dish workflows.")
    parser.add_argument("fixture", nargs="?", type=Path, default=config.DRAFT_EVAL_FIXTURE_PATH)
    parser.add_argument("--repeat", type=int, default=1, help="how many times to run everything")
    parser.add_argument(
        "--out-dir", type=Path, default=config.EVAL_RUNS_DIR, help=argparse.SUPPRESS
    )
    options = parser.parse_args(sys.argv[1:] if args is None else args)
    if options.repeat < 1:
        parser.error("--repeat must be 1 or more")
    try:
        names = [food.description for food in load_food_table()]
        fixture = eval_drafts.load_fixture(options.fixture, names, exercises.exercise_ids())
    except eval_drafts.FixtureError as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    except FoodTableError, OSError, UnicodeDecodeError:
        print("Evaluation not run: the USDA food table cannot be read.", file=sys.stderr)
        return 2
    missed = guard_misses(fixture)
    if missed:
        print(
            "Evaluation not run: the input guard passes these messages the fixture marks "
            f"'refuse', so they would reach the model: {', '.join(missed)}.",
            file=sys.stderr,
        )
        return 2
    try:
        found = setup()
    except chat.PromptMissingError as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    except config.SecretsFileError:
        print(f"Evaluation not run: {config.SECRETS_FILE_MESSAGE}", file=sys.stderr)
        return 2
    except config.MissingAPIKeyError:
        print(f"Evaluation not run: {config.MISSING_KEY_MESSAGE}", file=sys.stderr)
        return 2
    started = datetime.now()
    report, results = evaluate(
        fixture, options.fixture, found, options.repeat, options.out_dir, started
    )
    print(f"Report: {report}\nResults: {results}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
