"""The store's free-text columns and review threads, sealed with the store's key (T11.77, D39)."""

import ast
import base64
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from langgraph._internal import _serde as lg_serde

from src import config, demo
from src.agent import review, review_threads
from src.config import environment as config_environment
from src.store import (
    ai_consents,
    crypto,
    db,
    food_requests,
    messages,
    my_data,
    notes,
    questions,
    ratings,
    recipe_comments,
    recipes,
    records,
    reviews,
    schema,
    sealing,
)
from tests import store_world as world
from tests.fakes import TEST_STORE_KEY

ROOT = Path(__file__).resolve().parents[1]
NOTES_VERSION = "a1b2c3d4e5f6"
PROMPT = "0123456789ab"
# One canary per sealed column, each written through the store's own function.
CANARIES = {
    crypto.MESSAGE_TEXT: "CANARY-SEAL-MESSAGE knee hurts",
    crypto.NOTE_TEXT: "CANARY-SEAL-NOTE trains at six",
    crypto.QUESTION_TEXT: "CANARY-SEAL-QUESTION why fewer carbs",
    crypto.PREFERENCE_TEXT: "CANARY-SEAL-PREFERENCE short answers",
    crypto.REVIEW_DRAFT: "CANARY-SEAL-DRAFT slept badly",
    crypto.REVIEW_FINAL: "CANARY-SEAL-FINAL slept badly",
    crypto.FOOD_REQUEST_NAME: "CANARY-SEAL-FOOD grandma's soup",
    crypto.FOOD_REQUEST_NOTE: "CANARY-SEAL-FOOD-NOTE with noodles",
    crypto.COMMENT_TEXT: "CANARY-SEAL-COMMENT too sweet",
}
OATS = recipes.Ingredient(1001, "Oats, rolled", 80.0, 304.8, 10.6, 54.1, 5.2, 8.0)
OTHER_KEY = base64.urlsafe_b64encode(b"another-fake-store-key-32-bytes!").decode("ascii")


def _store_bytes(path: Path) -> bytes:
    """Return the bytes of a store file and of its write-ahead log, if there is one."""
    wal = path.with_name(path.name + "-wal")
    return path.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def _fill(conn) -> None:
    """Write every sealed column through the store's functions: the demo seed, then the rest."""
    demo.seed(conn)
    relationship = world.build(conn)[world.SHARED]
    messages.send_message(conn, world.SHARED, relationship, CANARIES[crypto.MESSAGE_TEXT])
    records.add_preference(conn, world.COACH_A, CANARIES[crypto.PREFERENCE_TEXT])
    ai_consents.give(conn, world.SHARED, "client_notes", NOTES_VERSION, relationship)
    notes.add_client_note(
        conn,
        world.COACH_A,
        world.SHARED,
        "eating_schedule",
        CANARIES[crypto.NOTE_TEXT],
        NOTES_VERSION,
        prompt_version=PROMPT,
    )
    review = reviews.save_review(
        conn,
        world.COACH_A,
        world.SHARED,
        period_start=date(2026, 10, 19),
        metrics={"logged_days": 3},
        data_quality={},
        draft={"observations": [CANARIES[crypto.REVIEW_DRAFT]]},
        model_version="m",
        prompt_version=PROMPT,
        scopes=("nutrition",),
    )
    final = {"observations": [CANARIES[crypto.REVIEW_FINAL]]}
    reviews.decide_review(conn, world.COACH_A, review, "edit", final=final)
    questions.ask_question(conn, world.SHARED, review, CANARIES[crypto.QUESTION_TEXT])
    food_requests.ask_food_request(
        conn,
        world.SHARED,
        CANARIES[crypto.FOOD_REQUEST_NAME],
        CANARIES[crypto.FOOD_REQUEST_NOTE],
    )
    recipe = recipes.save_recipe(
        conn, world.COACH_A, None, name="Oats", steps="Soak.", ingredients=(OATS,)
    )
    records.add_recipe_items(
        conn, world.SHARED, recipe, consumed_on=date(2026, 10, 20), meal="breakfast", factor=1.0
    )
    ratings.rate_recipe(conn, world.SHARED, recipe, 4)
    recipe_comments.save_comment(conn, world.SHARED, recipe, CANARIES[crypto.COMMENT_TEXT])


