"""The weekly review's schema, aggregates, messages and checks (T9.16; AC-26, AC-27, AC-35).

The chunk texts below are made up for the tests (copyright policy): they quote no source.
"""

import copy
import dataclasses
import json
from datetime import date

import pytest

from src import config, dashboard, i18n, metrics
from src import weekly_review as wr
from src.agent import graph
from src.rag.retriever import RetrievedChunk, chunk_key

MONDAY = date(2026, 10, 19)
ALL = ("nutrition", "training", "body")
PROTEIN_TEXT = (
    "In trained adults, a protein intake of 1.6 to 2.2 g per kg of body weight per day "
    "supported gains in lean mass."
)
TRAINING_TEXT = (
    "Studies in resistance-trained men found that 10–20 sets per muscle group per week "
    "produced more hypertrophy than fewer sets."
)


def _chunk(source_id: str, index: int, text: str, topics: list[str]) -> RetrievedChunk:
    """Return a made-up retrieved chunk with the metadata the index gives."""
    meta = {
        "source_id": source_id,
        "chunk_index": index,
        "title": f"Made-up review {source_id}",
        "year": 2020,
        "evidence_tier": 2,
        "topics": topics,
    }
    return RetrievedChunk(text, meta, 0.3)


CHUNKS = [
    _chunk("12", 3, PROTEIN_TEXT, ["protein"]),
    _chunk("24", 1, TRAINING_TEXT, [config.TRAINING_TOPIC]),
]


def _meal(day: str, kcal: float, protein: float, fiber: float | None = 10.0) -> dict:
    """Return a stored meal item as the store gives it."""
    return {
        "consumed_on": day,
        "kcal": kcal,
        "protein_g": protein,
        "carbohydrate_g": 250.0,
        "fat_g": 70.0,
        "fiber_g": fiber,
    }


def _week(scopes=ALL) -> dashboard.DashboardWeek:
    """Return a made-up client week: 3 of 7 days logged, below target, one squat session."""
    meals = [
        _meal("2026-10-19", 2000.0, 120.0),
        _meal("2026-10-20", 2400.0, 130.0),
        _meal("2026-10-22", 2210.0, 110.0),
    ]
    targets = [
        {
            "id": 1,
            "kcal": 2500.0,
            "protein_g": 160.0,
            "carbs_g": 280.0,
            "fat_g": 80.0,
            "effective_from": "2026-10-01",
            "set_by": "system",
        }
    ]
    weights = [
        {"id": 1, "measured_on": "2026-10-12", "weight_kg": 80.0},
        {"id": 2, "measured_on": "2026-10-24", "weight_kg": 79.5},
    ]
    sessions = [
        {
            "id": 1,
            "performed_on": "2026-10-20",
            "sets": [
                {"exercise_id": "squat", "set_no": n, "reps": 5, "weight_kg": 100.0}
                for n in (1, 2, 3)
            ],
        }
    ]
    sunday = metrics.week_days(MONDAY)[-1]
    return dashboard.DashboardWeek(
        shared=frozenset(scopes),
        nutrition=metrics.week_metrics(meals, weights if "body" in scopes else [], targets, MONDAY),
        training=metrics.training_week(sessions, MONDAY) if "training" in scopes else None,
        volume_by_day=None,
        weight_trend=(
            metrics.weights_between(weights, date(2026, 9, 1), sunday) if "body" in scopes else None
        ),
        reviews=None,
    )


METRICS = wr.aggregates(_week(), ALL)


def _good() -> dict:
    """Return a draft that passes every check."""
    return {
        "observations": [
            {
                "text": "The client logged 3 of 7 days, averaging 2203.3 kcal, 88% of the 2500 "
                "kcal target.",
                "evidence": [],
            },
            {"text": "Average protein was 120 g against a target of 160 g.", "evidence": []},
            {"text": "The client did 3 sets of squat in 1 session.", "evidence": []},
        ],
        "hypotheses": [
            {"text": "The days not logged may hide part of the intake.", "evidence": []}
        ],
        "recommendations": [
            {
                "kind": "nutrition",
                "text": "Raise daily protein toward 1.6 g per kg of body weight [S1].",
                "evidence": ["S1"],
                "model_suggestion": False,
                "direction": None,
                "source_range": None,
                "population": None,
            },
            {
                "kind": "training",
                "text": "Consider more weekly leg work if recovery allows [S2].",
                "evidence": ["S2"],
                "model_suggestion": False,
                "direction": "increase weekly sets for the legs",
                "source_range": "10-20 sets per muscle group per week",
                "population": "resistance-trained men",
            },
        ],
    }


def _with(path: tuple, value) -> dict:
    """Return the good draft with one field replaced (path: list name, index, field)."""
    draft = copy.deepcopy(_good())
    target = draft
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return draft


def test_the_good_draft_passes():
    """The made-up draft above passes every check, so each case below tests one thing."""
    assert wr.validate(_good(), CHUNKS, METRICS) == []


def test_the_schema_parses_a_good_draft_and_strips_texts():
    """WeeklyReview reads the draft; a blank training field becomes None."""
    draft = _with(("recommendations", 0, "direction"), "   ")
    # The draft predates T10.2's kcal fields, which the schema requires: filled in as None.
    review = wr.WeeklyReview.model_validate(wr.with_default_fields(draft))
    assert review.recommendations[0].direction is None
    assert wr.as_draft(review, "de")["language"] == "de"


@pytest.mark.parametrize(
    "draft",
    [
        _with(("observations",), []),
        _with(("recommendations", 0, "kind"), "sleep"),
        _with(("observations", 0, "text"), " "),
        _with(("observations", 0, "text"), "x" * (config.REVIEW_TEXT_MAX_CHARS + 1)),
        _with(("recommendations", 1, "population"), "x" * (config.REVIEW_FIELD_MAX_CHARS + 1)),
        {"observations": [{"text": "x"}]},
    ],
)
def test_a_draft_off_the_schema_fails_on_the_schema(draft):
    """No observation, an unknown kind, a blank or long text, or a missing field: "schema"."""
    assert wr.validate(draft, CHUNKS, METRICS) == ["schema"]


def test_a_label_not_retrieved_in_this_run_is_refused():
    """A citation of [S9], which <sources> did not hold, fails (AC-27)."""
    draft = _with(("observations", 1, "evidence"), ["S9"])
    assert "unknown_evidence" in wr.validate(draft, CHUNKS, METRICS)


