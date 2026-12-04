"""Compare a flow evaluation's results with its part's committed baseline (T11.12c, as T11.12a's).

    python -m scripts.check_flows_baseline data/eval_runs/flows-<part>-<date>-<time>.json
    python -m scripts.check_flows_baseline <run>.json --baseline <another baseline>.json

Run it with -m from the checkout you mean to test. It reads two JSON files and calls nothing: no
key, no network. The results file names its part (`chat`, `media` or `review`), which picks the
baseline (`config.FLOW_EVAL_BASELINE_PATHS`) unless `--baseline` names another. It prints each rate
the results file holds with the baseline's and the lowest allowed, the baseline's minus the
part's tolerance (`config.FLOW_EVAL_TOLERANCES`); other models, prompt versions or `--repeat`, and
the times, are printed as notes, not failures. A rate the run lost where the baseline had one
counts as below (exit 1), unless the fixture expects nothing of its kind; a rate the baseline
lacks, or that neither has, is printed and not compared, except a precision where the run made
results of a kind nothing expects and the baseline made none, which counts as below (exit 1).

Exit code 0: no rate is below its limit. 1: a rate is below. 2: a file is missing or broken, or the
two cannot be compared: another part, other or changed fixture items or files (a new baseline run
is needed), or a record of either file ended in an error (run it again).
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from src import config, eval_chat, eval_flows, eval_media, eval_review, observability

SUMMARISERS: dict[str, eval_flows.Summarise] = {
    eval_chat.PART: eval_chat.summarise,
    eval_media.PART: eval_media.summarise,
    eval_review.PART: eval_review.summarise,
}


def main(args: Sequence[str] | None = None) -> int:
    """Compare a results file with its part's baseline and return the exit code."""
    observability.configure_logging()
    parser = argparse.ArgumentParser(description="Compare a flow evaluation with the baseline.")
    parser.add_argument("results", type=Path, help="the results .json a run wrote")
    parser.add_argument("--baseline", type=Path, default=None, help="another baseline file")
    options = parser.parse_args(sys.argv[1:] if args is None else args)
    try:
        results = eval_flows.load_results(options.results, SUMMARISERS)
        baseline_path = options.baseline or config.FLOW_EVAL_BASELINE_PATHS[results["part"]]
        baseline = eval_flows.load_results(baseline_path, SUMMARISERS)
        tolerance = config.FLOW_EVAL_TOLERANCES[results["part"]]
        comparison = eval_flows.compare(results, baseline, tolerance)
    except eval_flows.ResultsFileError as exc:
        print(exc, file=sys.stderr)
        return 2
    print("\n".join(comparison.lines))
    if comparison.below:
        print(f"Below the baseline: {', '.join(comparison.below)}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
