"""Tests for src/i18n/: both languages complete, the locale mapping, numbers, message codes."""

import ast
import re
import string
from decimal import Decimal
from pathlib import Path
from typing import get_args

import pytest

from src import chat, config, guard, guardrails, i18n, llm, profile, units, usage
from src.i18n import core as i18n_core
from src.rag import sources, store
from src.tools import food, meal_plan, registry

# --- Every key in both languages (AC 1) -----------------------------------------------------------


def _placeholders(text: str) -> set[str]:
    """Return the names of a text's {placeholders}."""
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_every_key_exists_in_both_languages():
    """A key in one language but not the other fails the test."""
    assert set(i18n.TEXT["en"]) == set(i18n.TEXT["de"])


# --- The package's page modules (T10.8) -----------------------------------------------------------

I18N = Path(__file__).resolve().parent.parent / "src" / "i18n"


def _dict_keys(path: Path, name: str) -> list[str]:
    """Return the keys written in a module's dict literal `name`, repeats included."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == name:
            return [key.value for key in node.value.keys]
    raise AssertionError(f"{path.name} has no {name} dict")


def test_every_page_module_is_loaded():
    """Every module but core holds texts, and every one of them is in i18n.PAGES."""
    modules = {path.stem for path in I18N.glob("*.py")} - {"__init__", "core"}
    assert {page.__name__.rsplit(".", 1)[1] for page in i18n.PAGES} == modules


@pytest.mark.parametrize("language", ["EN", "DE"])
def test_every_key_is_defined_once_across_the_modules(language):
    """A key is written once in all the page modules: a repeat would silently replace a text."""
    written = [key for page in i18n.PAGES for key in _dict_keys(Path(page.__file__), language)]
    repeated = sorted({key for key in written if written.count(key) > 1})
    assert repeated == []
    assert set(written) == set(i18n.TEXT[language.lower()])


def test_the_german_texts_call_a_coach_s_clients_klienten():
    """One word for a client in German: "Klient", never "Kunde" (T11.55, finding B19)."""
    found = sorted(key for key, text in i18n.TEXT["de"].items() if re.search(r"Kund(e|in)", text))
    assert found == []


@pytest.mark.parametrize("page", i18n.PAGES, ids=lambda page: page.__name__)
def test_each_page_has_the_same_keys_in_both_languages(page):
    """A page module's English and German dicts have the same keys."""
    assert set(page.EN) == set(page.DE)


def test_add_texts_refuses_a_repeated_key_and_a_language_missing(monkeypatch):
    """add_texts() refuses a key another page defined, and a page whose languages differ."""
    monkeypatch.setattr(i18n_core, "TEXT", {"en": {"a.b": "A"}, "de": {"a.b": "A"}})
    with pytest.raises(ValueError, match="already defined"):
        i18n_core.add_texts("page", {"a.b": "X"}, {"a.b": "X"})
    with pytest.raises(ValueError, match="keys differ"):
        i18n_core.add_texts("page", {"c.d": "C"}, {})
    i18n_core.add_texts("page", {"c.d": "C"}, {"c.d": "C"})
    assert i18n_core.TEXT["en"] == {"a.b": "A", "c.d": "C"}


@pytest.mark.parametrize(
    ("language", "named"),
    [("en", "the food and weights I log on Today"), ("de", "die ich unter Heute eintrage")],
)
def test_the_first_saves_opt_in_names_the_diary(language, named):
    """The tick the Today page waits for says the food and weights logged there are stored too."""
    assert named in i18n.t("profile.opt_in", language)


@pytest.mark.parametrize(
    ("key", "language", "named"),
    [
        ("profile.opt_in", "en", "the workouts I log on Workouts"),
        ("profile.opt_in", "de", "die Trainingseinheiten, die ich unter Training eintrage"),
        ("profile.note_gymer", "en", "the workouts you log on Workouts"),
        ("profile.note_gymer", "de", "die Trainingseinheiten, die Sie unter Training eintragen"),
        ("start.text", "en", "workouts"),
        ("start.text", "de", "Trainingseinheiten"),
    ],
)
def test_the_consent_and_privacy_texts_name_the_workouts(key, language, named):
    """The tick, the gymer's note and the start page say workouts are stored too (T9.14)."""
    assert named in i18n.t(key, language)


