"""The getting started steps worked out from a user's own data (T11.46, criterion A)."""

from datetime import UTC, datetime, timedelta

import pytest

from src import account, config, metrics, onboarding
from src import recipes as recipe_service
from src.profile import UserProfile
from src.store import invitations, records, users
from tests.test_app_today import POLLOCK

COACH = "coach-t1146"
GYMER = "gymer-t1146"
PROFILE = UserProfile(
    weight_kg=70.0, height_cm=175, age=30, sex="female", activity="moderate", goal="maintain"
)


def _marks(steps) -> dict[str, bool]:
    """Return each step's mark by its key."""
    return {step.key: step.done for step in steps}


def _food(conn, day) -> None:
    """Log one food for the gymer on the day."""
    records.add_meal_item(
        conn,
        GYMER,
        consumed_on=day,
        meal="lunch",
        fdc_id=1,
        food_name="Test food",
        grams=100.0,
        kcal=100.0,
        protein_g=10.0,
        carbohydrate_g=10.0,
        fat_g=2.0,
        fiber_g=None,
    )


@pytest.fixture
def world(store_conn):
    """Store a coach and a gymer with a saved profile, unconnected."""
    users.create_user(store_conn, COACH, "coach", "Coach Ola")
    users.create_user(store_conn, GYMER, "gymer", "Mia")
    account.save_profile(store_conn, GYMER, PROFILE, with_weight=True)
    return store_conn


def _connect(conn) -> int:
    """Connect the gymer to the coach through a code, as the app does; return the relationship."""
    code = invitations.create_invitation(conn, COACH).code
    return invitations.accept_invitation(conn, GYMER, code, [])


def _steps(conn, user_id: str, role: str):
    """Return the user's steps as the box reads them today."""
    return onboarding.read_steps(conn, user_id, role, metrics.berlin_day())


def test_the_rules_mark_each_gymer_step():
    """Details, a recent food and a current coach each mark their own step."""
    steps = onboarding.gymer_steps(
        has_profile=True, logged_food=False, relationships=[{"ended_at": None}]
    )
    assert [step.key for step in steps] == list(onboarding.GYMER_STEPS)
    assert _marks(steps) == {"profile": True, "food": False, "coach": True}


def test_an_ended_relationship_does_not_connect_a_gymer():
    """With only an ended relationship the gymer has no coach."""
    steps = onboarding.gymer_steps(
        has_profile=True, logged_food=True, relationships=[{"ended_at": "2026-12-01T10:00:00"}]
    )
    assert _marks(steps)["coach"] is False


@pytest.mark.parametrize(
    ("codes", "relationships", "expected"),
    [
        (1, [], {"code": True, "client": False}),  # a code waits for its client
        (0, [{"ended_at": None}], {"code": True, "client": True}),  # the code was used
        (0, [{"ended_at": "2026-12-01"}], {"code": True, "client": True}),  # an earlier client
        (0, [], {"code": False, "client": False}),  # no code made, or the only one cancelled
    ],
)
def test_the_rules_mark_the_coach_s_code_and_client_steps(codes, relationships, expected):
    """A used code leaves the list, so any relationship also shows that a code was made."""
    steps = onboarding.coach_steps(unused_codes=codes, relationships=relationships, recipe_count=0)
    marks = _marks(steps)
    assert [step.key for step in steps] == list(onboarding.COACH_STEPS)
    assert {key: marks[key] for key in expected} == expected
    assert marks["recipe"] is False


def test_all_done_is_true_only_when_every_step_is_done():
    """The box hides when every step is done."""
    assert onboarding.all_done((onboarding.Step("a", True), onboarding.Step("b", True)))
    assert not onboarding.all_done((onboarding.Step("a", True), onboarding.Step("b", False)))


def test_a_new_gymer_has_only_the_profile_step_done(world):
    """A saved profile and nothing else."""
    assert _marks(_steps(world, GYMER, "gymer")) == {
        "profile": True,
        "food": False,
        "coach": False,
    }


def test_a_gymer_with_a_food_today_and_a_coach_has_every_step_done(world):
    """A food of today and a current coach finish the gymer's steps."""
    _connect(world)
    _food(world, metrics.berlin_day())
    steps = _steps(world, GYMER, "gymer")
    assert onboarding.all_done(steps)


def test_a_food_older_than_the_day_count_does_not_count(world):
    """Only the last GETTING_STARTED_DIARY_DAYS days are read, today included."""
    today = metrics.berlin_day()
    _food(world, today - timedelta(days=config.GETTING_STARTED_DIARY_DAYS))
    assert _marks(_steps(world, GYMER, "gymer"))["food"] is False
    _food(world, today - timedelta(days=config.GETTING_STARTED_DIARY_DAYS - 1))
    assert _marks(_steps(world, GYMER, "gymer"))["food"] is True


def test_a_gymer_whose_relationship_ended_is_not_connected(world):
    """Ending the relationship takes the coach step back."""
    relationship = _connect(world)
    users.end_relationship(world, GYMER, relationship)
    assert _marks(_steps(world, GYMER, "gymer"))["coach"] is False


def test_a_coach_whose_code_was_used_has_both_code_steps_done(world):
    """The code left the unused list when the client joined."""
    _connect(world)
    assert invitations.list_invitations(world, COACH) == []
    marks = _marks(_steps(world, COACH, "coach"))
    assert marks == {"code": True, "client": True, "recipe": False}


def test_a_coach_whose_only_code_expired_has_no_code_step_done(world, monkeypatch):
    """An unused code past its expiry no longer counts as a code made."""
    invitations.create_invitation(world, COACH)
    assert _marks(_steps(world, COACH, "coach"))["code"] is True
    later = datetime.now(UTC) + timedelta(days=config.INVITE_TTL_DAYS, seconds=1)
    monkeypatch.setattr(invitations, "_now", lambda: later)
    assert _marks(_steps(world, COACH, "coach"))["code"] is False


def test_a_coach_who_cancelled_their_only_code_has_no_code_step_done(world):
    """A cancelled code is deleted, and no client joined."""
    made = invitations.create_invitation(world, COACH)
    assert _marks(_steps(world, COACH, "coach"))["code"] is True
    invitations.cancel_invitation(world, COACH, made.id)
    assert _marks(_steps(world, COACH, "coach")) == {
        "code": False,
        "client": False,
        "recipe": False,
    }


def test_a_coach_with_a_recipe_has_the_recipe_step_done(world):
    """Any recipe of the coach's own counts."""
    assert _marks(_steps(world, COACH, "coach"))["recipe"] is False
    recipe_service.save_recipe(
        world, COACH, None, name="Pollock pancake", steps="Fry.", rows=[(POLLOCK, 150.0)]
    )
    assert _marks(_steps(world, COACH, "coach"))["recipe"] is True


def test_reading_the_steps_writes_no_audit_row(world):
    """Every read is the user's own, so the audit log stays as it was."""
    _connect(world)
    before = world.execute("SELECT count(*) FROM audit_log").fetchone()[0]
    _steps(world, GYMER, "gymer")
    _steps(world, COACH, "coach")
    assert world.execute("SELECT count(*) FROM audit_log").fetchone()[0] == before


def test_a_role_with_no_box_has_no_steps(world):
    """A pending account gets no steps."""
    assert _steps(world, GYMER, "pending") == ()
