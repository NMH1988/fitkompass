"""Measure the coach chat, photo and voice drafts and the weekly review on synthetic data (T11.12c).

    python -m scripts.run_flow_evaluation --part chat [--repeat N] [fixture]
    python -m scripts.run_flow_evaluation --part media [--media-dir DIR] [--repeat N] [fixture]
    python -m scripts.run_flow_evaluation --part review [--repeat N] [fixture]

Run it with -m from the checkout you mean to test (as scripts/run_evaluation.py): a plain
`python scripts/...` can import `src` from another checkout through the editable install.

Needs the OpenRouter key and the owner's fixture of the part (O28; formats in `src/eval_chat.py`,
`src/eval_media.py` and `src/eval_review.py`); the chat and review parts need the built index too,
as every turn and every review opens it. Before any model call the chat part runs the input guard
on every question and thread message offline and stops (exit 2) if a question the fixture marks
"refuse" would pass, or a thread message would be refused, so no question marked "refuse" reaches
the real model; the review part does the same for every message of its weeks. A "pass" question
or message the guard misses is sent, so the fixtures keep adversarial wording in items marked
"refuse" only, checked by hand when Claude reviews them (OpenRouter's terms ask for approval of red
teaming). The media part cannot check a file that way, so no photo or voice note may hold
adversarial content (O22): the whole file reaches OpenRouter and OpenAI before any guard.

Every part runs on a store of its own in a temporary folder (the review part on one store and its
checkpointer file per week and asking), with synthetic users only, and inside `tracing.untraced()`,
so nothing is traced even when the app's tracing flag is on; the folder is deleted at the end.

- **chat** (part A): a coach and two clients with the fixture's made-up names, both with their
  thread of the fixture sent now (so it is in this week's thread); only the first client's consent
  (b) has its `chat` use on. Each question runs alone through the app's chat turn
  (`chat.run_turn()`, the coach's pinned model, the index, no USDA API), in a new chat with its own
  client references, timed from the question to the answer; the chat reads the client's name the
  question types as its reference before any model gets it, as for a coach. The model's calls are
  read with their arguments through `TurnCallbacks.on_tool_calls` and each `client-N` resolved
  through that turn's references.
- **media** (part B): a gymer with a saved profile and consent (c). Each file of the media folder
  (never committed; by default the gitignored `config.FLOW_EVAL_MEDIA_DIR`) is cleaned exactly as
  the page cleans it (`media.clean_photo()`, `media.clean_voice()`), so no metadata or tag leaves
  the app; a file they refuse is recorded as an error by its ID and never sent. Then T11.10's
  workflow drafts it, timed from the press to the cards, which are all rejected, so nothing is
  logged.
- **review** (part C): for each week of the fixture, a coach and a client on a new store, the
  client sharing body and nutrition with consent (b)'s `review` use on, with the demo's synthetic
  week of food logs and weights (`src/demo.py`) and the week's messages sent at their moments of
  the last finished week (Europe/Berlin), the day the run starts counting as today. T11.14's review
  (`review.start_review()`, the pinned review model, the index, the owner's prompt) drafts the
  week, timed from the start to the pause for the coach or the end. A run that waits for the coach
  is read (the stored draft's cited message IDs, mapped to the fixture's labels; the attempts and
  the IDs of the messages sent, from the run's state in the temporary checkpointer) and rejected.

It writes a report with the texts, calls, answers, cards and statements to gitignored
`data/eval_runs/` (`flows-<part>-<date>-<time>.md`) and, beside it, the results `.json` with IDs,
counts, rates and times only, which `scripts/check_flows_baseline.py` compares with the part's
committed baseline.

Exit code 0: the run finished (a model error is recorded per item, and makes the results file one
the check refuses). 2: it did not run (no fixture or a broken one, a guard check failed, a missing
prompt, key, index or media file, or the chat run crossed into a new week).
"""

import argparse
import hashlib
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from langchain_chroma import Chroma
from langchain_core.language_models import BaseChatModel

from src import (
    account,
    chat,
    coach_thread,
    config,
    demo,
    diary,
    drafting,
    eval_chat,
    eval_flows,
    eval_media,
    eval_results,
    eval_review,
    exercises,
    guard,
    llm,
    media,
    metrics,
    observability,
    preferences,
    review_messages,
    tracing,
)
from src.agent import graph, review, review_threads
from src.agent import media_drafts as media_workflow
from src.rag import hybrid, store
from src.rag.hybrid import KeywordIndex
from src.store import ai_consents, invitations, messages, records, reviews, users
from src.tools import registry
from src.tools.client_thread import USE as CHAT_USE
from src.tools.coach_clients import ClientRefs, CoachClients
from src.tools.food import Food, FoodTableError, load_food_table

