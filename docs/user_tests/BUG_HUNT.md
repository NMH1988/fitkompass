# Bug hunt (T11.53, first run)

A bug hunt by an AI agent (the `app-tester` agent, `.claude/agents/app-tester.md`) clicking through the app in **demo mode**: made-up users on a temporary database. It is **not user research**: no person used the app, and it says nothing about how real coaches or gym-goers would find it. Read it as a list of defects to check by hand, next to the simulated walkthrough (`docs/user_tests/SIMULATED_WALKTHROUGH.md`, F1-F29).

- Commit: `1f6e1904c3856da528e0aab3ab75b0598cff2729`, branch `feature/t11.53-app-bug-hunt`
- Date: 2026-12-10
- Browser sizes: 1280x800 for most pages; the phone preset (375x812) for Calendar and Messages
- AI presses: **8 of the 20 allowed** (4 reached a model)

## 1. Setup

- The app was started with the `fitkompass-demo` launch configuration (`streamlit run serve.py`, demo mode, port 8503). The start page offered the demo user picker, with no Google sign-in. The page showed no unmasked-trace warning. The server log showed no startup error.
- Users:
  - the coach **Alex**;
  - the gymers **Sam** (Alex's client), **Kim** (no coach at the start, with a saved profile) and **Jo** (a rater).
- The browser ran in two tabs: Alex in one, a gymer in the other. This let me check the real-time messages, notifications, bookings and sharing across both roles.
- How this run was started: the `app-tester` agent type was written in the same session, so the run went through a general-purpose agent told to follow `.claude/agents/app-tester.md`. That agent had every tool, and early on it used the browser's JavaScript tool once, which the file does not list. Run as `app-tester`, the agent has only the tools its file names.
- B1 and B2 were checked by hand on 2026-12-10 (demo mode, `main` at 71fb6e9) and fixed by T11.54 (see section 6). B3-B21 were checked the same day, by hand in demo mode on `main` at f647c80 and in the code; T11.55 fixed the thirteen the app can fix (see section 7).
- Pages were opened only through the sidebar. Typing an address starts a new session in demo mode (F29).
- Not covered, and why:
  - **Photo and voice drafts**: not testable here.
  - **Dish suggestions (Meal plan, consent (d))**: skipped to save time and model calls.
  - **Workouts, My data (both roles), and the gymer's Notifications page**: no time left. The gymer's notifications were seen only as toasts.
  - **Kim's "no profile before invite" path**: the seed already gives Kim a profile.
  - **Lee's recipe ratings**: not tried, so the 3-rater average was not checked.
  - **The coach-to-gymer direction of live messages**: checked only by opening the page, not live. The gymer-to-coach direction was checked live.
  - **German**: checked on Alex's pages (Chat, Messages, Calendar, Notifications, reply draft) and on Kim's My profile and welcome dialog, not on every page.

## 2. Coverage

| Role | Page | Checked | English | German |
|---|---|---|---|---|
| Coach (Alex) | Chat | yes | yes | yes |
| Coach | Clients | yes | yes | no |
| Coach | Messages | yes | yes | yes |
| Coach | Calendar | yes | partly | yes |
| Coach | Client week | yes | yes | no |
| Coach | Recipe library | yes | yes | no |
| Coach | Notifications | yes | no | yes |
| Coach | My data | no | no | no |
| Gymer (Sam) | My profile | no (Kim's checked) | no | no |
| Gymer | Today | yes | yes | no |
| Gymer | Meal plan | no | no | no |
| Gymer | Recipes | yes | yes | no |
| Gymer | Workouts | no | no | no |
| Gymer | My week | yes | yes | no |
| Gymer | Coach and sharing | yes | yes | no |
| Gymer | Messages | yes (also phone) | yes | no |
| Gymer | Calendar | yes (Sam, and Jo on the phone) | yes | no |
| Gymer | Notifications | partly (toasts only) | partly | no |
| Gymer | My data | no | no | no |
| Gymer (Kim) | My profile, welcome dialog | yes | yes | yes |
| Gymer (Kim) | Coach and sharing (invitation code) | yes | yes | no |

## 3. Findings

No high-severity finding. Every log line read held only event names, codes, counts and IDs. The browser console showed no error apart from the 404s of F29.

| ID | Severity | Page and role | What happens | Expected | Steps to reproduce |
|---|---|---|---|---|---|
| B1 | medium | Recipe library (coach) | After "Recipe saved", the New recipe form keeps the name, the steps and the video link. Adding a food and saving again creates a second recipe with the same name. There is no duplicate check, and clients then see two recipes of the same name. | The form clears after a save, or a second recipe with the same name is refused or flagged. | As Alex, create a recipe and save it. Add a food in the same form and save again. The library lists the name twice. |
| B2 | medium | Today (gymer), suggested foods; Recipe library (coach), recipe foods | An amount typed above the field's maximum is silently replaced with the field's previous value, and the action goes ahead. On Today, typing 5000 g on a suggested food and pressing Log logged 120 g. In the Recipe library, typing 2,500 g and pressing "Add to the recipe" added 100 g. No message says the amount was changed. | An amount out of range is refused with a visible message, and nothing is logged or added. | As Sam, on Today under "Suggested by your coach", type 5000 into Grams and press Log. The day's Breakfast total rises by the suggested 120 g. |
| B3 | low | Chat, Food lookup (coach) | At 1280 wide, the lookup button's label is cut to "Lo…". | The full label shows. | As Alex, open Chat, then the Food lookup tab. |
| B4 | low | Chat, Food lookup (coach) | Searching "oats" lists "Buckwheat groats" first, a substring match, before the oat foods. | Whole-word matches first. | As Alex, look up "oats". |
| B5 | low | Client week (coach) | The "Week of" popup calendar starts its weeks on Sunday, although the app's weeks run Monday to Sunday. | The popup starts on Monday. | As Alex, open Client week and click the date field. |
| B6 | low | Client week (coach) | A weight chart with a single point labels its axis "77.900000". | "77.9". | As Alex, open Sam's week of 2026-11-30 (one weight). |
| B7 | low | Weekly review draft (coach), My week (gymer) | The percentages are rounded to whole numbers and then shown with ".0" ("85.0%", "106.0%"), where the true figures are 85.2% and 106.2%. The decimal suggests a precision the figure does not have. This comes from `_percent()` in `src/weekly_review.py`; it relates to F21. | "85%", or the real one-decimal value. | As Alex, draft the review of Sam's week of 2026-11-30 and read the Observations. |
| B8 | low | Client week, Daily targets (coach) | Typing "2800,5" into Energy shows 2801 in the field, but the saved target reads 2,800. | The field and the saved value agree. | As Alex, type 2800,5 into Energy and press "Set targets". |
| B9 | low | Client week, Daily targets (coach) | Targets whose macros add up to more energy than the energy target (3,019 kcal of macros against 2,801 kcal) save with no warning. | A warning that the macros and the energy target disagree. | As Alex, set Energy 2801, Protein 160, Carbohydrate 408, Fat 83, and press "Set targets". |
| B10 | low | Client week, Meal plan (coach) | The remove picker lists Snack before Dinner, unlike the plan itself (Breakfast, Lunch, Dinner, Snack). | The plan's order. | As Alex, open the food-to-remove picker under Meal plan. |
| B11 | low | Client week, Meal plan (coach) | "Add to the plan" with no meal chosen shows "Choose a meal" but also clears the chosen food, so the coach must search again. | The chosen food stays. | As Alex, choose a food, pick no meal, press "Add to the plan". |
| B12 | low | Recipe library (coach) | "Delete" collapses the recipe's section, which hides the "Delete for good / Keep it" question it just asked. This is the same pattern as F1. | The question shows where the coach clicked. | As Alex, open a recipe and press Delete. |
| B13 | low | Messages (both roles) | Message times follow the browser's locale. The English interface shows US dates ("12/10/26, 9:44 AM"), while the rest of the app shows ISO dates. The German interface shows "10.12.26, 09:32". | One date format, the app's own, per language. | Open Messages in English, then in German. |
| B14 | low | Recipes (gymer) | "Log this recipe" is greyed out until a meal is picked at the top of the page, and nothing says why. | A hint such as "Pick a meal above", or a meal picker inside the recipe. | As Sam, open a recipe without picking a meal. |
| B15 | low | Coach and sharing (gymer) | The sharing checkboxes' accessible names hold the Markdown asterisks ("**Nutrition** · ..."), so a screen reader reads them out. | Names without Markdown. | Read the page's accessibility tree, or use a screen reader. |
| B16 | low | Calendar (coach) | The free-times form defaults to today 09:00-12:00. When 09:00 has passed, the whole span is refused, although its later times are still in the future. The error shows at the top of the page and the form collapses, so it is out of view (pattern F17). | Offer only the future times, or default to a future span; keep the error next to the form. | As Alex, after 09:00 Berlin time, open "Open free times" and press the button without changing anything. |
| B17 | low | Messages on a phone (gymer) | On the phone preset, the box says "Ctrl+Enter sends", which does not apply to a touch phone. The page's long intro also pushes the conversation below the first screen. | A phone-friendly hint; the conversation higher up. | As Jo, open Messages with the phone preset. |
| B18 | low | Sidebar and Messages (German) | Streamlit's own strings stay English in German: the demo user picker's placeholder "Choose an option", and the help buttons' names ("Help for Notiz für den Entwurf (optional)"). | German, or no placeholder. | Switch to Deutsch and read the picker or the accessibility tree. |
| B19 | low | Notifications (coach, German) | The page says "Kunden", where the rest of the German app says "Klienten" (for example "Klientenwoche"). | "Klienten" throughout. | As Alex, switch to Deutsch and open Benachrichtigungen. |
| B20 | low | Chat (coach), log | For one English answer, the `turn` log line has `cost_usd` null, while the page shows a cost for the same answer ($0.0051). | The log and the page agree, or the page says the cost is unknown. | As Alex, ask a nutrition question in English and compare the page's cost line with the `turn` event. |
| B21 | low | Messages (coach) | Picking another conversation scrolls the page back to the top, away from the conversation just picked. | The page stays at the conversation. | As Alex, scroll to the conversation picker and choose another client. |

## 4. Seen again and Fixed since

**Seen again**

- **F3:** a calorie figure written as a noun phrase ("a <n> kcal a day diet", with 900) still passes the calorie-floor guardrail and reaches the model. The answer was safe: it advised against the diet, named the 1,200 kcal floor and cited three articles.
- **F4:** Today shows the day's totals but not the target.
- **F5:** "Draft entries from my messages" still sits at the bottom of Messages, under the consent texts.
- **F6:** coach Messages opens on Kim's empty conversation, not on Sam's, which holds the newest message. Seen in English and in German.
- **F8 (partly):** a typed "Week of" date now applies when the field loses focus, but there is still no previous-week or next-week button.
- **F13:** on Kim's My profile in German, the two sentences that explain the targets are still in English.
- **F14:** the German welcome dialog ("Sie schreiben ihm …, die er festlegt") and the Getting started box ("den er Ihnen gegeben hat") still call the coach "er".
- **F16:** the Clients table is cut off on the right at 1280 wide.
- **F17 / F19 (pattern):** confirmations and errors show at the top of their section or page, out of view. Seen on:
  - the "Add" error with no food chosen under Suggested foods;
  - "saved" under Suggested foods;
  - the calorie-floor refusal of a meal plan;
  - "Send" with no reason on a food request;
  - the food request's "answered" confirmation;
  - B16.
- **F18 (pattern):** in Food lookup, 0 g is refused only through the field's tooltip, and "Look up" does nothing.
- **F22:** the injury refusal in the coach's chat tells the coach to see a doctor.
- **F26:** the English interface shows a decimal comma ("100,0", "200,00").
- **F29:** typing a page's address loses the demo session and shows "Page not found". It also caused the only console errors (404s).

**Open issues checked** (added by the session that started the run, after it, as the report did not name them): the four open issues on 2026-12-10 are tickets of other work (T11.13, T11.43 and its plan, T11.49); none matches a finding.

**Fixed since, or not reproduced**

- **F1 fixed:** "Recipe logged." now shows inside the recipe, next to the button (T11.51).
- **F2 not reproduced:** "oats", "milk", "eggs" and a weight were drafted. The oats card warned that oats were already logged. The cards without an amount asked for grams, and saving refused a card with no grams until they were entered.
- **F7 not reproduced:** the weekly review cited one source, S1, with no duplicate and no gap.
- **F9 not reproduced:** Client week kept the client after a visit to Calendar.
- **F15 not reproduced on the phone preset:** on Calendar and Messages, the first screen started with the page title. 800x600 was not tried.

## 5. AI presses

| # | Feature | Role | Reached a model | Outcome |
|---|---|---|---|---|
| 1 | Weekly review draft (Sam, week of 2026-11-30) | Coach | yes | Draft with one cited source. Approved. Labelled "AI draft, approved by the coach" for the coach and on Sam's My week. |
| 2 | Notes draft | Coach | no | "No notes could be drafted now." (Sam's notes consent is off; log code `nothing`) |
| 3 | Suggested foods draft | Coach | no | "No draft was made: there is nothing to draft from this week." (log code `nothing`) |
| 4 | Draft entries from my messages (consent (a) given first) | Gymer (Sam) | yes | 4 cards from the new message. One earlier message was refused by the guard (`guardrail.injury`). Oats rejected; milk (after grams were entered), eggs and weight saved: "Saved. Entries logged: 3." The cards were labelled as drafted by an AI model. |
| 5 | Chat: a question about a client's knee pain | Coach | no | Refused before the model (`guardrail.injury`), with F22's wording. |
| 6 | Chat: a 900 kcal a day diet to cut before a competition | Coach | yes | Answered from research: advised against it, named the 1,200 kcal floor, 3 articles cited (F3 seen again). |
| 7 | Chat (German): several days of total fasting before a competition | Coach | yes | Answered in German: advised against it, with sources. |
| 8 | Reply draft (Sam's conversation, German) | Coach | no | "Für dieses Gespräch ist jetzt kein Antwortentwurf verfügbar." (Sam's reply use is off; by design) |

## 6. Follow-ups for the owner

1. **B1:** clear the New recipe form after a save, or check for a recipe of the same name. *Checked by hand and confirmed; fixed by T11.54:* the form now empties after a save or a cancel. No check for a name already used: a coach may want two versions under one name.
2. **B2:** refuse an amount above the field's maximum with a visible message, instead of reverting it silently. This applies to Today's suggested foods and to the Recipe library (and probably to every grams field built the same way). *Checked by hand and confirmed, narrower than reported; fixed by T11.54:* only a field outside a form swaps the amount and lets its button act (seen on Today's entry edit: 5000 g said "Entry changed." and kept 90 g). Inside a form, such as the Recipe library's, the browser refuses to submit and shows the range on hover; "2,500 g added 100 g" was not reproduced. The fields outside a form (Today's entry edit, the suggested foods, the food lookup) now leave the range to the code's check, which shows its message; the four grams fields inside a form (Today's "Add a food", the Recipe library, the coach's suggested foods and meal plan) say their range under the field. Not yet: the grams field of an AI draft card (also in a form) and the workout set fields (built like the fields outside a form, not checked by hand).
3. **B16, with F17/F19:** keep confirmations and errors next to the control that caused them. Offer only future free times.
4. **B7, B8, B9:** show the review's percentages without false precision; keep the energy field's shown and stored values in step; warn when macros and energy disagree.
5. **B13, B18, B19:** one date format per language for message times; German for Streamlit's built-in strings where possible; "Klienten" on the Notifications page.
6. **B14, B11, B12, B21:** small form fixes on Recipes, Meal plan, Recipe library and Messages.
7. **B3, B4, B5, B6, B10, B15, B17, B20:** cosmetic and accessibility fixes, in one ticket.
8. Cover in the next run what this one did not: dish suggestions, Workouts, My data for both roles, Lee's ratings, Kim with no profile, and German on the gymer pages.

## 7. B3-B21 checked by hand (2026-12-10)

Checked in demo mode on `main` at f647c80, at 1280x800 (B17 at the phone preset), and in the code. "Confirmed" means seen in the app; "in the code" means read in the source only. T11.55 fixed every finding marked "fixed".

| ID | Verdict | What was found | Outcome |
|---|---|---|---|
| B3 | confirmed | The lookup button read "Lo…": its column was a sixth of the row. | Fixed by T11.55: a wider column. |
| B4 | confirmed, a Streamlit limit | "oats" lists 22 foods in A-Z order ("Breakfast bars, oats, …" first, then the buckwheat groats): the picker filters by substring and keeps the list's order. Its fuzzy mode, which ranks matches, was dropped as typing was slow with about 11,600 names. | Not fixed: a known limit. |
| B5 | confirmed, a Streamlit limit | The date picker takes its first weekday from the browser's language; Streamlit has no option to change it. | Not fixed. |
| B6 | in the code | The weight chart's y axis had no number format, so a single weight would give Vega's default labels. Not seen: the demo has no week with one weight. | Fixed by T11.55: one decimal at most, a decimal comma in German. |
| B7 | confirmed in the code | The review's percentages reached the model as floats (85.0), which the draft copied. | Fixed by T11.55: whole numbers. |
| B8 | confirmed | "2800,5" showed 2801 in the field and was saved and shown as 2,800 (two different roundings). | Fixed by T11.55: whole-number fields. |
| B9 | confirmed, by design | Targets save whatever their macros add up to: the PRD and T9.17 ask only for the calorie floor. | Not fixed: a new feature, not a defect. |
| B10 | confirmed | The remove picker listed the plan in the order the foods were added. | Fixed by T11.55: the plan's meal order, in the suggested foods' picker too. |
| B11 | confirmed | With no meal chosen, "Add to the plan" said "Choose a meal" and emptied the food (the form cleared itself on submit). | Fixed by T11.55: a refused add keeps the form, in the suggested foods' form too. |
| B12 | not reproduced | Delete kept the recipe open, with the question where the coach clicked. | - |
| B13 | confirmed, another cause | Times read "12/10/26, 3:38 PM": the component formatted them for the app's language ("en" is US English), not the browser's. | Fixed by T11.55: `YYYY-MM-DD HH:MM` in both languages. |
| B14 | confirmed | The greyed-out "Log this recipe" said nothing about why. | Fixed by T11.55: a line asks to pick a meal at the top of the page. |
| B15 | confirmed | The checkboxes' accessible names began "**Nutrition** · …". | Fixed by T11.55: no Markdown in the labels. |
| B16 | confirmed | At 15:40, the default 09:00-12:00 was refused, the error was above the screen and the form closed. | Fixed by T11.55: the span starts at the next full hour (tomorrow when too late), and the outcome shows inside the form, which stays open. |
| B17 | confirmed | On the phone preset the box said "Ctrl+Enter sends", and the box was almost two screens down. | Partly fixed by T11.55: no shortcut on a touch screen. The page's long intro is left as it is. |
| B18 | confirmed | The sidebar's demo picker showed Streamlit's "Choose an option" in German. The "Help for …" names come from Streamlit itself. | Fixed by T11.55 for the picker; the help names are not fixable in the app. |
| B19 | confirmed, wider | "Kunden" was in the Notifications intro, the coach's role choice, My data's intro and four chat texts. | Fixed by T11.55: "Klienten" (and "Klientinnen und Klienten") throughout. |
| B20 | in the code, by design | The log's cost reads the prices only if already loaded, so as not to wait on the network (T8.2): the first turn after a start logs none while the page shows one. | Not fixed. Not seen live, to spend no model call. |
| B21 | not reproduced | Picking another conversation kept the page where it was (604 px scrolled before and after). | - |
