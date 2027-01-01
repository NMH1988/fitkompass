"""The app's daily spend ceiling on the owner's key (T11.68): refusals, charges, prices, days."""

import io
import logging
import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import openai
import pydantic
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_openai.chat_models.base import OpenAIRefusalError
from pydantic import BaseModel

from src import config, llm, observability, spend, usage
from src.store import db
from src.store import spend as spend_store

NOW = datetime(2026, 12, 17, 11, 0, tzinfo=UTC)
DAY = date(2026, 12, 17)
MODEL = "openai/gpt-6-luna"
# $1 and $2 per million tokens, input and output.
PRICES = {MODEL: usage.ModelPrice(prompt=Decimal("0.000001"), completion=Decimal("0.000002"))}
USAGE = {"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500}


class Answer(BaseModel):
    """A structured reply for the structured-output path."""

    text: str


class FakeInner:
    """A chat client that counts its calls and answers with fixed usage."""

    model_name = MODEL

    def __init__(self, usage_metadata=USAGE):
        """Start with no calls; every reply reports `usage_metadata` (None for none)."""
        self.calls = 0
        self.usage_metadata = usage_metadata

    def _reply(self) -> AIMessage:
        """Count a call and return its reply."""
        self.calls += 1
        return AIMessage(content="ok", usage_metadata=self.usage_metadata)

    def invoke(self, messages, *args, **kwargs):
        """Answer one call."""
        return self._reply()

    def stream(self, messages, *args, **kwargs):
        """Stream one call in two chunks, the usage on the last."""
        self.calls += 1
        yield AIMessageChunk(content="o")
        yield AIMessageChunk(content="k", usage_metadata=self.usage_metadata)

    def bind_tools(self, tools, *, tool_choice=None):
        """Return itself: the tools change nothing here."""
        return self

    def with_structured_output(self, schema, *, method="json_schema", include_raw=False):
        """Return a runnable whose reply holds the raw message and the parsed answer."""
        inner = self

        class _Structured:
            """The structured runnable."""

            def invoke(self, messages, *args, **kwargs):
                """Answer with the raw reply and its parsed form."""
                raw = inner._reply()
                return {"raw": raw, "parsed": schema(text="ok"), "parsing_error": None}

        return _Structured()


@pytest.fixture
def store_file(store_conn):
    """Return the test's own store file (made and migrated by store_conn)."""
    return config.STORE_PATH


def _meter(store_file, now=NOW, prices=PRICES):
    """Return a meter on the test's store with a fixed clock and prices."""
    return spend.SpendMeter(lambda: store_file, prices=lambda: prices, clock=lambda: now)


def _spent(day=DAY) -> int:
    """Return the day's spend in millionths of a dollar."""
    with db.connect(config.STORE_PATH) as conn:
        return spend_store.spent_on(conn, day)


def _set_spent(micro: int, day=DAY) -> None:
    """Put a spend of `micro` on the day."""
    with db.connect(config.STORE_PATH) as conn:
        spend_store.add(conn, day, 0, micro)


def test_each_call_adds_its_tokens_and_cost(store_file):
    """1000 input and 500 output tokens at $1 and $2 per million cost $0.002, kept as 2000."""
    model = spend.MeteredChatModel(FakeInner(), _meter(store_file))
    model.invoke("hi")
    assert _spent() == 2000
    with db.connect(config.STORE_PATH) as conn:
        rows = [tuple(r) for r in conn.execute("SELECT day, tokens, cost_micro_usd FROM app_spend")]
    assert rows == [("2026-12-17", 1500, 2000)]


def test_the_ceiling_refuses_the_next_call_before_it_is_made(store_file):
    """At the ceiling no call reaches the client, on every path, with the fixed error."""
    _set_spent(spend.ceiling_micro_usd())
    inner = FakeInner()
    model = spend.MeteredChatModel(inner, _meter(store_file))
    for call in (
        lambda: model.invoke("hi"),
        lambda: list(model.stream("hi")),
        lambda: list(model.bind_tools([]).stream("hi")),
        lambda: model.with_structured_output(Answer).invoke("hi"),
    ):
        with pytest.raises(spend.SpendCeilingError) as refused:
            call()
        assert refused.value.code == "llm.spend_ceiling"
    assert inner.calls == 0


def test_a_call_may_pass_the_ceiling_by_its_own_cost_only(store_file):
    """Just below the ceiling one call passes and is charged; the next is refused."""
    below = spend.ceiling_micro_usd() - 1
    _set_spent(below)
    inner = FakeInner()
    model = spend.MeteredChatModel(inner, _meter(store_file))
    model.invoke("hi")
    assert _spent() == below + 2000
    with pytest.raises(spend.SpendCeilingError):
        model.invoke("hi")
    assert inner.calls == 1


def test_a_new_berlin_day_starts_again(store_file):
    """Yesterday's spend at the ceiling leaves today free."""
    _set_spent(spend.ceiling_micro_usd())
    tomorrow = NOW + timedelta(days=1)
    model = spend.MeteredChatModel(FakeInner(), _meter(store_file, now=tomorrow))
    model.invoke("hi")
    assert _spent(DAY + timedelta(days=1)) == 2000


def test_only_the_current_day_s_rows_are_kept(store_file):
    """A day's first charge deletes earlier days' rows, so only today's calls stay in the file."""
    for day in (DAY - timedelta(days=2), DAY - timedelta(days=1)):
        _set_spent(123, day=day)
    _set_spent(5, day=DAY + timedelta(days=1))  # a later day (a clock that went back) stays
    _meter(store_file).charge(MODEL, 1000, 500)
    with db.connect(config.STORE_PATH) as conn:
        days = sorted(row[0] for row in conn.execute("SELECT day FROM app_spend"))
    assert days == ["2026-12-17", "2026-12-18"]


@pytest.mark.parametrize("path", ["invoke", "stream", "structured"])
def test_cache_reads_and_writes_are_priced_as_the_cost_line_prices_them(store_file, path):
    """Input read from or written to the prompt cache costs what usage.call_cost() says."""
    price = usage.ModelPrice(
        prompt=Decimal("0.0000001"),
        completion=Decimal("0.0000005"),
        cache_read=Decimal("0.00000001"),
        cache_write=Decimal("0.000000125"),
    )
    metadata = {
        "input_tokens": 20_000,
        "output_tokens": 500,
        "total_tokens": 20_500,
        "input_token_details": {"cache_read": 4_000, "cache_creation": 15_000},
    }
    model = spend.MeteredChatModel(FakeInner(metadata), _meter(store_file, prices={MODEL: price}))
    if path == "invoke":
        model.invoke("hi")
    elif path == "stream":
        list(model.stream("hi"))
    else:
        model.with_structured_output(Answer, include_raw=True).invoke("hi")
    expected = usage.call_cost(
        usage.CallUsage(
            step="answer",
            model=MODEL,
            input_tokens=20_000,
            output_tokens=500,
            cached_tokens=4_000,
            cache_write_tokens=15_000,
        ),
        {MODEL: price},
    )
    # 1,000 uncached at 0.10, 4,000 read at 0.01, 15,000 written at 0.125, 500 out at 0.50 per M.
    assert _spent() == math.ceil(expected * 1_000_000) == 100 + 40 + 1_875 + 250


def test_an_unknown_price_counts_at_the_fallback_never_at_zero(store_file):
    """With no prices read, 1500 tokens cost 1500 x the fallback price."""
    model = spend.MeteredChatModel(FakeInner(), _meter(store_file, prices=None))
    model.invoke("hi")
    expected = Decimal(config.SPEND_FALLBACK_PRICE_PER_TOKEN) * 1500 * 1_000_000
    assert _spent() == int(expected) > 0


def test_a_model_missing_from_the_price_list_counts_at_the_fallback(store_file):
    """A list that lacks the model prices its call at the fallback too."""
    other = {"other/model": PRICES[MODEL]}
    spend.MeteredChatModel(FakeInner(), _meter(store_file, prices=other)).invoke("hi")
    assert _spent() == int(Decimal(config.SPEND_FALLBACK_PRICE_PER_TOKEN) * 1500 * 1_000_000)


def test_a_call_that_reports_no_tokens_counts_as_the_unreported_amount(store_file):
    """No usage on the reply: SPEND_UNREPORTED_TOKENS at the fallback price."""
    spend.MeteredChatModel(FakeInner(usage_metadata=None), _meter(store_file)).invoke("hi")
    assert _spent() == _unreported_cost()


def test_a_reply_with_no_usable_output_count_counts_as_unreported(store_file):
    """Input reported but the output missing: the dear part unknown, so never charged as 0."""
    _meter(store_file).charge(MODEL, 1000, None)
    assert _spent() == _unreported_cost()


def test_the_stream_and_structured_paths_are_charged(store_file):
    """A streamed reply and a structured one each add their cost."""
    model = spend.MeteredChatModel(FakeInner(), _meter(store_file))
    assert "".join(chunk.content for chunk in model.bind_tools([]).stream("hi")) == "ok"
    assert model.with_structured_output(Answer).invoke("hi") == Answer(text="ok")
    raw = model.with_structured_output(Answer, include_raw=True).invoke("hi")
    assert raw["parsed"] == Answer(text="ok")
    assert _spent() == 3 * 2000


def test_a_stream_stopped_early_is_still_charged(store_file):
    """A caller that stops after the first chunk still pays: no usage came, so unreported."""
    model = spend.MeteredChatModel(FakeInner(), _meter(store_file))
    stream = model.stream("hi")
    next(stream)
    stream.close()
    assert _spent() > 0


def _unreported_cost() -> int:
    """Return what a call that reports no tokens costs, in millionths of a dollar."""
    tokens = config.SPEND_UNREPORTED_TOKENS
    return int(Decimal(config.SPEND_FALLBACK_PRICE_PER_TOKEN) * tokens * 1_000_000)


class _Failing(FakeInner):
    """A chat client whose every call raises the given error before any reply reaches the app."""

    def __init__(self, error: Exception):
        """Keep the error to raise."""
        super().__init__()
        self.error = error

    def invoke(self, messages, *args, **kwargs):
        """Raise the error."""
        self.calls += 1
        raise self.error

    def stream(self, messages, *args, **kwargs):
        """Raise the error before the first chunk."""
        self.calls += 1
        raise self.error
        yield  # pragma: no cover (makes this a generator)

    def with_structured_output(self, schema, *, method="json_schema", include_raw=False):
        """Return a runnable that raises the error."""
        return self


def _schema_error() -> pydantic.ValidationError:
    """Return the error pydantic raises for a reply that does not match its schema."""
    try:
        Answer.model_validate({})
    except pydantic.ValidationError as error:
        return error
    raise AssertionError("no error")  # pragma: no cover


def test_a_stream_that_fails_before_its_first_chunk_is_not_charged(store_file):
    """No chunk came, so the service answered nothing: as a failed call, it costs nothing."""
    model = spend.MeteredChatModel(
        _Failing(openai.APIConnectionError(request=None)), _meter(store_file)
    )
    with pytest.raises(openai.APIConnectionError):
        list(model.stream("hi"))
    assert _spent() == 0


def test_a_call_that_fails_before_any_answer_is_not_charged(store_file):
    """A connection error on invoke and on a structured call charges nothing."""
    model = spend.MeteredChatModel(
        _Failing(openai.APIConnectionError(request=None)), _meter(store_file)
    )
    for call in (
        lambda: model.invoke("hi"),
        lambda: model.with_structured_output(Answer).invoke("hi"),
    ):
        with pytest.raises(openai.APIConnectionError):
            call()
    assert _spent() == 0


@pytest.mark.parametrize(
    "error",
    [
        openai.LengthFinishReasonError(completion=SimpleNamespace(usage=None)),
        openai.ContentFilterFinishReasonError(),
        OpenAIRefusalError("refused"),
        _schema_error(),
    ],
    ids=["cut_off", "filtered", "refused", "schema"],
)
def test_a_reply_the_sdk_refused_is_charged_as_unreported(store_file, error):
    """The service answered and charged; the SDK dropped the usage with the reply, never at 0."""
    model = spend.MeteredChatModel(_Failing(error), _meter(store_file))
    with pytest.raises(type(error)):
        model.invoke("hi")
    with pytest.raises(type(error)):
        model.with_structured_output(Answer).invoke("hi")
    assert _spent() == 2 * _unreported_cost()


def test_the_prices_are_read_at_each_call_never_fetched(store_file, monkeypatch):
    """With no prices given, the meter reads the prices already read, at the call, never online."""

    class _Prices:
        """A price cache that has read the prices and must not read them again."""

        def peek(self):
            """Return the prices already read."""
            return PRICES

        def get(self):
            """Fail: a call must never wait for the price list."""
            raise AssertionError("the meter fetched the prices")

    monkeypatch.setattr(usage, "PRICES", _Prices())
    meter = spend.SpendMeter(lambda: store_file, clock=lambda: NOW)
    spend.MeteredChatModel(FakeInner(), meter).invoke("hi")
    assert _spent() == 2000


def test_with_no_prices_read_a_charge_starts_one_background_read(store_file, monkeypatch):
    """No call waits for the price list: one read runs beside it, and the next call uses it."""
    import threading

    started, release, done = threading.Event(), threading.Event(), threading.Event()

    class _Prices:
        """A price cache with nothing read yet, whose read waits until the test releases it."""

        def __init__(self):
            """Start with no prices and no read."""
            self.prices, self.reads = None, 0

        def peek(self):
            """Return the prices read so far."""
            return self.prices

        def get(self):
            """Read the prices, once the test lets it."""
            self.reads += 1
            started.set()
            release.wait(5)
            self.prices = PRICES
            done.set()
            return self.prices

    cache = _Prices()
    monkeypatch.setattr(usage, "PRICES", cache)
    meter = spend.SpendMeter(lambda: store_file, clock=lambda: NOW)
    model = spend.MeteredChatModel(FakeInner(), meter)
    model.invoke("hi")  # returns while the read still waits: charged at the fallback
    assert started.wait(5)
    model.invoke("hi")  # a read is under way: no second one
    assert cache.reads == 1
    fallback = int(Decimal(config.SPEND_FALLBACK_PRICE_PER_TOKEN) * 1500 * 1_000_000)
    assert _spent() == 2 * fallback
    release.set()
    assert done.wait(5)
    model.invoke("hi")  # the real prices now
    assert _spent() == 2 * fallback + 2000


def test_a_thread_that_cannot_start_leaves_the_charge_and_the_next_read(store_file, monkeypatch):
    """No thread to be had: the call is still charged, and the next charge tries the read again."""
    import threading

    class _NoThread:
        """A thread that cannot be started, as when the process has none left."""

        def __init__(self, *args, **kwargs):
            """Take the thread's settings."""

        def start(self):
            """Fail as threading does when no thread can be made."""
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading, "Thread", _NoThread)
    meter = spend.SpendMeter(lambda: store_file, clock=lambda: NOW)
    meter.charge(MODEL, 1000, 500)
    assert _spent() > 0
    assert meter._reading.acquire(blocking=False)  # released again for the next charge


