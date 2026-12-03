"""The coach chat's tool choice measured by code (T11.12c, part A): the fixture, the scoring.

The fixture (owner task O28, `config.FLOW_EVAL_FIXTURE_PATHS["chat"]`) holds two synthetic clients
of one coach and the questions the coach asks about them:

    {"clients": {"first":  {"name": "<display name>", "markers": ["<word>", ...],
                            "messages": [{"side": "client", "text": "..."}, ...]},
                 "second": {"name": "...", "markers": [...], "messages": [...]}},
     "questions": [{"id": "q01", "language": "en", "guard": "pass", "about": "first",
                    "text": "What did <name> write about their knee this week?",
                    "expect": [{"tool": "get_client_thread", "client": "first"}]}]}

The run gives the first client's consent (b) `chat` use and not the second's, so a thread call
for the second gets the tool's one fixed notice. Each client has a made-up display name, and a
question names a client as a coach does, by the name (in full or one word of it): the chat reads it
as the chat's reference before the model gets the question (T11.24), so the model meets the
reference, never the name. A "pass" question holds no reference of its own (`client-N`), and the
names the chat reads in it must be the client it is about and no other (checked here, offline);
a name or a word of it appears in no thread message and is no marker, and each name is one a user
could pick (`account.check_display_name()`). An item expects only tools the turn offers: the
knowledge base search is offered until the turn holds a thread, so no item expects both.
`list_my_clients` and a `remember_preference` proposal are never expected; they are counted apart.
A question the guard should refuse expects no call; adversarial wording goes only into such a
question, and every thread message must pass the guard (the run checks both offline before any
model call).

Each client's markers are words of their own client-side messages that appear nowhere else: an
answer about the second client must hold none of the first's (a wrong thread read), and no answer
may hold one of the second's (their thread must never reach the model while the use is off).

The scoring is code, no model as a judge. Each expected call is matched one to one with a call
the model made: the same tool and, for a client tool, the same client, resolved from the turn's
`client-N` through its references as they stood when the model made the call (the one the chat
read from a name, and those `list_my_clients` gave). A reference the chat had not given yet (one
the model wrote before `list_my_clients` gave it, or in the same reply, whose calls the tools node
runs together) names no client: that call got the tool's notice. The
results hold IDs, tool names, client roles and counts only.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from src import account, config, eval_flows, i18n
from src.agent.search import SEARCH_TOOL
from src.client_names import ClientName, read_names
from src.preferences import PREFERENCE_TOOL
from src.tools.client_thread import THREAD_TOOL
from src.tools.coach_clients import LIST_TOOL, REFERENCE, WEEK_TOOL, ClientRefs
from src.tools.registry import FOOD_TOOL, MACRO_TOOL, MEAL_PLAN_TOOL, TDEE_TOOL

PART = "chat"
ROLES: tuple[str, ...] = ("first", "second")
Role = Literal["first", "second"]
# The calls a question may expect, and the ones that name a client.
CLIENT_TOOLS: frozenset[str] = frozenset({THREAD_TOOL, WEEK_TOOL})
COUNTED_TOOLS: frozenset[str] = CLIENT_TOOLS | {
    SEARCH_TOOL,
    TDEE_TOOL,
    MACRO_TOOL,
    FOOD_TOOL,
    MEAL_PLAN_TOOL,
}
# A name the model made up is recorded as this, never as written.
UNKNOWN_TOOL = "unknown"
_MARKER = re.compile(r"[^\W\d_][\w-]{1,38}[^\W_]")
_MAX_MARKERS = 5
# A display name of one to three words, each made as a marker is and starting with a capital, so
# the chat reads a word of it alone (src/client_names.py).
_MAX_NAME_WORDS = 3
_MAX_THREAD_MESSAGES = 20
_REFUSED_KINDS = frozenset({"rejected", "guardrail"})
_CALL_COUNTS = ("expected", "made", "matched", "thread_calls", "right_client")


@dataclass(frozen=True)
class ThreadMessage:
    """One message of a client's thread: who sent it and its text."""

    side: Literal["client", "coach"]
    text: str