@pytest.mark.parametrize("key", sorted(i18n.TEXT["en"]))
def test_each_text_is_filled_and_has_the_same_placeholders_in_both_languages(key):
    """No text is empty, and both languages fill the same {placeholders}."""
    english, german = i18n.TEXT["en"][key], i18n.TEXT["de"][key]
    assert english.strip() and german.strip()
    assert _placeholders(english) == _placeholders(german), key


# What the disclaimer, the About text and the not-covered message must say, by language (PRD
# guardrails, AC-41; T9.20), and the intro, the chat invitation and the placeholder (T9.11a).
SCOPE_NOTES = {
    "en": {
        "app.intro": ["nutrition and resistance training principles"],
        "ask.invitation": ["nutrition or resistance training principles"],
        "ask.placeholder": ["nutrition or training principles"],
        "app.disclaimer": [
            "coach",
            "physiotherapist",
            "training principles from research",
            "does not write training programs",
            "generated by an AI model",
            "check them against the sources",
        ],
        "about.scope": [
            "training principles",
            "does not write training programs",
            "coach",
            "doctor",
            "physiotherapist",
        ],
        "about.ai": ["generated by an AI model", "check them against the cited sources"],
        "answer.no_sources": ["resistance training principles"],
    },
    "de": {
        "app.intro": ["Ernährung und Trainingsprinzipien"],
        "ask.invitation": ["Ernährung oder zu Trainingsprinzipien"],
        "ask.placeholder": ["Ernährung oder Trainingsprinzipien"],
        "app.disclaimer": [
            "Coaching",
            "Physiotherapie",
            "Trainingsprinzipien aus der Forschung",
            "keine Trainingspläne",
            "KI-Modell",
            "Prüfen Sie sie anhand der Quellen",
        ],
        "about.scope": [
            "Krafttrainings",
            "keine Trainingspläne",
            "Coaching",
            "ärztliche",
            "physiotherapeutische",
        ],
        "about.ai": ["KI-Modell", "Prüfen Sie sie anhand der zitierten Quellen"],
        "answer.no_sources": ["Grundsätzen des Krafttrainings"],
    },
}


@pytest.mark.parametrize("lang", ["en", "de"])
def test_the_scope_texts_name_training_principles_and_limits(lang):
    """The scope texts name training principles; the disclaimer and About text name the limits."""
    missing = [
        (key, phrase)
        for key, phrases in SCOPE_NOTES[lang].items()
        for phrase in phrases
        if phrase not in i18n.t(key, lang)
    ]
    assert missing == []


def test_the_german_texts_use_the_formal_sie():
    """German speaks to the user as "Sie", never "du" (docs/UI_DESIGN.md)."""
    informal = re.compile(r"\b(?:du|dich|dir|dein\w*)\b", re.IGNORECASE)
    assert not [key for key, text in i18n.TEXT["de"].items() if informal.search(text)]


# --- Numbers (owner's choice: German marks in German) ---------------------------------------------


@pytest.mark.parametrize(
    ("value", "english", "german"),
    [
        (2500, "2,500", "2.500"),
        (1234567, "1,234,567", "1.234.567"),
        (55.6, "55.6", "55,6"),
        (3035.0, "3,035", "3.035"),
        (0, "0", "0"),
    ],
)
def test_numbers_get_the_language_s_thousands_and_decimal_marks(value, english, german):
    """English writes 2,500.5, German 2.500,5."""
    assert i18n.number(value, "en") == english
    assert i18n.number(value, "de") == german


@pytest.mark.parametrize(("lang", "expected"), [("en", "20%"), ("de", "20 %")])
def test_a_percentage_is_written_as_the_language_writes_it(lang, expected):
    """English writes "20%", German "20 %"; the app and the PDF share this (T7.2)."""
    assert i18n.percent(20, lang) == expected


def test_plain_numbers_have_no_thousands_marks():
    """Limits and ages are written without marks; German uses the decimal comma."""
    assert i18n.plain(2000, "en") == i18n.plain(2000, "de") == "2000"
    assert (i18n.plain(1.9, "en"), i18n.plain(1.9, "de")) == ("1.9", "1,9")


