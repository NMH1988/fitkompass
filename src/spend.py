"""The app's daily spend ceiling on the owner's key (T11.68).

Every model and embedding client the app builds with the owner's key is wrapped at the one seam
where clients are made (`views/resources.py`): `MeteredChatModel` around a chat client, and the
embeddings client is built with a `SpendMeter` (`llm.build_embeddings(meter=...)`). Before each
call the meter reads the `Europe/Berlin` day's spend from the store (`src/store/spend.py`) and
refuses the call with `SpendCeilingError` once it has reached `config.DAILY_SPEND_CEILING_USD`;
after the call it adds the call's tokens and cost. So the ceiling holds whichever workflow makes
the call, and a call may take the day past the ceiling by its own cost (and, when several run at
once, by theirs). A store that cannot be read refuses the call too (`SpendUnavailableError`).

A call is priced with OpenRouter's prices (`usage.PRICES`); a model with no known price (the list
not read, or a model it lacks) at `config.SPEND_FALLBACK_PRICE_PER_TOKEN` (a dearer model's own in
`config.SPEND_FALLBACK_PRICES_PER_TOKEN`) for each input and
output token, and a call that reports no tokens as `config.SPEND_UNREPORTED_TOKENS` of them at
that price, so neither can lift the ceiling; a reply the service sent but the SDK then refused
(cut off, filtered, refused or not matching its schema) counts as such an unreported call. A call
that fails before the service answers is not charged (a known limit). The prices are the ones
already read (`usage.PRICES.peek()`); while none are, a charge starts one read in a background
thread, so a call never waits for the price list and the next calls get the real prices. The
public demo's replays and a visitor's own key are never wrapped, and the scripts build their own
clients, unmetered. Nothing here logs but a refusal's code.
"""

import logging
import math
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openai
import pydantic
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_openai.chat_models.base import OpenAIRefusalError
from pydantic import BaseModel

from src import account, config, llm, metrics, usage
from src.store import spend

logger = logging.getLogger(__name__)

_MICRO = Decimal(1_000_000)

# A reply the service sent and charged for, refused by the SDK inside the call, so its usage is
# lost with it: charged as an unreported call before the error goes on.
_ANSWERED_BUT_REFUSED = (
    openai.LengthFinishReasonError,
    openai.ContentFilterFinishReasonError,
    OpenAIRefusalError,
    pydantic.ValidationError,
)


class SpendCeilingError(llm.LLMError):
    """The day's spend on the owner's key has reached the ceiling; no call was made."""

    user_message = (
        "The app has reached today's spending limit for AI requests. Please try again tomorrow."
    )
    code = "llm.spend_ceiling"


class SpendUnavailableError(llm.LLMError):
    """The day's spend could not be read, so the call was refused (it fails closed)."""

    user_message = "The app's spending could not be checked, so no AI request was made."
    code = "llm.spend_unavailable"


def _now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def ceiling_micro_usd() -> int:
    """Return the daily ceiling from config in millionths of a US dollar."""
    return int(Decimal(config.DAILY_SPEND_CEILING_USD) * _MICRO)


def call_cost_micro_usd(
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_tokens: int,
    prices: Mapping[str, usage.ModelPrice] | None,
    cache_write_tokens: int = 0,
) -> tuple[int, int]:
    """Return a call's tokens and cost in millionths of a dollar, rounded up, never priced at 0."""
    fallback = Decimal(
        config.SPEND_FALLBACK_PRICES_PER_TOKEN.get(model, config.SPEND_FALLBACK_PRICE_PER_TOKEN)
    )
    # Either count unknown makes the whole call unknown (an embedding passes 0 output tokens).
    if input_tokens is None or output_tokens is None:
        tokens = config.SPEND_UNREPORTED_TOKENS
        return tokens, math.ceil(tokens * fallback * _MICRO)
    call = usage.CallUsage(
        step="spend",
        model=model,
        input_tokens=max(input_tokens or 0, 0),
        output_tokens=max(output_tokens or 0, 0),
        cached_tokens=max(cached_tokens, 0),
        # Priced at the model's cache-write price, as usage.call_cost() prices the cost line.
        cache_write_tokens=max(cache_write_tokens, 0),
    )
    cost = usage.call_cost(call, prices)
    if cost is None:
        cost = call.tokens * fallback
    return call.tokens, math.ceil(cost * _MICRO)


