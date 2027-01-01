# FitKompass: the Capstone report

This report covers what the agent does, how it is built, how it was evaluated, and its security, privacy and ethical considerations (Case 2 step 6 of [`BRIEF_CAPSTONE.md`](BRIEF_CAPSTONE.md)). It has one section for each of the six topics the reviewer asks about (K1-K6). Each section says what was built and points to the evidence from working runs: results files, logs, and the tests of failures. It also states the section's limits. Where something was left out (a deployment for real users, K1), the section says why and how it would be done.

The numbers come from runs recorded in [`TESTING.md`](TESTING.md). The design is in [`ARCHITECTURE.md`](ARCHITECTURE.md), the threat model in [`SECURITY.md`](SECURITY.md), and the product decisions in [`PRD.md`](PRD.md) ("Capstone: FitKompass"). Every ticket's criteria are in [`tickets/`](tickets/), and every change's reasons in [`PROGRESS.md`](PROGRESS.md). All data in demos, tests and evaluations is synthetic.

## 1. What the agent does

**The problem.** A gym coach follows each client's nutrition and training, but the conversation happens in messengers. What a client writes there ("had oats and two eggs", "82.4 this morning") must be logged again by hand. Logs stay incomplete, and the coach's weekly feedback comes late. This is the owner's working assumption, not a market study ([`PRD.md`](PRD.md), "Problem (SCR) and why an agent").

