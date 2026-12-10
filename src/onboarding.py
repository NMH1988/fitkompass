"""The getting started steps of a new coach or gymer (T11.46): which ones their own data shows done.

Every mark is worked out again on each run from the user's own records, through existing store
reads with their own ID: a user's own read writes no audit row (`access.authorise_read()`), and
`users.list_relationships()` returns the other side's display name, the read T9.12 allows
unaudited, which the box never shows. Nothing is stored, so the box has no memory of an earlier
run. A gymer's steps end at connecting with a coach and name no AI consent or sharing scope: an
Art. 9 consent must be freely given, so the app never lists one as a step to do.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

from src import account, config
from src.store import invitations, recipes, records, users

# The steps of each role, in the order the box shows them.
GYMER_STEPS = ("profile", "food", "coach")
COACH_STEPS = ("code", "client", "recipe")


@dataclass(frozen=True)
class Step:
    """One step of the getting started box: its key and whether the user's data shows it done."""

    key: str
    done: bool


def gymer_steps(
    *, has_profile: bool, logged_food: bool, relationships: list[dict]
) -> tuple[Step, ...]:
    """Return a gymer's steps: details saved, a recent food logged, a coach connected now."""
    # An ended relationship leaves the gymer with no coach, so it does not count.
    connected = any(found["ended_at"] is None for found in relationships)
    return (
        Step("profile", has_profile),
        Step("food", logged_food),
        Step("coach", connected),
    )


def coach_steps(
    *, unused_codes: int, relationships: list[dict], recipe_count: int
) -> tuple[Step, ...]:
    """Return a coach's steps: a code made, a first client joined, a first recipe added."""
    # A used code leaves the list of unused ones and a cancelled one is deleted, so any client,
    # current or not, also shows that a code was made.
    any_client = bool(relationships)
    return (
        Step("code", unused_codes > 0 or any_client),
        Step("client", any_client),
        Step("recipe", recipe_count > 0),
    )


def read_steps(conn: sqlite3.Connection, user_id: str, role: str, today: date) -> tuple[Step, ...]:
    """Return the user's steps from their own data; none for a role with no box."""
    # Store errors (NotFound, account.AccountError) reach the caller, which leaves the box out.
    if role == "gymer":
        start = today - timedelta(days=config.GETTING_STARTED_DIARY_DAYS - 1)
        return gymer_steps(
            has_profile=account.has_profile_entries(conn, user_id),
            logged_food=bool(records.list_meal_items(conn, user_id, user_id, start, today)),
            relationships=users.list_relationships(conn, user_id),
        )
    if role == "coach":
        return coach_steps(
            # An expired code can no longer bring a client in, so it does not count as made.
            unused_codes=sum(
                not code["expired"] for code in invitations.list_invitations(conn, user_id)
            ),
            relationships=users.list_relationships(conn, user_id),
            recipe_count=len(recipes.list_recipes(conn, user_id)),
        )
    return ()


def all_done(steps: tuple[Step, ...]) -> bool:
    """Return True when every step is done (or there is none), so the box is not shown."""
    return all(step.done for step in steps)
