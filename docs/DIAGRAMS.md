# Diagrams

Eight drawings of how the app works, drawn by hand from [`ARCHITECTURE.md`](ARCHITECTURE.md), whose text is the full description and wins where the two differ: the whole app, one knowledge base search, the tool-calling loop and the store's sharing (T1.16, Sprint 3; the first and the last redrawn for the Capstone in T11.45), then the Capstone's real-time messages, a gymer's drafts, a coach's reply draft and a UML class diagram of the store's main tables (T11.45). The graphs LangGraph draws from the code itself (the chat turn, the conversation, the weekly review) stay in [`ARCHITECTURE.md`](ARCHITECTURE.md), sections 2 and 16, where tests keep them equal to the code. The numbers and model names below come from `src/config/` (and the article counts from `data/sources.json`), the tables of diagram 8 from the store's migrations, and `tests/test_docs_layout.py` fails when they change there and not here.

**Colours** (the same in every diagram, each drawn on a dark panel of its own so it reads in GitHub's light and dark themes): green border, the app's own UI and store, and what the user gets back; amber, a check that can stop the flow; dark green, a step that calls a model; purple, the data searched or read; red, a refusal; dashed, the external model provider. The class diagram draws every table as a dark box.

## 1. The whole app

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "primaryColor": "#1c2128", "primaryBorderColor": "#3d444d", "primaryTextColor": "#e6edf3", "textColor": "#c9d1d9", "lineColor": "#8b949e", "edgeLabelBackground": "#0d1117", "clusterBkg": "#161b22", "clusterBorder": "#30363d", "titleColor": "#e6edf3"}}}%%
flowchart LR
    subgraph canvas [" "]
        direction LR
        G[Guest]:::user --> UI
        C[Coach]:::user --> UI
        Y[Gymer]:::user --> UI
        UI["<b>Streamlit UI</b> · streamlit run serve.py<br/>pages per role, st.navigation<br/>app.py composes, views/ draws"]:::ui
        UI <-- "signed token,<br/>first frame" --> WS["<b>1 · Chat socket</b> /realtime/ws<br/>FastAPI on Streamlit's own server<br/>stores and pushes messages, runs no model"]:::ui
        subgraph ai ["AI parts, each in LangGraph"]
            direction TB
            GU["<b>2 · Input guard</b><br/>+ domain guardrails<br/>before every model call<br/>on text a person typed"]:::guard
            AG["<b>3 · Chat agent</b> (coach, guest)<br/>ReAct loop<br/>at most 4 tool rounds + 1 answer call"]:::agent
            TL["<b>Tools</b><br/>search_knowledge_base<br/>TDEE · macros · food · meal plan<br/>coach: clients · client week · thread ·<br/>client notes · remember"]:::tool
            CW["<b>4 · Coach's workflows</b> (fixed)<br/>weekly review · reply draft ·<br/>client notes · suggested foods"]:::agent
            GW["<b>5 · Gymer's workflows</b> (fixed)<br/>entries from a message, a photo or a voice note ·<br/>dish suggestions, at most 10 a day"]:::agent
            CG{{"<b>6 · Checked in the store</b><br/>the scopes, when the figures are read,<br/>and, for messages, files or plans,<br/>the Art. 9 consent (a)-(e) right before each call;<br/>typed text and the text read from a file<br/>through the guards (a photo or voice file goes first, diagram 6)"}}:::guard
            HL["<b>A person decides</b><br/>interrupt(): approve, edit or reject,<br/>only an approved draft is saved or sent"]:::ui
            GU --> AG
            AG <--> TL
            CW --> CG
            GW --> CG
            CG --> HL
        end
        subgraph data ["Data"]
            direction TB
            KB[("<b>Chroma + BM25</b><br/>30 CC BY articles<br/>+ 1 correction notice")]:::data
            USDA[("<b>USDA FoodData Central</b><br/>table, optional API (CC0)")]:::data
            ST[("<b>7 · SQLite store</b> (WAL)<br/>accounts, logs, sharing by scope, messages,<br/>consents, recipes, reviews, audit,<br/>access checked in the store")]:::ui
        end
        UI --> GU
        UI -- "coach presses a button" --> CW
        UI -- "gymer presses a button" --> GW
        TL --> KB
        TL --> USDA
        TL -- "client tools" --> ST
        HL --> ST
        WS <--> ST
        UI <-- "pages read and write:<br/>logs, sharing, recipes, bookings" --> ST
        OR["<b>OpenRouter</b><br/>chat, reply drafts and review: openai/gpt-6-luna<br/>message drafts: openai/gpt-6-luna<br/>photo: openai/gpt-6-luna<br/>voice: openai/gpt-audio-mini<br/>dishes: openai/gpt-6-luna<br/>client notes: openai/gpt-6-luna<br/>suggested foods: openai/gpt-6-luna<br/>query translation: openai/gpt-6-luna<br/>embeddings: qwen/qwen3-embedding-8b"]:::ext
        AG -.-> OR
        TL -.-> OR
        CG -.-> OR
    end
    style canvas fill:#0d1117,stroke:#30363d
    classDef user fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef ui fill:#10241c,stroke:#5cc9a0,stroke-width:2px,color:#e6edf3
    classDef guard fill:#3a2c08,stroke:#d4a72c,stroke-width:2px,color:#f2cc60
    classDef agent fill:#0f2a1f,stroke:#0f2a1f,color:#e6edf3
    classDef tool fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef data fill:#2b2547,stroke:#a594f9,stroke-width:2px,color:#e6edf3
    classDef ext fill:#0d1117,stroke:#8b949e,stroke-dasharray:5 5,color:#e6edf3
