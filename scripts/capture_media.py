"""Capture the README's screenshots and GIF from the running app in demo mode (T9.27).

The owner's tool, run on the owner's machine only: it drives a browser through the app's demo
mode (synthetic users on a temporary database, T9.5, D18) and writes the screenshots, the GIF and
the frames it is made of into the gitignored `data/capture/<time>/`. It only drives the browser:
it never reads the key, the secrets file or the store, and it refuses any address but the local
app at http://localhost:8501. Every HTTP request the page makes off the local app is aborted and
service workers are blocked; Playwright's routing does not see WebSockets, and the app's only one
is its own, to the same local address.

How to capture the images again when the UI changes:

1. `.streamlit/secrets.toml` has the OpenRouter key (the chat and the weekly review call the model,
   a few cents a run) and no `[auth]` section: demo mode is ignored while one is set
   (`docs/DEPLOYMENT.md`, "Demo mode"). Restart the app after a code or data change, so the demo
   database is seeded again with last week's records (`src/demo.py`).
2. Start the app in demo mode on port 8501, with the toolbar's developer buttons hidden:
   `DEMO_MODE=1 streamlit run app.py --client.toolbarMode minimal` in Git Bash, or
   `$env:DEMO_MODE = "1"; streamlit run app.py --client.toolbarMode minimal` in PowerShell.
3. Install the `media` extra (`pip install -e ".[media]"`) and the Chromium build and FFmpeg named
   in `docs/SOURCES.md`, "Tools used to make media" (downloaded by hand, outside the repo; never
   `playwright install`).
4. In a shell without `OPENROUTER_API_KEY` set (the browser and FFmpeg inherit the shell's
   environment; the app reads the key from `secrets.toml`), run
   `python -m scripts.capture_media --browser <chrome.exe> --ffmpeg <ffmpeg.exe>` (full paths).
   One run drafts and approves one weekly review in the demo database; restart the app before a
   second run, so the review can be drafted again.
5. Look at every image (synthetic data only; no key, account or real person; only `localhost`), then
   copy the chosen files into `docs/media/` and run `python -m pytest tests/test_readme_media.py`
   (sizes and the GIF's length). `docs/TESTING.md`, "README images (T9.27)", has the checklist.

The presentation video's screenshots (T9.28): the same steps with `--video` (no `--ffmpeg` needed)
take them as PNGs, add the gymer's Today page and shoot the weekly review three times (the draft,
its buttons, approved); `scripts/make_video.py` then builds the video from that folder
(`docs/TESTING.md`, "Presentation video (T9.28)").

The Capstone deck's screenshots (T11.13): `--deck` (no `--ffmpeg` needed) needs the app started
with `streamlit run serve.py` and a chat token secret, so its Messages page can send. As the
demo gymer, it sends one made-up message, gives the consent to drafts from messages and turns on
the coach's reply drafts, then drafts entries from the messages. As the demo coach, it drafts a
reply and sends it once approved. It takes three PNGs: the gymer's draft cards, the coach's reply
draft, and the sent reply with its label. Each draft is one model call; restart the app before a
second run, so the demo database is seeded again. `scripts/make_deck.py` then builds the deck from
the images chosen into `docs/presentation/`.

The Capstone video's screenshots (T11.49): `--capstone --voice-note <wav>` (no `--ffmpeg` needed)
needs the app started with `streamlit run serve.py` and a chat token secret, as `--deck` does, and a
synthetic voice note made offline with Piper (`docs/TESTING.md`, "Presentation video of the
Capstone (T11.49)"), kept outside the repo or in the gitignored `data/eval_media/` or
`data/capture/`. The browser plays the WAV as its microphone, once, and the recording stops before
`config.VOICE_MAX_SECONDS`. Two windows, the demo gymer's and the demo coach's, side by side in one
browser, so the coach's page shows the gymer's message with no reload. It writes thirteen PNGs:
the twelve `scripts/make_video.py`'s `CAPSTONE_SHOTS` lists and `review-decide.png`. The model
calls it makes, all through the app's own pages and the consents the gymer gives in them: drafts
from messages, one per undrafted message of the gymer's; the voice note, two (the transcript, then
the cards); the reply draft, one; the client notes, one per try, up to `REVIEW_TRIES` tries while
the draft has no note; the weekly review, per try one embedding request and up to
`config.REVIEW_MAX_DRAFTS` (2) draft calls, up to `REVIEW_TRIES` tries. A run costs a few cents;
restart the app before a second run, so the demo database is seeded again.
"""

import argparse
import subprocess
import sys
import wave
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

