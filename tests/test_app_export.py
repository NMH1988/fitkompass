"""UI tests for the session summary download button in the sidebar (T5.2, AC-9)."""

import ast
import re
from pathlib import Path

import pytest
import streamlit as st
from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest

from src import chat, config, i18n, llm
from src.rag import store
from tests.fakes import (
    PROFILE,
    ScriptedChatModel,
    ScriptedTranslator,
    build_fixture_index,
    open_fixture_index,
    pdf_text,
    separate_translation_model,
)

APP = Path(__file__).resolve().parent.parent / "app.py"
CHAT_PAGE = APP.parent / "views" / "pages.py"

pytestmark = pytest.mark.usefixtures("no_env_key")


@pytest.fixture(scope="module")
def index_path(tmp_path_factory):
    """Build the fixture index once for the module and return its directory."""
    return build_fixture_index(tmp_path_factory.mktemp("index") / "chroma")


@pytest.fixture(autouse=True)
def fakes(tmp_path, monkeypatch, index_path):
    """Give the app the fixture index, test prompts, a scripted model and fresh caches."""
    for name in ("ANSWER_PROMPT_PATH", "QUERY_TRANSLATION_PROMPT_PATH"):
        prompt = tmp_path / f"{name}.md"
        prompt.write_text("Test prompt.", encoding="utf-8")
        monkeypatch.setattr(config, name, prompt)
    monkeypatch.setattr(config, "ANSWER_WORDS_PER_SECOND", 0)
    monkeypatch.setattr(store, "open_index", lambda **_: open_fixture_index(index_path))
    monkeypatch.setattr(chat, "manifest_by_id", lambda: {})
    model, translator = (
        ScriptedChatModel(replies=[AIMessage("Four meals [S1].")]),
        ScriptedTranslator(),
    )

    separate_translation_model(monkeypatch)

    def build(name: str = config.DEFAULT_ANSWER_MODEL, *args, **kwargs):
        """Return the fake translator for the query translation model, else the answer fake."""
        return translator if name == config.QUERY_TRANSLATION_MODEL else model

    monkeypatch.setattr(llm, "build_chat_model", build)
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _start(profile=None, language=None) -> AppTest:
    """Run the app once, with this profile in the session (None: no profile), in a language."""
    at = AppTest.from_file(str(APP))
    at.secrets["UNRELATED"] = "x"
    if language is not None:
        at.session_state["language"] = language
    if profile is not None:
        at.session_state["profile"] = profile
    return at.run(timeout=30)


def _button(at: AppTest):
    """Return the sidebar's summary download button."""
    (button,) = at.sidebar.download_button
    return button


def test_the_button_is_in_the_sidebar_and_off_in_an_empty_session():
    """A new session shows the button in the sidebar, switched off with a hint on what to do."""
    at = _start()
    assert not at.exception
    button = _button(at)
    assert button.label == config.PDF_BUTTON_LABEL
    assert button.disabled
    assert button.help == config.PDF_BUTTON_EMPTY_HELP
    assert not at.download_button(key="summary_pdf").value


def test_the_button_is_on_once_a_profile_is_added():
    """With a profile there is something to export: the button is on and says what it gives."""
    button = _button(_start(PROFILE))
    assert not button.disabled
    assert button.help == config.PDF_BUTTON_HELP


def test_the_button_is_on_after_a_question_without_a_profile():
    """After one question, the button is on even without a profile."""
    at = _start()
    at.chat_input(key="chat_input").set_value("How much protein per meal?").run(timeout=30)
    assert not at.exception
    assert not _button(at).disabled


def test_the_button_sits_after_the_theme_hint_and_before_the_last_answer_card():
    """In the sidebar, the button comes after the theme hint and before "Last answer"."""
    # The chat page's sidebar is drawn in views/pages.py since T9.5 (st.navigation).
    source = CHAT_PAGE.read_text(encoding="utf-8")
    sidebar = source.split("with st.sidebar:", 1)[1]
    assert sidebar.index('t("theme.hint")') < sidebar.index("download_slot = st.empty()")
    assert sidebar.index("download_slot = st.empty()") < sidebar.index("last_answer_slot")


