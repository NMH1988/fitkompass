# FitKompass: the presentation outline

The outline of the Capstone talk (T11.13). It covers the brief's six points (`docs/BRIEF_CAPSTONE.md`, "Presentation"), framed as Situation, Complication and Resolution (SCR), and ends with one SMART goal. The SCR framing and the SMART goal are the owner's choice of 2026-11-19; the revised brief no longer asks for them. The talk runs ten minutes, with five minutes of questions, and the owner gives it.

`scripts/make_deck.py` builds the slide deck, `docs/presentation/FitKompass.pptx`, from this file. Each slide is a `## Slide` heading with three parts:
- **Show** is the text on the slide. On slide 3, each item after a lane's label (the gymer, the coach) is drawn as a card of its own.
- **Visual** names the image or chart it carries.
- **Say** is the speaker's notes.

Every number is the one recorded in `docs/TESTING.md` and `docs/REPORT.md`, except the problem slide's example week, which is an illustration and says so. Every screenshot shows demo mode with synthetic users only.

## Slide 1 · FitKompass: AI drafts, people decide
- **Point:** opening · **Time:** 0:30
- **Show:**
  - A coaching workspace where a coach and a gym client talk in real time
  - An AI agent turns their conversation into drafts that a person approves
  - Turing College AI Engineering Capstone, Case 2 (agent) with one multimodal tool (Case 4)
- **Visual:** logo
- **Say:** I built FitKompass, a workspace for a gym coach and their clients. The two talk in the app, and an AI agent turns that conversation into drafts that a person approves. In ten minutes I'll cover the problem, what I built, the data, how I measured it, what was hard, and what comes next.

## Slide 2 · The problem: the conversation lives outside the logs
- **Point:** 1, the problem · **Time:** 0:45
- **Show:**
  - **Situation:** a coach follows each client's nutrition and training through logs the client keeps
  - **Complication:** the real conversation happens in messengers; "had oats and two eggs" and "82.4 this morning" must be logged again by hand
  - So logs stay incomplete, and the coach retypes, summarises and answers the same things every week
  - This is the owner's working assumption from coaching, not a market study
- **Visual:** none (stat callout: "3 of 7 days logged")
- **Say:** The situation: a coach follows their clients through the food, weight and workout logs the clients keep. The complication: the actual talk happens in messengers. A client writes "had oats and two eggs" or "82.4 this morning", and someone has to type it into the log again. So logs stay incomplete, say three days of seven in a week, and feedback comes late. This is my working assumption from coaching, not a market study.

## Slide 3 · The resolution: messages in the app, drafts from an agent
- **Point:** 2, the solution · **Time:** 1:00
- **Show:**
  - **The gymer:** Entries drafted from their messages · Entries drafted from a meal photo or a voice note · Dish ideas for their coach's meal plan
  - **The coach:** Reply drafts · The weekly review · A suggested foods list · Client notes · A research chat that cites 31 open-access sources
  - A person approves every draft before it is logged or sent, and an approved AI text keeps its label
- **Visual:** flows (eight flows in two lanes, by who starts them, and the rule they share)
- **Say:** The resolution is to bring the conversation into the app and let an agent work on it. Each flow ends with a person's decision. The gymer approves every draft card before it is logged. The coach approves, edits or rejects every reply, review, list and note. What the AI wrote stays labelled once it is approved.

## Slide 4 · How it is built
- **Point:** 2, the solution · **Time:** 0:45
- **Show:**
  - Streamlit pages and a FastAPI WebSocket for real-time messages, in one process on one port
  - LangGraph: one ReAct agent (the chat) and seven fixed workflows that pause with `interrupt()` for a person
  - Retrieval: Chroma vectors and BM25 keywords, merged by Reciprocal Rank Fusion, with query translation
  - A SQLite store with constant SQL, one sharing rule and an audit log
  - Models through OpenRouter: gpt-5-mini, gpt-5-nano, gpt-audio-mini and qwen3-embedding-8b; the flows that send a gymer's data are pinned to one provider
- **Visual:** architecture (the parts and how they connect)
- **Say:** The chat is the one real agent: the model chooses its next tool from what the tools return. Every other flow is a fixed LangGraph workflow. The code fixes the steps, the model writes one of them, and the graph pauses for a person. The model reads the foods and amounts; the app matches each food to USDA's data, works out the nutrients in code and checks the grams.

## Slide 5 · The gymer: a message becomes a log entry
- **Point:** 2, the solution · **Time:** 1:15
- **Show:**
  - The gymer writes to their coach as usual
  - One press drafts cards: the food matched to the USDA table, the grams, the nutrients worked out in code
  - The same works from a meal photo or a voice note (the Case 4 tool)
  - Nothing is logged until the gymer approves each card
- **Visual:** screenshot of the gymer's draft cards
- **Say:** Here the gymer has written about breakfast. They press one button, and the agent drafts entries from their own messages. The model only reads the amounts. The app matches each food to USDA's data and works out the values, so the numbers can be checked. A photo or a voice note works the same way, after a consent of its own.