APP_URL = "http://localhost:8501/"
# The project's folder, so the output lands in the gitignored data/capture/ wherever it is run from.
ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / "data" / "capture"
# The app's own time zone (src/config/ui.py TIME_ZONE, D21), so "last week" is the week the demo
# seeded; the script imports nothing of the app.
TIME_ZONE = ZoneInfo("Europe/Berlin")
# The window the images and the video's screenshots are taken in: a full HD screen at 100%, so a
# screenshot shows a whole page, and the video's own size (scripts/make_video.py) (T9.28: a 1280 by
# 860 window, and a 1280 by 720 one at 1.5 times the pixels, showed about two thirds of a page).
# The README shows the images at this size or smaller.
VIEWPORT = {"width": 1920, "height": 1080}
JPEG_QUALITY = 80
# The demo users' names in the picker (src/demo.py) and the question the coach asks in the chat.
COACH = "Demo coach Alex"
GYMER = "Demo gymer Sam"
QUESTION = "How much protein per day helps build muscle?"
# The GIF: the chat's frames, taken every FRAME_SECONDS while the answer appears, played back in at
# most GIF_SECONDS (the README's limit is 10 seconds and 5 MB, tests/test_readme_media.py).
FRAME_SECONDS = 0.5
GIF_SECONDS = 9.0
# Two thirds of the window, so the chat's text stays readable in the README (T9.28).
GIF_WIDTH = 1280
# A frame is kept only when it differs from the last kept one over more than this share of the
# window (the wait's spinner is smaller), and the GIF plays at least this many frames a second.
MIN_CHANGED_SHARE = 0.01
MIN_FRAME_RATE = 1.0
# How long to wait for the model: a chat answer, and a weekly review's draft (several model calls).
ANSWER_TIMEOUT_MS = 180_000
REVIEW_TIMEOUT_MS = 300_000
REVIEW_TRIES = 3
PICK_TRIES = 3
# The app's words when its checks refuse a draft (src/i18n/reviews.py, review.outcome.invalid).
REFUSED_DRAFT = "did not pass the app's checks"
# The deck's made-up message from the demo gymer, with foods, amounts and a weight to draft from.
DECK_MESSAGE = "Breakfast was 80 g of oats with two eggs, and I weighed 82.4 kg this morning."
# The Capstone video's second made-up message (T11.49), sent after the entry drafts, so the coach's
# notes have something of the kinds a note keeps (config.NOTE_KINDS): the demo's own messages hold
# none, and the note model then drafts nothing.
NOTES_MESSAGE = (
    "I can only train in the evenings this month, and I don't like fish, so please keep it out "
    "of my plan."
)
# The app's own English words the deck's capture finds on the Messages page (src/i18n/thread.py,
# src/i18n/drafts.py, src/i18n/coach_thread.py), checked against them in the tests.
MESSAGE_PLACEHOLDER = "Write a message (Ctrl+Enter sends)"
CONVERSATION = "Conversation"
# Room above the first draft card for the message it was drafted from.
CARD_HEADROOM = 190
# Scroll the element to the top, then its scrolling box back up by the given pixels.
SCROLL_TO_TOP = """(element, above) => {
    element.scrollIntoView({block: 'start'});
    let box = element.parentElement;
    while (box && box.scrollHeight <= box.clientHeight) box = box.parentElement;
    if (box) box.scrollBy(0, -above);
}"""
REPLY_TITLE = "AI reply draft"
REPLY_APPROVE = "Approve and send"
AI_LABEL = "AI draft approved by the coach"
# The Streamlit keys of the buttons it presses (views/drafts.py, views/coach_ai_consent.py,
# views/reply_drafts.py); a key is a class on the button's box (`st-key-<key>`).
GIVE_DRAFT_CONSENT = "drafts_give"
TURN_ON_REPLIES = "coach_ai_reply_"
DRAFT_ENTRIES = "drafts_start"
DRAFT_REPLY = "replies_draft_"
DRAFT_CARD = "draft_card_"
# The welcome dialog's Skip (views/getting_started.py, T11.46): it opens once a demo user is
# picked, as each pick starts a new session, and stays over the page until it is closed.
SKIP_WELCOME = "welcome_skip"
# Run in the page: put an element in the middle of the nearest box that scrolls around it.
CENTRE_IN_SCROLL_BOX = """element => {
    let box = element.parentElement;
    while (box && !(box.scrollHeight > box.clientHeight
            && getComputedStyle(box).overflowY !== 'visible')) {
        box = box.parentElement;
    }
    if (box) {
        const inner = element.getBoundingClientRect();
        const outer = box.getBoundingClientRect();
        box.scrollTop += inner.top - outer.top - outer.height / 2;
    }
}"""
# The Capstone video's capture (T11.49). The keys of the consents the gymer gives on the Messages
# page (views/coach_ai_consent.py, views/client_notes_consent.py) and on Today
# (views/media_drafts.py), of the voice note's widgets and of the coach's notes button
# (views/client_notes.py); the voice note's file must be one of these folders when it is inside the
# repo, as both are gitignored.
TURN_ON_REVIEWS = "coach_ai_review_"
ALLOW_NOTES = "client_notes_"
GIVE_MEDIA_CONSENT = "media_give"
DRAFT_FROM_MEDIA = "media_start"
DRAFT_NOTES = "client_notes_draft"
COACH_AI_TITLE = "Your coach's AI and your conversation"
DRAFTS_AI_LABEL = "Drafted by an AI model"
CHANGE_VALUES = "Change the values"
ALREADY_LOGGED = "Already logged on"
VOICE_SOURCE = "Record a voice note"
DECISION_APPROVE = "Approve"
DECISION_REJECT = "Reject"
DECISIONS_SAVE = "Save decisions"
NOTES_SAVE = "Save my decisions"
NOTES_TITLE = "Notes about this client"
NOTES_NOTHING = "No notes could be drafted now."
MEDIA_TITLE = "AI drafts of log entries from a photo or a voice note"
VOICE_NOTE_FOLDERS = (ROOT / "data" / "eval_media", OUTPUT_ROOT)
# The recording stops this long after the voice note's own end, and always before the app's limit
# (src/config/media.py VOICE_MAX_SECONDS, 60), as a fake microphone's file may play on.
VOICE_TAIL_SECONDS = 1.5
VOICE_LIMIT_SECONDS = 60
# The grams the gymer writes into one food card, so the video shows a card edited.
EDITED_GRAMS = "100"
# Centre an element in its scroll box, then the box in the window.
CENTRE_ON_PAGE = "element => element.scrollIntoView({block: 'center'})"


