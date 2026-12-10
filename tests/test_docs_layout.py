"""The plan and the progress log agree with their files, and doc links resolve (T1.15).

Also: docs/DIAGRAMS.md has its eight diagrams, with the numbers and models of src/config/ (T1.16,
T11.45), and its class diagram draws only tables the store has (T11.45).
"""

import dataclasses
import re
from pathlib import Path

import pytest

from src import chat, config
from src.store import db

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

PLAN_BACK = re.compile(
    r"^\[Implementation plan\]\(\.\./IMPLEMENTATION_PLAN\.md\) · (Epic \d+: .+)$"
)
PROGRESS_BACK = "[Progress log](../PROGRESS.md)"
TICKET_HEADING = re.compile(r"^### (T\d+\.\d+[a-z]?) (.+?) · status: (.+?) · issue .+$")
ENTRY_HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2}) · (?:(T\d+\.\d+[a-z]?) )?")
EPIC_HEADING = re.compile(r"^## (Epic \d+: .+)$")
LIST_LINE = re.compile(r"^- \[(.*)\]\((tickets|progress)/([^)]+)\)$")
TABLE_ROW = re.compile(r"^\| (?:\[(T[^\]]+)\]\(tickets/([^)]+)\)|(T\d+\.\d+[a-z]?)) \|")
# Inline links and images, reference definitions, and HTML src/href attributes (the README's
# images). Known limits: link text with nested brackets, or a stray backtick earlier on the line,
# hides a link from the check; one flag tracks both ``` and ~~~ fences, so a fence of one kind
# inside the other hides the text after it; on Windows a target differing only in case passes
# (CI runs on Linux, where it fails).
LINK = re.compile(r"!?\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\)")
REFERENCE = re.compile(r"^\s*\[[^\]]+\]:\s*<?([^\s>]+)")
HTML_LINK = re.compile(r"(?:src|href)=\"([^\"]+)\"")
CODE_SPAN = re.compile(r"(`+).*?\1")


def unescape(text: str) -> str:
    """Return Markdown link text with its escaped square brackets restored."""
    return text.replace("\\[", "[").replace("\\]", "]")


def index_lines(index: str, folder: str) -> list[tuple[str, str]]:
    """Return (link text, file name) for each list line of an index linking into the folder."""
    lines = []
    for line in index.splitlines():
        m = LIST_LINE.match(line)
        if m and m[2] == folder:
            lines.append((unescape(m[1]), m[3]))
    return lines


def listed_epics(plan: str) -> dict[str, str]:
    """Return ticket file name -> the epic whose list holds it."""
    epics, epic = {}, ""
    for line in plan.splitlines():
        if m := EPIC_HEADING.match(line):
            epic = m[1]
        elif (m := LIST_LINE.match(line)) and m[2] == "tickets":
            epics[m[3]] = epic
    return epics


def status_word(status: str) -> str:
    """Return a status's keyword: the text before any comma ("done, except ..." is "done")."""
    # Only the keyword is compared, as the order table may shorten the rest (T8.6's row).
    return status.split(",")[0].strip()