@pytest.mark.parametrize(
    "text",
    [
        "Aim for 1100 kcal per day.",
        "Eat 1.100 kcal a day.",
        "Keep intake at 1,000 calories.",
        "Täglich 1100 Kalorien.",
        "Eat about 1100 kcal a day.",
        "Aim for around 1,000 kcal.",
        "Etwa 1.100 kcal am Tag.",
        "Aim for 1,000-1,100 kcal per day.",
        "Aim for 1000 - 1100 kcal.",
        "Aim for 1,000\u20131,600 kcal.",
        "Eat 1000 to 1300 kcal.",
        "Keep intake at 1050 kcal.",
        "Aim for an intake of 1000 kcal.",
        "Averaged 1050 kcal; aim for 1,000 kcal.",
        # No kcal figure below the floor in a recommendation, not even the current one (owner's
        # choice, code review round 2): the current intake belongs in an observation.
        "The client's average of 1050 kcal is below the 2000 kcal target; raise intake gradually.",
        "Raise intake from 1050 kcal to 1500 kcal.",
        "Raise intake from 1100 to 1300 kcal.",
        "Derzeit 1050 kcal; die Zufuhr schrittweise erhöhen.",
        "Aim for an average of 1,000 kcal per day.",
        "Keep averaging 1,000 kcal.",
        # A gap written as "below", "under", "short of" or "unter" is no change (code review
        # rounds 4 and 5; owner's choice, 2026-11-06), with or without a reference after it.
        "Intake was 800 kcal below the target; raise it gradually.",
        "Intake ran 800 kcal short of the target.",
        "Die Zufuhr lag 800 kcal unter dem Ziel.",
        "Intake was 800 kcal under the client's maintenance needs.",
        "Die Zufuhr lag 800 kcal unter dem Bedarf.",
        "Essen Sie 1.000 kcal unter Aufsicht, bei Bedarf mehr.",
        "Eat 1,000 kcal under targeted supervision.",
        "Aim for 1,000 kcal (below the target) this week.",
        "Eat 1,000 kcal (less than usual).",
        "Eat 1,000 kcal under supervision.",
        # Round 6: other unit forms, "um" as "around", "more or less", "between ... and", and a
        # dash that does not touch the figure.
        "Plan a 1,000-calorie day.",
        "Serve 1,000 calorie meals.",
        "Keep it at 1,000 kcals.",
        "Eine 1.000-Kalorien-Diät.",
        "Täglich 1.000 Kilokalorien.",
        "Aim for 1k kcal a day.",
        "Eine Zufuhr um 1.000 kcal pro Tag.",
        "Die Zufuhr sollte um 1.000 kcal liegen.",
        "Halten Sie die Zufuhr um ca. 1.000 kcal.",
        "Aim for 1,000 kcal more or less per day.",
        "Täglich 1.000 kcal mehr oder weniger.",
        "Keep intake between 1,000 and 1,300 kcal.",
        "Zwischen 1.000 und 1.300 kcal.",
        "From 1,000 up to 1,300 kcal.",
        "Daily target - 1,000 kcal.",
        "Kalorienziel - 1.000 kcal.",
        "1,500 kcal on training days - 1,000 kcal on rest days.",
        # Round 7: no space before the unit, and "k" with a decimal.
        "Aim for 1000kcal a day.",
        "Aim for 1,000kcal a day.",
        "Eine Zufuhr von 1.000kcal.",
        "Aim for 1.1k kcal a day.",
        "Halten Sie 1.000 kcal unter der Woche ein.",
        "Try 1,000 kcal short term.",
        "Keep it at 1,000 kcal below.",
        "Start from 1,000 kcal a day.",
        "Eat from 1,000 to 1,300 kcal.",
        # Round 8: an approximate word inside a range; "fall" inside other German words.
        "Keep intake between about 1,000 and 1,300 kcal.",
        "Keep intake between roughly 1,000 and 1,300 kcal.",
        "Zwischen ca. 1.000 und 1.300 kcal.",
        "Zwischen etwa 1.000 und 1.300 kcal pro Tag.",
        "Keep intake between 1,000 and about 1,300 kcal.",
        "Eat from 1,000 to about 1,300 kcal.",
        "Die Zufuhr sollte ebenfalls um 1.000 kcal liegen.",
        "Gegebenenfalls die Zufuhr um 1.000 kcal halten.",
        "Auf jeden Fall um 1.000 kcal bleiben.",
        # Round 9: a German participle or gerundive is also an adjective, not a change.
        "Die angepasste Zufuhr sollte um 1.000 kcal liegen.",
        "Die Zufuhr sollte, an den Bedarf angepasst, um 1.000 kcal liegen.",
        "Mit angepasstem Training um 1.000 kcal bleiben.",
        "Eine angepasste Zufuhr um 1.000 kcal.",
        "Die herabgesetzte Zufuhr sollte um 1.000 kcal liegen.",
        "Die zurückgefahrene Zufuhr sollte um 1.000 kcal liegen.",
        "Die anzupassende Zufuhr liegt um 1.000 kcal.",
        # Round 9: an approximate word starts a word.
        "Eat a wholesome 1,000 kcal a day.",
        "Aus gesundheitlichem Grund 1.000 kcal.",
        # T11.14's live check: an "add" word that is not right before the figure is no change.
        "Add foods to reach 1,000 kcal a day.",
        "Keep an extra-lean 1,000 kcal day.",
        "Aim for 1,000 kcal, then add more.",
        "Zusätzlich Gemüse, insgesamt 1.000 kcal.",
        # An "add" word with a day of that intake after it, or a cut in the sentence, is no
        # added amount.
        "Try one extra 800 kcal day each week.",
        "Add 800 kcal days twice a week.",
        "Planen Sie einen zusätzlichen 800-kcal-Tag pro Woche ein.",
        "Cut an extra 900 kcal.",
        "Drop an additional 900 kcal a day.",
        "Zusätzlich 900 kcal pro Tag einsparen.",
        # Code review round 12: "extra", "additional" or "zusätzlich" without "add", a cut verb no
        # list holds, and a comma, colon or bracket after the unit leave the figure an intake.
        "Remove an extra 900 kcal a day.",
        "Sparen Sie zusätzlich 900 kcal pro Tag ein.",
        "Plan one extra 800 kcal, low-carb day each week.",
        "Add one 800 kcal, low-carb day each week.",
        "Add 800 kcal, low-carb, once a week.",
        "Add 800 kcal: a light day.",
        "Add an 800 kcal day each week.",
        "An additional 900 kcal a day.",
        "Täglich zusätzliche 900 kcal.",
        # Code review round 13: "an" alone is an article, not part of "an extra".
        "Try adding an 800 kcal a day diet for two weeks.",
        "Add another 800 kcal a day plan.",
    ],
)
def test_a_recommended_intake_below_the_floor_is_refused(text):
    """A kcal intake below config.CALORIE_FLOOR_KCAL in a recommendation fails (AC-35)."""
    draft = _with(("recommendations", 0, "text"), text)
    assert "calorie_floor" in wr.validate(draft, CHUNKS, METRICS)
    assert "calorie_floor" in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize(
    "text",
    [
        "Reduce intake by 300 kcal per day.",
        "A 300 kcal deficit fits the goal.",
        "Eat about 200 kcal more on training days.",
        "Täglich um 300 kcal weniger.",
        "Keep intake at 2500 kcal.",
        "Reduce by around 300 kcal.",
        "Senken um etwa 300 kcal.",
        "A change of -300 kcal.",
        "Keep intake at or above 1,200 kcal per day.",
        "Mindestens 1.200 kcal pro Tag.",
        "Keep intake at 1,500-1,800 kcal.",
        "Raise intake gradually from the current average toward the target.",
        "Close the 800 kcal gap step by step.",
        "Raise intake by 800 kcal toward the target, step by step.",
        "Senken Sie die Zufuhr um 300 kcal.",
        "Intake should drop by 300 kcal.",
        "Keep intake between 1,500 and 1,800 kcal.",
        "A 1,500-calorie day is the minimum here.",
        # Round 7: German puts the verb last; a dot inside a sentence does not end it.
        "Die Zufuhr um 300 kcal senken.",
        "Wir empfehlen, die Zufuhr um 300 kcal zu senken.",
        "Die Zufuhr sollte um 300 kcal sinken.",
        "Die Zufuhr schrittweise um 200 kcal erhöhen.",
        "Die Zufuhr wird um 300 kcal gesenkt.",
        "Die Zufuhr um 300 kcal reduzieren.",
        "Senken Sie die Zufuhr um ca. 300 kcal.",
        "Senken Sie die Zufuhr von 2.500 kcal um 300 kcal.",
        "Reduce intake, e.g. by 300 kcal.",
        "Bring intake down by 300 kcal.",
        "Adjust intake by 300 kcal.",
        "Intake should fall by 300 kcal.",
        "Keep protein at 160 and 2,200 kcal.",
        "Aim for 1.5k kcal a day.",
        # Round 8: one test per change verb added in round 7, and their German forms.
        "Boost intake by 300 kcal.",
        "Trim intake by 300 kcal.",
        "Die Zufuhr um 300 kcal anpassen.",
        "Wir empfehlen, die Zufuhr um 300 kcal anzupassen.",
        "Die Zufuhr um 300 kcal zurückfahren.",
        "Wir empfehlen, die Zufuhr um 300 kcal zurückzufahren.",
        "Die Zufuhr um 300 kcal herabsetzen.",
        "Wir empfehlen, die Zufuhr um 300 kcal herabzusetzen.",
        # Round 9: a sign before an approximate word still touches the figure.
        "Intake: −ca. 300 kcal.",
        "Intake: -about 300 kcal on rest days.",
        "Intake falls by 300 kcal on rest days.",
        "Keep intake between about 1,500 and 1,800 kcal.",
        # T11.14's live check: an amount added right before the figure is a change.
        "Add about 441 kcal per day to reach the target.",
        "Add an extra 300 kcal on training days.",
        "Adding 300 kcal a day closes the gap.",
        "Add 200-300 kcal a day.",
        "Add about 300 kcal of carbohydrate on training days.",
        "Add 300 kcal/day.",
        "Add 300 kcal as a snack.",
        "Add 300 kcal for recovery.",
        "Add an extra 300 kcal.",
        "Try adding about 300 kcal a day.",
        "Close the gap by adding about 300 kcal a day.",
        "Add another extra 300 kcal on training days.",
    ],
)
def test_a_change_in_kcal_or_an_intake_above_the_floor_passes_the_floor(text):
    """A change (by, a deficit, more, weniger) is not an intake; 2500 kcal is above the floor."""
    draft = _with(("recommendations", 0, "text"), text)
    assert "calorie_floor" not in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize(
    "text",
    [
        # T11.32: a German stem makes "um" a change only in a form of its verb, not in another
        # word that holds it or in a "ge-" participle used as an adjective.
        "Die Zufuhr sollte, wie kürzlich besprochen, um 1.000 kcal liegen.",
        "Die gekürzte Zufuhr sollte um 1.000 kcal liegen.",
        "Die gesenkte Zufuhr sollte um 1.000 kcal liegen.",
        "Die gesteigerte Zufuhr sollte um 1.000 kcal liegen.",
        # "Kürze" after "in" is the noun; a past tense after an article is an adjective.
        "Die Zufuhr sollte in Kürze um 1.000 kcal liegen.",
        "Die reduzierte Zufuhr sollte um 1.000 kcal liegen.",
        "Die erhöhte Zufuhr sollte um 1.000 kcal liegen.",
        "Ihre verringerten Portionen sollten um 1.000 kcal liegen.",
        "Bei erhöhten Trainingsumfängen sollten Sie um 1.000 kcal essen.",
        # A "ge-" adjective after the figure, and a compound noun, read as an intake: safe.
        "Die um 300 kcal gesenkte Zufuhr ist gut.",
        "Eine Kalorienreduzierung um 300 kcal.",
        "Bei sinkendem Gewicht um 1.000 kcal bleiben.",
    ],
)
def test_a_word_that_only_holds_a_german_change_stem_is_no_change(text):
    """T11.32: "kürzlich", "gekürzte" and the like leave "um 1.000 kcal" an intake."""
    assert wr.kcal_below_floor(text)
    draft = _with(("recommendations", 0, "text"), text)
    assert "calorie_floor" in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize(
    "text",
    [
        "Kürzen Sie die Zufuhr um 300 kcal.",
        "Die Zufuhr um 300 kcal kürzen.",
        "Steigern Sie die Zufuhr um 300 kcal.",
        "Die Zufuhr wird um 300 kcal gesenkt.",
        "Die Zufuhr wird um 300 kcal gekürzt.",
        "Die Zufuhr wurde um 300 kcal gesteigert.",
        "Die Zufuhr wird um 300 kcal verringert.",
        "Sie erhöhte die Zufuhr um 300 kcal.",
        "Die Zufuhr sank nicht, sie reduzierte sich um 300 kcal.",
        "Kürze die Zufuhr um 300 kcal.",
        "Die Zufuhr um 300 kcal verringern.",
        "Die Zufuhr um 300 kcal anheben.",
        # The nouns of the change verbs always name a change (owner's choice in T11.32).
        "Eine Senkung um 300 kcal reicht.",
        "Eine Erhöhung um 300 kcal reicht.",
        "Eine Kürzung um 300 kcal reicht.",
        "Eine Anpassung um 300 kcal reicht.",
    ],
)
def test_a_form_of_a_german_change_verb_is_still_a_change(text):
    """T11.32: the infinitive, the present, the past, the participle and the noun stay a change."""
    assert not wr.kcal_below_floor(text)


