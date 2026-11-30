"""Dish suggestions for a meal slot of the coach's plan (T11.9, D27; `src/agent/dishes.py`)."""

from src.config.models import DEFAULT_ANSWER_MODEL, DEFAULT_MAX_TOKENS
from src.config.paths import PROJECT_ROOT

# At most this many dishes are shown for a meal slot: the coach's recipes first, then dishes the
# model names when fewer recipes fit.
DISH_MAX_SUGGESTIONS = 3
# Model-backed suggestions per gymer per Europe/Berlin day. A request counts once its model call is
# made, even if the call fails or no dish passes the checks (it was paid for); a request refused
# before the call (no consent, the limit, the session's limiter, a client that cannot be built)
# and one the coach's recipes fill alone do not count. Only the count of the day of the latest
# suggestion is kept (`src/store/dish_counts.py`).
DISH_DAILY_LIMIT = 10
# The model that names dishes with structured output (on the allowlist, built by
# build_chat_model()), its token cap and the only providers OpenRouter may route it to, with no
# fallback: consent (d)'s text names them.
DISH_MODEL = DEFAULT_ANSWER_MODEL
DISH_MAX_TOKENS = DEFAULT_MAX_TOKENS
DISH_PROVIDERS: tuple[str, ...] = ("openai",)
# The owner's instruction (owner task O20); the page says it is missing until the file has text.
DISH_PROMPT_PATH = PROJECT_ROOT / "src" / "prompts" / "dish_suggestions_system.md"
DISH_PROMPT_MISSING_MESSAGE = (
    "The instruction for dish suggestions (`src/prompts/dish_suggestions_system.md`) is missing "
    "or empty, so no dish can be suggested by the AI. Restore the file and try again."
)
# Basics a model-named dish may add to the slot's foods. The USDA table the app ships holds none of
# them, so they carry no grams and no nutrients: they are shown as "plus basics", never logged,
# and the page says they are not counted. English names; the page shows each in its language.
DISH_BASICS: tuple[str, ...] = ("water", "salt", "black pepper", "dried herbs", "ground spices")
# A dish name the model writes: on one line, at most this many characters, or the dish is dropped.
# The owner's instruction repeats the number (tests/test_dishes.py checks they agree).
DISH_NAME_MAX_CHARS = 80
# Health, diet and nutrition claims a dish name must not make, in English and German, matched
# without case. The domain guardrails and the weekly review's diagnosis wordings already catch a
# named condition or diagnosis; these catch a claim that names none ("heart-healthy bowl",
# "anti-inflammatory salad", "detox smoothie", "glutenfrei"), which the instruction also forbids.
# The two languages name the same claims (low, high or reduced in, free of, rich in a nutrient).
# A name is normalised first (`dishes.normalised_name()`: NFKC, no format characters, Unicode
# dashes as plain hyphens). A word list is a second control, never a complete one: the instruction
# is the first, and the list keeps to the claims it names (docs/SECURITY.md, known limits).
DISH_CLAIM_PATTERNS: tuple[str, ...] = (
    # English.
    r"\bhealth",
    r"anti-?\s?inflammat",
    r"fodmap",
    r"\bdetox",
    r"\bimmun",
    r"\bsuperfood",
    r"\bfat[- ]?burn",
    # Keto, ketogenic and German compounds such as Ketobrot, but not Ketoprak (an Indonesian dish).
    r"\bketo(?!prak)",
    r"\bcleans(e|ing)\b",
    r"\b(low|high|reduced)[- ]?(carb|fat|calorie|kcal|energy|sugar|sodium|salt|protein|fib(re|er))",
    r"\b(gluten|lactose|sugar|dairy|fat|salt)[- ]?free\b",
    r"\b(protein|fib(re|er))[- ]?(rich|packed)\b",
    # A number with an energy unit, in either language ("500-kcal bowl", "500-Kalorien-Bowl"),
    # which would stand beside the energy the app works out; a bare number ("3-egg") is kept.
    r"\d\s*-?\s*(k?cals?|kilo\s?calories?|calories?|kilokalorien|kalorien)\b",
    # German: the same nutrients with -arm (low), -reich (rich, high) and -reduziert (reduced).
    # No word boundary: German joins it to the word before ("herzgesund").
    r"gesund",
    r"entzündungshemm",
    r"anti-?\s?entzündlich",
    r"(gluten|laktose|zucker|milch|fett|salz)frei",
    r"(kalorien|energie|kohlen?hydrat|fett|zucker|salz|natrium|eiweiß|eiweiss|protein|ballaststoff)"
    r"(arm|reich|reduziert)",
    r"\bfettverbrenn",
    r"\bentgift",
)
# How many dishes the model may return per call; more are dropped in code and counted.
DISH_MAX_MODEL_DISHES = 5
# The YouTube search the button opens: the dish's name and the language's word for recipe are
# appended in code, quoted with quote_plus (D28). The model never writes a URL.
DISH_SEARCH_URL = "https://www.youtube.com/results?search_query="
DISH_SEARCH_WORD = {"en": "recipe", "de": "Rezept"}
# The step name of the model's call in the run's token use (as the chat's steps are named).
USAGE_STEP_DISHES = "Name dishes"
# The step limit of one run: load, suggest, pick, confirm, save, with picks and approvals asked
# again, and slack.
DISH_MAX_STEPS = 40
