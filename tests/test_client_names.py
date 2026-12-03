"""The matcher that reads a client's name the coach types as the chat's reference (T11.24).

Every example starts in a new chat (empty `ClientRefs`) unless it says otherwise, so new references
are given in the order the names appear in the question. The display names are made up.
"""

import pytest

from src import client_names
from src.client_names import ClientName, NameRead
from src.tools.coach_clients import ClientRefs

SAM = ClientName("gym-sam", "Demo gymer Sam")
KIM = ClientName("gym-kim", "Demo gymer Kim")


def _read(text: str, *clients: ClientName, refs: ClientRefs | None = None) -> str:
    """Return the text as read for these clients in a new chat (or the given one)."""
    return client_names.read_names(text, clients, refs or ClientRefs()).text


def _client(name: str, user_id: str | None = None) -> ClientName:
    """Return a made-up client with this display name."""
    return ClientName(user_id or f"gym-{name.casefold().replace(' ', '-')}", name)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # The live check's question: a word only Sam's name has.
        (
            "Summarize what Sam and I wrote this week",
            "Summarize what client-1 and I wrote this week",
        ),
        (
            "Fasse zusammen, was Sam und ich geschrieben haben",
            "Fasse zusammen, was client-1 und ich geschrieben haben",
        ),
        # The full display name, without case.
        ("How is demo GYMER sam doing?", "How is client-1 doing?"),
        # English possessives keep their ending.
        ("What did Sam's week look like?", "What did client-1's week look like?"),
        ("What did Sam’s week look like?", "What did client-1’s week look like?"),
        # The German genitive's "s" goes with the name.
        ("Wie war Sams Woche?", "Wie war client-1 Woche?"),
        # A word that only contains the name is never read.
        ("Samuel and samosas", "Samuel and samosas"),
        # A single word needs its capital first letter.
        ("sam ate well", "sam ate well"),
        # Words every demo client has ("Demo", "gymer") are no client's alone.
        ("Demo gymer notes", "Demo gymer notes"),
        # Inside a code span, a link or a URL too.
        (
            "`Sam` and [Sam](https://example.com/Sam)",
            "`client-1` and [client-1](https://example.com/client-1)",
        ),
        # A hyphenated word is another word.
        ("Sam-like weeks", "Sam-like weeks"),
        # Full-width letters read as plain ones; only the name changes.
        ("How is Ｓａｍ?", "How is client-1?"),
        # Punctuation around the name stays.
        ("(Sam), Sam! Sam?", "(client-1), client-1! client-1?"),
    ],
)
def test_a_name_s_forms(text, expected):
    """Each form of Sam's name is read, and nothing else in the question changes."""
    assert _read(text, SAM, KIM) == expected


@pytest.mark.parametrize(
    "text",
    [
        "How much protein should a 70 kg man eat?",
        "What is a good meal before training?",
        "Will creatine help my clients?",
        "May I eat late in the evening?",
        "Wie viel Müsli isst sie?",
        "Wie viel Protein isst Koch?",
        "Was ist ein gutes Frühstück für den Muskelaufbau?",
    ],
)
def test_benign_questions_are_unchanged_byte_for_byte(text):
    """Questions without a client's name come out exactly as given."""
    assert _read(text, SAM, KIM) == text


def test_a_german_noun_is_read_only_when_it_is_a_client_s_name():
    """'Koch' stays with no client called Koch and becomes the reference with one."""
    assert _read("Wie viel Protein isst Koch?", SAM) == "Wie viel Protein isst Koch?"
    assert _read("Wie viel Protein isst Koch?", _client("Koch")) == (
        "Wie viel Protein isst client-1?"
    )


def test_accents_are_dropped_to_find_a_match():
    """'Zoe' reads as 'Zoë', and only the name changes."""
    assert _read("Hat Zoe gut gegessen?", _client("Zoë")) == "Hat client-1 gut gegessen?"
    assert _read("Hat Zoë gut gegessen?", _client("Zoe")) == "Hat client-1 gut gegessen?"