def check_app_url(url: str) -> str:
    """Return the app's address if `url` is the local app at http://localhost:8501, else raise."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ValueError("only http://localhost:8501 may be captured") from exc
    if (
        parts.scheme != "http"
        or parts.hostname != "localhost"
        or port != 8501
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError("only http://localhost:8501 may be captured")
    return APP_URL


def is_app_request(url: str) -> bool:
    """Return True if an HTTP request the page makes goes to the local app."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "http"
        and parts.hostname == "localhost"
        and port == 8501
        and parts.username is None
    )


def check_voice_note(path: Path) -> tuple[Path, float]:
    """Return a voice note's path and recording time if it is a WAV kept out of git, else raise."""
    note = path.resolve()
    inside_repo = note.is_relative_to(ROOT.resolve())
    if inside_repo and not any(note.is_relative_to(f.resolve()) for f in VOICE_NOTE_FOLDERS):
        raise ValueError("the voice note must be outside the repo, in data/eval_media/ or capture")
    if note.suffix.lower() != ".wav" or not note.is_file():
        raise ValueError("the voice note must be a WAV file")
    try:
        with wave.open(str(note), "rb") as audio:
            seconds = audio.getnframes() / audio.getframerate()
    except (wave.Error, EOFError) as exc:
        raise ValueError("the voice note must be a WAV file") from exc
    record = seconds + VOICE_TAIL_SECONDS
    if seconds <= 0 or record >= VOICE_LIMIT_SECONDS:
        raise ValueError(f"the voice note must last less than {VOICE_LIMIT_SECONDS} seconds")
    return note, record


def fake_microphone_args(voice_note: Path) -> list[str]:
    """Return Chromium's switches that play this WAV, once, as the page's microphone."""
    return [
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={voice_note}%noloop",
    ]


def last_monday(today: date) -> date:
    """Return the Monday of the week before `today`'s, the week the review is drafted for."""
    return today - timedelta(days=today.weekday() + 7)


def changed(previous: Path, current: Path) -> bool:
    """Return True if the two screenshots differ over more than MIN_CHANGED_SHARE of the window."""
    from PIL import Image, ImageChops

    with Image.open(previous) as before, Image.open(current) as after:
        box = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).getbbox()
        if box is None:
            return False
        area = (box[2] - box[0]) * (box[3] - box[1])
        return area > MIN_CHANGED_SHARE * after.width * after.height


def gif_command(ffmpeg: Path, frames: Path, frame_count: int, out: Path) -> list[str]:
    """Return FFmpeg's arguments that join the numbered frames into a GIF of at most GIF_SECONDS."""
    # The kept frames share the GIF's seconds, so the whole answer fits; the palette is made from
    # the frames themselves, which keeps the file small and the text sharp.
    rate = max(frame_count / GIF_SECONDS, MIN_FRAME_RATE)
    scale = f"scale={GIF_WIDTH}:-1:flags=lanczos"
    palette = "split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer"
    return [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-framerate",
        f"{rate:.3f}",
        "-i",
        str(frames / "%04d.png"),
        "-vf",
        f"{scale},{palette}",
        "-t",
        f"{GIF_SECONDS}",
        str(out),
    ]


