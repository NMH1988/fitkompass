"""Tests for the logo's motion (T11.27): the component's code, its drawing and the state check.

The component (`views/brand_motion.py`, with `views/components/brand_motion.mjs` and `.css`) loads
nothing from another host, stores nothing, never builds markup and receives only a checked state
and a fixed label from `src/i18n/`. Its drawing is the logo file, reached by structure from the
stylesheet. The pages' moments are tested in the pages' own AppTest files.
"""

import ast
import json
import re
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda
from streamlit.testing.v1 import AppTest

from src import config, i18n
from views import brand_motion

ROOT = Path(__file__).resolve().parent.parent
VIEW = ROOT / "views" / "brand_motion.py"
COMPONENT = ROOT / "views" / "components" / "brand_motion.mjs"
STYLES = ROOT / "views" / "components" / "brand_motion.css"


def _code_only(text: str) -> str:
    """Return the code with its comments removed, so a word in a comment is no finding."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in text.splitlines())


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
        # Nothing stored: not in the browser's storage, a cookie or the page's state.
        "localStorage",
        "sessionStorage",
        "indexedDB",
        "document.cookie",
        "setStateValue",
        "setTriggerValue",
        "history.",
        "location.",
        # No markup built, parsed or run: the drawing is the component's fixed html.
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "createElement",
        "document.write",
        "eval(",
        "new Function",
        "console.",
    ],
)
def test_the_component_loads_stores_and_builds_nothing(forbidden):
    """The component's code holds no URL, network call, storage, markup or logging."""
    assert forbidden not in _code_only(COMPONENT.read_text(encoding="utf-8"))


def test_the_component_imports_nothing_and_its_styles_load_nothing():
    """No import statement in the component, and no url() or @import in its styles."""
    code = _code_only(COMPONENT.read_text(encoding="utf-8"))
    assert not re.search(r"^\s*import\s", code, flags=re.MULTILINE)
    styles = _code_only(STYLES.read_text(encoding="utf-8"))
    assert "url(" not in styles and "@import" not in styles


def test_the_component_sets_only_its_classes_and_the_label_s_text():
    """The script writes the label with textContent and touches nothing but the root's classes."""
    code = _code_only(COMPONENT.read_text(encoding="utf-8"))
    assert "label.textContent =" in code
    assert re.findall(r"\.(\w+)\s*=(?!=)", code) == ["state", "textContent"]


def test_the_component_stands_still_when_the_system_asks_for_less_motion():
    """The script reads the reduced-motion query; every animation sits in no-preference."""
    code = _code_only(COMPONENT.read_text(encoding="utf-8"))
    assert '"(prefers-reduced-motion: reduce)"' in code and "matchMedia(" in code
    styles = _code_only(STYLES.read_text(encoding="utf-8"))
    query = "@media (prefers-reduced-motion: no-preference) {"
    assert styles.count(query) == 1
    inside = styles.split(query, 1)[1].split("\n}\n", 1)[0]
    outside = styles.replace(inside, "")
    assert inside.count("animation:") == 4
    assert re.findall(r"animation:\s*([^;]+);", outside) == ["none"]
    # The still class (set from the same query) stops them too.
    assert re.search(r"\.fk-still svg > g,\s*\.fk-still svg > rect \{\s*animation: none;", styles)


def test_the_needle_turns_around_the_logo_s_centre_from_the_file_s_angle():
    """The needle (the drawing's g) turns at 32px 32px, every keyframe from and back to 40."""
    styles = _code_only(STYLES.read_text(encoding="utf-8"))
    assert "transform-origin: 32px 32px;" in styles
    assert "rotate(40 32 32)" in config.LOGO_PATH.read_text(encoding="utf-8")
    for name in ("fk-needle-turn", "fk-needle-settle", "fk-needle-wobble"):
        body = styles.split(f"@keyframes {name} {{", 1)[1].split("\n}\n", 1)[0]
        angles = re.findall(r"rotate\((\d+)deg\)", body)
        assert angles[0] == "40" and int(angles[-1]) % 360 == 40, name
    # The dumbbell is the rects after the background's.
    assert "svg > rect ~ rect" in styles