```

- A gymer has no free chat with the AI. They log food, weight and workouts by hand, talk with their coach in real time (diagram 5), and may press a button to have their own messages, a photo or a voice note turned into draft entries, or to get dish suggestions for a meal of the coach's plan (diagram 6). A coach's AI reads a client's figures within the scopes the client shares; beyond them, each AI use of a gymer's messages, files or plan has its own Art. 9 consent, given and withdrawn by the gymer: (a) drafts from their messages, (b) their coach's AI reading the thread, with a switch per use (chat, reply, review, foods), (c) a photo or a voice note, (d) dish suggestions, (e) client notes.
- A coach's AI reads a client's week only within the scopes the client shares, and the thread only with consent (b)'s use on and an active relationship (diagram 4). Every draft, the coach's (a weekly review, a reply, a client note, a suggested foods list) and the gymer's (log entries, a dish), waits for a person's decision before anything is saved or sent (diagram 7 for a reply).
- Dotted lines are paid calls through OpenRouter: the chat model, query translation and embeddings inside a search, the review's evidence search and draft, and the workflows' calls. Every call that may carry a gymer's messages, file or plan is pinned to the provider its consent's text names (OpenAI, no fallback), and since T11.80 every other chat model call is pinned to OpenAI too (`config.CHAT_PROVIDERS`). The chat socket runs no model: a message reaches a model only when a person presses a button.

## 2. One knowledge base search (RAG)

The index is built once, offline; then every `search_knowledge_base` call (at most 2 a turn) runs the lower part on the query the model wrote:

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "primaryColor": "#1c2128", "primaryBorderColor": "#3d444d", "primaryTextColor": "#e6edf3", "textColor": "#c9d1d9", "lineColor": "#8b949e", "edgeLabelBackground": "#0d1117", "clusterBkg": "#161b22", "clusterBorder": "#30363d", "titleColor": "#e6edf3"}}}%%
flowchart TB
    subgraph canvas [" "]
        direction TB
        subgraph build ["Built once (download_sources.py, then build_index.py)"]
            direction LR
            M["data/sources.json<br/>approved sources"]:::tool --> DL["download_sources.py<br/>Europe PMC REST API;<br/>licence, DOI and authors checked"]:::guard
            DL --> X[("data/raw/<br/>JATS XML")]:::data
            X --> P["ingest.py<br/>text only: no figures,<br/>tables or references"]:::tool
            P --> CK["chunks of about 1,000 characters<br/>within one section,<br/>with source metadata"]:::tool
            CK --> E["embed<br/>qwen/qwen3-embedding-8b"]:::agent
            E --> IDX[("Chroma index<br/>cosine distance")]:::data
        end
        subgraph search ["One search, on the query the model wrote"]
            direction TB
            Q["query, 1-500 characters"]:::user --> QT["query translation (openai/gpt-6-luna)<br/>3 rewrites + filters:<br/>topics, min_year, evidence tier"]:::agent
            QT --> VS["vector search for the query<br/>and each rewrite, top 6 each,<br/>same metadata filter"]:::tool
            VS --> GATE{"query's own nearest chunk<br/>within distance 0.62?"}:::guard
            GATE -- "no (after a looser-filter retry)" --> NS["no excerpt close enough<br/>(the turn may end: not covered)"]:::deny
            GATE -- yes --> BM["BM25 keyword search<br/>on the filtered chunks"]:::tool
            BM --> RRF["Reciprocal Rank Fusion<br/>score 1 / (60 + rank), top 6<br/>at most 3 chunks per article<br/>while other articles are left"]:::tool
            VS --> RRF
            RRF --> OUT["#lt;sources#gt; block, labels S1, S2, ...<br/>back to the model as a tool message"]:::ui
        end
        build -. "the index is searched" .-> search
    end
    style canvas fill:#0d1117,stroke:#30363d
    classDef user fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef ui fill:#10241c,stroke:#5cc9a0,stroke-width:2px,color:#e6edf3
    classDef guard fill:#3a2c08,stroke:#d4a72c,stroke-width:2px,color:#f2cc60
    classDef agent fill:#0f2a1f,stroke:#0f2a1f,color:#e6edf3
    classDef tool fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef data fill:#2b2547,stroke:#a594f9,stroke-width:2px,color:#e6edf3
    classDef deny fill:#3b1219,stroke:#f47067,stroke-width:2px,color:#ffd8d3
```

