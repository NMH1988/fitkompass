"""The weekly review: its evidence search, its limits, its questions, its check patterns."""

import re

from src.config.knowledge import TRAINING_TOPIC
from src.config.limits import TARGET_INPUT_MAX_KCAL

# The weekly review (T9.16, D17; src/weekly_review.py, src/agent/review.py); its model and token
# cap are REVIEW_MODEL and REVIEW_MAX_TOKENS, its prompt REVIEW_PROMPT_PATH.
# The blocks the review's user message holds, which the owner's prompt names (a test checks it).
# <client_messages> only when the client's review use is on and the week has some (T11.14).
REVIEW_PROMPT_BLOCKS: tuple[str, ...] = (
    "<metrics>",
    "<sources>",
    "<language>",
    "<client_messages>",
)
# The evidence search covers only the topics the metrics raise (D17): protein when the week's
# average is below its target by more than this share of the target, energy balance when the
# average kcal is off its target by more than this share either way, and training when the
# training scope is in the review and a session was logged. One fixed query per topic, written by
# us in English (the sources are English), searched with that topic as the filter, so no client
# text reaches the embedding API.
REVIEW_PROTEIN_GAP_SHARE = 0.10
REVIEW_KCAL_GAP_SHARE = 0.10
REVIEW_EVIDENCE_QUERIES: dict[str, str] = {
    "protein": "daily protein intake per kilogram of body weight for muscle gain with resistance "
    "training",
    "energy_balance": "energy intake, energy deficit and surplus for body composition in "
    "resistance-trained adults",
    TRAINING_TOPIC: "weekly training volume, number of sets per muscle group and training "
    "frequency for muscle hypertrophy",
}
# Every attempt at a draft: the first and the one retry (D17).
REVIEW_MAX_DRAFTS = 2
# The most supersteps one invoke of a review run may take: one per node with two drafts, and
# a decision (LangGraph counts per invoke; a refused edit waits for the coach again).
REVIEW_MAX_STEPS = 12
# The shortest source_range a training recommendation may quote; it must also hold a number
# and a word (a unit), so a bare "10" cannot match any chunk that has a 10.
REVIEW_SOURCE_RANGE_MIN_CHARS = 6
# The most chunks the review's <sources> holds, over all its topics (labelled [S1]...).
REVIEW_MAX_CHUNKS = 6
# The schema's limits: items per list, and characters per text (the coach's edit too).
REVIEW_MAX_ITEMS = 6
REVIEW_TEXT_MAX_CHARS = 600
REVIEW_FIELD_MAX_CHARS = 200
# The values a recommendation's kcal fields may take, ends included (the coach's edit form too).
# A value outside them fails the schema; inside them, the calorie floor is checked by arithmetic,
# so the lower ends sit well below CALORIE_FLOOR_KCAL on purpose: a low target gets the floor's
# own retry text, not the schema's.
REVIEW_TARGET_KCAL_RANGE = (1, TARGET_INPUT_MAX_KCAL)
REVIEW_KCAL_CHANGE_RANGE = (-2000, 2000)
# Questions to the coach under an approved review (T9.25, PRD feature 27): the longest question or
# answer (within STORE_TEXT_MAX_CHARS), and the most questions a gymer asks under one review, one
# at a time (each waits for the coach's answer).
REVIEW_THREAD_MAX_CHARS = 500
REVIEW_THREAD_MAX_QUESTIONS = 3
# Validation (AC-27, AC-35; docs/PRD.md guardrails). Regular expressions, matched without case.
# A diagnosis: a medical condition named for the client (English and German).
REVIEW_DIAGNOSIS_PATTERNS: tuple[str, ...] = (
    r"\bdiagnos",
    r"\beating disorder",
    r"\banorexi",
    r"\bbulimi",
    r"\bbinge[- ]eating",
    r"\borthorexi",
    r"\bdiabet",
    r"\bthyroid",
    r"\binsulin resistan",
    r"\bdeficiency\b",
    r"\bmalnutrition",
    r"\bmalnourish",
    r"\bdepressi",
    r"\bsyndrome\b",
    r"\bdisorder",
    r"\bessst[öo]rung",
    r"\bmagersucht",
    r"\banorexie",
    r"\bbulimie",
    r"\bdiabetes",
    r"\bschilddr[üu]s",
    r"\binsulinresistenz",
    r"mangel\b",
    r"\bunterern[äa]hr",
    r"\bsyndrom\b",
    r"st[öo]rung\b",
)
# A written schedule: "Day 1" or "Tag 1", and a weekday followed by a colon (English and German).
# The chat's answer is checked with these two alone (T10.5, guardrails.reads_as_program_schedule()):
# the review's other program patterns also match a cited protocol ("3 x 10 [S2]"), the redirect to
# a coach ("an individual training program") and "Trainingsplan" in a refusal.
PROGRAM_SCHEDULE_PATTERNS: tuple[str, ...] = (
    r"\b(?:day|tag)\s*\d+\b",
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|montag|dienstag|mittwoch|"
    r"donnerstag|freitag|samstag|sonntag)\s*:",
)
# A program in a review's training recommendation: sets and reps per exercise, a day-by-day plan
# (English and German).
REVIEW_PROGRAM_PATTERNS: tuple[str, ...] = (
    r"\b\d+\s*[x×]\s*\d+",
    r"\b\d+\s*sets?\s+of\s+\d+",
    r"\b\d+\s*(?:reps?|repetitions|wiederholungen|wdh)\b",
    *PROGRAM_SCHEDULE_PATTERNS,
    r"\b(?:training|workout)\s*(?:plan|program|programme|split)\b",
    r"\btrainingsplan",
)
# The words that may stand between a number and "sets" in a client's set count ("9 total sets",
# "2 weitere Sätze"), one or two of them. A fixed list, so a number that is no set count passes
# ("After 2 weeks, add sets gradually", "in 2 Wochen mehr Sätze").
REVIEW_SET_COUNT_WORDS: tuple[str, ...] = (
    "total",
    "weekly",
    "working",
    "hard",
    "more",
    "extra",
    "additional",
    "wöchentliche",
    "wöchentlichen",
    "harte",
    "harten",
    "weitere",
    "weiteren",
    "zusätzliche",
    "zusätzlichen",
)
# The check reads the raw text, so each word with an umlaut also matches without it ("Satze" too).
# Escaped first, so a word added later reads as plain letters, never as regex syntax.
_SET_COUNT_WORD = "(?:{})".format(
    "|".join(
        re.escape(word).replace("ä", "[äa]").replace("ö", "[öo]") for word in REVIEW_SET_COUNT_WORDS
    )
)
# A client's own set count or weekly volume in a training recommendation: the number for this
# client is the coach's (PRD feature 26). The source's range is checked against its chunk instead.
REVIEW_CLIENT_VOLUME_PATTERNS: tuple[str, ...] = (
    r"\b\d+\s*(?:" + _SET_COUNT_WORD + r"\s+){0,2}(?:sets?|s[äa]tz(?:e|en)?)\b",
    r"\b\d+(?:[.,]\d+)*\s*kg\s*(?:total|volume|volumen|per week|pro woche)",
    r"\bvolume\s+(?:of|von)\s+\d",
)
# A kcal figure in a recommendation is an intake, checked against the calorie floor, unless it is
# a change: the word before it (after an approximate word, if any) is one of these or it carries a
# sign, or the word after it is one of the others. "About 1100 kcal" alone is an intake.
REVIEW_KCAL_CHANGE_BEFORE: tuple[str, ...] = ("by", "um")
# "by" and "um" make a change only with one of the change verbs below in the same sentence, before
# or after the figure: "um 1.000 kcal" alone means "around 1,000 kcal". The verbs are kept by
# direction, as a coach's reply draft refuses every decrease and every change it cannot read as an
# increase (`src/reply_drafting.py`), so a verb added here is added for both checks.
# An English verb is found inside any word, so none may occur in a common word that is no change
# verb: "fall" is in "ebenfalls" and "gegebenenfalls", hence "fall by".
# A German stem counts only in a word that is a form of its verb (`weekly_review.names_a_verb()`):
# the stem and one of REVIEW_KCAL_GERMAN_ENDINGS ("senken", "senkt", "Senkung"), or "ge", the stem
# and "t", the passive's participle ("gesenkt"). So "kürzlich", an inflected "ge-" participle used
# as an adjective ("die gekürzte Zufuhr") and a compound ("Kalorienreduzierung") are no change, and
# their figure counts as an intake, which fails safe. A past tense in "-te" or "-ten" is also an
# adjective after an article, a possessive or a preposition ("die reduzierte Zufuhr", "bei
# erhöhten Umfängen"), and "Kürze" after "in" is
# the noun. The participles of the separable German verbs ("angepasst", "herabgesetzt") are not
# read: so the passive ("Die Zufuhr wird um 300 kcal angepasst") and the split imperative ("Passen
# Sie die Zufuhr um 300 kcal an") count as an intake, which fails safe. The zu-infinitives of the
# separable verbs are whole words only: "anzupassende" is an adjective.
# Decreases only: no increase, and none of the reply's other cut words ("less", "weniger",
# "deficit"), which the review would read as a change verb and so let an intake through.
KCAL_DECREASE_VERBS: tuple[str, ...] = (
    "reduce",
    "lower",
    "cut",
    "drop",
    "decrease",
    "go down",
    "fall by",
    "falls by",
    "trim",
)
KCAL_DECREASE_STEMS: tuple[str, ...] = (
    "zurückfahr",
    "herabsetz",
    "senk",
    "reduzier",
    "verringer",
    "kürz",
    "sinken",
)
KCAL_DECREASE_WORDS: tuple[str, ...] = ("zurückzufahren", "herabzusetzen")
KCAL_INCREASE_VERBS: tuple[str, ...] = ("raise", "increase", "rise", "go up", "boost")
KCAL_INCREASE_STEMS: tuple[str, ...] = ("erhöh", "steiger", "anheb")
# "Bring" goes either way, by the word after it ("bring ... up", "bring ... down"; the reply's
# REPLY_KCAL_BRING_UP_PATTERN and REPLY_KCAL_BRING_DOWN_PATTERN); "adjust" and "anpassen" name no
# direction at all, so a reply draft refuses them with a kcal change.
KCAL_BRING_VERBS: tuple[str, ...] = ("bring",)
KCAL_UNDIRECTED_VERBS: tuple[str, ...] = ("adjust",)
KCAL_UNDIRECTED_STEMS: tuple[str, ...] = ("anpass",)
KCAL_UNDIRECTED_WORDS: tuple[str, ...] = ("anzupassen",)
REVIEW_KCAL_CHANGE_VERBS: tuple[str, ...] = (
    *KCAL_INCREASE_VERBS,
    *KCAL_DECREASE_VERBS,
    *KCAL_BRING_VERBS,
    *KCAL_UNDIRECTED_VERBS,
)
REVIEW_KCAL_CHANGE_STEMS: tuple[str, ...] = (
    *KCAL_INCREASE_STEMS,
    *KCAL_DECREASE_STEMS,
    *KCAL_UNDIRECTED_STEMS,
)
REVIEW_KCAL_CHANGE_WORDS: tuple[str, ...] = (*KCAL_DECREASE_WORDS, *KCAL_UNDIRECTED_WORDS)
# The endings that make a word a form of a German change verb: the infinitive ("senken",
# "verringern"), the present ("senke", "senkst", "senkt"), the past ("senkte", "senkten") and the
# noun ("Senkung", "Senkungen"), which always names a change. The inflected participles ("-ter",
# "-tes", "-tem") are adjectives only.
REVIEW_KCAL_GERMAN_ENDINGS: tuple[str, ...] = (
    "",
    "e",
    "en",
    "n",
    "st",
    "est",
    "t",
    "et",
    "te",
    "ten",
    "test",
    "tet",
    "ung",
    "ungen",
)
# The past-tense endings that are also an adjective's, read as an adjective right after one of
# REVIEW_KCAL_GERMAN_BEFORE_ADJECTIVE (an article, a possessive or a preposition): "Sie erhöhte
# die Zufuhr" is a change, "die erhöhte Zufuhr" and "bei erhöhten Umfängen" are not. An adjective
# after an adverb ("eine leicht erhöhte Zufuhr") still reads as a past tense (a known limit).
REVIEW_KCAL_GERMAN_ADJECTIVE_ENDINGS: tuple[str, ...] = ("te", "ten")
REVIEW_KCAL_GERMAN_BEFORE_ADJECTIVE: tuple[str, ...] = (
    "der",
    "die",
    "das",
    "den",
    "dem",
    "des",
    "ein",
    "eine",
    "einer",
    "einen",
    "einem",
    "eines",
    "kein",
    "keine",
    "keiner",
    "keinen",
    "keinem",
    "keines",
    "diese",
    "dieser",
    "diesen",
    "diesem",
    "dieses",
    "jede",
    "jeder",
    "jeden",
    "jedem",
    "jedes",
    "ihre",
    "ihrer",
    "ihren",
    "ihrem",
    "ihres",
    "deine",
    "deiner",
    "deinen",
    "deinem",
    "deines",
    "seine",
    "seiner",
    "seinen",
    "seinem",
    "seines",
    "meine",
    "meiner",
    "meinen",
    "meinem",
    "meines",
    "unsere",
    "unserer",
    "unseren",
    "unserem",
    "unseres",
    "eure",
    "eurer",
    "euren",
    "eurem",
    "eures",
    "bei",
    "beim",
    "mit",
    "nach",
    "von",
    "vom",
    "zu",
    "zum",
    "zur",
    "aus",
    "für",
    "an",
    "am",
    "auf",
    "in",
    "im",
    "unter",
    "vor",
    "über",
    "durch",
    "gegen",
    "ohne",
    "seit",
    "trotz",
    "wegen",
)
# "Kürze" after "in" is the noun ("in Kürze", soon), not the verb "kürzen".
REVIEW_KCAL_GERMAN_NOT_A_VERB: tuple[tuple[str, str], ...] = (("in", "kürze"),)
# An amount added to the intake, read as a change by the weekly review only (a reply draft keeps
# it an intake), needs the verb itself right before the figure (after an approximate word, and
# "extra" or "additional", maybe after "an" or "another", if any): "add about 441 kcal", "add an
# extra 300 kcal". "Extra", "additional" or "zusätzlich" alone are not enough, as the verb
# that goes with them may be a cut no list holds ("remove an extra 900 kcal", "sparen Sie
# zusätzlich 900 kcal ein"); German has no such verb before the figure, so a German addition is
# written as a change ("um 300 kcal erhöhen", "300 kcal mehr"). The words are whole words, so
# "added" in "1,000 kcal with added sugar" is not one.
REVIEW_KCAL_ADDED_BEFORE: tuple[str, ...] = ("add", "adding")
REVIEW_KCAL_ADDED_FILLERS: tuple[str, ...] = ("extra", "additional")
# Counted only before a filler: alone, "an" is an article ("adding an 800 kcal a day diet").
REVIEW_KCAL_ADDED_ARTICLES: tuple[str, ...] = ("an", "another")
# And it is an amount added only when the sentence names no decrease (REPLY_KCAL_DECREASE_PATTERN
# or a verb of the KCAL_DECREASE_* lists) and the figure's unit ends the sentence (".", "!", "?",
# ";" or the end of the text) or is followed by one of these words: how often, where or as what
# the amount goes. Anything else ("an extra 800 kcal day", "800 kcal, low-carb day",
# "800-kcal-Tag") leaves the figure an intake, which fails safe; so does an addition in a sentence
# that names a deficit (a known limit).
REVIEW_KCAL_ADDED_AFTER: tuple[str, ...] = (
    "a",
    "per",
    "each",
    "every",
    "daily",
    "on",
    "to",
    "from",
    "at",
    "in",
    "with",
    "of",
    "for",
    "over",
    "through",
    "as",
    "/day",
    "/d",
)
# A metric is also allowed with its decimals cut ("about 440 kcal" for 440.8) only from this
# size up: below it the cut changes a value too much ("lost 1 kg" for a change of 1.8 kg).
REVIEW_TRUNCATED_METRIC_MIN = 100
REVIEW_KCAL_SIGNS: tuple[str, ...] = ("+", "-", "−", "±")
REVIEW_KCAL_APPROXIMATE: tuple[str, ...] = (
    "about",
    "around",
    "roughly",
    "approximately",
    "some",
    "etwa",
    "rund",
    "ungefähr",
    "ca.",
    "circa",
)
REVIEW_KCAL_CHANGE_AFTER: tuple[str, ...] = (
    "deficit",
    "surplus",
    "less",
    "more",
    "fewer",
    "lower",
    "higher",
    "defizit",
    "überschuss",
    "weniger",
    "mehr",
    # "an 800 kcal gap". "800 kcal below the target", "short of" and "unter" are not changes: they
    # also read as an intake ("1,000 kcal under supervision", "unter der Woche"), and every attempt
    # to tell the two apart by the words around them left a hole, so they are left out (an intake
    # fails safe); the prompt asks for a gap as a change ("raise intake by ...") or as
    # percent_of_target.
    "gap",
)
