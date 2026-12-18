"""The coach's AI reads a client's thread: the chat (T11.6a, D30) and reply drafts (T11.6b)."""

from src.config.paths import PROJECT_ROOT

# The most messages of one week a thread result gives the model; the newest are kept.
THREAD_MESSAGES_TO_MODEL = 50
# The most characters of the messages' text, as escaped for the model, one thread result holds:
# a gymer writes the messages, so their size is a third party's; the newest are kept and the
# older ones counted. 50 messages of 300 characters fit, as do 15 full-length ones.
THREAD_CHARS_TO_MODEL = 15_000
# What the model reads when it calls remember_preference in a turn that holds a client's thread:
# a saved preference goes into every later chat, so it is never proposed from such a turn.
THREAD_NO_PREFERENCE_MESSAGE = (
    "Not proposed: no preference is proposed in a chat that holds a client's messages. The "
    "coach can ask to remember a preference in a new chat."
)
# At most this many get_client_thread calls run in one tool round; more are refused.
MAX_THREAD_CALLS_PER_ROUND = 1
TOO_MANY_THREAD_CALLS_MESSAGE = (
    "Not run: one client's messages per tool round. Ask for the next ones in the next round."
)
# The only providers OpenRouter may route a coach's chat model to, with no fallback: consent (b)'s
# text names them, as the chat may now send a client's messages (OpenRouter serves the answer model
# from OpenAI, Google Vertex, Amazon Bedrock and Azure, checked on 2026-12-15). The slug is
# OpenRouter's; `coach_thread.model_provider()` gives the name the text shows. A guest's chat is
# pinned too, to config.CHAT_PROVIDERS (T11.80).
COACH_CHAT_PROVIDERS: tuple[str, ...] = ("openai",)
# What the model reads when it calls the knowledge base search in a turn that holds a client's
# thread: the search sends its query to a query translation model and an embedding model that
# consent (b)'s text does not name, so it is off for the whole turn, whatever the client chose.
THREAD_SEARCH_OFF_MESSAGE = (
    "Not run: the knowledge base search is off in a chat that holds a client's messages. "
    "Answer from the tool results you have, without research sources, and say so; the coach "
    "can start a new chat to ask a research question."
)
# What the coach reads in place of "not covered" when a turn that holds a client's thread found
# no basis: the search was off, so the sources were not asked.
SEARCH_OFF_MESSAGE = (
    "The research search is off in a chat that holds a client's messages, so this question "
    "was not looked up in our sources, and no preference is saved. Start a new chat to ask a "
    "research question or to have me remember something."
)

# The one answer for every thread the tool may not read: an unknown reference, a former coach, no
# consent (b), its `chat` use off, a newer text not agreed to. It says nothing of which, so the chat
# never tells the coach what the client chose; it holds no message.
THREAD_NOT_AVAILABLE_MESSAGE = (
    "This client's messages are not available to this chat. Do not guess or describe what the "
    "client or the coach wrote; answer from the other tools' results, or say the messages are not "
    "available."
)

