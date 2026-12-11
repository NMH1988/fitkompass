"""Model replies recorded once on the demo's made-up data, and replayed with no key (T11.56).

The public demo holds no model key. Each model and embeddings client the pages use is swapped for
a replaying one (`views/resources.py`): a call whose input matches a recorded call returns the
recorded reply, and any other call raises `ReplayMissingError`, so the page says a key is needed.
Everything around the call runs as usual (the guards, the consents' checks, the output checks, the
person's approval, the store). The replies are recorded by running the app in demo mode with
`DEMO_RECORD` on the owner's machine (`scripts/record_demo_replays.py` presses each AI action),
where each client is wrapped in a recording one.

A call is found by a fingerprint: SHA-256 over the client's role, the kind of call (a structured
reply and its schema, a streamed reply and its tools, an embedding), and the messages with dates,
times and IDs masked, as the seed's records move with the day the demo starts. The file keeps the
fingerprints and the replies only, never a prompt or a message.
"""

import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, convert_to_messages
from pydantic import BaseModel

from src import llm

# The file's format, checked when it is read, so an older file is never half understood.
FORMAT = 1


class ReplayMissingError(llm.LLMError):
    """No recorded reply matches this call: the public demo cannot answer it without a key."""

    user_message = (
        "This demo replays recorded AI answers for its own made-up data only. Add your own "
        "OpenRouter key to run the AI live on anything else."
    )
    code = "llm.replay_missing"


