"""The README capture script's address check and its limits, with no browser started (T9.27)."""

import ast
import re
import sys
import wave
from datetime import date
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from scripts import capture_media

SCRIPT = Path(capture_media.__file__)


@pytest.mark.parametrize("url", ["http://localhost:8501", "http://localhost:8501/"])
def test_the_local_app_is_allowed(url):
    """Only the local app's address passes, given with or without the final slash."""
    assert capture_media.check_app_url(url) == "http://localhost:8501/"


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost:8501",
        "http://localhost:8502",
        "http://localhost",
        "http://127.0.0.1:8501",
        "http://[::1]:8501",
        "http://localhost.example.com:8501",
        "http://localhost:8501@example.com",
        "http://user:pass@localhost:8501",
        "http://localhost:8501/clients",
        "http://localhost:8501/?page=x",
        "http://localhost:8501/#x",
        "http://localhost:99999",
        "http://example.com",
        "localhost:8501",
        "",
    ],
)
def test_any_other_address_is_refused(url):
    """Another scheme, host, port, path, user or a trick in the address is refused."""
    with pytest.raises(ValueError):
        capture_media.check_app_url(url)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("http://localhost:8501/static/js/main.js", True),
        ("https://localhost:8501/", False),
        ("https://fonts.googleapis.com/css", False),
        ("http://localhost:8502/", False),
        ("http://localhost:8501@example.com/", False),
        ("http://example.com/x.png", False),
    ],
)
def test_the_browser_reaches_only_the_local_app(url, allowed):
    """Every HTTP request the page makes off the local app is aborted."""
    assert capture_media.is_app_request(url) is allowed


def test_a_refused_address_starts_nothing(monkeypatch, tmp_path, capsys):
    """A wrong address stops the run before Playwright is imported or a folder is written."""
    monkeypatch.setitem(sys.modules, "playwright", None)  # importing it would fail
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    monkeypatch.setattr(capture_media, "OUTPUT_ROOT", tmp_path / "capture")
    tool = tmp_path / "tool.exe"
    tool.write_text("")
    code = capture_media.main(
        ["--url", "http://example.com", "--browser", str(tool), "--ffmpeg", str(tool)]
    )
    assert code == 2
    assert "localhost:8501" in capsys.readouterr().err
    assert not (tmp_path / "capture").exists()


def test_a_missing_tool_starts_nothing(monkeypatch, tmp_path):
    """A browser or FFmpeg path that is not a file stops the run before anything is written."""
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setattr(capture_media, "OUTPUT_ROOT", tmp_path / "capture")
    missing = str(tmp_path / "missing.exe")
    assert capture_media.main(["--browser", missing, "--ffmpeg", missing]) == 2
    assert not (tmp_path / "capture").exists()


def test_the_readme_capture_needs_ffmpeg_and_the_video_capture_does_not(monkeypatch, tmp_path):
    """The GIF needs FFmpeg; the video's capture checks only the browser (T9.28)."""
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setattr(capture_media, "OUTPUT_ROOT", tmp_path / "capture")
    tool = tmp_path / "tool.exe"
    tool.write_text("")
    assert capture_media.main(["--browser", str(tool)]) == 2
    missing = str(tmp_path / "missing.exe")
    assert capture_media.main(["--video", "--browser", missing]) == 2
    assert not (tmp_path / "capture").exists()


def test_the_video_screenshots_are_the_video_size():
    """The screenshots are 1920 by 1080 at 100%, the video's size, in light mode, no worker."""
    from scripts import make_video

    options = capture_media.context_options()
    assert (options["viewport"]["width"], options["viewport"]["height"]) == make_video.SIZE
    assert "device_scale_factor" not in options
    assert options["service_workers"] == "block" and options["color_scheme"] == "light"


def test_the_refused_draft_words_are_the_apps_own():
    """The capture tells a refused draft by the app's English message, so the two must match."""
    from src import i18n

    assert capture_media.REFUSED_DRAFT in i18n.TEXT["en"]["review.outcome.invalid"]


def test_the_deck_capture_needs_no_ffmpeg_and_is_its_own_mode(monkeypatch, tmp_path):
    """The deck's capture runs with a browser and no FFmpeg, and not with --video (T11.13)."""
    monkeypatch.setattr(capture_media, "OUTPUT_ROOT", tmp_path / "capture")
    browser = tmp_path / "chrome.exe"
    browser.write_text("")
    taken = []
    monkeypatch.setattr(capture_media, "capture", lambda *args, **kwargs: taken.append(kwargs))

    def no_ffmpeg(*args, **kwargs):
        """Fail the test if the GIF's FFmpeg is started."""
        raise AssertionError("FFmpeg was started")

    monkeypatch.setattr(capture_media.subprocess, "run", no_ffmpeg)
    assert capture_media.main(["--deck", "--browser", str(browser)]) == 0
    assert taken == [{"headed": False, "video": False, "deck": True}]
    missing = str(tmp_path / "missing.exe")
    with pytest.raises(SystemExit):
        capture_media.main(["--deck", "--video", "--browser", missing])


