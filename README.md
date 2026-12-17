# FitKompass

**FitKompass is a coaching workspace where a gym coach and their client talk in real time, and an AI agent turns that conversation into drafts a person approves.** Coaches who follow clients' nutrition and training gather the data by hand from messengers, so the logs stay incomplete and feedback comes late. In FitKompass the client logs food, weight and workouts and chooses what the coach sees, and coach and client message each other inside the app. With the client's consent for each purpose, the agent reads those messages, a meal photo or a voice note. It drafts log entries, reply drafts, a weekly review, a list of foods and notes for the coach, and dish ideas that fit the coach's meal plan. The code works out food values from USDA data and checks every draft against the domain guardrails, and nothing is logged or sent until the person it belongs to approves it. It is built with Streamlit, LangChain and LangGraph, OpenRouter models, a Chroma index of open-access sports science articles, and SQLite.

**Capstone report:** [`docs/REPORT.md`](docs/REPORT.md), with what the agent does, how it is built, its evaluation, its security and privacy, and one section for each review topic (K1-K6). **User guide:** [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md), with every page, the use cases and the optional settings.

**Try the demo:** a public demo with made-up users and data, no sign-in and no key on the server; the AI actions show recorded examples, or run live with your own OpenRouter key (T11.56). Open it at https://fitkompass.streamlit.app.

**Showcase:** the project's entry on the Turing College showcase, https://showcase.turingcollege.com/project/762b4f95-b55a-4c29-8ccb-88343f85dcbf.

