"""A reply draft for the coach from one client's thread, checked in code (T11.6b, D30, AC-50).

The model reads the thread's guarded messages of the last `config.REPLY_DAYS` days (both sides', as
"client" or "coach" with their Berlin day and time, never a name or an ID) and the coach's optional
note, each delimited and escaped as data, never in the system prompt, and returns `ReplyDraft`
with structured output. Nothing it writes reaches the client until the coach approves or edits it.
`check_reply()` runs the Sprint 3 guardrails on the draft, and on a coach's edit too, as the sent
message carries the "AI draft approved by the coach" label:

- the domain guardrails (`guardrails.find_concern()`: pain and injury, drug dosing, an age under 18,
  pregnancy, medical conditions, eating below the calorie floor), and, as those are written for a
  client's questions and miss an imperative reply, `config.REPLY_DRAFT_REFUSED_PATTERNS`: no drug
  dose or cycle, no performance-enhancing drug at all, no fasting or eating nothing;
- no diagnosis (the weekly review's `config.REVIEW_DIAGNOSIS_PATTERNS`) and no program (its
  `config.REVIEW_PROGRAM_PATTERNS`: sets and reps, a day-by-day plan, a training plan), as a draft
  is sent to the client;
- no kcal figure below `config.CALORIE_FLOOR_KCAL` that is not a change (the weekly review's
  `weekly_review.kcal_below_floor()`, T9.16 and T10.2), and no cut by a kcal amount at all, as a
  reply has no target to check it against: no kcal figure in a sentence with a cut word
  (`config.REPLY_KCAL_DECREASE_PATTERN`), a decrease verb the weekly review reads too
  (`config.KCAL_DECREASE_VERBS` and the like), a gap, "bring ... down" or a cut written around
  the figure (`config.REPLY_KCAL_CUT_AROUND_PATTERNS`), and no kcal change the review
  reads, or any figure shortly after "by" or "um", that does not plainly raise the intake
  (`weekly_review.kcal_change_not_a_raise()`: a minus sign, "adjust", a gap, a verb form no list
  holds; T11.32);
- no other client of the coach, by full display name or by a chat reference (`client-N`), and no
  link, web address or host name, so a message cannot have the draft carry another client's data
  to the client or to an outside host.

The consent this flow needs is (b) with its `reply` use (`src/coach_thread.py`), checked in the
store by the read itself and again right before the model call (`src/agent/replies.py`).
This module imports no streamlit.
"""

import json
import re
from collections.abc import Iterable, Mapping, Sequence

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from src import config, guard, guardrails, weekly_review
from src.preferences import names_in
from src.prompt_data import escape_prompt_data
from src.tools.client_thread import ThreadMessage
from src.tools.coach_clients import REFERENCE

# The consent (b) use a reply draft reads under.
USE = "reply"
# Why a draft (or a coach's edit of it) cannot be sent with the label: an i18n key's last part.
REFUSALS = (
    "empty",
    "too_long",
    "concern",
    "diagnosis",
    "program",
    "calorie_floor",
    "client_name",
    "client_reference",
    "link",
)
# A link, a web address or a host name ("fitkompass.app", "bit.ly/x"): a sent reply is plain text,
# but a draft holds no address to copy either. A host is a word, a dot and two or more letters,
# so "e.g.", "z.B." and "3.5 kg" are not one.
_LINK = re.compile(r"https?://|\bwww\.|\bmailto:|\]\s*\(", re.I)
_HOST = re.compile(r"\b[a-z0-9-]+\.[a-z]{2,24}\b", re.I)
_LANGUAGES = {"en": "English", "de": "German"}
# A dash between two numbers ("2–3 meals"), and an em or en dash anywhere else with the spaces
# around it ("update — thanks", "update—thanks").
_NUMBER_RANGE_DASH = re.compile(r"(?<=\d)[ \t]*[–—][ \t]*(?=\d)")
_SENTENCE_DASH = re.compile(r"[ \t]*[–—][ \t]*")
# A dash at the start or end of a line ("— start", "end —"), dropped rather than made a comma, so
# a comma the writer put there ("Hallo,") stays.
_EDGE_DASH = re.compile(r"(?m)^[ \t]*[–—][ \t]*|[ \t]*[–—][ \t]*$")
# Where one sentence ends: a full stop, "!" or "?" followed by space and a capital letter, or a
# line break; so "ca. 1.500 kcal" or "approx. 1,500 kcal" keeps its verb in the same sentence.
# In this cut check, unlike the weekly review's, a ";" never ends one: a cut word before it still
# covers a figure after it ("Senken Sie die Zufuhr; Streichen Sie 1.500 kcal."), as a longer
# sentence only refuses more.
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])|\n+")


class ReplyDraft(BaseModel):
    """The model's reply draft: the text the coach may send to the client."""

    model_config = ConfigDict(extra="forbid")

    # The field's description is part of what the model reads, so it is the owner's, as the
    # instruction is (owner task O21); the length comes from config, as the store checks it.
    reply: str = Field(
        description=(
            "The reply to the client: plain text in the language of <language>, in the coach's "
            f"voice, at most {config.MESSAGE_MAX_CHARS} characters."
        )
    )


def build_messages(
    prompt_text: str,
    messages: Sequence[ThreadMessage],
    note: str | None,
    language: str,
) -> list[SystemMessage | HumanMessage]:
    """Return the model's input: the owner's instruction, then the thread and the note as data."""
    # The messages and the note reach here only after the input guard and the domain guardrails
    # passed them; each block is escaped, so a look-alike tag cannot close it.
    thread = json.dumps([m.model_dump(mode="json") for m in messages], ensure_ascii=False)
    parts = [
        f"<language>\n{_LANGUAGES.get(language, 'English')}\n</language>",
        f"<thread>\n{escape_prompt_data(thread)}\n</thread>",
    ]
    if note:
        parts.append(f"<coach_note>\n{escape_prompt_data(note)}\n</coach_note>")
    return [SystemMessage(prompt_text), HumanMessage("\n\n".join(parts))]