def _column_values(conn, column: crypto.Column) -> list:
    """Return every stored value of a sealed column, as it is in the file."""
    query = f"SELECT {column.name} FROM {column.table} WHERE {column.name} IS NOT NULL"  # noqa: S608
    return [row[0] for row in conn.execute(query)]


# --- The key ----------------------------------------------------------------------------------


def test_the_key_comes_from_the_store_section_of_the_secrets_file(secrets_from_file, monkeypatch):
    """[store] key in secrets.toml is the key, before the environment's."""
    monkeypatch.setenv(config.STORE_KEY_ENV_NAME, OTHER_KEY)
    secrets_from_file(f'[store]\nkey = "{TEST_STORE_KEY}"\n')
    assert config.store_key() == base64.urlsafe_b64decode(TEST_STORE_KEY)


def test_the_key_comes_from_the_environment_without_the_file(monkeypatch):
    """FITKOMPASS_STORE_KEY is the key when the secrets file has none."""
    monkeypatch.setenv(config.STORE_KEY_ENV_NAME, OTHER_KEY)
    assert config.store_key() == base64.urlsafe_b64decode(OTHER_KEY)


@pytest.mark.parametrize(
    "value",
    [
        "",
        config.STORE_KEY_PLACEHOLDER,
        base64.urlsafe_b64encode(b"too short").decode(),
        base64.urlsafe_b64encode(b"x" * 33).decode(),
        "not base64 at all!",
        "ÄÖÜ-not-ascii",
    ],
)
def test_a_missing_short_long_or_placeholder_key_is_none(monkeypatch, value):
    """Only 32 bytes of URL-safe base64 count as a key; anything else reads as no key."""
    monkeypatch.setenv(config.STORE_KEY_ENV_NAME, value)
    assert config.store_key() is None


def test_the_example_secrets_file_has_the_placeholder_commented_out():
    """The example names the [store] section with its placeholder, commented out."""
    example = (ROOT / ".streamlit" / "secrets.toml.example").read_text(encoding="utf-8")
    assert "# [store]" in example
    assert f'# key = "{config.STORE_KEY_PLACEHOLDER}"' in example


def test_the_real_store_stays_closed_and_unmade_without_its_key(monkeypatch):
    """No key: StoreError with the fixed message, and no folder or file is made."""
    monkeypatch.delenv(config.STORE_KEY_ENV_NAME)
    with pytest.raises(db.StoreError) as caught, db.connect():
        pass
    assert str(caught.value) == "The data file's key is not set or not valid."
    assert caught.value.__context__ is None
    assert not config.STORE_PATH.parent.exists()


def test_a_temporary_store_opens_with_this_process_s_own_key(tmp_path, monkeypatch):
    """A store at another path (a demo's, a test's) needs no configured key."""
    monkeypatch.delenv(config.STORE_KEY_ENV_NAME)
    path = tmp_path / "temporary.sqlite3"
    with db.connect(path) as conn:
        relationship = world.build(conn)[world.SHARED]
        messages.send_message(conn, world.SHARED, relationship, "hello")
    with db.connect(path) as conn:
        [found] = messages.list_messages(conn, world.SHARED, relationship)
    assert found["text"] == "hello"


def test_the_real_store_is_recognised_however_its_path_is_spelled(monkeypatch):
    """A relative or differently spelled path to STORE_PATH still needs the configured key."""
    monkeypatch.delenv(config.STORE_KEY_ENV_NAME)
    spelled = config.STORE_PATH.parent / "." / config.STORE_PATH.name
    with pytest.raises(db.StoreError):
        db.cipher_for(spelled)


_KEY_NAMES = {config.STORE_KEY_ENV_NAME, config.STORE_KEY_PLACEHOLDER}
_SCANNED = [*(ROOT / "src").rglob("*.py"), *(ROOT / "views").rglob("*.py")]
_SCANNED += [ROOT / "app.py", ROOT / "serve.py", *sorted((ROOT / "scripts").glob("*.py"))]


