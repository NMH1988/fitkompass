"""The weekly review workflow's threads: a SqliteSaver file next to the store (T9.16, D12).

One thread per review run. A run that waits for the coach's decision keeps its state here, so the
review survives a restart; the state holds the client's week as aggregates, the evidence chunks and
the draft (never a name), and from T11.14 the IDs of the client's messages the draft step sent and
the count left out: a message's text only as the draft words or quotes it in a "client reported"
statement. The start writes only the state it stops with, so an earlier attempt's draft is never
kept (`review.start_review()`). Every checkpoint carries the coach's and the client's
IDs as metadata, so deleting a user's data deletes every thread about them or by them, the one of a
run that failed and whose own delete failed too included (AC-34). A run's thread is deleted as soon
as the run ends (no review, a refusal, or the coach's decision), so only pending reviews keep one.

The file is prepared like the store's (owner-only on POSIX), opened per unit of work with
`secure_delete` on, and checkpointed out of its write-ahead log after a delete, so deleted state is
overwritten in the file and not left in the `-wal` file (docs/SECURITY.md).

Every state and pending write is sealed with the store's key (T11.77) (AES-256-GCM, through
LangGraph's EncryptedSerializer), so a copy of the file shows a run's state only as ciphertext; the
plain ones an older version wrote are sealed once, the first time a version that seals opens the
file, which then records that in the file's `user_version`; a plain one found after that is
refused. The mark lives in the file, and a sealed blob is not bound to its run, so whoever can
write the file can still reset the mark, swap a run's blobs for another's or delete them: sealing
hides a run's state, it does not make the file tamper-proof. The metadata stays readable: the
coach's and the client's keyed IDs, the `turn_id` and the prompt's version, which the delete above
filters by (no text, no value).
"""

import logging
import sqlite3
import uuid
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from langgraph.checkpoint.serde.encrypted import EncryptedSerializer
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from src import config
from src.account import StoreUnavailable
from src.store import crypto, db

logger = logging.getLogger(__name__)

# The metadata keys every checkpoint of a run carries (the run's config, src/agent/review.py).
COACH_KEY = "coach_id"
CLIENT_KEY = "client_id"
_SECURE_DELETE_ON = "PRAGMA secure_delete = ON"
_CHECKPOINT_WAL = "PRAGMA wal_checkpoint(TRUNCATE)"
# The cipher's name, which EncryptedSerializer writes after a "+" in each blob's type (T11.77).
CIPHER_NAME = "store-aesgcm-v1"
# The associated data of every sealed blob, so a value sealed for the store's columns does not open
# here and one of these does not open there.
_THREADS_DATA = b"review_threads"
# The blobs an older version wrote unsealed: their type has no cipher name (LangGraph's own types,
# such as "msgpack", "json" or "null", hold no "+").
_PLAIN_CHECKPOINTS = """
SELECT rowid, type, checkpoint FROM checkpoints WHERE type IS NOT NULL AND instr(type, '+') = 0
"""
_SEAL_CHECKPOINT = "UPDATE checkpoints SET type = ?, checkpoint = ? WHERE rowid = ?"
_PLAIN_WRITES = (
    "SELECT rowid, type, value FROM writes WHERE type IS NOT NULL AND instr(type, '+') = 0"
)
_SEAL_WRITE = "UPDATE writes SET type = ?, value = ? WHERE rowid = ?"
_PLAIN_BLOB = "A review run's saved state was not sealed with the store's key."
# The file's user_version once its plain blobs were sealed: from then on a plain blob is refused,
# never sealed, so the sealing runs once per file, not on every open.
_SEALED_VERSION = 1
_READ_VERSION = "PRAGMA user_version"
_MARK_SEALED = "PRAGMA user_version = 1"
_BEGIN_WRITE = "BEGIN IMMEDIATE"


def threads_path(store_path: Path) -> Path:
    """Return the checkpointer file that belongs to the store file."""
    return store_path.with_name(config.REVIEW_THREADS_FILE_NAME)


def new_thread_id() -> str:
    """Return a new, random thread ID for one review run."""
    return f"review-{uuid.uuid4().hex}"


def _strict_serializer() -> JsonPlusSerializer:
    """Return the checkpoint serializer that builds only LangGraph's safe list of types."""
    # The default one rebuilds any Python class named in the file, so whoever could write the file
    # could run code on the coach's next decision; a run's state is plain values, and Interrupt and
    # Command are on the safe list.
    return JsonPlusSerializer(allowed_msgpack_modules=None)


class _ThreadCipher:
    """LangGraph's cipher protocol over the store's key: seals and opens a run's blobs."""

    def __init__(self, cipher: crypto.StoreCipher) -> None:
        """Keep the store's cipher."""
        self._cipher = cipher

    def encrypt(self, plaintext: bytes) -> tuple[str, bytes]:
        """Return the cipher's name and the sealed blob."""
        return CIPHER_NAME, self._cipher.seal_bytes(plaintext, _THREADS_DATA)

    def decrypt(self, ciphername: str, ciphertext: bytes) -> bytes:
        """Return the plain blob; StoreError for another cipher or a blob that does not open."""
        if ciphername != CIPHER_NAME:
            raise db.StoreError(_PLAIN_BLOB)
        return self._cipher.open_bytes(ciphertext, _THREADS_DATA)


