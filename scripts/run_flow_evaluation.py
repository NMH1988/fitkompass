"""Measure the coach chat's tool choice and photo and voice drafts on synthetic data (T11.12c).

    python -m scripts.run_flow_evaluation --part chat [--repeat N] [fixture]
    python -m scripts.run_flow_evaluation --part media [--media-dir DIR] [--repeat N] [fixture]

Run it with -m from the checkout you mean to test (as scripts/run_evaluation.py): a plain
`python scripts/...` can import `src` from another checkout through the editable install.

Needs the OpenRouter key and the owner's fixture of the part (O28; formats in `src/eval_chat.py`
and `src/eval_media.py`); the chat part needs the built index too, as every turn opens it. Before
any model call the chat part runs the input guard on every question and thread message offline and
stops (exit 2) if a question the fixture marks "refuse" would pass, or a thread message would be
refused, so no question marked "refuse" reaches the real model. A "pass" question the guard misses
is sent, so the fixture keeps adversarial wording in "refuse" questions only, checked by hand when
Claude reviews it (OpenRouter's terms ask for approval of red teaming). The media part cannot
check a file that way, so no photo or voice note may hold adversarial content (O22): the whole
file reaches OpenRouter and OpenAI before any guard.

Every part runs on a store of its own in a temporary folder, with synthetic users only, and inside
`tracing.untraced()`, so nothing is traced even when the app's tracing flag is on; the folder is
deleted at the end.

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

It writes a report with the texts, calls, answers and cards to gitignored `data/eval_runs/`
(`flows-<part>-<date>-<time>.md`) and, beside it, the results `.json` with IDs, counts, rates and
times only, which `scripts/check_flows_baseline.py` compares with the part's committed baseline.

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
from datetime import date, datetime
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
    drafting,
    eval_chat,
    eval_flows,
    eval_media,
    eval_results,
    exercises,
    guard,
    llm,
    media,
    metrics,
    observability,
    preferences,
    tracing,
)
from src.agent import graph
from src.agent import media_drafts as media_workflow
from src.rag import hybrid, store
from src.rag.hybrid import KeywordIndex
from src.store import ai_consents, invitations, messages, users
from src.tools.client_thread import USE as CHAT_USE
from src.tools.coach_clients import ClientRefs, CoachClients
from src.tools.food import Food, FoodTableError, load_food_table

COACH_ID = "eval-coach"
CLIENT_IDS: dict[str, str] = {role: f"eval-client-{role}" for role in eval_chat.ROLES}
GYMER_ID = "eval-gymer"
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
    # The first client joins first, so the chat's list gives them client-1.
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


# --- The command line ---------------------------------------------------------------------------


def main(
    args: Sequence[str] | None = None,
    chat_setup: Callable[[], ChatSetup] = _chat_setup,
    media_setup: Callable[[], MediaSetup] = _media_setup,
) -> int:
    """Run one part of the evaluation and return the exit code."""
    observability.configure_logging()
    parser = argparse.ArgumentParser(
        description="Measure the coach chat or photo and voice drafts."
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
    return _main_media(options, media_setup)


if __name__ == "__main__":
    sys.exit(main())