def test_a_combining_accent_goes_with_the_name():
    """A name typed with a combining accent after its last letter is replaced whole."""
    typed = "Hat Zoe\u0308 gegessen?"
    assert len(typed) == len("Hat Zoe gegessen?") + 1
    assert _read(typed, _client("Zo\u00eb")) == "Hat client-1 gegessen?"


def test_a_word_that_only_contains_a_one_word_name_is_never_read():
    """'Maximum' and 'maximum' are no client named Max."""
    assert _read("Maximum and maximum", _client("Max")) == "Maximum and maximum"


def test_a_reference_look_alike_with_punctuation_is_never_read():
    """A gymer named 'Client-1.' never takes a typed client-1 from the chat's own client."""
    refs = ClientRefs()
    refs.reference_for(KIM.user_id, KIM.name)
    mapped = client_names.read_names(
        "How is Client-1. Tell me", (KIM, _client("Client-1.", "gym-x")), refs
    )
    assert mapped.text == "How is Client-1. Tell me"


def test_a_word_two_clients_share_with_and_without_a_dot_stays_as_typed():
    """'Dr.' and 'Dr' are one word two clients share; a full name reads with or without the dot."""
    clients = (_client("Dr. Sam", "gym-1"), _client("Dr Kim", "gym-2"))
    assert _read("Ask Dr about it", *clients) == "Ask Dr about it"
    # "Dr Kim" has no dot, so "Dr. Kim" is the shared word "Dr" and then Kim.
    assert _read("Ask Dr. Kim about it", *clients) == "Ask Dr. client-1 about it"
    assert _read("Ask Dr Kim about it", *clients) == "Ask client-1 about it"
    assert _read("Ask Dr Sam about it", *clients) == "Ask client-1 about it"


def test_names_that_differ_only_by_a_dot_are_one_shared_name():
    """'Dr. Sam' and 'Dr Sam' of two clients read the same to a person: both stay as typed."""
    clients = (_client("Dr. Sam", "gym-1"), _client("Dr Sam", "gym-2"))
    for text in ("How is Dr Sam?", "How is Dr. Sam?"):
        assert _read(text, *clients) == text


def test_a_full_name_typed_without_its_dot_is_one_reference():
    """With 'Dr. Sam' the only client, 'Dr Sam' is one span read once, the sentence's dot kept."""
    mapped = client_names.read_names("How is Dr Sam.", (_client("Dr. Sam"),), ClientRefs())
    assert mapped.text == "How is client-1."
    assert mapped.read == (NameRead("Dr Sam", "client-1"),)


def test_a_sentence_s_end_never_joins_two_words_into_a_full_name():
    """'Sam. Lee Park' is Sam's sentence ending and Lee Park, never 'Sam Lee'."""
    clients = (_client("Sam Lee", "gym-1"), _client("Lee Park", "gym-2"))
    mapped = client_names.read_names("Talk to Sam. Lee Park wants a plan.", clients, ClientRefs())
    assert mapped.text == "Talk to client-1. client-2 wants a plan."
    assert mapped.read == (NameRead("Sam", "client-1"), NameRead("Lee Park", "client-2"))


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("Sam 'Rocky' Lee", "How is Sam 'Rocky' Lee?"),
        ("Sam 'Rocky' Lee", "How is Sam Rocky Lee?"),
        ("Sam - Lee", "How is Sam - Lee?"),
        ("Sam - Lee", "How is Sam Lee?"),
    ],
)
def test_a_full_name_with_punctuation_of_its_own_reads_with_or_without_it(name, text):
    """A display name's own quotes or lone hyphen may be typed or left out: one reference."""
    mapped = client_names.read_names(text, (_client(name),), ClientRefs())
    assert mapped.text == "How is client-1?"
    assert len(mapped.read) == 1


def test_a_name_in_underscore_italics_is_read():
    """'_Sam_' in Markdown italics is the client Sam."""
    assert _read("How is _Sam_ doing?", _client("Sam")) == "How is _client-1_ doing?"


