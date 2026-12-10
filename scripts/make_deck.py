"""Build the Capstone slide deck from the presentation outline (T11.13).

Run it from the repository's root with a Python that has python-pptx, a tool used only on the
owner's machine (docs/SOURCES.md, "The presentation deck"), not with the app's venv:

    <the deck tools' python> -m scripts.make_deck

It reads docs/PRESENTATION.md, where each `## Slide` holds a Show list (the text on the slide), a
Visual line (what the slide carries) and a Say line (the speaker's notes), draws the logo from
assets/logo.svg, places the demo-mode screenshots kept in docs/presentation/ and writes
docs/presentation/FitKompass.pptx. The outline is read with the standard library only, and
python-pptx is imported only where the deck is built, so the tests run in CI without it.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTLINE = ROOT / "docs" / "PRESENTATION.md"
FOLDER = ROOT / "docs" / "presentation"
DECK = FOLDER / "FitKompass.pptx"
LOGO = ROOT / "assets" / "logo.svg"
# The brief's talk: ten minutes, then five of questions.
TALK_SECONDS = 600
FOOTER = "FitKompass · Turing College AI Engineering Capstone"
APP_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    + chr(10)
    + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"'
    ' xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    "<Application>FitKompass scripts/make_deck.py</Application>"
    "<PresentationFormat>Widescreen</PresentationFormat>"
    "<Slides>{count}</Slides><Notes>{count}</Notes></Properties>"
)

SLIDE = re.compile(r"^## Slide (\d+) · (.+)$")
POINT = re.compile(r"^- \*\*Point:\*\* (.+) · \*\*Time:\*\* (\d+):(\d{2})$")
SHOW = "- **Show:**"
VISUAL = "- **Visual:** "
SAY = "- **Say:** "
SHOW_LINE = "  - "
# Bold (**text**) and code (`text`) inside a line of the outline.
INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
# A Show line led by a bold label ("**The gymer:** ..."), and the items of a lane on slide 3.
LABELLED = re.compile(r"^\*\*([^*]+):\*\* (.+)$")
ITEMS = " · "
# The flows slide's lanes and cards, as its Visual line says.
LANES, FLOW_COUNT, LANE_CARDS = 2, 8, 5

# The app's light theme and its sidebar (.streamlit/config.toml), so the deck looks like the app.
COLOURS = {
    "brick": "B9461B",
    "cream": "FBF7F2",
    "panel": "F4EEE7",
    "border": "E3DAD0",
    "ink": "15100D",
    "muted": "6B5E55",
    "brown": "3A1A0E",
    "brown_panel": "4A2416",
    "sidebar_text": "F7EFE9",
    "peach": "F08A55",
    "green": "0F6E56",
}
# The font the app uses on Windows (its theme asks for the system font).
FONT = "Segoe UI"
HEADING_FONT = "Segoe UI Semibold"
CODE_FONT = "Consolas"
# A 16:9 slide, in inches.
WIDTH, HEIGHT = 13.333, 7.5


@dataclass(frozen=True)
class Slide:
    """One slide of the outline: its title, brief point, time, text, visual and notes."""

    number: int
    title: str
    point: str
    seconds: int
    show: tuple[str, ...]
    visual: str
    say: str


@dataclass(frozen=True)
class Shot:
    """A screenshot placed on a slide, cut to the part that matters (pixels of the image)."""

    name: str
    left: int
    top: int
    right: int
    bottom: int
    caption: str = ""


@dataclass(frozen=True)
class Visual:
    """What a slide carries besides its text: a kind, the word its Visual line must hold, data."""

    kind: str
    keyword: str
    data: tuple = field(default_factory=tuple)


# The screenshots are 1920 by 1080 (scripts/capture_media.py --deck); each is cut to the page's
# main column, without the sidebar.
VISUALS = {
    1: Visual("logo", "logo"),
    2: Visual("callouts", "stat callout", (("3 of 7", "days logged", "an example week"),)),
    3: Visual("flows", "flows"),
    4: Visual("architecture", "architecture"),
    5: Visual(
        "screenshots",
        "screenshot",
        (Shot("gymer-drafts.png", 570, 0, 1670, 760, "The gymer's draft cards (demo mode)"),),
    ),
    6: Visual(
        "screenshots",
        "screenshot",
        (
            Shot("coach-reply.png", 570, 340, 1670, 910, "The coach's reply draft (demo mode)"),
            Shot("coach-reply-sent.png", 570, 315, 1670, 560, "Sent, with its label"),
        ),
    ),
    7: Visual(
        "callouts",
        "stat callouts",
        (
            ("31", "open-access sources", "CC BY, through the Europe PMC API"),
            ("2,302", "chunks", "each with its licence and citation"),
            ("11,643", "foods", "USDA FoodData Central, CC0"),
        ),
    ),
    8: Visual("chart", "chart"),
    9: Visual(
        "comparison",
        "stat comparison",
        (
            ("51 → 60", "of 60 foods found", "the model was right; our matcher was fixed"),
            ("0.41 → 1.00", "review precision", "recall 0.83 → 0.67, chosen knowingly"),
        ),
    ),
    10: Visual("rows", "icon rows", ("Guard first", "Rules in code", "Store checks", "Kept local")),
    11: Visual("goal", "callout"),
}
# The committed baselines the evaluation slide charts (docs/TESTING.md); the lowest is marked.
CHART = (
    ("Drafts from messages", 1.00),
    ("Voice-note drafts", 0.91),
    ("Coach chat: tool recall", 0.90),
    ("Coach chat: tool precision", 1.00),
    ("Review: precision", 1.00),
    ("Review: quiet week", 1.00),
    ("Review: recall", 0.67),
    ("Research: sources found", 0.82),
)
# The parts of slide 4's diagram, top to bottom; the last row sits side by side.
ARCHITECTURE = (
    ("Browser", "the gymer's and the coach's pages"),
    ("Streamlit pages + FastAPI WebSocket", "one process, one port"),
    ("LangGraph", "one ReAct agent (the chat) and seven workflows that pause for a person"),
)
ARCHITECTURE_ROW = (
    ("Retrieval", "Chroma + BM25, merged by RRF"),
    ("SQLite store", "constant SQL, one sharing rule, audit log"),
    ("OpenRouter models", "gpt-5-mini, gpt-5-nano, gpt-audio-mini, qwen3-embedding-8b"),
    ("USDA foods", "11,643 foods; values worked out in code"),
)


def parse_outline(text: str) -> list[Slide]:
    """Read the outline's slides: title, point, time, Show lines, Visual and Say."""
    slides: list[Slide] = []
    current: dict | None = None
    in_show = False
    for line in text.splitlines():
        heading = SLIDE.match(line)
        if heading:
            if current:
                slides.append(_slide(current))
            current = {"number": int(heading[1]), "title": heading[2], "show": []}
            in_show = False
            continue
        if current is None or not line.strip():
            continue
        point = POINT.match(line)
        if point:
            current["point"] = point[1]
            current["seconds"] = int(point[2]) * 60 + int(point[3])
        elif line == SHOW:
            in_show = True
        elif in_show and line.startswith(SHOW_LINE):
            current["show"].append(line[len(SHOW_LINE) :])
        elif line.startswith(VISUAL):
            current["visual"], in_show = line[len(VISUAL) :], False
        elif line.startswith(SAY):
            current["say"], in_show = line[len(SAY) :], False
        else:
            raise ValueError(f"Slide {current['number']}: a line the outline does not allow")
    if current:
        slides.append(_slide(current))
    return slides