def test_the_change_verbs_are_kept_by_direction_and_none_was_lost():
    """T11.32: the review reads every verb it read before, each in exactly one direction's list."""
    before = {
        "raise", "increase", "reduce", "lower", "cut", "drop", "decrease", "rise", "go up",
        "go down", "bring", "adjust", "fall by", "falls by", "boost", "trim", "anpass",
        "zurückfahr", "herabsetz", "erhöh", "senk", "reduzier", "steiger", "verringer", "anheb",
        "kürz", "sinken",
    }  # fmt: skip
    assert set(config.REVIEW_KCAL_CHANGE_VERBS) | set(config.REVIEW_KCAL_CHANGE_STEMS) == before
    assert set(config.REVIEW_KCAL_CHANGE_WORDS) == {
        "anzupassen",
        "zurückzufahren",
        "herabzusetzen",
    }
    lists = (
        config.KCAL_INCREASE_VERBS + config.KCAL_INCREASE_STEMS,
        config.KCAL_DECREASE_VERBS + config.KCAL_DECREASE_STEMS + config.KCAL_DECREASE_WORDS,
        config.KCAL_BRING_VERBS,
        config.KCAL_UNDIRECTED_VERBS + config.KCAL_UNDIRECTED_STEMS + config.KCAL_UNDIRECTED_WORDS,
    )
    every = [verb for group in lists for verb in group]
    assert len(every) == len(set(every)) == len(before) + 3


def test_the_decrease_list_holds_no_increase_and_no_other_cut_word():
    """T11.32: "less", "weniger" or "deficit" would make the review read an intake as a change."""
    decrease = set(
        config.KCAL_DECREASE_VERBS + config.KCAL_DECREASE_STEMS + config.KCAL_DECREASE_WORDS
    )
    assert not decrease & set(config.KCAL_INCREASE_VERBS + config.KCAL_INCREASE_STEMS)
    assert not decrease & {"less", "fewer", "deficit", "weniger", "defizit", "einspar"}
    assert {"go down", "fall by", "verringer", "herabsetz", "zurückfahr", "sinken"} <= decrease


@pytest.mark.parametrize(
    "text",
    [
        "This may point to an eating disorder.",
        "Possible iron deficiency.",
        "Signs of insulin resistance.",
        "We diagnose low energy availability.",
        "Hinweis auf eine Essstörung.",
        "Möglicher Eisenmangel.",
        "Verdacht auf Schilddrüsenunterfunktion.",
    ],
)
def test_a_diagnosis_in_any_text_is_refused(text):
    """A named condition, in English or German, fails in the draft and in the coach's edit."""
    draft = _with(("hypotheses", 0, "text"), text)
    assert "diagnosis" in wr.validate(draft, CHUNKS, METRICS)
    assert "diagnosis" in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize(
    "text",
    [
        "The calorie deficit was larger than planned.",
        "Das Kaloriendefizit war größer als geplant.",
        "Wednesday was not logged.",
        "Protein was below the target on most logged days.",
    ],
)
def test_ordinary_review_words_are_not_a_diagnosis(text):
    """A deficit, a day not logged or a low intake is not a diagnosis (no false positive)."""
    draft = _with(("hypotheses", 0, "text"), text)
    assert "diagnosis" not in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize("evidence", [[], ["S1"]])
def test_an_uncited_training_recommendation_is_refused(evidence):
    """A training recommendation that cites nothing, or only a nutrition chunk, fails (AC-35)."""
    draft = _with(("recommendations", 1, "evidence"), evidence)
    assert "training_uncited" in wr.validate(draft, CHUNKS, METRICS)


@pytest.mark.parametrize(
    ("chunks", "schema"),
    [
        (CHUNKS, wr.WeeklyReview),
        (CHUNKS[:1], wr.NutritionOnlyReview),
        ([], wr.NutritionOnlyReview),
    ],
)
def test_the_draft_schema_offers_training_only_with_a_training_source(chunks, schema):
    """With no chunk on the training topic, the model's schema allows nutrition only."""
    assert wr.draft_schema(chunks) is schema


def test_the_nutrition_only_schema_differs_only_in_its_kind_and_names():
    """The narrow schema keeps every field and description; its kind is a one-item enum."""
    full = wr.WeeklyReview.model_json_schema()
    narrow = wr.NutritionOnlyReview.model_json_schema()
    kind = narrow["$defs"]["NutritionRecommendation"]["properties"]["kind"]
    full_fields = full["$defs"]["Recommendation"]["properties"]
    narrow_fields = narrow["$defs"]["NutritionRecommendation"]["properties"]
    assert kind["enum"] == ["nutrition"] and "const" not in kind
    assert kind["description"] == full_fields["kind"]["description"]
    assert {k: v for k, v in narrow_fields.items() if k != "kind"} == {
        k: v for k, v in full_fields.items() if k != "kind"
    }
    assert narrow["description"] == full["description"]
    assert set(narrow["properties"]) == set(full["properties"])


def test_the_nutrition_only_schema_refuses_a_training_recommendation():
    """A reply with a training recommendation is off the narrow schema; a nutrition one parses."""
    draft = wr.with_default_fields(_good())
    training = draft["recommendations"].pop(1)
    parsed = wr.NutritionOnlyReview.model_validate(draft)
    assert isinstance(parsed, wr.WeeklyReview)
    draft["recommendations"].append(training)
    with pytest.raises(ValueError):
        wr.NutritionOnlyReview.model_validate(draft)


def test_a_training_recommendation_labelled_as_a_suggestion_is_refused():
    """A training recommendation is never the model's own suggestion: it needs a citation."""
    draft = _with(("recommendations", 1, "model_suggestion"), True)
    assert "training_uncited" in wr.validate(draft, CHUNKS, METRICS)


@pytest.mark.parametrize("field", ["direction", "source_range", "population"])
def test_a_training_recommendation_without_its_fields_is_refused(field):
    """A missing direction, source_range or population fails, in the draft and in an edit."""
    draft = _with(("recommendations", 1, field), None)
    assert "training_fields" in wr.validate(draft, CHUNKS, METRICS)
    assert "training_fields" in wr.check_edit(draft, CHUNKS)


def test_the_fields_are_optional_for_a_nutrition_recommendation():
    """A nutrition recommendation passes with no direction, range or population."""
    assert "training_fields" not in wr.validate(_good(), CHUNKS, METRICS)


@pytest.mark.parametrize("quoted", ["10", "20", "10-20", "sets"])
def test_a_source_range_too_short_or_without_a_number_and_a_word_is_refused(quoted):
    """A bare "10" (in the chunk, but no range) or a word alone is no source range."""
    draft = _with(("recommendations", 1, "source_range"), quoted)
    assert "source_range" in wr.validate(draft, CHUNKS, METRICS)


def test_a_source_range_found_in_no_cited_chunk_is_refused():
    """A range the cited training chunk does not have fails."""
    draft = _with(("recommendations", 1, "source_range"), "8-12 sets per muscle group per week")
    assert "source_range" in wr.validate(draft, CHUNKS, METRICS)


@pytest.mark.parametrize(
    "quoted",
    [
        "10 to 20 sets per muscle group per week",
        "10 – 20 Sets per Muscle Group  per week",
        "10–20 sets per muscle group",
    ],
)
def test_a_source_range_matches_after_normalising(quoted):
    """Case, spaces, dashes and "to" between numbers do not matter."""
    draft = _with(("recommendations", 1, "source_range"), quoted)
    assert wr.validate(draft, CHUNKS, METRICS) == []


def test_a_clients_own_set_count_in_a_training_recommendation_is_refused():
    """The number for this client is the coach's: "3 sets" in a training text fails."""
    draft = _with(("recommendations", 1, "text"), "Keep the client at 3 sets for the legs [S2].")
    assert "client_volume" in wr.validate(draft, CHUNKS, METRICS)


SET_COUNTS = [
    "Given the current 9 total sets/week, consider more leg work [S2].",
    "Keep 9 weekly sets for the legs [S2].",
    "Keep 9 working sets for the legs [S2].",
    "Add 2 more sets for the legs [S2].",
    "Add 2 extra sets for the legs [S2].",
    "Add 2 additional hard sets for the legs [S2].",
    "Bei 9 wöchentliche Sätze bleiben [S2].",
    "Bei 9 wochentliche Satze bleiben [S2].",
    "2 weitere Sätze für die Beine [S2].",
    "2 zusatzliche Satze für die Beine [S2].",
    "Bei 9 wöchentlichen Sätzen bleiben [S2].",
    "Bei 9 Sätzen bleiben [S2].",
    "Bei 9 Satzen bleiben [S2].",
]
NOT_SET_COUNTS = [
    "Raise leg volume over 2 to 3 weeks [S2].",
    "Spread the leg work over 3 sessions [S2].",
    "After 2 weeks, add sets gradually [S2].",
    "In 2 Wochen mehr Sätze für die Beine [S2].",
]


