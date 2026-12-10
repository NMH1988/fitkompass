# The Capstone video's description (T11.49)

The description of the uploaded video: the owner uploaded it to YouTube on 2026-12-10 as an unlisted video, https://youtu.be/kBUkcCu7hh8, titled "Fitkompass", with "Yes" to YouTube's question on AI use and the text below, as it stands on YouTube (issue NMH1988/fitkompass#179); the owner corrected it on YouTube the same day after code-reviewer round 1 of NMH1988/fitkompass#180 (the voice note's providers, what is audited, how a food list is decided, the review's recall, two chapter times), and again after compliance run 1 (what is not audited, the full list of models). It is the draft reviewed in T11.49 (compliance run 1) with sections Claude added on the owner's request of 2026-12-10: the problem, a list of the drafts, privacy, how it is built, the committed evaluation baselines and chapters timed on the uploaded 196.3 s build. The video file is not in the repository. The owner confirmed the risk that the synthetic voice sounds like the real LJ Speech reader as low on 2026-12-10, for a public link too (T11.49's notes).

---

```text
FitKompass: a coaching workspace where an AI agent drafts and people decide (demo)

A walk through FitKompass, a personal portfolio project: a gym coach and their client message each other in real time, and an AI agent turns that conversation into drafts a person approves.

THE PROBLEM
Coaches who follow their clients' nutrition and training usually collect the data by hand from messengers, so logs stay incomplete and feedback comes late.

WHAT FITKOMPASS DOES
The client logs food, weight and workouts, chooses what the coach may see, and talks with the coach inside the app. With the client's consent for each purpose, an AI agent reads that conversation, a meal photo or a voice note (the video shows a voice note) and drafts the routine work:
- log entries from the client's messages and voice notes, which the client approves, edits or rejects;
- reply drafts for the coach, sent only after the coach approves or edits them, and labelled "AI draft approved by the coach";
- short notes about the client, which the coach decides one by one, and suggested food lists, which the coach edits and then saves or discards;
- a weekly review of the client's week, which waits until the coach approves, edits or rejects it; the client sees it only after that.
Food values come from USDA FoodData Central and are worked out in code, and every draft is checked against the app's guardrails before anyone sees it. Nothing is logged or sent until the person it belongs to approves it.

PRIVACY BY DESIGN
The flows that read the client's messages, voice notes or notes each need the client's consent for that purpose, which can be switched off at any time; the weekly review's figures go only while the client shares them. The app never stores a voice note or its transcript; OpenRouter and OpenAI handle them under their own terms. A coach's read of the data a client shares checks the relationship and that share, and is audited, except averages and notification counts that show no client's values; the AI's reads of the client's messages are checked against the client's consent instead.

HOW IT IS BUILT
Python, Streamlit, LangChain and LangGraph; real-time messages over a WebSocket on the same server; retrieval over open-access (CC BY) research articles, with vector and keyword search merged; a local SQLite store; models reached through OpenRouter (OpenAI's GPT-5 mini for answers and drafts and GPT-5 nano for rewriting search queries, gpt-audio-mini for voice notes, and an embedding model for search).

EVALUATED
Each workflow is measured against committed baselines on the project's own test sets: drafts from messages, precision and recall 1.00; voice-note drafts, food precision and recall 0.91; the coach chat's tool choice, recall 0.90 and precision 1.00; the weekly review's client statements, precision 1.00 and recall 0.67; the research chat, sources found 0.82 and cited 0.80.

CHAPTERS
0:00 FitKompass
0:11 The problem
0:32 Real-time messages
0:44 Log entries drafted from a message
1:06 A voice note
1:24 The coach's reply draft
1:42 Notes about the client
1:58 The weekly review
2:19 Consents
2:34 Evaluation and how it is built
2:57 Closing and credits

Everything shown runs locally, in the app's demo mode, with made-up users and data; the voice note is a synthetic recording, and the narration is a synthetic voice. The drafts are made by an AI model and checked in code. The app gives general information for healthy adults; it is not medical advice.

Code and documentation: https://github.com/NMH1988/fitkompass

CREDITS
- Narration: a synthetic voice made offline with Piper text-to-speech (GPL-3.0-or-later), voice en_US-ljspeech (high), trained on the LJ Speech dataset (public domain).
- Research sources and USDA FoodData Central data, with their credits and licences: https://github.com/NMH1988/fitkompass/blob/main/ATTRIBUTION.md
- Title font: DejaVu Sans. Logo: the app's own.
- Made-up users and data. No author, journal, organisation or service named in this video or in the app is affiliated with or endorses it.
```