- When nothing passes the filter, both searches run once more with a looser one; a training-only or nutrition-only question stays within its own domain's sources.
- The model cites the labels as `[S1]`; the app shows one card per cited article with its licence and link.

## 3. The tool-calling loop (one chat turn)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "actorBkg": "#10241c", "actorBorder": "#5cc9a0", "actorTextColor": "#e6edf3", "actorLineColor": "#3d444d", "signalColor": "#8b949e", "signalTextColor": "#e6edf3", "labelBoxBkgColor": "#3a2c08", "labelBoxBorderColor": "#d4a72c", "labelTextColor": "#f2cc60", "loopTextColor": "#f2cc60", "noteBkgColor": "#2b2547", "noteBorderColor": "#a594f9", "noteTextColor": "#e6edf3", "activationBkgColor": "#1c2128", "activationBorderColor": "#3d444d"}}}%%
sequenceDiagram
    actor U as User
    participant UI as Streamlit
    participant G as guard
    participant P as plan
    participant A as agent (chat model)
    participant T as tools (ToolNode)
    rect rgb(13, 17, 23)
    U->>UI: question
    UI->>G: raw text
    alt rejected: too long, injection, guardrail, rate limit
        G-->>UI: fixed message, no API call
    else accepted
        G->>P: question in #lt;user_input#gt;
        Note over P: query plan (openai/gpt-6-luna):<br/>its topics give the domain
        P->>A: system prompt, recent history, question,<br/>the tools of the conversation's domain
        loop until a reply has no tool calls, at most 4 rounds
            A->>T: tool calls (name + JSON arguments)
            Note over T: round limits, then each call's<br/>arguments checked against its schema,<br/>calls run one at a time
            T-->>A: results as tool messages (JSON or #lt;sources#gt;, escaped)
        end
        opt after 4 rounds
            A->>A: one last call with tools off
        end
        opt any domain but nutrition alone
            Note over A: no streaming, and a day-by-day or weekday<br/>schedule is replaced by the fixed sentence
        end
        A-->>UI: answer with [S#] citations, shown only with a basis
    end
    UI-->>U: answer, sources, tool results, tokens and cost
    end
```

- A basis is a search that found a close chunk, or a tool result; without one the user gets the fixed "not covered" message.
- The plan (T10.5) reads the question's domain from its topics. A conversation whose questions the model still sees are all training is not offered the four nutrition tools; any other keeps every tool. Every answer but a nutrition one is checked for a written schedule before it is shown.
- A coach's `remember_preference` writes nothing: the turn ends with the proposal, then the conversation graph pauses (`interrupt()`) until the coach saves it (edited or not) or discards it.

## 4. The store and who may read what

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "primaryColor": "#1c2128", "primaryBorderColor": "#3d444d", "primaryTextColor": "#e6edf3", "textColor": "#c9d1d9", "lineColor": "#8b949e", "edgeLabelBackground": "#0d1117", "clusterBkg": "#0d1117", "clusterBorder": "#30363d"}}}%%
flowchart TB
    subgraph canvas [" "]
        GY[Gymer]:::user -- "accepts a coach's code<br/>(single use, hashed, expires)" --> REL[("coach_clients<br/>active or ended")]:::data
        GY -- "shares or stops sharing<br/>body · nutrition · training" --> CON[("consents<br/>scope, granted_at, revoked_at")]:::data
        REL --> V{{"open_shares view<br/>relationship active<br/>and scope not revoked"}}:::guard
        CON --> V
        CO["Coach: Clients, Client week,<br/>weekly review, client tools"]:::user -- "read client X, scope S" --> AR["<b>access.authorised_read()</b><br/>a coach? a row in open_shares?"]:::ui
        AR --> V
        AR -- yes --> D[("client X's records<br/>of scope S")]:::data
        AR -- yes --> AU[("audit_log: read<br/>who, whose, what; no values")]:::data
        AR -- no --> NF["NotFound<br/>(the same answer for every refusal)"]:::deny
        GY -- "gives or withdraws (a)-(e);<br/>(b) one switch per use" --> AIC[("ai_consents<br/>purpose, use, text version,<br/>given_at, withdrawn_at")]:::data
        CO -- "coach's AI reads the thread<br/>chat · reply · review · foods" --> TR["<b>the store's AI read of the thread</b><br/>thread_for_coach_ai(): chat, reply<br/>client_messages_for_coach_ai(): review, foods<br/>relationship active? (b)'s use on,<br/>under the current text?"]:::guard
        REL --> TR
        AIC --> TR
        TR -- yes --> MSG[("the thread's messages<br/>(review, foods: the client's own only),<br/>each through the guards before the model")]:::data
        TR -- no --> NF
        CO -- "client notes" --> NT["<b>client notes read</b><br/>relationship active? (e) open,<br/>under the current text? audited"]:::guard
        REL --> NT
        AIC --> NT
        NT -- no --> NF
        SIDES["Coach and gymer<br/>(the two sides)"]:::user -- "read and write their thread:<br/>by the relationship itself, not audited" --> MSG
    end
    style canvas fill:#0d1117,stroke:#30363d
    classDef user fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef ui fill:#10241c,stroke:#5cc9a0,stroke-width:2px,color:#e6edf3
    classDef guard fill:#3a2c08,stroke:#d4a72c,stroke-width:2px,color:#f2cc60
    classDef data fill:#2b2547,stroke:#a594f9,stroke-width:2px,color:#e6edf3
    classDef deny fill:#3b1219,stroke:#f47067,stroke-width:2px,color:#ffd8d3
```

| Scope | What it shares |
|---|---|
| body | weights, profile entries |
| nutrition | the food log, targets, the coach's reviews, the coach's suggested foods, the coach's meal plan, the gymer's requests for a food the table lacks, the gymer's comments on the coach's recipes |
| training | workouts |
| (never) | preferences |
| (by consent, not scope) | the thread to the coach's AI (b), the coach's notes about the client (e) |

- The rule is written once, as the `open_shares` view; every read of another user's data goes through `access.authorised_read()`, in the store, never only in the UI or a prompt. The documented exceptions: the other side's display name (checked against the relationship, not audited); the sidebar's count and the toasts of a coach's client questions and food requests (T11.21), checked like a read but with no audit row (the Notifications page audits it); the thread between a coach and a client (T11.3, read by its two sides, not audited), and the coach's AI's read of it (T11.6a, with consent (b)'s use on and an active relationship, checked in the read's own transaction, not audited); the bookings (T11.39, read and acted on by their two sides, a coach's free times by the coach and their current clients, not audited); and a coach's recipes (T11.8, read by the coach's current clients) with their ratings, which the coach and, from T11.29, the coach's current clients see only as an average and a count over the clients who share nutrition, from a minimum number of them, not audited ([`ARCHITECTURE.md`](ARCHITECTURE.md), section 16).
- There are five writes into a client's records. Four need the nutrition scope: a coach's nutrition target, from T9.34 a coach's list of suggested foods, from T11.7 a coach's meal plan and, from T11.21, a coach's answer to a client's request for a food. The fifth, from T11.16, a coach's note about a client, needs an active relationship and the client's consent (e) instead. The check runs inside each write, with the audit row `target_set`, `suggestions_set`, `meal_plan_set`, `food_request_answered` or `note_set`.
- A consent is withdrawn by setting `withdrawn_at` once, and giving it again adds a row; (b) and (e) belong to one relationship and end with it.
- Each signed-in user can export or delete all their own data (My data).

## 5. Real-time messages between a coach and a client

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "actorBkg": "#10241c", "actorBorder": "#5cc9a0", "actorTextColor": "#e6edf3", "actorLineColor": "#3d444d", "signalColor": "#8b949e", "signalTextColor": "#e6edf3", "labelBoxBkgColor": "#3a2c08", "labelBoxBorderColor": "#d4a72c", "labelTextColor": "#f2cc60", "loopTextColor": "#f2cc60", "noteBkgColor": "#2b2547", "noteBorderColor": "#a594f9", "noteTextColor": "#e6edf3", "activationBkgColor": "#1c2128", "activationBorderColor": "#3d444d"}}}%%
sequenceDiagram
    actor U as Coach or gymer
    participant P as Messages page (st.fragment)
    participant B as browser component
    participant S as chat socket
    participant D as store (messages.py)
    actor O as the other side's open page
    rect rgb(13, 17, 23)
    U->>P: opens a thread
    P->>D: read the thread (a side of it?)
    Note over P: mint a token: keyed user ID, thread,<br/>expiry, 15 minutes, HMAC-SHA256
    P->>B: the token in the component's data only<br/>(never a URL, a cookie or storage)
    B->>S: open /realtime/ws on the page's own origin
    alt Origin not allowed, or a query string
        S-->>B: handshake refused
    else accepted
        B->>S: first frame: auth, token, after_id
        Note over S: signature and expiry checked,<br/>the user a side of the token's thread
        S->>D: list_messages(after_id)
        S-->>B: the messages missed, then ready
        U->>B: types a message
        B->>S: send
        S->>D: send_message(): a side of an active relationship?
        alt refused or the store busy
            S-->>B: error not_sent (never the reason)
        else stored
            S->>D: each open socket reads after its last ID<br/>(the recipient's access check)
            S-->>B: the message
            S-->>O: the message, or a notification<br/>when that page shows another thread
        end
        loop before the token expires
            B->>P: rerun the fragment only, a new token
            B->>S: auth frame on the open socket
        end
    end
    end
```

- One process, one port: `streamlit run serve.py` mounts the chat app on Streamlit's own server; `streamlit run app.py` alone serves no socket, and the thread is then read-only and says so.
- The socket runs no model and nothing it does is traced; no log line holds a message, a token, a user, a thread or an address. A socket whose token expires unrenewed is closed; after a close it did not ask for, the component reconnects with a fresh token and catches up from its last ID, so no message is missed or shown twice.

## 6. A gymer's message, photo or voice note to a logged entry

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "primaryColor": "#1c2128", "primaryBorderColor": "#3d444d", "primaryTextColor": "#e6edf3", "textColor": "#c9d1d9", "lineColor": "#8b949e", "edgeLabelBackground": "#0d1117", "clusterBkg": "#0d1117", "clusterBorder": "#30363d"}}}%%
flowchart TB
    subgraph canvas [" "]
        direction TB
        M["the gymer's own new messages<br/>to their coach, at most 10 a press"]:::user --> CA{"consent (a)<br/>to the current text?"}:::guard
        F["a photo, JPEG or PNG, at most 5 MB,<br/>or a voice note recorded in the app,<br/>at most 60 seconds"]:::user --> CL["cleaned in memory: re-encoded from<br/>its pixels or samples alone,<br/>so no metadata or tag leaves the app"]:::guard
        CL --> CC{"consent (c)<br/>to the current text?"}:::guard
        CC -- yes --> DT["describe or transcribe: the owner's fixed<br/>instruction and the file only<br/>photo: openai/gpt-6-luna<br/>voice: openai/gpt-audio-mini"]:::agent
        CA -- yes --> GU{"input guard +<br/>domain guardrails"}:::guard
        DT -- "its text" --> GU
        CA -- no --> NO["nothing sent to a model"]:::deny
        CC -- no --> NO
        GU -- refused --> RF["no draft and no call for it<br/>(a message is marked finished,<br/>the run goes on with the next)"]:::deny
        GU -- passed --> EX["extract entries, structured output,<br/>consent checked again right before<br/>message drafts: openai/gpt-6-luna"]:::agent
        EX --> CODE["code: foods matched to the USDA table,<br/>nutrients computed, the diary's rules checked"]:::tool
        USDA[("USDA table<br/>(CC0)")]:::data --> CODE
        CODE --> CARD["cards: foods with grams,<br/>a weight, workout sets"]:::ui
        CARD --> HL{"interrupt(): the gymer approves,<br/>edits or rejects each card"}:::guard
        HL -- approved --> SV[("store: only the approved entries,<br/>and the message marked finished,<br/>in one transaction")]:::ui
        HL -- rejected --> NL["nothing logged"]:::deny
    end
    style canvas fill:#0d1117,stroke:#30363d
    classDef user fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef ui fill:#10241c,stroke:#5cc9a0,stroke-width:2px,color:#e6edf3
    classDef guard fill:#3a2c08,stroke:#d4a72c,stroke-width:2px,color:#f2cc60
    classDef agent fill:#0f2a1f,stroke:#0f2a1f,color:#e6edf3
    classDef tool fill:#1c2128,stroke:#3d444d,color:#e6edf3
    classDef data fill:#2b2547,stroke:#a594f9,stroke-width:2px,color:#e6edf3
    classDef deny fill:#3b1219,stroke:#f47067,stroke-width:2px,color:#ffd8d3
```

- Each run starts only when the gymer presses a button, never on a page load, a timer or a new message. It is a fixed LangGraph workflow (`src/agent/drafts.py`, `src/agent/media_drafts.py`): the model only reads and extracts; the matching, the numbers and the checks are code, and the run's state lives in the session's memory, so a draft not approved is never stored.
- The describe or transcribe call is the one model call that sends free content a person made before a guard checks it, as the guard reads text: a recorded exception, which consent (c)'s text and the page's warning explain. The file, its description or transcript and the cards are never written to disk, a log line or a trace (`tracing.untraced()`).
- Dish suggestions (consent (d)) follow the same shape: the foods of one meal of the coach's plan, recipes scaled in code, the model's dishes checked in code, then two pauses, the gymer's pick and the approval to log.

## 7. A coach's reply draft and its label

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "14px", "actorBkg": "#10241c", "actorBorder": "#5cc9a0", "actorTextColor": "#e6edf3", "actorLineColor": "#3d444d", "signalColor": "#8b949e", "signalTextColor": "#e6edf3", "labelBoxBkgColor": "#3a2c08", "labelBoxBorderColor": "#d4a72c", "labelTextColor": "#f2cc60", "loopTextColor": "#f2cc60", "noteBkgColor": "#2b2547", "noteBorderColor": "#a594f9", "noteTextColor": "#e6edf3", "activationBkgColor": "#1c2128", "activationBorderColor": "#3d444d"}}}%%
sequenceDiagram
    actor C as Coach
    participant P as Messages page
    participant W as reply workflow (LangGraph)
    participant D as store
    participant M as model (OpenRouter, OpenAI only)
    participant S as chat socket
    actor Y as Gymer
    rect rgb(13, 17, 23)
    C->>P: Draft a reply, with an optional note
    P->>W: start, the note through the guards
    W->>D: thread_for_coach_ai(): relationship active,<br/>(b)'s reply use on, the last 7 days
    alt no use, an ended relationship, or nothing to answer
        W-->>P: one neutral line, no model call
    else the thread is read
        Note over W: each message through the guards,<br/>a refused one left out and counted
        W->>D: the reply use checked again
        W->>M: the thread as data, one call, structured output
        M-->>W: the draft
        Note over W: check_reply(): no dose or cycle, no PED,<br/>no fasting, no diagnosis, no program,<br/>no kcal below the floor or cut by an amount,<br/>no other client, no link
        W-->>P: interrupt(): the draft as plain text, labelled AI-generated
        C->>P: approve, edit or discard
        P->>W: resume, an approved or edited text checked again
        Note over P: approval mark in memory: the text's SHA-256,<br/>valid for 120 seconds, never the text
        P->>S: the component sends the text as a send frame
        Note over S: the text's hash matches the mark?<br/>the mark is taken, so it labels once
        S->>D: send_message(), from_ai_draft only on a match
        S-->>Y: the message, labelled<br/>"AI draft approved by the coach"
    end
    end