def test_only_the_config_function_reads_the_key():
    """No module but environment.py names the key's variable; only db.cipher_for() reads it."""
    environment = ROOT / "src" / "config" / "environment.py"
    named, callers = [], []
    for path in _SCANNED:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        relative = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in _KEY_NAMES:
                if path != environment:
                    named.append(relative)
            if (isinstance(node, ast.Attribute) and node.attr == "store_key") or (
                isinstance(node, ast.Name) and node.id == "store_key"
            ):
                callers.append(relative)
            if isinstance(node, ast.ImportFrom) and any(
                alias.name == "store_key" for alias in node.names
            ):
                callers.append(relative)
    assert named == []
    assert set(callers) == {"src/store/db.py"}
    assert config.store_key is config_environment.store_key


# --- The cipher -------------------------------------------------------------------------------


def test_a_sealed_value_opens_only_in_its_own_column_and_with_its_own_key():
    """Another column's associated data, another key or a changed byte: the fixed StoreError."""
    cipher = crypto.StoreCipher(base64.urlsafe_b64decode(TEST_STORE_KEY))
    sealed = cipher.seal("a value", crypto.MESSAGE_TEXT)
    assert cipher.open(sealed, crypto.MESSAGE_TEXT) == "a value"
    assert sealed != cipher.seal("a value", crypto.MESSAGE_TEXT)  # a new nonce each time
    other = crypto.StoreCipher(base64.urlsafe_b64decode(OTHER_KEY))
    changed = base64.urlsafe_b64decode(sealed)
    changed = base64.urlsafe_b64encode(changed[:-1] + bytes([changed[-1] ^ 1])).decode()
    for attempt in (
        lambda: cipher.open(sealed, crypto.NOTE_TEXT),
        lambda: other.open(sealed, crypto.MESSAGE_TEXT),
        lambda: cipher.open(changed, crypto.MESSAGE_TEXT),
        lambda: cipher.open("a plain value", crypto.MESSAGE_TEXT),
        lambda: cipher.open(None, crypto.MESSAGE_TEXT),
    ):
        with pytest.raises(db.StoreError) as caught:
            attempt()
        assert str(caught.value) == "A stored value could not be read with the store's key."
        assert caught.value.__context__ is None
        assert "a value" not in repr(caught.value)


def test_the_cipher_shows_nothing_of_its_key():
    """The cipher's repr is fixed, and a key that is not 32 bytes is refused without its value."""
    key = base64.urlsafe_b64decode(TEST_STORE_KEY)
    assert repr(crypto.StoreCipher(key)) == "StoreCipher()"
    with pytest.raises(db.StoreError) as caught:
        crypto.StoreCipher(key[:16])
    assert str(caught.value) == "The store's key is not 32 bytes."


def test_a_plain_connection_has_no_cipher():
    """A connection db.connect() did not open cannot seal: the fixed StoreError."""
    conn = sqlite3.connect(":memory:")
    with pytest.raises(db.StoreError) as caught:
        crypto.seal(conn, "x", crypto.MESSAGE_TEXT)
    assert str(caught.value) == "The store was opened without its key."
    conn.close()


# --- The store's files ------------------------------------------------------------------------


def test_every_sealed_column_is_sealed_in_the_file_and_read_back_plain(store_conn):
    """Each column holds only values that open; no canary is in the file or its log as text."""
    _fill(store_conn)
    cipher = crypto.cipher_of(store_conn)
    for column in crypto.SEALED:
        stored = _column_values(store_conn, column)
        assert stored, column  # the fill wrote every column
        for value in stored:
            crypto.open_value(store_conn, value, column)
            if column in crypto.JSON_COLUMNS:
                assert value.startswith('"')
            else:
                cipher.open(value, column)
    data = _store_bytes(config.STORE_PATH)
    for canary in CANARIES.values():
        assert canary.encode() not in data
    assert b"CANARY" not in data
    # Read back through the store, every value is plain again.
    [note] = notes.list_client_notes(store_conn, world.COACH_A, world.SHARED, NOTES_VERSION)
    assert note["text"] == CANARIES[crypto.NOTE_TEXT]
    preferences = records.list_preferences(store_conn, world.COACH_A, world.COACH_A)
    assert CANARIES[crypto.PREFERENCE_TEXT] in [row["text"] for row in preferences]