def test_the_button_is_drawn_once_per_run_after_the_main_area():
    """The slot is filled once, after the main area, so the PDF holds the turn that just ran."""
    source = CHAT_PAGE.read_text(encoding="utf-8")
    assert source.count("download_slot.container()") == 1
    assert "        _tabs()\n    with download_slot.container():" in source


def test_the_pdf_is_built_only_on_click_and_never_written():
    """data= is a function (built on click) and the app writes no file for the PDF."""
    source = (APP.parent / "views" / "export.py").read_text(encoding="utf-8")
    body = source.split("def summary_download", 1)[1].split("\ndef ", 1)[0]
    assert "data=build," in body
    assert 'on_click="ignore"' in body
    for writes in ("open(", ".write_bytes", ".write_text", "tempfile"):
        assert writes not in body


def test_the_pdf_built_on_click_holds_the_turn_that_just_ran(monkeypatch):
    """The button's build function gives a PDF with the profile and the question just asked."""
    built = _recorded_builds(monkeypatch)
    at = _start(PROFILE)
    at.chat_input(key="chat_input").set_value("How much protein per meal?").run(timeout=30)
    assert not at.exception
    text = pdf_text(built[-1]())
    assert "Question 1 How much protein per meal? Answer Four meals [S1]." in text
    assert "Weight 80 kg" in text
    assert config.DISCLAIMER in text


def test_after_new_chat_the_pdf_holds_only_the_new_chat(monkeypatch):
    """ "New chat" starts the summary again: the PDF holds only the question asked after it."""
    model = ScriptedChatModel(replies=[AIMessage("Four meals [S1]."), AIMessage("Creatine [S1].")])
    separate_translation_model(monkeypatch)
    monkeypatch.setattr(llm, "build_chat_model", lambda name=None, *a, **k: _pick(name, model))
    built = _recorded_builds(monkeypatch)
    at = _start(PROFILE)
    at.chat_input(key="chat_input").set_value("How much protein per meal?").run(timeout=30)
    at.button(key="new_chat").click().run(timeout=30)
    at.chat_input(key="chat_input").set_value("Does creatine help?").run(timeout=30)
    assert not at.exception
    text = pdf_text(built[-1]())
    assert "Question 1 Does creatine help?" in text
    assert "How much protein per meal?" not in text


def _pick(name: str | None, model: ScriptedChatModel):
    """Return a fresh translator for the query translation model, else the answer model."""
    return ScriptedTranslator() if name == config.QUERY_TRANSLATION_MODEL else model


def _recorded_builds(monkeypatch) -> list:
    """Record the data function of every download button the app draws."""
    built = []
    real_button = st.download_button

    def recording_button(*args, **kwargs):
        """Record the data function the app passes, then draw the real button."""
        built.append(kwargs["data"])
        return real_button(*args, **kwargs)

    monkeypatch.setattr(st, "download_button", recording_button)
    return built


def test_the_german_ui_downloads_a_german_pdf(monkeypatch):
    """In German the button builds the PDF in German; the answer stays as the model wrote it."""
    built = _recorded_builds(monkeypatch)
    at = _start(PROFILE, language="de")
    at.chat_input(key="chat_input").set_value("Wie viel Protein pro Mahlzeit?").run(timeout=30)
    assert not at.exception
    assert _button(at).label == i18n.t("pdf.label", "de")
    text = pdf_text(built[-1]())
    assert "Zusammenfassung der Sitzung" in text
    assert "Frage 1 Wie viel Protein pro Mahlzeit? Antwort Four meals [S1]." in text
    assert f"{i18n.t('profile.weight', 'de')} 80 kg" in text


def test_the_pdf_keeps_the_language_of_the_run_that_drew_the_button(monkeypatch):
    """The language is bound when the button is drawn: the click may build it outside the run."""
    built = _recorded_builds(monkeypatch)
    at = _start(PROFILE)
    at.segmented_control(key=i18n.SESSION_KEY).set_value("de").run(timeout=30)
    german = built[-1]
    at.segmented_control(key=i18n.SESSION_KEY).set_value("en").run(timeout=30)
    assert "Ihr Profil" in pdf_text(german())
    assert "Your profile" in pdf_text(built[-1]())