def ticket_problems(plan: str, tickets: dict[str, str]) -> list[str]:
    """Return how the plan index and the ticket files (name -> text) disagree."""
    problems = []
    listed = index_lines(plan, "tickets")
    names = [name for _, name in listed]
    for name in sorted(set(names)):
        if names.count(name) > 1:
            problems.append(f"{name}: listed {names.count(name)} times in an epic list")
    rows: dict[str, str] = {}
    for line in plan.splitlines():
        m = TABLE_ROW.match(line)
        if not m:
            continue
        if m[3]:
            problems.append(f"{m[3]}: order-table row without a link to its file")
            continue
        if m[2] != f"{m[1]}.md":
            problems.append(f"{m[1]}: order-table row links {m[2]}")
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if m[2] in rows:
            problems.append(f"{m[2]}: more than one row in the order table")
        rows[m[2]] = cells[-1]
    for _, name in listed:
        if name not in tickets:
            problems.append(f"{name}: in an epic list, but no such file")
    for name in rows:
        if name not in tickets:
            problems.append(f"{name}: in the order table, but no such file")
    epics = listed_epics(plan)
    for name, text in sorted(tickets.items()):
        lines = text.splitlines()
        back = PLAN_BACK.match(lines[0]) if lines else None
        if not back or len(lines) < 3 or lines[1]:
            problems.append(f"{name}: does not start with the link back to the plan")
            continue
        if name in epics and epics[name] != back[1]:
            problems.append(f"{name}: its back link names {back[1]!r}, listed in {epics[name]!r}")
        heading = TICKET_HEADING.match(lines[2])
        if not heading:
            problems.append(f"{name}: no ticket heading on its third line")
            continue
        if name != f"{heading[1]}.md":
            problems.append(f"{name}: the heading names {heading[1]}")
        title = lines[2][4:].split(" · status:")[0]
        if title not in [text for text, listed_name in listed if listed_name == name]:
            problems.append(f"{name}: no epic list line reading {title!r}")
        if name not in rows:
            problems.append(f"{name}: no row in the order table")
        elif status_word(rows[name]) != status_word(heading[3]):
            problems.append(
                f"{name}: status {heading[3]!r} in its heading, {rows[name]!r} in the order table"
            )
    return problems


def progress_problems(index: str, entries: dict[str, str]) -> list[str]:
    """Return how the progress index and the entry files (name -> text) disagree."""
    problems = []
    listed = index_lines(index, "progress")
    names = [name for _, name in listed]
    for name in sorted(set(names)):
        if names.count(name) > 1:
            problems.append(f"{name}: listed {names.count(name)} times")
    for _, name in listed:
        if name not in entries:
            problems.append(f"{name}: in the index, but no such file")
    for name, text in sorted(entries.items()):
        lines = text.splitlines()
        if len(lines) < 3 or lines[0] != PROGRESS_BACK or lines[1]:
            problems.append(f"{name}: does not start with the link back to the log")
            continue
        heading = ENTRY_HEADING.match(lines[2])
        if not heading:
            problems.append(f"{name}: no entry heading on its third line")
            continue
        stem = f"{heading[1]}-{heading[2]}" if heading[2] else heading[1]
        pattern = rf"{re.escape(stem)}(?:-\d+)?\.md" if heading[2] else rf"{stem}-[a-z].*\.md"
        if not re.fullmatch(pattern, name):
            problems.append(f"{name}: its name does not follow its heading ({stem})")
        if (lines[2][3:], name) not in listed:
            problems.append(f"{name}: no index line reading {lines[2][3:]!r}")
    return problems


def broken_links(path: Path, text: str) -> list[str]:
    """Return the relative link targets in a Markdown file that point to no file."""
    broken, fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        line = CODE_SPAN.sub("", line)
        for target in [*LINK.findall(line), *REFERENCE.findall(line), *HTML_LINK.findall(line)]:
            if re.match(r"^(?:[a-z][a-z0-9+.-]*:|#)", target, re.I):
                continue
            file_part = re.split(r"[#?]", target)[0]
            if file_part and not (path.parent / file_part.replace("%20", " ")).exists():
                broken.append(target)
    return broken


def read_folder(folder: Path) -> dict[str, str]:
    """Return every Markdown file in a folder as name -> text."""
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md"))}


def doc_files() -> list[Path]:
    """Return the Markdown files whose links are checked: docs/ (all levels), README, CLAUDE."""
    return [*sorted(DOCS.rglob("*.md")), ROOT / "README.md", ROOT / "CLAUDE.md"]