_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december"
    "|januar|februar|märz|maerz|juni|juli|oktober|dezember"
    "|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|mär|okt|dez"
)
_WEEKDAYS = (
    "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    "|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag"
    "|mon|tue|wed|thu|fri|sat|sun|mo|di|mi|do|fr|sa|so"
)
# Order matters: whole timestamps before dates, dates before plain times and day numbers.
_MASKS = (
    (
        re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"),
        "<ts>",
    ),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "<date>"),
    (re.compile(r"\b\d{1,2}\.\d{1,2}\.(?:\d{2,4})?"), "<date>"),
    (re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"), "<date>"),
    (re.compile(rf"\b\d{{1,2}}\.?\s+(?:{_MONTHS})\b\.?(?:\s+\d{{4}})?", re.IGNORECASE), "<date>"),
    (re.compile(rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}\b(?:,?\s+\d{{4}})?", re.IGNORECASE), "<date>"),
    (re.compile(rf"\b(?:{_MONTHS})\b", re.IGNORECASE), "<month>"),
    (re.compile(rf"\b(?:{_WEEKDAYS})\b\.?", re.IGNORECASE), "<day>"),
    (re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"), "<time>"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "<id>"),
    (re.compile(r"\b[0-9a-f]{12,}\b"), "<id>"),
    (re.compile(r"\b20\d{2}\b"), "<year>"),
)


def mask(text: str) -> str:
    """Return the text with dates, times, weekdays, months, years and long hex IDs masked."""
    for pattern, replacement in _MASKS:
        text = pattern.sub(replacement, text)
    return text


def _content_text(content: Any) -> str:
    """Return a message's content as one string: the text, or its blocks as sorted JSON."""
    if isinstance(content, str):
        return content
    return json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)


def _message_view(message: BaseMessage) -> dict[str, Any]:
    """Return the parts of a message the fingerprint reads: its type, text and tool calls."""
    view: dict[str, Any] = {"type": message.type, "text": mask(_content_text(message.content))}
    calls = getattr(message, "tool_calls", None)
    if calls:
        # A call's ID is the model's own and differs between runs; its name and arguments do not.
        view["tool_calls"] = [
            {"name": call.get("name"), "args": mask(json.dumps(call.get("args"), sort_keys=True))}
            for call in calls
        ]
    name = getattr(message, "name", None)
    if isinstance(name, str):
        view["name"] = name
    return view


def fingerprint(role: str, kind: str, messages: Any, extra: Sequence[str] = ()) -> str:
    """Return the fingerprint of a call: its client's role, kind, extras and masked messages."""
    views = [_message_view(message) for message in convert_to_messages(messages)]
    payload = {"role": role, "kind": kind, "extra": list(extra), "messages": views}
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embedding_fingerprint(text: str) -> str:
    """Return the fingerprint of one embedded text (a search query), masked like a message."""
    payload = {"kind": "embedding", "text": mask(text)}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


class ReplayBook:
    """The recorded replies by fingerprint; while recording, written to its file after each one."""

    def __init__(self, entries: Mapping[str, dict] | None = None, path: Path | None = None):
        """Hold the entries; with a path, every put() writes the whole book to that file."""
        self._entries: dict[str, dict] = dict(entries or {})
        self._path = path
        self._lock = threading.Lock()

    @classmethod
    def load(cls, path: Path, *, writable: bool = False) -> ReplayBook:
        """Read a book from its file (an empty one when the file is missing)."""
        entries: dict[str, dict] = {}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("format") != FORMAT:
                raise ValueError("replay file of another format")
            found = data.get("replies")
            if not isinstance(found, dict):
                raise ValueError("replay file without replies")
            entries = found
        return cls(entries, path if writable else None)

    def __len__(self) -> int:
        """Return how many replies the book holds."""
        return len(self._entries)

    def keys(self) -> list[str]:
        """Return the fingerprints, sorted."""
        return sorted(self._entries)

    def get(self, key: str) -> dict | None:
        """Return the reply recorded for a fingerprint, or None."""
        return self._entries.get(key)

    def put(self, key: str, entry: dict) -> None:
        """Keep a reply under its fingerprint and, when recording, write the book to its file."""
        with self._lock:
            self._entries[key] = entry
            if self._path is not None:
                _write(self._path, {"format": FORMAT, "replies": self._entries})


def _write(path: Path, data: dict) -> None:
    """Write the book as sorted JSON through a temporary file, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, sort_keys=True, indent=1, ensure_ascii=False) + "\n"
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".replays-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _tool_names(tools: Sequence[Any]) -> list[str]:
    """Return the names of the tools a client is bound to, whatever form they were given in."""
    names = []
    for tool in tools:
        name = getattr(tool, "name", None)
        if name is None and isinstance(tool, Mapping):
            name = tool.get("name") or (tool.get("function") or {}).get("name")
        names.append(str(name))
    return sorted(names)


def _bound_extra(tools: Sequence[Any], tool_choice: Any) -> list[str]:
    """Return the fingerprint's extras for a streamed reply: its tools and the tool choice."""
    return [*_tool_names(tools), f"choice={tool_choice}"]


def _replayed_chunk(entry: dict) -> AIMessageChunk:
    """Rebuild a recorded streamed reply as one chunk: its text and its tool calls."""
    calls = [
        {
            "name": call["name"],
            "args": json.dumps(call["args"]),
            "id": call["id"],
            "index": index,
            "type": "tool_call_chunk",
        }
        for index, call in enumerate(entry.get("tool_calls") or [])
    ]
    return AIMessageChunk(
        content=entry.get("text") or "",
        tool_call_chunks=calls,
        response_metadata={"finish_reason": "stop"},
    )


def _recorded_message(reply: AIMessageChunk | AIMessage) -> dict:
    """Return what a streamed reply's recording keeps: its text and its tool calls."""
    return {
        "kind": "message",
        "text": reply.text,
        "tool_calls": [
            {"name": call["name"], "args": call["args"], "id": call["id"]}
            for call in reply.tool_calls
        ],
    }


class _ReplayStructured:
    """A structured-output runnable that returns the recorded parsed reply for its input."""

    def __init__(self, book: ReplayBook, role: str, schema: type[BaseModel], include_raw: bool):
        """Keep the book, the client's role, the schema and whether the raw reply is wanted."""
        self._book, self._role, self._schema, self._include_raw = book, role, schema, include_raw

    def invoke(self, messages: Any) -> Any:
        """Return the recorded reply as the real runnable would, or raise ReplayMissingError."""
        key = fingerprint(self._role, "structured", messages, [self._schema.__name__])
        entry = self._book.get(key)
        if entry is None or entry.get("kind") != "structured":
            raise ReplayMissingError(diagnostic="no recorded structured reply")
        parsed = self._schema.model_validate(entry["parsed"])
        if not self._include_raw:
            return parsed
        return {"raw": AIMessage(content=""), "parsed": parsed, "parsing_error": None}


class _ReplayBound:
    """A client bound to tools that streams the recorded reply for its input."""

    def __init__(self, book: ReplayBook, role: str, extra: list[str]):
        """Keep the book, the client's role and the bound tools for the fingerprint."""
        self._book, self._role, self._extra = book, role, extra

    def stream(self, messages: Any) -> Iterator[AIMessageChunk]:
        """Yield the recorded reply as one chunk, or raise ReplayMissingError."""
        entry = self._book.get(fingerprint(self._role, "stream", messages, self._extra))
        if entry is None or entry.get("kind") != "message":
            raise ReplayMissingError(diagnostic="no recorded streamed reply")
        yield _replayed_chunk(entry)

    def invoke(self, messages: Any) -> AIMessageChunk:
        """Return the recorded reply whole, as stream() would give it."""
        return next(iter(self.stream(messages)))


class ReplayChatModel:
    """Stands in for a chat client in the public demo: every reply comes from the book."""

    def __init__(self, book: ReplayBook, role: str):
        """Keep the book and the role of the client it stands in for (its part of the key)."""
        self._book = book
        self.role = role

    @property
    def model_name(self) -> str:
        """Name the stand-in for usage.model_name(); a replayed call reports no tokens to price."""
        return f"replay:{self.role}"

    def with_structured_output(
        self, schema: type[BaseModel], *, method: str = "json_schema", include_raw: bool = False
    ) -> _ReplayStructured:
        """Return a runnable that replays the recorded structured reply of this schema."""
        return _ReplayStructured(self._book, self.role, schema, include_raw)

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: Any = None) -> _ReplayBound:
        """Return a runnable that replays the recorded streamed reply with these tools."""
        return _ReplayBound(self._book, self.role, _bound_extra(tools, tool_choice))

    def stream(self, messages: Any) -> Iterator[AIMessageChunk]:
        """Replay a streamed reply with no tools bound."""
        return self.bind_tools([]).stream(messages)

    def invoke(self, messages: Any) -> AIMessageChunk:
        """Replay a plain reply with no tools bound."""
        return self.bind_tools([]).invoke(messages)


