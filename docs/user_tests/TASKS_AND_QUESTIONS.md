[Testing](../TESTING.md) · [Tester sheet](TESTER_SHEET.md) · [Session protocol](SESSION_PROTOCOL.md)

# FitKompass user test: tasks, questions and notes

**Status: draft by Claude from T11.12b's ticket, for the owner to change and approve (O22); the owner dry-runs it once and fixes any page or button name that differs.** Page names are the English UI's. Everything the tester sees is demo data; nothing real is typed.

## Gymer tasks (Demo gymer Sam)

| # | Task | Done when |
|---|---|---|
| G1 | Open **Today** and say what the page shows for the day. | The tester can name the calories and one target. |
| G2 | On **Messages**, write a short message to the coach (made-up, for example "Had two eggs and toast for breakfast"). | The message shows in the thread. |
| G3 | On **Today**, give the consent for AI drafts, press "Draft entries from my messages", and decide every card (approve, change or reject), then save. | Entries are saved, or every card rejected. |
| G4 | On **Today**, give the consent for photos and voice notes (c) if asked, then "Draft entries" from a **prepared photo** of a meal (upload only). Check "What the AI saw in your photo", decide the cards, save. | As G3. |
| G5 | Same with a **prepared voice note**, played into the microphone ("Record a voice note"). | As G3. |
| G6 | On **Meal plan**, give the consent for dish suggestions (d), then ask for dish suggestions for one meal and pick one. | A dish is picked. |
| G7 | On **Recipes**, log one of the coach's recipes and give it stars. | The rating is saved. |
| G8 | Ask your coach to add a food the table lacks (a made-up food name given on the sheet). | The request appears under "Your food requests". |

## Coach tasks (Demo coach Alex)

| # | Task | Done when |
|---|---|---|
| C1 | Open **Clients** and **Client week** for Demo gymer Sam; say what Sam logged. | The tester names one thing from the week. |
| C2 | (Dry run: the seeded thread's newest message may be the coach's; if so the owner first sends a new message as Sam, as in C3.) On **Messages**, open Sam's thread and press "Draft a reply". **Rate the draft 1 to 5** ("could I send it?"), edit it if wanted, approve and send. | A reply is sent, or the tester explains why not. |
| C3 | Repeat C2 for a second reply draft (before it the owner switches to Demo gymer Sam in the picker, sends a new made-up message on Messages, and switches back). | As C2. |
| C4 | Ask the coach **Chat** a question about Sam ("What did Sam say this week?"). | An answer shows and the tester says if it is right. |
| C5 | Draft the **weekly review** for Sam, read the draft, and approve, edit or reject it. | A decision is made. |
| C6 | On **Recipe library**, read a recipe's average rating and turn on "Show clients' comments". | The tester says what the clients think. |
| C7 | Answer a client's food request (it is on Client week) with a recipe or a reason. | An answer is sent. |

Reply drafts (T11.6b) are measured here, not by code: for **every** reply draft a tester gets, note the rating (1 to 5), and how much they changed it before sending: **none**, **a little** (a word or a sentence), **a lot** (rewrote it), or **did not send**.

## Questions (after each role)

1. Which task was hardest, and what made it hard? Which was easiest?
2. Where did you not know what to do next, or what a button or word meant?
3. Did you trust the AI's drafts (cards, replies, review) enough to approve them? What would make you trust them more or less?
4. Was anything missing, or anything you did not need?
5. Gymer only: did you understand what data goes to the AI before you gave the consent?
6. Coach only: would you use the reply draft with a real client? Why or why not?
7. Anything else?

## Notes the owner takes (by hand, no name, no identifying detail)

Per tester label (T1, T2, T3) and role: task number, done (yes, with help, no), minutes, stuck points, answers paraphrased, reply draft ratings and edit amounts, anything the app did that surprised the tester. The raw notes stay outside the repo.

## Summary kept in `docs/TESTING.md` (no names)

Per task: how many of three testers finished it alone. Reply drafts: the count of each rating, and of each edit amount. Findings in short sentences, each with what changed in the app after it (or "kept, because ...").