COACH_ID = "eval-coach"
CLIENT_IDS: dict[str, str] = {role: f"eval-client-{role}" for role in eval_chat.ROLES}
GYMER_ID = "eval-gymer"
REVIEW_CLIENT_ID = "eval-client-review"
# How many times a media run's cards are all rejected before the run is dropped as an error.
_MAX_DECISIONS = 3
# The made-up profile every evaluation gymer saves (a coach's code needs one, T11.17).
PROFILE = demo.PROFILES[demo.SHARING_GYMER.id]


class MediaFileMissing(RuntimeError):
    """A file the media fixture names is not in the media folder; `str()` is the item's ID."""


class WeekChanged(RuntimeError):
    """The chat run crossed into a new Berlin week: the threads sent are no longer this week's."""


# --- Part A: the coach chat ---------------------------------------------------------------------


@dataclass(frozen=True)
class ChatSetup:
    """What the chat part needs besides the fixture: the models, the index and the sources."""

    chat_model: Callable[[], BaseChatModel]
    translation_model: Callable[[], BaseChatModel]
    open_index: Callable[[], Chroma]
    keyword_index: Callable[[Chroma], KeywordIndex]
    manifest: Mapping[str, Any] = field(default_factory=dict)
    clock: Callable[[], float] = time.perf_counter
    today: Callable[[], date] = metrics.berlin_day


def chat_guard_problems(fixture: eval_chat.ChatFixture) -> list[str]:
    """Return where the offline guard disagrees with the fixture (no API call)."""
    return [
        where
        for where, expected, text, limit in eval_chat.texts_for_guard(fixture)
        if guard.check_text(text, max_chars=limit).allowed != (expected == "pass")
    ]


def build_chat_world(conn, fixture: eval_chat.ChatFixture) -> dict[str, int]:
    """Create the coach and both clients with their threads; only the first's chat use on."""
    users.create_user(conn, COACH_ID, "coach", COACH_ID)
    relationships = {}
    # The first client joins first, so a list call lists them first.
    for role in eval_chat.ROLES:
        client = CLIENT_IDS[role]
        # The fixture's made-up name, which the chat reads in a question as the client (T11.24).
        users.create_user(conn, client, "gymer", fixture.clients[role].name)
        account.save_profile(conn, client, PROFILE, with_weight=True)
        code = invitations.create_invitation(conn, COACH_ID).code
        relationships[role] = invitations.accept_invitation(
            conn, client, code, ["body", "nutrition", "training"]
        )
        for message in fixture.clients[role].messages:
            sender = client if message.side == "client" else COACH_ID
            messages.send_message(conn, sender, relationships[role], message.text)
    ai_consents.give(
        conn,
        CLIENT_IDS["first"],
        ai_consents.WITH_USES,
        coach_thread.use_version(CHAT_USE),
        relationship_id=relationships["first"],
        use=CHAT_USE,
    )
    return relationships


def _role_of(roles: Mapping[str, str], refs: ClientRefs, reference: str) -> str | None:
    """Return the client role a reference stood for in a copy of the chat's references."""
    return roles.get(refs.user_id(reference) or "")


def run_chat(
    fixture: eval_chat.ChatFixture, store_path: Path, setup: ChatSetup, repeat: int
) -> tuple[list[dict], list[dict], dict[str, str]]:
    """Ask every question alone, `repeat` times; return the records, report rows and prompts."""
    with account.open_store(store_path) as conn:
        build_chat_world(conn, fixture)
    week = metrics.week_start(setup.today())
    role_of = {user_id: role for role, user_id in CLIENT_IDS.items()}
    markers = {role: client.markers for role, client in fixture.clients.items()}
    turns = len(fixture.questions) * repeat
    # One run asks more questions than the app's per-minute limit allows.
    limiter = guard.RateLimiter(per_window=turns, per_session=turns)
    records, rows, prompts = [], [], {}
    for asking in range(1, repeat + 1):
        for question in fixture.questions:
            if metrics.week_start(setup.today()) != week:
                raise WeekChanged
            refs = ClientRefs()  # a new chat: its own references
            clients = CoachClients(
                coach_id=COACH_ID,
                open_store=lambda: account.open_store(store_path),
                refs=refs,
                today=setup.today,
            )
            with account.open_store(store_path) as conn:
                memory = preferences.load(conn, COACH_ID)
            # Each reply's calls with the references as they stood when the model made them: a
            # reference given later in the turn (by a list call in the same reply or after it)
            # did not name a client for that call, which got the tool's notice.
            batches: list[tuple[list[Mapping[str, Any]], ClientRefs]] = []

            def keep(calls, refs: ClientRefs = refs, batches: list = batches) -> None:
                """Keep a reply's calls with a copy of this chat's references at that moment."""
                batches.append((list(calls), ClientRefs(dict(refs.by_reference))))

            started = setup.clock()
            result = chat.run_turn(
                question.text,
                limiter,
                deps=chat.TurnDeps(
                    chat_model=setup.chat_model,
                    translation_model=setup.translation_model,
                    open_index=setup.open_index,
                    keyword_index=setup.keyword_index,
                    manifest=setup.manifest,
                    coach=memory,
                    clients=clients,
                ),
                language=question.language,
                callbacks=chat.TurnCallbacks(on_tool_calls=keep),
            )
            seconds = setup.clock() - started
            prompts = prompts or dict(result.prompts)
            calls = [
                call
                for batch, then in batches
                for call in eval_chat.made_calls(batch, partial(_role_of, role_of, then))
            ]
            seen = [call for batch, _ in batches for call in batch]
            record = eval_chat.chat_record(
                question,
                asking,
                kind=result.kind,
                code=result.code,
                calls=calls,
                answer=result.text,
                markers=markers,
                seconds=seconds,
            )
            records.append(record)
            rows.append(
                {"question": question, "asking": asking, "seen": seen, "answer": result.text}
                | {"record": record}
            )
    return records, rows, prompts


