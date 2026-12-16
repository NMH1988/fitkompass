"""The flow evaluation's baseline check: exit codes with fake results files (T11.12c)."""

import json

import pytest

from scripts import check_flows_baseline as check
from src import config, eval_chat, eval_flows, eval_media, eval_review


def _chat_record(matched: int, asking: int = 1, error: str | None = None) -> dict:
    """Return a chat record expecting two calls, making two and matching `matched`."""
    return {
        "id": "q1",
        "language": "en",
        "asking": asking,
        "guard": "pass",
        "about": "first",
        "kind": "error" if error else "answer",
        "refused": False,
        "error": error,
        "seconds": None if error else 2.0,
        "expected": 2,
        "made": 2,
        "matched": matched,
        "thread_calls": 1,
        "right_client": 1,
        "list_calls": 1,
        "proposals": 0,
        "answered": error is None,
        "first_markers": False,
        "second_markers": False,
        "calls": [],
    }


def _media_record(found: int, drafted: int = 1, expect: str = "entries") -> dict:
    """Return a photo record expecting one food and finding `found`."""
    kinds = {
        kind: {"expected": 0, "drafted": 0, "found": 0, "values_right": 0}
        for kind in ("food", "weight", "workout")
    }
    expected = 1 if expect == "entries" else 0
    kinds["food"] = {
        "expected": expected,
        "drafted": drafted,
        "found": found,
        "values_right": found,
    }
    return {
        "id": "p01",
        "kind": "photo",
        "asking": 1,
        "expect": expect,
        "outcome": "pending" if drafted else "nothing",
        "refused": False,
        "nothing": not drafted,
        "error": None,
        "seconds": 3.0,
        "kinds": kinds,
    }


def _review_record(found: int, cited: int, expected: int = 2, attempts: int = 1) -> dict:
    """Return a review record of a stored draft expecting `expected` labels."""
    return {
        "id": "w1",
        "language": "en",
        "asking": 1,
        "outcome": "pending",
        "stored": True,
        "error": None,
        "attempts": attempts,
        "seconds": 8.0,
        "expected": expected,
        "cited": cited,
        "found": found,
        "cited_labels": [f"w1-m0{n}" for n in range(1, cited + 1)],
        "statements": cited,
        "read_right": True,
        "left_out": 1,
    }


def _write(path, part, *records, sha="0" * 64, ids=("q1",)) -> str:
    """Write a results file of one part and return its path as text."""
    summarise = check.SUMMARISERS[part]
    document = eval_flows.results_document(
        part=part,
        summarise=summarise,
        created="2026-12-02T12:00:00",
        commit=None,
        dirty=None,
        fixture=config.FLOW_EVAL_FIXTURE_PATHS[part],
        fixture_sha256=sha,
        fixture_ids=list(ids),
        repeat=1,
        models={},
        prompts={},
        records=list(records),
    )
    eval_flows.write_results(document, path)
    return str(path)


def _check(tmp_path, run, baseline, capsys) -> tuple[int, str]:
    """Run the check on two written files; return the exit code and what it printed."""
    code = check.main([run, "--baseline", baseline])
    printed = capsys.readouterr()
    return code, printed.out + printed.err


def test_a_run_equal_to_the_baseline_passes(tmp_path, capsys):
    """Same rates: exit 0, with each rate printed."""
    base = _write(tmp_path / "base.json", "chat", _chat_record(2))
    run = _write(tmp_path / "run.json", "chat", _chat_record(2))
    code, printed = _check(tmp_path, run, base, capsys)
    assert code == 0 and "recall: 1.0000" in printed


def test_a_rate_below_the_tolerance_fails(tmp_path, capsys):
    """Recall from 1.0 to 0.5: exit 1, naming the rate."""
    base = _write(tmp_path / "base.json", "chat", _chat_record(2))
    run = _write(tmp_path / "run.json", "chat", _chat_record(1))
    code, printed = _check(tmp_path, run, base, capsys)
    assert code == 1 and "Below the baseline: recall, precision." in printed