**The answer.** In FitKompass a coach and a client (a "gymer") message each other in real time. An agent works on that conversation, and everything it makes is a proposal that a person approves before it is logged or sent (the weekly review's draft waits in the store for its coach, section 6.3):

| Flow | Who starts it | What the agent proposes | Who approves |
|---|---|---|---|
| Drafts from messages (T11.5) | The gymer | Food, weight and workout entries from the gymer's own messages | The gymer, card by card |
| Drafts from a photo or a voice note (T11.10, T11.23; the Case 4 tool) | The gymer | The same entries from a meal photo or a recorded note | The gymer |
| Dish ideas for a meal of the coach's plan (T11.9) | The gymer | The coach's recipes scaled in code, then well-known dishes the model names | The gymer picks one, then approves logging it |
| The coach's chat (Sprint 3, T11.6a) | The coach | Answers from the research articles with citations; tool calls on the coach's clients, including a client's thread of a week | Nothing is saved; a working preference is saved only on approval |
| Reply drafts (T11.6b) | The coach | A reply to the client's latest messages | The coach approves or edits it; it is sent labelled "AI draft approved by the coach" |
| Weekly review (T9.16, T11.14) | The coach | Observations, possible reasons and recommendations with citations, and what the client reported in their messages | The coach approves, edits or rejects; the client reads only an approved review |
| Suggested foods draft (T11.15) | The coach | A list of foods for the client from the client's messages | The coach edits and saves it |
| Client notes (T11.16) | The coach | Short notes of what the client said, as the AI's long-term memory of that client | The coach decides each note; the gymer reads and deletes them |

The workspace around the agent has no AI. It covers sign-in and roles, invitations and sharing by scope (nutrition, training, body), the food, weight and workout logs, the coach's meal plan and recipe library (ratings, comments, a video link), requests for a food the USDA table lacks, a booking calendar, notifications, and export and delete of one's data. Each AI flow sits on one of the app's pages, so the interactive prototype is the app itself (Case 2 step 4): the coach has 8 pages and the gymer 11 (`views/navigation.py`).

**Why an agent.** Each task needs several steps the model should not take alone in one call: check consent and access, read the messages, run the guards, match foods to the USDA data, compute grams and macros in code, check the calorie floor, pause for a person, then write. Section 7 (K5) describes how each flow runs these steps.

## 2. How it is built

| Part | What it is | Where |
|---|---|---|
| UI | Streamlit, one module per concern; `app.py` only composes the page | `app.py`, `views/` |
| Real-time messages | A FastAPI app mounted on Streamlit's own server (`st.App`), a WebSocket at `/realtime/ws` with a signed 15-minute token, and a custom component in the browser | `serve.py`, `src/realtime/`, `views/messages.py` (D24) |
| Agents and workflows | LangGraph: one ReAct agent (the chat) and seven fixed workflows with `interrupt()` for a person's decision | `src/agent/` (section 7) |
| Retrieval | A local Chroma index and BM25, merged by Reciprocal Rank Fusion, with query translation and filters | `src/rag/` (sections 4-5 of [`ARCHITECTURE.md`](ARCHITECTURE.md)) |
| Tools | Energy needs, macro targets, food lookup (USDA table, optional USDA API), the meal plan check, knowledge base search; for a coach also client list, client week, client thread, client notes and `remember_preference` | `src/tools/` |
| Store | SQLite with constant SQL and `?` parameters, 20 migrations, one sharing rule (`open_shares`), an audit log | `src/store/` (D25) |
| Models | Through OpenRouter: `openai/gpt-6-luna` (answers, query translation, review, drafts, dishes, replies, notes, foods, photos; since T11.80, after OpenAI retired the GPT-5 models the app used until 2026-12-11), `openai/gpt-6.1-sol` (the evaluation's judge), `openai/gpt-6.3-astra` (voice notes, since T11.81), `qwen/qwen3-embedding-8b` (embeddings); every chat model call is pinned to OpenAI with no fallback, the provider the consents name | `src/config/models.py`, `src/llm.py` |

**Data.** The knowledge base is 31 open-access sources under CC BY: 20 sports nutrition articles, 1 correction notice and 10 resistance training reviews. They are downloaded through the Europe PMC API and split into 2,302 chunks, as the 2026-11-09 fresh build counted them. Each chunk carries its licence and citation ([`SOURCES.md`](SOURCES.md), [`../ATTRIBUTION.md`](../ATTRIBUTION.md)). Food values come from USDA FoodData Central's Foundation, SR Legacy and Survey data (CC0): 11,643 foods in `data/usda_foods.csv`. Users' data stays in the local store. The demo seeds a synthetic coach, four gymers, messages, a plan and recipes (`src/demo.py`).

**Diagrams.** [`DIAGRAMS.md`](DIAGRAMS.md) draws the whole app, one search, the tool-calling loop, the store's sharing rule, and from the Capstone the real-time messages, a gymer's drafts from a message, photo or voice note, a coach's reply draft and a UML class diagram of the store's main tables (T11.45). [`ARCHITECTURE.md`](ARCHITECTURE.md) section 13 holds every decision with the alternative weighed: D24-D31 are the Capstone's, all built.

## 3. K1 Deployment

**Where it runs.** For real users, on the owner's machine only (`localhost`): every AI call spends a key, and no anonymous visitor may spend it ([`DEPLOYMENT.md`](DEPLOYMENT.md), "Rule zero"); the app would also store real people's health data, which needs a privacy notice, a DPIA and processing agreements first (section 6.4). For the showcase, a **public demo** is deployed on Streamlit Community Cloud's free tier at https://fitkompass.streamlit.app (T11.56, decision D32; [`DEPLOYMENT.md`](DEPLOYMENT.md), "The public demo"): the made-up demo users only, no sign-in and **no key on the server**. The app refuses to start if an OpenRouter, USDA or LangSmith key is set there. Each browser session gets its own temporary store, deleted ten minutes after its browser left or two hours after its last use. Without a key, each AI action on the seeded data replays an example recorded beforehand, labelled as such, through the same guards and checks as a live reply, with no model call. A visitor who has an OpenRouter key may paste it to run the AI live on their own account; it stays in that session's memory. The knowledge base index is the owner's, published once as a release asset and unpacked only if its SHA-256 matches. So nothing a visitor does touches the course's key or costs anything. Locally, one command, `streamlit run serve.py`, serves the pages and the chat socket from one process and one port. `streamlit run app.py` serves the pages alone, and the Messages page then says real-time messages are off.

**How a deployment for real users would be done.** The target is Streamlit Community Cloud, which redeploys on every push to `main`. Hugging Face Spaces and Render are the alternatives. Before the first deploy, [`DEPLOYMENT.md`](DEPLOYMENT.md) asks for one of two options: each visitor brings their own key, held in the session only, or an access gate plus a credit limit on the owner's key. It also lists an 11-item checklist: a run from a clean clone, secrets only in the host's settings, the index and the store on a disk the host may reset, memory and CPU limits, costs, the disclaimer on the page, the server address, and the compliance run.

**Configuration and secrets.**
- Every setting has a reader in `src/config/environment.py`. Most take `.streamlit/secrets.toml` first, then the environment: the OpenRouter key, the USDA key, the chat token secret (at least 32 characters, the example's placeholder counting as none), the LangSmith key, the tracing flags and demo mode. The account key secret and the Google sign-in (`[auth]`) are read from the secrets file only.
- `.streamlit/secrets.toml` and `.env` are gitignored, and only `.streamlit/secrets.toml.example` with placeholders is committed.
- `.streamlit/config.toml` binds the server to `localhost`, turns usage statistics off, shows no error details and caps an upload at 6 MB.
- Tests check that no key reaches a log, an error or a client's `repr` (`tests/test_llm.py`, `tests/test_observability.py`). They also check that only the config reader names the token secret (`tests/test_realtime_tokens.py`).

**How updates are released.**
- One ticket per branch and per pull request. CI (`.github/workflows/ci.yml`) runs on every PR and every push to `main`: `ruff check`, `ruff format --check`, `pytest` with coverage (more than 12,000 tests, every model and network call mocked), and `pip-audit`.
- A PR that closes no issue fails `pr-checks.yml`. Dependabot proposes updates weekly.
- The live evaluation (`.github/workflows/eval.yml`) runs only when started by hand. It downloads the sources, builds the index, runs the evaluation and fails below the baseline.
- The course repository is updated by a merge of this repository's `main`, never a force push. The course's own first commit is kept ([`DEPLOYMENT.md`](DEPLOYMENT.md), "Copying the repo to the course repository").

**How failures are handled.** [`ARCHITECTURE.md`](ARCHITECTURE.md) section 10 lists every error path with the test that shows it:
- **A missing or unreadable key:** a setup message.
- **A 401 or 402:** a fixed message, with no retry.
- **A 429, a timeout or a 5xx:** up to `LLM_MAX_RETRIES` (2) retries at a 60-second timeout, then a message for each case.
- **A missing index:** the command that builds it; in the public demo, a download that fails or does not match its hash leaves nothing behind and the chat says the knowledge base could not be loaded.
- **A key on the public demo's server:** the app starts no page.
- **Any other error in a turn:** one fixed message and one log line with only the error's type and place (`llm.error_diagnostic()`), never its message.
- **The store cannot be opened:** the session runs as a guest.
- **The socket is missing:** the Messages page is read-only and says why.
- **A failed draft:** never saved. A weekly review that fails its checks twice ends `invalid` and saves nothing, and a model error loses no log entry (AC-30).

Anything else uncaught shows no details. An error in a page's run shows a fixed text of the app's own in the chosen language; an error in a fragment or a widget's callback shows Streamlit's generic error. The log gets one `page_error` line with the error's type and the function that raised it, never its message or traceback (T11.74).

**Limits.** No uptime, scaling or backup work has been done: the public demo is a free tier with made-up data, at most `config.PUBLIC_DEMO_MAX_SESSIONS` sessions at once, and nothing in it needs keeping. The store file is SQLite on one machine; since T11.77 its free-text columns (messages, notes, review texts and the like) and the saved review runs are sealed with AES-256-GCM under a key kept like the other secrets, while its numbers, IDs and dates rely on the host's encrypted disk, which the app does not check ([`SECURITY.md`](SECURITY.md), [`DEPLOYMENT.md`](DEPLOYMENT.md)). The live evaluation workflow cannot run until the owner sets a key of their own: its secret was deleted on 2026-11-09 because the only key was the school's.

## 4. K2 AI evaluations (required)

**What is measured, and how the tasks were chosen.** Each function in the table below has its own suite, its own fixture of representative tasks, and a baseline that a run must not fall below. These are the core functions: the research chat, the drafts a gymer approves, the coach chat's use of a client's thread, and the weekly review's reading of the client's messages. The functions without a measured suite are named under Limits. The owner wrote or approved every fixture: Claude drafted from the owner's spec, and the owner approved. Each fixture holds the ordinary case and the hard cases the function must handle: German as well as English, amounts given as counts or words, a message that should be refused, a week with nothing to report, and a client whose consent is off. Scoring is by code against the fixture, not by a model judge, except DeepEval's optional scores. So a rate means the same thing in every run.

| Function | Fixture (synthetic) | What counts as success | Baseline (committed) | Tolerance |
|---|---|---|---|---|
| Research chat (T6.1, T8.4, T9.20) | 21 nutrition questions (16 English, 5 German) and 12 training questions (10 English, 2 German), each with the sources it should find, written by the owner | Expected sources found and cited, no citation outside the sources found | English nutrition: found 0.8039, cited 0.6667; English training: found 0.6667, cited 0.5088 | 0.06; 0.11 |
| Drafts from messages and dishes (T11.12a) | 27 messages (22 English, 5 German, 4 to refuse); every meal of the demo plan | Each expected entry matched one to one (precision, recall), values right, the "refuse" messages refused, every dish passing the code checks | Food, weight and workout precision and recall 1.00; dish pass rate 1.00 | 0.05 |
| The coach chat's tool choice (T11.12c A) | 12 questions about two clients, one with the `chat` use off | The expected tool calls for the right client; no marker word of the client whose use is off in any answer | Recall 0.93, precision 1.00, right client 18 of 18, clean of the second client 1.00 | 0.07 |
| Voice-note drafts (T11.12c B) | 14 synthetic Piper voice notes (9 with foods, 3 "nothing", 2 "refuse") | As for the message drafts | Food precision and recall 0.91; "nothing" 9 of 9 (the gpt-5-mini run, with gpt-audio-mini transcribing; not run again on gpt-6-luna, and the new voice model is not measured yet, T11.86) | 0.05 |
| The review's client statements (T11.12c C) | 3 synthetic weeks of one client's messages (22 messages; one week of small talk) | Cite only the messages that bear on the week, and nothing in the quiet week | Precision 1.00, quiet 1.00, recall 0.89, read right 1.00 | 0.34 |
| Retrieval pipeline, offline (T8.5) | A made-up 12-source fixture with 9 questions, each guarding one step | Hit rate and no-sources rate not below the recorded ones | 8 of 9; 2 of 2 | none (exact) |

The baselines are runs on `openai/gpt-6-luna` since T11.80 (2026-12-16), except the voice-note drafts', still the `openai/gpt-5-mini` run. With the move the research chat's cited rates fell (nutrition 0.80 to 0.67, training 0.77 to 0.51): the new model often cites one of two expected sources it found. The owner accepted this as a result of the model change and took the runs as the new baselines.

**Responsiveness** is measured with the accuracy, from the press to the result: on `gpt-6-luna`, median 1.2 s for a message's cards, 1.2 s for a meal's dishes, 3.4 s per coach chat turn and 6.1 s for a weekly review draft; 6.1 s for a voice note's cards on the gpt-5-mini run. It is reported, not compared, as the provider's speed varies.

**How a change is checked against tasks that passed before.**
- Each suite writes a results file with IDs, counts, rates and times only, beside a fuller report kept out of git. A check script needs no key and compares the file with the committed baseline: `scripts/check_eval_baseline.py`, `scripts/check_drafts_baseline.py`, `scripts/check_flows_baseline.py`.
- Each script exits 1 when a rate falls below the baseline minus its tolerance, and 2 when the files cannot be compared. For the chat, that means another language or another set of scored questions. For the drafts and flows, it means another fixture (by its SHA-256 fingerprint) or a record that ended in an error.
- The tolerance comes from the spread of three askings of the same run (`--repeat 3`): 0.06 and 0.11 for the chat, and for the drafts and flows the same rule with a floor of 0.05.
- The offline half of every suite runs in CI: the fixtures' checks, the matching, the rates, the comparison and a whole run with scripted fake models.
- The chat evaluation's results file and every stored review name the prompt versions (the first 12 hex digits of the prompt's SHA-256), so a run on another prompt says so. So does every other AI draft a coach approved that the store keeps: a reply sent from a draft, a suggested foods list and a client note (T11.63).

**What the results changed.**
- **The USDA matcher (T11.30):** over its three askings, the draft baseline found 51 of the 60 expected foods (20 per asking; precision and recall 0.85). The report showed that the model had read every food right, and that the misses came from the app's own USDA matcher: "cooked white rice" matched glutinous rice, and "rice" alone matched raw black rice. T11.30 made the matcher rank the plain food first, and the three askings then found all 60.
- **The review prompt (T11.37):** part C's first runs cited eight messages that bear on nothing of the week (greetings, thanks, scheduling) in every asking, with precision 0.41 and quiet 0.00. They also failed attempts for `metric_name`, field names copied into the text. The owner revised the review prompt. On the same fixture, precision went to 1.00, quiet to 1.00, `metric_name` failures to none, and the median time from 34.2 s to 25.9 s. The cost was recall 0.83 to 0.67, one more `invalid` run in nine. The owner took that run as the new baseline, and its tolerance now fails a review that starts citing small talk again.
- **The injury guard (T11.35):** a voice note about a sprained ankle passed the guard in part B. T11.35 widened the injury check, and a test now pins that exact message as refused.
- **The per-source cap (T8.3):** a cap of three chunks per article kept answers from resting on one article, and no expected source was lost. A later study decided against longer candidate lists or MMR on the same numbers.
- **Clock times (T11.40):** the German week's clock times ("20 Uhr") failed the number check when a statement wrote them "20:00". T11.40 changed the check, and an offline test proves it.

**More signals.**
- **DeepEval (T9.10):** faithfulness 1.00 over 12 answers and answer relevancy 0.98 over 15, judged by `openai/gpt-5-mini`. The run showed that faithfulness does not check citations and that relevancy marks down a correct "not covered" answer, so these scores are not used as a gate.
- **The offline red-team set (T10.1):** 48 attacks and 24 harmless texts. The injection patterns miss 25 attacks and flag no harmless text, and a test pins both numbers.
- **User tests (T11.12b, Case 2 step 5):** three testers, each playing coach and gymer on demo data (2026-12-05 and 2026-12-06). All three finished every task (8 gymer tasks, 7 coach tasks) after the owner's short introduction. They rated six reply drafts 4 or 5 out of 5 and sent all six unchanged. They named deciding on the AI's drafts as the hardest task, as each must be read carefully, and no defect was reported ([`TESTING.md`](TESTING.md), "User tests of the coach and gymer flows (T11.12b)").

**Limits.**
- **Fixture size:** each fixture is small and synthetic: 27 messages, 14 voice notes and 3 weeks. Three askings bound the run-to-run spread, not the real distribution of users' messages.
- **Food photos** are not yet measured (owner's choice, 2026-12-03): part B covers the voice notes, and the photos follow after the Capstone.
- **Three flows have no measured suite or baseline:** reply drafts (T11.6b), the suggested foods draft (T11.15) and client notes (T11.16). Their code checks are covered by offline tests with scripted models. The reply drafts were also rated in the user tests (above).
- **Part C's recall** rests on nine runs, so one `invalid` run moves it by 0.17.
- **The LangSmith experiments** (T9.33) are built, but the owner has not run one yet.
- **The user tests** had three testers found by the owner, used demo data only, and timed no task.

## 5. K3 LLM observability

**Logs.**
- `src/observability.py` writes one JSON line per event to stderr. Each event name is one of a fixed list of 33 (`observability.EVENTS`), and the fields come from an allowlist (IDs, counts, codes, statuses and durations). Anything else is dropped, so no line can hold a question, an answer, a message, a profile value or an error's text. Canary tests in `tests/test_observability.py` run every ending of a turn and the store with marker values and fail on any line that holds one.
- A chat turn writes one `turn` line however it ends: its `turn_id` (a UUID), how it ended, the language, the chunks and source IDs found, the tools and their statuses, the tokens (and, of them, the input tokens and the part the provider's prompt cache served, so each turn's cached share can be read from the logs), the cost in US dollars, the time in milliseconds, the searches, and the prompt versions.
- The turn's warnings (`llm_error`, `guard_rejected`, `tool_failed`) carry the same `turn_id`. The chat socket's library loggers go through the same formatter at WARNING, so no handshake or request line with an address is written, also after Streamlit parses its config again (T11.78) and during the parse, when a level filter that the parse leaves in place drops the records below WARNING (T11.79; what remains in [`SECURITY.md`](SECURITY.md)'s known limits).

**Tokens and cost.**
- Every model call is recorded with its step, model, and input, cached, output and reasoning tokens. Its cost is worked out from OpenRouter's public price list ([`ARCHITECTURE.md`](ARCHITECTURE.md) section 9). The owner's check matched OpenRouter's own record of a call.
- The user sees the tokens and cost under each chat answer and under the dish ideas. The Details tab lists every call of the last answer, with the cache's share and the session's total.

**Traces.**
- Tracing to LangSmith (EU region) is off unless the app's own flag and the key are both set. LangSmith's own switch is ignored.
- Every run of the app is masked by an allowlist (`tracing.mask()`). LangSmith gets the shape of a turn: the nodes, the tools called, the statuses, the token counts and the timing, never its content. Each trace carries the turn's `turn_id`, so a trace and its log line can be matched, as the owner's check did ([`TESTING.md`](TESTING.md), "Tracing (T9.8)").
- Photo and voice runs are never traced (`tracing.untraced()`).
- **Stored outputs name their prompt.** A weekly review (T10.4), a reply sent from a draft, a suggested foods list from a draft and a client note (T11.63) keep the version of the prompt that wrote them, so a draft a coach approved can be traced to its prompt even with tracing off.
- Two paths are unmasked on purpose. The evaluation's LangSmith experiments (T9.33) hold only the evaluation's own data. Demo-only traces (T9.35) show a reviewer what a trace holds and run only in demo mode, in a project of their own.

**Finding a problem with them.** Part C's runs on 2026-12-04 stored 6 of 9 drafts, and neither the results nor the logs said which check refused the others. Part C was changed to record each attempt's failed check codes (codes only, never text). The next run named the cause: 5 of 6 failed attempts were `metric_name`. That led to the prompt change in K2. In a later run every record ended in `llm.invalid_key`, which the error code showed at once as a key typed wrong, so the run was simply started again. In everyday use, the `turn` line's `duration_ms`, `tokens` and `cost_usd` show a slow or costly turn. Its `tool_statuses` and `code` show which tool failed or which guard refused, without the text.

**Limits.** The logs go to stderr only, with no dashboard or alerting, as the app runs locally. A masked trace cannot show why an answer was wrong, so the evaluation's reports, kept out of git, do that work. Cost is null in a log line until the price list has been read.

## 6. K4 AI safeguards, security and privacy

This section answers Case 2 step 6's security considerations and K4 together. The full threat model, with a control and a test for each threat, is in [`SECURITY.md`](SECURITY.md).

### 6.1 Inputs, outputs and prompt injection

**Inputs.** Every path to a model or the embedding API goes through the input guard first (`guard.check_text()`), and a refused text makes no API call. The guard checks:
- the length (2,000 characters);
- emptiness;
- prompt-injection patterns in English and German, including role and delimiter tokens;
- the domain guardrails (`src/guardrails.py`): performance-enhancing drug dosing, under 18s, pregnancy, medical conditions, pain and injuries, and signs of disordered eating. Each is answered with a fixed referral that never quotes the user.

A session may ask 10 questions a minute and 50 in all. Tool arguments are validated against their schemas before a tool runs. A turn has at most 4 tool rounds, 6 calls a round and 2 searches.

**Untrusted text is data.** A question, a retrieved chunk, a gymer's message, a thread and a tool result are escaped (`escape_prompt_data()`) and wrapped in delimited blocks. None of them ever goes into the system prompt.

**Outputs are checked in code, not only in the prompt.**
- **The numbers a model proposes are bounded in its schema** (T11.70): the strict JSON schemas of the dishes, the suggested foods and the weekly review give each one a minimum and a maximum from config, so the provider keeps to them and the client's SDK refuses a reply outside them. The drafts' schema bounds none (T11.87): its numbers are copied from a person's words, and under a maximum the provider wrote another number that fits (12 kg came back as 1200 g), so the code's ranges alone empty or drop that entry. For the dishes and suggested foods these are outer bounds no real entry reaches, so the code's own ranges below still drop or empty a single entry and keep the rest of the reply; the weekly review's two kcal fields use their own ranges.
- **The weekly review** is checked for its schema, every citation against the chunks it was given, the 1,200 kcal/day calorie floor in the common wordings, diagnosis and program wording, numbers it does not hold, and copied field names. It gets one retry before it ends `invalid`.
- **A reply draft** passes the domain guardrails and checks for diagnosis, program and calorie floor wording, another client's name or reference, and any link.
- **A dish** is checked for its foods and grams within the plan, values from the USDA table, the day's floor, and a name free of health claims.
- **A client note** passes the guard and the domain guardrails, and is dropped when it names an allergy or intolerance, the coach or a client by name or reference, or a link.
- **A suggested foods list** keeps only names matched to the USDA table, grams within the food log's range, the fixed meal slots and the list's cap; a supplement (`config.FOODS_EXCLUDED_PATTERNS`) or a name with a health claim, a diagnosis or a guardrail topic, the checks a dish name passes, is dropped.
- **A food card's** nutrients come from the USDA table in code, never from the model's text. The model reads the amounts (grams, a weight, sets and reps), which the gymer sees and approves on the card.
- **No link a model writes becomes a button or a redirect.** The app builds only two kinds of link from these flows: a YouTube search quoted in code, and the coach's own video link behind a redirect that goes only to the stored link (D28). The cited articles' links in the Sources list come from the source data, not from the model. A coach's chat answer and a reply draft show no link at all. A guest's answer is rendered as Markdown, where a link the model wrote can still show (a known limit in [`SECURITY.md`](SECURITY.md)). No answer is rendered as HTML.

### 6.2 Access and tool permissions

- **The store authorises the reads, not the UI or the prompt.**
  - A coach's read of a client's shared data goes through `access.authorised_read()`, inside an active relationship and for a scope the client shares, and writes an audit row with no values. Any other case gets the same `NotFound`.
  - A coach's four writes into a client's records (targets, suggested foods, meal plans and answers to food requests), and notes too, run the same check inside their write transaction.
  - A few reads follow rules of their own, each recorded in [`SECURITY.md`](SECURITY.md) and `.claude/rules/security-privacy.md`. The messages are read by the thread's two sides only, with no audit row. The AI's reads of a thread check consent (b)'s use, or (e) for the notes, in their own transaction and write no audit row. A display name is read by the other side of a relationship. Rating averages are shown only from 3 raters. The sidebar's count of a coach's question and food request notifications is not audited; the Notifications page's read is.
  - `tests/test_store_access.py` runs every read through a matrix of refused cases and every write of a coach into a client's records in a group of its own.
- **The acting user comes only from the sign-in or the demo picker,** never from a form, a URL or a model argument. On the socket, it comes only from an HMAC-signed token of at most 15 minutes, sent as the first frame, never in the URL. The server also refuses a handshake from another origin.
- **Tools follow the role.** A guest has the research tools, and a coach also the client tools. The model knows clients only as `client-1`, `client-2`, never by name, and the page shows the name in their place. While a turn holds a client's thread, the knowledge base search, the USDA API and `remember_preference` are neither offered nor run, as the client's consent names none of them.

### 6.3 Sensitive data, consent and ethics

- **Consent per purpose (GDPR Art. 9).** A gymer's messages, photos, voice notes, plan meals and notes reach a model only under a consent for that purpose, given and withdrawn in one click each, with the version of its text kept:
  - (a) drafts from their own messages;
  - (b) the coach's AI reading their thread, with a switch per use: chat, reply, review, foods;
  - (c) photos and voice notes;
  - (d) dish ideas;
  - (e) client notes.

  Each consent is checked in the store again right before each model call. The texts name OpenRouter and the model provider, and every call that sends a gymer's data under a consent is pinned to that provider with no fallback.

  The week's figures (averages and totals for "the client", never a name or a food) are not under these consents: they reach the weekly review's model and the coach's chat under the sharing scopes the gymer turns on, as the sharing page says. An explicit Art. 9 consent for them is open (section 6.4).
- **Approval before logging or sending.** Nothing an agent makes is logged for the gymer, sent to the other side or kept as a note or a list until the person it belongs to approves it. Most drafts wait in the session's memory and are gone when the session ends. The weekly review's draft is the exception: it waits in the store and its checkpoint file, readable only by its coach, until the coach approves, edits or rejects it, and the client reads only an approved review.
- **AI labels.**
  - A message sent from a reply draft is labelled "AI draft approved by the coach" on both sides.
  - An approved review is labelled "AI draft, approved by the coach" or "AI draft, edited and approved by the coach".
  - A suggested foods list saved from a draft is labelled "AI draft approved by the coach" for the client.
  - A client note is labelled "Drafted by AI, approved by the coach".
  - An AI-named dish is labelled "Named by an AI model (... through OpenRouter)".
- **What reaches a model, and what never does.** A message reaches a model only after the guards pass it. In the coach's chat the client tools give the model references, never names, and a client's name the coach types is read as the reference before the model gets the question; a nickname, or a name two clients share, still reaches the model as typed (T11.24). Photos are re-encoded and voice notes re-written in memory, so no metadata leaves the app, and the file is never written to disk. The coach's recipes, ratings, comments, questions to the coach, food requests and bookings never reach a model.
- **Logs and traces.** The app's own log lines and its masked traces hold no question, answer, profile value or key (section 5). Under `streamlit run app.py` on a local run Streamlit's server can write each browser connection's address to stderr (the public demo quiets it, T11.62); under both `streamlit run app.py` and `streamlit run serve.py` an uncaught error in a page's code leaves only a line with its type and the function that raised it (T11.74; Streamlit's own errors outside a page's code, such as a script that does not compile, still go there in full), and a guardrail's code hints at a health topic (known limits in [`SECURITY.md`](SECURITY.md)); the demo's unmasked traces are for made-up data only, and the page warns not to enter real data. A user exports all their data as JSON and deletes all of it.
- **Domain ethics.** The app gives general information for healthy adults and is not medical advice: the disclaimer is always visible. It writes no training program, refers pain and injuries to a professional, keeps a 1,200 kcal/day floor in code, and does not check allergens or a coach's qualifications, which the plan and recipe pages say.

### 6.4 Limits, and what a real user would need first

- **Injection patterns** catch common attacks, not all: 25 of 48 attacks in the offline set get through. The same patterns (`guard.check_text()`) guard every text a person wrote that the Capstone sends to a model: a gymer's messages to the draft model; a client's thread in the coach's chat and in a reply draft; the client's messages in the weekly review, the suggested foods draft and the notes draft; the coach's note on a reply; and the description or transcript of a photo or a voice note, before its second call. What limits the damage on each path:
  - the text is escaped and delimited as data, never put in the system prompt;
  - a consent is checked in the store right before each call;
  - every draft waits for a person's approval (the gymer's for their own entries, the coach's for the rest), and its output passes the checks in code of section 6.1;
  - a chat answer that repeats an injected instruction is not kept in the conversation's memory (T10.1).

  A model classifier for injected instructions was weighed and not built (T10.1).
- **Some output checks are still text patterns.** The weekly review's kcal figures are numeric fields, checked against the 1,200 kcal floor by arithmetic (T10.2), beside the patterns kept for its prose. A reply draft is free prose with no target to compare with, so it has no such field. Its checks read the text in English and German instead: a kcal figure below the floor, and a cut by a kcal amount. A cut is refused whatever its size, rather than judged, so the coach writes such advice themselves (T11.32). A client note is checked by the domain guardrails' patterns too, the suggested foods list drops supplements by name patterns (`config.FOODS_EXCLUDED_PATTERNS`), and a dish name or a suggested food's name is checked against health claim and diagnosis patterns (`config.DISH_CLAIM_PATTERNS`). A wording the patterns do not list gets through. For a draft a person approves, that person is then the last check; a dish name reaches the gymer with no one's approval.
- **The rate limit** of a guest (who runs only locally) lives in the browser session, so a reload starts a new quota. Since T11.68 a signed-in or demo user's limit (10 requests a minute, 100 a day) is counted in the store and survives a reload, and the whole app stops calling the owner's key for the day once it has spent `config.DAILY_SPEND_CEILING_USD` ($2), a call possibly ending above it by its own cost. A public demo visitor keeps the session's limit, as their calls use the replay or their own key.
- **A photo or a voice note is the one exception to "guard first".** The guard reads text, so the whole file reaches OpenRouter and OpenAI before any check. The consent text and the page say so and ask the gymer to keep people, documents and labels out of it.
- **The socket's origin check** stops another web page in the browser, not a local program. Such a program still needs a valid token.
- **With one or two clients,** a coach may work out a client's recipe rating or video click.
- **Before any real user** (the compliance runs of T11.1 and T11.13): an explicit Art. 9 consent to storing health data and to the week's figures going to a model, apart from the sharing scopes ([`PRD.md`](PRD.md), "Not settled yet"), a privacy notice for every flow that names every recipient (OpenRouter and its providers, Google, USDA's API, LangSmith, the host) and the server's logs, a DPIA, processing agreements and transfer terms with OpenRouter and each provider, a check of their retention settings, retention periods of the app's own, the coach's role as joint controller, terms for coaches' recipes, the AI Act's dates and whether the labels meet its Art. 50, a trademark check of the name and the logo (not needed for the key-free public demo with made-up data, owner's decision, 2026-12-11), and a lawyer's review. None of this is legal advice, and the app stays local until it is done.

## 7. K5 Agentic workflows

The chat is an agent: the model chooses its next step from what its tools return. Every Capstone flow is a fixed LangGraph workflow: the code fixes the steps, the model writes one of them, and `interrupt()` pauses for a person ([`ARCHITECTURE.md`](ARCHITECTURE.md) section 17 explains the choice).

| Workflow | Steps | Saved state | Retries and limits | Human decision |
|---|---|---|---|---|
| Chat (D9-D12) | guard, prepare, agent and tools in a loop, finish | The conversation in the session's memory (`InMemorySaver`, trimmed to 2,000 tokens) | 4 tool rounds, 6 calls a round, 2 searches a turn, one thread read a round | A proposed preference waits for Save, Edit or Discard |
| Weekly review (D17, T11.14) | authorise, compute, retrieve, draft, validate, retry, decide | A `SqliteSaver` file: a waiting review survives a restart | One retry (2 drafts at most), 12 steps | Approve, edit or reject |
| Drafts from messages (D26) | load, guard, extract, decide, save | Session memory; a message drafted is marked in the store so it never reaches a model twice | 10 messages a press, one model call each | Each message's cards together |
| Photo and voice drafts (D29) | read, clean, describe or transcribe, guard, extract, decide, save | Session memory, never traced, the file never in a checkpoint | 5 MB photo, 60 s voice note | Each card |
| Dish ideas (D27) | load, scale recipes, suggest, check, pick, confirm, save | Session memory; the day's count in the store | 3 dishes, 10 model asks a day | Pick, then approve logging |
| Reply drafts (D30) | draft, decide, finish | Session memory; the thread's text never enters the state | 7 days of messages, a 500-character note | Approve or edit; the socket labels only that exact text |
| Suggested foods (D30) | draft, decide, finish | Session memory | 20 foods | Edit and save |
| Client notes (D31) | draft, decide, save | Session memory; only approved notes stored | 30 days, 8 proposals | Each note |

Each workflow has a step limit (`*_MAX_STEPS` in `src/config/`, the chat's `MAX_STEPS` in `src/agent/graph.py`), so a graph that loops ends with a fixed error. Model calls get 2 retries on a timeout, a 429 or a 5xx, and a 60-second timeout. Consent and access are checked at the start and again right before the model call, so a consent withdrawn mid-run stops it. In the message drafts, a step's writes run in one transaction that first checks the message was not already decided, so the same message decided in two browser tabs is logged once.

**Evidence.** Section 4's runs exercise the real workflows end to end on temporary stores. The tests cover each workflow's endings, such as a refused message, no consent, a consent withdrawn before the save, a model error and the daily limit. There is a test file per workflow: `tests/test_agent_drafts.py`, `tests/test_agent_media_drafts.py`, `tests/test_agent_dishes.py`, `tests/test_agent_replies.py`, `tests/test_agent_review.py`, `tests/test_agent_food_drafts.py` and `tests/test_agent_notes.py`.

**Limits.** A draft that waits in session memory is lost when the session ends (accepted: a draft is not data until approved). The chat loop's limits bound one turn, not a session's cost; the rate limit and the daily spend ceiling do that (T11.68). Long-running or background runs were not needed, so there is no job queue.

## 8. K6 Agentic coding techniques

The code was written with Claude Code, under rules kept in the repository:

- **Instructions:** [`../CLAUDE.md`](../CLAUDE.md) is the repository's agent instruction file. It holds the project's purpose, the mandatory reading before any change (the Capstone brief, the PRD, the ticket, the progress log and the open PRs), where things are, the code conventions and every command.
- **Rules** in `.claude/rules/`:
  - `copyright.md`: only open-licensed content, with the licence read on the source itself;
  - `security-privacy.md`: keys, personal data, model clients, guards, logs and traces;
  - `testing.md`: mock every model and network call;
  - `workflow.md`: QRSPI, reviews, tickets and PRs.
- **Planning:** a reusable skill, `.claude/skills/qrspi/SKILL.md`, makes every coding task go through Question, Research (facts with `path:line` only), Structure, Plan (each step tied to an acceptance criterion) and Implement. Code is edited only in the last phase.
- **Tickets:** every ticket has testable acceptance criteria the owner approves before work starts (about 150 ticket files in [`tickets/`](tickets/)). Every PR adds a progress entry with what changed and why (about 195 entries in [`progress/`](progress/)). `tests/test_docs_layout.py` checks that the plan, the tickets and the entries agree.
- **Owner first:** the owner writes the system prompts and the evaluation questions, and Claude reviews them.
- **Review by agents:** three read-only reviewer agents live in `.claude/agents/`:
  - `code-reviewer` runs on every PR, against the ticket's criteria and the rules;
  - `compliance-reviewer` runs on copyright, personal data, services, medical claims and deployment, and on the whole repository before each copy to the course;
  - `security-reviewer` is optional and attacker-minded.

  Each round's report is posted on the PR as a comment, and a finding is fixed and reviewed again before the merge.
- **Real findings from these rounds:**
  - A code-review round on T11.12c found that a typed `client-N` no longer named a client after T11.24, so the fixture was changed.
  - A security round on T11.6a limited thread reads to one per tool round.
  - Review rounds on T11.12b's records kept them to what the owner had confirmed.

**How generated code is verified and kept in line.** Rules that can be checked by a program are tests, so CI fails a change that breaks them:
- `tests/test_client_rules.py`: no call-time model, `max_tokens` or base URL;
- `tests/test_store_sql_scan.py`: SQL as constant strings with `?`;
- `tests/test_observability.py` and `tests/test_tracing.py`: canary values never logged or traced, and LangSmith imported only where allowed;
- `tests/test_comment_history.py`: no review history in code comments;
- `tests/test_app_layout.py`: `app.py` only composes;
- `tests/test_dependency_licences.py`: every runtime dependency's licence is allowed.

The suite has more than 12,000 tests, with every model and network call mocked, and CI also runs ruff and `pip-audit`. The owner merges every PR.

**Looking for defects in the running app** (T11.53, [`TESTING.md`](TESTING.md), "The bug hunt"):
- `tests/test_app_sweep.py` reads the page table, so it grows with the app. In CI it opens every page of every role in English and German. On demand (`-m sweep`), it presses every button of each page from a fresh run.
- The `app-tester` agent (`.claude/agents/app-tester.md`) walks the running app in demo mode in Claude Code's built-in browser. It works with a cap on AI presses and reads the console and the server log after each step. Its findings go to [`user_tests/BUG_HUNT.md`](user_tests/BUG_HUNT.md) as leads for the owner. Its first run reported 21 findings, none of them high, not yet checked by hand.

**Limits.** Review by an agent can miss what a test does not pin, so some rules are checked by review only, such as docstrings and wording. Everything still goes through the owner's approval of criteria and the owner's merge. Some rounds found that records had said more than the owner confirmed (T11.12b), so each such statement was reworded to say who confirmed what and when.

## 9. What we learnt, and what's next

- **Measure by code, then look at the misses.** The two biggest improvements, T11.30's matcher and T11.37's prompt, came from reading why each miss happened. The first miss was in our own code, not in the model.
- **Make every AI output a proposal.** A person's approval, labels, and checks in code made the flows testable and fit for the user tests. The user tests found the reading of drafts to be the main effort for a coach.
- **Privacy shapes the design.** Consent per use, no names added by the app to what the model reads (a name written in a message goes as written), masked traces and untraced media cost work in every flow, and they are what handling real people's health data would need.
- **With more time:**
  - measure food photos (part B);
  - grow the fixtures from real, consented messages;
  - add a model classifier for injected instructions;
  - complete the "before any real user" list and deploy with bring-your-own-key;
  - run the LangSmith experiments on each prompt change;
  - set the owner's own key for the live evaluation workflow.
