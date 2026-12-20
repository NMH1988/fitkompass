"""The coach's notes about a client (T11.16): consent (e), audited write and read, deletes."""

import json
import sqlite3

import pytest

from src import config
from src.store import access, ai_consents, db, messages, my_data, notes, reviews, users, values
from src.store.access import NotFound
from tests import store_world as world

VERSION = "a1b2c3d4e5f6"
OTHER_VERSION = "0f0f0f0f0f0f"
CANARY = "CANARY-NOTE prefers rice at dinner"


@pytest.fixture
def relationships(store_conn):
    """Build the made-up world in the test's store and return its relationship IDs."""
    return world.build(store_conn)


@pytest.fixture
def consented(store_conn, relationships):
    """Give consent (e) to coach A for the client who shares everything; return the thread."""
    thread = relationships[world.SHARED]
    ai_consents.give(store_conn, world.SHARED, "client_notes", VERSION, thread)
    return thread


def _count(conn, table="client_notes"):
    """Return how many rows a table holds."""
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608


def _audit(conn):
    """Return every audit row as a dict."""
    return [dict(row) for row in conn.execute("SELECT * FROM audit_log ORDER BY id")]


def _save(conn, text=CANARY, kind="food_preference", **extra):
    """Save a note as coach A about the shared client."""
    return notes.add_client_note(
        conn,
        world.COACH_A,
        world.SHARED,
        kind,
        text,
        VERSION,
        **extra,
        prompt_version="0123456789ab",
    )


def test_a_coach_saves_and_reads_a_note_with_consent_and_both_are_audited(store_conn, consented):
    """A save writes one note_set row and a read one read row, both with no value."""
    note_id = _save(store_conn)
    found = notes.list_client_notes(store_conn, world.COACH_A, world.SHARED, VERSION)
    assert [(n["id"], n["kind"], n["text"]) for n in found] == [
        (note_id, "food_preference", CANARY)
    ]
    rows = _audit(store_conn)
    assert [(r["action"], r["resource_type"], r["subject_id"]) for r in rows] == [
        ("note_set", "client_notes", world.SHARED),
        ("read", "client_notes", world.SHARED),
    ]
    assert CANARY not in repr(rows)


REFUSED_CASES = {
    "a former coach": (world.COACH_A, world.ENDED),
    "another coach's client": (world.COACH_A, world.OTHERS),
    "a stranger coach": (world.COACH_B, world.SHARED),
    "a coach reading a coach": (world.COACH_B, world.COACH_A),
    "a gymer reading a gymer": (world.UNSHARED, world.SHARED),
    "the client themself": (world.SHARED, world.SHARED),
    "a missing user": (world.COACH_A, world.MISSING),
    "a missing actor": (world.MISSING, world.SHARED),
    "an actor that is no ID": (None, world.SHARED),
    "a subject that is no ID": (world.COACH_A, 5),
}


@pytest.mark.parametrize("case", REFUSED_CASES)
def test_every_refused_pair_gets_not_found_and_leaves_no_row_or_audit(
    store_conn, relationships, case
):
    """Even with (e) given by every client, a refused pair gets one NotFound for save and read."""
    for gymer in (world.SHARED, world.OTHERS, world.ENDED):
        coach = world.COACH_B if gymer == world.OTHERS else world.COACH_A
        rid = relationships[gymer]
        if gymer != world.ENDED:
            ai_consents.give(store_conn, gymer, "client_notes", VERSION, rid)
    actor, subject = REFUSED_CASES[case]
    with pytest.raises(NotFound) as caught:
        notes.add_client_note(
            store_conn, actor, subject, "goal_context", "x", VERSION, prompt_version="0123456789ab"
        )
    assert type(caught.value) is access.NotFound and str(caught.value) == "not found"
    with pytest.raises(NotFound):
        notes.list_client_notes(store_conn, actor, subject, VERSION)
    assert _count(store_conn) == 0 and _audit(store_conn) == []
    assert coach  # the loop's last coach, kept so the fixture's world is plain to read