def test_the_export_holds_every_sealed_value_as_plain_text(store_conn):
    """The gymer's and the coach's exports open what they hold."""
    _fill(store_conn)
    gymer = my_data.export_user_data(store_conn, world.SHARED)
    coach = my_data.export_user_data(store_conn, world.COACH_A)
    for column in (
        crypto.MESSAGE_TEXT,
        crypto.NOTE_TEXT,
        crypto.QUESTION_TEXT,
        crypto.FOOD_REQUEST_NAME,
        crypto.FOOD_REQUEST_NOTE,
        crypto.COMMENT_TEXT,
    ):
        assert CANARIES[column] in gymer, column
    assert CANARIES[crypto.REVIEW_FINAL] in gymer
    assert CANARIES[crypto.PREFERENCE_TEXT] in coach
    assert CANARIES[crypto.REVIEW_DRAFT] in coach


def test_the_real_store_does_not_open_with_another_key(store_conn, monkeypatch):
    """Another key is refused at the connection, before it could read or seal a value."""
    relationship = world.build(store_conn)[world.SHARED]
    messages.send_message(store_conn, world.SHARED, relationship, "hello")
    monkeypatch.setenv(config.STORE_KEY_ENV_NAME, OTHER_KEY)
    with pytest.raises(db.StoreError) as caught, db.connect():
        pass
    assert str(caught.value) == "The data file's key is not set or not valid."
    assert caught.value.__context__ is None
    monkeypatch.setenv(config.STORE_KEY_ENV_NAME, TEST_STORE_KEY)
    with db.connect() as conn:
        listed = messages.list_messages(conn, world.SHARED, relationship)
        assert [row["text"] for row in listed] == ["hello"]


def test_a_value_sealed_with_another_key_does_not_open(store_conn):
    """A stored value sealed under another key is the fixed StoreError, never ciphertext."""
    other = crypto.StoreCipher(base64.urlsafe_b64decode(OTHER_KEY))
    with pytest.raises(db.StoreError):
        crypto.open_value(store_conn, other.seal("hello", crypto.MESSAGE_TEXT), crypto.MESSAGE_TEXT)


def test_the_store_holds_one_check_value_sealed_with_its_key(store_conn):
    """The key's check value is one sealed row that opens to the known text."""
    rows = store_conn.execute("SELECT id, value FROM store_key_check").fetchall()
    assert [row["id"] for row in rows] == [1]
    assert crypto.KEY_CHECK_TEXT not in rows[0]["value"]
    assert crypto.open_value(store_conn, rows[0]["value"], crypto.KEY_CHECK) == (
        crypto.KEY_CHECK_TEXT
    )


def test_the_check_value_is_never_changed_in_place(store_conn):
    """Its trigger refuses an update, as every record table's does."""
    with pytest.raises(sqlite3.IntegrityError, match="never changed in place"):
        store_conn.execute("UPDATE store_key_check SET value = value")


def test_a_store_without_its_check_value_does_not_open(store_conn):
    """A missing check row counts as a wrong key: the store stays closed."""
    path = Path(store_conn.execute("PRAGMA database_list").fetchone()[2])
    store_conn.execute("DELETE FROM store_key_check")
    with pytest.raises(db.StoreError), db.connect(path):
        pass


# --- The migration ----------------------------------------------------------------------------


def _plain_store_at_22(path: Path, monkeypatch, fill: bool) -> dict:
    """Write a store at schema 22 as an older version did: free-text columns plain; return them."""
    with monkeypatch.context() as patched:
        patched.setattr(db, "MIGRATIONS", schema.MIGRATIONS[:22])
        patched.setattr(crypto, "seal", lambda conn, plain, column: plain)
        patched.setattr(crypto, "open_value", lambda conn, stored, column: stored)
        with db.connect(path) as conn:
            if fill:
                _fill(conn)
            return {column: sorted(_column_values(conn, column)) for column in crypto.SEALED}


_TRIGGERS = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"


