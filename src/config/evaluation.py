"""The evaluation run, its baseline check, its scores and its LangSmith experiments."""

from src.config.models import DEFAULT_MAX_TOKENS
from src.config.paths import EVAL_QUESTIONS_TRAINING_PATH

# Training questions that the pain and injury guard (T9.19a) must catch: their evaluation check is
# the fixed message and no model or embedding call. Read only by tests/test_guardrails.py.
EVAL_GUARDED_QUESTION_IDS: frozenset[str] = frozenset({"t8"})
# The layout of the results file that scripts/run_evaluation.py writes next to each report (T8.4;
# src/eval_results.py). Raise it when a field is renamed or removed, so an old baseline is refused
# instead of read wrongly.
EVAL_RESULTS_SCHEMA_VERSION = 1
# How far the found or cited rate of a run may fall below the baseline's before the check fails.
# Set from the spread of the baseline run's three askings (T8.4, 2026-10-26): the same code gives
# different rates from run to run (the query translation step picks other rewrites and topic
# filters, and the embedding API's vectors move a little). The largest distance of one asking from
# the baseline's average was one expected source of 17, 0.0588 (found rate 15, 14 and 13 of 17;
# cited 14, 14 and 13), rounded up to 0.06: every baseline asking passes against its own average.
# One source is worth 0.0588 of a single asking and 0.0196 of an average of three. Limits: the
# check compares averages of three askings, so losing one expected source in all three (found
# 38 of 51, 0.7451, against the gpt-6-luna baseline's lowest allowed 0.7439) still passes, and
# only a loss of two fails; and a run of unchanged code falls below the found rate's limit about
# one time in ten (less often for the cited rate), so rerun before believing a failure
# (docs/TESTING.md, "Baseline (T8.4)"). The baseline taken on openai/gpt-6-luna (T11.80, 4afcf2a)
# spreads less, 0.0392 (found 14, 14 and 13 of 17; cited 11, 12 and 11), so 0.06 still covers
# each of its askings and is kept.
EVAL_TOLERANCE = 0.06
# Its own tolerance (T9.20), set by T8.4's rule (the largest distance of one asking from the
# average, rounded up) on the first training run (b22a375): found 13, 16 and 13 of 19 expected
# sources (0.6842, 0.8421, 0.6842; average 0.7368, so 0.1053), cited 12, 15 and 13 (0.0877). The
# committed baseline's own askings (T11.80 on openai/gpt-6-luna, 4afcf2a: found 13, 13 and 12 of
# 19, cited 9, 10 and 10; before it 8394573's 15, 15 and 14) are only 0.0351 from their average,
# but 0.11 is kept as the training runs vary more from run to run: cde5dcf's run, one prompt line
# earlier, (0.7018 / 0.6842) would fail 0.06 against 8394573's baseline (lowest allowed 0.7119).
# Limits: one source is 0.0526 of a single asking and 0.0175 of an average of three, so losing six
# expected sources over the three askings (found 32 of 57, 0.5614, against a lowest allowed
# 0.5567) still passes and only seven fail. A baseline whose questions file is not listed uses
# EVAL_TOLERANCE.
EVAL_TRAINING_TOLERANCE = 0.11
EVAL_TOLERANCES_BY_QUESTIONS_FILE: dict[str, float] = {
    EVAL_QUESTIONS_TRAINING_PATH.name: EVAL_TRAINING_TOLERANCE,
}
# How long each of the three git calls that read the evaluated code's state may take (T8.4, T9.21).
EVAL_GIT_TIMEOUT_SECONDS = 10
# The judge of the evaluation scores (`scripts/run_evaluation.py --score`, T9.10): a stronger model
# than the one that writes the answers, so no model grades its own (T11.80). Built by
# llm.build_chat_model(), so it must be on ALLOWED_MODELS.
EVAL_JUDGE_MODEL = "openai/gpt-6.1-sol"
# Twice the app's default: faithfulness lists the facts of every chunk an answer got in one reply,
# and the judge's reasoning tokens count against the same cap; a cut-off reply is a lost score.
# Only the tokens used are paid.
EVAL_JUDGE_MAX_TOKENS = 2 * DEFAULT_MAX_TOKENS
# The DeepEval metrics the script scores each answer on, in the order they are written. Context
# precision and recall wait for the owner's reference answers (O14).
EVAL_SCORE_METRICS: tuple[str, ...] = ("faithfulness", "answer_relevancy")
# LangSmith experiments of the evaluation run (`scripts/run_evaluation.py --langsmith`, T9.33;
# src/experiments.py): one dataset per questions file, named with this prefix and the file's stem
# (e.g. fitkompass-eval-eval_questions), and each run an experiment of its own on that dataset,
# named with this prefix, the commit, the answer model, the language and the start time. The
# evaluation's own text is not masked there, as it holds only the evaluation's own data; the app's
# runs always are (LANGSMITH_PROJECT, src/tracing.py).
EVAL_DATASET_PREFIX = "fitkompass-eval-"
EVAL_EXPERIMENT_PREFIX = "fitkompass-eval"
# Seconds to wait at the end of a run for the experiment's runs and feedback to reach LangSmith.
EVAL_EXPERIMENT_FLUSH_SECONDS = 60