def _slide(parts: dict) -> Slide:
    """Build one slide from its parts, naming the slide when a part is missing."""
    missing = [key for key in ("point", "seconds", "visual", "say") if key not in parts]
    if missing or not parts["show"]:
        raise ValueError(f"Slide {parts['number']} lacks {', '.join(missing) or 'Show lines'}")
    return Slide(
        number=parts["number"],
        title=parts["title"],
        point=parts["point"],
        seconds=parts["seconds"],
        show=tuple(parts["show"]),
        visual=parts["visual"],
        say=parts["say"],
    )


def labelled(line: str) -> tuple[str, str] | None:
    """Split a Show line led by a bold label into the label and the rest, or return None."""
    found = LABELLED.match(line)
    return (found[1], found[2]) if found else None


def lanes(slide: Slide) -> list[tuple[str, list[str]]]:
    """Return the flows slide's lanes: each labelled Show line's label and its items."""
    return [
        (parts[0], parts[1].split(ITEMS))
        for parts in map(labelled, slide.show)
        if parts is not None
    ]


def inline_runs(text: str) -> list[tuple[str, str]]:
    """Split a line into (style, text) runs: "bold", "code" or "plain"."""
    runs = []
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**"):
            runs.append(("bold", part[2:-2]))
        elif part.startswith("`"):
            runs.append(("code", part[1:-1]))
        else:
            runs.append(("plain", part))
    return runs