def test_a_name_glued_to_an_identifier_by_an_underscore_is_read():
    """An underscore is a word edge, so 'Sam_Lee' holds the client Sam (a name for a name)."""
    assert _read("Sam_Lee notes", _client("Sam")) == "client-1_Lee notes"


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("O'Neil", "Did O’Neil eat?"),
        ("O'Neil", "Did O‘Neil eat?"),
        ("Sam 'Rocky' Lee", "Did Sam ’Rocky’ Lee eat?"),
    ],
)
def test_a_curly_apostrophe_reads_as_the_name_s_straight_one(name, text):
    """A name typed with a curly apostrophe (as phones type one) is one reference."""
    mapped = client_names.read_names(text, (_client(name),), ClientRefs())
    assert mapped.text == "Did client-1 eat?"
    assert len(mapped.read) == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Did O'Neil's plan help?", "Did O'Neil's plan help?"),
        ("Did O’Neil’s plan help?", "Did O’Neil’s plan help?"),
        ("Did D'Angelo eat?", "Did D'Angelo eat?"),
        # A name in single quotes is still read.
        ("Did 'Neil' eat?", "Did 'client-1' eat?"),
    ],
)
def test_a_name_after_a_letter_and_an_apostrophe_is_never_read(text, expected):
    """'O'Neil' is no client named Neil, and 'D'Angelo' none named Angelo."""
    assert _read(text, _client("Neil Ray"), _client("Angelo Lee")) == expected


def test_possessives_of_a_name_ending_in_s():
    """'Jonas'' and 'Jonas's' keep their ending."""
    jonas = _client("Jonas")
    assert _read("Jonas' week", jonas) == "client-1' week"
    assert _read("Jonas's week", jonas) == "client-1's week"


def test_a_genitive_that_is_itself_a_client_s_name_is_that_client():
    """'Sams' is read as the client named Sams, never as Sam's genitive."""
    clients = (_client("Sam"), _client("Sams"))
    mapped = client_names.read_names("Sams Woche", clients, ClientRefs())
    assert mapped.text == "client-1 Woche"
    assert mapped.refs.user_id("client-1") == "gym-sams"


def test_a_genitive_of_a_shared_word_stays_as_typed():
    """'Sams' stays when Sams is a word two clients share."""
    clients = (_client("Sam"), _client("Sams A"), _client("Sams B"))
    assert _read("Sams Woche", *clients) == "Sams Woche"


def test_the_longest_name_is_read_first():
    """With 'Sam' and 'Sam Lee', 'Sam Lee' is Sam Lee and 'Sam' alone stays (a shared word)."""
    clients = (_client("Sam"), _client("Sam Lee"))
    mapped = client_names.read_names("Sam Lee and Sam", clients, ClientRefs())
    assert mapped.text == "client-1 and Sam"
    assert mapped.refs.user_id("client-1") == "gym-sam-lee"


def test_a_word_two_clients_share_stays_as_typed():
    """'Sam' is no client's alone when two have it; their other words still read."""
    clients = (_client("Sam Lee"), _client("Sam Ray"))
    assert _read("Sam and Lee", *clients) == "Sam and client-1"


def test_the_same_name_for_two_clients_stays_as_typed():
    """Two clients with the same display name: neither the name nor its words are read."""
    clients = (_client("Sam Lee", "gym-1"), _client("Sam Lee", "gym-2"))
    assert _read("How is Sam Lee?", *clients) == "How is Sam Lee?"


def test_a_client_with_two_relationships_counts_once():
    """The same user ID twice (an ended and a new relationship) is one client."""
    assert _read("How is Sam?", SAM, SAM) == "How is client-1?"


def test_new_references_follow_the_names_order_in_the_question():
    """Kim first in the question gets client-1, Sam client-2."""
    mapped = client_names.read_names("Kim and Sam", (SAM, KIM), ClientRefs())
    assert mapped.text == "client-1 and client-2"
    assert mapped.refs.names() == {"client-1": KIM.name, "client-2": SAM.name}
    assert mapped.read == (NameRead("Kim", "client-1"), NameRead("Sam", "client-2"))


def test_a_known_client_keeps_their_reference():
    """A client listed earlier in the chat keeps their reference; a new one gets the next."""
    refs = ClientRefs()
    refs.reference_for(KIM.user_id, KIM.name)
    mapped = client_names.read_names("Sam and Kim", (SAM, KIM), refs)
    assert mapped.text == "client-2 and client-1"


