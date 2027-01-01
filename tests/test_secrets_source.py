"""Tests for the secrets' source (T12.3): the secrets.toml files without Streamlit, or st.secrets.

The API and the scripts read the files themselves, as Streamlit does by default; the pages set
`st.secrets` as the source, so AppTest's secrets and a host's still reach them.
"""

import ast
from pathlib import Path

import pytest
import streamlit as st

from src import config
from src.config import environment
from views import serving

ROOT = Path(__file__).resolve().parent.parent
KEY = "sk-test-from-the-file"
CANARY = "CANARY-secrets-file-3c1d"
# The real reader of the default places, taken before conftest points it at a missing file.
DEFAULT_FILES = environment.secrets_files


def test_the_files_reader_reads_a_key_and_a_section(file_secrets, monkeypatch):
    """With no page's source, the key and a section come from secrets.toml."""
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    file_secrets(f'{config.API_KEY_NAME} = "{KEY}"\n[chat]\ntoken_secret = "{"s" * 40}"\n')
    assert config.get_api_key() == KEY
    assert config.chat_token_secret() == "s" * 40
    assert config.secrets_file_broken() is False


def test_without_a_file_the_environment_is_read(file_secrets, monkeypatch):
    """No secrets.toml: the key comes from the environment, and nothing reads as broken."""
    monkeypatch.setenv(config.API_KEY_NAME, "sk-test-env")
    assert config.get_api_key() == "sk-test-env"
    assert config.secrets_file_broken() is False


def test_a_broken_file_reads_as_broken_and_its_error_quotes_nothing(file_secrets, monkeypatch):
    """A file that cannot be parsed: every secret reads missing, and the error holds no content."""
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    file_secrets(f'{config.API_KEY_NAME} = "{CANARY}\n')
    assert config.secrets_file_broken() is True
    assert config.chat_token_secret() is None
    with pytest.raises(config.SecretsFileError) as raised:
        config.get_api_key()
    assert CANARY not in str(raised.value) and raised.value.__cause__ is None


def test_the_project_s_file_wins_over_the_user_s(tmp_path, monkeypatch):
    """Two files, as Streamlit reads them: the later (the project's) wins, the rest is kept."""
    user, project = tmp_path / "user.toml", tmp_path / "project.toml"
    user.write_text('DEMO_MODE = "true"\nFITKOMPASS_API_DOCS = "true"\n', encoding="utf-8")
    project.write_text('DEMO_MODE = "false"\n', encoding="utf-8")
    monkeypatch.setattr(environment, "secrets_files", lambda: [user, project])
    monkeypatch.delenv(config.DEMO_MODE_NAME, raising=False)
    environment.use_secrets_source(None)
    assert config.demo_mode() is False
    assert config.api_docs_on() is True


def test_the_default_files_are_the_user_s_then_the_project_s(monkeypatch, tmp_path):
    """The same two places as Streamlit's default: the home folder's, then the working folder's."""
    home, work = tmp_path / "home", tmp_path / "work"
    monkeypatch.setattr(Path, "home", lambda: home)
    work.mkdir()
    monkeypatch.chdir(work)
    assert DEFAULT_FILES() == [
        home / ".streamlit" / "secrets.toml",
        work / ".streamlit" / "secrets.toml",
    ]


def test_the_pages_source_is_st_secrets_read_at_each_call(file_secrets, monkeypatch):
    """After use_streamlit_secrets(), st.secrets is read, and a swapped one (AppTest's) counts."""
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    file_secrets(f'{config.API_KEY_NAME} = "{KEY}"\n')
    serving.use_streamlit_secrets()
    monkeypatch.setattr(st, "secrets", {config.API_KEY_NAME: "sk-test-from-st-secrets"})
    assert config.get_api_key() == "sk-test-from-st-secrets"
    environment.use_secrets_source(None)
    assert config.get_api_key() == KEY


def test_the_api_flag_is_off_by_default(file_secrets, monkeypatch):
    """FITKOMPASS_API_DOCS unset: the API serves no OpenAPI document."""
    monkeypatch.delenv(config.API_DOCS_FLAG_NAME, raising=False)
    assert config.api_docs_on() is False
    monkeypatch.setenv(config.API_DOCS_FLAG_NAME, "1")
    assert config.api_docs_on() is True


def _first_call(path: Path) -> str:
    """Return the first call at the top level of a module, as `module.function`."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            func = node.value.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                return f"{func.value.id}.{func.attr}"
        if isinstance(node, ast.Assign):
            return "an assignment"
    return ""


@pytest.mark.parametrize("name", ["app.py", "serve.py"])
def test_the_pages_set_st_secrets_before_anything_else_runs(name):
    """app.py and serve.py make st.secrets the source as their first statement after the imports."""
    assert _first_call(ROOT / name) == "serving.use_streamlit_secrets"


# The one module of the app that switches the secrets' source or reads st.secrets (the pages').
SOURCE_SWITCHER = ROOT / "views" / "serving.py"
APP_FILES = [
    *sorted((ROOT / "src").rglob("*.py")),
    *sorted((ROOT / "views").rglob("*.py")),
    *sorted((ROOT / "scripts").rglob("*.py")),
    ROOT / "app.py",
    ROOT / "serve.py",
]


def _switches_or_reads_st_secrets(path: Path) -> list[int]:
    """Return the lines that call use_secrets_source() or read `st.secrets` in a module."""
    lines = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name == "use_secrets_source":
                lines.append(node.lineno)
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "secrets"
            and isinstance(node.value, ast.Name)
            and node.value.id == "st"
        ):
            lines.append(node.lineno)
    return lines


def test_only_the_pages_serving_module_switches_the_source_or_reads_st_secrets():
    """The source is a process-wide switch for every key: one module sets it, none reads past it."""
    found = {
        str(path.relative_to(ROOT)): lines
        for path in APP_FILES
        if path != SOURCE_SWITCHER and (lines := _switches_or_reads_st_secrets(path))
    }
    assert found == {}
    assert _switches_or_reads_st_secrets(SOURCE_SWITCHER), "the scan no longer finds the switch"