def plain(text: str) -> str:
    """Return a line's text without its bold and code marks."""
    return "".join(part for _, part in inline_runs(text))


def logo_parts(svg: str) -> list[dict]:
    """Read the logo's rectangles and polygons, each polygon turned by its group's rotation."""
    namespace = "{http://www.w3.org/2000/svg}"
    root = ElementTree.fromstring(svg)
    parts = []
    for element in root:
        if element.tag == f"{namespace}rect":
            parts.append(
                {
                    "kind": "rect",
                    "x": float(element.get("x", 0)),
                    "y": float(element.get("y", 0)),
                    "w": float(element.get("width")),
                    "h": float(element.get("height")),
                    "rx": float(element.get("rx", 0)),
                    "fill": element.get("fill").lstrip("#"),
                }
            )
        elif element.tag == f"{namespace}g":
            angle, cx, cy = _rotation(element.get("transform", ""))
            for polygon in element.iter(f"{namespace}polygon"):
                points = [
                    tuple(map(float, pair.split(","))) for pair in polygon.get("points").split()
                ]
                parts.append(
                    {
                        "kind": "polygon",
                        "points": [_turn(point, angle, cx, cy) for point in points],
                        "fill": polygon.get("fill").lstrip("#"),
                        "stroke": element.get("stroke", "").lstrip("#"),
                        "stroke_width": float(element.get("stroke-width", 0)),
                    }
                )
    return parts


def _rotation(transform: str) -> tuple[float, float, float]:
    """Return a `rotate(angle cx cy)` transform's angle and centre, or no turn."""
    found = re.fullmatch(r"rotate\(([-\d.]+) ([-\d.]+) ([-\d.]+)\)", transform.strip())
    return (float(found[1]), float(found[2]), float(found[3])) if found else (0.0, 0.0, 0.0)


def _turn(point: tuple[float, float], angle: float, cx: float, cy: float) -> tuple[float, float]:
    """Turn a point by an angle in degrees around a centre, as SVG does (clockwise on screen)."""
    radians = math.radians(angle)
    x, y = point[0] - cx, point[1] - cy
    return (
        cx + x * math.cos(radians) - y * math.sin(radians),
        cy + x * math.sin(radians) + y * math.cos(radians),
    )


def build(slides: list[Slide], out: Path) -> None:
    """Write the deck: one slide per outline slide, its visual, its notes."""
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(WIDTH), Inches(HEIGHT)
    _properties(deck, len(slides))
    blank = deck.slide_layouts[6]
    logo = logo_parts(LOGO.read_text(encoding="utf-8"))
    for outline in slides:
        page = deck.slides.add_slide(blank)
        _Painter(page, outline, len(slides), logo).paint()
        notes = page.notes_slide.notes_text_frame
        minutes, seconds = divmod(outline.seconds, 60)
        notes.text = f"{minutes}:{seconds:02d} · brief point {outline.point}\n\n{outline.say}"
    out.parent.mkdir(parents=True, exist_ok=True)
    deck.save(out)