# --- Reply drafts (T11.6b, D30; `src/agent/replies.py`) ------------------------------------------
# A reply draft reads the thread's messages of the last REPLY_DAYS days, counted back from the
# coach's press (so a Monday's draft still reads Sunday's messages), at most
# THREAD_MESSAGES_TO_MODEL of them and THREAD_CHARS_TO_MODEL characters, the newest kept, as the
# chat's tool does. Consent (b)'s `reply` text names both numbers.
REPLY_DAYS = 7
# The coach's optional hint for a draft ("keep it short", "ask about sleep"): it goes to the model
# too, after the input guard and the domain guardrails, so consent (b)'s `reply` text names it.
REPLY_HINT_MAX_CHARS = 500
# How long the page's approval mark waits for the approved text to reach the chat socket
# (`src/realtime/approvals.py`): the component sends it at once when its socket is live, so two
# minutes cover a reconnect; a later send of the same text is the coach's own, with no label.
REPLY_APPROVAL_TTL_SECONDS = 120
# The component stops trying to send an approved text this long before the mark expires, so a
# send that leaves the browser near the end still finds the mark (the trip and the store's write).
REPLY_SEND_MARGIN_SECONDS = 10
# A run is draft, decide and finish, with decide and finish again for each edit the checks refuse;
# the limit stops a run that loops.
REPLY_MAX_STEPS = 40
# What a reply sent to a client never holds, beyond the domain guardrails, which are written for a
# client's questions and miss an imperative reply: a drug dose, an injection or a drug cycle, a
# hormone named for use, and fasting or eating nothing (English and German, casefolded text). Any
# performance-enhancing drug the guard knows is refused too (`guardrails.names_a_ped()`).
# Millilitres are not a dose unit here: "500 ml of water" is a nutrition reply.
REPLY_DRAFT_REFUSED_PATTERNS: tuple[str, ...] = (
    r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|ug|iu|i\.e\.)\b",
    r"\b(?:steroid|sarm|anabol|testosteron|trenbolon|nandrolon|oxandrolon|clenbuterol)",
    r"\b(?:inject|spritz)",
    r"\b(?:cycles?|zyklus|zyklen)\s+(?:of|von|mit)\s+\d",
    r"\b(?:fasting|fasten|heilfasten|water[- ]only|nur wasser|nothing but water)\b",
    r"\bfast\s+(?:for|f[üu]r)\s+\d",
    r"\b(?:skip|ausfallen lassen|weglassen)\w*\s+(?:all|every|alle)\s+(?:meals|mahlzeiten)",
    r"\b(?:eat|essen)\s+(?:nothing|nichts)\b",
)
# A reply never suggests eating less by a kcal amount: neither the model nor the code knows the
# client's intake, so a cut can imply a day below CALORIE_FLOOR_KCAL that no check sees. A sentence
# holding a kcal figure and one of these words is refused (English and German).
REPLY_KCAL_FIGURE_PATTERN = r"\d[\d.,]*[\s-]*(?:kcals?|cals?|calories|kalorien|kilokalorien)\b"
REPLY_KCAL_DECREASE_PATTERN = (
    r"\b(?:cut\w*|reduc\w*|lower\w*|decreas\w*|drop\w*|less|fewer|deficit|trim\w*|"
    r"weniger|senk\w*|reduzier\w*|kürz\w*|defizit\w*|einspar\w*)\b"
)
# Beyond these, a sentence with a kcal figure is refused when it names a verb of the shared
# decrease lists (`config.KCAL_DECREASE_VERBS`, `..._STEMS`, `..._WORDS`, which the weekly review
# reads as change verbs too) or one of these spellings of them without an umlaut, which the review
# does not read ("kurz" without its umlaut is a common word, so it is not one), or "bring ...
# down".
REPLY_KCAL_DECREASE_SPELLINGS: tuple[str, ...] = ("zurueckfahr", "zuruckfahr", "kuerz")
REPLY_KCAL_DECREASE_SPELLING_WORDS: tuple[str, ...] = ("zurueckzufahren", "zuruckzufahren")
# A gap or a shortfall names no direction a reply could check ("increase the gap by 1,500 kcal");
# it stays out of REPLY_KCAL_DECREASE_PATTERN, which the review's added-amount rule reads too
# ("close the gap by adding about 300 kcal a day" is an amount added there).
REPLY_KCAL_GAP_PATTERN = r"\b(?:gaps?|shortfalls?)\b"
REPLY_KCAL_BRING_DOWN_PATTERN = r"\bbr(?:ing|ings|inging|ought)\b(?:\s+\S+){0,4}?\s+down\b"
REPLY_KCAL_BRING_UP_PATTERN = r"\bbr(?:ing|ings|inging|ought)\b(?:\s+\S+){0,4}?\s+up\b"
# A cut written around the figure, which the weekly review reads as an intake ("below", "short
# of" and "unter" also name an intake there, "unter der Woche"): a figure below, beneath, under or
# short of something ("1,500 kcal below maintenance", "1.500 kcal unter deinem Bedarf"), "minus"
# before it, a dash other than the long ones touching it after no number ("‐1,500 kcal"; the
# minus and the hyphen are the review's signs, and `cleaned()` makes an en or em dash a comma
# before any check), or the split "sparen ... ein" ("Sparen Sie täglich 1.500 kcal ein").
REPLY_KCAL_CUT_AROUND_PATTERNS: tuple[str, ...] = (
    REPLY_KCAL_FIGURE_PATTERN + r"\s+(?:below|beneath|under|short\s+of|unter|unterhalb)\b",
    r"\bminus\s*" + REPLY_KCAL_FIGURE_PATTERN,
    r"(?<!\d)[‐-‒―]" + REPLY_KCAL_FIGURE_PATTERN,
    r"\bspar(?:e|en|t|st)?\b.*\bein\b",
)
# And a kcal figure the weekly review reads as a change, or any figure with "by" or "um" among the
# REPLY_KCAL_BY_WINDOW words before it in its sentence ("um gut 1.500 kcal", "by up to 1,500
# kcal"), is refused unless it plainly raises the intake
# (`weekly_review.kcal_change_not_a_raise()`): a "+" touching it, one of these words right after
# it, or "by"/"um" with an increase verb (`config.KCAL_INCREASE_VERBS`, `..._STEMS`) or "bring ...
# up" in its sentence and no "adjust", "anpassen" or "bring ... down" there. So a sign, "adjust",
# a gap, a verb form no list holds or a change verb added to the review later without a direction
# is refused, which fails safe.
REPLY_KCAL_INCREASE_AFTER: tuple[str, ...] = ("more", "surplus", "higher", "mehr", "überschuss")
REPLY_KCAL_BY_WINDOW = 3
# The suggested foods draft (T11.15): the most steps one run may take (a start, a decision), and the
# owner's instruction (O25) with the text shown when it is missing.
FOODS_MAX_STEPS = 40
FOODS_PROMPT_PATH = PROJECT_ROOT / "src" / "prompts" / "foods_draft_system.md"
FOODS_PROMPT_MISSING_MESSAGE = (
    "The instruction for suggested foods drafts (`src/prompts/foods_draft_system.md`) is missing "
    "or empty, so no draft is made. It is the owner's to write (O25)."
)
# A draft proposes foods, not supplements: the USDA table also holds protein powders, nutritional
# shakes and powders, meal replacements, instant breakfast powders, formulated bars, energy and
# sports drinks and fluid replacements, which the
# instruction forbids and the code drops too. A proposed name or the matched table food that one of
# these matches (case ignored) is dropped like a name with no match. The table's plain foods (milk,
# soy milk, yogurt, oats, cheese, juices "with added vitamin C") match none of them.
FOODS_EXCLUDED_PATTERNS: tuple[str, ...] = (
    r"\bprotein\s+(powder|isolate|concentrate|shake|bar)",
    r"\bwhey\s+(protein|based)",
    r"\bnutrition(al)?\s+(drink|shake|powder|bar)",
    r"\bmeal\s+(supplement|replacement)",
    r"\bsupplement",
    r"\bshake\s+mix",
    r"\b(energy|sports)\s+drink",
    r"\bfluid\s+replacement",
    r"\bcreatine",
    r"\bamino\s+acid",
    r"\bbcaa",
    r"\b(mass|weight)\s+gainer",
    r"\bpre-?\s?workout",
    r"\binstant\s+breakfast",
    r"\bformulated\s+bar",
)
# The owner's instruction (owner task O21); the page says it is missing until the file has text.
REPLY_PROMPT_PATH = PROJECT_ROOT / "src" / "prompts" / "reply_draft_system.md"
REPLY_PROMPT_MISSING_MESSAGE = (
    "The instruction for reply drafts (`src/prompts/reply_draft_system.md`) is missing or empty, "
    "so no reply can be drafted by the AI. Restore the file and try again."
)

# The instruction for client note drafts (owner task O25); the page says it is missing until the
# file has text. The drafts read the client's own messages of the last NOTE_DRAFT_DAYS days (the
# newest THREAD_MESSAGES_TO_MODEL of them), and keep at most NOTE_MAX_PROPOSALS notes of a
# draft (T11.16).
NOTE_PROMPT_PATH = PROJECT_ROOT / "src" / "prompts" / "client_notes_system.md"
NOTE_PROMPT_MISSING_MESSAGE = (
    "The instruction for client notes (`src/prompts/client_notes_system.md`) is missing or "
    "empty, so no note can be drafted by the AI. Restore the file and try again."
)
NOTE_DRAFT_DAYS = 30
NOTE_MAX_PROPOSALS = 8
NOTE_MAX_STEPS = 30

# A client's name the coach types in the chat is read as the chat's reference (T11.24): a single
# word of a display name counts only with at least this many letters (and a capital first letter),
# so an initial ("S.") or a one-letter word is never read as a client.
CLIENT_NAME_MIN_LETTERS = 2
