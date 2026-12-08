"""The deck script's outline reader and its committed deck, with no python-pptx needed (T11.13)."""

import ast
import html
import re
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from scripts import make_deck

SLIDES = make_deck.parse_outline(make_deck.OUTLINE.read_text(encoding="utf-8"))
BY_NUMBER = {slide.number: slide for slide in SLIDES}

ONE_SLIDE = """## Slide 1 · A title
- **Point:** opening · **Time:** 0:30
- **Show:**
  - A **bold** line with `code`
- **Visual:** logo
- **Say:** Hello.
"""


def test_the_outline_is_eleven_slides_in_ten_minutes():
    """The outline reads as eleven slides whose times add up to the talk, each with its visual."""
    make_deck.check(SLIDES)
    assert len(SLIDES) == 11
    assert sum(slide.seconds for slide in SLIDES) == make_deck.TALK_SECONDS


def test_one_slide_is_read_in_full():
    """A slide's title, point, time, Show lines, Visual and Say are all read."""
    (slide,) = make_deck.parse_outline("# Intro\n\nText before the slides.\n\n" + ONE_SLIDE)
    assert (slide.number, slide.title, slide.point, slide.seconds) == (1, "A title", "opening", 30)
    assert slide.show == ("A **bold** line with `code`",)
    assert (slide.visual, slide.say) == ("logo", "Hello.")


@pytest.mark.parametrize("dropped", ["- **Say:** Hello.\n", "- **Visual:** logo\n"])
def test_a_slide_missing_a_part_is_named(dropped):
    """A slide without its Say or Visual stops the build and names the slide."""
    with pytest.raises(ValueError, match="Slide 1"):
        make_deck.parse_outline(ONE_SLIDE.replace(dropped, ""))


def test_a_line_the_outline_does_not_allow_is_refused():
    """A stray line inside a slide stops the build instead of being dropped."""
    with pytest.raises(ValueError, match="Slide 1"):
        make_deck.parse_outline(ONE_SLIDE + "A stray line\n")


def test_times_that_miss_ten_minutes_are_refused():
    """The check refuses an outline whose times do not add up to the talk."""
    slides = [slide.__class__(**{**slide.__dict__, "seconds": 1}) for slide in SLIDES]
    with pytest.raises(ValueError, match="ten minutes"):
        make_deck.check(slides)


def test_bold_and_code_become_runs():
    """Bold and code marks split a line into runs, and plain() drops the marks."""
    line = "A **bold** line with `code`"
    assert make_deck.inline_runs(line) == [
        ("plain", "A "),
        ("bold", "bold"),
        ("plain", " line with "),
        ("code", "code"),
    ]
    assert make_deck.plain(line) == "A bold line with code"


def _figures(text: str) -> set[str]:
    """Return the numbers in a text, as written."""
    return set(re.findall(r"\d[\d,.]*\d|\d", text))


def test_the_charted_baselines_are_the_outlines():
    """Every value on the evaluation chart is written on that slide."""
    text = " ".join(BY_NUMBER[8].show)
    assert {f"{value:.2f}" for _, value in make_deck.CHART} <= _figures(text)


@pytest.mark.parametrize("number", [2, 7, 9])
def test_the_large_figures_are_the_outlines(number):
    """Every large figure on a slide is written in that slide's Show or Visual lines."""
    slide = BY_NUMBER[number]
    text = " ".join([*slide.show, slide.visual])
    shown = {
        figure for callout in make_deck.VISUALS[number].data for figure in _figures(callout[0])
    }
    assert shown <= _figures(text)


def test_the_flows_are_read_from_the_outline():
    """Slide 3's cards are its Show lines' items: two lanes, eight flows, as its Visual says."""
    lanes = make_deck.lanes(BY_NUMBER[3])
    assert [who for who, _ in lanes] == ["The gymer", "The coach"]
    assert sum(len(flows) for _, flows in lanes) == 8
    assert "eight flows" in BY_NUMBER[3].visual


def _replace_show(number: int, show: tuple[str, ...]) -> list:
    """Return the outline's slides with one slide's Show lines replaced."""
    return [
        slide.__class__(**{**slide.__dict__, "show": show}) if slide.number == number else slide
        for slide in SLIDES
    ]


@pytest.mark.parametrize(
    ("number", "show", "message"),
    [
        (3, ("**The gymer:** One · Two", "The rule"), "two lanes"),
        (3, BY_NUMBER[3].show[:2] + ("**Late:** a label on the rule",), "two lanes"),
        (3, BY_NUMBER[3].show[:2] + ("A fourth line", "The rule"), "two lanes"),
        (3, ("**The gymer:** A · B", "**The coach:** " + " · ".join("CDEFGH"), "R"), "two lanes"),
        (11, ("A goal without its label", "A step"), "bold label"),
    ],
)
def test_a_flows_or_goal_slide_out_of_shape_is_refused(number, show, message):
    """The check refuses slide 3 without its lanes and rule, and slide 11 without its label."""
    with pytest.raises(ValueError, match=message):
        make_deck.check(_replace_show(number, show))