class _RecordingStructured:
    """Wraps a real structured-output runnable and records each parsed reply it returns."""

    def __init__(self, inner: Any, book: ReplayBook, role: str, schema: type[BaseModel], raw: bool):
        """Keep the real runnable (built with the raw reply), the book, role and schema."""
        self._inner, self._book, self._role = inner, book, role
        self._schema, self._include_raw = schema, raw

    def invoke(self, messages: Any) -> Any:
        """Call the real model, record its parsed reply, and return it as the caller asked."""
        reply = self._inner.invoke(messages)
        parsed = reply.get("parsed") if isinstance(reply, Mapping) else None
        if isinstance(parsed, self._schema) and reply.get("parsing_error") is None:
            key = fingerprint(self._role, "structured", messages, [self._schema.__name__])
            self._book.put(key, {"kind": "structured", "parsed": parsed.model_dump(mode="json")})
        return reply if self._include_raw else parsed


class _RecordingBound:
    """Wraps a real client bound to tools and records each whole streamed reply."""

    def __init__(self, inner: Any, book: ReplayBook, role: str, extra: list[str]):
        """Keep the real bound client, the book, the role and the tools for the fingerprint."""
        self._inner, self._book, self._role, self._extra = inner, book, role, extra

    def stream(self, messages: Any) -> Iterator[AIMessageChunk]:
        """Stream the real reply on and record it once it is whole and was not cut off."""
        reply: AIMessageChunk | None = None
        for chunk in self._inner.stream(messages):
            reply = chunk if reply is None else reply + chunk
            yield chunk
        if reply is not None and reply.response_metadata.get("finish_reason") != "length":
            key = fingerprint(self._role, "stream", messages, self._extra)
            self._book.put(key, _recorded_message(reply))


class RecordingChatModel:
    """Wraps a real chat client while recording: each reply goes into the book as it comes."""

    def __init__(self, inner: Any, book: ReplayBook, role: str):
        """Keep the real client (built and checked by src/llm.py), the book and the role."""
        self._inner = inner
        self._book = book
        self.role = role

    @property
    def model_name(self) -> str:
        """Name the real client's model, as usage.model_name() reads it to price a call."""
        return getattr(self._inner, "model_name", "unknown")

    def with_structured_output(
        self, schema: type[BaseModel], *, method: str = "json_schema", include_raw: bool = False
    ) -> _RecordingStructured:
        """Return the real structured runnable, wrapped so its parsed replies are recorded."""
        inner = self._inner.with_structured_output(schema, method=method, include_raw=True)
        return _RecordingStructured(inner, self._book, self.role, schema, include_raw)

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: Any = None) -> _RecordingBound:
        """Return the real bound client, wrapped so its streamed replies are recorded."""
        inner = self._inner.bind_tools(tools, tool_choice=tool_choice)
        return _RecordingBound(inner, self._book, self.role, _bound_extra(tools, tool_choice))

    def stream(self, messages: Any) -> Iterator[AIMessageChunk]:
        """Stream a reply with no tools bound, recorded like a bound one."""
        extra = _bound_extra([], None)
        return _RecordingBound(self._inner, self._book, self.role, extra).stream(messages)


class ReplayEmbeddings(Embeddings):
    """Stands in for the embeddings client in the public demo: vectors come from the book."""

    def __init__(self, book: ReplayBook):
        """Keep the book."""
        self._book = book

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Return each text's recorded vector, or raise ReplayMissingError."""
        vectors = []
        for text in texts:
            entry = self._book.get(embedding_fingerprint(text))
            if entry is None or entry.get("kind") != "embedding":
                raise ReplayMissingError(diagnostic="no recorded embedding")
            vectors.append([float(value) for value in entry["vector"]])
        return vectors

    def embed_query(self, text: str) -> list[float]:
        """Return a query's recorded vector."""
        return self.embed_documents([text])[0]


class RecordingEmbeddings(Embeddings):
    """Wraps the real embeddings client while recording: each query's vector goes into the book."""

    def __init__(self, inner: Embeddings, book: ReplayBook):
        """Keep the real client (built by src/llm.py) and the book."""
        self._inner = inner
        self._book = book

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed with the real client and record each text's vector."""
        vectors = self._inner.embed_documents(texts)
        for text, vector in zip(texts, vectors, strict=True):
            self._book.put(embedding_fingerprint(text), {"kind": "embedding", "vector": vector})
        return vectors

    def embed_query(self, text: str) -> list[float]:
        """Embed one query with the real client and record its vector."""
        return self.embed_documents([text])[0]