```

- The workflow has no tools, so no other client's data can reach it, and the thread's text never enters the run's state; a draft not sent is never stored. While a client message the guards refused is still unanswered, no model is called and the coach is asked to answer it themself.
- Nothing the browser sends can set the label: a frame field, a URL or a form value never names it, and the store refuses the flag from anyone but the thread's coach. Both sides see the label, in English and German.

## 8. The store's main tables (UML class diagram)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Segoe UI, Inter, sans-serif", "fontSize": "13px", "primaryColor": "#1c2128", "primaryBorderColor": "#5cc9a0", "primaryTextColor": "#e6edf3", "secondaryColor": "#1c2128", "tertiaryColor": "#1c2128", "mainBkg": "#1c2128", "classText": "#e6edf3", "nodeBorder": "#5cc9a0", "lineColor": "#8b949e", "textColor": "#8b949e", "edgeLabelBackground": "#0d1117"}}}%%
classDiagram
    direction LR
    class users {
        id
        role
        display_name
    }
    class coach_clients {
        id
        coach_id
        client_id
        status
        accepted_at
        ended_at
    }
    class consents {
        relationship_id
        scope
        granted_at
        revoked_at
    }
    class ai_consents {
        user_id
        purpose
        relationship_id
        use
        text_version
        given_at
        withdrawn_at
    }
    class messages {
        relationship_id
        sender_id
        text
        created_at
        from_ai_draft
    }
    class message_drafts {
        message_id
    }
    class profile_entries {
        user_id
        height_cm
        age
        sex
        activity
        goal
    }
    class body_measurements {
        user_id
        weight_kg
        measured_on
    }
    class nutrition_targets {
        user_id
        kcal
        protein_g
        set_by
    }
    class meal_items {
        user_id
        consumed_on
        meal
        fdc_id
        grams
        kcal
        from_suggestion
        from_recipe
    }
    class workout_sessions {
        user_id
        performed_on
    }
    class exercise_sets {
        session_id
        reps
        weight_kg
    }
    class ai_reviews {
        client_id
        coach_id
        period_start
        draft
        final
        status
    }
    class review_questions {
        review_id
        author_id
        kind
        text
    }
    class meal_plans {
        client_id
        coach_id
    }
    class meal_plan_items {
        plan_id
        meal
        fdc_id
        grams
    }
    class recipes {
        coach_id
    }
    class recipe_versions {
        recipe_id
        name
        steps
        video_url
    }
    class recipe_ingredients {
        version_id
        fdc_id
        grams
    }
    class recipe_ratings {
        recipe_id
        client_id
        stars
    }
    class recipe_comments {
        recipe_id
        version_id
        client_id
        text
    }
    class food_requests {
        client_id
        coach_id
        consent_id
        name
        note
    }
    class client_notes {
        relationship_id
        coach_id
        client_id
        kind
        text
        replaces
    }
    class bookings {
        slot_id
        relationship_id
        coach_id
        client_id
    }
    class booking_slots {
        coach_id
        starts_at
        minutes
    }
    class audit_log {
        actor_id
        subject_id
        action
        resource_type
    }
    coach_clients --> users : coach_id, client_id
    coach_clients *-- consents : relationship_id
    ai_consents --> users : user_id
    ai_consents --> coach_clients : relationship_id, (b) and (e)
    coach_clients *-- messages : relationship_id
    messages *-- message_drafts : message_id
    users *-- profile_entries : user_id
    users *-- body_measurements : user_id
    users *-- nutrition_targets : user_id
    users *-- meal_items : user_id
    users *-- workout_sessions : user_id
    workout_sessions *-- exercise_sets : session_id
    ai_reviews --> users : coach_id, client_id
    ai_reviews *-- review_questions : review_id
    meal_plans --> users : coach_id, client_id
    meal_plans *-- meal_plan_items : plan_id
    users *-- recipes : coach_id
    recipes *-- recipe_versions : recipe_id
    recipe_versions *-- recipe_ingredients : version_id
    recipes *-- recipe_ratings : recipe_id
    recipes *-- recipe_comments : recipe_id
    food_requests --> consents : consent_id
    coach_clients *-- client_notes : relationship_id
    bookings --> coach_clients : relationship_id
    bookings --> booking_slots : slot_id
    users *-- booking_slots : coach_id
    audit_log --> users : actor_id, subject_id
```