def test_moving_to_schema_23_seals_every_existing_row(tmp_path, monkeypatch):
    """A plain store's rows are sealed in the migration's transaction; the schema is a new one's."""
    path = tmp_path / "old.sqlite3"
    plain = _plain_store_at_22(path, monkeypatch, fill=True)
    assert all(plain.values())
    raw = sqlite3.connect(path)
    triggers_before = dict(raw.execute(_TRIGGERS).fetchall())
    raw.close()
    assert b"CANARY-SEAL-MESSAGE" in _store_bytes(path)
    with db.connect(path) as conn:
        assert db.schema_version(conn) == len(schema.MIGRATIONS) == 23
        for column in crypto.SEALED:
            stored = _column_values(conn, column)
            opened = sorted(crypto.open_value(conn, value, column) for value in stored)
            assert opened == plain[column], column
        with db.connect(tmp_path / "fresh.sqlite3") as new:
            expected = new.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name")
            expected = [tuple(row) for row in expected]
        found = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name")
        assert [tuple(row) for row in found] == expected
        # The sealing dropped the never-changed triggers and made them again as they were; the
        # two client_notes triggers are made by migration 23's rebuild, so they are compared too;
        # the key check's table and its trigger are new in that migration.
        triggers_after = dict(conn.execute(_TRIGGERS).fetchall())
        assert "store_key_check_never_changed" in triggers_after
        del triggers_after["store_key_check_never_changed"]
        assert triggers_after == triggers_before
        assert db.checkpoint(conn)
    assert b"CANARY" not in _store_bytes(path)


def test_the_migration_seals_every_sealed_column():
    """Each column of crypto.SEALED has its read and its update in the sealing step."""
    source = (ROOT / "src" / "store" / "sealing.py").read_text(encoding="utf-8")
    for column in crypto.SEALED:
        assert f"UPDATE {column.table} SET {column.name} = ? WHERE id = ?" in source, column


def test_a_failed_sealing_rolls_the_whole_migration_back(tmp_path, monkeypatch):
    """An error while sealing leaves the store at schema 22 with its rows as they were."""
    path = tmp_path / "old.sqlite3"
    _plain_store_at_22(path, monkeypatch, fill=False)

    def fail(conn):
        """Stand in for the sealing step and fail halfway."""
        raise db.StoreError("sealing failed")

    monkeypatch.setattr(sealing, "seal_plain_rows", fail)
    with pytest.raises(db.StoreError), db.connect(path):
        pass
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 22
    conn.close()


# --- The review threads -----------------------------------------------------------------------


def _blobs(path: Path) -> list[tuple[str, bytes]]:
    """Return every (type, blob) of a threads file's checkpoints and writes."""
    conn = sqlite3.connect(path)
    found = conn.execute("SELECT type, checkpoint FROM checkpoints").fetchall()
    found += conn.execute("SELECT type, value FROM writes").fetchall()
    conn.close()
    return found


def test_a_run_s_state_is_sealed_in_the_threads_file():
    """A saved state reads back plain through the saver and is ciphertext in the file."""
    config_ = {"configurable": {"thread_id": "review-t", "checkpoint_ns": ""}}
    with review_threads.open_saver(config.STORE_PATH) as saver:
        checkpoint = {
            "v": 1,
            "id": "1f0a0000-0000-6000-8000-000000000001",
            "ts": "2026-12-17T00:00:00+00:00",
            "channel_values": {"draft": "CANARY-THREAD-DRAFT slept badly"},
            "channel_versions": {"draft": 1},
            "versions_seen": {},
        }
        saved = saver.put(config_, checkpoint, {"coach_id": world.COACH_A}, {"draft": 1})
        saver.put_writes(saved, [("draft", "CANARY-THREAD-WRITE")], "task-1")
        loaded = saver.get_tuple(saved)
        assert loaded.checkpoint["channel_values"]["draft"] == "CANARY-THREAD-DRAFT slept badly"
    path = review_threads.threads_path(config.STORE_PATH)
    blobs = _blobs(path)
    assert blobs and all(kind.endswith("+" + review_threads.CIPHER_NAME) for kind, _ in blobs)
    assert b"CANARY-THREAD" not in _store_bytes(path)


def _put_plain_checkpoint(path: Path, thread_id: str, draft: str, checkpoint_id: str) -> dict:
    """Write one checkpoint unsealed, as an older version (or a planted write) would; its config."""
    config_ = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    old = review_threads.SqliteSaver(conn, serde=review_threads._strict_serializer())
    old.setup()
    checkpoint = {
        "v": 1,
        "id": checkpoint_id,
        "ts": "2026-12-17T00:00:00+00:00",
        "channel_values": {"draft": draft},
        "channel_versions": {"draft": 1},
        "versions_seen": {},
    }
    saved = old.put(config_, checkpoint, {}, {"draft": 1})
    conn.commit()
    conn.close()
    return saved


