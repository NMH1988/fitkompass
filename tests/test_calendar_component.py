"""Tests for the Calendar page's browser component (T11.39): its JavaScript and its styles.

The grid's pure part is tested with Node's built-in test runner (`tests/js/calendar.test.mjs`, no
npm package): this file runs it, and skips when Node is not installed, except in CI, where a missing
Node fails. The other tests read the component's code: it loads nothing from another host, keeps
nothing in the browser, and shows text only as text.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "views" / "components" / "calendar.mjs"
STYLES = ROOT / "views" / "components" / "calendar.css"
NODE_TESTS = ROOT / "tests" / "js" / "calendar.test.mjs"


def _code_only(text: str) -> str:
    """Return the JavaScript with its comments removed, so a word in a comment is not a finding."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in text.splitlines())


def test_the_grid_s_pure_part_passes_its_node_tests():
    """`node --test` on the component's tests passes (the dots: known kinds, fixed order)."""
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("Node is missing in CI: the component's tests did not run")
        pytest.skip("Node is not installed")
    done = subprocess.run(
        [node, "--test", str(NODE_TESTS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, (done.stdout + done.stderr)[-4000:]
    assert re.search(r"pass (\d+)", done.stdout).group(1) != "0"


@pytest.mark.parametrize(
    "forbidden",
    [
        # Nothing loaded or sent anywhere.
        "http://",
        "https://",
        "import(",
        "fetch(",
        "XMLHttpRequest",
        "sendBeacon",
        "EventSource",
        "WebSocket",
        # Nothing kept in the browser: a pick goes back to Python as a trigger value only.
        "localStorage",
        "sessionStorage",
        "indexedDB",
        "document.cookie",
        "setStateValue",
        "history.",
        "location.",
        # Text is shown as text, never parsed as HTML or run as code.
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "console.",
    ],
)
def test_the_component_loads_nothing_and_keeps_nothing(forbidden):
    """The component's code holds no URL, storage, HTML parsing or logging."""
    assert forbidden not in _code_only(COMPONENT.read_text(encoding="utf-8"))


def test_the_component_imports_nothing_and_its_styles_load_nothing():
    """No import statement in the component, and no url() or @import in its styles."""
    code = _code_only(COMPONENT.read_text(encoding="utf-8"))
    assert not re.search(r"^\s*import\s", code, flags=re.MULTILINE)
    styles = STYLES.read_text(encoding="utf-8")
    assert "url(" not in styles and "@import" not in styles


def test_the_component_sends_back_only_a_pick_or_a_month_step():
    """Its only trigger values are `pick` and `month`, the ones the page checks."""
    code = _code_only(COMPONENT.read_text(encoding="utf-8"))
    assert set(re.findall(r'setTriggerValue\("([a-z]+)"', code)) == {"pick", "month"}