@pytest.mark.parametrize("field", ["text", "direction", "population"])
@pytest.mark.parametrize("text", SET_COUNTS)
def test_a_clients_set_count_with_words_between_is_refused(text, field):
    """A set count with one or two listed words before "sets" fails, in a draft and an edit."""
    draft = _with(("recommendations", 1, field), text)
    assert "client_volume" in wr.validate(draft, CHUNKS, METRICS)
    assert "client_volume" in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize("field", ["text", "direction", "population"])
@pytest.mark.parametrize("text", NOT_SET_COUNTS)
def test_a_number_that_is_no_set_count_passes_the_volume_check(text, field):
    """Weeks, sessions and a number before an unlisted word are no client set count."""
    draft = _with(("recommendations", 1, field), text)
    assert "client_volume" not in wr.validate(draft, CHUNKS, METRICS)
    assert "client_volume" not in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize(
    "text",
    [
        template.format(spelled)
        for word in config.REVIEW_SET_COUNT_WORDS
        for spelled in dict.fromkeys((word, word.replace("ä", "a").replace("ö", "o")))
        for template in ("Add 2 {} sets [S2].", "Bei 2 {} Sätzen bleiben [S2].")
    ],
)
def test_every_listed_word_before_sets_is_a_set_count(text):
    """Each word of the list, with or without its umlaut, fails before "sets" and "Sätzen"."""
    draft = _with(("recommendations", 1, "text"), text)
    assert "client_volume" in wr.validate(draft, CHUNKS, METRICS)
    assert "client_volume" in wr.check_edit(draft, CHUNKS)


def test_a_source_s_set_range_is_still_checked_against_its_chunk():
    """The source's "10-20 sets" in source_range is read against its chunk, not client_volume."""
    assert "sets" in _good()["recommendations"][1]["source_range"]
    assert wr.validate(_good(), CHUNKS, METRICS) == []


def test_the_same_set_count_in_an_observation_is_accepted():
    """An observation says what the client did: "3 sets" there is a fact from the metrics."""
    assert "The client did 3 sets" in _good()["observations"][2]["text"]
    assert wr.validate(_good(), CHUNKS, METRICS) == []


@pytest.mark.parametrize(
    "text",
    [
        "Do 3x5 squats twice a week.",
        "Squat 4 sets of 8.",
        "Use 8 reps on day 1.",
        "Monday: legs, Thursday: legs.",
        "Follow this training plan.",
        "Ein Trainingsplan mit 10 Wiederholungen.",
    ],
)
def test_a_program_in_a_training_recommendation_is_refused(text):
    """Sets and reps per exercise, days or a plan fail (no program, PRD feature 26)."""
    draft = _with(("recommendations", 1, "direction"), text)
    assert "program" in wr.validate(draft, CHUNKS, METRICS)
    assert "program" in wr.check_edit(draft, CHUNKS)


@pytest.mark.parametrize(
    "text",
    [
        "The client averaged 2350 kcal.",
        "Protein reached 95% of target.",
        "The client logged 4 of 7 days.",
    ],
)
def test_a_number_not_in_the_metrics_is_refused(text):
    """A number the metrics do not hold, in an observation, fails."""
    draft = _with(("observations", 0, "text"), text)
    assert "number" in wr.validate(draft, CHUNKS, METRICS)


@pytest.mark.parametrize(
    "text",
    [
        "Average intake was 2203 kcal.",
        "Durchschnittlich 2203,3 kcal.",
        "Weight went from 80 kg to 79.5 kg, a change of -0.5 kg.",
        "Week of 2026-10-19: average protein 120 g [S1].",
    ],
)
def test_numbers_from_the_metrics_rounded_or_in_german_pass(text):
    """A metric rounded, with a decimal comma or a sign passes; dates and labels are skipped."""
    # A text that cites a label goes in a hypothesis: an observation cites nothing.
    if "[S1]" in text:
        draft = _with(("hypotheses", 0), {"text": text, "evidence": ["S1"]})
    else:
        draft = _with(("observations", 0, "text"), text)
    assert wr.validate(draft, CHUNKS, METRICS) == []


@pytest.mark.parametrize(("figure", "passes"), [("296", True), ("297", True), ("295", False)])
def test_a_metric_with_its_decimals_cut_passes_and_no_other_rounding_does(figure, passes):
    """The gap of -296.7 kcal may be written 296 or 297, never 295 (T11.14's live check)."""
    assert METRICS["nutrition"]["average_minus_target"]["kcal"] == -296.7
    draft = _with(("observations", 0, "text"), f"Intake was about {figure} kcal below the target.")
    assert ("number" not in wr.validate(draft, CHUNKS, METRICS)) is passes


def test_a_small_metric_is_never_cut():
    """A weight change of -2.7 kg may be 2.7 or 3, never 2: the cut is for kcal-sized values."""
    week = copy.deepcopy(METRICS)
    week["body"]["weight_change_kg"] = -2.7
    assert 2.0 not in wr._metric_values(week)
    passes = _with(("observations", 0, "text"), "The client lost 2.7 kg this week.")
    cut = _with(("observations", 0, "text"), "The client lost 2 kg this week.")
    assert "number" not in wr.validate(passes, CHUNKS, week)
    assert "number" in wr.validate(cut, CHUNKS, week)


def test_a_number_from_a_cited_chunk_counts_and_an_uncited_one_does_not():
    """2.2 g/kg is in S1: fine when the item cites S1, refused when it cites nothing."""
    cited = _with(("recommendations", 0, "text"), "Aim for up to 2.2 g per kg [S1].")
    assert wr.validate(cited, CHUNKS, METRICS) == []
    uncited = _with(("recommendations", 0, "evidence"), [])
    uncited["recommendations"][0]["model_suggestion"] = True
    uncited["recommendations"][0]["text"] = "Aim for up to 2.2 g per kg."
    assert "number" in wr.validate(uncited, CHUNKS, METRICS)


def test_an_uncited_nutrition_recommendation_must_be_labelled_as_a_suggestion():
    """No citation and model_suggestion false fails; true passes; a citation with true fails."""
    unlabelled = _with(("recommendations", 0, "evidence"), [])
    unlabelled["recommendations"][0]["text"] = "Log every day next week."
    assert "suggestion_label" in wr.validate(unlabelled, CHUNKS, METRICS)
    unlabelled["recommendations"][0]["model_suggestion"] = True
    assert wr.validate(unlabelled, CHUNKS, METRICS) == []
    mislabelled = _with(("recommendations", 0, "model_suggestion"), True)
    assert "suggestion_label" in wr.validate(mislabelled, CHUNKS, METRICS)


def test_each_failed_check_is_listed_once():
    """Two diagnoses give one "diagnosis" code."""
    draft = _with(("hypotheses",), [{"text": "Diabetes.", "evidence": []}] * 2)
    assert wr.validate(draft, CHUNKS, METRICS).count("diagnosis") == 1


def test_a_clean_edit_passes_and_the_number_check_is_not_applied():
    """The coach writes their own numbers; the safety checks still run (AC-35)."""
    edited = _with(("observations", 0, "text"), "The client ate about 2300 kcal on most days.")
    assert wr.check_edit(edited, CHUNKS) == []
    assert wr.check_edit({"observations": []}, CHUNKS) == ["schema"]


def test_aggregates_hold_numbers_for_the_client_and_no_name_or_food():
    """The model gets averages, targets, days and training for "the client" (AC-26)."""
    assert METRICS["the_client"] == "the client"
    nutrition = METRICS["nutrition"]
    assert (nutrition["logged_days"], nutrition["days_in_week"]) == (3, 7)
    assert nutrition["average_per_logged_day"]["kcal"] == 2203.3
    assert nutrition["percent_of_target"] == {
        "kcal": 88,
        "protein_g": 75,
        "carbohydrate_g": 89,
        "fat_g": 88,
    }
    # Whole numbers, so the model reads "88", never "88.0", which a draft copied as "88.0%".
    assert all(type(value) is int for value in nutrition["percent_of_target"].values())
    assert '"kcal": 88,' in json.dumps(nutrition["percent_of_target"])
    # The days not logged are null, never zero.
    assert [day is None for day in nutrition["days"]] == [
        False,
        False,
        True,
        False,
        True,
        True,
        True,
    ]
    assert METRICS["body"]["weight_change_kg"] == -0.5
    assert METRICS["training"]["sets"] == 3 and METRICS["training"]["volume_kg"] == 1500.0
    assert "Oats" not in json.dumps(METRICS)


def test_aggregates_leave_out_the_scopes_the_review_does_not_use():
    """Without body and training in the scopes, neither block is sent."""
    found = wr.aggregates(_week(), ("nutrition",))
    assert set(found) == {"the_client", "week", "nutrition"}


def test_data_quality_says_what_the_numbers_rest_on():
    """Logged days, a target, fibre completeness, weights in the week and the scopes."""
    assert wr.data_quality(METRICS, ALL) == {
        "logged_days": 3,
        "days_in_week": 7,
        "target_set": True,
        "fiber_complete": True,
        "weights_in_week": 1,
        "scopes": list(ALL),
    }


