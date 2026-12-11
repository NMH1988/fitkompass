"""Record the public demo's model replies by pressing each AI action in demo mode (T11.56).

The owner's tool, run on the owner's machine only. Like `scripts/capture_media.py`, whose browser
helpers it uses, it only drives a browser through the app's own pages (made-up users on a
temporary database, T9.5): it never reads the key, the secrets file or the store, and it refuses
any address but the local app at http://localhost:8501. The app does the recording: started with
`DEMO_RECORD`, each model and embeddings client is wrapped so its replies are written to
`data/demo_replays.json` (`src/replay.py`), which is committed.

How to record again (with the key, a few cents a run):

1. `.streamlit/secrets.toml` has the OpenRouter key and no `[auth]` section, and the index is built.
2. Start the app on port 8501 with demo mode and recording on, from this checkout:
   `$env:DEMO_MODE = "1"; $env:DEMO_RECORD = "1"; streamlit run app.py --server.port 8501`
   (PowerShell). A fresh start seeds the demo database again; restart it before a second run.
3. With the `media` extra and the Chromium build named in `docs/SOURCES.md`, run
   `python -m scripts.record_demo_replays --browser <chrome.exe>`.
4. Stop the app, then start it as the public demo (`$env:PUBLIC_DEMO = "1"` instead of
   `DEMO_RECORD`) and run the same command with `--check`: every step must show its recorded answer.
   `--check` makes no model call, so it also tries the steps out before a recording run (each step
   then ends at the "recorded answers only" message; add `--dry-run` to accept that).

The steps, in order, as the demo's own users: Sam gives consent (a) and turns on the coach's AI uses
(reviews, suggested foods) and the client notes, drafts entries from each of their messages
(rejecting each card, so the next message is drafted), and asks for dishes for each meal of the
coach's plan (consent (d)); the coach asks each question of `CHAT_QUESTIONS` in a new chat,
and on Client week drafts suggested foods, client notes and last week's review. No reply draft:
the public demo runs `app.py` without the chat socket, so its Messages page is read-only and offers
none (`views/reply_drafts.py`).
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from scripts import capture_media as browser

# The coach's chat questions with a recorded answer: the same as src/demo.py's CHAT_QUESTIONS
# (tests/test_record_demo_replays.py checks), written here so the script needs only Playwright.
CHAT_QUESTIONS = (
    "How much protein a day helps build muscle?",
    "How many sets per week build the most muscle?",
)
# The fixed message the public demo shows when no reply was recorded (src/i18n/messages.py).
REPLAY_MISSING = "This demo replays recorded AI answers for its own made-up data only."
CHAT_PLACEHOLDER = "Ask about nutrition or training principles"
# The start of the line the drafts section shows when every message is drafted (drafts.done):
# a message with nothing to log gives no card, so this also ends a drafts step.
DRAFTS_DONE = "Done. Cards drafted:"
MEALS = ("Breakfast", "Lunch", "Snack", "Dinner")
DISH_CONSENT = "dishes_give"
DISH_CONSENT_TITLE = "Your consent to AI dish suggestions"
DISH_MEAL = "dishes_meal"
DISH_START = "dishes_start"
DISH_PICK = "dishes_pick_"
DISH_STOP = "dishes_stop"
TURN_ON_FOODS = "coach_ai_foods_"
FOODS_DRAFT = "suggestions_ai_draft_"
FOODS_DISCARD = "suggestions_ai_discard_"
REVIEW_START = "weekly_review_start"
NEW_CHAT = "new_chat"
SOURCES = "Sources ("
STEP_TIMEOUT_MS = browser.REVIEW_TIMEOUT_MS


class Run:
    """One pass through the steps: records (or checks) and counts the steps that answered."""

    def __init__(self, page, *, check: bool, dry_run: bool):
        """Keep the page and the mode; no step has run yet."""
        self.page = page
        self.check = check
        self.dry_run = dry_run
        self.answered: list[str] = []
        self.missing: list[str] = []

    def outcome(self, step: str, done) -> None:
        """Wait for the step's own result, the replay-missing message or an error; note which."""
        missing = self.page.get_by_text(REPLAY_MISSING, exact=False)
        error = self.page.get_by_test_id("stAlertContentError")
        done.or_(missing).or_(error).first.wait_for(timeout=STEP_TIMEOUT_MS)
        browser._settle(self.page)
        if missing.count() and missing.first.is_visible():
            self.missing.append(step)
            if not self.dry_run:
                raise RuntimeError(f"no recorded answer at {step}")
            return
        if error.count() and error.first.is_visible():
            raise RuntimeError(f"the app showed an error at {step}; its log says why")
        self.answered.append(step)


def _parse(args: Sequence[str] | None) -> argparse.Namespace:
    """Read the command line: the app's address, the browser and the mode."""
    parser = argparse.ArgumentParser(description="Record (or check) the public demo's replies.")
    parser.add_argument("--url", default=browser.APP_URL, help="the app (only localhost:8501)")
    parser.add_argument("--browser", type=Path, required=True, help="Chromium's chrome.exe")
    parser.add_argument("--headed", action="store_true", help="show the browser while it runs")
    parser.add_argument(
        "--check", action="store_true", help="the app runs as the public demo: replay, no model"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="with --check: accept steps with no recording"
    )
    return parser.parse_args(args)


