"""What T11.12c's evaluation parts share: rates, times, the fingerprint, the results, the check.

Each part (`src/eval_chat.py` for the coach chat's tool choice, `src/eval_media.py` for photo and
voice drafts) scores its own records and summarises them into a dict with at least:

- `rates`: the rates the check compares (higher is better; None when there is nothing to divide by);
- `nothing_expected`: the names of precision rates of a kind the fixture expects nothing of: None
  there means nothing of it was made either (not a loss), and a value means stray results;
- `errors`: how many records ended in an error (the check then refuses the file);
- `seconds`: the median and the largest time of the records that measured the model.

The results file holds IDs, counts, rates and durations only, never a question's, a message's or a
file's content, so the owner's baseline can be committed, as T11.12a's.
"""

import hashlib
import json
import re
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src import config, eval_drafts

KIND = "flow_evaluation"
# A fixture ID goes into the results file, so it is a short plain name, never text.
ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")

Summarise = Callable[[Sequence[Mapping]], dict[str, Any]]


# One error for every evaluation fixture, as part B checks its entries with T11.12a's code.
FixtureError = eval_drafts.FixtureError


class ResultsFileError(ValueError):
    """A results file cannot be read or compared; `str()` says why (no content of a fixture)."""


def rate(part: int, whole: int) -> float | None:
    """Return part / whole to four decimals, or None when there is nothing to divide by."""
    return None if whole == 0 else round(part / whole, 4)


def times(values: Sequence[float]) -> dict[str, float | None]:
    """Return the median and the largest of some durations in seconds (None for none)."""
    if not values:
        return {"median": None, "max": None}
    return {"median": round(statistics.median(values), 3), "max": round(max(values), 3)}


def fingerprint(content: object) -> str:
    """Return a SHA-256 of a fixture's parsed content, the same whatever the file's line endings."""
    text = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_json(path: Path, owner_task: str) -> object:
    """Read a fixture's JSON; raise FixtureError naming the file, never its content."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FixtureError(f"No fixture at {path.name}: the owner's task {owner_task}.") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureError(
            f"The fixture {path.name} cannot be read ({type(exc).__name__})."
        ) from None


def check_id(value: object, where: str) -> str:
    """Return a fixture ID, checked: letters, digits, '-' or '_', at most 40."""
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise FixtureError(f"{where}.id: letters, digits, '-' or '_', at most 40.")
    return value


def unique_ids(ids: Sequence[str], what: str) -> None:
    """Raise FixtureError when two items share an ID."""
    if len(set(ids)) != len(ids):
        raise FixtureError(f"Each {what} has its own ID.")


def results_document(
    *,
    part: str,
    summarise: Summarise,
    created: str,
    commit: str | None,
    dirty: bool | None,
    fixture: Path,
    fixture_sha256: str,
    fixture_ids: Sequence[str],
    repeat: int,
    models: Mapping[str, str],
    prompts: Mapping[str, str],
    records: Sequence[Mapping],
) -> dict[str, Any]:
    """Return a part's results file content: IDs, counts, rates and times only."""
    return {
        "schema": config.FLOW_EVAL_SCHEMA_VERSION,
        "kind": KIND,
        "part": part,
        "created": created,
        "commit": commit,
        "dirty": dirty,
        "fixture": fixture.name,
        # A fingerprint of what the run was given (no text): a changed item under the same ID
        # makes another fixture, which needs a new baseline.
        "fixture_sha256": fixture_sha256,
        "fixture_ids": sorted(fixture_ids),
        "repeat": repeat,
        "models": dict(models),
        "prompts": dict(prompts),
        "records": list(records),
        "summary": summarise(records),
    }