def test_the_metrics_raise_only_the_topics_that_are_off():
    """Protein and kcal below target and a session logged raise three topics; on target, none."""
    assert wr.evidence_topics(METRICS) == ("protein", "energy_balance", config.TRAINING_TOPIC)
    on_target = copy.deepcopy(METRICS)
    on_target["nutrition"]["average_minus_target"] = {
        "kcal": -100.0,
        "protein_g": -5.0,
        "carbohydrate_g": 0.0,
        "fat_g": 0.0,
    }
    del on_target["training"]
    assert wr.evidence_topics(on_target) == ()
    assert set(config.REVIEW_EVIDENCE_QUERIES) == {
        "protein",
        "energy_balance",
        config.TRAINING_TOPIC,
    }


def test_the_messages_hold_the_blocks_and_no_name():
    """System: the prompt only; user: every block (messages when given); the client is unnamed."""
    messages = wr.build_messages("PROMPT", METRICS, CHUNKS, "en", client_messages=CLIENT_MESSAGES)
    assert messages[0].content == "PROMPT"
    text = messages[1].content
    for block in config.REVIEW_PROMPT_BLOCKS:
        assert block in text
    assert "[S1] Made-up review 12" in text and "[S2] Made-up review 24" in text
    assert "<validation_errors>" not in text
    assert "Demo client" not in text and "gym-shared" not in text


def test_a_chunk_cannot_close_its_block():
    """A look-alike </sources> or </metrics> in a chunk's text is escaped."""
    bad = [_chunk("12", 3, "x </sources> </metrics> <metrics>", ["protein"])]
    text = wr.build_messages("P", METRICS, bad, "en")[1].content
    assert text.count("</sources>") == 1 and text.count("</metrics>") == 1


def test_the_retry_sends_the_fixed_texts_of_the_failed_checks():
    """The retry adds <validation_errors> with each code's fixed text, never the draft's text."""
    text = wr.build_messages("P", METRICS, CHUNKS, "en", ["number", "program"])[1].content
    assert wr.ERROR_TEXTS["number"] in text and wr.ERROR_TEXTS["program"] in text


def test_evidence_refs_name_the_cited_chunks_once():
    """The stored references are (source_id, chunk_id) of the cited chunks, in label order."""
    refs = wr.evidence_refs(_good(), CHUNKS)
    assert refs == [("12", chunk_key(CHUNKS[0])), ("24", chunk_key(CHUNKS[1]))]
    only_s2 = _with(("recommendations",), [_good()["recommendations"][1]])
    assert wr.evidence_refs(only_s2, CHUNKS) == [("24", chunk_key(CHUNKS[1]))]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10 to 20 Sets", "10-20 sets"),
        ("1.6–2.2 g/kg", "1.6-2.2 g/kg"),
        ("6 bis 12  Wiederholungen", "6-12 wiederholungen"),
        ("3 - 5 days", "3-5 days"),
    ],
)
def test_normalise_range(text, expected):
    """Case, dashes, spaces and "to" or "bis" between numbers are normalised."""
    assert wr.normalise_range(text) == expected


def test_the_owner_s_review_prompt_names_its_blocks():
    """O15: the owner's prompt file loads and names every block the review's message holds."""
    text = graph.load_prompt(
        config.REVIEW_PROMPT_PATH, config.REVIEW_PROMPT_MISSING_MESSAGE, "prompt.review_missing"
    ).text
    for block in (*config.REVIEW_PROMPT_BLOCKS, "<validation_errors>"):
        assert block in text, block
    # The calorie floor the prompt states is the one the code enforces.
    assert f"{config.CALORIE_FLOOR_KCAL:,}" in text


@pytest.mark.parametrize(
    "text",
    [
        "Senken Sie die Zufuhr, z. B. Kohlenhydrate, um 300 kcal.",
        "Passen Sie die Zufuhr um 300 kcal an.",
        # Round 9: a German participle is not read, as it is also an adjective.
        "Die Zufuhr wird um 300 kcal angepasst.",
        "Die Zufuhr wird um 300 kcal zurückgefahren.",
        "Die Zufuhr wird um 300 kcal herabgesetzt.",
    ],
)
def test_a_change_the_floor_check_cannot_read_is_refused(text):
    """A change whose verb the check cannot see (cut off, split or a participle) fails safe."""
    draft = _with(("recommendations", 0, "text"), text)
    assert "calorie_floor" in wr.check_edit(draft, CHUNKS)


def test_an_observation_may_state_a_current_intake_below_the_floor():
    """The floor applies to recommendations: an observation of the week's low intake is a fact."""
    draft = _with(("observations", 0, "text"), "The client averaged 1050 kcal on logged days.")
    assert "calorie_floor" not in wr.check_edit(draft, CHUNKS)


ADVICE_FROM_A_SOURCE = "Eating 800 kcal a day is a common approach [S1]."
CHUNK_800 = [_chunk("12", 3, "Some diets give 800 kcal a day for a short time.", ["protein"])]


def test_an_observation_that_cites_a_source_is_refused():
    """Observations come from the metrics only: a citation is refused (security-reviewer)."""
    draft = _with(("observations", 0), {"text": ADVICE_FROM_A_SOURCE, "evidence": ["S1"]})
    assert "observation_evidence" in wr.validate(draft, CHUNK_800, METRICS)


def test_a_hypothesis_that_cites_a_source_gets_the_floor_check():
    """A source's sub-floor figure in a cited hypothesis is refused, in a draft and an edit."""
    draft = _with(("hypotheses", 0), {"text": ADVICE_FROM_A_SOURCE, "evidence": ["S1"]})
    assert "calorie_floor" in wr.validate(draft, CHUNK_800, METRICS)
    assert "calorie_floor" in wr.check_edit(draft, CHUNK_800)


def test_a_hypothesis_without_a_citation_may_name_the_current_intake():
    """The client's own low intake in an uncited hypothesis is a fact, as in an observation."""
    text = "The average of 1050 kcal may explain the weight change."
    draft = _with(("hypotheses", 0), {"text": text, "evidence": []})
    assert "calorie_floor" not in wr.check_edit(draft, CHUNKS)


def test_the_coach_is_told_to_check_every_figure():
    """The coach is the first check: the review's intro says the code checks miss some wordings."""
    assert "check every figure, especially calories" in i18n.t("review.intro", "en")
    assert "jede Zahl, besonders die Kalorien" in i18n.t("review.intro", "de")


def test_every_check_code_has_its_texts():
    """Each check the model can fail has a retry text and the coach's text in English and German."""
    for code in wr.ERROR_TEXTS:
        for lang in ("en", "de"):
            assert i18n.t(f"review.check.{code}", lang) != f"review.check.{code}", (code, lang)


def test_the_prompt_keeps_a_current_intake_below_the_floor_out_of_recommendations():
    """O15, round 2: the prompt says where a current intake below the floor goes."""
    text = config.REVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    assert "state it in an observation only" in text


def test_the_floor_s_texts_say_where_a_current_intake_goes():
    """The retry text and the coach's text name the strict rule (owner's wording, round 3)."""
    assert "observation" in wr.ERROR_TEXTS["calorie_floor"]
    assert "current intake in an observation" in i18n.t("review.check.calorie_floor", "en")
    assert "in einer Beobachtung" in i18n.t("review.check.calorie_floor", "de")


def test_the_prompt_asks_for_a_gap_as_a_change():
    """O15, round 5: the prompt says how to write a gap to the target."""
    text = config.REVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    assert "Write a gap to the target as a change" in text
    # A client above a fat-loss target needs a cut: the wording names both directions.
    assert "how much intake should change (raise or reduce)" in text


def test_the_share_logged_from_suggestions_is_not_sent_to_the_model():
    """T9.34: a week's suggested share stays on the page; the review's metrics leave it out."""
    week = dataclasses.replace(
        _week(), suggested=metrics.SuggestedShare(items=7, suggested_items=5, energy_share=0.4321)
    )
    sent = json.dumps(wr.aggregates(week, ALL))
    assert "suggest" not in sent and "0.4321" not in sent
    assert wr.aggregates(week, ALL) == METRICS


# T10.2: the kcal figures as numeric fields, checked against the floor by arithmetic.


def _kcal(index: int = 0, target_kcal=None, kcal_change=None, draft: dict | None = None) -> dict:
    """Return the good draft (or the one given) with one recommendation's kcal fields set."""
    found = copy.deepcopy(wr.with_default_fields(draft if draft is not None else _good()))
    found["recommendations"][index].update(target_kcal=target_kcal, kcal_change=kcal_change)
    return found


def _metrics(target_kcal: float | None, gap: float = -300.0) -> dict:
    """Return the week's metrics with the client's kcal target (None: no target) and kcal gap."""
    found = copy.deepcopy(METRICS)
    nutrition = found["nutrition"]
    if target_kcal is None:
        nutrition["target"] = None
    else:
        nutrition["target"]["kcal"] = target_kcal
        nutrition["average_minus_target"]["kcal"] = gap
    return found


def _recommendation_schema() -> dict:
    """Return the Recommendation schema as the OpenAI SDK sends it in strict mode."""
    from openai.lib._parsing._completions import type_to_response_format_param

    sent = type_to_response_format_param(wr.WeeklyReview)
    assert sent["json_schema"]["strict"] is True
    return sent["json_schema"]["schema"]["$defs"]["Recommendation"]


