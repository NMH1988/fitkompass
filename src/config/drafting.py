"""Drafting log entries from a gymer's own messages (T11.5, D26; `src/agent/drafts.py`)."""

from src.config.models import DEFAULT_ANSWER_MODEL, DEFAULT_MAX_TOKENS
from src.config.paths import PROJECT_ROOT

# The model that reads one message and returns its entries with structured output (on the
# allowlist, built by build_chat_model()), and its token cap.
DRAFT_MODEL = DEFAULT_ANSWER_MODEL
DRAFT_MAX_TOKENS = DEFAULT_MAX_TOKENS
# The only providers OpenRouter may route the draft model to, with no fallback: consent (a)'s
# text names them (OpenRouter serves this model from OpenAI, Google Vertex, Amazon Bedrock and
# Azure, checked on 2026-12-15). The slug is OpenRouter's; `drafting.model_provider()` gives
# the name the text shows.
DRAFT_PROVIDERS: tuple[str, ...] = ("openai",)
# The owner's instruction (owner task O19); the page says it is missing until the file has text.
DRAFT_PROMPT_PATH = PROJECT_ROOT / "src" / "prompts" / "draft_entries_system.md"
DRAFT_PROMPT_MISSING_MESSAGE = (
    "The instruction for drafting log entries (`src/prompts/draft_entries_system.md`) is missing "
    "or empty, so no entry can be drafted. Restore the file and try again."
)
# One press of the button reads at most this many of the gymer's undrafted messages, oldest first,
# one model call each; the next press goes on with the rest.
DRAFT_MAX_MESSAGES_PER_RUN = 10
# How much of a message's reply becomes cards: foods, groups of identical sets, and the sets in a
# group. More is dropped in code and counted.
DRAFT_MAX_FOODS = 10
# A food named by count ("two eggs", "half an avocado"; T11.20): the counts the code turns into
# grams from USDA's portion weights; a count outside them leaves the card's grams empty.
DRAFT_COUNT_RANGE = (0.25, 20.0)
DRAFT_MAX_SET_GROUPS = 10
DRAFT_MAX_SETS_PER_GROUP = 10
# The bounds the draft schema gives the provider for each number the model fills (T11.70): outer
# bounds that no real entry reaches, so the provider stops nonsense while the code's own ranges
# above, the workout log's and the profile's still drop or empty a single entry and keep the rest
# of the reply (a value outside these fails the whole reply). A load and a body weight are in the
# unit the model chose, kg or lb, so their upper bounds sit above the lb form of the kg limits
# (tests/test_structured_output.py checks each against the code's limit).
# A count far above DRAFT_COUNT_RANGE ("about 120 blueberries") gets no grams in code anyway, so
# its bound sits well above any count a message names.
DRAFT_SCHEMA_COUNT_RANGE = (0.0, 1000.0)
DRAFT_SCHEMA_SETS_RANGE = (0, 100)
DRAFT_SCHEMA_REPS_RANGE = (0, 1000)
DRAFT_SCHEMA_LOAD_RANGE = (0.0, 2000.0)
DRAFT_SCHEMA_BODY_WEIGHT_RANGE = (0.0, 1000.0)
# The step limit of one run: up to four nodes per message (next, extract, decide, save), twice
# that for decisions asked again, and slack.
DRAFT_MAX_STEPS = 8 * DRAFT_MAX_MESSAGES_PER_RUN + 10