def write_results(document: Mapping, path: Path) -> Path:
    """Write a results file as JSON and return its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_results(path: Path, summarisers: Mapping[str, Summarise]) -> dict[str, Any]:
    """Read a results file of a known part and check its shape; raise ResultsFileError if not."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ResultsFileError(f"No results file at {path}.") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResultsFileError(f"{path.name} cannot be read ({type(exc).__name__}).") from None
    if not isinstance(document, Mapping) or document.get("kind") != KIND:
        raise ResultsFileError(f"{path.name} is not a flow evaluation's results file.")
    if document.get("schema") != config.FLOW_EVAL_SCHEMA_VERSION:
        raise ResultsFileError(
            f"{path.name} has another layout (schema {document.get('schema')!r}, "
            f"this code reads {config.FLOW_EVAL_SCHEMA_VERSION}): take a new run."
        )
    part = document.get("part")
    summarise = summarisers.get(part) if isinstance(part, str) else None
    if summarise is None:
        raise ResultsFileError(f"{path.name} names no part this code knows.")
    try:
        summary = summarise(document["records"])
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ResultsFileError(f"{path.name} has a broken record ({type(exc).__name__}).") from None
    ids = document.get("fixture_ids")
    if not isinstance(ids, list) or not all(isinstance(found, str) for found in ids):
        raise ResultsFileError(f"{path.name} has no list of fixture IDs.")
    sha = document.get("fixture_sha256")
    if not isinstance(sha, str) or not _SHA256.fullmatch(sha):
        raise ResultsFileError(f"{path.name} has no fingerprint of its fixture.")
    # The summary is worked out again from the records, so a hand-edited summary changes nothing.
    return {**document, "summary": summary}


@dataclass(frozen=True)
class Comparison:
    """The check's printed lines and the names of the rates below the baseline's limit."""

    lines: tuple[str, ...]
    below: tuple[str, ...]


def _note_lines(results: Mapping, baseline: Mapping) -> list[str]:
    """Return notes on what differs but does not stop the comparison, and the times."""
    notes = [
        f"Note: other {what} than the baseline's."
        for field, what in (
            ("models", "models"),
            ("prompts", "prompt versions"),
            ("repeat", "--repeat"),
        )
        if results.get(field) != baseline.get(field)
    ]
    run, base = results["summary"]["seconds"], baseline["summary"]["seconds"]
    if None not in (run["median"], base["median"]):
        notes.append(
            f"Time: median {run['median']:.2f} s (baseline {base['median']:.2f} s), "
            f"max {run['max']:.2f} s; not checked."
        )
    return notes


def compare(results: Mapping, baseline: Mapping, tolerance: float) -> Comparison:
    """Compare each rate with the baseline's minus the tolerance; raise if they cannot be."""
    if results["part"] != baseline["part"]:
        raise ResultsFileError("The run and the baseline measure different parts.")
    if (
        sorted(results["fixture_ids"]) != sorted(baseline["fixture_ids"])
        or results["fixture_sha256"] != baseline["fixture_sha256"]
    ):
        raise ResultsFileError(
            "The run's fixture differs from the baseline's (a new or changed item): "
            "a new baseline run is needed."
        )
    for name, document in (("The run", results), ("The baseline", baseline)):
        if document["summary"]["errors"]:
            raise ResultsFileError(
                f"{name} has {document['summary']['errors']} record(s) that ended in an error "
                "(no credit, an outage, a file the cleaning refused): its rates do not measure "
                "the code; run it again."
            )
    nothing_expected = set(results["summary"]["nothing_expected"])
    lines, below = [], []
    for name, value in results["summary"]["rates"].items():
        base = baseline["summary"]["rates"].get(name)
        if value is None and base is None:
            lines.append(f"{name}: none in either; nothing to compare.")
        elif value is None and name in nothing_expected:
            lines.append(f"{name}: none, nothing of this kind expected or made; not compared.")
        elif value is None:
            # Nothing to divide by where the baseline had something: the rate is lost.
            lines.append(f"{name}: none, nothing to divide by (baseline {base:.4f}); lost.")
            below.append(name)
        elif base is None and name in nothing_expected:
            # Stray results of a kind nothing expects, where the baseline had none: worse.
            lines.append(f"{name}: {value:.4f} (baseline none); results nothing expects.")
            below.append(name)
        elif base is None:
            lines.append(f"{name}: {value:.4f} (baseline none); not compared, take a new baseline.")
        else:
            lowest = round(base - tolerance, 4)
            lines.append(f"{name}: {value:.4f} (baseline {base:.4f}, lowest allowed {lowest:.4f})")
            if value < lowest:
                below.append(name)
    return Comparison(tuple(lines + _note_lines(results, baseline)), tuple(below))