def _parse(args: Sequence[str] | None) -> argparse.Namespace:
    """Read the command line: the app's address, the browser, FFmpeg and the mode."""
    parser = argparse.ArgumentParser(
        description=(
            "Capture the README images (T9.27), the video's (T9.28), the deck's (T11.13) or the "
            "Capstone video's (T11.49)."
        )
    )
    parser.add_argument("--url", default=APP_URL, help="the app (only http://localhost:8501)")
    parser.add_argument("--browser", type=Path, required=True, help="Chromium's chrome.exe")
    parser.add_argument("--ffmpeg", type=Path, help="FFmpeg's ffmpeg.exe (for the GIF)")
    parser.add_argument("--headed", action="store_true", help="show the browser while it runs")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--video",
        action="store_true",
        help="the presentation video's screenshots instead of the README's (T9.28)",
    )
    modes.add_argument(
        "--deck",
        action="store_true",
        help="the Capstone deck's screenshots instead of the README's (T11.13)",
    )
    modes.add_argument(
        "--capstone",
        action="store_true",
        help="the Capstone video's screenshots instead of the README's (T11.49)",
    )
    parser.add_argument(
        "--voice-note", type=Path, help="a synthetic WAV for the microphone (only with --capstone)"
    )
    return parser.parse_args(args)


def main(args: Sequence[str] | None = None) -> int:
    """Check the address and the tools, then capture into a new folder under data/capture/."""
    # No observability.configure_logging() here, unlike the other scripts (T8.2): it reads the
    # secrets file and puts the key in the environment the browser and FFmpeg would inherit, and
    # this script writes no log lines.
    options = _parse(args)
    try:
        url = check_app_url(options.url)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    images_only = options.video or options.deck or options.capstone
    if not images_only and options.ffmpeg is None:
        print("--ffmpeg is needed for the README's GIF", file=sys.stderr)
        return 2
    extra = {}
    if options.capstone != (options.voice_note is not None):
        print("--voice-note goes with --capstone, and only with it", file=sys.stderr)
        return 2
    if options.capstone:
        try:
            voice_note, record_seconds = check_voice_note(options.voice_note)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
        extra = {"capstone": True, "voice_note": voice_note, "record_seconds": record_seconds}
    tools = [options.browser] if images_only else [options.browser, options.ffmpeg]
    for tool in tools:
        if not tool.is_file():
            print(f"not found: {tool}", file=sys.stderr)
            return 2
    out = OUTPUT_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    (out / "frames").mkdir(parents=True)
    count = capture(
        url,
        options.browser,
        out,
        headed=options.headed,
        video=options.video,
        deck=options.deck,
        **extra,
    )
    if not images_only:
        gif = gif_command(options.ffmpeg, out / "frames", count, out / "chat.gif")
        subprocess.run(gif, check=True)
    print(f"written: {out}")
    return 0


def context_options() -> dict:
    """Return the browser window's settings: light, English, its size, no service worker."""
    return {
        "color_scheme": "light",
        "locale": "en-US",
        "service_workers": "block",
        "viewport": VIEWPORT,
    }


def capture(
    url: str,
    browser_path: Path,
    out: Path,
    *,
    headed: bool = False,
    video: bool = False,
    deck: bool = False,
    capstone: bool = False,
    voice_note: Path | None = None,
    record_seconds: float = 0.0,
) -> int:
    """Drive the app through the coach's and the gymer's pages; return the chat's frame count."""
    # Imported here, so the address check and its tests run without Playwright (CI installs only
    # the dev extra).
    from playwright.sync_api import sync_playwright

    # The README's images are JPEGs; the video's PNGs, as the video encodes them once more.
    ext = "png" if video else "jpg"
    # Only the Capstone video's capture has a microphone: the synthetic voice note's file.
    # English numbers too (100.00, not the system's 100,00) in the Capstone video's number fields.
    switches = []
    if capstone and voice_note:
        switches = [*fake_microphone_args(voice_note), "--lang=en-US"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=str(browser_path), headless=not headed, args=switches
        )
        context = browser.new_context(**context_options())
        context.route(
            "**/*",
            lambda route: route.continue_() if is_app_request(route.request.url) else route.abort(),
        )
        if capstone:
            context.grant_permissions(["microphone"], origin=url.rstrip("/"))
        page = context.new_page()
        page.goto(url)
        if deck:
            _deck(page, out)
            browser.close()
            return 0
        if capstone:
            _capstone(context, page, url, out, record_seconds)
            browser.close()
            return 0
        _pick_user(page, COACH)
        count = _chat(page, out, ext)
        _open(page, "Clients")
        # The client table is drawn on a canvas after the run.
        page.locator("[data-testid='stDataFrame'] canvas").first.wait_for()
        page.wait_for_timeout(1500)
        _top(page, "Clients")
        _shot(page, out / f"clients.{ext}")
        _open(page, "Client week")
        _pick(page, "Client", GYMER)
        _week(page, "Client week")
        _top(page, "Nutrition")
        _shot(page, out / f"client-week.{ext}")
        _review(page, out, video)
        _pick_user(page, GYMER)
        if video:
            # The gymer's diary, for the video's scene on the client's side (T9.28).
            _open(page, "Today")
            _top(page, "Today")
            _shot(page, out / f"today.{ext}")
        _open(page, "My week")
        _week(page, "My week")
        _top(page, "Weekly reviews")
        _shot(page, out / f"my-week.{ext}")
        _open(page, "Notifications")
        _top(page, "Notifications")
        _shot(page, out / f"notifications.{ext}")
        browser.close()
    return count


