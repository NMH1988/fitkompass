"""Note drafts about a client from the client's own messages, checked in code (T11.16).

The coach's AI reads the client's own messages (never the coach's) of the last
`config.NOTE_DRAFT_DAYS` days, newest `config.THREAD_MESSAGES_TO_MODEL`, only under the client's
consent (e) (`messages.client_messages_for_notes()` checks it in the read's own transaction). Each
message passes the input guard and the domain guardrails first (`guard.check_text()`, no model
call): a refused one is left out and only counted. The model gets them as labelled data
(`<client_messages>`, escaped, never in the system prompt) and returns `NoteDrafts` with structured
output; it never sees a name, an ID or an address.

What it proposes is checked here, one note at a time, and a note that fails any check is dropped
and counted by its code, never shown:

- a kind outside `config.NOTE_KINDS`, a blank or too long text (`config.MAX_NOTE_CHARS`);
- no citation, or a citation of a label that was not sent (`unknown_message`);
- the input guard and the domain guardrails (injury, medical, drug dosing, an age under 18,
  pregnancy, eating below the floor), as the notes are kept and read again by other AI calls;
- an allergy or an intolerance (`guardrails.mentions_allergy_or_intolerance()`), as the app checks
  no allergen and an empty list of notes must say nothing about them;
- the display name of the coach or of any client of the coach, current or former, as whole words,
  and a client reference (`client-N`), as the coach's preferences are (`src/preferences.py`);
- a link, a web address or a host name;
- a note the same as an earlier one of the draft, and any beyond `config.NOTE_MAX_PROPOSALS`.

A coach's edit of a card passes the same text checks (`check_text()`), so the stored note is always
one that passed. This module imports no streamlit.
"""

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from src import account, client_notes, config, guard, guardrails, llm
from src.preferences import names_in
from src.prompt_data import escape_prompt_data, newest_fitting
from src.store import messages
from src.store.access import NotFound
from src.tools.coach_clients import REFERENCE

# Why a proposed or edited note is not kept: an i18n key's last part, or a count's name.
CODES = (
    "kind",
    "empty",
    "too_long",
    "no_citation",
    "unknown_message",
    "guard",
    "allergy",
    "name",
    "reference",
    "link",
    "duplicate",
    "too_many",
)
_LINK = re.compile(r"https?://|\bwww\.|\bmailto:|\]\s*\(", re.I)
_HOST = re.compile(r"\b[a-z0-9-]+\.[a-z]{2,24}\b", re.I)


class ProposedNote(BaseModel):
    """One note the model proposes: its topic, its text and the labels of its messages."""

    model_config = ConfigDict(extra="forbid")

    # The field descriptions are part of what the model reads, so the owner approved them with
    # the instruction (owner task O25); the limits come from config, as the store checks them.
    # `topic`, not `kind`: `kind` is a key the trace mask keeps, and the topic of a note is a
    # fact about one client.
    topic: str = Field(description="One of the topics listed in <kinds>, exactly as written.")
    text: str = Field(
        description=(
            f"One short fact the client said about themself, at most {config.MAX_NOTE_CHARS} "
            "characters, in the language the client used."
        )
    )
    messages: list[str] = Field(
        description="The label of every message in <client_messages> this note comes from."
    )


class NoteDrafts(BaseModel):
    """The model's proposed notes."""

    model_config = ConfigDict(extra="forbid")

    notes: list[ProposedNote] = Field(description="Zero or more proposed notes.")


@dataclass(frozen=True)
class NoteMessage:
    """One of the client's own messages as the draft step holds it, in memory only."""

    id: int
    # The label the model cites, never the message's ID.
    label: str
    # The Berlin day it was sent, as an ISO date.
    day: str
    text: str


def _berlin_day(created_at: str) -> str:
    """Return the Berlin day a stored message was sent, as an ISO date."""
    stamp = datetime.fromisoformat(created_at).astimezone(ZoneInfo(config.TIME_ZONE))
    return stamp.date().isoformat()


def read(
    store_path: Path, coach_id: str, client_id: str, now: datetime
) -> tuple[list[NoteMessage], int]:
    """Return the client's guarded recent messages and how many the guards left out."""
    # A read that is refused (no consent (e), an older text, an ended relationship) gives no
    # message and no count, exactly like a client with no recent message.
    try:
        with account.open_store(store_path) as conn:
            rows = messages.client_messages_for_notes(
                conn,
                coach_id,
                client_id,
                client_notes.version(),
                start=now - timedelta(days=config.NOTE_DRAFT_DAYS),
                # The end is exclusive: a message sent in this very second is read too.
                end=now + timedelta(seconds=1),
                limit=config.THREAD_MESSAGES_TO_MODEL,
            )
    except NotFound:
        return [], 0
    kept: list[tuple[int, str, str]] = []
    left_out = 0
    for row in rows:
        checked = guard.check_text(row["text"], max_chars=config.MESSAGE_MAX_CHARS)
        if not checked.allowed:
            left_out += 1  # an injection or a guardrail topic (an injury): never sent
            continue
        kept.append((row["id"], _berlin_day(row["created_at"]), checked.text))
    first = newest_fitting([text for _, _, text in kept], config.THREAD_CHARS_TO_MODEL)
    return (
        [
            NoteMessage(message_id, f"m{place}", day, text)
            for place, (message_id, day, text) in enumerate(kept[first:], start=1)
        ],
        left_out,
    )