def _properties(deck, count: int) -> None:
    """Replace the library template's document properties with the deck's own."""
    from datetime import UTC, datetime

    now = datetime.now(UTC).replace(microsecond=0, tzinfo=None)
    core = deck.core_properties
    core.title, core.author, core.last_modified_by = "FitKompass", "FitKompass", "FitKompass"
    core.subject = "The Capstone talk (T11.13)"
    core.comments, core.keywords, core.revision = "", "", 1
    core.created = core.modified = now
    # The template's app.xml names another application, a 4:3 show and no slides. python-pptx
    # has no API for it, so its part's bytes are replaced (a private attribute of 1.0.2;
    # tests/test_make_deck.py checks the committed deck's app.xml).
    for part in deck.part.package.iter_parts():
        if str(part.partname) == "/docProps/app.xml":
            part._blob = APP_XML.format(count=count).encode("utf-8")


class _Painter:
    """Draws one slide with python-pptx: its background, title, text and visual."""

    def __init__(self, page, outline: Slide, count: int, logo: list[dict]) -> None:
        """Keep the slide to draw on and what goes on it."""
        self.page = page
        self.outline = outline
        self.count = count
        self.logo = logo
        self.visual = VISUALS[outline.number]
        self.dark = self.visual.kind in ("logo", "goal")

    def paint(self) -> None:
        """Draw the whole slide by its visual's kind."""
        self._background()
        getattr(self, f"_{self.visual.kind}")()
        if not self.dark:
            self._footer()

    # Shared parts -------------------------------------------------------------------------------

    def _rgb(self, name: str):
        """Return a colour of the theme by its name, or a hex value as it is."""
        from pptx.dml.color import RGBColor

        return RGBColor.from_string(COLOURS.get(name, name))

    def _background(self) -> None:
        """Fill the slide with the cream page or, on the opening and closing, the sidebar brown."""
        fill = self.page.background.fill
        fill.solid()
        fill.fore_color.rgb = self._rgb("brown" if self.dark else "cream")

    def _box(self, x, y, w, h, fill=None, line=None, rounded=0.08, name=""):
        """Add a (rounded) rectangle in inches, filled and outlined as asked, with no shadow."""
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt

        shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
        shape = self.page.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
        if rounded:
            shape.adjustments[0] = rounded
        if fill:
            shape.fill.solid()
            shape.fill.fore_color.rgb = self._rgb(fill)
        else:
            shape.fill.background()
        if line:
            shape.line.color.rgb = self._rgb(line)
            shape.line.width = Pt(1)
        else:
            shape.line.fill.background()
        shape.shadow.inherit = False
        if name:
            shape.name = name
        return shape

    def _text(self, x, y, w, h, lines, size=16, colour="ink", bullets=False, **options):
        """Add a text box in inches with one paragraph per line, bold and code runs kept."""
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.util import Inches, Pt

        box = self.page.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        frame = box.text_frame
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = options.get("anchor", MSO_ANCHOR.TOP)
        for index, line in enumerate(lines):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.alignment = (
                PP_ALIGN.CENTER if options.get("centre") else options.get("align", PP_ALIGN.LEFT)
            )
            paragraph.space_after = Pt(options.get("gap", 10 if bullets else 4))
            if bullets:
                self._bullet(paragraph, size, options.get("bullet", "brick"))
            for style, part in inline_runs(line):
                run = paragraph.add_run()
                run.text = part
                font = run.font
                font.size = Pt(size)
                font.color.rgb = self._rgb(
                    options.get("strong", colour) if style == "bold" else colour
                )
                font.name = CODE_FONT if style == "code" else options.get("font", FONT)
                font.bold = style == "bold" or options.get("bold", False)
                font.italic = options.get("italic", False)
        if options.get("name"):
            box.name = options["name"]
        return box

    def _bullet(self, paragraph, size: int, colour: str) -> None:
        """Give a paragraph a round bullet in the theme's colour, hanging from its text."""
        from pptx.oxml.ns import qn
        from pptx.util import Pt

        properties = paragraph._p.get_or_add_pPr()
        indent = int(Pt(size) * 1.1)
        properties.set("marL", str(indent))
        properties.set("indent", str(-indent))
        colour_element = properties.makeelement(qn("a:buClr"), {})
        colour_element.append(colour_element.makeelement(qn("a:srgbClr"), {"val": COLOURS[colour]}))
        properties.append(colour_element)
        properties.append(properties.makeelement(qn("a:buFont"), {"typeface": "Arial"}))
        properties.append(properties.makeelement(qn("a:buChar"), {"char": "•"}))

    def _title(self, text: str | None = None) -> None:
        """Draw the slide's title with the logo's rounded square before it."""
        self._box(0.6, 0.62, 0.26, 0.26, fill="brick", rounded=0.28, name="Title mark")
        self._text(
            1.02,
            0.42,
            11.6,
            0.7,
            [text or self.outline.title],
            size=28,
            font=HEADING_FONT,
            name="Title",
        )

    def _footer(self) -> None:
        """Write the footer: the talk's name on the left, the slide's number on the right."""
        self._text(0.6, 7.0, 8, 0.3, [FOOTER], size=10, colour="muted", name="Footer")
        self._text(
            11.73,
            7.0,
            1.0,
            0.3,
            [f"{self.outline.number} / {self.count}"],
            size=10,
            colour="muted",
            name="Slide number",
            align=_right(),
        )

    def _show(self, x, y, w, h, size=17, lines=None) -> None:
        """Write the slide's Show lines as bullets."""
        self._text(
            x, y, w, h, list(lines or self.outline.show), size=size, bullets=True, name="Show"
        )

    def _arrow(self, x1, y1, x2, y2) -> None:
        """Draw a thin line in inches with an arrowhead at its end."""
        from pptx.enum.shapes import MSO_CONNECTOR
        from pptx.oxml.ns import qn
        from pptx.util import Inches, Pt

        line = self.page.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2)
        )
        line.line.color.rgb = self._rgb("muted")
        line.line.width = Pt(1.25)
        outline = line.line._get_or_add_ln()
        outline.append(outline.makeelement(qn("a:tailEnd"), {"type": "triangle"}))

    def _draw_logo(self, x: float, y: float, size: float) -> None:
        """Draw the logo from its SVG shapes: a square of `size` inches at (x, y)."""
        from pptx.util import Emu, Inches, Pt

        scale = size / 64
        for part in self.logo:
            if part["kind"] == "rect":
                rounded = part["rx"] / min(part["w"], part["h"]) if part["rx"] else 0
                self._box(
                    x + part["x"] * scale,
                    y + part["y"] * scale,
                    part["w"] * scale,
                    part["h"] * scale,
                    fill=part["fill"],
                    rounded=rounded,
                    name="Logo",
                )
                continue
            points = [(Inches(x + px * scale), Inches(y + py * scale)) for px, py in part["points"]]
            builder = self.page.shapes.build_freeform(*points[0])
            builder.add_line_segments(points[1:], close=True)
            shape = builder.convert_to_shape()
            shape.fill.solid()
            shape.fill.fore_color.rgb = self._rgb(part["fill"])
            shape.line.color.rgb = self._rgb(part["stroke"])
            shape.line.width = Emu(int(Pt(part["stroke_width"] * scale * 72)))
            shape.shadow.inherit = False
            shape.name = "Logo"

    def _picture(self, shot: Shot, x: float, y: float, w: float) -> float:
        """Place a screenshot cut to its box, `w` inches wide, framed; return its height."""
        from PIL import Image
        from pptx.util import Inches, Pt

        path = FOLDER / shot.name
        with Image.open(path) as image:
            width, height = image.size
        h = w * (shot.bottom - shot.top) / (shot.right - shot.left)
        picture = self.page.shapes.add_picture(
            str(path), Inches(x), Inches(y), Inches(w), Inches(h)
        )
        picture.crop_left, picture.crop_right = shot.left / width, 1 - shot.right / width
        picture.crop_top, picture.crop_bottom = shot.top / height, 1 - shot.bottom / height
        picture.line.color.rgb = self._rgb("border")
        picture.line.width = Pt(1)
        picture.name = shot.caption or shot.name
        return h

    # The visuals --------------------------------------------------------------------------------

    def _logo(self) -> None:
        """The opening: the logo, the app's name, its claim and the Show lines."""
        self._draw_logo(0.9, 1.55, 1.5)
        self._text(
            2.8, 1.45, 9.5, 1.0, ["FitKompass"], size=54, colour="sidebar_text", font=HEADING_FONT
        )
        claim = self.outline.title.split(": ", 1)[-1]
        self._text(2.8, 2.5, 9.5, 0.6, [claim], size=26, colour="peach")
        self._text(
            2.8,
            3.7,
            9.6,
            2.6,
            list(self.outline.show),
            size=20,
            colour="sidebar_text",
            bullets=True,
            bullet="peach",
            strong="peach",
            gap=14,
        )

    def _callouts(self) -> None:
        """Text on the left, one to three large figures on the right."""
        callouts = self.visual.data
        if len(callouts) == 1:
            self._title()
            self._show(0.6, 1.55, 7.4, 5.2)
            self._stat(8.5, 2.1, 4.2, 3.4, *callouts[0])
            return
        self._title()
        for index, callout in enumerate(callouts):
            self._stat(0.6 + index * 4.13, 1.5, 3.9, 2.35, *callout)
        self._show(0.6, 4.25, 12.1, 2.6, size=16)

    def _stat(self, x, y, w, h, figure: str, label: str, note: str) -> None:
        """Draw one large figure with its label and a note below."""
        self._box(x, y, w, h, fill="panel", line="border", name=f"Stat {figure}")
        big = 60 if h > 3 else 48
        self._text(
            x,
            y + 0.25,
            w,
            h * 0.45,
            [figure],
            size=big,
            colour="brick",
            font=HEADING_FONT,
            centre=True,
            name="Figure",
        )
        self._text(x + 0.2, y + h * 0.58, w - 0.4, 0.4, [label], size=18, centre=True, bold=True)
        self._text(
            x + 0.2,
            y + h * 0.58 + 0.45,
            w - 0.4,
            0.6,
            [note],
            size=13,
            colour="muted",
            centre=True,
            italic=True,
        )

    def _flows(self) -> None:
        """Two lanes of flow cards, the gymer's and the coach's, and the rule they share."""
        self._title()
        top = 1.5
        for lane, (who, flows) in enumerate(lanes(self.outline)):
            y = top + lane * 2.25
            self._box(0.6, y, 1.9, 1.85, fill="brown", rounded=0.1, name=f"Lane {who}")
            self._text(
                0.7,
                y,
                1.7,
                1.85,
                [who],
                size=18,
                colour="sidebar_text",
                font=HEADING_FONT,
                centre=True,
                anchor=_middle(),
            )
            width = (12.73 - 2.75 - 0.15 * 4) / 5
            for index, flow in enumerate(flows):
                x = 2.75 + index * (width + 0.15)
                self._box(x, y, width, 1.85, fill="panel", line="border", name=flow)
                self._text(
                    x + 0.15, y, width - 0.3, 1.85, [flow], size=15, bold=True, anchor=_middle()
                )
        rule = plain(self.outline.show[-1])
        self._box(0.6, 6.1, 12.13, 0.65, fill="brick", rounded=0.15, name="Rule")
        self._text(
            0.8,
            6.1,
            11.73,
            0.65,
            [rule],
            size=16,
            colour="FFFFFF",
            bold=True,
            centre=True,
            anchor=_middle(),
        )

    def _architecture(self) -> None:
        """The Show lines on the left, the parts and their links on the right."""
        self._title()
        self._show(0.6, 1.55, 5.0, 5.3, size=14)
        left, width = 6.0, 6.73
        y = 1.55
        for index, (name, detail) in enumerate(ARCHITECTURE):
            fill, colour = ("brown", "sidebar_text") if index == 2 else ("panel", "ink")
            self._box(
                left, y, width, 0.78, fill=fill, line=None if index == 2 else "border", name=name
            )
            self._text(
                left + 0.2, y + 0.08, width - 0.4, 0.35, [name], size=15, bold=True, colour=colour
            )
            self._text(
                left + 0.2,
                y + 0.42,
                width - 0.4,
                0.3,
                [detail],
                size=12,
                colour="peach" if index == 2 else "muted",
            )
            if index < len(ARCHITECTURE) - 1:
                self._arrow(left + width / 2, y + 0.78, left + width / 2, y + 1.08)
            y += 1.08
        cell = (width - 0.15 * 3) / 4
        for index, (name, detail) in enumerate(ARCHITECTURE_ROW):
            x = left + index * (cell + 0.15)
            self._arrow(left + width / 2, y - 0.3, x + cell / 2, y + 0.3)
            self._box(x, y + 0.3, cell, 1.45, fill="panel", line="border", name=name)
            self._text(x + 0.12, y + 0.42, cell - 0.24, 0.5, [name], size=13, bold=True)
            self._text(x + 0.12, y + 0.95, cell - 0.24, 1.25, [detail], size=11, colour="muted")

    def _screenshots(self) -> None:
        """The Show lines on the left, one or two screenshots on the right."""
        self._title()
        self._show(0.6, 1.55, 5.3, 5.3, size=17)
        x, w = 6.3, 6.43
        shots = self.visual.data
        if len(shots) == 1:
            w = 6.4
            x = WIDTH - 0.6 - w
        y = 1.45
        for shot in shots:
            h = self._picture(shot, x, y, w)
            self._text(
                x, y + h + 0.05, w, 0.3, [shot.caption], size=11, colour="muted", italic=True
            )
            y += h + 0.45

    def _chart(self) -> None:
        """The Show lines on the left, the committed baselines as a bar chart on the right."""
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
        from pptx.util import Inches, Pt

        self._title()
        self._show(0.6, 1.55, 5.6, 5.3, size=14)
        data = CategoryChartData()
        # A bar chart draws its first category at the bottom: reversed, the list reads down.
        data.categories = [name for name, _ in reversed(CHART)]
        data.add_series("Baseline", [value for _, value in reversed(CHART)])
        frame = self.page.shapes.add_chart(
            XL_CHART_TYPE.BAR_CLUSTERED, Inches(6.5), Inches(1.45), Inches(6.23), Inches(5.35), data
        )
        frame.name = "Baselines"
        chart = frame.chart
        chart.has_legend = False
        chart.has_title = True
        chart.chart_title.text_frame.text = "Committed baselines (0 to 1)"
        title_font = chart.chart_title.text_frame.paragraphs[0].runs[0].font
        title_font.size, title_font.bold, title_font.name = Pt(14), True, FONT
        title_font.color.rgb = self._rgb("ink")
        chart.font.size, chart.font.name = Pt(12), FONT
        chart.font.color.rgb = self._rgb("ink")
        values = chart.value_axis
        values.minimum_scale, values.maximum_scale = 0, 1.12
        values.has_major_gridlines = False
        values.visible = False
        chart.category_axis.format.line.color.rgb = self._rgb("border")
        chart.category_axis.has_major_gridlines = False
        plot = chart.plots[0]
        plot.gap_width = 45
        plot.has_data_labels = True
        labels = plot.data_labels
        labels.position = XL_LABEL_POSITION.OUTSIDE_END
        labels.font.size, labels.font.bold = Pt(12), True
        lowest = min(value for _, value in CHART)
        for index, (_, value) in enumerate(reversed(CHART)):
            point = plot.series[0].points[index]
            point.format.fill.solid()
            point.format.fill.fore_color.rgb = self._rgb("brick" if value == lowest else "green")
            # Written out, as a number format follows the viewer's locale ("1,00" in German).
            label = point.data_label.text_frame
            label.text = f"{value:.2f}"
            label.paragraphs[0].runs[0].font.size = Pt(12)
            label.paragraphs[0].runs[0].font.bold = True
            point.data_label.position = XL_LABEL_POSITION.OUTSIDE_END

    def _comparison(self) -> None:
        """The Show lines on the left, before-and-after figures on the right."""
        self._title()
        self._show(0.6, 1.55, 6.7, 5.3, size=15)
        for index, callout in enumerate(self.visual.data):
            self._stat(7.8, 1.55 + index * 2.7, 4.93, 2.45, *callout)

    def _rows(self) -> None:
        """One row per Show line, each led by a short label in the logo's rounded square."""
        self._title()
        y = 1.6
        for label, line in zip(self.visual.data, self.outline.show, strict=True):
            self._box(0.6, y, 2.4, 0.95, fill="brick", rounded=0.18, name=label)
            self._text(
                0.6,
                y,
                2.4,
                0.95,
                [label],
                size=16,
                colour="FFFFFF",
                bold=True,
                centre=True,
                anchor=_middle(),
            )
            self._box(3.2, y, 9.53, 0.95, fill="panel", line="border", rounded=0.1)
            self._text(3.45, y, 9.1, 0.95, [line], size=15, anchor=_middle())
            y += 1.28

    def _goal(self) -> None:
        """The closing: the SMART goal as a large card, then the next steps."""
        self._text(
            0.9,
            0.55,
            11.5,
            0.8,
            [self.outline.title],
            size=30,
            colour="sidebar_text",
            font=HEADING_FONT,
        )
        goal, *steps = self.outline.show
        label, text = labelled(goal)
        self._box(
            0.9, 1.65, 11.53, 2.6, fill="brown_panel", line="peach", rounded=0.06, name="SMART goal"
        )
        self._text(1.25, 1.9, 10.8, 0.45, [label], size=16, colour="peach", bold=True)
        self._text(1.25, 2.4, 10.8, 1.8, [text], size=22, colour="sidebar_text")
        self._text(
            0.9,
            4.65,
            11.5,
            2.0,
            steps,
            size=18,
            colour="sidebar_text",
            bullets=True,
            bullet="peach",
            gap=10,
        )
        self._draw_logo(12.0, 6.65, 0.45)