def test_t_fills_numbers_in_the_language_s_style():
    """Numbers passed to t() are shown with the language's decimal mark."""
    assert i18n.t("food.matched", "en", grams=12.5) == "Matched USDA food, 12.5 g:"
    assert i18n.t("food.matched", "de", grams=12.5) == "Gefundenes USDA-Lebensmittel, 12,5 g:"


def test_the_units_show_german_decimals_and_keep_english_by_default():
    """Weights and grams per body weight use the decimal comma in German only."""
    assert units.format_weight(80.5, "metric") == "80.5 kg"
    assert units.format_weight(80.5, "metric", "de") == "80,5 kg"
    assert units.format_per_body_weight(1.94, "metric", "de") == "1,9 g/kg"


# --- English is the same as the modules' own texts (model, PDF, guard) ----------------------------


def test_the_english_labels_are_the_ones_the_model_and_the_pdf_get():
    """Profile, unit, status, tier, topic and tool labels match their modules."""
    labels = [
        ("goal", profile.GOAL_LABELS),
        ("sex", profile.SEX_LABELS),
        ("activity", profile.ACTIVITY_LABELS),
        ("status", config.STATUS_LABELS),
        ("tier", config.EVIDENCE_TIER_LABELS),
        ("correction", config.CORRECTION_LABELS),
    ]
    for prefix, mapping in labels:
        for value, label in mapping.items():
            assert i18n.t(f"{prefix}.{value}", "en") == label, (prefix, value)
    assert i18n.t("tier.unknown", "en") == config.UNKNOWN_TIER_LABEL
    for name, title in registry.TOOL_TITLES.items():
        assert i18n.t(f"tool.title.{name or 'none'}", "en") == title
    for step in chat.Step:
        assert i18n.t(f"step.{step.name.lower()}", "en") == step.value
    assert i18n.t("about.changes", "en") == sources.ARTICLE_CHANGES_NOTE


def test_the_english_guard_and_guardrail_messages_match_the_guard():
    """Each guard code gives the guard's own English message."""
    assert i18n.t("guard.empty", "en") == guard.EMPTY_MESSAGE
    assert i18n.t("guard.too_long", "en") == guard.TOO_LONG_MESSAGE
    assert i18n.t("guard.injection", "en") == guard.INJECTION_MESSAGE
    assert i18n.t("guard.rate_window", "en", seconds=7) == guard.RATE_WINDOW_MESSAGE.format(
        seconds=7
    )
    assert i18n.t("guard.rate_session", "en", limit=50) == guard.RATE_SESSION_MESSAGE.format(
        limit=50
    )
    for concern, message in guardrails.MESSAGES.items():
        assert i18n.t(f"guardrail.{concern.value}", "en") == message


def _subclasses(cls: type) -> list[type]:
    """Return a class and all its subclasses."""
    return [cls, *(sub for child in cls.__subclasses__() for sub in _subclasses(child))]


def test_every_model_error_has_a_code_with_its_english_message():
    """Each LLMError (ToolLoopError too) names a key whose English is its user message."""
    for error in _subclasses(llm.LLMError):
        assert i18n.t(error.code, "en") == error.user_message, error.__name__
        assert error.code in i18n.TEXT["de"]


@pytest.mark.parametrize(
    "reason", [store._MISSING, store.UNREADABLE, store._EMPTY, store._OTHER_MODEL]
)
def test_every_index_error_has_a_code_with_its_english_message(reason):
    """A missing, unreadable, empty or other-model index names a key with the same English."""
    error = store.IndexNotReadyError(reason)
    assert i18n.t(error.code, "en") == str(error)


def test_the_other_fixed_messages_match_their_english():
    """The "not covered", key and prompt messages are the ones in config."""
    assert i18n.t("answer.no_sources", "en") == config.NO_SOURCES_MESSAGE
    assert i18n.t("key.missing", "en") == config.MISSING_KEY_MESSAGE
    assert i18n.t("key.secrets_file", "en") == config.SECRETS_FILE_MESSAGE
    assert i18n.t("prompt.answer_missing", "en") == config.PROMPT_MISSING_MESSAGE
    assert i18n.t("prompt.query_missing", "en") == config.QUERY_PROMPT_MISSING_MESSAGE


