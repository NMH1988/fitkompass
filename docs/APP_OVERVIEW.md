# FitKompass: what the app is, what it offers and how it works

A plain-language overview for readers who are new to the project. The authoritative sources are [`PRD.md`](PRD.md) (what we build), [`ARCHITECTURE.md`](ARCHITECTURE.md) (how it is built) and [`SECURITY.md`](SECURITY.md) (privacy and controls); where this file and they differ, they win. Status: in development for the Turing College Capstone (deadline 2026-12-16). The app runs locally with synthetic data only.

## What FitKompass is

FitKompass is a **coaching workspace for a gym coach and the adults they train** (called *gymers*). Coach and gymer message each other inside the app in real time, and an **AI agent works on that conversation and on the gymer's data**: it turns messages into draft log entries, drafts replies and weekly reviews for the coach, and suggests dishes that fit the coach's meal plan.

**The one rule behind everything: the AI drafts, a person decides.** Nothing the agent makes for the record is logged, sent or shown to the other side until the person it belongs to approves it (the gymer for log entries, the coach for replies, reviews, suggested foods and notes). Most drafts live only in the session's memory until then; a weekly review draft is the exception: it waits in the store, visible to the coach only, until the coach approves, edits or rejects it. A dish the model proposes is only a proposal until the gymer logs it. The one place without an approval step is the coach's research chat: it answers on the screen, with citations, and stores nothing except working preferences the coach approves. AI-written text is labelled as AI-generated, in English and German.

### The problem it addresses

A coach follows each client's nutrition and training. The conversation usually happens in messengers, so "had oats and two eggs" or "82.4 this morning" has to be logged again by hand, logs stay incomplete, and the coach retypes, summarises and answers the same things every week. FitKompass keeps the conversation, the logs and the coach's guidance in one place and lets an agent do the repetitive steps, with a person in the loop.

### What it is not

- Not medical advice: no diagnosis, no medication, no performance-enhancing drug advice, no advice for minors, pregnancy or disordered eating. Pain, injury and rehabilitation questions are redirected to a professional.
- No workout programs and no exercise technique coaching.
- It does not check a coach's qualifications or recipe allergens.
- Not a public service: it runs locally, and only synthetic data should be used (the store seals its free-text columns with a key, but its numbers and dates are readable unless the disk is encrypted).

## Roles