**Status:** the Turing College AI Engineering Capstone (Case 2, an AI agent for task automation, with one Case 4 tool: photos and voice notes; [`docs/BRIEF_CAPSTONE.md`](docs/BRIEF_CAPSTONE.md), deadline 2026-12-16). It continues the Sprint 3 project, Fitcoach AI Assistant (https://github.com/NMH1988/fitcoach-ai-assistant), cloned here with its full history and renamed (T11.2). Every ticket and its status are in [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md), and what each change did and why in [`docs/PROGRESS.md`](docs/PROGRESS.md). For real users the app runs locally; only the key-free public demo with made-up data is deployed (T11.56; [`docs/REPORT.md`](docs/REPORT.md), K1).

![A coach asks the chat how much protein a day helps build muscle; the answer appears with numbered citations, and the list of cited research articles opens below it](docs/media/chat.gif)

*The demo coach asks a question; the answer cites its sources (demo mode, made-up users; sped up, no sound).* **Video (Capstone):** [a three-minute walk-through on YouTube](https://youtu.be/kBUkcCu7hh8) of the real-time messages, the log entries drafted from a message and from a voice note, the coach's reply draft, notes about the client, the weekly review and the consents (demo mode, made-up users and data; a synthetic narrator voice made offline with Piper, with subtitles; credits in the video's description). **Video (Sprint 3):** [a three-minute walk-through on YouTube](https://youtu.be/A2SC3zs6ovM) of the coach's chat, Clients, a client's week, a weekly review and the gymer's pages (demo mode, made-up data; a synthetic narrator voice made offline with Piper, with subtitles).

## What it does

**For the gymer:** log food (from about 11,600 USDA foods), weight and workouts; share them by scope (nutrition, training, body); message the coach. With a consent for each, they can turn their own messages, a meal photo or a voice note into draft entries to approve card by card (T11.5, T11.10). They can also get dish ideas for a meal of the coach's plan (T11.9), log the coach's recipes, rate and comment on them, ask the coach for a food the table lacks, and book a session.

**For the coach:**
- the research chat, which cites the articles it uses and calls tools for targets, foods and the coach's clients;
- each client's week, and messages with each client;
- AI reply drafts to approve or edit (T11.6b);
- the chat reading a client's conversation of a week (T11.6a);
- a weekly review drafted with citations and checked in code (T9.16, T11.14);
- a suggested foods list drafted from the client's messages (T11.15);
- client notes as the AI's memory of a client (T11.16);
- a meal plan per client, a recipe library and a booking calendar.

**Always:** what the AI drafted stays labelled once approved (a reply sent from a draft reads "AI draft approved by the coach" on both sides; a review and a client note carry labels of their own). A message reaches a model only after the input guard and the domain guardrails pass it. The app writes no training program and keeps a 1,200 kcal/day floor in code. It refers pain, injuries, pregnancy, under 18s, medical conditions and signs of disordered eating to a professional. English and German, light and dark mode.

These screenshots come from demo mode, with made-up users and data ([`docs/TESTING.md`](docs/TESTING.md), "README images (T9.27)" and "The presentation deck (T11.13)", say how they are captured):

<table>
<tr>
<td width="50%"><img src="docs/media/drafts.jpg" alt="The gymer's Messages page: the message 'Breakfast was 80 g of oats with two eggs, and I weighed 82.4 kg this morning' turned into draft cards, the first for rolled oats with what the AI read, its nutrients from USDA FoodData Central, a note that the same food is already logged that day, and the buttons Approve and Reject"><br><sub>A gymer's message turned into draft entries from USDA's data, approved card by card.</sub></td>
<td width="50%"><img src="docs/media/reply-sent.jpg" alt="The coach's conversation with Demo gymer Sam: the coach's reply drafted by the AI and sent, labelled 'AI draft approved by the coach', and below it the AI reply draft section saying one message was left out by the app's checks"><br><sub>The coach's reply, drafted by the AI, approved and sent with its label.</sub></td>
</tr>
<tr>
<td><img src="docs/media/chat.jpg" alt="The demo coach's chat: the end of an answer about daily protein with numbered citations such as [S1, S2, S5], and the open Sources list with an article's title, authors, journal, year and CC BY 4.0 licence"><br><sub>The coach's chat: answers cite the research they use, listed under Sources.</sub></td>
<td><img src="docs/media/clients.jpg" alt="The Clients page of the demo coach: a table with the made-up clients Demo gymer Sam, Jo and Lee, since when, a follow-up flag for few days logged, this week's logged days, average kcal against the target, sessions, the latest weight and the weekly review"><br><sub>Clients: each client's week at a glance, with a flag for whom to follow up.</sub></td>
</tr>
<tr>
<td><img src="docs/media/client-week.jpg" alt="A client's week, 2026-11-30 to 2026-12-06: 6 of 7 days logged, a bar chart of kcal per day against a dashed target line with Thursday not logged, and the average macros against their targets"><br><sub>Client week: one client's logged days and intake against the target, from what the client shares.</sub></td>
<td><img src="docs/media/review.jpg" alt="A weekly review drafted by an AI model for the coach: observations, possible reasons and recommendations with sources, and the buttons Approve, Edit and Reject"><br><sub>A weekly review drafted by an AI model: the coach approves, edits or rejects it; the client sees it only once approved.</sub></td>
</tr>
</table>

## How it works

- **The agent** (`src/agent/`, LangGraph): the coach's chat is a ReAct agent with tools (knowledge base search, energy and macro targets, USDA food lookup, a meal plan check, and the coach's client list, week, thread and notes). Every other AI flow is a fixed workflow: guard, read, one structured-output model call, checks in code, then `interrupt()` for a person's decision. Limits, retries and saved state are in [`docs/REPORT.md`](docs/REPORT.md), K5.
- **Real-time messages:** a FastAPI WebSocket mounted on Streamlit's own server (`serve.py`), with a signed 15-minute token per user and thread.
- **Retrieval:** query translation, then vector search in a local Chroma index plus BM25 keyword search, merged with Reciprocal Rank Fusion, over 30 open-access (CC BY) nutrition and resistance training articles and one correction notice.
- **Store:** SQLite with constant SQL; a coach's read of a client's data checks the role, the relationship and the scope the client shares, and is audited; the messages, the AI's reads of a thread and a few others follow rules of their own ([`docs/SECURITY.md`](docs/SECURITY.md)).
- **Models**, through OpenRouter: `openai/gpt-6-luna` (answers, drafts and query translation), `openai/gpt-audio-mini` (voice notes), `qwen/qwen3-embedding-8b` (embeddings); `openai/gpt-6.1-sol` judges the evaluation's answers.
- **Quality and safety:**
  - evaluations by code with committed baselines and check scripts ([`docs/TESTING.md`](docs/TESTING.md));
  - user tests with three testers;
  - JSON logs and masked LangSmith traces with no question, answer or profile value in the app's own log lines or masked traces (limits in [`docs/REPORT.md`](docs/REPORT.md), section 6.3);
  - consent per purpose for messages, media, dishes and notes (GDPR Art. 9);
  - 12,000+ offline tests in CI.

The design and its decisions are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and drawn in [`docs/DIAGRAMS.md`](docs/DIAGRAMS.md).

## Capstone brief coverage

| Brief item ([`docs/BRIEF_CAPSTONE.md`](docs/BRIEF_CAPSTONE.md)) | Where |
|---|---|
| Case 2 step 1: agent design | [`docs/REPORT.md`](docs/REPORT.md), section 1; [`docs/PRD.md`](docs/PRD.md), "Capstone: FitKompass" |
| Case 2 step 2: tool integration | REPORT, section 2: the knowledge base, the USDA table and API, the store's reads of a client's week, thread and notes |
| Case 2 step 3: agent execution (memory, multi-step reasoning) | REPORT, section 7: the ReAct chat, seven fixed workflows, the coach's preferences and client notes as long-term memory |
| Case 2 step 4: interactive prototype | The Streamlit app; [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) |
| Case 2 step 5: evaluation and user testing | REPORT, section 4; [`docs/TESTING.md`](docs/TESTING.md) (T11.12a, T11.12b, T11.12c) |
| Case 2 step 6: documentation and security | REPORT, sections 1-8, security in section 6; [`docs/SECURITY.md`](docs/SECURITY.md) |
| Case 4 step 1: image and text analysis | Drafts from a meal photo or a voice note (T11.10, T11.23); steps 2-4 are not built, as only one Case 4 tool was planned |
| R: the README paragraph | The paragraph at the top |
| E1a complete and working, E1b UI | The app and its 12,000+ tests in CI; [`docs/UI_DESIGN.md`](docs/UI_DESIGN.md); the user tests (REPORT, section 4) |
| E1c purpose, implementation and impact | This README, the REPORT, [`docs/PRD.md`](docs/PRD.md) |
| E2a frameworks and tools | LangChain, LangGraph, OpenRouter, Streamlit, Chroma, FastAPI, Claude Code (REPORT, sections 2 and 8) |
| E2b best practices | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), section 13 (decisions with the alternatives weighed); REPORT, sections 6-7 |
| E2c evaluations | REPORT, section 4 (K2) |
| E3 security, privacy and quality | REPORT, section 6 (K4); [`docs/SECURITY.md`](docs/SECURITY.md) |
| E4 presentation (optional) | [`docs/PRESENTATION.md`](docs/PRESENTATION.md) (the outline: SCR and one SMART goal) and its slide deck, [`docs/presentation/FitKompass.pptx`](docs/presentation/FitKompass.pptx) |
| E5 showcase (optional) | The showcase entry, https://showcase.turingcollege.com/project/762b4f95-b55a-4c29-8ccb-88343f85dcbf (O23), links the public demo at https://fitkompass.streamlit.app (T11.56; [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md), "The public demo") |
| K1 Deployment | REPORT, section 3 |
| K2 AI evaluations | REPORT, section 4 |
| K3 LLM observability | REPORT, section 5 |
| K4 AI safeguards | REPORT, section 6 |
| K5 Agentic workflows | REPORT, section 7 |
| K6 Agentic coding techniques | REPORT, section 8 |