def test_plan_index_agrees_with_the_ticket_files():
    """Every ticket file has its epic list line and order-table row, with the same status."""
    plan = (DOCS / "IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
    tickets = read_folder(DOCS / "tickets")
    assert tickets, "docs/tickets/ holds no ticket"
    assert ticket_problems(plan, tickets) == []


def test_progress_index_agrees_with_the_entry_files():
    """Every entry file has exactly one index line reading as its heading, and back."""
    index = (DOCS / "PROGRESS.md").read_text(encoding="utf-8")
    entries = read_folder(DOCS / "progress")
    assert entries, "docs/progress/ holds no entry"
    assert progress_problems(index, entries) == []


@pytest.mark.parametrize("path", doc_files(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_relative_links_point_to_files(path):
    """Every relative Markdown link in the docs, the README and CLAUDE.md finds its file."""
    assert broken_links(path, path.read_text(encoding="utf-8")) == []


# Synthetic cases: each kind of disagreement is caught.

BACK = "[Implementation plan](../IMPLEMENTATION_PLAN.md) · Epic 1: Foundation\n\n"
HEADING = "### T1.1 Skeleton (S) · status: done · issue #1\n**Serves:** none\n"
PLAN = (
    "| [T1.1](tickets/T1.1.md) | #1 | Skeleton | S | - | 10-20 | done |\n\n"
    "## Epic 1: Foundation\n\n- [T1.1 Skeleton (S)](tickets/T1.1.md)\n"
)
LIST = "- [T1.1 Skeleton (S)](tickets/T1.1.md)\n"
ROW = "| [T1.1](tickets/T1.1.md) | #1 | Skeleton | S | - | 10-20 | done |\n"
FILE = {"T1.1.md": BACK + HEADING}
NAME = "2026-11-11-T1.15.md"
ENTRY = "[Progress log](../PROGRESS.md)\n\n## 2026-11-11 · T1.15 Split · #1 (closes #2)\n- x\n"
LOG = f"# Progress log\n\n- [2026-11-11 · T1.15 Split · #1 (closes #2)](progress/{NAME})\n"


def test_a_consistent_synthetic_plan_and_log_pass():
    """The synthetic plan and log used below agree, so each case breaks one thing only."""
    assert ticket_problems(PLAN, FILE) == []
    assert progress_problems(LOG, {NAME: ENTRY}) == []


@pytest.mark.parametrize(
    ("plan", "tickets", "expected"),
    [
        (PLAN.replace(ROW, ""), {}, "in an epic list, but no such file"),
        (PLAN.replace(LIST, ""), {}, "in the order table, but no such file"),
        (PLAN.replace(LIST, ""), FILE, "no epic list line"),
        (PLAN + LIST, FILE, "listed 2 times in an epic list"),
        (PLAN.replace(ROW, ""), FILE, "no row in the order table"),
        (ROW.replace("done", "todo") + PLAN, FILE, "more than one row in the order table"),
        (PLAN.replace("(tickets/T1.1.md) |", "(tickets/T1.2.md) |"), FILE, "row links T1.2.md"),
        (PLAN.replace("[T1.1](tickets/T1.1.md)", "T1.1"), FILE, "without a link"),
        (PLAN, {"T1.1.md": BACK + HEADING.replace("done", "todo")}, "in its heading"),
        (PLAN.replace("| done |", "| in review |"), FILE, "in its heading"),
        (PLAN, {"T1.1.md": HEADING}, "link back to the plan"),
        (PLAN, {"T1.1.md": BACK.replace("1: Foundation", "9: Agent") + HEADING}, "listed in"),
        (PLAN, {"T1.1.md": BACK + HEADING.replace("Skeleton", "Frame")}, "no epic list line"),
        (PLAN, {"T1.2.md": BACK + HEADING}, "the heading names T1.1"),
    ],
    ids=[
        "listed-without-file",
        "table-row-without-file",
        "file-without-list-line",
        "listed-twice",
        "file-without-table-row",
        "two-table-rows",
        "table-row-links-another-file",
        "table-row-without-link",
        "status-changed-in-file-only",
        "status-changed-in-table-only",
        "no-back-link",
        "back-link-names-another-epic",
        "title-differs",
        "file-name-differs",
    ],
)
def test_ticket_disagreements_are_caught(plan, tickets, expected):
    """Each kind of disagreement between the plan index and the ticket files is reported."""
    problems = ticket_problems(plan, tickets)
    assert any(expected in problem for problem in problems), problems


@pytest.mark.parametrize(
    ("index", "entries", "expected"),
    [
        (LOG, {}, "no such file"),
        ("# Progress log\n", {NAME: ENTRY}, "no index line"),
        (LOG, {NAME: ENTRY.replace("Split", "Join")}, "no index line"),
        (LOG + LOG.splitlines()[-1] + "\n", {NAME: ENTRY}, "listed 2 times"),
        (LOG, {NAME: ENTRY.split("\n\n", 1)[1]}, "link back to the log"),
        (LOG.replace(NAME, "a.md"), {"a.md": ENTRY}, "does not follow its heading"),
        (
            LOG.replace("T1.15 Split", "Plan the split").replace(NAME, "2026-11-10-plan-x.md"),
            {"2026-11-10-plan-x.md": ENTRY.replace("T1.15 Split", "Plan the split")},
            "does not follow its heading",
        ),
    ],
    ids=[
        "line-without-file",
        "file-without-line",
        "heading-differs",
        "listed-twice",
        "no-back",
        "name-differs",
        "name-differs-without-ticket",
    ],
)
def test_progress_disagreements_are_caught(index, entries, expected):
    """Each kind of disagreement between the progress index and the entry files is reported."""
    problems = progress_problems(index, entries)
    assert any(expected in problem for problem in problems), problems


def test_a_broken_relative_link_is_caught(tmp_path):
    """A relative link to a missing file is reported; web links, anchors and code are not."""
    (tmp_path / "there.md").write_text("x", encoding="utf-8")
    page = tmp_path / "page.md"
    text = (
        "[ok](there.md) [ok](there.md#part) [web](https://example.com/x.md) [anchor](#top)\n"
        "[ok](<there.md> 'title') <img src=\"there.md\"> [ref]: there.md\n"
        "[gone](missing.md) `[code](also-missing.md)`\n"
        '<img src="missing.png" alt="x"> <a href="missing.html">x</a>\n'
        "[ref]: missing-ref.md\n"
        "```\n[fenced](fenced-missing.md)\n```\n"
        "~~~\n[fenced](tilde-missing.md)\n~~~\n"
    )
    assert broken_links(page, text) == [
        "missing.md",
        "missing.png",
        "missing.html",
        "missing-ref.md",
    ]


# docs/DIAGRAMS.md (T1.16, T11.45): eight hand-drawn diagrams whose numbers and models follow
# config, and a class diagram whose tables follow the store.

DIAGRAMS = DOCS / "DIAGRAMS.md"
DIAGRAM_SECTIONS = (
    "## 1. The whole app",
    "## 2. One knowledge base search (RAG)",
    "## 3. The tool-calling loop (one chat turn)",
    "## 4. The store and who may read what",
    "## 5. Real-time messages between a coach and a client",
    "## 6. A gymer's message, photo or voice note to a logged entry",
    "## 7. A coach's reply draft and its label",
    "## 8. The store's main tables (UML class diagram)",
)
CLASS_SECTION = DIAGRAM_SECTIONS[-1]
# A Mermaid entity such as #lt; or #gt;, whose semicolon is part of it.
MERMAID_ENTITY = re.compile(r"#\w+;")
# The tables the class diagram must always draw: the accounts, the sharing, the consents and the
# main records of each part of the app.
CORE_TABLES = (
    "users",
    "coach_clients",
    "consents",
    "ai_consents",
    "messages",
    "meal_items",
    "ai_reviews",
    "meal_plans",
    "recipes",
    "recipe_versions",
    "client_notes",
    "bookings",
    "audit_log",
)
CLASS_BODY = re.compile(r"^\s*class (\w+) \{\n(.*?)^\s*\}", re.DOTALL | re.MULTILINE)
# A relation: a name, an optional "multiplicity", a link such as --, *--, o--, -->, <|-- or ..>,
# another optional "multiplicity", a name and an optional label after a colon. The spaces around
# the link are optional, as Mermaid reads "users-->ratings" too.
RELATION_LINE = re.compile(
    r'^\s*(\w+)\s*(?:"[^"]*"\s*)?((?:<\|)?[*o<]?(?:--|\.\.)[>*o]?(?:\|>)?)\s*'
    r'(?:"[^"]*"\s*)?(\w+)\s*(?::\s*(.*))?$',
    re.MULTILINE,
)
FOREIGN_KEY_NAME = re.compile(r"\b\w+_id\b")
MERMAID_BLOCK = re.compile(r"^```mermaid\n.*?^```$", re.DOTALL | re.MULTILINE)


def diagram_phrases() -> dict[str, list[str]]:
    """Return, per section, the phrases it must hold, built from config and the source manifest."""
    manifest = chat.manifest_by_id()
    articles = chat.knowledge_base_summary(manifest).articles
    rounds, top_k = config.MAX_TOOL_ROUNDS, config.RETRIEVAL_TOP_K
    # Each value has fixed text on both sides (a model its label and the character after it), so
    # neither a shorter name (openai/gpt-5 inside openai/gpt-5-mini) nor a longer drawn number
    # (13 for 3) passes; and each is looked up in its own section, so a value drawn in two
    # diagrams must change in both.
    whole_app, rag, loop, _store, realtime, drafts, reply, _classes = DIAGRAM_SECTIONS
    return {
        whole_app: [
            f"at most {rounds} tool rounds + 1 answer call",
            f"<br/>{articles} CC BY articles",
            f"+ {len(manifest) - articles} correction notice",
            f"chat, reply drafts and review: {config.DEFAULT_ANSWER_MODEL}<br/>",
            f"chat, reply drafts and review: {config.REVIEW_MODEL}<br/>",
            f"query translation: {config.QUERY_TRANSLATION_MODEL}<br/>",
            f'embeddings: {config.EMBEDDING_MODEL}"',
            # The Capstone's models, numbers and paths (T11.45).
            f"message drafts: {config.DRAFT_MODEL}<br/>",
            f"photo: {config.PHOTO_MODEL}<br/>",
            f"voice: {config.VOICE_MODEL}<br/>",
            f"dishes: {config.DISH_MODEL}<br/>",
            f"client notes: {config.NOTE_MODEL}<br/>",
            f"suggested foods: {config.FOODS_MODEL}<br/>",
            f"dish suggestions, at most {config.DISH_DAILY_LIMIT} a day",
            f"Chat socket</b> {config.CHAT_MOUNT_PATH}{config.CHAT_SOCKET_PATH}<br/>",
        ],
        rag: [
            f"at most {config.MAX_SEARCHES_PER_TURN} a turn",
            f"query, 1-{config.SEARCH_QUERY_MAX_CHARS} characters",
            f"<br/>{config.QUERY_REWRITES} rewrites + filters",
            f"chunks of about {config.CHUNK_SIZE:,} characters",
            f"top {top_k} each",
            f"within distance {config.RETRIEVAL_MAX_DISTANCE}?",
            f"score 1 / ({config.RRF_K} + rank), top {top_k}<br/>",
            f"at most {config.MAX_CHUNKS_PER_SOURCE} chunks per article",
            f"query translation ({config.QUERY_TRANSLATION_MODEL})<br/>",
            f'embed<br/>{config.EMBEDDING_MODEL}"',
        ],
        loop: [f"at most {rounds} rounds", f"after {rounds} rounds"],
        realtime: [
            f"expiry, {config.CHAT_TOKEN_TTL_SECONDS / 60:g} minutes",
            f"open {config.CHAT_MOUNT_PATH}{config.CHAT_SOCKET_PATH} on",
        ],
        drafts: [
            f"at most {config.DRAFT_MAX_MESSAGES_PER_RUN} a press",
            f"at most {config.PHOTO_MAX_MB} MB",
            f"at most {config.VOICE_MAX_SECONDS} seconds",
            f"photo: {config.PHOTO_MODEL}<br/>",
            f'voice: {config.VOICE_MODEL}"',
            f'message drafts: {config.DRAFT_MODEL}"',
        ],
        reply: [
            f"the last {config.REPLY_DAYS} days",
            f"valid for {config.REPLY_APPROVAL_TTL_SECONDS} seconds",
        ],
    }


def diagram_parts(text: str) -> dict[str, str]:
    """Return each section of docs/DIAGRAMS.md by its heading line."""
    parts = re.split(r"^(?=## )", text, flags=re.MULTILINE)
    return {part.splitlines()[0]: part for part in parts if part.startswith("## ")}


def diagram_problems(text: str) -> list[str]:
    """Return what docs/DIAGRAMS.md gets wrong: a section, its block, a phrase or a semicolon."""
    problems = []
    parts = diagram_parts(text)
    phrases = diagram_phrases()
    for heading in DIAGRAM_SECTIONS:
        part = parts.get(heading)
        if part is None:
            problems.append(f"no section {heading!r}")
            continue
        blocks = MERMAID_BLOCK.findall(part)
        if len(blocks) != 1:
            problems.append(f"{heading!r} has {len(blocks)} Mermaid blocks, not 1")
        # Mermaid ends a sequence diagram's line at a semicolon, so a message or note holding one
        # breaks the whole diagram (diagram 3 did on GitHub until T11.45); an entity is fine.
        for block in blocks:
            if "sequenceDiagram" in block and ";" in MERMAID_ENTITY.sub("", block):
                problems.append(f"{heading!r} has a semicolon in a sequence diagram")
        problems += [
            f"{heading!r} has no {phrase!r}"
            for phrase in phrases.get(heading, [])
            if phrase not in part
        ]
    return problems


def test_the_diagrams_have_eight_sections_and_follow_config():
    """docs/DIAGRAMS.md has its eight diagrams, with config's numbers and models (T1.16, T11.45)."""
    assert diagram_problems(DIAGRAMS.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (f"distance {config.RETRIEVAL_MAX_DISTANCE}?", "distance 0.99?", "within distance"),
        (f"at most {config.MAX_TOOL_ROUNDS} rounds", "at most 9 rounds", "rounds"),
        (config.EMBEDDING_MODEL, "other/model", config.EMBEDDING_MODEL),
        ("## 3. The tool-calling loop", "## 3. The loop", "no section"),
        ("```mermaid", "```text", "0 Mermaid blocks"),
        ("## 7. A coach's reply draft", "## 7. A reply draft", "no section"),
        (f"the last {config.REPLY_DAYS} days", "the last 30 days", "the last"),
        (config.VOICE_MODEL, "openai/other-audio", config.VOICE_MODEL),
        ("no streaming, and a day-by-day", "no streaming; a day-by-day", "semicolon"),
        (f'voice: {config.VOICE_MODEL}"', 'voice: openai/other-audio"', "## 6. A gymer"),
        (
            f"voice: {config.VOICE_MODEL}<br/>",
            "voice: openai/other-audio<br/>",
            "## 1. The whole app",
        ),
        ("Chat socket</b> /realtime/ws", "Chat socket</b> /chat/ws", "## 1. The whole app"),
    ],
    ids=[
        "distance",
        "rounds",
        "model",
        "section",
        "block",
        "capstone-section",
        "days",
        "voice",
        "semicolon",
        "voice-in-drafts-only",
        "voice-in-whole-app-only",
        "socket-path",
    ],
)
def test_a_diagram_out_of_step_is_caught(old, new, expected):
    """A diagram whose number, model, section, block or semicolon is out of step is reported."""
    text = DIAGRAMS.read_text(encoding="utf-8")
    assert old in text, old
    problems = diagram_problems(text.replace(old, new))
    assert any(expected in problem for problem in problems), problems


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DEFAULT_ANSWER_MODEL", "openai/gpt-5"),
        ("REVIEW_MODEL", "openai/gpt-5"),
        ("QUERY_TRANSLATION_MODEL", "openai/gpt-5"),
        ("EMBEDDING_MODEL", "qwen/qwen3-embedding"),
        ("QUERY_REWRITES", 5),
        ("CHUNK_SIZE", 800),
        ("MAX_SEARCHES_PER_TURN", 3),
        ("DRAFT_MODEL", "openai/gpt-5"),
        ("PHOTO_MODEL", "openai/gpt-5"),
        ("VOICE_MODEL", "openai/gpt-audio"),
        ("DISH_MODEL", "openai/gpt-5"),
        ("NOTE_MODEL", "openai/gpt-5"),
        ("FOODS_MODEL", "openai/gpt-5"),
        ("DISH_DAILY_LIMIT", 5),
        ("DRAFT_MAX_MESSAGES_PER_RUN", 20),
        ("PHOTO_MAX_MB", 8),
        ("VOICE_MAX_SECONDS", 90),
        ("CHAT_MOUNT_PATH", "/chat"),
        ("REPLY_DAYS", 14),
        ("REPLY_APPROVAL_TTL_SECONDS", 60),
    ],
)
def test_a_config_change_the_diagrams_miss_is_caught(monkeypatch, name, value):
    """Changing a model (even to a shorter name inside the drawn one) or a number is reported."""
    monkeypatch.setattr(config, name, value)
    problems = diagram_problems(DIAGRAMS.read_text(encoding="utf-8"))
    assert any(str(value) in problem for problem in problems), problems