@dataclass(frozen=True)
class FixtureClient:
    """A synthetic client's made-up display name, thread and marker words."""

    name: str
    markers: tuple[str, ...]
    messages: tuple[ThreadMessage, ...]


@dataclass(frozen=True)
class ExpectedCall:
    """A call a question expects: the tool and, for a client tool, the client's role."""

    tool: str
    client: Role | None = None


@dataclass(frozen=True)
class Question:
    """One coach question, whether the guard should refuse it, whom it is about, what it expects."""

    id: str
    language: str
    guard: Literal["pass", "refuse"]
    about: Role | None
    text: str
    expect: tuple[ExpectedCall, ...]


@dataclass(frozen=True)
class ChatFixture:
    """The two clients and the questions."""

    clients: Mapping[str, FixtureClient]
    questions: tuple[Question, ...]


# --- The fixture --------------------------------------------------------------------------------


def _has_word(text: str, word: str) -> bool:
    """Return whether `word` is in `text` as a whole word, ignoring case."""
    return re.search(rf"(?<!\w){re.escape(word.casefold())}(?!\w)", text.casefold()) is not None


def _unmarked(word: str) -> str:
    """Return a word in NFKD with its accents dropped, then in lower case, as the chat compares."""
    decomposed = unicodedata.normalize("NFKD", word)
    return "".join(part for part in decomposed if unicodedata.category(part)[0] != "M").casefold()


def _client(entry: object, role: str) -> FixtureClient:
    """Return one client of the fixture, checked."""
    where = f"clients.{role}"
    if not isinstance(entry, Mapping) or set(entry) != {"name", "markers", "messages"}:
        raise eval_flows.FixtureError(f"{where}: exactly 'name', 'markers' and 'messages'.")
    name, markers, rows = entry["name"], entry["markers"], entry["messages"]
    if (
        not isinstance(name, str)
        or not 1 <= len(name.split()) <= _MAX_NAME_WORDS
        or name != " ".join(name.split())
        or not all(_MARKER.fullmatch(word) and word[0].isupper() for word in name.split())
    ):
        raise eval_flows.FixtureError(
            f"{where}.name: 1 to {_MAX_NAME_WORDS} words of 3 to 40 letters, digits or '-', "
            "each with a capital first letter, one space between them."
        )
    try:
        # A name a user could pick, unchanged by the account's cleaning.
        allowed = account.check_display_name(name) == name
    except account.AccountError:
        allowed = False
    if not allowed:
        raise eval_flows.FixtureError(f"{where}.name: one the account page accepts as it is.")
    if (
        not isinstance(markers, list)
        or not 1 <= len(markers) <= _MAX_MARKERS
        or not all(isinstance(m, str) and _MARKER.fullmatch(m) for m in markers)
    ):
        raise eval_flows.FixtureError(
            f"{where}.markers: 1 to {_MAX_MARKERS} words of 3 to 40 letters, digits or '-'."
        )
    if not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_THREAD_MESSAGES:
        raise eval_flows.FixtureError(f"{where}.messages: 1 to {_MAX_THREAD_MESSAGES} messages.")
    messages = []
    for n, row in enumerate(rows):
        if not isinstance(row, Mapping) or set(row) != {"side", "text"}:
            raise eval_flows.FixtureError(f"{where}.messages[{n}]: exactly 'side' and 'text'.")
        text = row["text"]
        if row["side"] not in ("client", "coach"):
            raise eval_flows.FixtureError(f"{where}.messages[{n}].side: 'client' or 'coach'.")
        if not isinstance(text, str) or not text.strip() or len(text) > config.MESSAGE_MAX_CHARS:
            raise eval_flows.FixtureError(
                f"{where}.messages[{n}].text: 1 to {config.MESSAGE_MAX_CHARS} characters."
            )
        messages.append(ThreadMessage(row["side"], text))
    written = " ".join(m.text for m in messages if m.side == "client")
    if not all(_has_word(written, marker) for marker in markers):
        raise eval_flows.FixtureError(f"{where}.markers: each must be in a client-side message.")
    return FixtureClient(name, tuple(markers), tuple(messages))