class SpendMeter:
    """Checks the day's spend before a call and adds the call's cost after it."""

    def __init__(
        self,
        store_path: Callable[[], Path],
        prices: Callable[[], Mapping[str, usage.ModelPrice] | None] | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        """Keep how to find the store's file, how to read the prices, and the clock."""
        self._store_path = store_path
        self._prices = prices
        self._clock = clock
        self._reading = threading.Lock()  # held by the one background read of the prices

    def check(self) -> None:
        """Raise SpendCeilingError if the day's spend reached the ceiling, before any call."""
        # Its refusal line has no turn_id: the meter is shared and knows no turn; a chat turn's
        # own line carries the turn_id with the refusal's code.
        day = metrics.berlin_day(self._clock())
        try:
            with account.open_store(self._store_path()) as conn:
                spent = spend.spent_on(conn, day)
        except account.StoreUnavailable:
            logger.warning("limit_refused", extra={"kind": "spend", "code": "spend_unavailable"})
            raise SpendUnavailableError(diagnostic="spend store unavailable") from None
        if spent >= ceiling_micro_usd():
            logger.warning("limit_refused", extra={"kind": "spend", "code": "spend_ceiling"})
            raise SpendCeilingError(diagnostic="daily spend ceiling reached")

    def charge(
        self,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None = 0,
        cached_tokens: int = 0,
        cache_write_tokens: int = 0,
    ) -> None:
        """Add one call's tokens and cost to the day's spend; a store failure is only logged."""
        # Looked up at each call, never bound at import, so a replaced price cache is read.
        prices = (self._prices or usage.PRICES.peek)()
        tokens, cost = call_cost_micro_usd(
            model, input_tokens, output_tokens, cached_tokens, prices, cache_write_tokens
        )
        day = metrics.berlin_day(self._clock())
        try:
            with account.open_store(self._store_path()) as conn:
                spend.add(conn, day, tokens, cost)
        except account.StoreUnavailable:
            # The reply is already paid for and on its way: losing it would not undo the cost.
            # open_store() has logged the store's failure by its class name.
            pass
        if prices is None and self._prices is None:
            self._read_prices_later()

    def _read_prices_later(self) -> None:
        """Start one read of the price list in a background thread, unless one is under way."""
        # A failed read is not cached (usage.PriceCache), so it is tried again at the next charge;
        # the lock keeps it to one read at a time, and no call waits for it.
        if not self._reading.acquire(blocking=False):
            return
        # Taken here, in the charging thread, so the read fills the cache of this moment.
        cache = usage.PRICES

        def read() -> None:
            """Read the prices into the cache, then let the next charge start another read."""
            try:
                cache.get()
            except Exception:  # noqa: BLE001 (tried again at the next charge; nothing to log)
                pass
            finally:
                self._reading.release()

        try:
            threading.Thread(target=read, name="spend-prices", daemon=True).start()
        except RuntimeError:  # no thread to be had: the next charge tries again
            self._reading.release()

    def call(self, model: str, call: Callable[[], Any]) -> Any:
        """Check the ceiling, make the call, charge its reply's tokens and return the reply."""
        self.check()
        try:
            reply = call()
        except _ANSWERED_BUT_REFUSED:
            self.charge(model, None, None)
            raise
        self.charge_reply(model, reply)
        return reply

    def charge_reply(self, model: str, reply: Any) -> None:
        """Charge a call by the usage its reply reports, or as an unreported call."""
        metadata = getattr(reply, "usage_metadata", None)
        if not isinstance(metadata, Mapping):
            self.charge(model, None, None)
            return
        details = metadata.get("input_token_details") or {}
        if not isinstance(details, Mapping):
            details = {}
        # LangChain reads OpenRouter's cached_tokens as cache_read and cache_write_tokens as
        # cache_creation, as usage.from_message() does.
        self.charge(
            model,
            _count(metadata.get("input_tokens")),
            _count(metadata.get("output_tokens")),
            _count(details.get("cache_read")) or 0,
            _count(details.get("cache_creation")) or 0,
        )


def _count(value: Any) -> int | None:
    """Return a reported token count, or None when it is missing or unusable."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


class _MeteredStructured:
    """A structured-output runnable whose every call is checked and charged."""

    def __init__(self, inner: Any, meter: SpendMeter, model: str, include_raw: bool) -> None:
        """Keep the real runnable (built with the raw reply), the meter and the model's name."""
        self._inner, self._meter, self._model, self._include_raw = inner, meter, model, include_raw

    def invoke(self, messages: Any) -> Any:
        """Check the ceiling, call, charge the raw reply's tokens, answer as the caller asked."""
        # The messages only: a call-time setting would override the client's (src/llm.py).
        self._meter.check()
        try:
            reply = self._inner.invoke(messages)
        except _ANSWERED_BUT_REFUSED:
            self._meter.charge(self._model, None, None)
            raise
        raw = reply.get("raw") if isinstance(reply, Mapping) else None
        self._meter.charge_reply(self._model, raw)
        if self._include_raw:
            return reply
        error = reply.get("parsing_error") if isinstance(reply, Mapping) else None
        if error is not None:
            raise error
        return reply.get("parsed") if isinstance(reply, Mapping) else reply


class _MeteredBound:
    """A client bound to tools (or a bare one) whose every call is checked and charged."""

    def __init__(self, inner: Any, meter: SpendMeter, model: str) -> None:
        """Keep the real client, the meter and the model's name."""
        self._inner, self._meter, self._model = inner, meter, model

    def stream(self, messages: Any) -> Iterator[AIMessageChunk]:
        """Check the ceiling, stream the reply on, and charge it once it ends or is dropped."""
        self._meter.check()
        reply: AIMessageChunk | None = None
        try:
            for chunk in self._inner.stream(messages):
                reply = chunk if reply is None else reply + chunk
                yield chunk
        finally:
            # A stream the caller stopped early was paid for up to there: charged as reported,
            # or as an unreported call when no usage came. One that failed before its first
            # chunk is not charged, as a failed call is not.
            if reply is not None:
                self._meter.charge_reply(self._model, reply)

    def invoke(self, messages: Any) -> AIMessage:
        """Check the ceiling, call, and charge the reply's tokens."""
        return self._meter.call(self._model, lambda: self._inner.invoke(messages))


def check_before_counting(model: Any) -> None:
    """Raise the ceiling's refusal now for a metered client; do nothing for any other client."""
    # For a step that counts a request of its own before the call (the dish suggestions' day
    # count), so a call the ceiling would refuse uses none of it.
    if isinstance(model, MeteredChatModel):
        model.check_spend()


class MeteredChatModel:
    """Wraps a chat client built by src/llm.py so each of its calls counts against the ceiling."""

    def __init__(self, inner: Any, meter: SpendMeter) -> None:
        """Keep the real client (built and checked by src/llm.py) and the meter."""
        self._inner = inner
        self._meter = meter

    @property
    def model_name(self) -> str:
        """Name the real client's model, as usage.model_name() reads it to price a call."""
        return usage.model_name(self._inner)

    def check_spend(self) -> None:
        """Raise the ceiling's refusal now if the next call would be refused."""
        self._meter.check()

    def with_structured_output(
        self, schema: type[BaseModel], *, method: str = "json_schema", include_raw: bool = False
    ) -> _MeteredStructured:
        """Return the real structured runnable, wrapped so each call is checked and charged."""
        inner = self._inner.with_structured_output(schema, method=method, include_raw=True)
        return _MeteredStructured(inner, self._meter, self.model_name, include_raw)

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: Any = None) -> _MeteredBound:
        """Return the real bound client, wrapped so each call is checked and charged."""
        inner = self._inner.bind_tools(tools, tool_choice=tool_choice)
        return _MeteredBound(inner, self._meter, self.model_name)

    def stream(self, messages: Any) -> Iterator[AIMessageChunk]:
        """Stream a reply with no tools bound, checked and charged."""
        return _MeteredBound(self._inner, self._meter, self.model_name).stream(messages)

    def invoke(self, messages: Any) -> AIMessage:
        """Answer with no tools bound, checked and charged."""
        return _MeteredBound(self._inner, self._meter, self.model_name).invoke(messages)