def test_a_token_lifetime_the_diagram_misses_is_caught(monkeypatch):
    """The real-time diagram draws the token's lifetime in minutes, so a new lifetime is caught."""
    monkeypatch.setattr(config, "CHAT_TOKEN_TTL_SECONDS", 10 * 60)
    problems = diagram_problems(DIAGRAMS.read_text(encoding="utf-8"))
    assert any("expiry, 10 minutes" in problem for problem in problems), problems


@dataclasses.dataclass(frozen=True)
class Table:
    """A store table's columns and its foreign keys, as (column, table referred to) pairs."""

    columns: frozenset[str]
    foreign_keys: frozenset[tuple[str, str]]


@pytest.fixture(scope="module")
def store_tables(tmp_path_factory) -> dict[str, Table]:
    """Return the store's tables after its newest migration, read from a temporary file."""
    path = tmp_path_factory.mktemp("store") / "store.db"
    with db.connect(path) as conn:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            name: Table(
                frozenset(
                    row[0] for row in conn.execute("SELECT name FROM pragma_table_info(?)", (name,))
                ),
                frozenset(
                    (row[0], row[1])
                    for row in conn.execute(
                        'SELECT "from", "table" FROM pragma_foreign_key_list(?)', (name,)
                    )
                ),
            )
            for name in names
        }