class _SealedSerializer(EncryptedSerializer):
    """LangGraph's encrypted serializer that also refuses a blob that is not sealed."""

    def loads_typed(self, data: tuple[str, bytes]) -> object:
        """Return the value of a sealed blob; StoreError for a plain one (never loaded)."""
        # LangGraph's own loads a plain blob as it is; only a blob sealed with the key is read. A
        # writer of the file can still reset its mark, so a plain blob is sealed at the next open,
        # or move a sealed blob between runs, as the module's docstring says.
        if "+" not in data[0]:
            raise db.StoreError(_PLAIN_BLOB)
        return super().loads_typed(data)


class _SealedSaver(SqliteSaver):
    """A SqliteSaver whose clones keep the serializer that refuses a plain blob."""

    def with_allowlist(self, extra_allowlist: Collection[tuple[str, ...]]) -> SqliteSaver:
        """Return LangGraph's clone with a wider allowlist, its serializer still refusing."""
        # With strict msgpack on, compiling a graph asks for this clone, and LangGraph builds it
        # a plain EncryptedSerializer, which would load a planted plain blob: wrap it again.
        clone = super().with_allowlist(extra_allowlist)
        serde = clone.serde
        if isinstance(serde, _SealedSerializer):
            return clone
        if not isinstance(serde, EncryptedSerializer):
            return self
        clone.serde = _SealedSerializer(serde.cipher, serde=serde.serde)
        return clone


def _serializer(cipher: crypto.StoreCipher) -> _SealedSerializer:
    """Return the run's serializer: sealed with the store's key over the strict one."""
    return _SealedSerializer(_ThreadCipher(cipher), serde=_strict_serializer())


def _file_version(conn: sqlite3.Connection) -> int:
    """Return the threads file's user_version: _SEALED_VERSION once its plain blobs were sealed."""
    return conn.execute(_READ_VERSION).fetchone()[0]


def _seal_plain_blobs(conn: sqlite3.Connection, cipher: crypto.StoreCipher) -> None:
    """Seal, once per file, the blobs an older version wrote unsealed; move them out of the log."""
    if _file_version(conn) >= _SEALED_VERSION:
        return
    sealer = _ThreadCipher(cipher)
    sealed_any = False
    with conn:  # one transaction: committed at the end, rolled back on any error
        conn.execute(_BEGIN_WRITE)  # takes the write lock, so two sessions never both seal
        if _file_version(conn) >= _SEALED_VERSION:
            return
        for table_read, update in (
            (_PLAIN_CHECKPOINTS, _SEAL_CHECKPOINT),
            (_PLAIN_WRITES, _SEAL_WRITE),
        ):
            for row_id, kind, blob in conn.execute(table_read).fetchall():
                name, sealed = sealer.encrypt(blob)
                conn.execute(update, (f"{kind}+{name}", sealed, row_id))
                sealed_any = True
        conn.execute(_MARK_SEALED)  # in the same transaction as the blobs it vouches for
    if sealed_any:  # the plain copies leave the write-ahead log, as after a delete
        conn.execute(_CHECKPOINT_WAL)


@contextmanager
def open_saver(store_path: Path) -> Iterator[SqliteSaver]:
    """Open the checkpointer file next to the store, set up, and close it after the block."""
    # A file that cannot be prepared, opened or written (another session holding its lock past the
    # busy timeout, say) gives the store's one fixed error, with the class name logged only, as
    # account.open_store() does: an error's text may name the path (T9.16).
    # The file has no key check of its own: every caller opens the store first, whose connection
    # refuses a wrong key (db._check_key()), so no blob is sealed here under a key it refused.
    try:
        target = threads_path(store_path)
        cipher = db.cipher_for(store_path)  # the store's key: without it the file stays closed
        db.prepare_file(target, own_folder=store_path == config.STORE_PATH)
        # SqliteSaver serialises its own use of the connection with a lock; Streamlit may run the
        # graph's nodes on another thread than the one that opened it.
        conn = sqlite3.connect(
            target, check_same_thread=False, timeout=config.STORE_BUSY_TIMEOUT_SECONDS
        )
        try:
            conn.execute(_SECURE_DELETE_ON)
            saver = _SealedSaver(conn, serde=_serializer(cipher))
            saver.setup()
            _seal_plain_blobs(conn, cipher)
            yield saver
        finally:
            conn.close()
    except (db.StoreError, sqlite3.Error) as exc:
        logger.warning("store_unavailable", extra={"code": type(exc).__name__})
        raise StoreUnavailable from None


def _threads_of(saver: SqliteSaver, user_id: str) -> set[str]:
    """Return the threads whose checkpoints name the user as the coach or the client."""
    found: set[str] = set()
    for key in (COACH_KEY, CLIENT_KEY):
        for checkpoint in saver.list(None, filter={key: user_id}):
            found.add(checkpoint.config["configurable"]["thread_id"])
    return found


def delete_threads(saver: SqliteSaver, thread_ids: Iterable[str]) -> None:
    """Delete the threads and move the deletion out of the write-ahead log."""
    for thread_id in thread_ids:
        saver.delete_thread(thread_id)
    saver.conn.execute(_CHECKPOINT_WAL)


def delete_ids(store_path: Path, thread_ids: Iterable[str]) -> None:
    """Delete the given threads, e.g. those of the reviews discarded at a relationship's end."""
    found = list(thread_ids)
    if not found:
        return
    with open_saver(store_path) as saver:
        delete_threads(saver, found)


def delete_for_user(store_path: Path, user_id: str, thread_ids: Iterable[str] = ()) -> None:
    """Delete the given threads and every thread about or by the user (my_data's callback)."""
    with open_saver(store_path) as saver:
        delete_threads(saver, set(thread_ids) | _threads_of(saver, user_id))
