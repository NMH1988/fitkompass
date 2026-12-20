"""Sealing the store's free-text columns with AES-256-GCM (T11.77, D39).

The values people write in their own words, which may hold health details, are sealed in code
before they reach the file: a message, a coach's note about a client, a question or answer under a
review, a food request's name and note, a recipe comment, a coach's saved preference, and a
weekly review's draft and final text. A copy of the file, of its write-ahead log or of a backup
then shows them only as ciphertext. The numbers, IDs, dates, food names from the USDA table,
display names, recipes and a review's metrics stay readable in the file; the host's encrypted disk
covers them (docs/DEPLOYMENT.md). No SQL reads inside a sealed column, so sealing changes no
query.

A sealed value is text: the URL-safe base64 of a version byte, a random 12-byte nonce and the
ciphertext with its tag. The column's name ("table.column") is the associated data, so a value
copied into another column does not open. A value that does not open, a plain one included, is
the same StoreError with a fixed message, never the value or the reason.

The cipher lives on the store's connection (`db.connect()` sets it), so a function that reads or
writes a sealed column needs no key of its own.
"""

import base64
import binascii
import json
import os
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.store.errors import StoreError

# Version 1: AES-256-GCM, a 12-byte nonce, the column's name as associated data. A later key or
# cipher gets a version of its own, so a store can hold both while it is re-sealed.
VERSION = b"\x01"
_NONCE_BYTES = 12
_TAG_BYTES = 16
_KEY_BYTES = 32

_CANNOT_OPEN = "A stored value could not be read with the store's key."
_NO_CIPHER = "The store was opened without its key."
_BAD_KEY = "The store's key is not 32 bytes."


@dataclass(frozen=True)
class Column:
    """A sealed column: its table and name, which are also the value's associated data."""

    table: str
    name: str

    def associated_data(self) -> bytes:
        """Return the bytes that bind a sealed value to this column."""
        return b".".join((self.table.encode("ascii"), self.name.encode("ascii")))


MESSAGE_TEXT = Column("messages", "text")
NOTE_TEXT = Column("client_notes", "text")
QUESTION_TEXT = Column("review_questions", "text")
FOOD_REQUEST_NAME = Column("food_requests", "name")
FOOD_REQUEST_NOTE = Column("food_requests", "note")
COMMENT_TEXT = Column("recipe_comments", "text")
PREFERENCE_TEXT = Column("preferences", "text")
REVIEW_DRAFT = Column("ai_reviews", "draft")
REVIEW_FINAL = Column("ai_reviews", "final")

# The store's one check value (not personal data): a known text sealed under the key when the
# store starts sealing, opened on every connection, so a wrong key is refused before it seals a
# value that the right key could never open (db.migrate()).
KEY_CHECK = Column("store_key_check", "value")
KEY_CHECK_TEXT = "fitkompass store key check"

# Every sealed column; the migration that seals an older store's rows reads this list.
SEALED = (
    MESSAGE_TEXT,
    NOTE_TEXT,
    QUESTION_TEXT,
    FOOD_REQUEST_NAME,
    FOOD_REQUEST_NOTE,
    COMMENT_TEXT,
    PREFERENCE_TEXT,
    REVIEW_DRAFT,
    REVIEW_FINAL,
)
# The columns whose CHECK wants valid JSON: their sealed value is stored as a JSON string.
JSON_COLUMNS = frozenset({REVIEW_DRAFT, REVIEW_FINAL})


class StoreCipher:
    """Seals and opens the store's values with one AES-256-GCM key."""

    __slots__ = ("_aead",)

    def __init__(self, key: bytes) -> None:
        """Keep an AES-GCM instance for the key, which must be 32 bytes."""
        if not isinstance(key, bytes) or len(key) != _KEY_BYTES:
            raise StoreError(_BAD_KEY)
        self._aead = AESGCM(key)

    def __repr__(self) -> str:
        """Return a fixed text, so a log or a traceback never shows anything of the key."""
        return "StoreCipher()"

    def seal_bytes(self, plain: bytes, associated: bytes) -> bytes:
        """Return a random nonce followed by the ciphertext and tag of `plain`."""
        nonce = os.urandom(_NONCE_BYTES)
        return nonce + self._aead.encrypt(nonce, plain, associated)

    def open_bytes(self, sealed: bytes, associated: bytes) -> bytes:
        """Return the plain bytes of a nonce and ciphertext; StoreError if they do not open."""
        plain = None
        try:
            plain = self._aead.decrypt(sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], associated)
        except InvalidTag, ValueError:
            pass
        if plain is None:  # raised outside the `except`, so the error has no __context__
            raise StoreError(_CANNOT_OPEN)
        return plain

    def seal(self, plain: str, column: Column) -> str:
        """Return the sealed text of a value for a column."""
        data = self.seal_bytes(plain.encode("utf-8"), column.associated_data())
        return base64.urlsafe_b64encode(VERSION + data).decode("ascii")

    def open(self, sealed: object, column: Column) -> str:
        """Return the plain text of a sealed value; StoreError if it is not one for this column."""
        data = None
        if isinstance(sealed, str) and sealed.isascii():
            try:
                data = base64.b64decode(sealed.encode("ascii"), altchars=b"-_", validate=True)
            except binascii.Error, ValueError:
                pass
        if data is None or len(data) < 1 + _NONCE_BYTES + _TAG_BYTES or data[:1] != VERSION:
            raise StoreError(_CANNOT_OPEN)
        plain = self.open_bytes(data[1:], column.associated_data())
        try:
            return plain.decode("utf-8")
        except UnicodeDecodeError:
            pass
        raise StoreError(_CANNOT_OPEN)


def new_key() -> bytes:
    """Return 32 random bytes, a key for a store that lives only as long as this process."""
    return AESGCM.generate_key(bit_length=_KEY_BYTES * 8)


def cipher_of(conn: sqlite3.Connection) -> StoreCipher:
    """Return the cipher `db.connect()` set on the connection; StoreError if it has none."""
    try:
        cipher = conn.cipher  # set by db.connect() on its StoreConnection
    except AttributeError:  # a plain sqlite3 connection
        cipher = None
    if not isinstance(cipher, StoreCipher):
        raise StoreError(_NO_CIPHER)
    return cipher


def seal(conn: sqlite3.Connection, plain: str | None, column: Column) -> str | None:
    """Return the value sealed for the column (None stays None), JSON-quoted for a JSON column."""
    if plain is None:
        return None
    sealed = cipher_of(conn).seal(plain, column)
    return json.dumps(sealed) if column in JSON_COLUMNS else sealed


def open_value(conn: sqlite3.Connection, stored: object, column: Column) -> str | None:
    """Return the plain value of a stored one (None stays None); StoreError if it does not open."""
    if stored is None:
        return None
    if column in JSON_COLUMNS:
        try:
            stored = json.loads(stored)
        except TypeError, ValueError:
            raise StoreError(_CANNOT_OPEN) from None
    return cipher_of(conn).open(stored, column)


def opened(conn: sqlite3.Connection, row: Mapping, *columns: Column) -> dict:
    """Return the row as a dict with each named column's value opened (by the column's name)."""
    result = dict(row)
    for column in columns:
        if column.name in result:
            result[column.name] = open_value(conn, result[column.name], column)
    return result