def link_problems(
    left: str, link: str, right: str, label: str, tables: dict[str, Table]
) -> list[str]:
    """Return what a drawn link gets wrong: each foreign key its label names must exist."""
    # A diamond (or "<") sits at the whole's end, so the other end holds the key; an arrow points
    # from the table holding the key to the table it refers to.
    child, parent = (right, left) if link[0] in "*o<" else (left, right)
    keys = FOREIGN_KEY_NAME.findall(label or "")
    if not keys:
        return [f"{left} {link} {right} names no foreign key"]
    held = tables[child].foreign_keys if child in tables else frozenset()
    return [
        f"{child}.{key} is no foreign key to {parent}" for key in keys if (key, parent) not in held
    ]


def class_diagram_problems(text: str, tables: dict[str, Table]) -> list[str]:
    """Return what the class diagram gets wrong against the store's tables, columns and keys."""
    part = diagram_parts(text).get(CLASS_SECTION, "")
    block = next(iter(MERMAID_BLOCK.findall(part)), "")
    if "classDiagram" not in block:
        return ["no classDiagram block"]
    bodies = {name: body.split() for name, body in CLASS_BODY.findall(block)}
    relations = RELATION_LINE.findall(block)
    linked = {name for left, _, right, _ in relations for name in (left, right)}
    problems = [f"draws {name!r}, not a table" for name in sorted(set(bodies) - set(tables))]
    problems += [
        f"{name} has no column {column!r}"
        for name, columns in bodies.items()
        if name in tables
        for column in columns
        if column not in tables[name].columns
    ]
    problems += [f"links {name!r}, not a drawn class" for name in sorted(linked - set(bodies))]
    for left, link, right, label in relations:
        problems += link_problems(left, link, right, label, tables)
    problems += [f"leaves out {name!r}" for name in CORE_TABLES if name not in bodies]
    count = f"{len(bodies)} of the store's {len(tables)} tables"
    if count not in part:
        problems.append(f"no {count!r}")
    return problems


