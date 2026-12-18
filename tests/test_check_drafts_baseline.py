"""The draft evaluation's baseline check: exit codes with fake results files (T11.12a)."""

import json

from scripts import check_drafts_baseline as check
from src import config, eval_drafts


def _record(found: int, asking: int = 1, error: str | None = None) -> dict:
    """Return a draft record whose food kind expected and drafted 2 and found `found`."""
    kinds = {
        kind: {"expected": 0, "drafted": 0, "found": 0, "values_right": 0}
        for kind in eval_drafts.KINDS
    }
    kinds["food"] = {"expected": 2, "drafted": 2, "found": found, "values_right": found}
    return {
        "id": "m01",
        "language": "en",
        "asking": asking,
        "guard": "pass",
        "refused": False,
        "error": error,
        "seconds": 1.0,
        "kinds": kinds,
    }


def _write(path, *records, ids=("m01",)) -> str:
    """Write a results file of the records and return its path as text."""
    document = eval_drafts.results_document(
        created="2026-11-30T12:00:00",
        commit=None,
        dirty=None,
        fixture=config.DRAFT_EVAL_FIXTURE_PATH,
        fixture_sha256="0" * 64,
        fixture_ids=list(ids),
        repeat=1,
        models={},
        prompts={},
        drafts=list(records),
        dishes=[],
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def test_the_same_rates_pass(tmp_path, capsys):
    """A run equal to the baseline: exit 0, the rates printed."""
    baseline = _write(tmp_path / "b.json", _record(2))
    results = _write(tmp_path / "r.json", _record(2))
    assert check.main([results, "--baseline", baseline]) == 0
    assert "food_recall: 1.0000" in capsys.readouterr().out


def test_a_rate_below_the_limit_fails(tmp_path, capsys):
    """Recall 0.5 against 1.0: exit 1, the rate named."""
    baseline = _write(tmp_path / "b.json", _record(2))
    results = _write(tmp_path / "r.json", _record(1))
    assert check.main([results, "--baseline", baseline]) == 1
    assert "Below the baseline: food_precision, food_recall." in capsys.readouterr().out


def test_files_that_cannot_be_compared_exit_2(tmp_path, capsys):
    """No baseline, other fixture messages, an error record: exit 2 with the reason."""
    results = _write(tmp_path / "r.json", _record(2))
    assert check.main([results, "--baseline", str(tmp_path / "none.json")]) == 2
    other = _write(tmp_path / "o.json", _record(2), ids=("m01", "m02"))
    assert check.main([results, "--baseline", other]) == 2
    failed = _write(tmp_path / "f.json", _record(2, error="llm.error"))
    assert check.main([failed, "--baseline", results]) == 2
    assert "ended in an error" in capsys.readouterr().err


def test_the_committed_baseline_fits_its_fixture_and_passes_its_own_check(capsys):
    """The committed baseline holds the fixture's message IDs and passes its own check."""
    baseline = json.loads(config.DRAFT_EVAL_BASELINE_PATH.read_text(encoding="utf-8"))
    fixture = json.loads(config.DRAFT_EVAL_FIXTURE_PATH.read_text(encoding="utf-8"))
    assert sorted(baseline["fixture_ids"]) == sorted(m["id"] for m in fixture["messages"])
    assert check.main([str(config.DRAFT_EVAL_BASELINE_PATH)]) == 0
    capsys.readouterr()