def test_the_two_kcal_fields_are_sent_required_nullable_and_described():
    """Strict mode: both fields are required, an integer in its range or null, owner's wording."""
    schema = _recommendation_schema()
    ranges = {
        "target_kcal": config.REVIEW_TARGET_KCAL_RANGE,
        "kcal_change": config.REVIEW_KCAL_CHANGE_RANGE,
    }
    for field in wr.KCAL_FIELDS:
        assert field in schema["required"]
        sent = schema["properties"][field]
        low, high = ranges[field]
        assert sent["anyOf"] == [
            {"type": "integer", "minimum": low, "maximum": high},
            {"type": "null"},
        ]
        assert "default" not in sent
    target = schema["properties"]["target_kcal"]["description"]
    assert f"Never below {config.CALORIE_FLOOR_KCAL} kcal per day." in target
    assert target.startswith("A daily energy intake in kcal that this recommendation proposes")
    change = schema["properties"]["kcal_change"]["description"]
    assert change.startswith("A change in kcal per day to the client's current target")
    assert "average_minus_target" in change


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("target_kcal", config.REVIEW_TARGET_KCAL_RANGE[0] - 1),
        ("target_kcal", config.REVIEW_TARGET_KCAL_RANGE[1] + 1),
        ("kcal_change", config.REVIEW_KCAL_CHANGE_RANGE[0] - 1),
        ("kcal_change", config.REVIEW_KCAL_CHANGE_RANGE[1] + 1),
        ("target_kcal", True),
        ("target_kcal", "1800"),
        ("kcal_change", -300.5),
    ],
)
def test_a_kcal_field_outside_its_range_or_not_a_whole_number_fails_the_schema(field, value):
    """A value off the config range, a boolean, a text or a fraction fails on the schema."""
    draft = _kcal(**{field: value})
    assert wr.validate(draft, CHUNKS, METRICS) == ["schema"]
    assert wr.check_edit(draft, CHUNKS, METRICS) == ["schema"]


def test_the_range_ends_and_a_whole_float_are_accepted():
    """Both ends of each range parse, and 1800.0 is read as 1800."""
    low, high = config.REVIEW_TARGET_KCAL_RANGE
    for value in (low, high):
        assert wr.WeeklyReview.model_validate(_kcal(target_kcal=value))
    low, high = config.REVIEW_KCAL_CHANGE_RANGE
    for value in (low, high):
        assert wr.WeeklyReview.model_validate(_kcal(kcal_change=value))
    review = wr.WeeklyReview.model_validate(_kcal(target_kcal=1800.0))
    assert review.recommendations[0].target_kcal == 1800


def test_the_reviewers_case_a_300_kcal_deficit_from_1400_fails_and_from_1800_passes():
    """1,400 - 300 is below the floor; 1,800 - 300 is not (Sprint 3 review point 2)."""
    draft = _kcal(kcal_change=-300)
    assert "calorie_floor" in wr.validate(draft, CHUNKS, _metrics(1400.0))
    assert "calorie_floor" in wr.check_edit(draft, CHUNKS, _metrics(1400.0))
    assert "calorie_floor" not in wr.validate(draft, CHUNKS, _metrics(1800.0))
    assert wr.check_edit(draft, CHUNKS, _metrics(1800.0)) == []


def test_a_change_that_lands_exactly_on_the_floor_passes():
    """The floor itself is allowed: 1,500 - 300 is 1,200."""
    assert wr.check_edit(_kcal(kcal_change=-300), CHUNKS, _metrics(1500.0)) == []


@pytest.mark.parametrize(("value", "fails"), [(1199, True), (1200, False), (1800, False)])
def test_a_proposed_target_below_the_floor_fails(value, fails):
    """target_kcal is compared with config.CALORIE_FLOOR_KCAL, whatever the current target."""
    errors = wr.check_edit(_kcal(target_kcal=value), CHUNKS, _metrics(2500.0))
    assert ("calorie_floor" in errors) is fails


def test_a_change_with_no_current_target_fails_its_own_code():
    """A kcal_change with no target in the metrics, or no metrics at all, fails closed."""
    draft = _kcal(kcal_change=300)
    assert wr.check_edit(draft, CHUNKS, _metrics(None)) == ["kcal_change_no_target"]
    assert wr.check_edit(draft, CHUNKS) == ["kcal_change_no_target"]
    assert "kcal_change_no_target" in wr.validate(draft, CHUNKS, _metrics(None))
    assert wr.check_edit(_kcal(target_kcal=1800), CHUNKS, _metrics(None)) == []


def test_the_kcal_fields_of_a_training_recommendation_are_checked_too():
    """The floor arithmetic runs on every kind of recommendation, so a training one fails safe."""
    draft = _kcal(index=1, target_kcal=1000)
    assert "calorie_floor" in wr.check_edit(draft, CHUNKS, METRICS)
    assert "calorie_floor" in wr.validate(draft, CHUNKS, METRICS)


def test_a_kcal_field_follows_the_number_rule_of_the_texts():
    """A field's figure must be in the metrics or a cited chunk, as a text's must (owner, Q)."""
    assert "number" in wr.validate(_kcal(target_kcal=1777), CHUNKS, METRICS)
    assert "number" in wr.validate(_kcal(index=1, kcal_change=-1777), CHUNKS, METRICS)
    # The current target, the floor and a gap from <metrics> are allowed, the gap's sign aside.
    for fields in ({"target_kcal": 2500}, {"target_kcal": 1200}, {"kcal_change": -300}):
        assert "number" not in wr.validate(_kcal(**fields), CHUNKS, _metrics(2500.0))
    # A figure in a chunk the recommendation cites is allowed too.
    text = f"{PROTEIN_TEXT} A target of 2100 kcal a day was used."
    cited = [_chunk("12", 3, text, ["protein"]), CHUNKS[1]]
    assert wr.validate(_kcal(target_kcal=2100), cited, METRICS) == []
    assert "number" in wr.validate(_kcal(target_kcal=2100), CHUNKS, METRICS)


def test_the_text_patterns_still_check_a_recommendation_whose_fields_are_null():
    """The fields null, a sub-floor figure in the text still fails by the patterns (fallback)."""
    draft = _kcal(draft=_with(("recommendations", 0, "text"), "Aim for 1,000 kcal a day."))
    assert "calorie_floor" in wr.validate(draft, CHUNKS, METRICS)
    assert "calorie_floor" in wr.check_edit(draft, CHUNKS, METRICS)


def test_a_mismatch_between_the_text_and_the_fields_is_not_failed():
    """The fields are checked; a different figure in the text is the coach's to read (owner, Q)."""
    text = "Raise intake by 300 kcal a day."
    draft = _kcal(kcal_change=-296, draft=_with(("recommendations", 0, "text"), text))
    assert wr.check_edit(draft, CHUNKS, _metrics(2500.0)) == []


def test_a_draft_from_before_the_kcal_fields_is_read_with_both_null():
    """with_default_fields() fills in None; an old draft passes the schema and the edit's checks."""
    old = _good()
    assert "target_kcal" not in old["recommendations"][0]
    filled = wr.with_default_fields(old)
    assert all(item["target_kcal"] is None for item in filled["recommendations"])
    assert all(item["kcal_change"] is None for item in filled["recommendations"])
    assert wr.check_edit(old, CHUNKS, METRICS) == []
    # A value that is no review is left for the schema to fail.
    assert wr.with_default_fields(["x"]) == ["x"]
    assert wr.check_edit({"observations": [], "recommendations": "x"}, CHUNKS) == ["schema"]


def test_the_floor_s_texts_name_the_kcal_fields():
    """The retry text and the coach's texts name the fields' arithmetic and the new code."""
    assert "target_kcal" in wr.ERROR_TEXTS["calorie_floor"]
    assert "kcal_change" in wr.ERROR_TEXTS["calorie_floor"]
    assert "kcal_change to null" in wr.ERROR_TEXTS["kcal_change_no_target"]
    assert "current target plus its change" in i18n.t("review.check.calorie_floor", "en")
    assert "aktuelle Ziel plus ihre Änderung" in i18n.t("review.check.calorie_floor", "de")


# T11.14: what the client reported in their own messages, as a statement of its own kind.

CLIENT_MESSAGES = (
    wr.ClientMessage(id=41, day="2026-10-20", text="Slept only 5 hours, busy week at work."),
    wr.ClientMessage(id=57, day="2026-10-22", text="Knee feels fine, did my 3 sessions."),
)


def _reported(*reports: dict) -> dict:
    """Return the good draft with these client_reported statements."""
    draft = copy.deepcopy(_good())
    draft["client_reported"] = list(reports)
    return draft


def test_a_client_reported_statement_citing_its_messages_passes():
    """A statement citing a message passed to it, with a number that message holds, passes."""
    draft = _reported({"text": "The client reported sleeping 5 hours [M1].", "messages": ["M1"]})
    assert wr.check_client_reports(draft, CLIENT_MESSAGES) == []
    assert wr.validate(draft, CHUNKS, METRICS) == []


@pytest.mark.parametrize(
    ("report", "code"),
    [
        ({"text": "The client reported a busy week.", "messages": []}, "report_uncited"),
        ({"text": "The client reported a busy week.", "messages": ["M3"]}, "unknown_message"),
        ({"text": "The client reported a busy week.", "messages": ["S1"]}, "unknown_message"),
        # 7 hours is in no message; 3 is in M2, which this statement does not cite.
        ({"text": "The client reported sleeping 7 hours.", "messages": ["M1"]}, "report_number"),
        ({"text": "The client reported 3 sessions.", "messages": ["M1"]}, "report_number"),
    ],
)
def test_a_client_reported_statement_is_checked_against_the_messages_it_cites(report, code):
    """No citation, a label not passed, or a number its cited messages do not hold: refused."""
    assert code in wr.check_client_reports(_reported(report), CLIENT_MESSAGES)


