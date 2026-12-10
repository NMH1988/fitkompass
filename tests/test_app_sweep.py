"""A sweep of every page of every role: each opens, and each button press, without an exception.

The page list comes from `navigation.PAGES_BY_ROLE`, so a page added there is swept with no change
here (T11.53). The tests run with no key and the network blocked (tests/conftest.py), so a button
that would reach a model meets the app's own "no key" path; what is checked is that no press
raises. The button sweep runs only under the `sweep` marker, on demand, as it presses each button
from a fresh run and takes minutes (`python -m pytest -m sweep tests/test_app_sweep.py`); as
`pyproject.toml` deselects the marker by default, a button case named alone by its node ID needs
`-m sweep` too.
"""

from collections.abc import Callable
from dataclasses import dataclass

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from src import demo, i18n
from tests.test_app_account import signed_in, start
from tests.test_app_my_data import start_demo
from views import navigation, resources

pytestmark = pytest.mark.usefixtures("no_env_key")

TRACEBACK = "Traceback (most recent call last)"
TIMEOUT = 60


@dataclass(frozen=True)
class Role:
    """A way to reach one role's pages: its key in PAGES_BY_ROLE and how the session starts."""

    name: str
    key: str | None
    begin: Callable[..., AppTest]
    user: demo.DemoUser | None = None


def _guest(monkeypatch, language: str) -> AppTest:
    """Start the app with neither sign-in nor demo mode: the guest's chat."""
    return start(monkeypatch, auth=False, language=language)


def _pending(monkeypatch, language: str) -> AppTest:
    """Start the app signed in with Google but with no account yet: the welcome page."""
    return start(monkeypatch, user=signed_in(), language=language)


def _demo_start(monkeypatch, language: str) -> AppTest:
    """Start the app in demo mode with no user picked: the start page."""
    return start_demo(monkeypatch, language=language)


def _demo(user: demo.DemoUser) -> Callable[..., AppTest]:
    """Return a starter that picks this demo user on the start page."""

    def begin(monkeypatch, language: str) -> AppTest:
        """Start the app in demo mode and pick the user."""
        at = start_demo(monkeypatch, language=language)
        return at.selectbox(key="demo_user_start").set_value(user.id).run(timeout=TIMEOUT)

    return begin


ROLES = (
    Role("guest", None, _guest),
    Role("start", navigation.START, _demo_start),
    Role("pending", navigation.PENDING, _pending),
    Role("coach-alex", "coach", _demo(demo.COACH), demo.COACH),
    Role("gymer-sam", "gymer", _demo(demo.SHARING_GYMER), demo.SHARING_GYMER),
    Role("gymer-kim", "gymer", _demo(demo.OTHER_GYMER), demo.OTHER_GYMER),
)
CASES = [(role, page) for role in ROLES for page in navigation.PAGES_BY_ROLE[role.key]]


def _case_id(case) -> str:
    """Name a (role, page) case for pytest's output."""
    role, page = case
    return f"{role.name}:{page}"


@pytest.fixture(autouse=True)
def fresh_demo_store(monkeypatch):
    """Seed a new demo database for each test, so one test's presses never reach the next."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    resources.demo_store.clear()
    yield
    resources.demo_store.clear()


def _open(role: Role, page: str, monkeypatch, language: str = "en") -> AppTest:
    """Start the role's session and open one of its pages by its URL path."""
    at = role.begin(monkeypatch, language)
    at._page_hash = calc_hash(page)
    return at.run(timeout=TIMEOUT)


def _texts(at: AppTest) -> str:
    """Return the page's markdown, captions, alerts and exceptions as one text."""
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    for kind in ("info", "warning", "success", "error"):
        parts += [str(item.value) for item in getattr(at, kind)]
    return "\n".join(parts)


def _headings(at: AppTest) -> list[str]:
    """Return the run's titles, headers and subheaders."""
    return [h.value for kind in (at.title, at.header, at.subheader) for h in kind]


def _page_title(page: str, language: str) -> str:
    """Return the page's title as the navigation names it, in the language."""
    return i18n.t(navigation._PAGES[page][1], language)


def _problems(at: AppTest) -> list[str]:
    """Return what is wrong with a run: exceptions, error boxes and traceback text."""
    found = [f"exception: {e.value}" for e in at.exception]
    found += [f"error box: {e.value}" for e in at.error]
    if TRACEBACK in _texts(at):
        found.append("traceback text")
    return found


def test_every_role_of_the_page_table_is_swept():
    """Each key of PAGES_BY_ROLE has a role here, so a new role cannot go unswept."""
    assert {role.key for role in ROLES} == set(navigation.PAGES_BY_ROLE)


def test_every_page_is_in_some_role():
    """Every page the app defines is reached by some role, so no page goes unswept."""
    swept = {page for _, page in CASES}
    assert swept == set(navigation._PAGES)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_every_page_opens_cleanly(monkeypatch, case, language):
    """Each page of each role opens with no exception, error box or traceback, in both languages."""
    role, page = case
    at = _open(role, page, monkeypatch, language)
    assert _problems(at) == []
    # Any page but the home: the page itself was drawn, not the role's home in its place (a home
    # page heads its content with its own words, not the navigation's title).
    if page != navigation.PAGES_BY_ROLE[role.key][0]:
        assert _page_title(page, language) in _headings(at)
    # A demo case runs as its own user, so a picker that landed on another user fails.
    if role.user is not None:
        signed_in_as = f"{role.user.display_name} · {i18n.t(f'role.{role.user.role}', language)}"
        assert any(heading.endswith(signed_in_as) for heading in _headings(at))


def _buttons(at: AppTest) -> list:
    """Return the run's buttons in the order AppTest finds them (main area and sidebar)."""
    return list(at.button)


def _button_labels(role: Role, page: str, monkeypatch) -> list[str]:
    """Open the page once and return its buttons' labels, in order."""
    return [b.label for b in _buttons(_open(role, page, monkeypatch))]


@pytest.mark.sweep
@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_every_button_presses_cleanly(monkeypatch, case):
    """Each button of a page, pressed alone from a fresh run with its defaults, raises nothing."""
    role, page = case
    labels = _button_labels(role, page, monkeypatch)
    failures = []
    for index, label in enumerate(labels):
        resources.demo_store.clear()
        at = _open(role, page, monkeypatch)
        buttons = _buttons(at)
        if index >= len(buttons) or buttons[index].label != label:
            failures.append(f"button {index} ({label!r}) not found again on a fresh run")
            continue
        if buttons[index].disabled:
            continue  # a browser user cannot press it either
        at = buttons[index].click().run(timeout=TIMEOUT)
        failures += [f"{label!r}: {e.value}" for e in at.exception]
    assert failures == []