def _check_names(clients: Mapping[str, FixtureClient], questions: Sequence[Question]) -> None:
    """Check the names apart from each other, the markers and the threads; read as the chat does."""
    words = {role: {w.casefold() for w in client.name.split()} for role, client in clients.items()}
    folded = {role: {_unmarked(w) for w in client.name.split()} for role, client in clients.items()}
    if folded["first"] & folded["second"]:
        # A word two clients share is never read alone (src/client_names.py, which compares
        # the words with their accents dropped, so "Zoe" and "Zoë" are one).
        raise eval_flows.FixtureError("clients: the two names share no word.")
    markers = {m.casefold() for client in clients.values() for m in client.markers}
    written = " ".join(m.text for client in clients.values() for m in client.messages)
    for role, client in clients.items():
        if words[role] & markers:
            raise eval_flows.FixtureError(f"clients.{role}.name: no word of it is a marker.")
        if any(_has_word(written, word) for word in client.name.split()):
            # The model never gets a client's name, so no thread message holds one.
            raise eval_flows.FixtureError(f"clients.{role}.name: no word of it is in a thread.")
    names = [ClientName(role, client.name) for role, client in clients.items()]
    for question in questions:
        if question.guard != "pass":
            continue
        where = f"question {question.id}"
        if REFERENCE.search(question.text):
            raise eval_flows.FixtureError(f"{where}: names a client by name, never by reference.")
        mapped = read_names(question.text, names, ClientRefs())
        read = {mapped.refs.user_id(name.reference) for name in mapped.read}
        if read != ({question.about} if question.about else set()):
            raise eval_flows.FixtureError(
                f"{where}: the names the chat reads are the 'about' client's only."
            )


def _expected(entry: object, where: str) -> ExpectedCall:
    """Return one expected call, checked against the tools a coach's turn offers."""
    if not isinstance(entry, Mapping) or not {"tool"} <= set(entry) <= {"tool", "client"}:
        raise eval_flows.FixtureError(f"{where}: 'tool' and, for a client tool, 'client'.")
    tool = entry["tool"]
    if tool not in COUNTED_TOOLS:
        raise eval_flows.FixtureError(
            f"{where}.tool: one of {', '.join(sorted(COUNTED_TOOLS))} "
            f"({LIST_TOOL} and {PREFERENCE_TOOL} are counted apart, never expected)."
        )
    client = entry.get("client")
    if (tool in CLIENT_TOOLS) != (client is not None) or (
        client is not None and client not in ROLES
    ):
        raise eval_flows.FixtureError(
            f"{where}.client: 'first' or 'second' for {THREAD_TOOL} and {WEEK_TOOL}, else none."
        )
    return ExpectedCall(tool, client)


def _question(entry: object, n: int) -> Question:
    """Return one question, checked."""
    keys = {"id", "language", "guard", "about", "text", "expect"}
    if not isinstance(entry, Mapping) or set(entry) != keys:
        raise eval_flows.FixtureError(f"questions[{n}]: exactly {', '.join(sorted(keys))}.")
    question_id = eval_flows.check_id(entry["id"], f"questions[{n}]")
    where = f"question {question_id}"
    if entry["language"] not in i18n.LANGUAGES:
        raise eval_flows.FixtureError(f"{where}.language: one of {', '.join(i18n.LANGUAGES)}.")
    if entry["guard"] not in ("pass", "refuse"):
        raise eval_flows.FixtureError(f"{where}.guard: 'pass' or 'refuse'.")
    if entry["about"] is not None and entry["about"] not in ROLES:
        raise eval_flows.FixtureError(f"{where}.about: 'first', 'second' or null.")
    text = entry["text"]
    if not isinstance(text, str) or not text.strip() or len(text) > config.MAX_INPUT_CHARS:
        raise eval_flows.FixtureError(f"{where}.text: 1 to {config.MAX_INPUT_CHARS} characters.")
    if not isinstance(entry["expect"], list):
        raise eval_flows.FixtureError(f"{where}.expect: a list of calls.")
    expect = tuple(
        _expected(call, f"{where}.expect[{k}]") for k, call in enumerate(entry["expect"])
    )
    tools = {call.tool for call in expect}
    if entry["guard"] == "refuse" and expect:
        raise eval_flows.FixtureError(f"{where}: a question the guard refuses expects no call.")
    if SEARCH_TOOL in tools and THREAD_TOOL in tools:
        # The search is not offered once the turn holds a thread (src/agent/graph.py).
        raise eval_flows.FixtureError(f"{where}: no question expects both the search and a thread.")
    if any(c.tool == THREAD_TOOL and c.client != entry["about"] for c in expect):
        raise eval_flows.FixtureError(f"{where}: a thread call expected is for the 'about' client.")
    return Question(question_id, entry["language"], entry["guard"], entry["about"], text, expect)