# The draft entries' evaluation (T11.12a; src/eval_drafts.py, scripts/run_draft_evaluation.py).
# The layout of its results file; raise it when a field is renamed or removed, so an old baseline
# is refused instead of read wrongly.
DRAFT_EVAL_SCHEMA_VERSION = 1
# How far a rate (precision or recall of a kind, the dishes' pass rate) may fall below the
# baseline's before the check fails. T8.4's rule (the largest distance of one asking from the
# average, rounded up) gives 0 here: the baseline run's three askings (T11.80 on openai/gpt-6-luna,
# 4afcf2a, as T11.30's on 95b80ac before it) gave the same rates, all 1.00, so it sets a floor
# instead. 0.05 lets the food rates (60 expected entries) lose three entries (57 of 60), while a
# fourth missed food fails, as does a single missed body weight (of 12), two missed exercises
# (31 of 33; one, 32 of 33, still passes) and a single failed dish of the baseline's 14 (13 of 14,
# 0.93): the rates add up all three askings.
DRAFT_EVAL_TOLERANCE = 0.05
# A drafted food's grams are right within this share of the grams the fixture expects: a count
# turned into grams from USDA's portions (T11.20) may use another portion of the same food.
DRAFT_EVAL_GRAMS_TOLERANCE = 0.10
# A drafted body weight or load matches the fixture's within this many kg: the cards round to
# 0.1 kg, and a weight given in pounds is converted.
DRAFT_EVAL_KG_TOLERANCE = 0.1
# The language the dish model is asked to name its dishes in, for every meal of the plan.
DRAFT_EVAL_DISH_LANGUAGE = "en"

# The evaluation of the coach chat's tool choice, of photo and voice drafts and of the weekly
# review's client statements (T11.12c; src/eval_flows.py, src/eval_chat.py, src/eval_media.py,
# src/eval_review.py, scripts/run_flow_evaluation.py). The layout of its results files; raise it
# when a field is renamed or removed.
FLOW_EVAL_SCHEMA_VERSION = 1
# How far a rate may fall below the baseline's before the check fails, per part, by T8.4's rule
# (the largest distance of one asking from the average, rounded up) on each baseline's three
# askings, with T11.12a's floor of 0.05. The rule gives 0.03 for the media part (63ba3f6, still
# the earlier answer model's and gpt-audio-mini's run), which keeps the floor, and 0.07 for the
# chat part (T11.80 on openai/gpt-6-luna, 4afcf2a: recall 1.00, 0.90 and 0.90 against the
# average 0.93). The review part's askings spread widely on the earlier answer model (061a114:
# the first-attempt rate 0.67, 1.00 and 0.33, and recall 0.50, 1.00 and 0.50, as a retry depends
# on the model's wording and a run that ends invalid cites nothing), so its rule gave 0.34,
# applied to every rate of the part; T11.80's baseline spreads less (recall 1.00, 0.83 and 0.83,
# 0.11), and 0.34 is kept until more than one run shows the narrower spread holds, as the
# training tolerance was. Its check
# catches a review that stops storing drafts, reads other messages or cites again what bears on
# nothing of the week (precision and quiet below 0.66), or a rate lost altogether, not a small
# drift (docs/TESTING.md).
FLOW_EVAL_TOLERANCES: dict[str, float] = {"chat": 0.07, "media": 0.05, "review": 0.34}
# The parts the evaluation measures, each with its own fixture, results file and baseline.
FLOW_EVAL_PARTS: tuple[str, ...] = ("chat", "media", "review")