## Slide 6 · The coach: replies and the weekly review
- **Point:** 2, the solution · **Time:** 1:15
- **Show:**
  - A reply draft to the client's latest messages, which the coach approves or edits and sends labelled
  - The weekly review: observations from the week's figures, recommendations with citations, and what the client reported in their messages
  - Each AI read of a thread needs the client's consent for that use, checked right before the model call
- **Visual:** screenshot of the coach's reply draft
- **Say:** On the coach's side the agent drafts a reply to what the client just wrote. The coach sends it as it is or edits it, and the client sees that an AI drafted it. The weekly review now also says what the client reported, quoting only messages that bear on the week. Every one of these reads needs the client's consent for that use.

## Slide 7 · The data
- **Point:** 3, the data · **Time:** 0:45
- **Show:**
  - The knowledge base: 31 open-access CC BY sources (20 sports nutrition articles, 1 correction notice, 10 resistance training reviews), downloaded through the Europe PMC API and split into 2,302 chunks, each carrying its licence and citation
  - Foods: 11,643 foods from USDA FoodData Central (CC0), prepared into one table
  - Users' data stays in a local store; demos, tests and evaluations use synthetic data only
- **Visual:** none (three stat callouts: 31 sources, 2,302 chunks, 11,643 foods)
- **Say:** Only content anyone may reuse went in: 31 CC BY articles and USDA's CC0 food data. Every chunk carries its licence, so every answer can cite it. Users' data never goes into the index. It stays in the local store, and everything I show today is synthetic.

## Slide 8 · Evaluation: measured by code, against committed baselines
- **Point:** 4, evaluation · **Time:** 1:00
- **Show:**
  - Drafts from messages: food, weight and workout precision and recall 1.00 (27 messages, 4 to refuse)
  - Voice-note drafts: food precision and recall 0.91 (14 synthetic notes)
  - The coach chat's tool choice: recall 0.90, precision 1.00, the right client 18 of 18
  - The review's client statements: precision 1.00, quiet week 1.00, recall 0.67
  - The research chat: expected sources found 0.82 (English nutrition)
  - User tests: three testers, every task finished; six reply drafts rated 4 or 5 of 5
- **Visual:** chart of the baselines
- **Say:** Every core function has a fixture of hard cases, scoring by code, and a committed baseline with a tolerance from three askings. A check script needs no key and fails a run that drops below. Three testers then ran both roles on demo data and finished every task. The weakest number is the review's recall, which rests on nine runs.

## Slide 9 · The hardest problems
- **Point:** 5, challenges · **Time:** 1:00
- **Show:**
  - **The misses were ours:** the draft baseline found 51 of 60 foods. The model had read every food right; our USDA matcher picked glutinous rice for "cooked white rice". Fixing the matcher gave 60 of 60.
  - **The review cited small talk:** greetings and thanks were cited as what the client reported (precision 0.41). A revised prompt reached precision 1.00, at the cost of recall 0.83 to 0.67, a trade the owner chose.
  - **Privacy in every flow:** consent per use, no names added by the app to what the model reads (a name written in a message goes as written), masked traces and untraced media
- **Visual:** stat comparison (before and after)
- **Say:** The hardest part was knowing why things failed. When drafts missed foods, the reports showed the model was right and our own matcher was wrong. The review prompt had the opposite problem: it cited small talk, and fixing it cost some recall, which I chose knowingly. Privacy was the cost in every flow: each read of a thread checks consent right before the model call.

## Slide 10 · Safeguards, security and privacy
- **Point:** 5, challenges · **Time:** 0:45
- **Show:**
  - Every input passes the input guard and domain guardrails before any model call; the one exception (a photo or a voice note) is stated in the consent
  - Guardrails in code: a 1,200 kcal/day floor, adults only, no training programs, referral for pain, pregnancy and medical conditions
  - Every coach read of shared data is checked in the store, and audited, with a few recorded exceptions
  - The app's logs and its masked traces hold no question, answer or profile value; the app runs locally until a privacy notice, a DPIA and processing agreements exist
- **Visual:** none (icon rows)
- **Say:** The safety rules live in code, not only in the prompt. The calorie floor, the age limit and the referrals are checked before anything is shown. A coach reaches a client's data only through one sharing rule in the store, with a few recorded exceptions. The app stays local on purpose: real health data needs a privacy notice and a DPIA first.

## Slide 11 · What's next, and one SMART goal
- **Point:** 6, what's next · **Time:** 1:00
- **Show:**
  - **SMART goal:** by 2027-03-31, measure the food-photo drafts on 20 prepared synthetic meal photos, with food precision and recall each at least 0.85 over three askings, and commit the baseline with its tolerance
  - Grow the fixtures from real, consented messages
  - Add a model classifier for injected instructions
  - Finish the "before any real user" list, then deploy with bring-your-own-key
- **Visual:** none (the goal as a callout)
- **Say:** The one flow I could not measure in time is food photos, so that is my goal. By the end of March 2027 I'll measure 20 prepared meal photos with the same method as the voice notes, aiming for at least 0.85 precision and recall, the level of the first draft baseline, which the voice notes passed at 0.91, and commit the baseline. After that come real, consented data and a deployment where each visitor brings their own key. Thank you.
