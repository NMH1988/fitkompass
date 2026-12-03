"""A client's name the coach types in the chat, read as the chat's reference (T11.24).

The model of a coach's chat never gets a client's name (T9.17): it knows a client by the chat's
reference (`client-1`, `ClientRefs`), while the coach's page shows each reference as the name. So a
coach who asks about "Sam" is answered with a question back about which reference Sam is. Before
the question reaches any model, `read_names()` replaces each client's name the coach typed with
that client's reference, giving one to a client who has none yet in this chat.

What is read: the full display name, without case, as whole words in a row, with or without the
dots, apostrophes and hyphens the name itself has between them ("Dr Sam" for "Dr. Sam") but no
other ("Sam. Lee" is no "Sam Lee": a sentence ends there); and a single word of
it, typed with a capital first letter and of at least `config.CLIENT_NAME_MIN_LETTERS` letters,
when no other client the coach has had (active or ended, by user ID) has that word in their name.
A display name of one word is such a single word; a single word is compared without the dots,
apostrophes and hyphens at its ends ("Dr." is "Dr"). A name or word two clients share stays as
typed, so the model asks which client is meant. A name or word that looks like a reference
("client-2") is never read, so a typed reference always stays the chat's own.

The text and the names are folded to find a match (NFKD, so full-width letters read as plain ones,
and accents dropped, so "Zoe" reads as "Zoë"; a curly apostrophe reads as the straight one a
display name holds, so "O’Neil" is "O'Neil"); the folded text is used only to find one. The text
returned is the given text unchanged except for each matched span, replaced by the reference. An
English possessive keeps its ending ("Sam's" becomes "client-1's"); a German genitive's "s" goes
with the name ("Sams Ziel" becomes "client-1 Ziel"), so the reference stands on its own for
`REFERENCE` and the preference check, unless that word is itself a client's name. When names
overlap ("Sam" and "Sam Lee") the longest is read first, and every match is found in one pass, so
a reference put in is never read again. A hyphen ends no word, as in `REFERENCE`: "Anna-Lena" is
not "Anna", and "Client-2" is never a client named "Client"; nor does an apostrophe after a letter
("O'Neil" is not "Neil"). An underscore does ("_Sam_" in Markdown italics is read).

Nothing here logs or keeps the names: the caller keeps the references in the coach's session.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from src import config
from src.tools.coach_clients import REFERENCE, ClientRefs


@dataclass(frozen=True)
class ClientName:
    """One client the coach has had, active or ended: the user ID and the display name."""

    user_id: str
    name: str


@dataclass(frozen=True)
class NameRead:
    """One span of the question read as a client: the words as typed and the reference."""

    word: str
    reference: str


@dataclass(frozen=True)
class Mapped:
    """The question with names replaced, what was read, and the references to keep if it goes on."""

    text: str
    read: tuple[NameRead, ...]
    # A copy of the chat's references with any new ones; the caller keeps it only when the turn
    # goes on, so a question refused afterwards gives no client a reference.
    refs: ClientRefs


@dataclass(frozen=True)
class _Candidate:
    """A form read as one client: its folded words, its pattern, and whether it needs a capital."""

    words: tuple[str, ...]
    pattern: str
    client: ClientName
    capital: bool


# The punctuation a display name may hold (config.DISPLAY_NAME_PATTERN) that is not part of a
# single word when it ends one ("Dr.", "Jonas'", "-Lee").
_WORD_EDGES = ".'-"
# The typographic apostrophes (right and left single quotation marks), folded to "'".
_CURLY_APOSTROPHES = "’‘"


def _fold_char(char: str) -> str:
    """Return one character's form for matching: a curly apostrophe as "'", else NFKD unmarked."""
    # NFKD: full-width and other compatibility letters read as plain ones, accents come apart and
    # are dropped (as the guard's detection views do, src/guard.py).
    # A curly apostrophe (as phones type one) reads as the straight one display names hold.
    if char in _CURLY_APOSTROPHES:
        return "'"
    decomposed = unicodedata.normalize("NFKD", char)
    return "".join(part for part in decomposed if unicodedata.category(part)[0] != "M")


def _fold(text: str) -> str:
    """Return the text's form for matching, character by character."""
    return "".join(_fold_char(char) for char in text)


def _key(words: Sequence[str]) -> str:
    """Return the comparison key of folded words: joined by one space, without case."""
    return " ".join(words).casefold()


def _letters(word: str) -> int:
    """Return how many letters a word has."""
    return sum(char.isalpha() for char in word)


def _candidates(clients: Sequence[ClientName]) -> tuple[list[_Candidate], set[str]]:
    """Return the forms read as a client, and the keys of every client's name and words."""
    # One entry per user ID: a client with two relationships counts once.
    names = {client.user_id: client.name for client in clients}
    owners: dict[str, set[str]] = {}
    forms: list[tuple[str, tuple[str, ...], str, bool]] = []
    for user_id, name in names.items():
        words = tuple(_fold(name).split())
        # Each word without the punctuation a display name may have at its ends, so "Dr." and "Dr"
        # are one word two clients share, "Dr. Sam" and "Dr Sam" one name, and "Client-1." still
        # looks like a reference. The full name's pattern allows the name's own punctuation back
        # where the name has it (_full_name_pattern()).
        bare = tuple(word for word in (word.strip(_WORD_EDGES) for word in words) if word)
        if not bare:
            continue
        keys = {_key(bare), *(_key((word,)) for word in bare)}
        for key in keys:
            owners.setdefault(key, set()).add(user_id)
        if len(bare) > 1 and not REFERENCE.search(" ".join(bare)):
            forms.append((user_id, bare, _full_name_pattern(words), False))
        for word in dict.fromkeys(bare):
            if _letters(word) >= config.CLIENT_NAME_MIN_LETTERS and not REFERENCE.search(word):
                forms.append((user_id, (word,), re.escape(word), True))
    found: dict[str, _Candidate] = {}
    for user_id, words, pattern, capital in forms:
        # A name or word two clients share (by user ID) is left as typed.
        if owners[_key(words)] == {user_id}:
            client = ClientName(user_id, names[user_id])
            found.setdefault(_key(words), _Candidate(words, pattern, client, capital))
    return list(found.values()), set(owners)