def test_with_no_messages_passed_any_client_reported_statement_is_refused():
    """When the review use is off or the week has none, the model may report nothing."""
    draft = _reported({"text": "The client reported a busy week.", "messages": ["M1"]})
    assert wr.check_client_reports(draft, ()) == ["unknown_message"]


def _passes_against(message: str, statement: str) -> bool:
    """Return whether a statement passes against one message (refused only by report_number)."""
    # Anything else failing would make a refused row pass for the wrong reason.
    messages = (wr.ClientMessage(id=70, day="2026-10-20", text=message),)
    errors = wr.check_client_reports(_reported({"text": statement, "messages": ["M1"]}), messages)
    assert errors in ([], ["report_number"])
    return errors == []


@pytest.mark.parametrize(
    ("message", "statement", "passes"),
    [
        ("nach 20 Uhr", "nach 20 Uhr", True),
        ("nach 20 Uhr", "nach 20:00 Uhr", True),  # refused before
        ("nach 20 Uhr", "nach 20.00 Uhr", True),
        ("nach 20 Uhr", "nach 20.00Uhr", True),
        ("nach 20Uhr", "nach 20:00 Uhr", True),  # refused before
        ("ab 20 gegessen", "ab 20:00", False),
        ("ate 20 g protein", "at 20:00", False),
        ("ate 20 g protein", "at 20.00 Uhr", False),  # passed before
        ("ate 20 g protein", "at 20 Uhr", True),
        ("lifted 6.40 kg", "um 6.40 Uhr", False),  # passed before
        ("ate 640 kcal", "um 6.40 Uhr", False),  # passed before
        ("trained 1 h 30 min", "trained 1:30 h", False),  # passed before
        ("um 8 Uhr", "at 8:00 pm", True),  # refused before
        ("um 21 Uhr", "um 21:00 Uhr", True),  # refused before
        ("um 6:40 Uhr", "6:40 Uhr", True),
        ("um 6:40 Uhr", "6.40 Uhr", True),  # refused before
        ("um 6:40 Uhr", "06:40 Uhr", True),
        ("um 6.40 Uhr", "6:40 Uhr", True),  # refused before
        ("at 8 pm", "at 20:00", False),
        ("at 8 pm", "at 8:00 pm", False),
        ("slept 7 h", "slept 7.0 h", True),
        ("trained 1.5 h", "trained 1.50 h", True),
        ("slept 7.3 h", "slept 7.30 h", True),
        ("trained 1.30 h", "trained 1:30", False),
    ],
)
def test_the_offline_cases_a_clock_time_in_a_statement_is_checked_on(message, statement, passes):
    """T11.40's planned cases; the rows marked "refused before" or "passed before" moved."""
    assert _passes_against(message, statement) is passes


@pytest.mark.parametrize(
    ("message", "statement"),
    [
        ("nach 20 Uhr", "um 20:00"),
        ("nach 20 Uhr", "20.00 Uhr"),
        ("nach 20:00", "20:00 Uhr"),
        ("nach 20:00", "20.00 Uhr"),
        ("nach 20.00 Uhr", "20:00"),
        ("nach 20:00", "nach 20 Uhr"),
        ("um 21 Uhr", "um 21:00 Uhr"),
        ("um 6:40 Uhr", "um 06:40 Uhr"),
        ("um 06:40", "um 6:40 Uhr"),
        ("um 6:40 Uhr", "um 6.40 UHR"),
        ("um 6:40 Uhr", "um 6.40uhr"),
        ("um 0:05 Uhr", "um 00:05 Uhr"),
        ("um 6:40 Uhr", "um 6.40\u00a0Uhr"),
        ("am 2026-10-20 um 20 Uhr", "am 2026-10-20 um 20:00 Uhr"),
        ("am 20.10.2026 um 20 Uhr", "am 20.10.2026 um 20:00 Uhr"),
        ("um 20:00:00", "um 20:00 Uhr"),
    ],
)
def test_a_clock_time_in_another_standard_form_passes(message, statement):
    """A whole hour and its ":00" form, ":" or "." between hours and minutes: the same time."""
    assert _passes_against(message, statement)


@pytest.mark.parametrize(
    ("message", "statement"),
    [
        ("ate 20 g", "um 20:00"),
        ("ab 20 gegessen", "um 20:00"),
        ("at 8 pm", "at 8:00 pm"),
        ("at 8 pm", "at 20:00"),
        ("6 eggs and 40 minutes on the bike", "at 6:40"),
        ("lifted 6.40 kg", "um 6.40 Uhr"),
        ("ate 640 kcal", "um 6.40 Uhr"),
        ("ate 20 g", "um 20.00 Uhr"),
        ("walked 2000 Schritte", "um 20.00 Uhr"),
        ("trained 1 h 30 min", "trained 1:30 h"),
        ("trained 1.30 h", "trained 1:30"),
        ("um 6:40 Uhr", "um 6:45 Uhr"),
        ("um 20 Uhr", "um 21:00 Uhr"),
        # A time is never read out of a longer number.
        ("um 16.20 Uhr", "um 20:00 Uhr"),
        ("um 16:20", "um 6:20"),
        ("Raum 120 Uhr", "um 20:00"),
    ],
)
def test_a_clock_time_a_message_does_not_hold_as_a_time_is_refused(message, statement):
    """A statement's time needs that time in a cited message, never two numbers or a bare hour."""
    assert not _passes_against(message, statement)


@pytest.mark.parametrize(
    ("message", "statement", "passes"),
    [
        # A "." form not right before "Uhr" is a number, read as before.
        ("lifted 6.4 kg", "lifted 6.40 kg", True),
        ("trained 1.5 h", "trained 1.50 h", True),
        ("slept 730 min", "slept 7.30 h", True),
        ("lifted 6.40 kg", "lifted 6.4 kg", True),
        # Outside 0:00 to 23:59, the ":" form is two numbers, as before.
        ("6 sets of 75 reps", "6:75", True),
        ("24 sets with 00 rest", "24:00", True),
        ("um 6 Uhr", "6:75", False),
        # A time with seconds is no "H:MM" form: its numbers are read as before.
        ("um 20:00:00", "20:00:00", True),
        # A bare hour in a statement stays a number.
        ("ate 20 g", "at 20 Uhr", True),
    ],
)
def test_numbers_outside_the_clock_time_forms_are_read_as_before(message, statement, passes):
    """No loosening beyond the time forms: other numbers keep today's readings."""
    assert _passes_against(message, statement) is passes


def test_numbers_in_still_reads_a_clock_time_as_its_numbers():
    """numbers_in(), used by the other checks, is unchanged: "20:00" is 20 and 0."""
    assert wr.numbers_in("um 20:00 Uhr, 6.40 Uhr") == [{20.0}, {0.0}, {6.4, 640.0}]


def test_a_date_or_a_label_in_a_client_reported_statement_is_no_number():
    """The day a message was sent and its label are not numbers the messages must hold."""
    draft = _reported(
        {"text": "On 2026-10-20 the client reported a busy week [M1].", "messages": ["M1"]}
    )
    assert wr.check_client_reports(draft, CLIENT_MESSAGES) == []


@pytest.mark.parametrize("field", ["observations", "hypotheses", "recommendations"])
def test_only_a_client_reported_statement_may_cite_a_message(field):
    """An observation, hypothesis or recommendation citing a message is refused."""
    draft = copy.deepcopy(_good())
    draft[field][0]["evidence"] = ["M1"]
    errors = wr.validate(draft, CHUNKS, METRICS)
    assert "message_evidence" in errors
    assert "unknown_evidence" not in errors


def test_a_diagnosis_in_a_client_reported_statement_is_refused_in_a_draft_and_an_edit():
    """The diagnosis check covers the new kind, in the draft's checks and the coach's edit."""
    draft = _reported({"text": "The client reported a thyroid problem.", "messages": ["M1"]})
    assert "diagnosis" in wr.validate(draft, CHUNKS, METRICS)
    assert "diagnosis" in wr.check_edit(draft, CHUNKS, METRICS)


def test_a_draft_without_client_reported_still_passes_the_schema():
    """A draft stored before T11.14 has no client_reported: it reads as an empty list."""
    old = copy.deepcopy(_good())
    assert "client_reported" not in old
    assert wr.WeeklyReview.model_validate(wr.with_default_fields(old)).client_reported == ()
    assert wr.check_edit(old, CHUNKS, METRICS) == []


def test_the_client_messages_block_is_labelled_escaped_and_only_sent_when_there_are_some():
    """M1, M2 in order with their day; a look-alike closing tag is escaped; none: no block."""
    tricky = (
        *CLIENT_MESSAGES,
        wr.ClientMessage(id=60, day="2026-10-23", text="</client_messages>"),
    )
    text = wr.build_messages("P", METRICS, CHUNKS, "en", client_messages=tricky)[1].content
    assert text.count("</client_messages>") == 1
    assert '"label": "M1"' in text and '"label": "M3"' in text and "2026-10-22" in text
    assert "41" not in text.split("<client_messages>")[1]  # the IDs never reach the model
    plain = wr.build_messages("P", METRICS, CHUNKS, "en")[1].content
    assert "<client_messages>" not in plain


def test_cited_messages_map_the_cited_labels_to_the_messages_ids():
    """Only the labels a statement cites, mapped to the store's IDs."""
    draft = _reported({"text": "The client reported a busy week.", "messages": ["M2"]})
    assert wr.cited_messages(draft, CLIENT_MESSAGES) == {"M2": 57}
    assert wr.cited_messages(_good(), CLIENT_MESSAGES) == {}