def _right():
    """Return the alignment that sets text against its box's right edge."""
    from pptx.enum.text import PP_ALIGN

    return PP_ALIGN.RIGHT


def _middle():
    """Return the anchor that centres text vertically in its box."""
    from pptx.enum.text import MSO_ANCHOR

    return MSO_ANCHOR.MIDDLE


def check(slides: list[Slide]) -> None:
    """Refuse an outline whose slides do not match the visuals or the talk's ten minutes."""
    numbers = [slide.number for slide in slides]
    if numbers != list(range(1, len(slides) + 1)) or set(numbers) != set(VISUALS):
        raise ValueError("The outline's slides do not match the deck's visuals")
    for slide in slides:
        if VISUALS[slide.number].keyword not in slide.visual.lower():
            raise ValueError(f"Slide {slide.number}'s Visual line no longer names its visual")
    for slide in slides:
        kind = VISUALS[slide.number].kind
        if kind == "flows" and (
            len(slide.show) != LANES + 1
            or len(lanes(slide)) != LANES
            or sum(len(flows) for _, flows in lanes(slide)) != FLOW_COUNT
            or any(len(flows) > LANE_CARDS for _, flows in lanes(slide))
            or labelled(slide.show[-1]) is not None
        ):
            raise ValueError(f"Slide {slide.number} needs two lanes of eight flows, then the rule")
        if kind == "goal" and labelled(slide.show[0]) is None:
            raise ValueError(f"Slide {slide.number}'s first Show line needs its bold label")
    if sum(slide.seconds for slide in slides) != TALK_SECONDS:
        raise ValueError("The slides' times do not add up to the talk's ten minutes")


def main(argv: list[str] | None = None) -> int:
    """Read the outline, check it, and write the deck."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DECK, help="where to write the .pptx")
    options = parser.parse_args(argv)
    slides = parse_outline(OUTLINE.read_text(encoding="utf-8"))
    check(slides)
    try:
        build(slides, options.out)
    except ModuleNotFoundError as missing:
        print(f"Run this with the deck tools' Python: {missing.name} is missing.", file=sys.stderr)
        return 2
    print(f"Written: {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