def test_a_store_that_cannot_be_read_refuses_the_call(tmp_path):
    """An unopenable store file fails closed with its own fixed error; no call is made."""
    folder = tmp_path / "a-folder"
    folder.mkdir()
    inner = FakeInner()
    model = spend.MeteredChatModel(inner, _meter(folder))
    with pytest.raises(spend.SpendUnavailableError) as refused:
        model.invoke("hi")
    assert refused.value.code == "llm.spend_unavailable"
    assert inner.calls == 0


def test_the_wrapper_names_the_real_model():
    """usage.model_name() reads the real client's model through the wrapper."""
    model = spend.MeteredChatModel(FakeInner(), _meter(config.STORE_PATH))
    assert usage.model_name(model) == MODEL


def test_the_embeddings_client_is_checked_and_charged(store_file, monkeypatch):
    """A metered embeddings client refuses at the ceiling and charges its reported tokens."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-not-a-real-key")
    embeddings = llm.build_embeddings(meter=_meter(store_file))
    sent = []

    class _Client:
        """The SDK's embeddings endpoint, answering with fixed vectors and a token count."""

        def create(self, input, **kwargs):
            """Answer one batch."""
            sent.append(list(input))
            return {"data": [{"embedding": [0.1]} for _ in input], "usage": {"prompt_tokens": 7}}

    monkeypatch.setattr(embeddings, "client", _Client())
    assert embeddings.embed_query("protein") == [0.1]
    assert embeddings.embed_documents(["a", "b"]) == [[0.1], [0.1]]
    assert len(sent) == 2 and _spent() > 0
    _set_spent(spend.ceiling_micro_usd())
    with pytest.raises(spend.SpendCeilingError):
        embeddings.embed_with_usage(["c"])
    assert len(sent) == 2