def _settle(page, timeout_ms: int = 60_000) -> None:
    """Wait until Streamlit has finished its run (its 'Running' status came and went)."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    status = page.locator("[data-testid='stStatusWidget']")
    try:
        # A quick run may end before its status shows; a long one (a model call) shows it.
        status.wait_for(state="attached", timeout=3_000)
    except PlaywrightTimeout:
        pass
    status.wait_for(state="detached", timeout=timeout_ms)
    page.wait_for_timeout(800)


def _pick(page, label: str, option: str) -> None:
    """Choose an option in the select box with this label."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    choice = page.get_by_role("option", name=option, exact=True)
    # A rerun that ends just after the click can close the list before its option shows (seen on
    # Client week in the video's window, T9.28): open it again, a few times at most.
    for _ in range(PICK_TRIES):
        page.get_by_label(label, exact=True).first.click()
        try:
            choice.click(timeout=5_000)
            break
        except PlaywrightTimeout:
            page.wait_for_timeout(1_000)
    else:
        raise RuntimeError(f"the option did not show in {PICK_TRIES} tries")
    _settle(page)


def _pick_user(page, name: str) -> None:
    """Pick this demo user, then close the welcome dialog that opens for them with Skip."""
    _pick(page, "Demo user", name)
    _wait_or_stop(page, page.locator(f"[class*='st-key-{SKIP_WELCOME}'] button"), "the welcome")
    _press(page, SKIP_WELCOME)


def _open(page, title: str) -> None:
    """Open a page from the sidebar's navigation (a click keeps the session's demo user)."""
    page.locator("[data-testid='stSidebarNav']").get_by_text(title, exact=True).click()
    _settle(page)


def _week(page, heading: str) -> None:
    """Set the page's week picker to last week, the finished week the review is about."""
    # Streamlit's date field is three spin buttons (year, month, day), not a text box: each is
    # moved with the arrow keys from its value to the target's, then a click on the page's
    # heading leaves the field, which applies the date and closes its calendar.
    monday = last_monday(datetime.now(TIME_ZONE).date())
    group = page.get_by_role("group", name="Week of").first
    for part, target in (("year", monday.year), ("month", monday.month), ("day", monday.day)):
        segment = group.get_by_role("spinbutton", name=f"{part}, Week of")
        segment.focus()
        now = int(segment.get_attribute("aria-valuenow") or target)
        for _ in range(abs(target - now)):
            segment.press("ArrowUp" if target > now else "ArrowDown")
    page.get_by_role("heading", name=heading, exact=True).first.click()
    _settle(page)
    sunday = monday + timedelta(days=6)
    page.get_by_text(f"{monday.isoformat()} to {sunday.isoformat()}").first.wait_for()


def _top(page, heading: str) -> None:
    """Scroll the main column so this heading is at the top of the window."""
    page.get_by_role("heading", name=heading, exact=True).first.evaluate(
        "element => element.scrollIntoView({block: 'start'})"
    )
    page.wait_for_timeout(600)


def _shot(page, path: Path) -> None:
    """Save the window as a JPEG, or as a PNG for the video."""
    if path.suffix == ".png":
        page.screenshot(path=str(path), type="png")
    else:
        page.screenshot(path=str(path), type="jpeg", quality=JPEG_QUALITY)