def test_every_guard_rejection_has_a_code_in_both_languages():
    """The guard's codes (one per rejection, one per guardrail) all have a text."""
    codes = {f"guard.{reason.value}" for reason in guard.Rejection} - {"guard.guardrail"}
    codes |= {f"guardrail.{concern.value}" for concern in guardrails.Concern}
    for lang in i18n.LANGUAGES:
        assert codes <= set(i18n.TEXT[lang])


def test_a_rejection_carries_its_code_and_numbers():
    """A rate-limited message keeps the seconds to wait for the UI's own language."""
    limiter = guard.RateLimiter(per_window=1, clock=lambda: 0.0)
    assert guard.check_message("Protein per day?", limiter).allowed
    result = guard.check_message("Protein per day?", limiter)
    assert result.code == "guard.rate_window"
    assert i18n.t(result.code, "de", **result.params).startswith("Sie senden Fragen zu schnell.")
    redirect = guard.check_message("Ich bin schwanger, wie viel Protein?", limiter)
    assert redirect.code == "guardrail.pregnancy"


def test_profile_problems_have_their_english_and_german_messages():
    """ProfileError keeps the English messages and gives them in German too."""
    with pytest.raises(profile.ProfileError) as caught:
        profile.build_profile(
            units_system="metric",
            weight=10,
            height_cm=None,
            age=12,
            sex=None,
            activity=None,
            goal=None,
        )
    error = caught.value
    assert error.messages[0] == "Weight must be between 30 and 300 kg."
    german = error.messages_in("de")
    assert german[0] == "Das Gewicht muss zwischen 30 und 300 kg liegen."
    # Weight, height, age, sex, activity and goal: one problem each.
    assert len(german) == len(error.messages) == 6


# --- German formats of costs, tokens and the meal plan (owner's choice) ---------------------------


@pytest.mark.parametrize(
    ("cost", "english", "german"),
    [
        (None, "price unknown", "Preis unbekannt"),
        (Decimal("0"), "$0", "0 $"),
        (Decimal("0.00004"), "<$0.0001", "<0,0001 $"),
        (Decimal("0.0012"), "$0.0012", "0,0012 $"),
        (Decimal("12.34567"), "$12.3457", "12,3457 $"),
    ],
)
def test_costs_are_written_the_language_s_way(cost, english, german):
    """English puts the dollar first with a decimal point, German last with a decimal comma."""
    assert usage.format_cost(cost) == english
    assert usage.format_cost(cost, "de") == german


def test_token_counts_and_the_session_line_in_german():
    """Thousands marks, the noun and the unknown part of a session's cost are German."""
    assert usage.format_tokens(1234, "de") == "1.234 Token"
    assert usage.format_tokens(1, "en") == "1 token"
    session = usage.SessionUsage(tokens=3700, cost=Decimal("0.0074"), partial=True)
    assert usage.format_session(session, "de") == "3.700 Token · 0,0074 $ + Preis unbekannt"


def _check(**fields) -> meal_plan.NutrientCheck:
    """Return a meal plan's check of one nutrient with these fields."""
    base = {"nutrient": "kcal", "unit": "kcal", "plan_total": 1800, "target": 2000, "gap": 200}
    return meal_plan.NutrientCheck(**(base | fields))


def test_the_meal_plan_cells_in_german():
    """The plan's differences, ranges and food rows use German words and marks."""
    assert meal_plan.difference_text(_check(), "de") == "200 kcal unter dem Ziel"
    assert meal_plan.difference_text(_check(gap=-1250), "de") == "1.250 kcal über dem Ziel"
    within = _check(target_range=(1600, 2000), range_position="within")
    assert meal_plan.range_text(within, "de") == "Im Bereich 1.600-2.000 kcal"
    assert meal_plan.range_text(within) == "Within 1,600-2,000 kcal"
    item = meal_plan.MealItem(requested="Haferflocken", grams=80.5, status="not_found")
    assert meal_plan.food_row(item, "de")[1:3] == ["Nicht gefunden", "80,5 g"]
    assert meal_plan.food_columns("de")[0] == "Angefragtes Lebensmittel"
    assert meal_plan.FOOD_COLUMNS[0] == "Food asked"


def test_every_unit_system_activity_level_and_topic_has_its_labels():
    """The form's and the filters' values each have a label in both languages."""
    values = [
        ("units", units.UNIT_SYSTEMS),
        ("activity_short", get_args(profile.ActivityLevel)),
        ("topic", config.TOPICS),
    ]
    for lang in i18n.LANGUAGES:
        for prefix, options in values:
            assert {f"{prefix}.{value}" for value in options} <= set(i18n.TEXT[lang])