The Sprint 2 and Sprint 3 briefs' coverage is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), section 15.

## Run locally

Requires Python 3.14 and an [OpenRouter](https://openrouter.ai/keys) API key. Use made-up data only: the app is not ready for real health data ([`docs/REPORT.md`](docs/REPORT.md), section 6.4).

```bash
python3.14 -m venv .venv      # Windows: py -3.14 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1 (PowerShell)
pip install -e ".[dev,eval]"   # eval: DeepEval, for the evaluation scores and their tests
```

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (gitignored) and paste your key there, or set `OPENROUTER_API_KEY`; never commit it. For real-time messages also set `[chat] token_secret` to a long random value, and for the made-up demo users set `DEMO_MODE = true` (both are commented out in the example). Then build the knowledge base once and start the app:

```bash
python scripts/download_sources.py   # the approved articles from the Europe PMC API into data/raw/ (no key needed)
python scripts/build_index.py        # embed them into the local index in chroma/ (needs the key)
streamlit run serve.py               # the app with real-time messages (or: streamlit run app.py, without them)
python -m pytest -q                  # the tests (no key needed; every API call is mocked)
ruff check .                         # lint
ruff format --check .                # format check
```

Stop the app before rebuilding the index and start it again afterwards. If a command fails with a `ModuleNotFoundError`, it was started with another Python than the venv's: activate the venv, or call `.venv\Scripts\python.exe` (Windows) or `.venv/bin/python` directly. More on running it (PowerShell and Git Bash, calling the venv's programs directly), Google sign-in, tracing, the USDA API key and the evaluation scripts is in [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).

## Documentation