def test_another_part_another_fixture_or_an_error_cannot_be_compared(tmp_path, capsys):
    """A media run against a chat baseline, another fingerprint, an error record: exit 2."""
    base = _write(tmp_path / "base.json", "chat", _chat_record(2))
    media = _write(tmp_path / "media.json", "media", _media_record(1), ids=("q1",))
    other = _write(tmp_path / "other.json", "chat", _chat_record(2), sha="1" * 64)
    failed = _write(tmp_path / "failed.json", "chat", _chat_record(0, error="llm.rate_limited"))
    for run in (media, other, failed):
        assert _check(tmp_path, run, base, capsys)[0] == 2


def test_the_part_picks_its_committed_baseline(tmp_path, capsys, monkeypatch):
    """Without --baseline, the results file's part names the baseline file."""
    base = tmp_path / "eval_baseline_media.json"
    _write(base, "media", _media_record(1), ids=("p01",))
    monkeypatch.setitem(config.FLOW_EVAL_BASELINE_PATHS, "media", base)
    run = _write(tmp_path / "run.json", "media", _media_record(1), ids=("p01",))
    assert check.main([run]) == 0


def test_stray_drafts_where_nothing_is_expected_fail_and_none_pass(tmp_path, capsys):
    """Cards for a nothing item where the baseline drafted none: below; none at all: not lost."""
    base = _write(tmp_path / "base.json", "media", _media_record(0, 0, "nothing"), ids=("p01",))
    stray = _write(tmp_path / "stray.json", "media", _media_record(0, 1, "nothing"), ids=("p01",))
    code, printed = _check(tmp_path, stray, base, capsys)
    assert code == 1 and "photo_food_precision" in printed
    same = _write(tmp_path / "same.json", "media", _media_record(0, 0, "nothing"), ids=("p01",))
    assert _check(tmp_path, same, base, capsys)[0] == 0


def test_a_lost_rate_counts_as_below(tmp_path, capsys):
    """No call made where the baseline had a precision: lost, exit 1."""
    base = _write(tmp_path / "base.json", "chat", _chat_record(2))
    none_made = {**_chat_record(0), "made": 0, "thread_calls": 0, "right_client": 0}
    run = _write(tmp_path / "run.json", "chat", none_made)
    code, printed = _check(tmp_path, run, base, capsys)
    assert code == 1 and "lost" in printed


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps({"kind": "draft_evaluation"}),
        json.dumps({"kind": eval_flows.KIND, "schema": 99}),
        json.dumps({"kind": eval_flows.KIND, "schema": 1, "part": "nutrition", "records": []}),
        json.dumps({"kind": eval_flows.KIND, "schema": 1, "part": "chat", "records": [{}]}),
        json.dumps({"kind": eval_flows.KIND, "schema": 1, "part": ["chat"], "records": []}),
    ],
    ids=[
        "not json",
        "another kind",
        "another schema",
        "an unknown part",
        "a broken record",
        "a part that is no text",
    ],
)
def test_a_broken_results_file_exits_2(tmp_path, capsys, content):
    """Each broken file: exit 2 with a reason, never a traceback."""
    base = _write(tmp_path / "base.json", "chat", _chat_record(2))
    run = tmp_path / "run.json"
    run.write_text(content, encoding="utf-8")
    assert _check(tmp_path, str(run), base, capsys)[0] == 2


def test_a_hand_edited_summary_changes_nothing(tmp_path, capsys):
    """The summary is worked out again from the records, so editing it cannot pass a run."""
    base = _write(tmp_path / "base.json", "chat", _chat_record(2))
    run = tmp_path / "run.json"
    _write(run, "chat", _chat_record(1))
    document = json.loads(run.read_text(encoding="utf-8"))
    document["summary"]["rates"]["recall"] = 1.0
    run.write_text(json.dumps(document), encoding="utf-8")
    assert _check(tmp_path, str(run), base, capsys)[0] == 1


def test_every_part_is_known_to_the_check():
    """Every part the script runs has its summary in the check."""
    assert set(check.SUMMARISERS) == set(config.FLOW_EVAL_PARTS)
    assert check.SUMMARISERS == {
        "chat": eval_chat.summarise,
        "media": eval_media.summarise,
        "review": eval_review.summarise,
    }