def test_the_drawing_is_the_logo_file_hidden_from_screen_readers():
    """The html is the logo file as it is, aria-hidden, with a role=status line for the state."""
    logo = config.LOGO_PATH.read_text(encoding="utf-8").strip()
    assert logo in brand_motion._HTML
    before, after = brand_motion._HTML.split(logo)
    assert before.endswith('<span class="fk-brand-drawing" aria-hidden="true">')
    assert after == '</span><p class="fk-brand-label" role="status"></p></div>'
    assert "<script" not in brand_motion._HTML.lower()


def test_the_component_receives_only_the_state_and_its_label():
    """The one call of the component passes a key and data with the state and the label only."""
    tree = ast.parse(VIEW.read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_COMPONENT"
    ]
    assert len(calls) == 1
    keywords = {keyword.arg: ast.unparse(keyword.value) for keyword in calls[0].keywords}
    assert keywords == {"key": "key", "data": "{'state': state, 'label': label}"}


@pytest.mark.parametrize("state", brand_motion.STATES)
def test_the_four_states_pass_the_check(state):
    """Working, done, error and idle are the logo's states, each with a label in both languages."""
    assert brand_motion.check_state(state) == state
    for language in i18n.LANGUAGES:
        assert i18n.TEXT[language][f"brand.{state}"]


@pytest.mark.parametrize("state", ["", "Working", "running", "done ", None, 1, ["done"]])
def test_any_other_state_is_refused(state):
    """A state off the list, another case or another type raises before anything is drawn."""
    with pytest.raises(ValueError):
        brand_motion.check_state(state)


@pytest.mark.parametrize("label", ["brand.nope", "", None, "<b>hi</b>"])
def test_a_label_that_is_no_text_of_ours_is_refused(label):
    """Only a key of src/i18n/ becomes the label, never other text."""
    with pytest.raises(ValueError):
        brand_motion.check_label(label)


def test_only_done_and_error_are_played_and_only_on_the_listed_pages():
    """A moment is done or error, kept for one of the pages that play one."""

    def script():
        """Try the refused moments, then keep a done and an error and take them."""
        import streamlit as st

        from views import brand_motion

        refused = 0
        for page, state in (("today", "working"), ("today", "idle"), ("chat", "done")):
            try:
                brand_motion.play(page, state)
            except ValueError:
                refused += 1
        brand_motion.play("today", "error")
        brand_motion.play("today", "done")  # error wins over done
        brand_motion.play("recipes", "done")
        st.text(
            f"{refused} {brand_motion.take_moment('today')} "
            f"{brand_motion.take_moment('today')} {brand_motion.take_moment('recipes')}"
        )

    at = AppTest.from_function(script).run(timeout=60)
    assert not at.exception
    assert at.text[0].value == "3 error None done"


def _logos(at: AppTest) -> list:
    """Return the run's logo components, picked by name."""
    return [
        element
        for element in at.get("bidi_component")
        if element.proto.component_name.endswith(brand_motion.NAME)
    ]


def _shown(script) -> list[dict]:
    """Run a script that draws the logo and return the data each drawn component received."""
    at = AppTest.from_function(script).run(timeout=60)
    assert not at.exception
    return [json.loads(element.proto.json) for element in _logos(at)]


def test_show_draws_the_state_with_its_label_in_the_language_chosen():
    """The data holds the state and the label's text, and nothing else."""

    def script():
        """Draw done in German."""
        import streamlit as st

        from views import brand_motion

        st.session_state["language"] = "de"
        brand_motion.show("done", "logo")

    assert _shown(script) == [{"state": "done", "label": i18n.TEXT["de"]["brand.done"]}]


def test_working_takes_the_logo_away_when_the_work_ends():
    """After the block, the working logo's slot is empty."""

    def script():
        """Run an empty block in the working logo."""
        import streamlit as st

        from views import brand_motion

        st.session_state["language"] = "en"
        with brand_motion.working("logo"):
            pass

    assert _shown(script) == []


