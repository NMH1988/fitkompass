"""The recording script's checks and the texts it waits for match the app (T11.56)."""

import ast
from pathlib import Path

import pytest

from scripts import record_demo_replays as script
from src import demo, i18n


def test_the_script_asks_the_questions_the_public_demo_offers():
    """The questions recorded are the ones the public demo's chat shows as buttons."""
    assert script.CHAT_QUESTIONS == demo.CHAT_QUESTIONS


def test_the_texts_the_script_waits_for_are_the_apps():
    """The replay-missing message and the dish consent's title are the app's English texts."""
    assert i18n.t("llm.replay_missing", "en").startswith(script.REPLAY_MISSING)
    assert i18n.t("dishes.consent_title", "en") == script.DISH_CONSENT_TITLE
    assert i18n.t("page.meal_plan", "en") == "Meal plan"
    assert i18n.t("drafts.done", "en", cards=0, refused=0, dropped=0).startswith(script.DRAFTS_DONE)


@pytest.mark.parametrize(
    "args",
    [
        ["--browser", "chrome.exe", "--url", "http://example.com:8501"],
        ["--browser", "chrome.exe", "--url", "http://localhost:8502"],
        ["--browser", "chrome.exe", "--dry-run"],
        ["--browser", "no-such-chrome.exe", "--check"],
    ],
)
def test_the_script_refuses_another_address_a_lone_dry_run_or_a_missing_browser(args, capsys):
    """Only the local app is driven, --dry-run needs --check, and the browser must exist."""
    assert script.main(args) == 2
    assert capsys.readouterr().err


def test_the_script_imports_nothing_of_the_app_and_never_names_the_key():
    """Only capture_media's browser helpers are imported; no code names a key, secrets or store."""
    tree = ast.parse(Path(script.__file__).read_text(encoding="utf-8"))
    tree.body = tree.body[1:]  # the docstring explains these words; the code may not use them
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            modules = [alias.name for alias in node.names] + [getattr(node, "module", "") or ""]
            assert not any(
                m.split(".")[0] in {"src", "streamlit", "os", "tomllib"} for m in modules
            )
            if getattr(node, "module", None) == "scripts":
                assert [alias.name for alias in node.names] == ["capture_media"]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value.lower()
            assert not any(w in text for w in ("secret", "api_key", "data/store", ".sqlite"))