def _file_version(path: Path) -> int:
    """Return the threads file's user_version, read on a plain connection."""
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def test_a_plain_blob_from_an_older_version_is_sealed_when_the_file_opens():
    """A checkpoint written unsealed is sealed on the next open and then reads back."""
    path = review_threads.threads_path(config.STORE_PATH)
    saved = _put_plain_checkpoint(
        path, "review-old", "CANARY-OLD-THREAD", "1f0a0000-0000-6000-8000-000000000002"
    )
    assert b"CANARY-OLD-THREAD" in _store_bytes(path)
    assert _file_version(path) == 0
    with review_threads.open_saver(config.STORE_PATH) as saver:
        loaded = saver.get_tuple(saved)
        assert loaded.checkpoint["channel_values"]["draft"] == "CANARY-OLD-THREAD"
    assert all("+" in kind for kind, _ in _blobs(path))
    assert b"CANARY-OLD-THREAD" not in _store_bytes(path)
    assert _file_version(path) == 1


def test_a_plain_blob_written_after_the_first_sealing_is_refused_not_sealed():
    """Once the file is marked sealed, a planted plain checkpoint stays plain and never loads."""
    path = review_threads.threads_path(config.STORE_PATH)
    with review_threads.open_saver(config.STORE_PATH):
        pass
    assert _file_version(path) == 1
    planted = _put_plain_checkpoint(
        path, "review-planted", "CANARY-PLANTED", "1f0a0000-0000-6000-8000-000000000003"
    )
    with (
        pytest.raises(review_threads.StoreUnavailable),
        review_threads.open_saver(config.STORE_PATH) as saver,
    ):
        saver.get_tuple(planted)
    assert ("msgpack", True) in {(kind, b"CANARY-PLANTED" in blob) for kind, blob in _blobs(path)}


def test_a_plain_blob_is_never_loaded():
    """The serializer refuses a blob with no cipher name: the fixed StoreError."""
    cipher = crypto.StoreCipher(base64.urlsafe_b64decode(TEST_STORE_KEY))
    serde = review_threads._serializer(cipher)
    plain = review_threads._strict_serializer().dumps_typed({"draft": "planted"})
    with pytest.raises(db.StoreError) as caught:
        serde.loads_typed(plain)
    assert str(caught.value) == "A review run's saved state was not sealed with the store's key."
    kind, blob = serde.dumps_typed({"draft": "kept"})
    assert serde.loads_typed((kind, blob)) == {"draft": "kept"}
    with pytest.raises(db.StoreError):
        serde.loads_typed((kind.replace(review_threads.CIPHER_NAME, "other"), blob))


def test_the_compiled_review_graph_still_refuses_a_plain_blob_under_strict_msgpack(
    monkeypatch, tmp_path
):
    """With LangGraph's strict msgpack on, the clone compile() makes still refuses a plain blob."""
    monkeypatch.setattr(lg_serde, "STRICT_MSGPACK_ENABLED", True)
    plain = review_threads._strict_serializer().dumps_typed({"draft": "planted"})
    with review_threads.open_saver(tmp_path / "s.sqlite3") as saver:
        graph = review._builder().compile(checkpointer=saver)
        assert graph.checkpointer is not saver  # the clone LangGraph derived
        with pytest.raises(db.StoreError):
            graph.checkpointer.serde.loads_typed(plain)
        kind, blob = graph.checkpointer.serde.dumps_typed({"draft": "kept"})
        assert review_threads.CIPHER_NAME in kind
        assert saver.serde.loads_typed((kind, blob)) == {"draft": "kept"}


def test_the_threads_file_stays_closed_without_the_key(monkeypatch):
    """No key: the saver is the store's one fixed StoreUnavailable, and no file is made."""
    monkeypatch.delenv(config.STORE_KEY_ENV_NAME)
    with (
        pytest.raises(review_threads.StoreUnavailable),
        review_threads.open_saver(config.STORE_PATH),
    ):
        pass
    assert not review_threads.threads_path(config.STORE_PATH).exists()