- 26 of the store's 42 tables are drawn, each with the columns that say what a row is (most IDs and times left out). Not drawn: the review's evidence and scopes, the booking events, the suggested food lists and their items, the invitations and their attempts, the food requests' answers, the notification read marks, the preferences, the daily dish counts, the video clicks, the rate limit's day and minute rows and the app's spend per day (T11.68), the key's check value (T11.77) ([`ARCHITECTURE.md`](ARCHITECTURE.md), section 16).
- Each link is named by the foreign key column it stands for. A filled diamond marks a part that goes with its whole (deleted with it); an arrow points from a table to the one its column refers to. Every link is one to many, except a message's drafted mark (at most one per message). Foreign keys never cascade, so deleting a user's data (`my_data.delete_user_data()`) names every table. `meal_items.from_recipe` is a recipe's ID with no foreign key, kept when the coach deletes the recipe.
- The logged records (profile entries, weights, food, workouts, targets, plans, recipes) are never updated in place but added as new rows, so each keeps its history. A few rows do change: a relationship's end, a review's status at the coach's decision, a consent's or a free time's withdrawal, an invitation's use, a gymer's replaced recipe comment, the read marks, the daily code-attempt and dish counts, the rate limit's rows of a user's latest request day and minute, and the app's spend rows of earlier days (T11.68).