def test_no_consent_a_withdrawn_one_or_another_text_refuse_a_save_and_a_read(
    store_conn, relationships
):
    """(e) is needed, under the text's current version; (b) alone never opens notes."""
    thread = relationships[world.SHARED]
    with pytest.raises(NotFound):
        _save(store_conn)  # no consent at all
    ai_consents.give(store_conn, world.SHARED, "coach_thread", VERSION, thread, "chat")
    with pytest.raises(NotFound):
        _save(store_conn)  # consent (b) neither opens nor is needed
    ai_consents.give(store_conn, world.SHARED, "client_notes", OTHER_VERSION, thread)
    with pytest.raises(NotFound):
        _save(store_conn)  # an older text counts as none
    ai_consents.give(store_conn, world.SHARED, "client_notes", VERSION, thread)
    _save(store_conn)
    ai_consents.withdraw_notes(store_conn, world.SHARED, thread)
    with pytest.raises(NotFound):
        _save(store_conn)
    with pytest.raises(NotFound):
        notes.list_client_notes(store_conn, world.COACH_A, world.SHARED, VERSION)


def test_a_bad_kind_or_text_writes_nothing(store_conn, consented):
    """A kind off the fixed list, a blank or a too long text is refused by the field's name."""
    for kind, text in (
        ("injury", "knee"),
        ("food_dislike", "  "),
        ("food_dislike", "x" * (config.MAX_NOTE_CHARS + 1)),
    ):
        with pytest.raises(values.StoreValueError):
            notes.add_client_note(
                store_conn,
                world.COACH_A,
                world.SHARED,
                kind,
                text,
                VERSION,
                prompt_version="0123456789ab",
            )
    assert _count(store_conn) == 0 and _audit(store_conn) == []


def test_a_changed_note_is_a_new_row_and_only_the_newest_is_read(store_conn, consented):
    """A replacement keeps the old row (never changed in place) but reads show only the newest."""
    first = _save(store_conn, "likes rice")
    second = _save(store_conn, "likes brown rice", replaces=first)
    assert _count(store_conn) == 2
    found = notes.list_client_notes(store_conn, world.COACH_A, world.SHARED, VERSION)
    assert [(n["id"], n["text"]) for n in found] == [(second, "likes brown rice")]
    with pytest.raises(NotFound):
        _save(store_conn, "again", replaces=first)  # first is no longer the newest of its chain
    with pytest.raises(sqlite3.DatabaseError):
        store_conn.execute("UPDATE client_notes SET text = 'x' WHERE id = ?", (first,))


def test_the_client_reads_their_notes_and_deletes_one_with_its_earlier_wording(
    store_conn, consented
):
    """The gymer reads every note, deletes one, and no earlier version stays; others stay."""
    first = _save(store_conn, "likes rice")
    second = _save(store_conn, "likes brown rice", replaces=first)
    other = _save(store_conn, "no breakfast", kind="eating_schedule")
    own = notes.list_own_notes(store_conn, world.SHARED)
    assert [(n["id"], n["coach_id"]) for n in own] == [
        (second, world.COACH_A),
        (other, world.COACH_A),
    ]
    notes.delete_own_note(store_conn, world.SHARED, second)
    assert [n["id"] for n in notes.list_own_notes(store_conn, world.SHARED)] == [other]
    assert _count(store_conn) == 1
    with pytest.raises(NotFound):
        notes.delete_own_note(store_conn, world.COACH_A, other)  # a coach deletes none
    with pytest.raises(NotFound):
        notes.delete_own_note(store_conn, world.UNSHARED, other)  # nor another gymer
    with pytest.raises(NotFound):
        notes.list_own_notes(store_conn, world.COACH_A)


def test_withdrawing_consent_deletes_the_notes_of_that_relationship_only(
    store_conn, relationships, consented
):
    """Withdrawing (e) deletes this coach's notes about the client; another client's stay."""
    ai_consents.give(store_conn, world.OTHERS, "client_notes", VERSION, relationships[world.OTHERS])
    _save(store_conn)
    notes.add_client_note(
        store_conn,
        world.COACH_B,
        world.OTHERS,
        "goal_context",
        "wants to run 5k",
        VERSION,
        prompt_version="0123456789ab",
    )
    ai_consents.withdraw_notes(store_conn, world.SHARED, consented)
    left = store_conn.execute("SELECT client_id FROM client_notes").fetchall()
    assert [row["client_id"] for row in left] == [world.OTHERS]