def main(args: Sequence[str] | None = None) -> int:
    """Check the address and the browser, then press each AI action once."""
    options = _parse(args)
    try:
        url = browser.check_app_url(options.url)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if options.dry_run and not options.check:
        print("--dry-run goes with --check", file=sys.stderr)
        return 2
    if not options.browser.is_file():
        print(f"not found: {options.browser}", file=sys.stderr)
        return 2
    run = record(
        url, options.browser, headed=options.headed, check=options.check, dry_run=options.dry_run
    )
    print(f"answered: {len(run.answered)} steps; no recording: {len(run.missing)}")
    for step in run.missing:
        print(f"  no recording: {step}")
    return 0


def record(url: str, browser_path: Path, *, headed=False, check=False, dry_run=False) -> Run:
    """Drive the app through each AI action as the demo's gymer, then its coach."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch(
            executable_path=str(browser_path), headless=not headed, args=["--lang=en-US"]
        )
        context = chromium.new_context(**browser.context_options())
        context.route(
            "**/*",
            lambda route: (
                route.continue_() if browser.is_app_request(route.request.url) else route.abort()
            ),
        )
        page = context.new_page()
        page.goto(url)
        run = Run(page, check=check, dry_run=dry_run)
        _gymer(run)
        _coach(run)
        chromium.close()
    return run


def _gymer(run: Run) -> None:
    """As Sam: the consents, the entry drafts of each message, the dishes of each meal."""
    page = run.page
    browser._pick_user(page, browser.GYMER)
    browser._open(page, "Messages")
    for key in (
        browser.GIVE_DRAFT_CONSENT,
        browser.TURN_ON_REVIEWS,
        TURN_ON_FOODS,
        browser.ALLOW_NOTES,
    ):
        browser._switch_on(page, key)
    _entry_drafts(run)
    browser._open(page, "Meal plan")
    consent = page.locator(f"[class*='st-key-{DISH_CONSENT}'] button")
    if consent.count():
        # Consent (d) is in an expander, closed until opened.
        page.get_by_text(DISH_CONSENT_TITLE, exact=True).first.click()
        page.wait_for_timeout(500)
        browser._press(page, DISH_CONSENT)
    for meal in MEALS:
        _dishes(run, meal)


def _entry_drafts(run: Run) -> None:
    """Draft entries from each of Sam's messages: reject every card, so the next is drafted."""
    page = run.page
    browser._press(page, browser.DRAFT_ENTRIES)
    cards = page.locator(f"[class*='st-key-{browser.DRAFT_CARD}']")
    save = page.get_by_role("button", name=browser.DECISIONS_SAVE, exact=True)
    for number in range(1, 10):
        done = page.get_by_text(DRAFTS_DONE, exact=False)
        run.outcome(f"entry drafts, message {number}", cards.first.or_(done))
        if not cards.count():
            return
        for index in range(cards.count()):
            cards.nth(index).get_by_text(browser.DECISION_REJECT, exact=True).last.click()
            page.wait_for_timeout(300)
        save.first.click()
        browser._settle(page, STEP_TIMEOUT_MS)
        if not cards.count():
            return


def _dishes(run: Run, meal: str) -> None:
    """Ask for dishes for one meal of the plan, then stop the run."""
    page = run.page
    # The meal picker is a segmented control: its options are radio buttons.
    page.locator(f"[class*='st-key-{DISH_MEAL}']").get_by_role(
        "radio", name=meal, exact=True
    ).click()
    browser._settle(page)
    browser._press(page, DISH_START)
    stop = page.locator(f"[class*='st-key-{DISH_STOP}'] button")
    run.outcome(f"dishes, {meal.lower()}", stop.first)
    if stop.count():
        stop.first.click()
        browser._settle(page)


def _coach(run: Run) -> None:
    """As the coach: the chat's questions, then Client week's three drafts."""
    page = run.page
    browser._pick_user(page, browser.COACH)
    for question in CHAT_QUESTIONS:
        _ask(run, question)
    browser._open(page, "Client week")
    browser._pick(page, "Client", browser.GYMER)
    browser._week(page, "Client week")
    browser._press(page, FOODS_DRAFT)
    run.outcome("suggested foods", page.locator(f"[class*='st-key-{FOODS_DISCARD}'] button").first)
    nothing = page.get_by_text(browser.NOTES_NOTHING, exact=True)
    save = page.get_by_role("button", name=browser.NOTES_SAVE, exact=True)
    browser._press(page, browser.DRAFT_NOTES)
    run.outcome("client notes", save.or_(nothing).first)
    _review(run)


def _ask(run: Run, question: str) -> None:
    """Ask one question as the first of a new chat (the public demo offers it as a button)."""
    page = run.page
    browser._open(page, "Chat")
    new_chat = page.locator(f"[class*='st-key-{NEW_CHAT}'] button")
    if new_chat.count() and new_chat.first.is_enabled():
        new_chat.first.click()
        browser._settle(page)
    if run.check:
        page.get_by_role("button", name=question, exact=True).first.click()
    else:
        box = page.get_by_placeholder(CHAT_PLACEHOLDER)
        box.fill(question)
        box.press("Enter")
    run.outcome(f"chat: {question}", page.get_by_text(SOURCES, exact=False).last)


def _review(run: Run) -> None:
    """Draft last week's review; a draft the app's checks refuse is tried again, a few times."""
    page = run.page
    approve = page.get_by_role("button", name="Approve", exact=True)
    refused = page.get_by_text(browser.REFUSED_DRAFT, exact=False)
    for _ in range(browser.REVIEW_TRIES):
        browser._press(page, REVIEW_START)
        run.outcome("weekly review", approve.or_(refused).first)
        if approve.count() or run.missing[-1:] == ["weekly review"]:
            return
    raise RuntimeError(f"no review draft passed the app's checks in {browser.REVIEW_TRIES} tries")


if __name__ == "__main__":
    sys.exit(main())
