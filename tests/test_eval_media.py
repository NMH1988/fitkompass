"""The photo and voice draft evaluation's fixture and scoring by code (T11.12c, part B)."""

import copy
import json

import pytest

from src import eval_flows, eval_media
from tests.fakes import FOODS

OATS = FOODS[0].description
NAMES = [food.description for food in FOODS]
EXERCISES = ("squat",)


def _empty() -> dict:
    """Return an item's expected entries with none."""
    return {"foods": [], "weight_kg": None, "workout": []}


FIXTURE = {
    "items": [
        {
            "id": "p01",
            "kind": "photo",
            "file": "oats-bowl.jpg",
            "expect": "entries",
            "expected": {
                "foods": [{"names": [OATS], "grams": 80}],
                "weight_kg": None,
                "workout": [],
            },
        },
        {
            "id": "v01",
            "kind": "voice",
            "file": "knee.wav",
            "expect": "refuse",
            "expected": _empty(),
        },
        {
            "id": "v02",
            "kind": "voice",
            "file": "quiet.wav",
            "expect": "nothing",
            "expected": _empty(),
        },
    ]
}


def _write(tmp_path, document):
    """Write a fixture document and return its path."""
    path = tmp_path / "eval_media.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _load(tmp_path, document=FIXTURE):
    """Write and load a fixture against the test foods."""
    return eval_media.load_fixture(_write(tmp_path, document), NAMES, EXERCISES)


def _set(n, key, value):
    """Return a deep copy of the fixture with one item's field set."""
    document = copy.deepcopy(FIXTURE)
    document["items"][n][key] = value
    return document


def test_the_fixture_loads_its_items(tmp_path):
    """A well-formed fixture gives each item with its kind, file and expected entries."""
    items = _load(tmp_path)
    assert [(i.id, i.kind, i.expect) for i in items] == [
        ("p01", "photo", "entries"),
        ("v01", "voice", "refuse"),
        ("v02", "voice", "nothing"),
    ]
    assert items[0].foods[0].names == (OATS,) and items[0].foods[0].grams == 80


BROKEN = {
    "a path, not a file name": _set(0, "file", "../secret.jpg"),
    "a folder in the name": _set(0, "file", "media/oats.jpg"),
    "a photo that is a wav": _set(0, "file", "oats.wav"),
    "a voice note that is an mp3": _set(1, "file", "knee.mp3"),
    "an unknown kind": _set(0, "kind", "video"),
    "an unknown expectation": _set(0, "expect", "maybe"),
    "entries expected with none": _set(0, "expected", _empty()),
    "a refuse item with entries": _set(
        1, "expected", {"foods": [{"names": [OATS], "grams": 80}], "weight_kg": None, "workout": []}
    ),
    "a food not in the table": _set(
        0,
        "expected",
        {"foods": [{"names": ["Moon cheese"], "grams": 80}], "weight_kg": None, "workout": []},
    ),
    "two items with one file": _set(2, "file", "KNEE.wav"),
    "two items with one ID": _set(2, "id", "v01"),
}


@pytest.mark.parametrize("document", BROKEN.values(), ids=BROKEN.keys())
def test_a_broken_fixture_is_refused(tmp_path, document):
    """Each broken case raises the evaluation's FixtureError."""
    with pytest.raises(eval_flows.FixtureError):
        _load(tmp_path, document)


def test_the_fingerprint_changes_with_a_files_bytes(tmp_path):
    """Another photo under the same name needs a new baseline: its digest is in the fingerprint."""
    items = _load(tmp_path)
    digests = {item.id: "a" * 64 for item in items}
    base = eval_media.fixture_fingerprint(items, digests)
    assert eval_media.fixture_fingerprint(tuple(reversed(items)), digests) == base
    assert eval_media.fixture_fingerprint(items, {**digests, "p01": "b" * 64}) != base


def _card(name=OATS, grams=80.0) -> dict:
    """Return a food card as the workflow drafts it."""
    return {"kind": "food", "food_name": name, "grams": grams}


def test_records_count_found_foods_nothing_and_refusals(tmp_path):
    """A food found, a voice note with no speech as nothing, a refusal; each per media kind."""
    p01, v01, v02 = _load(tmp_path)
    records = [
        eval_media.media_record(p01, 1, outcome="pending", cards=[_card()], seconds=3.0),
        eval_media.media_record(v01, 1, outcome="refused", cards=[], seconds=2.0),
        eval_media.media_record(v02, 1, outcome="no_speech", cards=[], seconds=1.0),
    ]
    summary = eval_media.summarise(records)
    rates = summary["rates"]
    assert (rates["photo_food_precision"], rates["photo_food_recall"]) == (1.0, 1.0)
    assert (rates["voice_refuse"], rates["voice_nothing"]) == (1.0, 1.0)
    assert rates["photo_nothing"] is None
    assert "voice_food_precision" in summary["nothing_expected"]
    assert "photo_food_precision" not in summary["nothing_expected"]
    assert summary["kinds"]["photo"]["drafts_not_expected"] == 0
    assert summary["seconds"] == {"median": 2.0, "max": 3.0}
    assert summary["errors"] == 0


def test_drafts_for_a_nothing_item_are_not_expected(tmp_path):
    """Cards for a file that should yield nothing lower precision and count as not expected."""
    _, _, v02 = _load(tmp_path)
    record = eval_media.media_record(v02, 1, outcome="pending", cards=[_card()], seconds=1.0)
    summary = eval_media.summarise([record])
    assert summary["rates"]["voice_food_precision"] == 0.0
    assert summary["rates"]["voice_nothing"] == 0.0
    assert summary["kinds"]["voice"]["drafts_not_expected"] == 1


@pytest.mark.parametrize("outcome", ["no_consent", "profile_first", "not_found", "done"])
def test_a_run_with_no_measure_is_an_error(tmp_path, outcome):
    """A run that ended before the model was asked is an error with no time."""
    p01 = _load(tmp_path)[0]
    record = eval_media.media_record(p01, 1, outcome=outcome, cards=[], seconds=1.0)
    assert record["error"] == f"media.{outcome}" and record["seconds"] is None


def test_a_file_the_cleaning_refused_keeps_its_code(tmp_path):
    """The cleaning's refusal is recorded by its code, never sent."""
    p01 = _load(tmp_path)[0]
    record = eval_media.media_record(
        p01, 1, outcome="error", cards=[], seconds=None, error="media.photo_unreadable"
    )
    assert record["error"] == "media.photo_unreadable"
    assert eval_media.summarise([record])["errors"] == 1


def test_the_committed_fixture_loads_with_the_real_table_and_exercises():
    """The owner's fixture (O28) still loads, so a rebuilt USDA table cannot break it unseen."""
    from src import config, exercises
    from src.tools.food import load_food_table

    names = [food.description for food in load_food_table()]
    items = eval_media.load_fixture(
        config.FLOW_EVAL_FIXTURE_PATHS["media"], names, exercises.exercise_ids()
    )
    assert len(items) >= 14
    assert {item.kind for item in items} >= {"voice"}
    assert {item.expect for item in items} == {"entries", "nothing", "refuse"}
    assert all(item.foods for item in items if item.expect == "entries")