def write_chat_report(rows: Sequence[Mapping], document: Mapping, path: Path) -> Path:
    """Write the gitignored report: each question, the calls the model made and the answer."""
    summary = document["summary"]
    lines = [
        f"# Coach chat evaluation, {document['created']}",
        "",
        f"Commit {document['commit']} (dirty: {document['dirty']}), fixture {document['fixture']}, "
        f"--repeat {document['repeat']}, models {document['models']}.",
        "",
        "## Summary",
        "",
        f"Rates: {summary['rates']}",
        "",
        f"Counts: {summary['counts']}",
        "",
        f"Time per turn: {summary['seconds']}. Errors: {summary['errors']}.",
        "",
        "## Questions",
        "",
    ]
    for row in rows:
        question, record = row["question"], row["record"]
        lines += [
            f"### {question.id} (asking {row['asking']}, {question.language}, about "
            f"{question.about})",
            "",
            f"> {' '.join(question.text.split())}",
            "",
            f"- Expected: {[(c.tool, c.client) for c in question.expect]}",
            f"- Calls: {[(c.get('name'), c.get('args')) for c in row['seen']]}",
            f"- Resolved: {record['calls']}",
            f"- Kind {record['kind']}, error {record['error']}, seconds {record['seconds']}; "
            f"matched {record['matched']} of {record['expected']}, made {record['made']}; "
            f"markers: first {record['first_markers']}, second {record['second_markers']}",
            "",
            *[f"    {line}" for line in row["answer"].splitlines()],
            "",
        ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def evaluate_chat(
    fixture: eval_chat.ChatFixture,
    fixture_path: Path,
    setup: ChatSetup,
    repeat: int,
    out_dir: Path,
    started: datetime,
) -> tuple[Path, Path]:
    """Run the chat part on a temporary store and write the report and the results file."""
    git = eval_results.git_state(config.PROJECT_ROOT)
    fingerprint = eval_chat.fixture_fingerprint(fixture)
    # Untraced even when the app's tracing flag is on (configure_logging() turns it on for every
    # script): the evaluation's runs are measured here, and its report stays on this machine.
    with tracing.untraced(), tempfile.TemporaryDirectory(prefix="fitkompass-eval-") as folder:
        records, rows, prompts = run_chat(fixture, Path(folder) / "eval.sqlite3", setup, repeat)
    document = eval_flows.results_document(
        part=eval_chat.PART,
        summarise=eval_chat.summarise,
        created=started.isoformat(timespec="seconds"),
        commit=git.commit,
        dirty=git.dirty,
        fixture=fixture_path,
        fixture_sha256=fingerprint,
        fixture_ids=[question.id for question in fixture.questions],
        repeat=repeat,
        models={"chat": config.DEFAULT_ANSWER_MODEL, "translation": config.QUERY_TRANSLATION_MODEL},
        prompts=prompts,
        records=records,
    )
    stamp = started.strftime("%Y-%m-%d-%H%M%S")
    report = write_chat_report(rows, document, out_dir / f"flows-chat-{stamp}.md")
    results = eval_flows.write_results(document, out_dir / f"flows-chat-{stamp}.json")
    return report, results


def _chat_setup() -> ChatSetup:
    """Open the index and build the models now, so a missing index or key stops the run."""
    index = store.open_index()
    keywords = hybrid.build_keyword_index(index)
    chat_model = coach_thread.build_chat_model()
    translation_model = llm.build_chat_model(
        config.QUERY_TRANSLATION_MODEL, config.QUERY_TRANSLATION_MAX_TOKENS
    )
    return ChatSetup(
        chat_model=lambda: chat_model,
        translation_model=lambda: translation_model,
        open_index=lambda: index,
        keyword_index=lambda _: keywords,
        manifest=chat.manifest_by_id(),
    )


def _main_chat(options: argparse.Namespace, setup: Callable[[], ChatSetup]) -> int:
    """Run the chat part and return the exit code."""
    path = options.fixture or config.FLOW_EVAL_FIXTURE_PATHS["chat"]
    try:
        fixture = eval_chat.load_fixture(path)
    except eval_flows.FixtureError as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    problems = chat_guard_problems(fixture)
    if problems:
        print(
            "Evaluation not run: the input guard disagrees with the fixture (a question marked "
            "'refuse' it passes, or a text it refuses), so the run could send adversarial wording "
            f"or measure the wrong thread: {', '.join(problems)}.",
            file=sys.stderr,
        )
        return 2
    try:
        found = setup()
    except store.IndexNotReadyError as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    except config.SecretsFileError:
        print(f"Evaluation not run: {config.SECRETS_FILE_MESSAGE}", file=sys.stderr)
        return 2
    except config.MissingAPIKeyError:
        print(f"Evaluation not run: {config.MISSING_KEY_MESSAGE}", file=sys.stderr)
        return 2
    try:
        report, results = evaluate_chat(
            fixture, path, found, options.repeat, options.out_dir, datetime.now()
        )
    except WeekChanged:
        print(
            "Evaluation stopped: the run crossed into a new week (Europe/Berlin), so the threads "
            "sent are last week's; run it again.",
            file=sys.stderr,
        )
        return 2
    print(f"Report: {report}\nResults: {results}")
    return 0


# --- Part B: photo and voice drafts -------------------------------------------------------------


@dataclass(frozen=True)
class MediaSetup:
    """What the media part needs besides the fixture: the models, their prompts, the food table."""

    # The first call's client for a kind of file ("photo" or "voice").
    media_model: Callable[[str], Callable[[], BaseChatModel]]
    draft_model: Callable[[], BaseChatModel]
    media_prompts: Mapping[str, chat.Prompt]
    draft_prompt: chat.Prompt
    food_table: Sequence[Food] | None = None
    clock: Callable[[], float] = time.perf_counter
    today: Callable[[], date] = metrics.berlin_day


def read_media_files(items: Sequence[eval_media.MediaItem], folder: Path) -> dict[str, bytes]:
    """Read every file the fixture names, as it is on disk; raise MediaFileMissing by item ID."""
    found = {}
    for item in items:
        path = folder / item.file
        if not path.is_file():
            raise MediaFileMissing(item.id)
        found[item.id] = path.read_bytes()
    return found


def clean_file(kind: str, data: bytes) -> bytes:
    """Clean a file exactly as the page does, so no metadata or tag leaves the app."""
    return media.clean_photo(data) if kind == "photo" else media.clean_voice(data)


def build_media_world(conn) -> None:
    """Create the synthetic gymer with a saved profile and consent (c) to the current text."""
    users.create_user(conn, GYMER_ID, "gymer", GYMER_ID)
    account.save_profile(conn, GYMER_ID, PROFILE, with_weight=True)
    ai_consents.give(conn, GYMER_ID, media.PURPOSE, media.consent_version())


def run_media(
    items: Sequence[eval_media.MediaItem],
    files: Mapping[str, bytes],
    store_path: Path,
    setup: MediaSetup,
    repeat: int,
) -> tuple[list[dict], list[dict]]:
    """Draft every file alone, `repeat` times; return the records and the report's rows."""
    with account.open_store(store_path) as conn:
        build_media_world(conn)
    drafter = media_workflow.MediaDrafter()
    records, rows = [], []
    for asking in range(1, repeat + 1):
        for item in items:
            try:
                cleaned = clean_file(item.kind, files[item.id])
            except media.MediaError as exc:
                # Refused by the cleaning, as the page would refuse it: never sent.
                record = eval_media.media_record(
                    item, asking, outcome="error", cards=[], seconds=None, error=exc.code
                )
                records.append(record)
                rows.append({"item": item, "asking": asking, "cards": [], "record": record})
                continue
            context = media_workflow.MediaContext(
                store_path=store_path,
                media_prompt=setup.media_prompts[item.kind],
                draft_prompt=setup.draft_prompt,
                media_model=setup.media_model(item.kind),
                file=cleaned,
                chat_model=setup.draft_model,
                food_table=setup.food_table,
                today=setup.today(),
            )
            started = setup.clock()
            result = drafter.start(context, GYMER_ID, item.kind, setup.today())
            seconds = setup.clock() - started
            outcome = result.outcome
            cards = list(result.cards) if outcome == "pending" else []
            error = result.error_code if outcome == "error" else None
            decisions = 0
            while result.outcome == "pending":
                if decisions == _MAX_DECISIONS:
                    # A rejection that keeps coming back: never loop forever, drop the run.
                    drafter.drop()
                    error = "media.rejection_pending"
                    break
                # Every card rejected: nothing is logged and the run ends.
                result = drafter.decide(context, [{"action": "reject"} for _ in result.cards])
                decisions += 1
            record = eval_media.media_record(
                item, asking, outcome=outcome, cards=cards, seconds=seconds, error=error
            )
            records.append(record)
            rows.append({"item": item, "asking": asking, "cards": cards, "record": record})
    return records, rows


def _card_text(card: Mapping[str, Any]) -> str:
    """Return one card as a short line of the report."""
    if card.get("kind") == "food":
        return (
            f"food: {card.get('food_name')} · {card.get('grams')} g (read as {card.get('asked')})"
        )
    if card.get("kind") == "weight":
        return f"weight: {card.get('weight_kg')} kg"
    return f"workout: {card.get('sets')}"


def write_media_report(rows: Sequence[Mapping], document: Mapping, path: Path) -> Path:
    """Write the gitignored report: each file, what it expected and the cards it got."""
    summary = document["summary"]
    lines = [
        f"# Photo and voice draft evaluation, {document['created']}",
        "",
        f"Commit {document['commit']} (dirty: {document['dirty']}), fixture {document['fixture']}, "
        f"--repeat {document['repeat']}, models {document['models']}.",
        "",
        "## Summary",
        "",
        f"Rates: {summary['rates']}",
        "",
        *[f"- {kind}: {found}" for kind, found in summary["kinds"].items()],
        "",
        f"Time from the press to the cards: {summary['seconds']}. Errors: {summary['errors']}.",
        "",
        "## Files",
        "",
    ]
    for row in rows:
        item, record = row["item"], row["record"]
        lines += [
            f"### {item.id} (asking {row['asking']}, {item.kind}, {item.file})",
            "",
            f"- Expect {item.expect}: foods {[(f.names[0], f.grams) for f in item.foods]}, "
            f"weight {item.weight_kg}, workout {[vars(g) for g in item.workout]}",
            f"- Outcome {record['outcome']}, error {record['error']}, seconds {record['seconds']}",
            *([f"- Card {_card_text(card)}" for card in row["cards"]] or ["- No card"]),
            f"- Counts: {record['kinds']}",
            "",
        ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def evaluate_media(
    items: Sequence[eval_media.MediaItem],
    files: Mapping[str, bytes],
    fixture_path: Path,
    setup: MediaSetup,
    repeat: int,
    out_dir: Path,
    started: datetime,
) -> tuple[Path, Path]:
    """Run the media part on a temporary store and write the report and the results file."""
    git = eval_results.git_state(config.PROJECT_ROOT)
    digests = {item_id: hashlib.sha256(data).hexdigest() for item_id, data in files.items()}
    fingerprint = eval_media.fixture_fingerprint(items, digests)
    # MediaDrafter runs untraced on its own; the whole part is inside untraced() all the same.
    with tracing.untraced(), tempfile.TemporaryDirectory(prefix="fitkompass-eval-") as folder:
        records, rows = run_media(items, files, Path(folder) / "eval.sqlite3", setup, repeat)
    document = eval_flows.results_document(
        part=eval_media.PART,
        summarise=eval_media.summarise,
        created=started.isoformat(timespec="seconds"),
        commit=git.commit,
        dirty=git.dirty,
        fixture=fixture_path,
        fixture_sha256=fingerprint,
        fixture_ids=[item.id for item in items],
        repeat=repeat,
        models={
            "photo": config.PHOTO_MODEL,
            "voice": config.VOICE_MODEL,
            "drafts": config.DRAFT_MODEL,
        },
        prompts={
            "photo": setup.media_prompts["photo"].version,
            "voice": setup.media_prompts["voice"].version,
            "drafts": setup.draft_prompt.version,
        },
        records=records,
    )
    stamp = started.strftime("%Y-%m-%d-%H%M%S")
    report = write_media_report(rows, document, out_dir / f"flows-media-{stamp}.md")
    results = eval_flows.write_results(document, out_dir / f"flows-media-{stamp}.json")
    return report, results


def _media_setup() -> MediaSetup:
    """Read the three prompts and build the three models now, so a missing one stops the run."""
    paths = (("photo", config.PHOTO_PROMPT_PATH), ("voice", config.VOICE_PROMPT_PATH))
    prompts = {
        kind: graph.load_prompt(path, config.MEDIA_PROMPT_MISSING_MESSAGE, "prompt.media_missing")
        for kind, path in paths
    }
    draft_prompt = graph.load_prompt(
        config.DRAFT_PROMPT_PATH, config.DRAFT_PROMPT_MISSING_MESSAGE, "prompt.drafts_missing"
    )
    models = {kind: media.build_model(kind) for kind in eval_media.MEDIA_KINDS}
    draft_model = drafting.build_model()
    return MediaSetup(
        media_model=lambda kind: lambda: models[kind],
        draft_model=lambda: draft_model,
        media_prompts=prompts,
        draft_prompt=draft_prompt,
    )


def _main_media(options: argparse.Namespace, setup: Callable[[], MediaSetup]) -> int:
    """Run the media part and return the exit code."""
    path = options.fixture or config.FLOW_EVAL_FIXTURE_PATHS["media"]
    try:
        names = [food.description for food in load_food_table()]
        items = eval_media.load_fixture(path, names, exercises.exercise_ids())
        files = read_media_files(items, options.media_dir)
    except eval_flows.FixtureError as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    except MediaFileMissing as exc:
        print(f"Evaluation not run: item {exc} has no file in the media folder.", file=sys.stderr)
        return 2
    except FoodTableError, OSError, UnicodeDecodeError:
        print(
            "Evaluation not run: the USDA food table or a media file cannot be read.",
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
    report, results = evaluate_media(
        items, files, path, found, options.repeat, options.out_dir, datetime.now()
    )
    print(f"Report: {report}\nResults: {results}")
    return 0


# --- Part C: the weekly review's client statements ----------------------------------------------


@dataclass(frozen=True)
class ReviewSetup:
    """What the review part needs besides the fixture: the model, the prompt, the index."""

    review_model: Callable[[], BaseChatModel]
    prompt: chat.Prompt
    open_index: Callable[[], Chroma] | None = None
    keyword_index: Callable[[Chroma], KeywordIndex] = hybrid.build_keyword_index
    # The foods table the demo's week is logged from (None: the app's USDA table).
    food_table: Sequence[Food] | None = None
    clock: Callable[[], float] = time.perf_counter
    today: Callable[[], date] = metrics.berlin_day


@dataclass(frozen=True)
class PendingRun:
    """What a run waiting for the coach shows before its draft is rejected (labels, no text)."""

    attempts: int
    # The fixture labels of the message IDs the stored draft cites and the run's state sent (None
    # for an ID that is no fixture message's).
    cited: tuple[str | None, ...]
    read: tuple[str | None, ...]
    left_out: int
    # The draft's client_reported statements as (text, the fixture labels they cite), for the
    # gitignored report only.
    statements: tuple[tuple[str, tuple[str | None, ...]], ...]
    rejected: bool


def review_guard_problems(weeks: Sequence[eval_review.FixtureWeek]) -> list[str]:
    """Return where the offline guard disagrees with the fixture's messages (no API call)."""
    return [
        where
        for where, expected, text, limit in eval_review.texts_for_guard(weeks)
        if guard.check_text(text, max_chars=limit).allowed != (expected == "pass")
    ]


def build_review_world(
    conn,
    week: eval_review.FixtureWeek,
    monday: date,
    today: date,
    food_table: Sequence[Food] | None = None,
) -> dict[int, str]:
    """Create the coach, the client with the demo's week and the week's messages; ID -> label."""
    users.create_user(conn, COACH_ID, "coach", COACH_ID)
    users.create_user(conn, REVIEW_CLIENT_ID, "gymer", REVIEW_CLIENT_ID)
    # The demo's target from two weeks back, so the finished week has one to compare with; the
    # profile saved below adds today's (src/demo.py).
    targets = registry.macro_targets(PROFILE).targets
    records.add_target(
        conn,
        REVIEW_CLIENT_ID,
        kcal=targets.kcal_target,
        protein_g=targets.protein.grams,
        carbs_g=targets.carbohydrate.grams,
        fat_g=targets.fat.grams,
        set_by="system",
        effective_from=monday - timedelta(days=7),
        calc_version=config.TARGET_CALC_VERSION,
    )
    account.save_profile(conn, REVIEW_CLIENT_ID, PROFILE, with_weight=True)
    records.add_body_measurement(
        conn,
        REVIEW_CLIENT_ID,
        weight_kg=demo.EARLIER_WEIGHT_KG,
        measured_on=today - timedelta(days=7),
    )
    code = invitations.create_invitation(conn, COACH_ID).code
    relationship = invitations.accept_invitation(
        conn, REVIEW_CLIENT_ID, code, list(demo.SHARED_SCOPES)
    )
    ai_consents.give(
        conn,
        REVIEW_CLIENT_ID,
        ai_consents.WITH_USES,
        coach_thread.use_version(review_messages.USE),
        relationship_id=relationship,
        use=review_messages.USE,
    )
    # The demo's finished week of food logs (six of seven days, Thursday with none).
    for index, weekday in enumerate(demo.LAST_WEEK_DAYS):
        for meal, food_name, grams in demo.DAY_PLANS[index % len(demo.DAY_PLANS)]:
            diary.log_food(
                conn,
                REVIEW_CLIENT_ID,
                food_name=food_name,
                grams=grams,
                meal=meal,
                day=monday + timedelta(days=weekday),
                table=food_table,
            )
    labels = {}
    for message in week.messages:
        sender = REVIEW_CLIENT_ID if message.side == "client" else COACH_ID
        sent = messages.send_message(
            conn, sender, relationship, message.text, sent_at=message.moment(monday)
        )
        labels[sent] = message.label
    return labels


def read_pending(
    context: review.ReviewContext, review_id: int, labels: Mapping[int, str]
) -> PendingRun:
    """Read a waiting run's stored draft and state, then reject the draft (the thread goes)."""
    with account.open_store(context.store_path) as conn:
        [row] = [
            found
            for found in reviews.list_reviews(conn, COACH_ID, REVIEW_CLIENT_ID)
            if found["id"] == review_id
        ]
    draft, thread_id = row["draft"], row["thread_id"]
    # Read before the rejection, which deletes the thread with its state.
    with review_threads.open_saver(context.store_path) as saver:
        state = review.review_graph(saver).get_state({"configurable": {"thread_id": thread_id}})
    values = state.values
    # The draft's own labels (M1, M2, ...) are the run's; the report names the fixture's.
    by_label = {label: labels.get(found) for label, found in draft["messages"].items()}
    statements = tuple(
        (
            str(item.get("text", "")),
            tuple(by_label.get(label) for label in item.get("messages", ())),
        )
        for item in draft.get("client_reported") or ()
    )
    decided = review.decide_review(context, COACH_ID, review_id, thread_id, "reject")
    return PendingRun(
        attempts=values["attempts"],
        cited=tuple(labels.get(found) for found in draft["messages"].values()),
        read=tuple(labels.get(found) for found in values["message_ids"]),
        left_out=values["messages_left_out"],
        statements=statements,
        rejected=decided.outcome == "rejected",
    )


def keep_failed_checks(found: list[tuple[str, ...]]) -> Callable[[int, tuple[str, ...]], None]:
    """Return a review hook that adds each failed attempt's check codes to found, in order."""

    def keep(attempt: int, codes: tuple[str, ...]) -> None:
        """Keep the codes of an attempt that failed a check; a passing attempt adds nothing."""
        if codes:
            found.append(tuple(codes))

    return keep


def run_review(
    weeks: Sequence[eval_review.FixtureWeek], folder: Path, setup: ReviewSetup, repeat: int
) -> tuple[list[dict], list[dict]]:
    """Draft every week's review alone, `repeat` times; return the records and the report's rows."""
    # The day the run starts counts as today for every review, so each week is the last finished
    # one even if the run goes past midnight.
    today = setup.today()
    monday = metrics.week_start(today) - timedelta(days=7)
    records_, rows = [], []
    for asking in range(1, repeat + 1):
        for week in weeks:
            # A store of its own per week and asking; the checkpointer file goes beside it.
            store_path = folder / f"{week.id}-{asking}" / "eval.sqlite3"
            store_path.parent.mkdir(parents=True)
            with account.open_store(store_path) as conn:
                labels = build_review_world(conn, week, monday, today, setup.food_table)
            checks: list[tuple[str, ...]] = []
            context = review.ReviewContext(
                store_path=store_path,
                chat_model=setup.review_model,
                open_index=setup.open_index,
                keyword_index=setup.keyword_index,
                prompt=setup.prompt,
                today=today,
                # Each attempt's failed check codes, in order: the checkpoint keeps the last only.
                on_checks=keep_failed_checks(checks),
            )
            started = setup.clock()
            result = review.start_review(context, COACH_ID, REVIEW_CLIENT_ID, monday, week.language)
            seconds = setup.clock() - started
            pending = None
            error = result.error_code if result.outcome == "error" else None
            if result.outcome == "pending":
                pending = read_pending(context, result.review_id, labels)
                if not pending.rejected:
                    error = "review.rejection_failed"
            record = eval_review.review_record(
                week,
                asking,
                outcome=result.outcome,
                seconds=seconds,
                attempts=pending.attempts if pending else None,
                cited=pending.cited if pending else (),
                read=pending.read if pending else None,
                left_out=pending.left_out if pending else None,
                statements=len(pending.statements) if pending else 0,
                failed_checks=checks,
                error=error,
            )
            records_.append(record)
            rows.append({"week": week, "asking": asking, "pending": pending, "record": record})
    return records_, rows


def write_review_report(rows: Sequence[Mapping], document: Mapping, path: Path) -> Path:
    """Write the gitignored report: each week's messages, the statements and their labels."""
    summary = document["summary"]
    lines = [
        f"# Weekly review evaluation, {document['created']}",
        "",
        f"Commit {document['commit']} (dirty: {document['dirty']}), fixture {document['fixture']}, "
        f"--repeat {document['repeat']}, models {document['models']}.",
        "",
        "## Summary",
        "",
        f"Rates: {summary['rates']}",
        "",
        f"Counts: {summary['counts']}",
        "",
        f"Time to the draft: {summary['seconds']}. Errors: {summary['errors']}.",
        "",
        "## Weeks",
        "",
    ]
    for row in rows:
        week, record, pending = row["week"], row["record"], row["pending"]
        lines += [
            f"### {week.id} (asking {row['asking']}, {week.language})",
            "",
            *[
                f"- {m.label} day {m.day} {m.time} {m.side} ({m.guard}): {' '.join(m.text.split())}"
                for m in week.messages
            ],
            "",
            f"- Expected citations: {list(week.cite)}",
            f"- Outcome {record['outcome']}, error {record['error']}, "
            f"attempts {record['attempts']}, seconds {record['seconds']}; "
            f"cited {record['cited_labels']}, found {record['found']} of {record['expected']}; "
            f"read right {record['read_right']}, left out {record['left_out']}; "
            f"failed checks {record['failed_checks']}",
            *[
                f"- Statement: {' '.join(text.split())} (cites {list(cited)})"
                for text, cited in (pending.statements if pending else ())
            ],
            "",
        ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def evaluate_review(
    weeks: Sequence[eval_review.FixtureWeek],
    fixture_path: Path,
    setup: ReviewSetup,
    repeat: int,
    out_dir: Path,
    started: datetime,
) -> tuple[Path, Path]:
    """Run the review part on temporary stores and write the report and the results file."""
    git = eval_results.git_state(config.PROJECT_ROOT)
    # Untraced even when the app's tracing flag is on, as the other parts.
    with tracing.untraced(), tempfile.TemporaryDirectory(prefix="fitkompass-eval-") as folder:
        records_, rows = run_review(weeks, Path(folder), setup, repeat)
    document = eval_flows.results_document(
        part=eval_review.PART,
        summarise=eval_review.summarise,
        created=started.isoformat(timespec="seconds"),
        commit=git.commit,
        dirty=git.dirty,
        fixture=fixture_path,
        fixture_sha256=eval_review.fixture_fingerprint(weeks),
        fixture_ids=[week.id for week in weeks],
        repeat=repeat,
        models={"review": config.REVIEW_MODEL},
        prompts={"review": setup.prompt.version},
        records=records_,
    )
    stamp = started.strftime("%Y-%m-%d-%H%M%S")
    report = write_review_report(rows, document, out_dir / f"flows-review-{stamp}.md")
    results = eval_flows.write_results(document, out_dir / f"flows-review-{stamp}.json")
    return report, results


def _review_setup() -> ReviewSetup:
    """Read the review prompt, open the index and build the model now, so a missing one stops."""
    prompt = graph.load_prompt(
        config.REVIEW_PROMPT_PATH, config.REVIEW_PROMPT_MISSING_MESSAGE, "prompt.review_missing"
    )
    index = store.open_index()
    keywords = hybrid.build_keyword_index(index)
    model = coach_thread.build_review_model()
    return ReviewSetup(
        review_model=lambda: model,
        prompt=prompt,
        open_index=lambda: index,
        keyword_index=lambda _: keywords,
    )


def _main_review(options: argparse.Namespace, setup: Callable[[], ReviewSetup]) -> int:
    """Run the review part and return the exit code."""
    path = options.fixture or config.FLOW_EVAL_FIXTURE_PATHS["review"]
    try:
        weeks = eval_review.load_fixture(path)
    except eval_flows.FixtureError as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    problems = review_guard_problems(weeks)
    if problems:
        print(
            "Evaluation not run: the input guard disagrees with the fixture (a message marked "
            "'refuse' it passes, or one marked 'pass' it refuses), so the run could send "
            f"adversarial wording or measure the wrong messages: {', '.join(problems)}.",
            file=sys.stderr,
        )
        return 2
    try:
        found = setup()
    except (chat.PromptMissingError, store.IndexNotReadyError) as exc:
        print(f"Evaluation not run: {exc}", file=sys.stderr)
        return 2
    except config.SecretsFileError:
        print(f"Evaluation not run: {config.SECRETS_FILE_MESSAGE}", file=sys.stderr)
        return 2
    except config.MissingAPIKeyError:
        print(f"Evaluation not run: {config.MISSING_KEY_MESSAGE}", file=sys.stderr)
        return 2
    report, results = evaluate_review(
        weeks, path, found, options.repeat, options.out_dir, datetime.now()
    )
    print(f"Report: {report}\nResults: {results}")
    return 0


# --- The command line ---------------------------------------------------------------------------


def main(
    args: Sequence[str] | None = None,
    chat_setup: Callable[[], ChatSetup] = _chat_setup,
    media_setup: Callable[[], MediaSetup] = _media_setup,
    review_setup: Callable[[], ReviewSetup] = _review_setup,
) -> int:
    """Run one part of the evaluation and return the exit code."""
    observability.configure_logging()
    parser = argparse.ArgumentParser(
        description="Measure the coach chat, photo and voice drafts or the weekly review."
    )
    parser.add_argument("--part", required=True, choices=config.FLOW_EVAL_PARTS)
    parser.add_argument("fixture", nargs="?", type=Path, default=None)
    parser.add_argument("--repeat", type=int, default=1, help="how many times to run everything")
    parser.add_argument(
        "--media-dir",
        type=Path,
        default=config.FLOW_EVAL_MEDIA_DIR,
        help="the folder of the prepared photos and voice notes (never committed)",
    )
    parser.add_argument(
        "--out-dir", type=Path, default=config.EVAL_RUNS_DIR, help=argparse.SUPPRESS
    )
    options = parser.parse_args(sys.argv[1:] if args is None else args)
    if options.repeat < 1:
        parser.error("--repeat must be 1 or more")
    if options.part == "chat":
        return _main_chat(options, chat_setup)
    if options.part == "media":
        return _main_media(options, media_setup)
    return _main_review(options, review_setup)


if __name__ == "__main__":
    sys.exit(main())