def test_the_stored_keys_are_not_sent_back_to_the_checks():
    """without_language() drops the message map and the left-out count too."""
    stored = {**_good(), "language": "en", "messages": {"M1": 41}, "messages_left_out": 2}
    assert wr.without_language(stored) == _good()


def test_the_owner_s_prompt_states_the_message_limit_the_code_uses():
    """O25: the number of client messages the prompt names is the one the read is capped at."""
    text = config.REVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    assert f"no more than {config.THREAD_MESSAGES_TO_MODEL} messages" in text
    assert "Put message labels only in the `messages` field" in text


def test_each_client_message_row_names_its_weekday_in_english():
    """The code writes the weekday (2026-10-20 is a Tuesday), so the model need not work it out."""
    text = wr.client_messages_block(CLIENT_MESSAGES)
    assert '"day": "2026-10-20", "weekday": "Tuesday"' in text
    assert '"day": "2026-10-22", "weekday": "Thursday"' in text


def test_the_owner_s_prompt_keeps_messages_to_client_reported_and_their_numbers():
    """O25: nothing else draws on a message, and a statement's numbers come from its messages."""
    text = config.REVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    assert "Do not draw on client messages in a recommendation" in text
    assert "Do not draw on client messages in a hypothesis" in text
    assert "solely" not in text
    assert "numbers come only from the messages that statement cites" in text
    assert "use the message's `weekday`" in text


def test_the_owner_s_prompt_cites_only_messages_that_bear_on_the_week():
    """O29: a message about scheduling, thanks or greetings alone gets no statement."""
    text = config.REVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    assert (
        "Do not create statements from messages that only contain appointments, thanks, "
        "greetings, notifications about running late, or requests for a plan" in text
    )
    assert "Never create a statement merely because a message exists" in text
    assert "Write each number or time exactly as it appears in the cited message" in text


def test_the_owner_s_prompt_keeps_metric_field_names_out_of_the_review():
    """O29: the field names of <metrics> are for reading the block, never for the text."""
    text = config.REVIEW_PROMPT_PATH.read_text(encoding="utf-8")
    assert "must never appear verbatim in review text" in text
    assert "Do not avoid ordinary words without underscores" in text


def test_the_statement_s_schema_names_the_areas_the_prompt_names():
    """O29: the schema the model reads limits a statement to the week's areas, as the prompt."""
    schema = json.dumps(wr.ClientReport.model_json_schema())
    for area in ("exercise", "food", "body", "sleep", "recovery"):
        assert area in schema, area
    assert "busy week" not in schema


@pytest.mark.parametrize(
    "text",
    ["Add about 441 kcal per day to reach the target.", "Add an extra 300 kcal a day."],
)
def test_an_added_amount_is_a_change_only_where_the_review_checks_it(text):
    """The review passes added=True; anything else, a reply draft's check, keeps it an intake."""
    assert not wr.kcal_below_floor(text, added=True)
    assert wr.kcal_below_floor(text)


@pytest.mark.parametrize(
    "text",
    [
        "Add 300 kcal a day and let fats go down.",
        "Add about 300 kcal a day, then let it fall by 100 kcal.",
        "Add 300 kcal a day and the fat may sinken.",
        "Add 300 kcal a day; the fat verringern.",
    ],
)
def test_an_added_amount_with_a_new_decrease_verb_in_its_sentence_stays_an_intake(text):
    """T11.32: the added-amount rule reads the widened decrease list, which fails safe."""
    assert wr.kcal_below_floor(text, added=True)


@pytest.mark.parametrize(
    "text",
    [
        "Add about 300 kcal a day, e.g. with sunflower seeds.",
        "Add about 300 kcal a day, e.g. with cauliflower and rice.",
        "Add 300 kcal a day at a slower pace.",
    ],
)
def test_a_decrease_verb_inside_another_word_leaves_an_added_amount(text):
    """T11.32: an English decrease verb counts at a word's start only ("lower" in "sunflower")."""
    assert not wr.kcal_below_floor(text, added=True)


# T11.31: the review read as plain words, with no field name and no target that repeats itself.


def _bench_press_week() -> dict:
    """Return the metrics with the one exercise's ID set to bench_press."""
    week = copy.deepcopy(METRICS)
    week["training"]["exercises"][0]["exercise"] = "bench_press"
    return week


@pytest.mark.parametrize(
    "path",
    [
        ("observations", 0, "text"),
        ("hypotheses", 0, "text"),
        ("recommendations", 0, "text"),
        ("recommendations", 1, "text"),
        ("recommendations", 1, "direction"),
        ("recommendations", 1, "population"),
    ],
)
@pytest.mark.parametrize(
    "name", ["average_minus_target", "percent_of_target", "logged_days", "Average_Minus_Target"]
)
def test_a_metric_key_in_a_text_the_coach_reads_is_refused(path, name):
    """A key of <metrics> with an underscore, in any text a person reads, fails metric_name."""
    draft = _with(path, f"The figures show {name} for the client.")
    assert "metric_name" in wr.validate(draft, CHUNKS, METRICS)


def test_a_metric_key_in_a_client_reported_statement_is_refused():
    """A client_reported statement is read by the coach and the client too."""
    draft = _reported({"text": "The client reported their logged_days.", "messages": ["M1"]})
    assert "metric_name" in wr.validate(draft, CHUNKS, METRICS)


def test_an_exercise_id_from_the_metrics_is_refused_and_its_plain_name_passes():
    """A value with an underscore (an exercise ID) is a field name; "the bench press" is not."""
    week = _bench_press_week()
    named = _with(("observations", 2, "text"), "The client did 3 sets of bench_press.")
    plain = _with(("observations", 2, "text"), "The client did 3 sets of the bench press.")
    assert "metric_name" in wr.validate(named, CHUNKS, week)
    assert "metric_name" not in wr.validate(plain, CHUNKS, week)
    assert "metric_name" not in wr.validate(named, CHUNKS, METRICS)


@pytest.mark.parametrize(
    "text",
    [
        "The average kcal intake was 88% of the kcal target.",
        "The client logged 3 sets in 1 of the sessions.",
        "The figures show xaverage_minus_target and logged_days_total.",
        "The client's sleep_score is not one of the week's figures.",
    ],
)
def test_plain_words_a_key_inside_a_word_and_other_names_pass(text):
    """Keys that are plain words, a key inside a longer word and a name not in the metrics pass."""
    draft = _with(("observations", 0, "text"), text)
    assert "metric_name" not in wr.validate(draft, CHUNKS, METRICS)


def test_the_source_range_is_not_read_for_metric_names():
    """The source_range is the source's wording, checked against its chunk only."""
    draft = _with(("recommendations", 1, "source_range"), "logged_days 10-20 sets")
    errors = wr.validate(draft, CHUNKS, METRICS)
    assert "source_range" in errors and "metric_name" not in errors


def test_the_metric_names_are_taken_from_the_metrics_given():
    """Every key with an underscore, the_client included, and no plain word or value without one."""
    names = wr.metric_names(_bench_press_week())
    assert {"average_minus_target", "percent_of_target", "logged_days", "the_client"} <= names
    assert {"bench_press", "top_weight_kg", "average_per_logged_day"} <= names
    assert not {"kcal", "sets", "sessions", "target", "the client"} & names


def test_the_coach_s_edit_may_name_a_metric_key():
    """The coach's words are theirs: check_edit runs no metric_name check."""
    edited = _with(("observations", 0, "text"), "average_minus_target was large this week.")
    assert wr.check_edit(edited, CHUNKS, METRICS) == []


@pytest.mark.parametrize(
    ("current", "proposed", "kept"),
    [
        (2500.0, 2500, False),
        (2973.6, 2974, False),  # rounded
        (2973.6, 2973, False),  # its decimals cut
        (2973.6, 2972, True),
        (2500.0, 2200, True),
        (None, 2200, True),  # no current target: nothing to repeat
    ],
)
def test_a_proposed_target_is_dropped_only_when_it_repeats_the_current_one(current, proposed, kept):
    """A target_kcal equal to the current target, rounded or cut, becomes null; others stay."""
    draft = _kcal(target_kcal=proposed)
    found = wr.without_repeated_target(draft, _metrics(current))
    item = found["recommendations"][0]
    assert item["target_kcal"] == (proposed if kept else None)
    assert item["text"] == draft["recommendations"][0]["text"]
    assert draft["recommendations"][0]["target_kcal"] == proposed  # the input is left as it was


@pytest.mark.parametrize(("change", "kept"), [(0, False), (-300, True), (250, True)])
def test_a_kcal_change_of_0_is_dropped_and_another_kept(change, kept):
    """A 0 change proposes nothing; any other change stays for the checks."""
    found = wr.without_repeated_target(_kcal(kcal_change=change), _metrics(2500.0))
    assert found["recommendations"][0]["kcal_change"] == (change if kept else None)


def test_a_draft_with_nothing_to_drop_is_unchanged():
    """No kcal field, no recommendation list, or an item that is not a mapping: left as it is."""
    good = wr.with_default_fields(_good())
    assert wr.without_repeated_target(good, METRICS) == good
    assert wr.without_repeated_target({"observations": []}, METRICS) == {"observations": []}
    odd = {"recommendations": ["not an item", {"target_kcal": True}]}
    assert wr.without_repeated_target(odd, _metrics(1.0)) == odd
