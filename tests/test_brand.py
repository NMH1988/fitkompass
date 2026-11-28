"""Tests for the app's logo (T11.26): a plain SVG of our own, shown without opening an image."""

import base64
import xml.etree.ElementTree as ET
from pathlib import Path

import PIL.Image
import pytest
import streamlit as st
from streamlit.commands import page_config
from streamlit.elements.lib.image_utils import image_to_url
from streamlit.elements.lib.layout_utils import LayoutConfig
from streamlit.testing.v1 import AppTest

from src import config

APP = Path(__file__).resolve().parent.parent / "app.py"
SVG = "{http://www.w3.org/2000/svg}"
# What the logo may hold: shapes and a group, with presentation attributes only, so it loads,
# links and runs nothing wherever a browser draws it.
ALLOWED_ELEMENTS = {f"{SVG}{name}" for name in ("svg", "g", "rect", "polygon")}
ALLOWED_ATTRIBUTES = {
    "width",
    "height",
    "viewBox",
    "x",
    "y",
    "rx",
    "fill",
    "stroke",
    "stroke-width",
    "stroke-linejoin",
    "transform",
    "points",
}
FORBIDDEN_TEXT = ("script", "href", "url(", "style", "<!", "<?")


def _logo_text() -> str:
    """Return the logo file's text."""
    return config.LOGO_PATH.read_text(encoding="utf-8")


def test_the_logo_is_an_svg_in_the_assets_folder():
    """config.LOGO_PATH is an absolute path to assets/logo.svg, so Streamlit reads it as text."""
    assert config.LOGO_PATH.is_absolute()
    assert config.LOGO_PATH == APP.parent / "assets" / "logo.svg"
    assert config.LOGO_PATH.is_file()


def test_the_logo_holds_only_shapes_and_presentation_attributes():
    """Only svg, g, rect and polygon, each with an allowed attribute; nothing that loads or runs."""
    root = ET.fromstring(_logo_text())
    for element in root.iter():
        assert element.tag in ALLOWED_ELEMENTS, element.tag
        extra = set(element.attrib) - ALLOWED_ATTRIBUTES
        assert extra == set(), (element.tag, extra)
        assert not any(name.startswith("on") for name in element.attrib)
        assert (element.text or "").strip() == ""


@pytest.mark.parametrize("text", FORBIDDEN_TEXT)
def test_the_logo_file_names_nothing_that_loads_or_runs(text):
    """The raw text has no script, link, URL, style, doctype or processing instruction."""
    assert text not in _logo_text().lower()


def test_the_logo_s_square_is_the_brand_colour():
    """The first shape is the full rounded square in the light theme's primary, #B9461B."""
    first = ET.fromstring(_logo_text())[0]
    assert first.tag == f"{SVG}rect"
    assert (first.get("width"), first.get("height"), first.get("fill")) == ("64", "64", "#B9461B")


@pytest.fixture
def pillow_refuses(monkeypatch):
    """Make any attempt to open an image with Pillow fail the test."""

    def refuse(*args, **kwargs):
        """Fail: the logo must never reach Pillow."""
        raise AssertionError("Pillow was asked to open an image")

    monkeypatch.setattr(PIL.Image, "open", refuse)


def _svg_data_url(url: str) -> str:
    """Return the SVG text inside a data:image/svg+xml;base64 URL, failing on any other URL."""
    prefix = "data:image/svg+xml;base64,"
    assert url.startswith(prefix), url[:40]
    return base64.b64decode(url[len(prefix) :]).decode("utf-8")


def test_streamlit_sends_the_logo_as_svg_text_without_pillow(pillow_refuses):
    """st.logo's path, image_to_url, reads the SVG as text into a data URL (Streamlit 1.66)."""
    url = image_to_url(
        config.LOGO_PATH,
        layout_config=LayoutConfig(width="content"),
        clamp=False,
        channels="RGB",
        output_format="auto",
        image_id="logo",
    )
    assert _svg_data_url(url) == _logo_text()


def test_the_page_icon_is_the_same_svg_without_pillow(pillow_refuses):
    """set_page_config turns the logo path into the same SVG data URL, opening no image."""
    assert _svg_data_url(page_config._get_favicon_string(config.LOGO_PATH)) == _logo_text()


def test_the_app_draws_the_svg_logo_large(monkeypatch, pillow_refuses):
    """app.py calls st.logo with the SVG and size large on every run, with no image opened."""
    calls = []
    original = st.logo

    def record(image, **kwargs):
        """Record the call, then draw the logo as Streamlit would."""
        calls.append((image, kwargs))
        return original(image, **kwargs)

    monkeypatch.setattr(st, "logo", record)
    at = AppTest.from_file(str(APP))
    at.secrets["UNRELATED"] = "x"
    at.run(timeout=30)
    assert not at.exception
    assert calls == [(config.LOGO_PATH, {"size": "large"})]