def test_the_deck_words_are_the_apps_own():
    """The deck's capture finds the Messages page's parts by the app's English words."""
    from src import i18n

    english = i18n.TEXT["en"]
    assert capture_media.MESSAGE_PLACEHOLDER == english["messages.placeholder"]
    assert capture_media.CONVERSATION == english["messages.pick"]
    assert capture_media.REPLY_TITLE == english["replies.title"]
    assert capture_media.REPLY_APPROVE == english["replies.approve"]
    assert capture_media.AI_LABEL == english["messages.ai_draft"]


def test_the_deck_keys_are_the_pages_own():
    """The button keys the deck's capture presses are the ones the pages give their buttons."""
    from views import drafts

    root = Path(__file__).resolve().parents[1]
    sources = {
        name: (root / "views" / f"{name}.py").read_text(encoding="utf-8")
        for name in ("drafts", "coach_ai_consent", "reply_drafts")
    }
    assert f'key="{capture_media.GIVE_DRAFT_CONSENT}"' in sources["drafts"]
    assert f'key="{capture_media.DRAFT_ENTRIES}"' in sources["drafts"]
    assert 'f"coach_ai_{use}_{thread_id}"' in sources["coach_ai_consent"]
    assert capture_media.TURN_ON_REPLIES == "coach_ai_reply_"
    assert "key=f\"replies_draft_{thread['id']}\"" in sources["reply_drafts"]
    assert capture_media.DRAFT_REPLY == "replies_draft_"
    assert capture_media.DRAFT_CARD == drafts.CARD_KEY_PREFIX


def test_the_welcome_skip_key_is_the_dialog_s_own():
    """The capture closes the welcome dialog (T11.46) by the key its Skip button has."""
    root = Path(__file__).resolve().parents[1]
    source = (root / "views" / "getting_started.py").read_text(encoding="utf-8")
    assert f'key="{capture_media.SKIP_WELCOME}"' in source


def test_the_deck_message_passes_the_guard():
    """The made-up message the deck's gymer sends passes the input guard, so it is drafted."""
    from src import guard

    assert guard.check_text(capture_media.DECK_MESSAGE).allowed


def test_the_notes_message_passes_the_guard():
    """The Capstone capture's second made-up message passes the guard, so the notes read it."""
    from src import guard

    assert guard.check_text(capture_media.NOTES_MESSAGE).allowed


def test_playwright_is_imported_only_where_the_browser_starts():
    """No top-level import of Playwright, so the script's tests run in CI without it."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    top = [node for node in tree.body if isinstance(node, ast.Import | ast.ImportFrom)]
    names = [alias.name for node in top for alias in node.names]
    names += [node.module or "" for node in top if isinstance(node, ast.ImportFrom)]
    assert not any(name.startswith("playwright") for name in names)


def test_the_script_never_reads_the_key_secrets_or_store():
    """The script imports nothing of the app and no code of it names the key, secrets or store."""
    # Nothing of `src`, not even its logging set-up, which reads the secrets file (owner's
    # decision, 2026-11-09, code review round 2).
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    # The module docstring explains these words; the code may not use them.
    tree.body = tree.body[1:]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            modules = [alias.name for alias in node.names] + [getattr(node, "module", "") or ""]
            assert not any(
                m.split(".")[0] in {"src", "scripts", "streamlit", "tomllib", "os", "importlib"}
                for m in modules
            )
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value.lower()
            words = ("secret", "openrouter", "api_key", "data/store", ".sqlite")
            assert not any(word in text for word in words)
        if isinstance(node, ast.Name | ast.Attribute):
            name = node.id if isinstance(node, ast.Name) else node.attr
            assert name not in {"environ", "getenv", "secrets", "get_api_key", "__import__"}


def test_the_output_folder_is_gitignored():
    """The screenshots, frames and GIF go to data/capture/, which .gitignore names."""
    root = Path(__file__).resolve().parents[1]
    assert capture_media.OUTPUT_ROOT == root / "data" / "capture"
    ignored = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/capture/" in ignored


@pytest.mark.parametrize(
    ("today", "monday"),
    [
        (date(2026, 11, 9), date(2026, 11, 2)),  # a Monday
        (date(2026, 11, 15), date(2026, 11, 2)),  # a Sunday
        (date(2026, 11, 11), date(2026, 11, 2)),
    ],
)
def test_the_review_week_is_last_week(today, monday):
    """The week picked for the review is the Monday of the week before today's."""
    assert capture_media.last_monday(today) == monday