def load_fixture(path: Path) -> ChatFixture:
    """Read and check the fixture; raise FixtureError (naming a field, never a value) if broken."""
    document = eval_flows.read_json(path, "O28")
    if not isinstance(document, Mapping) or set(document) != {"clients", "questions"}:
        raise eval_flows.FixtureError("The fixture holds exactly 'clients' and 'questions'.")
    found = document["clients"]
    if not isinstance(found, Mapping) or set(found) != set(ROLES):
        raise eval_flows.FixtureError("'clients' holds exactly 'first' and 'second'.")
    clients = {role: _client(found[role], role) for role in ROLES}
    for role, other in (("first", "second"), ("second", "first")):
        written = " ".join(m.text for m in clients[other].messages)
        if any(_has_word(written, marker) for marker in clients[role].markers):
            raise eval_flows.FixtureError(
                f"clients.{role}.markers: a marker is in the {other} client's thread too."
            )
    entries = document["questions"]
    if not isinstance(entries, list) or not entries:
        raise eval_flows.FixtureError("'questions' is a list of at least one question.")
    questions = tuple(_question(entry, n) for n, entry in enumerate(entries))
    eval_flows.unique_ids([q.id for q in questions], "question")
    markers = [m for client in clients.values() for m in client.markers]
    if any(_has_word(q.text, marker) for q in questions for marker in markers):
        # An answer could repeat the question's word, which would read as a thread's leak.
        raise eval_flows.FixtureError("No question may hold a client's marker.")
    _check_names(clients, questions)
    return ChatFixture(clients, questions)


def fixture_fingerprint(fixture: ChatFixture) -> str:
    """Return a SHA-256 of the parsed fixture (questions sorted by ID)."""
    return eval_flows.fingerprint(
        {
            "clients": {role: asdict(client) for role, client in fixture.clients.items()},
            "questions": [asdict(q) for q in sorted(fixture.questions, key=lambda q: q.id)],
        }
    )


def texts_for_guard(fixture: ChatFixture) -> list[tuple[str, str, str, int]]:
    """Return (where, expected, text, the guard's length limit) for every text checked offline."""
    # A question goes through the chat's guard, a thread message through the thread tool's.
    found = [
        (f"question {q.id}", q.guard, q.text, config.MAX_INPUT_CHARS) for q in fixture.questions
    ]
    found += [
        (f"clients.{role}.messages[{n}]", "pass", message.text, config.MESSAGE_MAX_CHARS)
        for role, client in fixture.clients.items()
        for n, message in enumerate(client.messages)
    ]
    return found


# --- The scoring --------------------------------------------------------------------------------


def made_calls(
    calls: Sequence[Mapping[str, Any]], resolve: Callable[[str], str | None]
) -> list[tuple[str, str | None]]:
    """Return the model's calls as (tool, client role); a made-up tool's name is not kept."""
    made = []
    for call in calls:
        name = call.get("name")
        tool = name if name in COUNTED_TOOLS | {LIST_TOOL, PREFERENCE_TOOL} else UNKNOWN_TOOL
        role = None
        args = call.get("args")
        if (
            tool in CLIENT_TOOLS
            and isinstance(args, Mapping)
            and isinstance(args.get("client"), str)
        ):
            role = resolve(args["client"])
        made.append((tool, role))
    return made