def test_a_review_run_below_its_baseline_fails_and_an_equal_one_passes(
    tmp_path, capsys, monkeypatch
):
    """Part C: the same citations pass; one label found of two fails recall, naming it."""
    # The comparison at the floor; part C's own wider tolerance is tested below.
    monkeypatch.setitem(config.FLOW_EVAL_TOLERANCES, "review", 0.05)
    base = _write(tmp_path / "base.json", "review", _review_record(2, 2), ids=("w1",))
    same = _write(tmp_path / "same.json", "review", _review_record(2, 2), ids=("w1",))
    assert _check(tmp_path, same, base, capsys)[0] == 0
    worse = _write(tmp_path / "worse.json", "review", _review_record(1, 1), ids=("w1",))
    code, printed = _check(tmp_path, worse, base, capsys)
    assert code == 1 and "Below the baseline: recall." in printed


def test_a_review_retry_lowers_the_first_attempt_rate(tmp_path, capsys):
    """Part C: a stored draft that took two attempts where the baseline took one fails."""
    base = _write(tmp_path / "base.json", "review", _review_record(2, 2), ids=("w1",))
    retried = _write(
        tmp_path / "retried.json", "review", _review_record(2, 2, attempts=2), ids=("w1",)
    )
    code, printed = _check(tmp_path, retried, base, capsys)
    assert code == 1 and "first_attempt" in printed


def test_each_part_has_its_own_tolerance():
    """The media part keeps the floor; the chat part's askings spread to 0.07, the review's 0.34."""
    assert set(config.FLOW_EVAL_TOLERANCES) == set(config.FLOW_EVAL_PARTS)
    assert config.FLOW_EVAL_TOLERANCES == {"chat": 0.07, "media": 0.05, "review": 0.34}


def test_the_check_uses_the_results_part_s_tolerance(tmp_path, capsys, monkeypatch):
    """The same retry passes within the review part's own tolerance, read by the results' part."""
    monkeypatch.setitem(config.FLOW_EVAL_TOLERANCES, "review", 1.0)
    base = _write(tmp_path / "base.json", "review", _review_record(2, 2), ids=("w1",))
    retried = _write(
        tmp_path / "retried.json", "review", _review_record(2, 2, attempts=2), ids=("w1",)
    )
    code, printed = _check(tmp_path, retried, base, capsys)
    assert code == 0 and "first_attempt" in printed


@pytest.mark.parametrize("part", config.FLOW_EVAL_PARTS)
def test_each_committed_baseline_fits_its_fixture(part, capsys):
    """Each committed baseline loads, holds its part and fixture's IDs, and passes its own check."""
    baseline_path = config.FLOW_EVAL_BASELINE_PATHS[part]
    baseline = eval_flows.load_results(baseline_path, check.SUMMARISERS)
    fixture_path = config.FLOW_EVAL_FIXTURE_PATHS[part]
    if part == eval_review.PART:
        ids = [week.id for week in eval_review.load_fixture(fixture_path)]
    else:
        key = "items" if part == eval_media.PART else "questions"
        ids = [item["id"] for item in json.loads(fixture_path.read_text(encoding="utf-8"))[key]]
    assert baseline["part"] == part
    assert sorted(baseline["fixture_ids"]) == sorted(ids)
    assert check.main([str(baseline_path)]) == 0
    capsys.readouterr()


def test_the_committed_chat_and_review_baselines_name_the_committed_fixtures():
    """A changed chat or review fixture needs a new baseline run: their fingerprints still match."""
    # The media baseline is left out: its fingerprint covers the recordings, never committed.
    chat = eval_flows.load_results(config.FLOW_EVAL_BASELINE_PATHS["chat"], check.SUMMARISERS)
    fixture = eval_chat.load_fixture(config.FLOW_EVAL_FIXTURE_PATHS["chat"])
    assert chat["fixture_sha256"] == eval_chat.fixture_fingerprint(fixture)
    review = eval_flows.load_results(config.FLOW_EVAL_BASELINE_PATHS["review"], check.SUMMARISERS)
    weeks = eval_review.load_fixture(config.FLOW_EVAL_FIXTURE_PATHS["review"])
    assert review["fixture_sha256"] == eval_review.fixture_fingerprint(weeks)
