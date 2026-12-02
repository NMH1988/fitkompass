"""Compare a draft evaluation's results with the committed baseline (T11.12a, as T8.4's check).

    python -m scripts.check_drafts_baseline data/eval_runs/drafts-<date>-<time>.json
    python -m scripts.check_drafts_baseline <run>.json --baseline <another baseline>.json

Run it with -m from the checkout you mean to test. It reads two JSON files and calls nothing: no
key, no network. It prints each rate the results file holds (the precision and recall of food,
weight and workout drafts, and the share of the model's dishes that passed the code checks) with
the baseline's and the lowest allowed, the baseline's minus `config.DRAFT_EVAL_TOLERANCE`; other
models, prompt versions or `--repeat`, and the time to the first draft, are printed as notes, not
failures. A rate the run lost where the baseline had one (nothing drafted of a kind, or no dish
proposed) counts as below (exit 1), unless no message expects that kind; a rate the baseline lacks,
or that neither has, is printed and not compared, except a kind's precision where the run
drafts cards of a kind no message expects and the baseline drafted none, which counts as
below (exit 1).

Exit code 0: no rate is below its limit. 1: a rate is below. 2: a file is missing or broken, or the
two cannot be compared: other or changed fixture messages (a new baseline run is needed), or a
record of either file ended in an error (no credit, an outage: run it again).
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from src import config, eval_drafts, observability


def main(args: Sequence[str] | None = None) -> int:
    """Compare a results file with the baseline and return the exit code."""
    observability.configure_logging()
    parser = argparse.ArgumentParser(description="Compare a draft evaluation with the baseline.")
    parser.add_argument("results", type=Path, help="the results .json a run wrote")
    parser.add_argument(
        "--baseline", type=Path, default=config.DRAFT_EVAL_BASELINE_PATH, help="the baseline"
    )
    options = parser.parse_args(sys.argv[1:] if args is None else args)
    try:
        results = eval_drafts.load_results(options.results)
        baseline = eval_drafts.load_results(options.baseline)
        comparison = eval_drafts.compare(results, baseline, config.DRAFT_EVAL_TOLERANCE)
    except eval_drafts.ResultsFileError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("\n".join(comparison.lines))
    if comparison.below:
        print(f"Below the baseline: {', '.join(comparison.below)}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