def _image(path: Path, box: tuple[int, int, int, int] | None = None) -> Path:
    """Write a white 200x200 PNG, with a black rectangle at `box` if given."""
    image = Image.new("RGB", (200, 200), "white")
    if box is not None:
        ImageDraw.Draw(image).rectangle(box, fill="black")
    image.save(path)
    return path


def test_only_a_frame_that_changed_is_kept(tmp_path):
    """A frame like the last one, or with only a spinner-sized change, is dropped from the GIF."""
    blank = _image(tmp_path / "a.png")
    assert not capture_media.changed(blank, _image(tmp_path / "b.png"))
    assert not capture_media.changed(blank, _image(tmp_path / "c.png", (10, 10, 25, 25)))
    assert capture_media.changed(blank, _image(tmp_path / "d.png", (10, 10, 120, 80)))


def test_the_gif_command_fits_the_readme_limit(tmp_path):
    """FFmpeg is called with a list (no shell), and the GIF is cut at most at 10 seconds."""
    command = capture_media.gif_command(Path("ffmpeg.exe"), tmp_path, 120, tmp_path / "a.gif")
    assert all(isinstance(part, str) for part in command)
    assert float(command[command.index("-t") + 1]) <= 10
    assert command[-1].endswith("a.gif")


def _voice_wav(path: Path, seconds: float, rate: int = 16000) -> Path:
    """Write a mono 16-bit WAV of silence this many seconds long."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(bytes(round(seconds * rate) * 2))
    return path


def _no_ffmpeg(*args, **kwargs):
    """Fail the test if FFmpeg is started."""
    raise AssertionError("FFmpeg was started")


def test_the_capstone_capture_needs_a_voice_note_and_no_ffmpeg(monkeypatch, tmp_path, capsys):
    """--capstone runs with a browser and a voice note, and --voice-note only with it (T11.49)."""
    monkeypatch.setattr(capture_media, "OUTPUT_ROOT", tmp_path / "capture")
    browser = tmp_path / "chrome.exe"
    browser.write_text("")
    note = _voice_wav(tmp_path / "note.wav", 5.0)
    taken = []
    monkeypatch.setattr(capture_media, "capture", lambda *args, **kwargs: taken.append(kwargs))
    monkeypatch.setattr(capture_media.subprocess, "run", _no_ffmpeg)
    assert capture_media.main(["--capstone", "--browser", str(browser)]) == 2
    assert capture_media.main(["--voice-note", str(note), "--browser", str(browser)]) == 2
    assert "--voice-note goes with --capstone" in capsys.readouterr().err
    assert taken == []
    args = ["--capstone", "--voice-note", str(note), "--browser", str(browser)]
    assert capture_media.main(args) == 0
    assert taken == [
        {
            "headed": False,
            "video": False,
            "deck": False,
            "capstone": True,
            "voice_note": note.resolve(),
            "record_seconds": pytest.approx(5.0 + capture_media.VOICE_TAIL_SECONDS),
        }
    ]
    with pytest.raises(SystemExit):
        capture_media.main(["--capstone", "--deck", "--browser", str(browser)])


def test_a_voice_note_inside_the_repo_must_be_in_a_gitignored_folder(monkeypatch, tmp_path):
    """Inside the repo, only data/eval_media/ and data/capture/ hold a voice note (T11.49)."""
    root = tmp_path / "repo"
    monkeypatch.setattr(capture_media, "ROOT", root)
    folders = (root / "data" / "eval_media", root / "data" / "capture")
    monkeypatch.setattr(capture_media, "VOICE_NOTE_FOLDERS", folders)
    for allowed in (folders[0] / "note.wav", folders[1] / "run" / "note.wav"):
        assert capture_media.check_voice_note(_voice_wav(allowed, 3.0))[0] == allowed.resolve()
    for refused in (root / "note.wav", root / "docs" / "note.wav"):
        with pytest.raises(ValueError):
            capture_media.check_voice_note(_voice_wav(refused, 3.0))
    outside = _voice_wav(tmp_path / "tools" / "note.wav", 3.0)
    assert capture_media.check_voice_note(outside)[0] == outside.resolve()


def test_the_real_voice_note_folders_are_gitignored():
    """The two folders a voice note may sit in inside the repo are both in .gitignore."""
    root = Path(__file__).resolve().parents[1]
    ignored = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/capture/" in ignored
    assert any(line.rstrip("/") == "data/eval_media" for line in ignored)
    names = {folder.relative_to(capture_media.ROOT) for folder in capture_media.VOICE_NOTE_FOLDERS}
    assert names == {Path("data/eval_media"), Path("data/capture")}


def test_a_voice_note_must_be_a_short_wav(tmp_path):
    """A file that is not a WAV, an empty one or one too long for the app's limit is refused."""
    not_wav = tmp_path / "note.mp3"
    not_wav.write_bytes(b"ID3")
    fake = tmp_path / "fake.wav"
    fake.write_bytes(b"not a wav")
    empty = _voice_wav(tmp_path / "empty.wav", 0.0)
    long = _voice_wav(tmp_path / "long.wav", capture_media.VOICE_LIMIT_SECONDS, rate=1000)
    for path in (not_wav, fake, empty, long, tmp_path / "missing.wav"):
        with pytest.raises(ValueError):
            capture_media.check_voice_note(path)


