# Capstone brief (summary)

**Read this before starting any ticket** (owner's rule, 2026-11-19: the Capstone brief is the primary brief from Epic 11 on). It summarises the course brief *AI Capstone Project - AI Engineering* (Turing College) in our own words; the course text is not copied here. The owner keeps the full brief. When this summary and the full brief seem to differ, the full brief wins: ask the owner. The Sprint 2 and Sprint 3 briefs (`docs/BRIEF.md`, `docs/BRIEF_SPRINT3.md`) are read only when a ticket changes something they cover (the "Using this file" section below).

**Revision:** this summary follows the course's revised brief, which the owner gave on 2026-12-07 (T11.44): five cases in place of seven, scored criteria with weights, evaluations required in every project, and six topics the reviewer asks about (K1-K6 below). The labels E1-E5 and the presentation points keep the meaning earlier tickets cite; E2c and K1-K6 are new.

The Capstone builds on the Sprint 3 project (owner, 2026-11-19): the repository was cloned with its full history into https://github.com/NMH1988/fitkompass, and the app is renamed FitKompass (T11.2). What we decided to build is in `docs/PRD.md` ("Capstone: FitKompass", added by T11.1).

**Deadline:** 2026-12-16 (the owner's course schedule; the brief itself names no date).

## What the Capstone brief asks for

One project that brings together what the course taught (LLM APIs, embeddings, retrieval-augmented generation, agents and AI security) to build, deploy and improve an application on a large language model, with tools such as OpenRouter, LangChain, Streamlit and ChromaDB. The learner picks one of five cases or proposes an own idea that meets the same requirements (to be checked with the course's team leads when unsure). The brief points to a course guide on choosing a problem, testing an idea and planning the time, and to the course showcase for examples.

**README requirement (R):** the project's `README.md` has a short paragraph on the goal, the problem it solves and how the project works; the showcase link, if there is one, goes near its top (E5).

**Evidence:** the project brings evidence from working runs (evaluation results, logs, tests of failures) and the learner explains the approaches used, what they learnt and the limits.

### The five cases (summary)

1. RAG knowledge assistant (data preparation and embeddings, a vector database, a LangChain retrieval chain, a Streamlit UI, testing, a security note on privacy, access control and prompt injection).
2. **AI agent for task automation** (chosen; steps below).
3. Smart document search over a large document set (ingestion, semantic search, answers or summaries from what was found, an upload and query UI).
4. **Multimodal application** combining text and images (one tool chosen; steps below).
5. Agent harness for multi-step tasks: a reusable loop around a model (tools, context, saved state, limits, approvals, traces) shown on one narrow workflow, with resumable runs measured against a plain loop without checkpoints.

### Case 2: AI agent for task automation (numbering ours, so tickets can cite it)

Goal: an agent that automates a complex workflow (the brief's examples: data analysis, report generation, customer support). Suggested tools: LangChain, Python or JavaScript, OpenRouter, external APIs. Outcome: an agent that automates tasks with an LLM.

1. **Agent design:** the agent's purpose and what it can do.
2. **Tool integration:** tools such as API calls, database queries or web scraping.
3. **Agent execution:** features such as long-term memory, code execution or multi-step reasoning.
4. **Interactive prototype:** Streamlit or another interface for live use.
5. **Evaluation:** the agent's accuracy and responsiveness, assessed through user testing.
6. **Documentation:** a report on what the agent does and on its security considerations.

### Case 4: Multimodal application (numbering ours)

Goal: an app that combines text and image processing. Suggested tools: an image model through OpenRouter (the brief names Nano Banana), Whisper, LangChain. Outcome: an app that combines text and image capabilities.

1. **Image and text analysis:** users upload images and get captions or extracted metadata.
2. **Cross-modal search:** find images or text from a user's query.
3. **Generative features:** images from descriptions, or the reverse.
4. **Interactive application:** a UI that brings the text and image functions together.

### What the reviewer asks about (numbering ours)

In the review the learner answers questions on six topics and explains the architecture's choices, trade-offs and results. Only the topics that fit the project need to be built; the others are explained (why they matter, and why the project's scope leaves them out). **K2 is the exception: every Capstone must include evaluations.**

- **K1 Deployment:** where the app runs, how it is configured and its secrets kept, how updates are released, and how failures are handled.
- **K2 AI evaluations (required):** how the test tasks were chosen to be representative, what counts as success, and how a change is checked not to lose quality on tasks that passed before; the evaluation results of the project's core AI function, and how they were used to improve it.
- **K3 LLM observability:** how model requests, tool calls, latency, token use and cost are recorded and inspected to find problems.
- **K4 AI safeguards:** how inputs and outputs are validated, access and tool permissions controlled, sensitive data protected, and prompt injection (untrusted content trying to steer the model) handled.
- **K5 Agentic workflows:** how tools, saved state, retries, execution limits and human oversight carry tasks of several steps.
- **K6 Agentic coding techniques:** how coding agents are guided (instruction files such as AGENTS.md, planning, exploring the codebase, reusable skills, code review), and how generated code is verified and kept in line with the project's requirements.

### Evaluation (the same for every case; numbering ours, weights rounded as the brief gives them)

- **E1 Application and functionality:** (a) the project is complete and works (20%); (b) the quality of the UI and the interaction, where there is one (13%); (c) a clear explanation of the purpose, the implementation and the impact, including the README paragraph (R) (7%).
- **E2 AI engineering techniques:** (a) effective use and understanding of frameworks and tools, such as LangChain, Claude Code and OpenRouter (13%); (b) best practices in AI engineering and application design (13%); (c) effective use of evaluations to improve the core AI functions and keep them reliable (K2) (13%).
- **E3 Security and quality:** awareness of security, privacy and quality issues in building AI applications (13%).
- **E4 Presentation (optional, not scored):** recommended at a morning standup, around the six points below. The revised brief no longer names SCR or SMART; T11.13 keeps them as the owner's choice of 2026-11-19.
- **E5 Showcase (optional, 7%):** the project uploaded to showcase.turingcollege.com before the review is booked, its link near the top of the README, and the entry kept up to date when the project changes (also after a resit).

### Presentation (optional, recommended; numbering ours)

Ten minutes and five minutes of questions, around six points:

1. **The problem:** what it solves, for whom, and why it matters.
2. **The solution:** what was built: the architecture, the models and the key tools.
3. **The data:** what data was used and how it was prepared or handled.
4. **Evaluation:** how success was measured, with the metrics and results.
5. **Challenges:** the hardest technical problem and how it was solved.
6. **What's next:** what to improve or build with more time.

### Submission

The project is submitted through the GitHub repository the course creates for the learner (owner task O24), and the review is booked as the course's submission guide says.

## The case we chose, and why

**Case 2, with one Case 4 tool** (owner's decision, 2026-11-19). FitKompass is a coaching workspace where a coach and a gymer talk in real time and an agent works on that conversation: it drafts log entries from the gymer's messages, summaries and reply drafts for the coach, and dishes that fit the coach's meal plan, each a proposal a person approves (Case 2 steps 1-4). Sprint 3 already gives it tools (the knowledge base, the USDA data and API, the store's reads), long-term memory and multi-step reasoning with human-in-the-loop pauses, so the Capstone adds the workflow a coach does by hand today: reading messages and turning them into logged data, plans and replies. The Case 4 tool (P1) turns a photo or a voice note into a draft log entry the gymer approves (Case 4 step 1). The other Case 4 steps (cross-modal search, image generation) are not planned.

Why not the others: Case 1 and Case 3 are mostly what Sprint 2 built (advanced RAG over a CC BY knowledge base); Case 5 builds a reusable harness and shows it on a narrow workflow, which would leave the product behind (the agent's saved state, limits, approvals and traces are explained under K5 and K3 instead). Case 2 lets the existing users (coaches and gymers) and data carry over, and its user testing and report (steps 5 and 6) fit the evaluation (E1-E3) and the review topics (K1-K6).

## Using this file

- At the start of every ticket, name the Capstone items it serves by the numbers above (Case 2 step n, Case 4 step n, E n with its letter, K n, R, or presentation point n), or "none"; write "beyond the brief (owner's request)" only when no brief covers the work. Name a Sprint 3 item (`docs/BRIEF_SPRINT3.md`) or a Sprint 2 item (`docs/BRIEF.md`) only when the ticket changes something one of them covers (for example a Sprint 3 review point still open, such as T10.10); otherwise write "none" for each. The PR description's Brief section, the plan's **Serves** line and the PROGRESS **Brief:** line carry the same numbers.
- Tickets written before T11.44 cite E1-E5 as the earlier brief named them: E2b then read "prompt engineering" where it now reads "AI engineering", and E3 "ethical and privacy" where it now reads "security, privacy and quality"; E1 was "outcome quality" and E2 "learning application", E1c asked for the purpose and what the project achieves where it now asks for the purpose, the implementation and the impact, E2a's examples were ChromaDB and LLM APIs where they are now Claude Code and OpenRouter, and E4, the presentation, was scored and is not now. Their numbers still point to the same items.
- If a ticket contradicts this brief, the PRD or the copyright policy, or changes what the product does, say so and ask the owner.