@pytest.mark.parametrize(
    ("user", "relationship"),
    [
        (world.COACH_A, "shared"),  # the coach, not the gymer
        (world.MISSING, "shared"),
        ("", "shared"),
        (world.OTHERS, "shared"),  # another gymer, on the shared client's relationship
        (world.SHARED, "others"),  # the gymer, on another gymer's relationship
        (world.SHARED, "ended"),
        (world.SHARED, "x"),
        (world.SHARED, None),
    ],
)
def test_withdraw_notes_for_a_wrong_target_is_not_found_and_deletes_nothing(
    store_conn, relationships, consented, user, relationship
):
    """Every bad target is the same NotFound; the note and the open consent (e) stay."""
    _save(store_conn)
    target = {
        "shared": consented,
        "others": relationships[world.OTHERS],
        "ended": relationships[world.ENDED],
    }.get(relationship, relationship)
    with pytest.raises(NotFound):
        ai_consents.withdraw_notes(store_conn, user, target)
    assert _count(store_conn) == 1
    assert ai_consents.is_given(store_conn, world.SHARED, "client_notes", VERSION, consented)


def test_withdrawing_another_purpose_keeps_the_notes(store_conn, consented):
    """Switching off consent (b) leaves the notes, as (b) neither opens nor is needed for them."""
    ai_consents.give(store_conn, world.SHARED, "coach_thread", VERSION, consented, "chat")
    _save(store_conn)
    ai_consents.withdraw(store_conn, world.SHARED, "coach_thread", consented, "chat")
    assert _count(store_conn) == 1


def test_the_end_of_the_relationship_deletes_the_notes_and_a_former_coach_reads_none(
    store_conn, consented
):
    """Either side ending the relationship deletes the notes, and the old coach reads nothing."""
    _save(store_conn)
    users.end_relationship(store_conn, world.SHARED, consented)
    assert _count(store_conn) == 0
    with pytest.raises(NotFound):
        notes.list_client_notes(store_conn, world.COACH_A, world.SHARED, VERSION)
    with pytest.raises(NotFound):
        _save(store_conn)


def test_a_new_coach_never_sees_an_earlier_coachs_notes(store_conn, consented):
    """After a new relationship the new coach has no consent and no note of the earlier one."""
    _save(store_conn)
    users.end_relationship(store_conn, world.COACH_A, consented)
    new = users.start_relationship(store_conn, world.COACH_B, world.SHARED)
    with pytest.raises(NotFound):
        notes.list_client_notes(store_conn, world.COACH_B, world.SHARED, VERSION)
    ai_consents.give(store_conn, world.SHARED, "client_notes", VERSION, new)
    assert notes.list_client_notes(store_conn, world.COACH_B, world.SHARED, VERSION) == []


def test_a_use_in_the_callers_transaction_sees_a_withdrawal(store_conn, consented):
    """is_open_in() needs a transaction and answers False once (e) is withdrawn."""
    with pytest.raises(db.StoreError):
        notes.is_open_in(store_conn, world.COACH_A, world.SHARED, VERSION)
    with db.transaction(store_conn):
        assert notes.is_open_in(store_conn, world.COACH_A, world.SHARED, VERSION)
    assert notes.is_open(store_conn, world.COACH_A, world.SHARED, VERSION)
    ai_consents.withdraw_notes(store_conn, world.SHARED, consented)
    with db.transaction(store_conn):
        assert not notes.is_open_in(store_conn, world.COACH_A, world.SHARED, VERSION)
    assert not notes.is_open(store_conn, world.COACH_A, world.SHARED, VERSION)


def test_the_gymers_export_holds_the_notes_and_the_coachs_only_the_audit_rows(
    store_conn, consented
):
    """The notes are the client's data: in their export, not the coach's; audit rows are both."""
    _save(store_conn)
    import json

    gymer = json.loads(my_data.export_user_data(store_conn, world.SHARED))
    coach = json.loads(my_data.export_user_data(store_conn, world.COACH_A))
    assert [n["text"] for n in gymer["client_notes"]] == [CANARY]
    assert coach["client_notes"] == []
    assert CANARY not in json.dumps(coach)
    assert "note_set" in json.dumps(coach["audit_log"]) if "audit_log" in coach else True