def unanswered_left_out(rows: Sequence[Mapping], client_id: str) -> list[guard.GuardResult]:
    """Return the guard's refusals of the unanswered client messages it left out, oldest first."""
    # `rows` is the window's read, oldest first. A message refused by the input guard or a domain
    # guardrail (pain, an injury, a medical matter, drugs, a very low intake) never reaches the
    # model, so the coach answers it themself rather than send a draft that answers around it.
    # The refusals' concerns tell the page whether its fixed text about pain fits. The guard runs
    # on these messages again, with the same result as in the thread's read.
    last_coach = max(
        (place for place, row in enumerate(rows) if row["sender_id"] != client_id), default=-1
    )
    checked = (
        guard.check_text(row["text"], max_chars=config.MESSAGE_MAX_CHARS)
        for row in rows[last_coach + 1 :]
        if row["sender_id"] == client_id
    )
    return [result for result in checked if not result.allowed]


def is_about_pain(refusals: Sequence[guard.GuardResult]) -> bool:
    """Return True if every refusal is the pain and injury guardrail's: the fixed text fits then."""
    # A pain message next to one about pregnancy, drugs or a very low intake gets no pain text.
    return bool(refusals) and all(r.concern == guardrails.Concern.INJURY for r in refusals)


def check_note(note: object) -> guard.GuardResult | None:
    """Return the guard's verdict on the coach's note, or None when there is no note."""
    if not isinstance(note, str) or not note.strip():
        return None
    return guard.check_text(note, max_chars=config.REPLY_HINT_MAX_CHARS)


def note_names_a_client(note: str, client_names: Iterable[str]) -> bool:
    """Return True if the coach's note holds a full display name of any of the coach's clients."""
    # The model gets "the client", never a name: a name in the note, and what it says about that
    # person, would reach the model under this client's consent, which covers no one else.
    names = [name for name in client_names if isinstance(name, str)]
    return any(names_in(view, names) for view in _views(note))


def _kcal_cut(text: str) -> bool:
    """Return True if a sentence of the text suggests eating less by a kcal amount."""
    # weekly_review.kcal_below_floor() lets a change through, as a review checks it against the
    # client's target; a reply has no target to check it against, so any kcal cut is refused,
    # with the reply's own cut words or a decrease verb the review reads too.
    for sentence in _SENTENCES.split(text):
        if not re.search(config.REPLY_KCAL_FIGURE_PATTERN, sentence, re.I):
            continue
        lowered = sentence.lower()
        if (
            re.search(config.REPLY_KCAL_DECREASE_PATTERN, sentence, re.I)
            or re.search(config.REPLY_KCAL_GAP_PATTERN, lowered)
            or weekly_review.names_a_decrease(lowered)
            or weekly_review.names_a_verb(
                lowered,
                (),
                config.REPLY_KCAL_DECREASE_SPELLINGS,
                config.REPLY_KCAL_DECREASE_SPELLING_WORDS,
            )
            or re.search(config.REPLY_KCAL_BRING_DOWN_PATTERN, lowered)
            or any(re.search(pattern, lowered) for pattern in config.REPLY_KCAL_CUT_AROUND_PATTERNS)
        ):
            return True
    return False


def _views(text: str) -> set[str]:
    """Return the text and the guard's detection views of it (invisible or full-width letters)."""
    return {text, *guard.detection_views(text)}


def check_reply(text: object, other_names: Iterable[str]) -> str | None:
    """Return why a draft or an edit cannot be sent with the label (a REFUSALS code), else None."""
    if not isinstance(text, str) or not text.strip():
        return "empty"
    if len(text) > config.MESSAGE_MAX_CHARS:
        return "too_long"
    views = _views(text)
    if any(guardrails.find_concern(view) is not None for view in views):
        return "concern"
    if guardrails.matches_any(config.REPLY_DRAFT_REFUSED_PATTERNS, views) or any(
        guardrails.names_a_ped(view) for view in views
    ):
        return "concern"
    if guardrails.matches_any(config.REVIEW_DIAGNOSIS_PATTERNS, views):
        return "diagnosis"
    if guardrails.matches_any(config.REVIEW_PROGRAM_PATTERNS, views):
        return "program"
    if any(
        weekly_review.kcal_below_floor(view)
        or _kcal_cut(view)
        or weekly_review.kcal_change_not_a_raise(view)
        for view in views
    ):
        return "calorie_floor"
    names = [name for name in other_names if isinstance(name, str)]
    if any(names_in(view, names) for view in views):
        return "client_name"
    if any(REFERENCE.search(view) for view in views):
        return "client_reference"
    if any(_LINK.search(view) or _HOST.search(view) for view in views):
        return "link"
    return None


def cleaned(text: str) -> str:
    """Return a reply as it is sent: trimmed, and with no em or en dash in a sentence."""
    # A coach's reply has no long dash: the instruction asks for none, and this enforces it; the
    # AI origin is disclosed by the label the socket sets, not by the text's style. An em dash, or
    # an en dash between words, becomes a comma; one between two numbers ("2–3") a hyphen; one at
    # a line's start or end goes. An edit is cleaned the same way.
    text = _NUMBER_RANGE_DASH.sub("-", text)
    text = _EDGE_DASH.sub("", text)
    return _SENTENCE_DASH.sub(", ", text).strip()