def test_the_drawn_figures_are_the_outlines():
    """Every number in slide 4's diagram and slides 7 and 9's figures is written in the outline."""
    parts = [*make_deck.ARCHITECTURE, *make_deck.ARCHITECTURE_ROW]
    parts += [*make_deck.VISUALS[7].data, *make_deck.VISUALS[9].data]
    text = " ".join(" ".join([*slide.show, slide.visual, slide.say]) for slide in SLIDES)
    assert {figure for part in parts for figure in _figures(" ".join(part))} <= _figures(text)


def test_the_screenshots_are_there_and_cut_inside_themselves():
    """Each screenshot is in docs/presentation/ and its cut lies inside the image."""
    shots = [
        shot
        for visual in make_deck.VISUALS.values()
        if visual.kind == "screenshots"
        for shot in visual.data
    ]
    assert shots
    for shot in shots:
        with Image.open(make_deck.FOLDER / shot.name) as image:
            width, height = image.size
        assert 0 <= shot.left < shot.right <= width
        assert 0 <= shot.top < shot.bottom <= height


def test_the_logo_is_drawn_from_its_svg():
    """The logo's square, five bars and two needle halves are read, the needle turned 40°."""
    parts = make_deck.logo_parts(make_deck.LOGO.read_text(encoding="utf-8"))
    assert [part["kind"] for part in parts].count("rect") == 6
    polygons = [part for part in parts if part["kind"] == "polygon"]
    assert len(polygons) == 2
    # The needle's tip (32, 13) is 19 units above the centre; turned 40 degrees clockwise.
    tip_x, tip_y = polygons[0]["points"][0]
    assert tip_x == pytest.approx(32 + 19 * 0.6428, abs=0.01)
    assert tip_y == pytest.approx(32 - 19 * 0.7660, abs=0.01)


def test_python_pptx_is_imported_only_where_the_deck_is_built():
    """No top-level import of python-pptx or Pillow, so these tests run in CI without them."""
    tree = ast.parse(Path(make_deck.__file__).read_text(encoding="utf-8"))
    top = [node for node in tree.body if isinstance(node, ast.Import | ast.ImportFrom)]
    names = [alias.name for node in top for alias in node.names]
    names += [node.module or "" for node in top if isinstance(node, ast.ImportFrom)]
    assert not any(name.split(".")[0] in {"pptx", "PIL"} for name in names)


def test_the_script_imports_nothing_of_the_app_and_names_no_secret():
    """The build imports nothing of the app, the network or the environment, and names no key."""
    tree = ast.parse(Path(make_deck.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            modules = [alias.name for alias in node.names] + [getattr(node, "module", "") or ""]
            banned = {"src", "streamlit", "os", "urllib", "http", "socket", "subprocess"}
            banned |= {"requests", "httpx", "importlib"}
            assert not any(module.split(".")[0] in banned for module in modules)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value.lower()
            assert not any(word in text for word in ("secret", "api_key", "data/store"))


def _texts(deck: zipfile.ZipFile, part: str) -> str:
    """Return the text of a part of the deck, its runs joined."""
    xml = deck.read(part).decode("utf-8")
    return "".join(html.unescape(text) for text in re.findall(r"<a:t>([^<]*)</a:t>", xml))


def test_the_committed_deck_is_built_from_this_outline():
    """The committed deck has the outline's slides in order, each with its title and notes."""
    with zipfile.ZipFile(make_deck.DECK) as deck:
        slides = [
            name for name in deck.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
        ]
        assert len(slides) == len(SLIDES)
        for slide in SLIDES:
            text = _texts(deck, f"ppt/slides/slide{slide.number}.xml")
            notes = _texts(deck, f"ppt/notesSlides/notesSlide{slide.number}.xml")
            assert slide.title.split(": ", 1)[-1] in text
            assert slide.say in notes
            for item in _show_items(slide):
                assert item in text, (slide.number, item)


def _show_items(slide) -> list[str]:
    """Return a slide's Show text as the deck draws it: lanes and labels split, marks dropped."""
    items = []
    for line in slide.show:
        parts = make_deck.labelled(line)
        if parts and make_deck.VISUALS[slide.number].kind in ("flows", "goal"):
            items.append(parts[0])
            items += parts[1].split(make_deck.ITEMS) if slide.number == 3 else [parts[1]]
        else:
            items.append(make_deck.plain(line))
    return items


def test_the_committed_deck_names_no_one_else():
    """The deck's properties are its own, not the library template's author, dates or format."""
    with zipfile.ZipFile(make_deck.DECK) as deck:
        core = deck.read("docProps/core.xml").decode("utf-8")
        app = deck.read("docProps/app.xml").decode("utf-8")
    assert "<cp:lastModifiedBy>FitKompass</cp:lastModifiedBy>" in core
    assert "<dc:creator>FitKompass</dc:creator>" in core
    assert "python-pptx" not in core and "2013" not in core
    assert f"<Slides>{len(SLIDES)}</Slides>" in app and "Widescreen" in app