def _chat(page, out: Path, ext: str) -> int:
    """Ask the coach's question, keep frames while the answer appears, open its sources."""
    frames = out / "frames"
    box = page.get_by_placeholder("Ask about nutrition or training principles")
    box.fill(QUESTION)
    count = 0
    page.screenshot(path=str(frames / f"{count:04d}.png"))
    count += 1
    box.press("Enter")
    sources = page.get_by_text("Sources (", exact=False).last
    waited = 0
    while not sources.is_visible() and waited < ANSWER_TIMEOUT_MS:
        page.wait_for_timeout(int(FRAME_SECONDS * 1000))
        waited += int(FRAME_SECONDS * 1000)
        frame = frames / f"{count:04d}.png"
        page.screenshot(path=str(frame))
        # A frame like the last kept one (only the spinner moved) is dropped, so the wait does
        # not fill the GIF.
        if changed(frames / f"{count - 1:04d}.png", frame):
            count += 1
        else:
            frame.unlink()
    _settle(page)
    sources.click()
    page.wait_for_timeout(800)
    # The answer's last lines with their [S#] citations above, the first source cards below: the
    # expander's own heading (its <summary>) is put in the middle of the chat's scrolling box.
    # The box keeps itself scrolled to the bottom while its content grows, so this waits for the
    # expander to finish opening, then sets the box's scroll position itself.
    page.wait_for_timeout(1500)
    heading = page.locator("[data-testid='stExpander'] summary").last
    heading.evaluate(CENTRE_IN_SCROLL_BOX)
    page.wait_for_timeout(300)
    for _ in range(4):  # the open sources stay on screen for the GIF's last second
        page.screenshot(path=str(frames / f"{count:04d}.png"))
        count += 1
    _shot(page, out / f"chat.{ext}")
    return count


def _drafted(page, approve) -> bool:
    """Wait until the draft shows its Approve button (True) or the app's refusal (False)."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    # The draft's own outcome, not Streamlit's run status, which a draft's run may not show (T9.28:
    # a wait on the status clicked the button again while the draft was still being written).
    refused = page.get_by_text(REFUSED_DRAFT, exact=False)
    try:  # a refusal of the try before stays on the page until this run replaces it
        refused.first.wait_for(state="detached", timeout=10_000)
    except PlaywrightTimeout:
        pass
    # A draft that ends in an error or the session's rate limit shows neither, so this wait runs
    # out and Playwright's TimeoutError stops the capture: look at the page, then run it again.
    approve.or_(refused).first.wait_for(timeout=REVIEW_TIMEOUT_MS)
    _settle(page)
    return approve.count() > 0 and approve.first.is_visible()


def _review(page, out: Path, video: bool = False) -> None:
    """Draft the weekly review of last week, shoot it waiting for approval, then approve it."""
    approve = page.get_by_role("button", name="Approve", exact=True)
    # A draft the app's checks refuse leaves a warning and the button to draft again: try again,
    # a few times at most (each try is one model run).
    for _ in range(REVIEW_TRIES):
        page.get_by_role("button", name="Draft weekly review").click()
        if _drafted(page, approve):
            break
    else:
        raise RuntimeError(f"no draft passed the app's checks in {REVIEW_TRIES} tries")
    if video:
        # The video keeps its 1920 by 1080 window: the draft's start, then its buttons, then the
        # review once approved (T9.28).
        _top(page, "Weekly review")
        _shot(page, out / "review.png")
        approve.evaluate("element => element.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(600)
        _shot(page, out / "review-decide.png")
        approve.click()
        _settle(page)
        _top(page, "Weekly review")
        _shot(page, out / "review-approved.png")
        return
    # A taller window for this one image, so the draft and its Approve, Edit and Reject buttons
    # show together; then back to the usual size.
    _top(page, "Weekly review")
    heading = page.get_by_role("heading", name="Weekly review", exact=True).first.bounding_box()
    buttons = approve.bounding_box()
    if heading and buttons:
        height = int(buttons["y"] + buttons["height"] - heading["y"]) + 120
        tall = min(max(height, VIEWPORT["height"]), 2400)
        page.set_viewport_size({"width": VIEWPORT["width"], "height": tall})
        _top(page, "Weekly review")
    _shot(page, out / "review.jpg")
    page.set_viewport_size(VIEWPORT)
    approve.click()
    _settle(page)


def _press(page, key: str) -> None:
    """Press the first button whose Streamlit key starts with this one, then wait for the run."""
    page.locator(f"[class*='st-key-{key}'] button").first.click()
    _settle(page)


def _switch_on(page, key: str) -> None:
    """Press a consent's button only while it gives or switches on (the primary one), never off."""
    # The same key switches a use off once it is on, so a second press would undo the consent.
    # Wait for the switch first, so one not drawn yet stops the run instead of being skipped.
    page.locator(f"[class*='st-key-{key}'] button").first.wait_for()
    button = page.locator(f"[class*='st-key-{key}'] button[data-testid='stBaseButton-primary']")
    if button.count():
        button.first.click()
        _settle(page)


def _to_top(locator, above: int = 0) -> None:
    """Scroll the page so this element is at the top of the window, `above` pixels below it."""
    locator.evaluate(SCROLL_TO_TOP, above)
    locator.page.wait_for_timeout(600)


def _wait_or_stop(page, locator, step: str) -> None:
    """Wait for this element, but stop at once if the page shows an error instead."""
    error = page.get_by_test_id("stAlertContentError")
    locator.or_(error).first.wait_for(timeout=REVIEW_TIMEOUT_MS)
    if error.count() and error.first.is_visible():
        raise RuntimeError(f"The app showed an error at {step}; its log says why.")