def test_the_chat_s_references_change_only_when_kept():
    """The mapping works on a copy: the chat's references change only through keep()."""
    refs = ClientRefs()
    mapped = client_names.read_names("How is Sam?", (SAM,), refs)
    assert refs.names() == {}
    refs.keep(mapped.refs)
    assert refs.names() == {"client-1": SAM.name}


def test_each_matched_word_is_one_line():
    """A name typed twice is one line; two forms of it are two."""
    mapped = client_names.read_names("Sam, Sam and Sams Woche", (SAM,), ClientRefs())
    assert mapped.read == (NameRead("Sam", "client-1"), NameRead("Sams", "client-1"))


@pytest.mark.parametrize(
    ("names", "text", "expected"),
    [
        (("Client", "Sam"), "my client Sam", "my client client-1"),
        (
            ("Protein", "Sam"),
            "How much protein does Sam eat?",
            "How much protein does client-1 eat?",
        ),
        (("Coach",), "my coach notes", "my coach notes"),
        # A known limit: an everyday word with its capital is read (the page's line shows it).
        (("Will", "Sam"), "Will Sam train today?", "client-1 client-2 train today?"),
    ],
)
def test_display_names_that_are_everyday_words(names, text, expected):
    """A one-word display name is read only with its capital first letter, as a single word."""
    assert _read(text, *map(_client, names)) == expected


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("Rei Tan", "Wie viel Reis isst Sam?", "Wie viel client-1 isst client-2?"),
        ("Mai Le", "Isst Sam Mais?", "Isst client-1 client-2?"),
        ("Mark Lee", "Sam says the Marks are fine.", "client-1 says the client-2 are fine."),
    ],
)
def test_a_word_with_an_s_is_read_as_a_genitive_even_when_it_is_a_noun(name, text, expected):
    """A known limit: a client's word plus "s" is read as that client, food nouns included."""
    assert _read(text, _client(name), SAM) == expected


def test_a_display_name_of_two_everyday_words_is_read_without_case():
    """A known limit: 'Leg Day' is a full display name, so 'my leg day plan' reads it."""
    assert _read("my leg day plan", _client("Leg Day")) == "my client-1 plan"


@pytest.mark.parametrize("name", ["client-2", "Client-2", "client-2 Lee"])
def test_a_name_that_looks_like_a_reference_is_never_read(name):
    """A typed 'client-2' stays the chat's own reference, whoever is named like it."""
    assert _read("How is client-2?", _client(name, "gym-x")) == "How is client-2?"


def test_a_client_named_client_never_reads_inside_a_reference():
    """'Client-2' is a reference, not the client named 'Client' followed by '-2'."""
    assert _read("How is Client-2?", _client("Client")) == "How is Client-2?"


def test_an_inserted_reference_is_never_read_again():
    """One pass: a client named like a reference's word cannot rename what was put in."""
    clients = (_client("Sam"), _client("Client"))
    assert _read("Sam", *clients) == "client-1"


def test_a_one_letter_word_is_never_read():
    """'S' or 'J.' of a name is too short to be read as the client."""
    assert _read("S J. went", _client("S J. Smith")) == "S J. went"


def test_no_clients_changes_nothing():
    """A coach with no clients gets the text as given and nothing read."""
    mapped = client_names.read_names("How is Sam?", (), ClientRefs())
    assert (mapped.text, mapped.read) == ("How is Sam?", ())


def test_a_second_client_joining_makes_a_later_name_stay():
    """Once a second client has 'Sam', a later 'Sam' stays; the earlier reference is kept."""
    refs = ClientRefs()
    first = client_names.read_names("How is Sam?", (SAM,), refs)
    refs.keep(first.refs)
    other = ClientName("gym-sam-2", "Sam Ray")
    second = client_names.read_names("And Sam?", (SAM, other), refs)
    assert first.text == "How is client-1?"
    assert second.text == "And Sam?"
    assert second.refs.names() == {"client-1": SAM.name}