def test_a_moment_shows_once():
    """A kept moment is drawn by the run that takes it, and not by the next."""

    def script():
        """Keep a done the first time only, and draw the page's moment every run."""
        import streamlit as st

        from views import brand_motion

        st.session_state["language"] = "en"
        if not st.session_state.get("played"):
            st.session_state["played"] = True
            brand_motion.play("recipes", "done")
        brand_motion.show_moment("recipes", "logo")

    at = AppTest.from_function(script).run(timeout=60)
    assert [json.loads(e.proto.json)["state"] for e in _logos(at)] == ["done"]
    at.run(timeout=60)
    assert _logos(at) == []


def test_two_moments_of_one_save_draw_one_logo():
    """A save that is two moments (a draft's entries completing the week) draws one done logo."""

    def script():
        """Keep done twice the first time, and draw the page's moment."""
        import streamlit as st

        from views import brand_motion

        st.session_state["language"] = "en"
        if not st.session_state.get("played"):
            st.session_state["played"] = True
            brand_motion.play("messages", "done")
            brand_motion.play("messages", "done")
        brand_motion.show_moment("messages", "logo")

    at = AppTest.from_function(script).run(timeout=60)
    assert logo_states(at) == ["done"]


# --- Helpers for the pages' tests ----------------------------------------------------------------


def logo_states(at: AppTest) -> list[str]:
    """Return the state of each logo the run drew, in order."""
    return [json.loads(element.proto.json)["state"] for element in _logos(at)]


def keys_starting(at: AppTest, prefix: str) -> list[str]:
    """Return the keys of the run's containers and elements that start with the prefix."""
    found = []

    def walk(node) -> None:
        """Collect the node's key, then its children's."""
        key = getattr(node, "key", None)
        if isinstance(key, str) and key.startswith(prefix):
            found.append(key)
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(at._tree)
    return found


class WeekLog:
    """Fakes the week's count around a save (6 of 7, then 7 of 7) and records each moment played."""

    def __init__(self, monkeypatch, counts=((6, 7), (7, 7))) -> None:
        """Answer the week's reads with the counts in turn, the last one after; record play()."""
        self.played: list[tuple[str, str]] = []
        answers = iter(counts)
        monkeypatch.setattr(brand_motion, "week_count", lambda user_id: next(answers, counts[-1]))
        play = brand_motion.play

        def recording(page: str, state: str) -> None:
            """Record the moment, then keep it as before."""
            self.played.append((page, state))
            play(page, state)

        monkeypatch.setattr(brand_motion, "play", recording)


class LogoLog:
    """Records the state of each logo drawn, and the last one each time a model is called."""

    def __init__(self, monkeypatch) -> None:
        """Wrap the component's one call, so each drawn state is recorded and still drawn."""
        self.drawn: list[str] = []
        self.labels: list[str] = []
        self.at_call: list[str | None] = []
        self._monkeypatch = monkeypatch
        draw = brand_motion._draw

        def recording(state: str, label: str, key: str) -> None:
            """Record the state and its label, then draw it."""
            self.drawn.append(state)
            self.labels.append(label)
            draw(state, label, key)

        monkeypatch.setattr(brand_motion, "_draw", recording)

    def _record(self) -> None:
        """Record the logo's state now: the last one drawn."""
        self.at_call.append(self.drawn[-1] if self.drawn else None)

    def on_calls(self, model_class: type, method: str) -> None:
        """Record the logo's state whenever this method of a fake model is called."""
        original = getattr(model_class, method)

        def recording(model, *args, **kwargs):
            """Record, then call the fake as before."""
            self._record()
            return original(model, *args, **kwargs)

        self._monkeypatch.setattr(model_class, method, recording)

    def on_structured_calls(self, model_class: type) -> None:
        """Record the logo's state whenever a structured reply of a fake model is asked for."""
        original = model_class.with_structured_output

        def structured(model, schema, **kwargs):
            """Return the fake's runnable, recording at each of its calls."""
            runnable = original(model, schema, **kwargs)

            def reply(messages):
                """Record, then reply as the fake does."""
                self._record()
                return runnable.invoke(messages)

            return RunnableLambda(reply)

        self._monkeypatch.setattr(model_class, "with_structured_output", structured)