def test_the_food_tab_s_english_messages_are_the_lookup_s():
    """The Food lookup tab's English messages are the lookup's own texts (English unchanged)."""
    table = [
        food.Food(
            fdc_id=1,
            description="Oats",
            kcal=389,
            protein_g=16.9,
            carbohydrate_g=66.3,
            fat_g=6.9,
            fiber_g=10.6,
        )
    ]
    invalid = registry.run_chosen_food_lookup("", 0, table)
    assert i18n.t("food.tab.invalid", "en") == invalid.message
    assert i18n.t("food.tab.error", "en") == config.TOOL_FAILED_MESSAGE


def test_the_german_invalid_food_message_names_the_configured_limits():
    """The German invalid text spells out the grams limits, so it must follow the config."""
    text = i18n.t("food.tab.invalid", "de")
    assert f"{config.FOOD_MIN_GRAMS:g}".replace(".", ",") in text
    assert str(config.FOOD_MAX_GRAMS) in text


# --- The training views report facts only (T9.14) -------------------------------------------------

# The texts of the Workouts page and its tables: every key under these prefixes, the page's title
# and the exercise names (T9.15's training views add their keys under "workouts." too).
TRAINING_PREFIXES = ("workouts.", "muscle.")
TRAINING_KEYS = ("page.workouts", "my_data.col.volume")


def advice_pattern(words: tuple[str, ...]) -> re.Pattern[str]:
    """Return a pattern for config's advice words: whole words or phrases, "x*" for a prefix."""
    parts = [
        re.escape(word[:-1]) + r"\w*" if word.endswith("*") else re.escape(word) for word in words
    ]
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b", re.IGNORECASE)


def training_texts(lang: i18n.Language) -> dict[str, str]:
    """Return every text the training views show in a language, by its key or exercise ID."""
    from src import exercises

    found = {
        key: text
        for key, text in i18n.TEXT[lang].items()
        if key.startswith(TRAINING_PREFIXES) or key in TRAINING_KEYS
    }
    found.update({f"exercise.{item.id}": item.name[lang] for item in exercises.exercises()})
    return found


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_the_training_views_give_no_advice(lang):
    """No workout text, table label or exercise name holds an advice word from config."""
    pattern = advice_pattern(config.TRAINING_ADVICE_WORDS[lang])
    texts = training_texts(lang)
    assert len(texts) > 50  # the page's texts and the exercise list are really scanned
    assert {key: text for key, text in texts.items() if pattern.search(text)} == {}


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("en", "You should add 2.5 kg next week."),
        ("en", "We recommend fewer sets."),
        ("en", "Try to increase the weight."),
        ("en", "Your volume is too low; aim for 10 sets."),
        ("en", "Better: rest longer."),
        ("de", "Sie sollten mehr Sätze machen."),
        ("de", "Wir empfehlen eine Pause."),
        ("de", "Das ist zu wenig Volumen."),
        ("de", "Erhöhen Sie das Gewicht."),
        ("de", "Sie muss mehr trainieren."),
        ("de", "Das braucht eine Pause."),
        ("de", "Steigern Sie die Last."),
        ("de", "Sie sollen mehr Sätze machen."),
        ("de", "Die App empfiehlt eine Pause."),
        ("de", "Ihr Coach rät zu mehr Sätzen."),
        ("en", "Our advice: add a set."),
    ],
)
def test_the_advice_scan_catches_advice(lang, text):
    """A planted piece of advice in either language is caught, so the scan can fail."""
    assert advice_pattern(config.TRAINING_ADVICE_WORDS[lang]).search(text)


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("en", "Sessions: 3 · Sets: 6 · Volume: 2,310 kg"),
        ("en", "Remove the last set"),
        ("en", "Top weight"),
        ("de", "Einheiten: 3 · Sätze: 6 · Volumen: 2.310 kg"),
        ("de", "Höchstes Gewicht"),
    ],
)
def test_the_advice_scan_lets_facts_through(lang, text):
    """Plain facts and labels are not taken for advice."""
    assert not advice_pattern(config.TRAINING_ADVICE_WORDS[lang]).search(text)
