# UI design

How the Streamlit app looks and where each piece of information lives. Accepted by the owner on 2026-10-19 as the working design (mockup v5, `docs/ui/mockup-v5.html`); it may change later. Built with Streamlit 1.66 native elements, `.streamlit/config.toml` and, since T9.23, one stylesheet of our own for layout only ("The custom CSS layer"). Of the owner's decisions of 2026-10-30, the new name, "Fitcoach AI Assistant" (T9.22), the brand sidebar, the language control in the sidebar and the custom CSS layer (T9.23) are built; the cards on phones are planned (T9.15): see "The owner's UI decisions of 2026-10-30" below. The rest of this file describes the app as it is.

**Serves:** core 5 (intuitive UI that shows sources, tool results and progress), Medium 5 and 6, AC-1, AC-3, AC-6, AC-10. Colours, the empty-state suggestions and other visual polish are beyond the brief (owner's request) and belong to the extras group in `docs/IMPLEMENTATION_PLAN.md`.

## Principles

- **The chat comes first.** The Ask tab shows only what a user needs to read an answer: the answer, its sources and its tool result. Everything else is one tab away.
- **One accent colour** (brick orange since T11.26, teal-green before) on a warm neutral base; one primary button per view.
- **Readable text:** body 17 px (Streamlit's default is 16 px); captions for labels and meta lines. The owner found 14 px too small to read in the chat (2026-10-20, T3.1).
- **Native elements, one stylesheet for layout (T9.23, owner's decision, 2026-10-30; replaces "native first"):** the page is built from Streamlit's own elements (`st.chat_message`, `st.metric`, `st.badge`, `st.tabs`, `st.status`, `st.dialog`); no `unsafe_allow_html`. Where layout needs more, one stylesheet of our own, `assets/app.css`, is loaded once per run with `st.html(config.APP_CSS_PATH)` (a style-only `st.html` goes to Streamlit's event container and takes no space; `config.APP_CSS_PATH` is built from `config.PROJECT_ROOT`, as `st.html` reads a relative path from the working directory). Its rules, each checked by `tests/test_stylesheet.py`:
  - it loads and runs nothing: no `@import`, `url(`, `//`, `<`, `expression(`, `javascript:` or `behavior:`, and no at-rule but `@media (max-width: Npx)`, with N always `config.PHONE_MAX_WIDTH_PX` (640, where Streamlit 1.66 stacks columns), so nothing is fetched from another host and visitors' IPs stay off third-party hosts, as with the system font;
  - its selectors use only `.st-key-<key>` classes (from `st.container(key=...)`) and the `data-testid` values on the test's list (today `stDialog` and `InputInstructions`; the page menu's rule, T9.5, also names `stSidebarNavLink` and `stMarkdownContainer` in its one exact selector); Streamlit renames test ids without notice, so each one on the list is a known risk;
  - it sets no colour (owner's choice): light and dark mode come from the theme alone; a colour the theme cannot give goes to the owner; the one exception is the app's title on every page (T9.5, owner's choices of 2026-11-02: its gradient, size and weight, from `config.TITLE_GRADIENT`, each colour at least 3:1 on both modes); the page menu's font size is the second type rule (T9.5); the start page's sign-in button is the third exception and the only animation (T9.5, owner's choice of 2026-11-02: the same gradient colours and white text, at least 3:1 on every stop as large bold text, sliding every 6 s with a `drop-shadow` glow, stopped by `prefers-reduced-motion: reduce`);
  - every rule but the app's title and the page menu's size changes only layout, spacing or visibility (`display`, `gap`, `margin*`, `padding*`, `flex*`, `width`, `min-width`, `max-width`, with lengths and layout keywords as values), so if Streamlit renames a class or test id the rule stops applying and the page falls back to Streamlit's own layout; AppTest draws no CSS, so this is checked on the file and in the browser with the stylesheet emptied (`docs/TESTING.md`).
  - it never hides or moves out of view what must stay visible: the disclaimer and its badge (AC-12), the guard's and the guardrails' messages, errors, and the AI and source notices (owner's choice, 2026-10-31, after code review round 1): a rule may select such an element only to change its spacing, and review checks this for every new rule, as neither AppTest nor the file test can see what a rule hides;
  - **Its first rule (T4.6, moved into the stylesheet in T9.23):** inside the "Your details" dialog it hides Streamlit's in-field "Press Enter to apply" (`[data-testid="InputInstructions"]`, scoped to `[data-testid="stDialog"]`), and the dialog's first line is the hint `config.PROFILE_FORM_HINT` ("Type your values, then press Save. Values are checked when you save."). Why: the text inside the field looked wrong; Streamlit 1.66 hides it only inside `st.form(enter_to_submit=False)`, and the dialog is not a form so the units switch can convert typed values. A typed number is applied when the field loses focus, so Save right after typing keeps it (checked in the browser, metric and imperial). Until T9.23 the rule was its own string, `config.PROFILE_DIALOG_CSS`, drawn only while the dialog was open; it now loads with the stylesheet on every run, scoped to the dialog. If a later Streamlit renames the test id, the text comes back and nothing breaks.
- **Sentence case**, Material Symbols icons (`:material/name:`), no emoji in the UI.

## The owner's UI decisions of 2026-10-30

Built (the phone cards with T9.15). Chosen by the owner while reviewing the T9.15 dashboard mockups (Clients, a client's week, My week, dark mode, tablet 820 px and phone 390 px) on a Claude Design canvas, which is outside the repo; the tickets are in `docs/IMPLEMENTATION_PLAN.md` ("The owner's UI decisions of 2026-10-30"). The sections below describe what is built.

| Decision | What changes | Ticket |
|---|---|---|
| The app's name becomes "Fitcoach AI Assistant" | `config.APP_TITLE` (the page title, the header, the summary PDF's title and footer), the German title too (a name is not translated; owner's choice), the README and the agents' descriptions. The PDF's file name and the records (PROGRESS, done tickets, screenshots) stay as written | T9.22 (built) |
| The app's name becomes "FitKompass" (Capstone) | `config.APP_TITLE`, the same in both languages; the header's intro and the About text say the app is a coaching workspace with an AI agent (Claude's wording, approved by the owner); the sidebar keeps the icon logo with no text, and the page icon stays `:material/nutrition:` (owner's choices in T11.2) | T11.2 (built) |
| A logo of our own and a brick-orange theme (owner's choices, 2026-11-28) | Logo D, a dumbbell crossed by a compass needle on a rounded brick-orange square (`assets/logo.svg`, our own drawing), as `st.logo(config.LOGO_PATH, size="large")` and the page icon, with no text beside it; the theme's accent brick orange `#B9461B` (dark mode `#D95F2B`) on a warm cream (`#FBF7F2`), the brand sidebar deep brown, the title and sign-in gradient brick to amber; the visitor's system font (`ui-sans-serif, system-ui`, Source Sans as the fallback); the macro colours unchanged ("Theme") | T11.26 (built) |
| The language control moves to the sidebar | `st.segmented_control` labelled "Language" ("Sprache" in German; owner's choice), options "English" and "Deutsch", no icon, values still `en`/`de`; the header row keeps only the "Not medical advice" badge. Replaces "Control" under "Language" | T9.23 (built) |
| A custom CSS layer for the whole app | One stylesheet of our own, `assets/app.css`, loaded once per run with `st.html(config.APP_CSS_PATH)` (a style-only `st.html` takes no space). Rules aim at `.st-key-<key>` classes (from `st.container(key=...)`) and a few `data-testid` values on a tested list; nothing is loaded from another host (no `@import`, no `url(`, no CDN), so visitors' IPs stay off third-party hosts, as with the system font; no colours in it (owner's choice), so light and dark mode come from the theme; every rule changes only layout, spacing or visibility, so the page still works if Streamlit renames a class. Replaces "Native first" and its one exception. One exception since T9.5 (owner's choice, 2026-11-02): the app's title (`.st-key-app_title h1`, on the start page and in every page's header) may set its size, weight and a gradient from `config.TITLE_GRADIENT` with a solid fallback, each colour at least 3:1 on both modes' backgrounds (large text); `tests/test_stylesheet.py` allows nothing else in that rule and still refuses colour everywhere else; and the page menu's labels (`[data-testid="stSidebarNavLink"] [data-testid="stMarkdownContainer"]`) may set a font size of 1-1.99rem, nothing else | T9.23 (built), T9.5 (the two exceptions) |
| A brand sidebar | `[theme.light.sidebar]` and `[theme.dark.sidebar]` in `.streamlit/config.toml`: deep green background (replaced by T11.26's deep brown, row above), light text, the sidebar's own primary, secondary and border colours (values from the T9.15 mockups, as the Design system had none; contrast tested in both modes); `st.logo(":material/nutrition:")`, an icon, not an image file (owner's choice of icon, 2026-10-31; the SVG logo since T11.26). The sidebar's donut has its own palette, as the macro colours could not keep 3:1 on deep green (owner's choice, 2026-10-31; "Theme") | T9.23 (built) |
| Cards for the coach's client list on phones | Both the table and the cards are drawn (containers keyed `client_cards` and `client_table`); the stylesheet's media query at `config.PHONE_MAX_WIDTH_PX` (a test keeps the two equal) shows the cards on phones and the table on tablets and desktops, as Streamlit cannot read the screen width. Only this list: the rest of a phone layout stays in the Capstone (`docs/PRD.md`). As built: `.st-key-client_cards` is hidden by default, and the one `@media (max-width: 640px)` shows it (`display: flex`, Streamlit's own) and hides `.st-key-client_table` | T9.15 (built) |

A week in progress counts its logged days out of the whole week, "4 of 7 days logged", as AC-26 words it (owner's choice, 2026-10-30; T9.15).

## Theme (`.streamlit/config.toml`)

```toml
[theme]
font = "ui-sans-serif, system-ui, sans-serif"  # the visitor's system font (T11.26), Streamlit's bundled Source Sans as the fallback; nothing fetched from another host
baseFontSize = 17
baseRadius = "0.5rem"
buttonRadius = "0.5rem"
showWidgetBorder = true
showSidebarBorder = true
metricValueFontSize = "1.25rem"
linkUnderline = false

[theme.light]
primaryColor = "#B9461B"     # brick orange (T11.26), dark enough for white button text (WCAG AA)
backgroundColor = "#FBF7F2"  # warm cream
secondaryBackgroundColor = "#F4EEE7"
textColor = "#15100D"        # dark enough that captions (60% opacity) meet WCAG AA (T7.3)
borderColor = "#E3DAD0"
greenColor = "#0F6E56"
orangeColor = "#BA7517"
violetColor = "#534AB7"

[theme.dark]
primaryColor = "#D95F2B"
backgroundColor = "#16120F"
secondaryBackgroundColor = "#211A16"
textColor = "#EDE6DF"
borderColor = "#3A2F28"
greenColor = "#5DCAA5"
orangeColor = "#EF9F27"
violetColor = "#AFA9EC"

[theme.light.sidebar]         # the brand sidebar (T9.23): deep brown since T11.26, light text, in both modes
primaryColor = "#F08A55"
backgroundColor = "#3A1A0E"
secondaryBackgroundColor = "#4A2416"
textColor = "#F7EFE9"
borderColor = "#6A3A24"
blueColor = "#3D9DF3"
blueTextColor = "#9CCBF7"

[theme.dark.sidebar]
primaryColor = "#F08A55"
backgroundColor = "#2B1A12"
secondaryBackgroundColor = "#3A2419"
textColor = "#F7EFE9"
borderColor = "#553321"
blueColor = "#3D9DF3"
blueTextColor = "#9CCBF7"
```

Both `[theme.light]` and `[theme.dark]` are set, so users keep the light/dark toggle. Exact hex values may be tuned when the theme is built; check contrast in both modes.

**The brand sidebar (T9.23, owner's decision, 2026-10-30):** `[theme.light.sidebar]` and `[theme.dark.sidebar]` make the sidebar deep brown with light text in both modes (a slightly darker brown in dark mode), with its own primary (a light orange, `#F08A55`), widget background and border (T11.26, owner's choice, 2026-11-28; deep green with the dark theme's green as its primary from T9.23, values from the T9.15 mockups). `tests/test_theme.py` checks the main theme's rules for the sidebar: text and captions (60% opacity) meet WCAG AA on the sidebar's background and its widgets' background in both modes, and the primary as text (the selected option of the goal and language controls) meets 4.5:1 on both. Known limit: white text on the sidebar's primary is 2.5:1, so a primary button in the sidebar (none today; T9.5's sign-in may want one) needs its own colour check first.

Macro colours (charts, set in the Vega-Lite spec): protein `#168A6C`, carbohydrate `#7A6FD0`, fat `#B87318`. One palette for both modes (owner's choice in T4.7, 2026-10-20): each colour has at least 3:1 contrast against both main backgrounds in light and dark mode (WCAG 1.4.11 for graphics; `tests/test_theme.py`), so they differ by hue, not lightness. The charts cannot follow a theme switch reliably (`st.context.theme` may be wrong right after one in Streamlit 1.66), so no per-theme shades. The values are always also shown as text. Neighbouring colours differ by hue, not lightness (about 1.1:1 between them), so the donut has gaps between its parts; in the stacked bars the parts touch, and the legend and the values in text tell them apart. The first palette (protein `#0F6E56`, carbohydrate `#5DCAA5`, fat `#EF9F27`) fell to 2.0:1 (carbohydrate) and 2.2:1 (fat) on the light background (T4.4).

Sidebar donut colours (T9.23, owner's choice, 2026-10-31): protein `#5DCAA5`, carbohydrate `#AFA9EC`, fat `#EF9F27` (`config.SIDEBAR_MACRO_COLORS`, the dark theme's green, violet and orange). The palette above could not keep 3:1 on T9.23's deep green sidebar (protein was 2.1:1 on its light-mode widget background) and keeps it only just on T11.26's deep brown one (protein 3.1:1), so the sidebar's donut keeps its own palette: each colour keeps about 6:1 on both sidebar backgrounds in both modes, more than its main colour (`tests/test_theme.py`). Each macro keeps its hue (teal-green, violet, orange), so the donut and the My targets bar read alike; the other choices were a light card surface behind the donut (the kcal in the middle, drawn in the sidebar's light text colour, would then be unreadable) or no donut in the sidebar.

## Page layout

`st.set_page_config(page_title="FitKompass", page_icon=config.LOGO_PATH, layout="wide")` (the title is `config.APP_TITLE`, the same in both languages since T9.22; the icon is the app's SVG logo since T11.26, `:material/nutrition:` before), with the header and tabs in the middle of three columns weighted `PAGE_COLUMN_WEIGHTS` = (1, 6, 1). The content takes about three quarters of the main area (about 1,050 px on a 1920 px screen with the sidebar open, instead of about 700 px with the centered layout) without lines too long to read; on a laptop it is about as wide as before (owner's request, 2026-10-20, T3.1).

### Sidebar: the profile

The sidebar is the brand sidebar (T9.23): deep brown with light text in both modes since T11.26 ("Theme"), with `st.logo(config.LOGO_PATH, size="large")` at its top (the same logo as the page icon; also shown in the header while the sidebar is collapsed). The logo is an SVG file of our own that Streamlit reads as text and sends as a `data:image/svg+xml` URL, so no image is opened with Pillow (`docs/SECURITY.md`); it holds only shapes (`tests/test_brand.py`). Screenshots: `docs/ui/t11.26-*`; before T11.26 (deep green, a Material icon), `docs/ui/t9.23-sidebar-light.jpg` and `docs/ui/t9.23-sidebar-dark.jpg`; with the last answer card, `docs/ui/t9.23-last-answer-light.jpg` and `docs/ui/t9.23-last-answer-dark.jpg`.

| Element | Streamlit | Notes |
|---|---|---|
| Pages menu (T9.5) | `st.navigation` in the sidebar, at its top, its labels at 1.15rem (owner's choice, 2026-11-02) | Only when the role has more than one page (a coach: Chat, Clients (T9.12) and My data; a gymer: My profile, Today (T9.13), Workouts (T9.14), Coach and sharing (T9.12) and My data, no chat, owner's choice of 2026-11-02); a guest has one page, so no menu |
| Account block (T9.5) | Under the menu (the chat page draws a divider under it; on the other pages About's divider follows) | No sign-in button here (owner's choice, 2026-11-02: sign-in is the start page's). With an `[auth]` section there is no guest (owner's choice, 2026-11-02), so nothing for one here; a copy with no `[auth]`: a caption that sign-in is off (or that `secrets.toml` could not be read); nothing on the start page itself; demo mode: a "Demo user" `st.selectbox` ("None (back to the start page)" and the demo users) with a caption; signed in: the display name, escaped, with the role as a subheader (owner's choice, 2026-11-02), and "Sign out" (not in demo mode). At the top, so the language control stays last, as the answer prompt says |
| "Your profile" heading | `st.header` with `:material/person:` | Larger than `st.subheader` (owner's request, 2026-10-20) |
| Goal | `st.segmented_control` (Build muscle / Lose fat / Maintain, with icons), `width="stretch"` | Changing it recalculates the targets |
| Weight, height, age, sex | `st.columns(2)` of `st.metric(..., border=True)` | Values large, labels small; shown in the chosen units |
| Activity | `st.metric(..., border=True)` full width | e.g. "Moderate · 4-5 times" |
| Edit details | `st.button("Edit details", icon=":material/edit:", width="stretch")` | Opens the profile form in an `st.dialog` (owner's choice in T4.1): a Metric / Imperial switch, then plain inputs and a Save button, not an `st.form`, so switching units converts the values already typed. Validation messages come from `src/profile.py` |
| Daily target | `st.metric("Daily target", "3,035 kcal", border=True)`, after Edit details | Always visible, whatever tab is open; built in T4.7 (split from T4.4 by the owner on 2026-10-20). Computed on every run from the session profile with `registry.macro_targets()`, the same function the macro tool uses, so it follows the goal control at once and makes no model call |
| My targets (summary card) | `st.container(border=True)`: "My targets", a donut of the energy split in the sidebar donut colours (T9.23; "Theme") (`st.vega_lite_chart`, an `arc` mark with `innerRadius`, gaps between the parts, `MACRO_DONUT_HEIGHT_PX` = 150 with the legend on its right) with the daily kcal in the middle, then one caption per macro ("**Protein** 152 g · 20% · 1.9 g/kg", g/lb in imperial), a warning line when protein was lowered, and "More in the My targets tab." | The full view stays in the My targets tab. One donut, not one circle per value: the three macros are parts of the kcal total, and kcal is the total, not a fourth part. Text values carry the numbers, as angles are harder to compare than lengths and colour is never the only signal. Owner's choice, 2026-10-20 (built in T4.7). The lines sit under the donut, not beside it: the sidebar is too narrow for both. Streamlit's chart theme colours axes and legends but leaves text marks black (unreadable in dark mode), so the kcal in the middle uses `currentColor`, which follows the page's text colour, even right after a theme switch (checked in the browser) |
| Privacy note | `st.caption(":material/lock: ...")`, then for a signed-in user `st.page_link` "See, export or delete it in My data" | A guest: "Kept for this session only; sent to the AI model through OpenRouter when a question needs it" (T9.5, after compliance run 2). A gymer: what Save stores and where, and to use made-up data only (a gymer has no chat, so the note names no model); a coach: their details stay in the session, their account is stored, the same chat and made-up data lines (T9.5). For a signed-in user it shows under "Add your details" too |
| Light or dark mode hint | `st.caption(config.THEME_HINT)` | Right after the privacy note (T7.3; its tests check the order) |
| Download summary (PDF) | `st.download_button(config.PDF_BUTTON_LABEL, icon=":material/download:", width="stretch", on_click="ignore")` with `data` as a function | After the theme hint, before the last answer card (owner's choice in T5.2, 2026-10-20: always in view, whatever tab is open). Off, with the help "Add your details or ask a question first.", until the session has a profile or a question. The PDF is built only on a click, from the session as it stands after the turn that just ran (its `st.empty()` slot is filled after the main area, like the card's); file name `nutrition-summary-YYYY-MM-DD.pdf`. Screenshot (fake model): `docs/ui/t5.2-download-button.jpg`; the PDF itself: `docs/ui/t5.2-summary-pdf.jpg` |
| Details, last answer (summary card) | `st.container(border=True)`: "Last answer", the question ("For: ..."), how many searches the model ran and how many queries they searched in all ("1 search of the research, 4 queries in all.", or "No search of the research."; T9.3) and each filter of the turn's searches once as badges (a grey "No filters" only when no search set one), a note when they were dropped (T3.2); the answer's tokens and cost and the session total as two captions with `:material/data_usage:` ("This answer: 3,700 tokens · $0.0074", "Session: 7,400 tokens · $0.0148", with "+ price unknown" when some turn could not be priced; T5.1). Before any turn has reached the model (e.g. the first one failed before it) the session line is shown alone, without the card | The full view stays in the Details tab. Owner's choice, 2026-10-20. Shown once a turn has reached the model (T9.3). Its `st.empty()` slot is filled once per run, after the main area, so it shows the turn that just ran: a slot filled twice in one run kept the first draw's extra badges in the browser (AppTest does not show this; found in T3.2's browser check) |
| About the answers | `st.divider`, then a full-width `st.button("About the answers", icon=":material/menu_book:")` (an expander until T3.9, when the 20 credits made it long for the narrow sidebar). The button is drawn in an `@st.fragment`, so a press while an answer streams does not stop it (the fragment runs once the turn ends); with the profile form open a press opens nothing (one dialog per run). A press opens an `st.dialog` (`width="large"`) drawn in that run, with no session state, since its content is static: three bullets (article count by tier and licence from the manifest, that the model decides whether to search and how a search is rephrased (T9.3), and that answers cite passages, the rewrite and answer models) and a bold "Sources and credits" heading listing every source with its first three authors, title, year, journal, licence and article link, then the change made and the no-endorsement note (the same text as `ATTRIBUTION.md`) | Credits the sources (copyright policy rule 6) without a long block in the sidebar; beyond the brief (owner's request, 2026-10-20; modal at the owner's request, 2026-10-22) |

| Language (T9.23) | `st.segmented_control` "Language" ("Sprache"), "English" / "Deutsch", after "About the answers" | The last element of the sidebar (owner's choice, 2026-10-31, as in the T9.15 mockups); see "Language" |

Before a profile exists, the sidebar shows a short invitation and the "Add your details" button (same dialog) instead of the tiles.

**The profile form for a signed-in gymer (T9.5):** the last caption says the details are saved to the account on Save; a gymer with no saved profile entry gets a checkbox above Save ("I understand that my details, the food and weights I log on Today and the workouts I log on Workouts are stored in this app's data file on this computer, and I enter made-up data only"; the food and weights named since T9.13, the workouts since T9.14, owner's choices, 2026-11-03), which the first Save needs (owner's choice, 2026-11-02) and which the Today page (T9.13) and the Workouts page (T9.14) wait for. The store's failure shows its one fixed message in the dialog, and the profile is not changed.

**The start page (T9.5, owner's choice of 2026-11-02):** when sign-in is set up (an `[auth]` section) or in demo mode, a new session sees only this page, with no sidebar at all (owner's choice, 2026-11-02): at the top right the other language as a link-style button (`:material/language:` "Deutsch" or "English"; the sidebar's language control is not drawn here); the app's name alone as a large title (3.4rem, weight 800) with a brick-to-amber gradient (`config.TITLE_GRADIENT`, teal-to-green until T11.26; the one colour rule of `assets/app.css`, below); "Sign in to continue", one paragraph on what signing in gives, then "Sign in with Google" alone, centred: a larger pill (label 1.3rem, weight 700) with the title's gradient sliding across it every 6 s and a soft orange glow (green until T11.26; `assets/app.css`, below; still when the system asks for less motion); there is no guest when sign-in is set up (owner's choices, 2026-11-02); and, as the last line, the disclaimer as one caption (the same text as the header's box, so AC-12 still holds; no badge, intro or warning box on this page). In demo mode the paragraph points to the demo picker, drawn on this page under it (its own widget, `demo_user_start`, with the demo users only and "Choose a demo user" until one is picked; the choice becomes the sidebar's `demo_user`), with no sign-in button; and with an `[auth]` section that is not ready, only the not-set-up note (no way in: it fails closed). The chat cannot be reached before signing in (its URL shows this page); a sign-out comes back here. With no `[auth]` and no demo mode the app opens as a guest, as before.

**The welcome page (T9.5):** at the first sign-in, the only page: "Set up your account", the role as `st.radio` (no default; "Coach · I follow clients' nutrition and training" or "Gymer · I log my own nutrition and training") with the caption that it is chosen once, a display name `st.text_input` (40 characters at most, its rules in the help), and a primary "Create account" button in the main area.

**Clients (T9.12, a coach's page; icon `:material/groups:`):** the intro, then one `st.dataframe` of the coach's relationships (Client, Status, Since, Ended, and one column per scope: "Shared" or "Not shared"), or a caption "No clients yet". "Invitations": a caption (one use, expires after 7 days, passed on by hand, no email); "Create an invitation" (primary, `:material/person_add:`) shows the new code once in an `st.success` with its expiry and an `st.code` box (copy button), until "I have noted the code"; then "Unused codes" as a table (Created, Expires, State: Open or Expired; never the code) with a picker and "Cancel this invitation".

**Coach and sharing (T9.12, a gymer's page; icon `:material/share:`):** with no coach, a line and an `st.form`: "Invitation code" (a text input, 24 characters at most, help text with an example), a caption that the coach sees what is shared, past days included, the three scopes as checkboxes ("**Nutrition** · Food log, daily targets and the weekly reviews your coach approves (drafted by an AI model)", Training, Body; all off; the caption also says the coach always sees the display name), and "Accept the invitation" (primary); a refused code shows one `st.error` per reason (not valid, the day's tries used up, a coach already). With a coach: "**Your coach:** name · since day", "What your coach sees" with the same three checkboxes in a form and "Save sharing", then "End the relationship" (a caption that the coach then reads none of the records but still sees the display name and the relationship's dates until one side deletes their account, a confirmation checkbox, then the button). A change shows an `st.success` on the next run. Last, a caption that the app does not check a coach's qualifications.

**My data (T9.5):** the account line, one bold line per kind of record with its count and a `st.dataframe` of the stored rows (in the user's units and language), "Delete one entry" (a picker and a button that is off until an entry is picked), "Export" ("Prepare the export", then "Download my data (JSON)"), and "Delete everything" (a confirmation checkbox, then the button, which deletes and signs out).

### Header

App name on the left and `st.badge("Not medical advice", icon=":material/info:", color="orange")` after it, in one `st.container(horizontal=True, horizontal_alignment="distribute")`: at desktop width the badge sits right of the title, and it wraps under it when the row is too narrow (seen in German in the browser pane, T9.23). From T7.1 to T9.23 the language control sat beside the badge, in a row under the title; it moved to the sidebar in T9.23 (owner's decision, 2026-10-30). Below it the intro as plain text and the full disclaimer in `st.warning`, starting with a bold "Not medical advice.", so it is large and easy to notice (owner's request, 2026-10-20; a badge's text size is fixed in Streamlit 1.66). Always visible (AC-12). Tab labels are bold; their size is fixed too. The title is "FitKompass" (T11.2; "Fitcoach AI Assistant" from T9.22), and the intro under it says the app is a coaching workspace with an AI agent.

### Language (T7.1, T7.2, extra)

T7.1 built the control and the German UI; T7.2 adds German answers and the German PDF; T9.23 moved the control to the sidebar (owner's decision, 2026-10-30).

- **Control (T9.23):** the last element of the sidebar, `st.segmented_control(t("language.label"), ["en", "de"], format_func=i18n.LANGUAGE_LABELS.get, key="language", required=True, width="stretch")` (`views/sidebar.language_control()`): a visible label, "Language" in English and "Sprache" in German (owner's choice), the options "English" and "Deutsch" in both UIs, no icon. The stored values stay `en` and `de`, so `i18n.SESSION_KEY`, the browser default and every caller are unchanged. `required=True` stops a click on the selected option from deselecting it (the value would become `None`). Checked in the browser (T9.23): a `radiogroup` named "Language", "Sprache" after switching. From T7.1 to T9.23 it sat in the header as "EN | DE" with a `:material/translate:` icon and a collapsed label.
- **Default:** English for every session (owner's choice, 2026-11-02, T9.5; from T7.1 to T9.5 it followed the browser's locale, `st.context.locale`, which the app no longer reads). It is written to `st.session_state["language"]` once, before the widget is drawn (no `default=` together with the key); after that the user's choice is kept for the session; nothing is stored. Checked in the browser in T7.1: `st.context.locale` is already set on a new session's first run (`en-US` in the browser pane, read by a temporary print that was removed).
- **What changes:** every UI string (from `src/i18n/`, English and German), the disclaimer, error messages, the empty-state suggestions, numbers (German marks in German: "2.500 kcal", "1,9 g/kg", "0,0012 $"; owner's choice in T7.1) and, with T7.2, the answer language. What stays English: source titles, journal names, licence names, USDA food names, the knowledge base itself, the tools' own messages, notes and method lines in the chat's tool results and the My targets tab (so what the UI shows matches what the model received; owner's choice in T7.1). The summary PDF was English until T7.2; since then it follows the language too (see "Session summary PDF"). The Food lookup tab is the exception for the tools' messages: it calls no model, so it shows its own messages in German (owner's choice in the review of PR #74). The fixed messages of past turns follow the language chosen now; the model's answers stay as written.
- **Food lookup in German:** the dropdown's placeholder and the caption under it are German; the caption says the food names are English (USDA names are English, T4.8). In the chat the food tool's description, and its `food` field (also used by the meal plan check), tell the model to pass English names and to translate a name written in another language (T7.2).
- **Messages from `src/`** (guard, LLM errors, missing index, profile validation) come back as keys or codes and the UI translates them. Tool notes stay English, so what the UI shows matches what the model received.
- **Answers in German (T7.2):** the language is passed to the answer step as a fixed value (`en`/`de`), never read from user text: the code joins `src/prompts/answer_language_de.md` (or `_en.md`) to the end of the owner's answer prompt, so a question asking for another language changes nothing, and an English question in the German UI gets a German answer. The search is in English: since T9.3 the model writes its search query in English (the owner's prompt), and query translation rewrites it in English too (T3.2), so both vector and keyword search match the English chunks; the query's own nearest chunk decides whether the sources cover it (T3.8, on the model's query since T9.3; `docs/SECURITY.md`). Before T9.3 the user's own question decided, and the owner's five German questions were all within the limit (`docs/TESTING.md`). A quote is the source's exact English words in quotation marks; a translation is never put in quotation marks; a paraphrase keeps the meaning (the owner's prompt, O1). The `[S#]` labels stay as they are ("[S1 und S2]" is read too); the German answer names the German UI („Angaben eingeben“, „Werkzeugergebnisse“) and may write the tools' numbers with German marks without changing them.
- **Safety:** the input guard and the domain guardrails got German patterns and German test strings in T7.4 (split from T7.1, owner's decision, 2026-10-21), merged before the German UI, so a German injection or a German high-risk request is caught like an English one even if T7.2 is cut. T7.1 shows their messages in German in the German UI.

### Light and dark mode (T7.3, extra)

- Both `[theme.light]` and `[theme.dark]` are defined (see "Theme"; T3.1 writes them, T7.3 adds the config test, the toolbar check and the hint), so Streamlit's own menu (⋮, top right) offers System, Light and Dark at its top. Streamlit 1.66 has no separate Settings entry (seen in the browser, T7.3). The choice is remembered by the browser.
- `[client] toolbarMode = "auto"` in `.streamlit/config.toml`: the switch stays for every visitor; the developer options (Rerun, Clear cache, Deploy) show only on localhost. "minimal" would hide the switch.
- Streamlit 1.66 cannot change the theme from the script, and a custom CSS toggle would need colours and script, which the stylesheet does not allow (T9.23; before it, it would have broken the "native first" principle), and would break on upgrades, so there is no separate header icon (owner's decision, 2026-10-20).
- A sidebar caption says where to switch: `config.THEME_HINT`, ":material/dark_mode: Light or dark mode: menu :material/more_vert: at the top right" (the icon is the menu's own ⋮). It sits under the privacy note with a profile, and under the "Add your details" button before one exists.
- Badges, source cards, the sidebar and the profile dialog are checked in both modes (T7.3, results in `docs/TESTING.md`); the charts and the tool result table are checked in T4.4. Chart colours come from the palette above, which reads on both backgrounds. `tests/test_theme.py` checks that body text and captions (drawn at 60% opacity) meet WCAG AA on both backgrounds in both modes; that is why the light text colour is #15100D (#14171B before T11.26). It also checks white text on the primary button and the primary colour as text on both backgrounds. The 60% caption opacity was measured on Streamlit 1.66: recheck it in the browser after a Streamlit upgrade (`CAPTION_OPACITY` in the test). Known limit (owner's choice): white text on the dark-mode primary button is 3.7:1 (`#D95F2B`, T11.26; 3.4:1 on the green before), as a darker orange would make the accent text on the dark background fall under AA instead.

### Session summary PDF (T5.2, extra)

- **Layout** (A4, DejaVu Sans, black on white whatever the app's theme): the title and the date; the disclaimer with a bold "Not medical advice."; "Your profile" as a two-column table in the chosen units; "Your daily targets" from the profile (the same tables as "Tool results", grams per kg or per lb of body weight by the unit system, then the message, the notes and the method); "Questions and answers", numbered, each with its answer, a "Sources" list (labels, title, year, tier, licence, URL, and under a source its correction notice, as on the app's card) and its tool results, or the label and fixed message of a turn with no answer (owner's choice: every turn, as in the chat); "Credits". Every page's footer: the app's name, "Not medical advice" and the page number.
- **Answers as plain text** (owner's choice, 2026-10-20): headings, emphasis and code marks are dropped, list items become bullets (indented by level), a table row becomes its cells joined by " · " (the separator row dropped), a link becomes its text and its URL; code and URLs are kept as written; the `[S#]` labels stay. Nothing in the PDF is a link.
- **Text and language (T7.2):** the PDF is written in the UI's language when the button is drawn. Its own headings are the `pdf.*` keys of `src/i18n/shared.py` (`export_pdf.TEXT` is their English version); tables, labels, the status of a turn without an answer, its fixed message, numbers and the date ("20.10.2026" in German) use the UI's texts. English in both: the tools' messages, notes and method lines (as in the app), source titles, licence names, USDA names, each credit line (word for word as in `ATTRIBUTION.md`; the German intro says so) and the font licence. Each answer stays in the language it was written in.
- **Credits** end with a "Font" section: DejaVu Sans 2.37 and its licence (the Bitstream Vera and Arev parts of `assets/fonts/LICENSE`) word for word, in small print (owner's choices in the review of PR #54).

### Tabs

`st.tabs([":material/chat: Ask", ":material/target: My targets", ":material/search: Food lookup", ":material/list: Details"])`. Tab bodies are cheap to render; LLM and embedding calls run only when a prompt is submitted, never because a tab is drawn.

#### Ask

- **New chat (T9.4, AC-31):** an `st.button` "New chat" ("Neuer Chat") with `:material/add_comment:` above the messages, switched off while the chat is empty, its help line saying the assistant forgets this conversation and the summary and session cost start again. A click deletes the session's conversation from memory, starts a new thread and clears the chat (the rate limit is kept). The model sees the earlier questions and answers of the current chat (the latest that fit `HISTORY_MAX_TOKENS`); the page shows the whole chat as before.
- Messages in `st.container(height=...)` so the input stays in view; `st.chat_input("Ask about nutrition or training principles")` (T9.11a) directly below it, inside the tab (inline, not pinned).
- User messages: `st.chat_message("user")`.
- Assistant messages: `st.chat_message("assistant", avatar=":material/nutrition:")`, containing in order:
  1. **Progress** while the turn runs: `st.status(":shimmer[Searching sources]", type="compact")` with `type="step"` children (check input, plan the answer, search the research, tools, answer; since T9.3 the search step shows only when the model searches). Collapses to a static label when done (core 5). Each step holds a one-line caption on what it does: in Streamlit 1.66 a step without content ends the timeline and hides the steps after it (found in T3.1). Past turns show the same collapsed status.
  2. **Answer** as Markdown with `[S#]` citations (no `unsafe_allow_html`), streamed in under the status box as the model writes it, revealed word by word at most `ANSWER_WORDS_PER_SECOND` (30) so it reads at a steady pace even when the model sends it in bursts, then replaced by the full result (owner's requests in T3.1).
  3. **Sources:** one `st.container(border=True)` per cited source: bold title, a caption with the first three authors and "et al." (owner's choice in T3.1, for the CC BY credit), `st.badge` for the evidence tier (green "ISSN position stand", violet "Peer-reviewed review"), caption with journal, year and licence, and a link "Open article" (AC-1).
  4. **Tool results:** one expander "Tool results (n)" with `:material/calculate:`, like "Sources (n)" (owner's choice in T4.4, 2026-10-20, instead of one expander per result labelled with its headline). Inside, each result under a bold heading (Daily energy needs, Daily targets, Food lookup, Meal plan check, or "Tool call not run") with its values in `st.dataframe` tables (AC-6); macro targets also as a horizontal stacked bar of the kcal from each macro (`st.vega_lite_chart` with a spec, so the value axis starts at 0; macro colours; `alt=` text naming every value; the values are also in the table above it), and a food lookup with "Source: USDA FoodData Central". Tables use `st.dataframe`, never `st.table`, which reads Markdown in its cells in Streamlit 1.66, so a USDA name stays plain text. Without a profile, an energy result says the details are needed (`st.info`) with an "Add your details" button that opens the profile dialog. Tool messages are the English text the model got. Screenshot (fake model, sample values): `docs/ui/t4.4-tool-results.jpg`. **Meal plan check (T4.5):** two `st.dataframe` tables, no chart (owner's choice): the foods (name asked for, USDA match or "Not found", amount, kcal, protein, carbohydrate, fat, fiber, other close USDA names; the name columns capped at "medium" width, full text on hover, so a long name does not push the values out of view) and the plan against the daily targets (plan total, daily target, the difference in words, "Below/Within/Above" the sources' range for kcal and protein; fiber with "No target"); then the result message, the notes (`:material/info:`) and the USDA source line. Screenshot (fake model, sample values): `docs/ui/t4.5-meal-plan-check.jpg`.
  5. **Usage (T5.1, AC-10):** one `st.caption` with `:material/data_usage:`, the turn's tokens and cost over all its calls ("3,700 tokens · $0.0074"; "<$0.0001" below a hundredth of a cent; "price unknown" when OpenRouter's prices could not be read). It has its own `st.empty()` slot under the answer, filled once the turn is priced, after the answer is shown. Also under an error that came after a model call (what it spent); none for a question the guard stopped. Screenshot (fake models, live prices): `docs/ui/t5.1-answer-and-card.jpg`.
- **Empty chat:** a one-line invitation and three suggested questions as `st.pills` in an `st.empty()` placeholder, sent through the same handler as typed input; hidden once the chat has a message.
- **Errors:** a short `st.error` inside the assistant message saying what happened and what to do; the history stays (AC-13).
- **Guard rejections:** `st.warning` with `:material/block:`; the status ends as an error, "Question not accepted".
- **Domain guardrails (T5.3, AC-12):** a refused or redirected question gets its fixed message in `st.info` with `:material/health_and_safety:` and no answer; the status ends complete, "Not something this assistant can advise on", since nothing went wrong.

#### My targets

Built in T4.7. Screenshots (fake model, sample profile): `docs/ui/t4.7-my-targets-light.jpg`, `docs/ui/t4.7-my-targets-dark.jpg`.

- Four `st.metric(border=True)` in one row: daily kcal, with the surplus or deficit as a short grey delta ("+276 kcal", `delta_color="off"`: a deficit for fat loss is the plan, not a warning; a longer delta was cut off in a quarter of the tab), and protein, carbohydrate and fat in grams. Under each, a caption: the goal and the distance from maintenance ("Build muscle: 276 kcal above maintenance"), or the macro's % of the kcal and its grams per body weight (g/kg, or g/lb in imperial). Visible captions rather than help text, so the values are always on screen.
- When protein was lowered to fit the target (very heavy body, low target), an `st.warning` right under the metrics with the note and the sources' protein range for this weight ("480-660 g a day (1.6 g/kg to 2.2 g/kg)").
- The horizontal stacked bar of the macro split, the same chart as in "Tool results" (`views/targets.macro_bar()`, the spec from `views/charts.macro_bar()`), with `alt=`.
- Captions: maintenance kcal with how it was calculated, the target's message, any other note (e.g. the calorie floor), and the sources as a list.
- Without a profile: an invitation and the "Add your details" button (the same dialog).

#### Food lookup

Built in T4.7, changed from a text box to a dropdown in T4.8 (owner's request, 2026-10-22: a visitor cannot know which foods the table holds). Screenshot (text box version): `docs/ui/t4.7-food-lookup.jpg`.

- `st.selectbox` for the food (key `food_query`), a searchable dropdown of every food in the table, sorted, with none chosen at the start (typing filters the list); only the table's foods can be chosen (owner's choice, T4.8). Next to it `st.number_input` for grams (`FOOD_MIN_GRAMS` to `FOOD_MAX_GRAMS`, 100 to start), side by side with `vertical_alignment="bottom"`, and a "Look up" button (the tab's primary button). A caption says to pick a food from the list or type a few letters to search it, and that the table holds single, unprocessed foods named in English.
- The lookup is `registry.run_chosen_food_lookup()`: the food with exactly the chosen name (no fuzzy matching; the two names longer than `FOOD_MAX_NAME_CHARS` work too) and the grams range check, with no model and no API call, so it does not go through the input guard or count in the rate limit. The last result is kept in the session, so it stays while other widgets rerun the page.
- "Look up" is disabled until a food is chosen. Result: "Matched USDA food, 80 g:", the USDA name with `st.text` (plain text), four metrics (energy, protein, carbohydrate, fat), fibre in a caption ("not reported" when USDA has no value), and "Source: USDA FoodData Central: <the food's data type> (CC0)" (Foundation Foods, SR Legacy or Survey (FNDDS), T11.20).
- No "not found" any more: the dropdown only offers foods of the table (the "Did you mean" table of T4.7 went with the text box). Invalid input (not expected, the widgets keep it in range) gives the fixed message in `st.warning`; a missing foods table gives the fixed error in `st.error` under the title and a disabled dropdown. The dropdown's options are USDA names shown as plain text by the select widget (checked in the browser with a name holding a link, an image, bold and HTML).

#### Details (for the last answer)

- **How this answer was found:** for the last turn that reached the model, "Your question" as a caption, then each search the model ran (T9.3): "**Search n** · Searched for" with a numbered list (the model's query, marked "the model's query", then the rewrites; both escaped, on one line each), "Filters" as blue `st.badge`s ("Protein", "From 2021", "ISSN position stands only") or a grey "No filters" badge, a caption when only the query was searched (the rewrite step gave nothing usable) or when the filters were dropped (nothing close enough passed them), and a caption with the passages found and their `[S#]` labels, or that the sources do not cover the query. A turn whose model searched nothing says so ("The model did not search the research for this answer..."). Before any question, an invitation (AC-3, T3.2). The "Tools and your details" badges of T3.5 were removed with T9.3: the model now decides on tools, and no profile block is sent.
- **Tokens and cost** (T5.1, AC-10, Medium 5): a subheader with `:material/data_usage:`, then an `st.dataframe` with one row per call of the last turn that reached the model (step, model, input tokens, cached input, output tokens, reasoning, cost: "Rewrite the question", "Embed the searches", "Answer, round 1"...), then "**This answer:**" and "**This session:**" lines and a caption: costs are priced on the input and output tokens with OpenRouter's prices, read once a day; reasoning is shown as reported, not priced again, and can be higher than the output count; what "price unknown" means. A table rather than metrics: up to six calls with five numbers each. Screenshot: `docs/ui/t5.1-details-usage.jpg`.

## Text

- App text is English, sentence case, no "please", no exclamation marks. After T7.1 every string also has a German version in `src/i18n/`; German text uses the formal "Sie".
- Errors say what happened and what to do next ("Your API key is missing. Add it to `.streamlit/secrets.toml`.").
- Empty states invite an action ("Add your details to get personal targets").

## Accessibility

- `alt=` on every chart and table.
- Colour is never the only signal: badges carry text, deltas carry a sign.
- Contrast checked in light and dark mode.

## Code layout (T8.1)

`app.py` composes the page (page config, session defaults, the sidebar block, the profile dialog, the three-column layout and the four tabs); each piece of the design lives in one module of `views/`. No behaviour or look changed in T8.1. Since T9.5 `app.py` works out the user, draws the account block and runs `st.navigation`; the chat page (profile dialog, columns, tabs, the sidebar slots) is `views/pages.py`.

| On screen | Module |
|---|---|
| Title, "Not medical advice" badge, disclaimer box | `views/header.py` |
| Sidebar "Your profile": goal control, tiles, Edit details, the privacy note; the language control (T9.23) | `views/sidebar.py` |
| The pages per role and the chat page (T9.5) | `views/navigation.py`, `views/pages.py` |
| Account block, demo picker, welcome page (T9.5) | `views/account.py` |
| My data page (T9.5) | `views/my_data.py` |
| Workouts page: the stored-data note with its My data link, a note and a My profile link until a profile is saved (Save off until then), the day, one set's fields, the draft's sets, Save, Remove the last set, Discard or Cancel editing; the week's line, table and workouts with Edit (off while a draft is unsaved) and Delete (T9.14) | `views/workouts.py` |
| The stylesheet (layout rules only, the app's title and the page menu's size, T9.5; loaded by `app.py`) | `assets/app.css` (T9.23) |
| "Your details" dialog, units switch, Save | `views/profile_form.py` |
| Ask tab: history, input, progress steps, the answer | `views/chat.py` |
| Source cards, "Sources (n)" | `views/sources.py` |
| "Tool results (n)": tables and the macro bar | `views/tool_results.py` |
| Tokens and cost under an answer, the Details tab's usage table | `views/usage_view.py` |
| My targets tab, sidebar daily target and donut card | `views/targets.py` |
| Food lookup tab | `views/food.py` |
| Details tab, sidebar "Last answer" card | `views/details.py` |
| "About the answers" button and dialog | `views/about.py` |
| "Download summary (PDF)" button | `views/export.py` |

The Vega-Lite specs of the bar and the donut (`views/charts.py`) and the table rows and cells (`views/tables.py`) take the language as a parameter and import no streamlit; `views/targets.py` draws the charts. `views/text.py` holds `t()` and the number formatters for the session's language, `views/resources.py` the cached index, keyword index, model clients and manifest.

## Built in which ticket

| Piece | Ticket |
|---|---|
| Theme file, page config, header, tabs skeleton | T3.1 (core); T4.1 already sets `metricValueFontSize`, which the sidebar tiles need |
| Sidebar goal control, profile tiles, Edit details dialog, units | T4.1 (core) |
| Sidebar daily target, My targets summary card with the macro donut | T4.7 (core; split from T4.4), done |
| Sidebar Details summary card | T3.2 (rewrites and filters), T5.1 (usage) |
| Sidebar "About the answers" block | T3.1 (beyond the brief, owner's request); folded into an expander once the summary cards arrive, so the sidebar does not grow too long (owner's choice, 2026-10-20); a button that opens a dialog since T3.9 (owner's request, 2026-10-22) |
| Chat messages, progress steps, source cards | T3.1 (core) |
| Details tab: rewrites and filters | T3.2 (core) |
| Tool results expander in the chat, with tables and the macro bar | T4.4 (core) |
| Meal plan check in the Tool results expander | T4.5 (extra tool) |
| My targets tab | T4.7 (core; split from T4.4), done |
| Food lookup tab | T4.7 (core; split from T4.4), done |
| Details tab: usage | T5.1 (extra) |
| Sidebar "Download summary (PDF)" button and the PDF's layout | T5.2 (extra) |
| Light and dark mode hint, both themes checked | T7.3 (extra) |
| German guard and guardrail patterns | T7.4 (extra) |
| Language control, German UI text | T7.1 (extra) |
| German answers, English rewrites for retrieval | T7.2 (extra) |
| Code split into `views/`, same look (Sprint 2 review, point 2) | T8.1 |
| "New chat" button and the chat's memory | T9.4 |
| Empty-state suggestions, colour tuning, final polish | UI polish ticket (extra, beyond the brief, owner's request) |
| The new name, "Fitcoach AI Assistant" | T9.22 (beyond the brief, owner's request) |
| The Capstone name, "FitKompass" | T11.2 (Capstone E1c in part) |
| Brand sidebar, language control in the sidebar, the custom CSS layer | T9.23 (beyond the brief in part, owner's request) |
| Pages per role, the account block, the welcome page, the privacy notes, My data, demo mode | T9.5 |
| The dashboards: Clients (this week per client, cards on phones, former clients), Client week, My week, and their charts | T9.15 |

## Open questions

- Height of the message container: `CHAT_HEIGHT_PX` = 750 (owner's requests, 2026-10-20: 650, then 750 to fill a tall window), which keeps the input in view in a 1200 px window (checked: the input ends at 1030 px); on a shorter window the page scrolls to the input. Streamlit has no height relative to the window, and it advises at most 500 px for phones: revisit in the UI polish ticket.
- Whether `baseFontSize = 17` and the wide layout read well on a phone: check during the UI polish ticket. At 17 px the sidebar goal control wraps "Maintain" onto a second line (checked 2026-10-20).