# What would let the app open an image (docs/SECURITY.md: Pillow's advisories need an untrusted
# image, so an image path needs a review). Any call or attribute with these names, on st or on
# any container ("st.sidebar.image", "col.image"), counts.
IMAGE_ATTRIBUTES = frozenset(
    {"image", "logo", "pyplot", "file_uploader", "camera_input", "drawImage", "drawInlineImage"}
)
# reportlab names that open an image file through Pillow.
REPORTLAB_IMAGE_NAMES = frozenset({"Image", "ImageReader", "ImageAndFlowables"})


# st.logo with a Material Symbols icon draws the icon font and opens no image (T9.23). Known limit:
# the scan sees calls in the attribute form (st.logo, st.set_page_config, st.chat_message, a
# container's .image or .chat_message); a name imported on its own (from streamlit import
# set_page_config) is not checked.
MATERIAL_ICON = re.compile(r":material/[a-z0-9_]+:")


def _material_icon(node: ast.expr) -> bool:
    """Return True for a string literal that is exactly one :material/<name>: icon."""
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and MATERIAL_ICON.fullmatch(node.value) is not None
    )


def _logo_svg(node: ast.expr) -> bool:
    """Return True for config.LOGO_PATH, the repo's own SVG logo that Streamlit reads as text."""
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "LOGO_PATH"
        and isinstance(node.value, ast.Name)
        and node.value.id == "config"
    )


def _icon_logo(node: ast.Call) -> bool:
    """Return True for logo(":material/x:") with, at most, icon_image=":material/y:"."""
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "logo"
        and len(node.args) == 1
        and _material_icon(node.args[0])
        and all(k.arg == "icon_image" and _material_icon(k.value) for k in node.keywords)
    )


def _svg_logo(node: ast.Call) -> bool:
    """Return True for logo(config.LOGO_PATH) with, at most, a size given as a literal (T11.26)."""
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "logo"
        and len(node.args) == 1
        and _logo_svg(node.args[0])
        and all(k.arg == "size" and isinstance(k.value, ast.Constant) for k in node.keywords)
    )


def _safe_icon(node: ast.expr) -> bool:
    """Return True for an icon Streamlit draws without Pillow: a Material icon or the SVG logo."""
    return _material_icon(node) or _logo_svg(node)


def _image_page_icon(node: ast.keyword) -> bool:
    """Return True for a page_icon keyword that may be opened as an image."""
    return node.arg == "page_icon" and not _safe_icon(node.value)


def _page_config_icon_hits(node: ast.Call) -> list[str]:
    """Return set_page_config's other ways to pass an icon: a positional one, or **keywords."""
    if not (isinstance(node.func, ast.Attribute) and node.func.attr == "set_page_config"):
        return []
    hits = [f"line {arg.lineno}: page_icon" for arg in node.args[1:2] if not _safe_icon(arg)]
    hits += [f"line {node.lineno}: page_icon" for arg in node.args if isinstance(arg, ast.Starred)]
    hits += [f"line {node.lineno}: page_icon" for k in node.keywords if k.arg is None]
    return hits


# A chat message's avatar (T11.27): Streamlit reads the SVG logo as text and draws a Material icon
# or a preset by name, but opens any other image file with Pillow. The chat passes its avatar by the
# name ASSISTANT_AVATAR, so any binding of it (the name, an attribute, or inside a tuple or list
# target) is held to the same rule.
AVATAR_NAME = "ASSISTANT_AVATAR"
AVATAR_PRESETS = frozenset({"user", "assistant", "human", "ai"})


def _safe_avatar(node: ast.expr) -> bool:
    """Return True for an avatar drawn without Pillow: a safe icon, a preset or the checked name."""
    return (
        _safe_icon(node)
        or (isinstance(node, ast.Constant) and node.value in AVATAR_PRESETS)
        or (isinstance(node, ast.Name) and node.id == AVATAR_NAME)
    )