| Role | Who | Notes |
|---|---|---|
| **Coach** | A nutrition coach or personal trainer | One role per account, chosen at first sign-in. Qualifications are not verified. |
| **Gymer** | The client: a healthy adult (18+) doing recreational strength training | Has **no free AI chat**; meets the agent only in fixed flows that end in a card they approve. |
| **Guest** | No account | Only in a copy with no Google sign-in set up; a chat with nothing about the guest stored (only the app's AI spend per day, with no user). |
| **Demo users** | Synthetic coach and gymers | `DEMO_MODE`, for reviewers and user testers. Seeds made-up messages, a meal plan and recipes. |

A gymer has one coach at a time. Sign-in is Google (`st.login`); the Google name, email and picture are never stored. The UI is in English and German, with light and dark mode.

## Getting started

A new coach or gymer finds their first steps in the app itself, without the user guide (T11.46):

- **Welcome dialog:** on a user's first page of a session, a short dialog says what the app does for their role, that an AI draft is only a suggestion a person decides on (and nothing is medical advice), and points to the checklist. *Start* goes to the role's first page; *Skip* or closing it ends it for the session.
- **Getting started checklist:** a box on each role's first page (the coach's chat, the gymer's My profile) lists that role's steps, each marked done or not and each linking to the page where it is done, with an "n of m done" count:
  - gymer: save your details, log a food, connect with your coach by the code they gave you;
  - coach: create an invitation code, your first client joins, add your first recipe.

  The marks are worked out on every page load from the user's own data (a food counts if its diary day is today or one of the 13 days before). Nothing is stored for the checklist; it disappears once every step is done, and *Hide* hides it for the session. No step asks for an AI consent or a sharing scope: as before, the gymer switches the scopes on the Coach and sharing page and gives each AI consent next to the feature it is for (Messages, Today, Meal plan).
- **Empty states that lead on:** where a page cannot show anything until a step is done elsewhere (no saved profile, no coach, no conversation, no active client), its message now links to the page where that step is done. A page whose next step is a form on the page itself (the Recipe library with no recipe, Workouts with no workout this week) keeps its message as it was.

Guests, and the start and welcome pages, show neither the dialog nor the checklist.

## Features for the gymer

**Own data**
- **Food and weight diary:** log foods from the USDA table in grams (with a nutrient snapshot) and dated weights.
- **Workout log:** sessions with sets of reps, kg and an optional RPE, from a fixed exercise list.
- **Profile and targets:** weight, height, age, sex, activity and goal; energy and macro targets worked out in code (kg/cm internally, lb and ft/in as a display option).
- **My week:** the gymer's own week and the weekly reviews the coach approved (read-only). A day with no entries shows as "not logged", never "ate nothing".
- **My data:** export everything as JSON, delete one entry or all data.

**Sharing and control**
- Accept the coach's single-use **invitation code**, then switch each scope on or off: **nutrition, training, body**. Revoke a scope or end the relationship at any time.
- A coach relationship starts only after the gymer has saved a profile (this carries the 18+ check).

**Messaging with the coach**
- **Real-time messages** with the coach, delivered without a reload. After the relationship ends both sides can still read the thread but not send.
- A reply the coach sent from an approved AI draft carries the label "AI draft approved by the coach".

**Agent-assisted flows (each needs the gymer's own consent and ends in a card they approve)**
- **Draft log entries from their messages:** on the gymer's button, the agent reads the gymer's own new messages and proposes cards (a food matched to USDA data with grams, "two eggs" converted to grams by portion weights, a weight, a workout's sets). The gymer approves, edits or rejects each card.
- **Photo or voice note to a draft entry:** a meal photo (JPEG/PNG, at most 5 MB) or a recorded voice note (at most 60 s); processed in memory, metadata removed, never stored. The whole cleaned file goes to the model provider (OpenRouter and OpenAI), so people, documents or labels in a photo, or other voices in a recording, would go with it: the page asks the gymer to keep them out.
- **Dish suggestions for a meal of the coach's plan:** up to 3 dishes, first the coach's recipes scaled to the plan's grams, then well-known dishes the model names; every proposal is checked in code before it is shown, and nothing is logged until the gymer logs it. Limited per day. Only the meal slot, the plan's foods and grams and the language go to the model (no typed text, no name).

**Coach content the gymer reads**
- **Targets** the coach set, **suggested foods** (log one in a click), the **meal plan**, and the coach's **recipe library** (log a recipe at its grams or scaled from a quarter to three times).
- **Ratings and comments:** after logging a recipe, rate it 1-5 stars and optionally comment (300 characters). Other clients see a recipe's average only from the minimum number of ratings.
- **Questions to the coach** under an approved weekly review.
- **Request a missing food:** ask the coach to add a food the USDA table lacks; the coach answers with one of their recipes or a fixed reason.
- **Notifications** (bell with unread count): what changed, with the other side's name and a time, never a value or text.
- **Calendar:** book one of the coach's free times; the coach confirms or declines it, and either side can cancel before it starts. A booking holds no free text and goes to no model.

## Features for the coach

**Clients**
- **Invite** a client with a single-use code; **client list** and each **client's week**, showing only what that client shares. Every read of another user's data is checked in the data layer, and a coach's reads of a client's records, and every coach write into a client's records (targets, suggested foods, meal plans, answers to questions and food requests, notes) and every review decision, are written to an audit log that holds no values. A few reads are not audited, because only the two sides of a conversation or a booking read them, or because the figure holds no single person's value (message threads, the AI's read of a thread, bookings, message and booking notifications, the sidebar's notification count, a recipe's rating average and video-click count); the coach's question and food-request notifications are audited on the Notifications page.
- **Targets** for a client within the calorie floor (read-only for the gymer).
- **Suggested foods** list per client, which the coach can also have the AI **draft** from the client's own messages of the week and current target (with the client's consent (b), "foods" use): the model only proposes names and grams, code matches them to the USDA table and drops supplements, and the coach edits and saves the list or discards it. Also a **meal plan** (one template day of meal slots with USDA foods and grams; refused if the day's total is under the calorie floor).
- **Client notes** (long-term memory of a client, drafted by the AI from the thread, each approved by the coach, with the gymer's consent).

**Messaging**
- Real-time messages with each active client.
- **Calendar:** publish free times; confirm or decline a client's booking; either side can cancel before it starts. A coach sees only their own bookings, and a client never sees another client's.
- **AI reply drafts:** the agent drafts a reply from the thread (with the client's consent); the coach edits, sends or discards it. Nothing is sent without the coach.

**Agent chat (coach only)**
- A research chat that answers nutrition and resistance-training questions from **open-licensed sports-science articles, with numbered citations** (RAG with hybrid search and query rewriting).
- **Tools:** TDEE and macro targets, USDA food lookup (the local table first; when the owner has set a USDA key, a food name the table lacks may be sent to USDA's FoodData Central API, the name only), a client's week, and a **client's thread** (summaries or "what did the client say about…", only with the client's consent and an active relationship).
- Short-term memory per session (chats are never stored on disk), **long-term memory of the coach's own working preferences** (the coach approves each one), token usage and cost per answer, PDF summary of a chat.

**Weekly review**
- An agent workflow drafts observations, hypotheses and recommendations with citations for each client's week, optionally with "client reported" statements drawn from the client's messages (with consent). The coach **approves, edits or rejects**; only approved reviews reach the gymer.

**Recipes**
- **Recipe library:** the coach's own recipes (USDA foods with grams, steps in their own words, every edit a new version, optional link to their own YouTube/Vimeo video). The coach sees a recipe's average rating and a count of video-button clicks (no user, no time), and, with a toggle, the named comments of clients who share nutrition.
- Answer clients' **requests for a missing food**.

## How it works

```
Browser (Streamlit pages)  <-->  app.py + views/   (UI only)
        |                              |
        | WebSocket (signed token)     v
        v                         src/  (business logic)
  Chat server (src/realtime/)     - guard + domain guardrails
  mounted by serve.py             - LangGraph agent, workflows, tools
        |                         - RAG (Chroma, embedded) over open-licensed sources
        v                         - local SQLite store (src/store/)
  messages via src/store/         - OpenRouter models (allowlisted clients)
```

1. **UI.** `app.py` only composes the page; `views/` holds one module per concern (chat, clients, messages, recipes, meal plan, drafts, …). Streamlit runs the pages.
2. **Real-time messages.** `serve.py` mounts a small chat server on the same port as Streamlit (`/realtime/ws`). The Messages page mints a short-lived signed token (user and thread only) and hands it to a browser component; the server accepts a connection only with a valid token and reads and writes messages only through the store. `streamlit run app.py` alone works too, but the Messages page is then read-only.
3. **The store.** A local SQLite file holds accounts, profiles, logs, targets, relationships and scopes, reviews, messages, recipes, ratings, consents and an audit log. Sharing is written once, as a database view; the authorisation lives in the store, not in the UI or a prompt. A coach reads a client's data only while the relationship is active and the scope is shared, and such a read is audited (an audit row holds no values; the few reads that are not audited are listed above).
4. **The agent.** LangGraph graphs make each step a node and pause for a person (`interrupt()`): check consent and access, read the messages, match foods to the USDA table, check grams, macros and the calorie floor **in code**, pause for approval, then write. In these drafting workflows the numbers that get logged or saved (grams, nutrients, targets) and any link are worked out or checked by code, not taken from the model as written; the text of a chat answer or a review is the model's, which is why a person reads it before it counts.
5. **Guards.** Text a person types reaches a model only after the input guard and the domain guardrails; user input and retrieved text are delimited data, never part of the system prompt; a rejected message makes no model call. Two paths differ on purpose: the dish model's input holds no typed text (a meal slot, foods and grams) and its output is checked in code, and the first call of a photo or voice note sends the cleaned file before any guard, because the guard reads text; the text that call returns is guarded before anything else happens. Model clients are built only through allowlisted constructors that cap tokens and pin providers where a consent names them.
6. **Consents (GDPR Art. 9).** The gymer gives or withdraws each AI purpose separately, in one click: (a) draft entries from their messages, (b) their messages in the coach's AI chat, reply drafts, weekly review and suggested-foods drafts (each use switched on or off by itself), (c) photos and voice notes, (d) dish suggestions from the meal plan, (e) client notes. Each is checked again right before every model call.
7. **Knowledge base.** Open-licensed (public domain, CC0, CC BY) articles, downloaded only through allowed APIs, chunked and indexed in an embedded Chroma store with source, licence and author metadata so answers can cite them. USDA FoodData Central supplies the food table; a food name may also be sent to its API when a key is set (the name only, after a check; a known limit in `SECURITY.md`). See [`SOURCES.md`](SOURCES.md) and `ATTRIBUTION.md`.
8. **Observability and evaluation.** JSON logs with an allowlist of fields (never message text or personal data), optional masked LangSmith tracing, and evaluation scripts for retrieval, drafts, chat tool choice, voice drafts and review statements, each compared against a baseline ([`TESTING.md`](TESTING.md)).

## Typical flows

**A client logs a meal from a message.** The gymer writes "had oats and two eggs" to the coach, presses the draft button (consent (a) given), sees cards with USDA-matched foods and grams computed in code, edits one, approves them; only then are entries logged.

**A weekly review.** The coach starts a review for a client; the agent reads the shared week (aggregates for "the client", never the client's name) and, if the client switched that use on, the client's own messages of the week as written (names in them included), and drafts it with citations; the coach edits and approves; the gymer reads it on My week and may ask a question under it.

**A reply draft.** The coach opens a thread; with the client's consent (b) for replies, the agent drafts an answer; the coach edits and sends it; the client sees the "AI draft approved by the coach" label.

## Running it

See `CLAUDE.md` for all commands. In short (Python 3.14, `.venv` active):

```powershell
pip install -e ".[dev,eval]"
streamlit run serve.py    # pages + real-time messages
streamlit run app.py      # pages only
python -m pytest -q
```

The OpenRouter key and the chat token secret go in the gitignored `.streamlit/secrets.toml`; never commit them.