def test_the_recording_stops_before_the_app_s_voice_limit():
    """The capture's limit is the app's own, and the fake microphone plays the file once."""
    from src import config

    assert capture_media.VOICE_LIMIT_SECONDS == config.VOICE_MAX_SECONDS
    switches = capture_media.fake_microphone_args(Path("tools") / "note.wav")
    assert "--use-fake-device-for-media-stream" in switches
    assert "--use-fake-ui-for-media-stream" in switches
    assert switches[-1].startswith("--use-file-for-fake-audio-capture=")
    assert switches[-1].endswith("note.wav%noloop")


def test_the_capstone_words_are_the_apps_own():
    """The Capstone capture finds buttons and headings by the app's English words."""
    from src import i18n

    english = i18n.TEXT["en"]
    assert capture_media.VOICE_SOURCE == english["media.source.voice"]
    assert capture_media.DECISION_APPROVE == english["drafts.action.approve"]
    assert capture_media.DECISION_REJECT == english["drafts.action.reject"]
    assert capture_media.DECISIONS_SAVE == english["drafts.save"]
    assert capture_media.NOTES_SAVE == english["client_notes.save"]
    assert capture_media.NOTES_TITLE == english["client_notes.coach_title"]
    assert capture_media.NOTES_NOTHING == english["client_notes.nothing"]
    assert capture_media.MEDIA_TITLE == english["media.title"]
    assert capture_media.COACH_AI_TITLE == english["coach_ai.title"]
    assert english["drafts.ai_label"].startswith(capture_media.DRAFTS_AI_LABEL)
    assert capture_media.CHANGE_VALUES == english["drafts.change"]
    assert english["drafts.already_logged"].startswith(capture_media.ALREADY_LOGGED)


def test_the_capstone_keys_are_the_pages_own():
    """The keys the Capstone capture presses are the ones the pages give their buttons."""
    root = Path(__file__).resolve().parents[1]
    sources = {
        name: (root / "views" / f"{name}.py").read_text(encoding="utf-8")
        for name in ("coach_ai_consent", "client_notes_consent", "media_drafts", "client_notes")
    }
    assert 'f"coach_ai_{use}_{thread_id}"' in sources["coach_ai_consent"]
    assert capture_media.TURN_ON_REVIEWS == "coach_ai_review_"
    assert "key = f\"client_notes_{thread['id']}\"" in sources["client_notes_consent"]
    assert capture_media.ALLOW_NOTES == "client_notes_"
    assert f'key="{capture_media.GIVE_MEDIA_CONSENT}"' in sources["media_drafts"]
    assert f'key="{capture_media.DRAFT_FROM_MEDIA}"' in sources["media_drafts"]
    assert f'key="{capture_media.DRAFT_NOTES}"' in sources["client_notes"]


def test_the_capstone_capture_writes_every_screenshot_the_video_shows():
    """Each screenshot the Capstone script may show is one the --capstone capture writes."""
    from scripts import make_video

    source = SCRIPT.read_text(encoding="utf-8")
    functions = {
        node.name: node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
    }
    # Only `_capstone` and the module's functions it calls, so a shot another mode takes of the
    # same name cannot stand in for one the Capstone capture lost.
    called = {
        node.func.id
        for node in ast.walk(functions["_capstone"])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    written = set()
    for name in {"_capstone"} | (called & functions.keys()):
        segment = ast.get_source_segment(source, functions[name])
        written |= set(re.findall(r'out / "([a-z-]+)\.png"', segment))
    assert make_video.CAPSTONE_SHOTS <= written