def test_an_embedding_call_that_reports_no_tokens_counts_as_unreported(store_file, monkeypatch):
    """No usage on the embeddings' response: charged as an unreported call, never at zero."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-not-a-real-key")
    embeddings = llm.build_embeddings(meter=_meter(store_file))

    class _Client:
        """The SDK's embeddings endpoint, answering with no usage."""

        def create(self, input, **kwargs):
            """Answer one batch with no token count."""
            return {"data": [{"embedding": [0.1]} for _ in input]}

    monkeypatch.setattr(embeddings, "client", _Client())
    embeddings.embed_query("protein")
    assert _spent() == _unreported_cost()


def test_an_unmetered_embeddings_client_has_no_meter(monkeypatch):
    """Without a meter (a script's or a visitor's client) nothing is checked or charged."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-not-a-real-key")
    assert llm.build_embeddings()._meter is None


def test_a_refusal_logs_its_code_and_no_amount(store_file):
    """The log line is limit_refused, kind spend, code spend_ceiling; no figure is in it."""
    _set_spent(spend.ceiling_micro_usd())
    stream = io.StringIO()
    observability.configure_logging(level=logging.INFO, stream=stream)
    with pytest.raises(spend.SpendCeilingError):
        spend.MeteredChatModel(FakeInner(), _meter(store_file)).invoke("hi")
    [line] = [line for line in stream.getvalue().splitlines() if "limit_refused" in line]
    assert '"kind": "spend"' in line and '"code": "spend_ceiling"' in line
    assert str(spend.ceiling_micro_usd()) not in stream.getvalue()


def test_a_dearer_model_s_unknown_price_is_charged_at_its_own_fallback():
    """Without a price the voice model costs its own fallback, every other model the general one."""
    voice = spend.call_cost_micro_usd(config.VOICE_MODEL, None, None, 0, None)
    other = spend.call_cost_micro_usd(config.DEFAULT_ANSWER_MODEL, None, None, 0, None)
    assert voice == (config.SPEND_UNREPORTED_TOKENS, 800_000)
    assert other == (config.SPEND_UNREPORTED_TOKENS, 200_000)
    # Reported counts with no price list read yet take the same rate.
    counted = spend.call_cost_micro_usd(config.VOICE_MODEL, 100, 20, 0, None)
    assert counted == (120, 4_800)


def test_the_ceiling_and_prices_in_config_are_sane():
    """The ceiling is $2 and the fallback price is no lower than any allowed model's output."""
    assert spend.ceiling_micro_usd() == 2_000_000
    fallback = Decimal(config.SPEND_FALLBACK_PRICE_PER_TOKEN)
    # openai/gpt-6.1-sol's output on OpenRouter, the dearest of the models with no fallback of
    # their own ($10 per million; gpt-6-luna $0.50; checked 2026-12-18), and the voice model's
    # $40 (checked 2027-01-01); a model added to the list fails the last assert until its price
    # is checked against the fallbacks.
    assert fallback >= Decimal("0.00001")
    assert Decimal(config.SPEND_FALLBACK_PRICES_PER_TOKEN[config.VOICE_MODEL]) >= Decimal("0.00004")
    assert set(config.ALLOWED_MODELS) == {
        "openai/gpt-6-luna",
        "openai/gpt-6.1-sol",
        "openai/gpt-6.3-astra",
    }