def _optional(punctuation: str) -> str:
    """Return a pattern that matches the given punctuation or nothing."""
    return f"(?:{re.escape(punctuation)})?" if punctuation else ""


def _full_name_pattern(words: Sequence[str]) -> str:
    """Return a full name's pattern: its words in a row, with only its own punctuation between."""
    # Between two words only the punctuation the name has there may stand, and may be left out
    # ("Dr. Sam" reads "Dr Sam"; "Sam 'Rocky' Lee" and "Sam - Lee" read as written or without it),
    # so a sentence's end between two words ("Sam. Lee Park") never joins them into "Sam Lee".
    # Before the first word and after the last nothing is taken: it stays in the text.
    cores = [index for index, word in enumerate(words) if word.strip(_WORD_EDGES)]
    first, last = cores[0], cores[-1]
    parts: list[str] = []
    for index in range(first, last + 1):
        word = words[index]
        core = word.strip(_WORD_EDGES)
        if not core:
            # A word of punctuation only ("-" in "Sam - Lee"), with its space, may be left out.
            parts.append(rf"(?:{re.escape(word)}\s+)?")
            continue
        if index != first:
            parts.append(_optional(word[: len(word) - len(word.lstrip(_WORD_EDGES))]))
        parts.append(re.escape(core))
        if index != last:
            parts.append(_optional(word[len(word.rstrip(_WORD_EDGES)) :]) + r"\s+")
    return "".join(parts)


def _folded_with_places(text: str) -> tuple[str, list[int]]:
    """Return the text's folded form and, for each folded character, its place in the text."""
    folded: list[str] = []
    places: list[int] = []
    for place, char in enumerate(text):
        form = _fold_char(char)
        folded.append(form)
        places.extend([place] * len(form))
    return "".join(folded), places


def _pattern(candidates: Sequence[_Candidate]) -> re.Pattern[str]:
    """Return one pattern of every form, the longest first, each as its own named group."""
    # Alternatives are tried in order at each place, so the longest form wins where forms start
    # together ("Sam Lee" before "Sam"); finditer() then goes on after it, one pass in all.
    alternatives = "|".join(
        f"(?P<c{number}>{candidate.pattern})" for number, candidate in enumerate(candidates)
    )
    # No letter, digit or hyphen next to the name, nor a letter and an apostrophe before it
    # ("O'Neil" is no client named Neil), so a name in quotes ('Sam') is still read. An underscore
    # is an edge, so a name in Markdown italics (_Sam_) is read too.
    return re.compile(
        rf"(?<![^\W_])(?<!-)(?<!\w')(?:{alternatives})(?P<genitive>s)?(?![^\W_])(?!-)",
        re.IGNORECASE,
    )


def read_names(text: str, clients: Sequence[ClientName], refs: ClientRefs) -> Mapped:
    """Return the text with each client's name the coach typed replaced by their reference."""
    trial = ClientRefs(dict(refs.by_reference))
    candidates, keys = _candidates(clients)
    if not candidates:
        return Mapped(text, (), trial)
    # The longest first, by its folded text, so overlapping names read the longest.
    candidates.sort(key=lambda candidate: len(" ".join(candidate.words)), reverse=True)
    folded, places = _folded_with_places(text)
    parts: list[str] = []
    read: dict[tuple[str, str], NameRead] = {}
    done = 0
    for match in _pattern(candidates).finditer(folded):
        # Exactly one form's group matched; "genitive" is the optional "s" after it.
        group = next(
            name
            for name, value in match.groupdict().items()
            if value is not None and name != "genitive"
        )
        candidate = candidates[int(group[1:])]
        start = places[match.start()]
        end = places[match.end() - 1] + 1
        # A mark typed after the last letter (a combining accent) goes with the name.
        while end < len(text) and not _fold_char(text[end]):
            end += 1
        if candidate.capital and not text[start].isupper():
            # The word is skipped whole, never searched again for a shorter form inside it: a
            # lowercase word is everyday text, not a client's name.
            continue
        genitive = (*candidate.words[:-1], candidate.words[-1] + "s")
        if match.group("genitive") is not None and _key(genitive) in keys:
            # "Sams" is itself a client's name or word: it stays as typed.
            continue
        reference = trial.reference_for(candidate.client.user_id, candidate.client.name)
        word = text[start:end]
        read.setdefault((word, reference), NameRead(word, reference))
        parts.extend((text[done:start], reference))
        done = end
    parts.append(text[done:])
    return Mapped("".join(parts), tuple(read.values()), trial)