def test_the_class_diagram_draws_the_store_s_tables(store_tables):
    """Diagram 8 draws only the store's tables, columns and keys, and every core table (T11.45)."""
    assert class_diagram_problems(DIAGRAMS.read_text(encoding="utf-8"), store_tables) == []


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("    class users {", "    class people {", "draws 'people', not a table"),
        ("    class client_notes {", "    class client_note {", "leaves out 'client_notes'"),
        (
            "recipes *-- recipe_ratings : recipe_id",
            "recipes *-- ratings : recipe_id",
            "links 'ratings', not a drawn class",
        ),
        (
            "bookings --> booking_slots : slot_id",
            "bookings --> slots : slot_id",
            "links 'slots', not a drawn class",
        ),
        (
            "bookings --> booking_slots : slot_id",
            "bookings-->slots : slot_id",
            "links 'slots', not a drawn class",
        ),
        (
            "        video_url\n",
            "        video_link\n",
            "recipe_versions has no column 'video_link'",
        ),
        (
            "food_requests --> consents : consent_id",
            "food_requests --> coach_clients : consent_id",
            "food_requests.consent_id is no foreign key to coach_clients",
        ),
        (
            "coach_clients *-- client_notes : relationship_id",
            "client_notes *-- coach_clients : relationship_id",
            "coach_clients.relationship_id is no foreign key to client_notes",
        ),
        (
            "audit_log --> users : actor_id, subject_id",
            "audit_log --> users : who did it",
            "names no foreign key",
        ),
        ("classDiagram\n    direction LR", "flowchart LR", "no classDiagram"),
    ],
    ids=[
        "unknown-table",
        "core-left-out",
        "unknown-link",
        "unknown-arrow-link",
        "link-without-spaces",
        "unknown-column",
        "wrong-parent",
        "diamond-on-the-wrong-end",
        "label-without-key",
        "no-block",
    ],
)
def test_a_class_diagram_out_of_step_is_caught(store_tables, old, new, expected):
    """A class, column or key the store lacks, a core table left out or a bad link is reported."""
    text = DIAGRAMS.read_text(encoding="utf-8")
    assert old in text, old
    problems = class_diagram_problems(text.replace(old, new), store_tables)
    assert any(expected in problem for problem in problems), problems


def test_a_new_table_the_class_diagram_does_not_count_is_caught(store_tables):
    """A migration that adds a table makes the diagram's count of tables wrong: it is reported."""
    tables = {**store_tables, "new_table": Table(frozenset({"id"}), frozenset())}
    problems = class_diagram_problems(DIAGRAMS.read_text(encoding="utf-8"), tables)
    assert any(f"of the store's {len(store_tables) + 1} tables" in p for p in problems), problems
