"""UI tests for the sidebar goal callback when its key is gone or its value is stale (T11.57)."""

import pytest
from streamlit.proto.WidgetStates_pb2 import WidgetState, WidgetStates
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import account, demo
from src.store import db, records
from tests.test_app_my_data import demo_store_is_fresh, start_demo  # noqa: F401  (a fixture)
from views import resources, sidebar

pytestmark = pytest.mark.usefixtures("no_env_key", "demo_store_is_fresh")

SAM = demo.SHARING_GYMER.id  # build_muscle in the demo seed
KIM = demo.OTHER_GYMER.id  # lose_fat in the demo seed


def _pick(monkeypatch, user_id: str) -> AppTest:
    """Start the app in demo mode and pick this user on the start page (their My profile)."""
    at = start_demo(monkeypatch)
    return at.selectbox(key="demo_user_start").set_value(user_id).run(timeout=30)


def _open(at: AppTest, url_path: str) -> AppTest:
    """Open a page by its URL path, as a browser would."""
    at._page_hash = calc_hash(url_path)
    return at.run(timeout=30)


def _goal_state(at: AppTest) -> WidgetState:
    """Return the goal control's widget state as the browser would send it now."""
    widget_id = at.sidebar.segmented_control(key=sidebar.GOAL_KEY).id
    (found,) = [s for s in at._tree.get_widget_states().widgets if s.id == widget_id]
    return found


def _run_with_stale(at: AppTest, stale: WidgetState) -> AppTest:
    """Run with the page's widget states plus one the browser kept from an earlier page."""
    # A browser drops a widget's state only after a run that finished; one ended early, or a click
    # before the finished run reached it, sends the old control's value with the next rerun.
    states = WidgetStates()
    states.widgets.extend(at._tree.get_widget_states().widgets)
    states.widgets.append(stale)
    return at._run(states, timeout=30)


def _spy_on_goal(monkeypatch) -> list[None]:
    """Wrap the goal's callback so a test can see it ran; draw the control after this."""
    calls: list[None] = []
    real = sidebar.change_goal

    def spy() -> None:
        """Count the call, then run the real callback."""
        calls.append(None)
        real()

    monkeypatch.setattr(sidebar, "change_goal", spy)
    return calls


def _stored(user_id: str) -> tuple[int, str]:
    """Return the user's count of profile entries and their stored goal, from the demo store."""
    with db.connect(resources.demo_store()) as conn:
        entries = len(records.list_profile_entries(conn, user_id, user_id))
        return entries, account.load_profile(conn, user_id).goal


def test_a_demo_switch_and_a_goal_pick_in_one_rerun_change_no_goal(monkeypatch):
    """A goal pick in the rerun of a demo switch raises nothing and saves no goal for either."""
    at = _pick(monkeypatch, KIM)
    kim, sam = _stored(KIM), _stored(SAM)
    # Both values in one rerun, as when the browser joins two quick clicks: the switch's callback
    # (it clears the session) runs before the goal's, which used to raise KeyError.
    at.selectbox(key="demo_user").set_value(SAM)
    at.sidebar.segmented_control(key=sidebar.GOAL_KEY).set_value("maintain")
    at.run(timeout=30)
    assert not at.exception
    assert at.session_state["profile"].goal == "build_muscle"
    assert at.sidebar.segmented_control(key=sidebar.GOAL_KEY).value == "build_muscle"
    assert (_stored(KIM), _stored(SAM)) == (kim, sam)


def test_a_stale_goal_with_a_demo_switch_raises_nothing(monkeypatch):
    """The goal's old state sent from Today with a demo switch raises nothing and saves nothing."""
    calls = _spy_on_goal(monkeypatch)
    at = _pick(monkeypatch, SAM)
    stale = _goal_state(at)
    at = _open(at, "today")
    sam, kim = _stored(SAM), _stored(KIM)
    at.selectbox(key="demo_user").set_value(KIM)
    calls.clear()
    at = _run_with_stale(at, stale)
    assert len(calls) == 1  # the stale state reached the callback once, so the test checks it
    assert not at.exception
    assert at.session_state["profile"].goal == "lose_fat"
    assert (_stored(SAM), _stored(KIM)) == (sam, kim)


def test_a_stale_unchanged_goal_writes_no_entry(monkeypatch):
    """The goal's old state sent from Today, with the same goal, adds no profile entry."""
    calls = _spy_on_goal(monkeypatch)
    at = _pick(monkeypatch, SAM)
    stale = _goal_state(at)
    at = _open(at, "today")
    before = _stored(SAM)
    calls.clear()
    at = _run_with_stale(at, stale)
    assert len(calls) == 1  # the stale state reached the callback once, so the test checks it
    assert not at.exception
    assert _stored(SAM) == before


def test_a_goal_pick_in_demo_mode_is_still_saved(monkeypatch):
    """A gymer's real pick still changes the session's goal and saves an entry."""
    at = _pick(monkeypatch, SAM)
    entries, _ = _stored(SAM)
    at.sidebar.segmented_control(key=sidebar.GOAL_KEY).set_value("lose_fat").run(timeout=30)
    assert not at.exception
    assert at.session_state["profile"].goal == "lose_fat"
    assert _stored(SAM) == (entries + 1, "lose_fat")