| Document | Contents |
|---|---|
| [`docs/REPORT.md`](docs/REPORT.md) | The Capstone report: the agent, its evaluation, security and privacy, K1-K6 |
| [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) | Every page per role, the use cases, the optional settings and scripts |
| [`docs/PRESENTATION.md`](docs/PRESENTATION.md) | The Capstone talk's outline; its slide deck is [`docs/presentation/FitKompass.pptx`](docs/presentation/FitKompass.pptx) |
| [`docs/BRIEF_CAPSTONE.md`](docs/BRIEF_CAPSTONE.md) | Summary of the Capstone course brief and the case chosen |
| [`docs/BRIEF.md`](docs/BRIEF.md), [`docs/BRIEF_SPRINT3.md`](docs/BRIEF_SPRINT3.md) | Summaries of the Sprint 2 and Sprint 3 briefs and their reviews |
| [`docs/PRD.md`](docs/PRD.md) | What we build: features, guardrails, acceptance criteria |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Technical design and decisions; how the agents work (section 17) |
| [`docs/DIAGRAMS.md`](docs/DIAGRAMS.md) | Diagrams: the whole app, one knowledge base search, the tool-calling loop, the store and who may read what, real-time messages, a gymer's drafts from a message, photo or voice note, a coach's reply draft, and a UML class diagram of the store's main tables |
| [`docs/UI_DESIGN.md`](docs/UI_DESIGN.md) | Layout, tabs, language and themes |
| [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) | Tickets, order and status; one file per ticket in [`docs/tickets/`](docs/tickets/) |
| [`docs/TESTING.md`](docs/TESTING.md) | Test strategy, evaluation results, user tests and live checks |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Threat model, controls and known limits |
| [`docs/SOURCES.md`](docs/SOURCES.md), [`ATTRIBUTION.md`](ATTRIBUTION.md) | Knowledge base sources, their licences and credits |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Deployment notes and the copy to the course repository |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | What each change did and why: one file per entry in [`docs/progress/`](docs/progress/) |

The app was called "Nutrition AI Assistant" until 2026-10-30 (T9.22) and "Fitcoach AI Assistant" until T11.2 (2026-11-20), so the history and earlier commit messages use those names. The work started in https://github.com/NMH1988/nutrition-ai-assistant, continued from 2026-10-26 in https://github.com/NMH1988/fitcoach-ai-assistant and, since 2026-11-19 (the Capstone), continues in https://github.com/NMH1988/fitkompass, whose issues and pull requests are always written with the repository name (e.g. NMH1988/fitkompass#8). Those of `fitcoach-ai-assistant` are mostly written with the repository name (e.g. NMH1988/fitcoach-ai-assistant#52), but not always: in text and commit messages written from 2026-10-26 to 2026-11-19, a bare PR or issue number next to work of that repository may be one of its numbers (e.g. "PR #37" for T1.10, "PR #35" for T9.6, and every "Merge pull request #n" from T8.3's #29 to T10.9's #155 (T8.2's #121, merged the same morning, is the old repository's; from T11.1's #7 on, a merge's number is one of `fitkompass`'s)); a progress entry's heading (`docs/progress/`) names the repository of its PR.

Otherwise, and always before 2026-10-26, numbers such as `#76` in the docs and commit messages are issues and pull requests in the repository where the work started, https://github.com/NMH1988/nutrition-ai-assistant; a source number such as "#18a" is a row in `docs/SOURCES.md`. Issue and PR numbers in the course repository, if it has any, are unrelated.

## Copyright and licences

Copyright (c) 2026 Nguyen Mai Hoang. All rights reserved. This covers the project's own code and documentation. You may view the code and run it to evaluate the project, and view and fork it on GitHub as GitHub's Terms of Service allow; any other use, such as copying (beyond the local copy needed to run it), modifying, redistributing or commercial use, needs the author's written permission. No open-source licence is granted. Third-party content is not covered by this notice and keeps its own licence: the knowledge base articles and the USDA data ([`docs/SOURCES.md`](docs/SOURCES.md), [`ATTRIBUTION.md`](ATTRIBUTION.md)) and the bundled DejaVu fonts ([`assets/fonts/LICENSE`](assets/fonts/LICENSE)).

The knowledge base uses only openly licensed material (CC BY articles and the public-domain USDA FoodData Central data), each credited in [`ATTRIBUTION.md`](ATTRIBUTION.md). The article texts are not committed: `scripts/download_sources.py` fetches them. The public demo's search index, with chunks of those articles, is published as the release asset `demo-index-1` with `ATTRIBUTION.md` and a notice of the changes made ([`docs/SOURCES.md`](docs/SOURCES.md), "The public demo's index"). No author, journal, society or USDA endorses this app. The PDF summary uses the bundled DejaVu fonts.

## Disclaimer

This project gives general information for healthy adults. It is not medical advice and does not replace a doctor, a registered dietitian, a coach or a physiotherapist. It explains training principles from research but does not write training programs. Its answers are generated by an AI model: check them against the sources.