def build_messages(
    prompt_text: str, thread: Sequence[NoteMessage]
) -> list[SystemMessage | HumanMessage]:
    """Return the model's input: the owner's instruction, then the kinds and the messages."""
    # The messages reach here only after the input guard and the domain guardrails passed them;
    # each block is escaped, so a look-alike tag cannot close it. The model sees labels, never IDs.
    shown = [{"label": m.label, "day": m.day, "text": m.text} for m in thread]
    parts = [
        f"<kinds>\n{', '.join(config.NOTE_KINDS)}\n</kinds>",
        f"<client_messages>\n{escape_prompt_data(json.dumps(shown, ensure_ascii=False))}\n"
        "</client_messages>",
    ]
    return [SystemMessage(prompt_text), HumanMessage("\n\n".join(parts))]


def check_text(text: object, names: Iterable[str]) -> tuple[str | None, str | None]:
    """Check a note's text: return (cleaned text, None) or (None, the first failed code)."""
    # Shared by the model's proposals and a coach's edit: the stored note passed every one of these.
    if not isinstance(text, str) or not text.strip():
        return None, "empty"
    if len(text.strip()) > config.MAX_NOTE_CHARS:
        return None, "too_long"
    decision = guard.check_text(text, max_chars=config.MAX_NOTE_CHARS)
    if not decision.allowed:
        return None, "guard"
    # The cleaned text and the guard's detection views of the raw one, so a name split by an
    # invisible character or written in full-width letters is found too.
    views = {decision.text, *guard.detection_views(text)}
    if any(guardrails.mentions_allergy_or_intolerance(view) for view in views):
        return None, "allergy"
    if any(names_in(view, names) for view in views):
        return None, "name"
    if any(REFERENCE.search(view) for view in views):
        return None, "reference"
    if any(_LINK.search(view) or _HOST.search(view) for view in views):
        return None, "link"
    return decision.text.strip(), None


def cards_from(
    parsed: NoteDrafts, thread: Sequence[NoteMessage], names: Iterable[str]
) -> tuple[list[dict], dict[str, int]]:
    """Return the kept note cards and how many were dropped, by the code of the check."""
    # A card holds the kind, the text and the IDs of the messages it comes from (never their text).
    by_label = {m.label: m.id for m in thread}
    names = list(names)
    cards: list[dict] = []
    dropped: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()

    def drop(code: str) -> None:
        """Count one dropped note under its code."""
        dropped[code] = dropped.get(code, 0) + 1

    for proposed in parsed.notes:
        if proposed.topic not in config.NOTE_KINDS:
            drop("kind")
            continue
        text, code = check_text(proposed.text, names)
        if code is not None:
            drop(code)
            continue
        if not proposed.messages:
            drop("no_citation")
            continue
        if any(label not in by_label for label in proposed.messages):
            drop("unknown_message")
            continue
        key = (proposed.topic, text.casefold())
        if key in seen:
            drop("duplicate")
            continue
        if len(cards) >= config.NOTE_MAX_PROPOSALS:
            drop("too_many")
            continue
        seen.add(key)
        ids = sorted({by_label[label] for label in proposed.messages})
        cards.append({"topic": proposed.topic, "text": text, "message_ids": ids})
    return cards, dropped


def decided_notes(
    cards: Sequence[Mapping], decisions: object, names: Iterable[str]
) -> list[dict] | str:
    """Return the notes the coach approved or edited, or the code of why a decision is refused."""
    # One decision per card, in order: {"action": "approve" | "edit" | "reject", "text": ...}. An
    # edit passes check_text() like a proposal; the first refused one is named by its card's place
    # and code, and nothing is saved. A reject saves nothing.
    if not isinstance(decisions, Sequence) or isinstance(decisions, str | bytes):
        return "invalid"
    if len(decisions) != len(cards):
        return "invalid"
    names = list(names)
    notes: list[dict] = []
    for card, decision in zip(cards, decisions, strict=True):
        action = decision.get("action") if isinstance(decision, Mapping) else None
        if action == "reject":
            continue
        if action == "approve":
            notes.append({"topic": card["topic"], "text": card["text"]})
        elif action == "edit":
            text, code = check_text(decision.get("text"), names)
            if code is not None:
                return code
            notes.append({"topic": card["topic"], "text": text})
        else:
            return "invalid"
    return notes


def build_model(*, api_key: str | None = None):
    """Build the note draft's model: its model, its cap, and the providers consent (e) names."""
    # The one place it is built, so the provider pin that keeps consent (e)'s text true cannot be
    # left out: a draft sends the client's own messages.
    return llm.build_chat_model(
        config.NOTE_MODEL,
        config.NOTE_MAX_TOKENS,
        providers=config.COACH_CHAT_PROVIDERS,
        api_key=api_key,
    )


def now() -> datetime:
    """Return the current time in UTC (the draft's window ends here)."""
    return datetime.now(UTC)