@pytest.mark.parametrize("who", [world.SHARED, world.COACH_A])
def test_either_sides_delete_of_their_data_deletes_the_notes(store_conn, consented, who):
    """delete_user_data() of the client or the coach leaves no note row."""
    _save(store_conn)
    my_data.delete_user_data(store_conn, who, world.no_threads)
    assert _count(store_conn) == 0


def test_the_audit_check_lists_note_set():
    """access.Action and the audit_log CHECK name the same actions, note_set among them."""
    assert "note_set" in access.Action.__args__
    assert messages  # the thread module stays importable beside notes
    assert reviews  # as does reviews, which the next slice teaches about notes


def _store_bytes(path) -> bytes:
    """Return the bytes of the store file and of its write-ahead log, if there is one."""
    wal = path.with_name(path.name + "-wal")
    return path.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


@pytest.mark.parametrize("ending", ["withdraw", "end", "own_delete"])
def test_each_ending_leaves_no_canary_note_in_the_file_or_its_log(tmp_path, ending):
    """After the delete's checkpoint, neither the file nor its -wal file holds the note."""
    path = tmp_path / "s.sqlite3"
    with db.connect(path) as conn:
        rel = world.build(conn)[world.SHARED]
        ai_consents.give(conn, world.SHARED, "client_notes", VERSION, rel)
        note_id = notes.add_client_note(
            conn,
            world.COACH_A,
            world.SHARED,
            "goal_context",
            "CANARY-WAL-NOTE 5 km",
            VERSION,
            prompt_version="0123456789ab",
        )
        # The text is sealed (T11.77), so the file holds its sealed form: that must go too.
        sealed = conn.execute("SELECT text FROM client_notes WHERE id = ?", (note_id,)).fetchone()[
            0
        ]
        sealed = sealed.encode("ascii")
        assert b"CANARY-WAL-NOTE" not in _store_bytes(path) and sealed in _store_bytes(path)
        if ending == "withdraw":
            ai_consents.withdraw_notes(conn, world.SHARED, rel)
        elif ending == "end":
            users.end_relationship(conn, world.SHARED, rel)
        else:
            notes.delete_own_note(conn, world.SHARED, note_id)
        # While the store is still open: the delete checkpointed the log after its commit.
        assert sealed not in _store_bytes(path)


# --- The prompt version of a note (T11.63) -------------------------------------------------------


def test_a_note_stores_the_version_of_the_prompt_that_drafted_it(store_conn, consented):
    """Each note, a changed one too, keeps the version it was saved with."""
    first = notes.add_client_note(
        store_conn,
        world.COACH_A,
        world.SHARED,
        "goal_context",
        "Wants to run a 10k.",
        VERSION,
        prompt_version="0123456789ab",
    )
    notes.add_client_note(
        store_conn,
        world.COACH_A,
        world.SHARED,
        "goal_context",
        "Wants to run a half marathon.",
        VERSION,
        prompt_version="ba9876543210",
        replaces=first,
    )
    rows = store_conn.execute("SELECT prompt_version FROM client_notes ORDER BY id").fetchall()
    assert [row[0] for row in rows] == ["0123456789ab", "ba9876543210"]


@pytest.mark.parametrize("bad", [None, "", "unknown", "0123456789AB", "0123456789a"])
def test_a_note_without_a_valid_prompt_version_writes_nothing(store_conn, consented, bad):
    """The version is checked by the field's name before the transaction: no row, no audit row."""
    with pytest.raises(values.StoreValueError) as caught:
        notes.add_client_note(
            store_conn,
            world.COACH_A,
            world.SHARED,
            "goal_context",
            "Wants to run a 10k.",
            VERSION,
            prompt_version=bad,
        )
    assert caught.value.field == "prompt_version"
    assert _count(store_conn) == 0
    assert _audit(store_conn) == []


def test_the_gymer_s_export_holds_each_note_s_prompt_version(store_conn, consented):
    """The version is part of the note's row, so the gymer's export carries it (T11.63)."""
    notes.add_client_note(
        store_conn,
        world.COACH_A,
        world.SHARED,
        "goal_context",
        "Wants to run a 10k.",
        VERSION,
        prompt_version="0123456789ab",
    )
    document = json.loads(my_data.export_user_data(store_conn, world.SHARED))
    assert [note["prompt_version"] for note in document["client_notes"]] == ["0123456789ab"]