def _binds_avatar(target: ast.expr) -> bool:
    """Return True for a target binding ASSISTANT_AVATAR: the name, an attribute, or in a tuple."""
    if isinstance(target, ast.Name):
        return target.id == AVATAR_NAME
    if isinstance(target, ast.Attribute):
        return target.attr == AVATAR_NAME
    if isinstance(target, ast.Starred):
        return _binds_avatar(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(_binds_avatar(element) for element in target.elts)
    return False


def _avatar_hits(node: ast.AST) -> list[str]:
    """Return a chat message's avatar or an ASSISTANT_AVATAR value that may open an image."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr != "chat_message":
            return []
        given = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "avatar")]
        hits = [f"line {value.lineno}: avatar" for value in given if not _safe_avatar(value)]
        hits += [f"line {node.lineno}: avatar" for k in node.keywords if k.arg is None]
        hits += [f"line {node.lineno}: avatar" for arg in node.args if isinstance(arg, ast.Starred)]
        return hits
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        safe = node.value is not None and _safe_icon(node.value)
        if any(_binds_avatar(target) for target in targets) and not safe:
            return [f"line {node.lineno}: {AVATAR_NAME}"]
    return []


def _rebinds_logo_path(node: ast.AST) -> bool:
    """Return True for an assignment to config.LOGO_PATH, which the scan trusts by its name."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        targets = [node.target]
    else:
        return False
    return any(_logo_svg(target) for target in targets)


def _image_inputs(source: str) -> list[str]:
    """Return the image inputs in Python source: widgets, Pillow, reportlab images, <img> tags."""
    found = []
    tree = ast.parse(source)
    icon_logos = {
        id(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and (_icon_logo(node) or _svg_logo(node))
    }
    for node in ast.walk(tree):
        if id(node) in icon_logos:
            continue
        if isinstance(node, ast.Call):
            found += _page_config_icon_hits(node)
        found += _avatar_hits(node)
        if _rebinds_logo_path(node):
            found.append(f"line {node.lineno}: LOGO_PATH rebound")
        if isinstance(node, ast.keyword) and _image_page_icon(node):
            found.append(f"line {node.value.lineno}: page_icon")
        elif isinstance(node, ast.Attribute) and node.attr in IMAGE_ATTRIBUTES:
            found.append(f"line {node.lineno}: .{node.attr}")
        elif isinstance(node, ast.Import):
            found += [f"line {node.lineno}: import {a.name}" for a in node.names if _pillow(a.name)]
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names = {alias.name for alias in node.names}
            if _pillow(node.module) or (
                node.module.startswith("reportlab") and names & REPORTLAB_IMAGE_NAMES
            ):
                found.append(f"line {node.lineno}: from {node.module} import {sorted(names)}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "<img" in node.value.lower():
                found.append(f"line {node.lineno}: <img in a string")
    return found


def _pillow(module: str) -> bool:
    """Return True for Pillow's package or one of its modules."""
    return module == "PIL" or module.startswith("PIL.")


@pytest.mark.parametrize(
    "code",
    [
        "st.image(x)",
        "st.sidebar.image(x)",
        "col.image(x)",
        "st.logo(x)",
        "st.logo('assets/logo.png')",
        "st.logo(':material/nutrition:', link='https://example.com')",
        "st.logo(':material/nutrition:', icon_image='logo.png')",
        "st.logo(':material/nutrition:', icon_image=path)",
        "st.logo(':material/nutrition: and more')",
        "st.logo(f':material/{name}:')",
        "st.logo(image=':material/nutrition:')",
        "logo = st.logo",
        "st.logo(config.LOGO_PATH, link='https://example.com')",
        "st.logo(config.LOGO_PATH, icon_image=path)",
        "st.logo(config.LOGO_PATH, size=size)",
        "st.logo(other.LOGO_PATH)",
        "st.logo(config.OTHER_PATH)",
        "st.set_page_config(page_icon='assets/logo.png')",
        "st.set_page_config(page_icon=path)",
        "st.set_page_config('FitKompass', 'assets/logo.png')",
        "st.set_page_config(title, path)",
        "st.set_page_config(*args)",
        "st.set_page_config(**opts)",
        "config.LOGO_PATH = Path('x.png')",
        "config.LOGO_PATH: Path = other",
        "st.chat_message('assistant', avatar='assets/logo.png')",
        "st.chat_message('assistant', avatar=path)",
        "st.chat_message('assistant', 'assets/logo.png')",
        "st.chat_message('assistant', **opts)",
        "st.chat_message(*args)",
        "box.chat_message('assistant', avatar=other.LOGO_PATH)",
        "ASSISTANT_AVATAR = 'assets/logo.png'",
        "ASSISTANT_AVATAR = path",
        "ASSISTANT_AVATAR: Path = other.LOGO_PATH",
        "chat.ASSISTANT_AVATAR = Path('x.png')",
        "ASSISTANT_AVATAR, x = 'x.png', 1",
        "[x, *ASSISTANT_AVATAR] = values",
        "st.pyplot(fig)",
        "st.file_uploader('a')",
        "st.camera_input('a')",
        "import PIL",
        "from PIL import Image",
        "import PIL.Image as I",
        "from reportlab.platypus import (\n    Paragraph,\n    Image,\n)",
        "from reportlab.lib.utils import ImageReader",
        "canvas.drawImage(path, 0, 0)",
        "Paragraph('<img src=\"a.png\"/>')",
    ],
)
def test_the_image_scan_finds_every_way_to_open_an_image(code):
    """The scan flags image widgets on any container, Pillow, reportlab images and <img>."""
    assert _image_inputs(code)


@pytest.mark.parametrize(
    "code",
    [
        "st.markdown(x)",
        "from reportlab.platypus import Paragraph, Table",
        "remove_images(text)",
        "st.logo(':material/nutrition:')",
        "st.logo(':material/nutrition:', icon_image=':material/fitness_center:')",
        "st.logo(config.LOGO_PATH)",
        "st.logo(config.LOGO_PATH, size='large')",
        "st.set_page_config(page_icon=config.LOGO_PATH)",
        "st.set_page_config(page_icon=':material/nutrition:')",
        "st.set_page_config('FitKompass', config.LOGO_PATH)",
        "st.set_page_config(page_title=title, layout='wide')",
        "LOGO_PATH = PROJECT_ROOT / 'assets' / 'logo.svg'",
        "st.chat_message('user')",
        "st.chat_message('assistant', avatar=ASSISTANT_AVATAR)",
        "st.chat_message('assistant', avatar=config.LOGO_PATH)",
        "st.chat_message('assistant', avatar=':material/nutrition:')",
        "st.chat_message('assistant', avatar='assistant')",
        "ASSISTANT_AVATAR = config.LOGO_PATH",
        "ASSISTANT_AVATAR = ':material/nutrition:'",
    ],
)
def test_the_image_scan_ignores_other_code(code):
    """Text, tables, the image remover, an icon logo (T9.23), the SVG logo and the avatar pass."""
    assert _image_inputs(code) == []


# The one reviewed image input (T11.10): the gymer's meal photo, uploaded or taken on Today, read
# only by src/media.py, which checks its size, its type by content and its pixel count from the
# header before Pillow decodes it, and re-encodes it without metadata (docs/SECURITY.md). Each file
# may hold only these kinds of hit.
REVIEWED_IMAGE_INPUTS = {
    "src/media.py": ("from PIL import",),
    "views/media_drafts.py": (".file_uploader", ".camera_input"),
}


def test_the_app_opens_no_image_file():
    """No image input in app.py, views/ or src/ but T11.10's reviewed one: none unreviewed."""
    root = APP.parent
    files = [APP, *sorted((root / "views").rglob("*.py")), *sorted((root / "src").rglob("*.py"))]
    found = {
        path.relative_to(root).as_posix(): _image_inputs(path.read_text(encoding="utf-8"))
        for path in files
    }
    unreviewed = {
        path: [
            hit
            for hit in hits
            if not any(kind in hit for kind in REVIEWED_IMAGE_INPUTS.get(path, ()))
        ]
        for path, hits in found.items()
    }
    assert {path: hits for path, hits in unreviewed.items() if hits} == {}
    # The reviewed files still hold their input, so the list above names real code.
    for path, kinds in REVIEWED_IMAGE_INPUTS.items():
        for kind in kinds:
            assert any(kind in hit for hit in found[path]), (path, kind)