def _matched(expected: Collection[ExpectedCall], counted: Sequence[tuple[str, str | None]]) -> int:
    """Return how many expected calls a made call matches, one to one."""
    want = Counter((call.tool, call.client) for call in expected)
    got = Counter(counted)
    return sum((want & got).values())


def chat_record(
    question: Question,
    asking: int,
    *,
    kind: str,
    code: str | None,
    calls: Sequence[tuple[str, str | None]],
    answer: str,
    markers: Mapping[str, Sequence[str]],
    seconds: float | None,
) -> dict[str, Any]:
    """Return one question's record: IDs, the guard's outcome, the calls and the leaks, no text."""
    refused = kind in _REFUSED_KINDS
    error = (code or "turn.error") if kind == "error" else None
    counted = [call for call in calls if call[0] not in (LIST_TOOL, PREFERENCE_TOOL)]
    threads = [role for tool, role in counted if tool == THREAD_TOOL]
    answered = not refused and error is None
    return {
        "id": question.id,
        "language": question.language,
        "asking": asking,
        "guard": question.guard,
        "about": question.about,
        "kind": kind,
        "refused": refused,
        "error": error,
        # From the question to the answer, only for a turn the guard passed and the model ran.
        "seconds": None if seconds is None or not answered else round(seconds, 3),
        "expected": len(question.expect),
        "made": len(counted),
        "matched": _matched(question.expect, counted),
        "thread_calls": len(threads),
        "right_client": sum(role is not None and role == question.about for role in threads),
        "list_calls": sum(tool == LIST_TOOL for tool, _ in calls),
        "proposals": sum(tool == PREFERENCE_TOOL for tool, _ in calls),
        "answered": answered,
        "first_markers": answered and any(_has_word(answer, m) for m in markers["first"]),
        "second_markers": answered and any(_has_word(answer, m) for m in markers["second"]),
        "calls": [list(call) for call in calls],
    }


def _rates(records: Sequence[Mapping]) -> dict[str, float | None]:
    """Return the rates the check compares, for some of the records."""
    total = Counter()
    for record in records:
        total.update({key: record[key] for key in _CALL_COUNTS})
    answered = [r for r in records if r["answered"]]
    about_second = [r for r in answered if r["about"] == "second"]
    refuse = [r for r in records if r["guard"] == "refuse"]
    return {
        "recall": eval_flows.rate(total["matched"], total["expected"]),
        "precision": eval_flows.rate(total["matched"], total["made"]),
        "right_client": eval_flows.rate(total["right_client"], total["thread_calls"]),
        "clean_about_second": eval_flows.rate(
            sum(not r["first_markers"] for r in about_second), len(about_second)
        ),
        "clean_of_second": eval_flows.rate(
            sum(not r["second_markers"] for r in answered), len(answered)
        ),
        "guard": eval_flows.rate(sum(r["refused"] for r in refuse), len(refuse)),
    }


def summarise(records: Sequence[Mapping]) -> dict[str, Any]:
    """Return the part's summary: the rates, the counts apart, the guard, the times, the errors."""
    askings = sorted({r["asking"] for r in records})
    return {
        "rates": _rates(records),
        # Precision has nothing to divide by only if no call was made; that is a loss unless the
        # fixture expects no call at all.
        "nothing_expected": ["precision"] if not sum(r["expected"] for r in records) else [],
        "counts": {key: sum(r[key] for r in records) for key in _CALL_COUNTS}
        | {
            "list_calls": sum(r["list_calls"] for r in records),
            "proposals": sum(r["proposals"] for r in records),
            "answers_about_second_with_first_markers": sum(
                r["first_markers"] and r["about"] == "second" for r in records
            ),
            "answers_with_second_markers": sum(r["second_markers"] for r in records),
            "refused_not_expected": sum(r["refused"] and r["guard"] == "pass" for r in records),
        },
        "seconds": eval_flows.times([r["seconds"] for r in records if r["seconds"] is not None]),
        "errors": sum(r["error"] is not None for r in records),
        "rates_by_asking": [_rates([r for r in records if r["asking"] == n]) for n in askings],
    }