def _deck(page, out: Path) -> None:
    """Take the deck's images: the gymer's draft cards, the coach's reply draft, the sent reply."""
    _pick_user(page, GYMER)
    _open(page, "Messages")
    box = page.get_by_placeholder(MESSAGE_PLACEHOLDER)
    box.fill(DECK_MESSAGE)
    box.press("Control+Enter")
    page.get_by_text(DECK_MESSAGE, exact=True).last.wait_for()
    _press(page, GIVE_DRAFT_CONSENT)
    _press(page, TURN_ON_REPLIES)
    _press(page, DRAFT_ENTRIES)
    # Each message is one model call; the cards show once the run is done.
    _wait_or_stop(page, page.locator(f"[class*='st-key-{DRAFT_CARD}']"), "the entry drafts")
    _settle(page)
    # The message and its first card, not the consent text above them.
    _to_top(page.locator(f"[class*='st-key-{DRAFT_CARD}']").first, above=CARD_HEADROOM)
    _shot(page, out / "drafts.png")
    _pick_user(page, COACH)
    _open(page, "Messages")
    # The coach has several clients; only the gymer's own conversation has reply drafts on.
    _pick(page, CONVERSATION, GYMER)
    _settle(page)
    _press(page, DRAFT_REPLY)
    approve = page.get_by_role("button", name=REPLY_APPROVE, exact=True)
    _wait_or_stop(page, approve, "the reply draft")
    _settle(page)
    _to_top(page.get_by_text(REPLY_TITLE, exact=True).last)
    _shot(page, out / "reply.png")
    approve.click()
    _settle(page)
    label = page.get_by_text(AI_LABEL, exact=True).last
    label.wait_for(timeout=ANSWER_TIMEOUT_MS)
    label.evaluate(CENTRE_IN_SCROLL_BOX)
    label.evaluate("element => element.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(600)
    _shot(page, out / "reply-sent.png")


def _capstone(context, gymer, url: str, out: Path, record_seconds: float) -> None:
    """Take the Capstone video's screenshots, in the order of its scenes (T11.49)."""
    _pick_user(gymer, GYMER)
    _open(gymer, "Messages")
    # The coach in a second window, so the gymer's message reaches an open page with no reload.
    coach = context.new_page()
    coach.goto(url)
    _pick_user(coach, COACH)
    _open(coach, "Messages")
    _pick(coach, CONVERSATION, GYMER)
    _messages(gymer, coach, out)
    _consents(gymer, out)
    _entry_drafts(gymer, out)
    # Sent after the drafts were saved, so no entry is drafted from it; the notes read it.
    _send(gymer, NOTES_MESSAGE)
    _voice(gymer, out, record_seconds)
    _open(coach, "Messages")
    _pick(coach, CONVERSATION, GYMER)
    _reply(coach, out)
    _open(coach, "Client week")
    _pick(coach, "Client", GYMER)
    _week(coach, "Client week")
    _notes(coach, out)
    _review(coach, out, video=True)


def _send(gymer, text: str) -> None:
    """The gymer types this made-up message and sends it, then waits until it shows."""
    box = gymer.get_by_placeholder(MESSAGE_PLACEHOLDER)
    box.fill(text)
    box.press("Control+Enter")
    gymer.get_by_text(text, exact=True).last.wait_for(timeout=ANSWER_TIMEOUT_MS)


def _messages(gymer, coach, out: Path) -> None:
    """The gymer sends the made-up message; the coach's open page shows it with no reload."""
    _send(gymer, DECK_MESSAGE)
    for page, shot in ((gymer, out / "messages-gymer.png"), (coach, out / "messages-coach.png")):
        message = page.get_by_text(DECK_MESSAGE, exact=True).last
        message.wait_for(timeout=ANSWER_TIMEOUT_MS)
        message.evaluate(CENTRE_IN_SCROLL_BOX)
        message.evaluate(CENTRE_ON_PAGE)
        page.wait_for_timeout(600)
        _shot(page, shot)


def _consents(gymer, out: Path) -> None:
    """The gymer gives the consents the scenes need, then the switches are shot from the top."""
    for key in (GIVE_DRAFT_CONSENT, TURN_ON_REPLIES, TURN_ON_REVIEWS, ALLOW_NOTES):
        _switch_on(gymer, key)
    _to_top(gymer.get_by_text(COACH_AI_TITLE, exact=True).first, above=CARD_HEADROOM)
    _shot(gymer, out / "consents.png")


def _entry_drafts(gymer, out: Path) -> None:
    """Draft entries from a message, edit one card, reject the one already logged, save."""
    _press(gymer, DRAFT_ENTRIES)
    cards = gymer.locator(f"[class*='st-key-{DRAFT_CARD}']")
    _wait_or_stop(gymer, cards, "the entry drafts")
    _settle(gymer)
    label = gymer.get_by_test_id("stAlert").filter(has_text=DRAFTS_AI_LABEL).first
    _to_top(label, above=CARD_HEADROOM)
    _shot(gymer, out / "drafts.png")
    count = cards.count()
    # The card the app marks as already logged is rejected (the last one if none is), and the
    # first other food card is edited, so the video shows each decision.
    logged = [cards.nth(i).get_by_text(ALREADY_LOGGED).count() > 0 for i in range(count)]
    rejected = logged.index(True) if any(logged) else count - 1
    edited = False
    for index in range(count):
        card = cards.nth(index)
        change = card.get_by_text(CHANGE_VALUES, exact=True)
        if index != rejected and not edited and change.count():
            grams = card.locator("[class*='_grams'] input")
            if grams.count():
                change.first.click()
                grams.first.fill(EDITED_GRAMS)
                grams.first.press("Tab")
                edited = True
        choice = DECISION_REJECT if count > 1 and index == rejected else DECISION_APPROVE
        card.get_by_text(choice, exact=True).last.click()
        gymer.wait_for_timeout(300)
    save = gymer.get_by_role("button", name=DECISIONS_SAVE, exact=True).first
    save.evaluate("element => element.scrollIntoView({block: 'end'})")
    gymer.wait_for_timeout(600)
    _shot(gymer, out / "drafts-decided.png")
    save.click()
    _settle(gymer)


def _voice(gymer, out: Path, record_seconds: float) -> None:
    """Record the synthetic voice note on Today, then draft entries from it (consent (c))."""
    _open(gymer, "Today")
    _press(gymer, GIVE_MEDIA_CONSENT)
    gymer.get_by_text(VOICE_SOURCE, exact=True).first.click()
    _settle(gymer)
    record = gymer.get_by_test_id("stAudioInputActionButton").first
    record.click()
    gymer.wait_for_timeout(int(record_seconds * 1000))
    record.click()
    start = gymer.locator(f"[class*='st-key-{DRAFT_FROM_MEDIA}'] button").first
    start.wait_for(timeout=REVIEW_TIMEOUT_MS)
    _to_top(gymer.get_by_text(MEDIA_TITLE, exact=True).first)
    _shot(gymer, out / "voice.png")
    start.click()
    # Two model calls: the transcript, then the cards.
    cards = gymer.locator(f"[class*='st-key-{DRAFT_CARD}']")
    _wait_or_stop(gymer, cards, "the voice note's drafts")
    _settle(gymer)
    _to_top(cards.first, above=CARD_HEADROOM)
    _shot(gymer, out / "voice-cards.png")


def _reply(coach, out: Path) -> None:
    """The coach drafts a reply, shoots it, approves it and shoots the sent, labelled message."""
    _press(coach, DRAFT_REPLY)
    approve = coach.get_by_role("button", name=REPLY_APPROVE, exact=True)
    _wait_or_stop(coach, approve, "the reply draft")
    _settle(coach)
    _to_top(coach.get_by_text(REPLY_TITLE, exact=True).last)
    _shot(coach, out / "reply-draft.png")
    approve.click()
    _settle(coach)
    label = coach.get_by_text(AI_LABEL, exact=True).last
    label.wait_for(timeout=ANSWER_TIMEOUT_MS)
    label.evaluate(CENTRE_IN_SCROLL_BOX)
    label.evaluate(CENTRE_ON_PAGE)
    coach.wait_for_timeout(600)
    _shot(coach, out / "reply-sent.png")


def _notes(coach, out: Path) -> None:
    """The coach drafts notes from the client's messages, shoots the cards and saves them."""
    save = coach.get_by_role("button", name=NOTES_SAVE, exact=True)
    error = coach.get_by_test_id("stAlertContentError")
    nothing = coach.get_by_text(NOTES_NOTHING, exact=True)
    # A draft with no note shows a line and the button to draft again: try again, a few times at
    # most (each try is one model call). An error stops at once, as `_wait_or_stop` does.
    for _ in range(REVIEW_TRIES):
        _press(coach, DRAFT_NOTES)
        save.or_(error).or_(nothing).first.wait_for(timeout=REVIEW_TIMEOUT_MS)
        if error.count() and error.first.is_visible():
            raise RuntimeError("The app showed an error at the notes draft; its log says why.")
        if save.count():
            break
    else:
        raise RuntimeError(f"no notes were drafted in {REVIEW_TRIES} tries")
    _settle(coach)
    _to_top(coach.get_by_role("heading", name=NOTES_TITLE, exact=True).first)
    _shot(coach, out / "notes.png")
    save.click()
    _settle(coach)


if __name__ == "__main__":
    sys.exit(main())
