# Target architecture: a TypeScript frontend on a Python API

**Status:** written 2026-12-14; the owner accepted the recommendations D33-D38 (section 12) the same day, and Epic 12 in `docs/IMPLEMENTATION_PLAN.md` plans the work (T12.1). T12.3 built the API's foundation (section 6.2's `src/api/` and `src/services/`, the error handler, section 7.3's headers on the API's answers, the API's logs without an address or a path, config read without `st.secrets`); the rest is not built yet. Where this document and `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md` or `.claude/rules/` differ, those describe the product and the app as it runs and win until the ticket that builds a part changes them.

**Serves:** Capstone (`docs/BRIEF_CAPSTONE.md`): Case 2 step 4 (the interface for live use: "Streamlit or another interface"), E1b (the UI and the interaction), E2b (application design), E3 and K4 (security and privacy), K1 (deployment); single tickets also serve Case 2 step 3, K3, K5 and E5 (each ticket names its own); Sprint 3 and Sprint 2: none. The work comes after the Capstone, at the owner's request (2026-12-14): the owner wants a UI framework better suited than Streamlit to a commercial product whose UI matters and which will grow, with a backend designed to match and strong security. It also answers the Capstone review's request (2026-12-14) to simplify the UI and separate the frontend from the backend, which T11.67 (added by PR NMH1988/fitkompass#222) planned as an in-process service layer.

**The owner's constraints (2026-12-14):** web first, mobile apps (iOS and Android) later, reusing as much as possible; the frontend in TypeScript, which the owner will learn; a commercial product meant to scale; this document in `docs/`.

**How it was made:** four research passes on 2026-12-14: frontend frameworks and libraries, the UI of successful coaching and health apps, backend architecture and security, and a survey of this repository. Facts about third-party projects (versions, licences, release dates) were checked that day from public pages; the ones marked **[verify]** could not be confirmed and must be checked on the project's own page before adoption, as copyright rule 9 asks for every dependency. T12.2 read the licences and terms on 2026-12-14 and settled every mark on a licence or terms (`docs/ARCHITECTURE.md` section 12.1; `docs/SOURCES.md`, "Services and CI tools (T12.2)"); the other marks stay for the tickets they belong to.

---

## 1. Summary

| Layer | Choice | Why, in one line |
|---|---|---|
| Web app | **React 19 + TypeScript, a single-page app built with Vite**, TanStack Router and TanStack Query | Behind a login, server rendering buys little and adds a second server to secure; the API stays the one place that authorises |
| Look and components | **Tailwind CSS v4 + shadcn/ui** (copied-in components on Base UI or Radix primitives), our own design tokens | The best UI quality and full control, all MIT |
| Charts, calendar, forms | Recharts (through shadcn charts), Schedule-X core or our own grid, React Hook Form + Zod | MIT; the premium calendar editions are excluded by licence |
| API client | Generated from FastAPI's OpenAPI with `@hey-api/openapi-ts` | One contract, typed end to end, checked in CI |
| Backend | **FastAPI, a modular monolith**, acting as the backend-for-frontend (BFF) | Reuses `src/` as it is; one process type to secure |
| Sign-in | OIDC (Google first) run by FastAPI with Authlib; **server-side sessions in an HttpOnly `__Host-` cookie**; CSRF header + Origin check | No token ever reaches JavaScript |
| Authorisation | Stays in `src/store/` (`access.authorised_read()`, `open_shares`), called through a service layer; Postgres Row-Level Security later as defence in depth | The rules already tested by the refused-cases matrix keep working |
| AI workflows | The same LangGraph graphs, run by the API; drafts behind a run registry; chat answers streamed over SSE | The human approval step becomes an API call |
| Real-time | The existing WebSocket server (`src/realtime/`), moved from Streamlit's process into the API | Its security model is already built and tested |
| Data | SQLite now; **PostgreSQL** before more than one server process | Many processes and replicas need a real database server |
| Mobile, later | **Expo (React Native)** in the same monorepo, sharing the API client, schemas, query hooks and translations | Native quality; the API is built for it from day one |

The runner-up for the web app is **Next.js** (App Router). It becomes the better choice only if public pages that need search ranking or fast first paint (a marketing site, public recipe pages) move inside the app; even then a separate static site is simpler. Section 3 gives the reasons.

---

## 2. What the current app gives us

From the repository survey (2026-12-14):

- **Most of the backend is already independent of Streamlit.** `src/` is about 42,000 lines in 156 files. Only two modules import Streamlit: `src/config/environment.py` (it reads `st.secrets`) and `src/realtime/server.py` (it reads Streamlit's port). The store (`src/store/`, 7,551 lines, 45 tables), the agent's graphs (`src/agent/`), the tools, retrieval, the guard and guardrails, i18n, observability and tracing all take plain values or a connection.
- **About 3,450 of the 4,560 tests test `src/` directly** and keep working. About 990 tests in 48 `tests/test_app_*.py` files use Streamlit's `AppTest`; they are replaced by API tests and browser tests page by page.
- **What has to move out of `views/` (11,857 lines)** into the backend:
  - the acting user: `views/account.py` (`identity()`, `acting_user_id()`, `resolve()`, `store_path()`);
  - the model and index clients and the public demo's seam: `views/resources.py` (`_client()`, `index()`, the visitor key, `session_store()`), today tied to Streamlit's session ID;
  - the AI workflows' runners: each page keeps a `Drafter`, `Replier`, `Suggester`, `FoodsDrafter`, `NoteDrafter`, `MediaDrafter` and the chat's `Conversation`, each with its own `InMemorySaver`, in `st.session_state`;
  - write orchestration and error mapping: `views/today.py`, `workouts.py`, `profile_form.py`, `sidebar.py`, `sharing.py`, `clients.py`, `recipe_library.py`, `meal_plan.py`, `suggestions.py`, `calendar.py`, `my_data.py`;
  - the chat's orchestration (`views/chat.py`: `TurnDeps`, the history, `ClientRefs`, the link-breaking rule for a coach's chat) and the hand-over of an approved reply to the socket (`views/reply_drafts.py`, `src/realtime/approvals.py`);
  - the guest's profile, which lives only in `st.session_state`.
- **Presentation code without Streamlit** (`views/tables.py`, `views/charts.py`) moves to the frontend, rewritten in TypeScript; its tests become frontend tests.

---

## 3. The frontend

### 3.1 Why a single-page app, not Next.js

1. **Search ranking does not matter behind a login.** Every page but the sign-in page is private. Server rendering's main benefit is gone; its cost stays: a Node server to patch, secure and host beside the Python one.
2. **One place authorises.** Today the store authorises and the UI only shows. A single-page app keeps that: the browser is one more client of the API. In Next.js every Server Action and route handler is a public endpoint that must check sign-in and access again; Next.js's own data security guide says so.
3. **The mobile apps need an API-first backend anyway.** An Expo app talks to the same FastAPI endpoints as the web app; nothing is built twice.
4. **A smaller attack surface.** Server-component frameworks have had severe flaws in their server side: CVE-2025-55182 (React Server Functions, remote code execution before sign-in, December 2025) and CVE-2025-29927 (a Next.js middleware authorisation bypass, March 2025). A static bundle served beside the API has no such server.
5. **Less to learn.** The owner learns React and TypeScript, not also the server/client component boundary and Next.js's caching model, which is still changing.
6. **A strict Content Security Policy is easy** for static files (no inline scripts), while Next.js needs a nonce per request.

The upgrade path stays open: **TanStack Start** uses the same router, so routes move over without a rewrite if server rendering is ever needed.

Other options weighed: React Router v8 framework mode and SvelteKit (good, but the same server-side trade-off, and SvelteKit has no mature native-mobile path); Nuxt and Angular (sound, smaller fit for a solo TypeScript learner aiming at React Native); **Python UI frameworks** (Reflex, NiceGUI) keep one stateful connection per user, as Streamlit does, with a small component ecosystem, so they would bring back the limits the owner wants to leave; **Flutter** gives the best code reuse with mobile but draws the web app on a canvas, with weak web accessibility and text selection, and means a full rewrite in Dart.

### 3.2 The stack, line by line

All MIT unless named. Each is checked again on its own page before it is added (copyright rule 9), and the frontend's packages are checked by `tests/test_js_licences.py` (T12.2), which shares the Python check's allowlist; each licence read is recorded in `docs/ARCHITECTURE.md` section 12.1.

| Concern | Choice | Notes |
|---|---|---|
| Language, build | TypeScript (strict), Vite, React 19 | Vite is MIT, TypeScript Apache-2.0 |
| Routing | TanStack Router, file-based | Typed routes and search parameters; route guards only hide UI, the API decides |
| Server state | TanStack Query v5 | Caching, retries, optimistic updates with undo; also runs in React Native |
| Styling | Tailwind CSS v4 | Design tokens as CSS variables (section 5) |
| Components | shadcn/ui on Base UI (or Radix) primitives | Copied into the repo, so we keep and review the code (it stays under MIT, with shadcn's notice kept beside it, T12.2); accessible primitives |
| Fallback component kit | Mantine 9 | If building speed matters more than custom look; it also has charts and a schedule view (`@mantine/schedule`; all MIT, read by T12.2) |
| Charts | Recharts 3 through shadcn charts; Apache ECharts (Apache-2.0) for long series | Bars, lines and bullet bars, no pies (section 5) |
| Calendar | Schedule-X core (MIT) or a grid of our own on `src/booking_calendar.py`'s data | **Excluded:** FullCalendar Premium (a commercial licence; AGPLv3 only for a fully AGPL project and CC BY-NC-ND only for non-profits, read by T12.2) and Schedule-X's premium packages (commercial) |
| Forms | React Hook Form + Zod 4 | Zod schemas generated from the API where they can be; the server validates again |
| API client | `@hey-api/openapi-ts` from `/openapi.json`, with its TanStack Query and Zod plugins | CI fails when the generated client is out of date |
| Translations | i18next + react-i18next (+ ICU plurals) | Works in React Native too; English and German catalogs in a shared package |
| Markdown (AI answers) | react-markdown **without** `rehype-raw`, with `rehype-sanitize`; images and links rendered as plain text | Keeps today's rule: no HTML from a model, nothing loaded from another server |
| Real-time | Native WebSocket (chat), Server-Sent Events (streamed answers) | Section 6 |
| Fonts | Self-hosted font files under the SIL Open Font License 1.1 or an allowed licence (T12.2), each recorded in `docs/SOURCES.md` | No Google Fonts or other CDN: a third-party request leaks the visitor's address (GDPR) |
| Tests | Vitest + Testing Library, MSW for API mocks, Playwright for end-to-end runs of both roles, Storybook for components and states | Storybook is MIT; Playwright Apache-2.0 |
| Monorepo | pnpm workspaces (+ Turborepo when there are two apps) | `apps/web`, later `apps/mobile`; `packages/api-client` and `packages/i18n` from T12.5, `packages/queries` when the mobile app needs the hooks (T12.26) |

**Not used:** Vercel's AI SDK UI protocol (its stream format changed incompatibly between major versions; our SSE events are few and ours), Socket.IO (a protocol of its own and a long-polling fallback we do not need), MUI X Pro and any "pro" or "premium" component tier (commercial licences).

### 3.3 Mobile, later

**Expo (React Native)** in the same monorepo. The apps share TypeScript packages, not screens: the generated API client, the Zod schemas, the TanStack Query hooks, the translations and pure logic (units, formatting). Each app has its own UI built for its platform. Sign-in on mobile uses the OAuth native-app flow (system browser, PKCE) and keeps tokens in the device's secure storage (`expo-secure-store`), never in plain storage (section 7.2).

A quick stopgap, if the owner wants store presence before a native app: **Capacitor** wraps the built web app as it is (MIT), with plugins for camera, microphone and notifications. It feels less native; it is not the long-term path.

---

## 4. Information architecture and UX

Patterns from coaching platforms (TrueCoach, Everfit, Trainerize, CoachRx), consumer health apps (MacroFactor, WHOOP, Oura) and SaaS tools (Linear, Intercom, Cal.com), and published design guidelines (Microsoft HAX, Google PAIR, NN/g), checked on 2026-12-14 from their public pages and help centres (section 13), summarised in our own words. These are design references, not content (copyright rule 3): no text, screenshot, icon or image from these pages is in the repository, and the app copies no product's look. Vendor claims are marketing, not measurements.

### 4.1 Coach: desktop first, a workspace

A collapsible left sidebar, a top bar with client search and notifications, and a command palette (Ctrl/Cmd+K) with shortcuts shown beside each command.

1. **Home: "needs attention".** A ranked list of exceptions, not a roster: unread messages, AI drafts waiting (count per kind), booking requests, clients with no log for N days, week-over-week drops in adherence. Each row says the reason in words ("No food logged for 3 days") and has quick actions. The thresholds live in config. (CoachRx, TrueCoach and Everfit's check-in dashboard work this way.)
2. **Inbox:** three panes: the client list (unread first), the thread, and a context rail with the client's week, targets, next booking, the scopes they share and the "Draft reply" button. Saved replies.
3. **Clients:** a sortable table (last log, 7-day adherence, weight trend sparkline, next booking, flags); the client page has tabs Week, Nutrition (targets, meal plan, suggested foods, food requests), Training, Notes, Messages, Bookings and Sharing (the scopes shared and their history, which both sides see today).
4. **Drafts:** one queue of every AI draft (weekly reviews, replies, notes, suggested foods), filtered by kind and client.
5. **Library:** recipes with ratings and comments, meal-plan templates, saved replies.
6. **Calendar:** free times and bookings.
7. **Account:** profile, data export and delete, About and AI transparency.

The coach is never shown which AI uses a client turned on or off: as today, an AI draft that cannot run shows the coach one neutral line, so no page says which choice the client made (`.claude/rules/security-privacy.md`).

### 4.2 Gymer: mobile first, quick capture

A bottom tab bar of at most five items, with a "+" in the middle; on a desktop it becomes a left rail.

1. **Today:** a header with today's energy against the target, protein, and the planned or done workout; the day as a timeline of meals and workouts; today's meal-plan items to tick; the coach's reactions.
2. **Log (+):** a sheet with Recent, Suggested by my coach, Plan items, Search, Photo, Voice and Workout. A planned meal logs in three taps or fewer. AI results come back as editable cards, each with its own tick.
3. **Coach:** the thread, bookings and the weekly reviews with their questions.
4. **Progress:** weight trend with a smoothed average, weekly consistency ("logged 5 of 7 days"), history, the notes about me.
5. **Me:** profile, sharing and AI consents, My data, language, theme, About.

### 4.3 Patterns that carry over, ranked by impact

1. **One `AIDraftCard` component** for every draft: a text label ("AI draft"; after approval "AI draft approved by the coach"), a provenance line ("from 6 messages this week"), the body as plain text, and Approve, Edit, Reject and Regenerate as separate buttons. Reject is one click with no penalty; "Approve and send" becomes the primary button only once the whole draft has been seen. (Microsoft's HAX guidelines, Google PAIR; Intercom Fin.)
2. **AI labelled in words, not only with a sparkle icon** (NN/g found the icon ambiguous), and kept after approval, in both languages and in the accessible name: what the app already does, and what meets the disclosure of Article 50(1) of the EU AI Act; whether Article 50(2)'s machine-readable marking of generated text applies is checked in T12.7 and T12.13 (the stored `from_ai_draft` flag is a start), and so is which paragraph fits a text the coach approved and sends **[verify]**.
3. **Feedback that does not judge:** no red for eating over a target; the error colour is for errors only; flags state facts ("logged 4 of 7 days"). (MacroFactor's "adherence neutral" design.) It fits the app's health guardrails.
4. **Scores first, the reasons one tap down,** against the user's own baseline (WHOOP, Oura). A score counts logging or consistency, never a health, risk or recovery score (the app stays outside the medical-device definition, `docs/PRD.md`).
5. **Charts read at a glance:** bars, lines and bullet bars; colour never carries meaning alone.
6. **Streaks that forgive:** weekly consistency instead of a streak that breaks, no countdown notifications.
7. **Empty states that teach** and offer the next action (NN/g); the getting-started checklists of T11.46 move over.
8. **Booking shows only bookable times,** grouped by day, with the states in words (Cal.com).
9. **Optimistic updates with an undo toast** for reversible actions; confirmation only for irreversible ones (send, delete).
10. **Consent explained at the moment it is needed,** in plain words, not in one long wall.

---

## 5. Design system

- **Tokens by purpose,** as CSS variables Tailwind reads: `surface`, `surface-raised`, `text`, `text-muted`, `accent`, `status-info/success/warning/danger`, and `ai` (its own hue, used only beside the text label). Light and dark themes map the same names; spacing, radius, elevation and motion are tokens too. The brand (brick orange accent on a warm neutral base, T11.26) carries over.
- **Type:** one sans-serif family with tabular figures for numbers; body 16-17 px (the owner found 14 px too small, T3.1); never below 14 px for content on a phone.
- **Density:** compact for the coach (32-36 px table rows), comfortable for the gymer (48 px list rows); touch targets 44-48 px on a phone.
- **Dark mode:** a dark grey base, lighter surfaces for elevation, desaturated accents; follows `prefers-color-scheme` with a manual switch.
- **Motion:** 150-250 ms for feedback; nothing that carries meaning by motion alone; `prefers-reduced-motion` respected.
- **Accessibility: WCAG 2.2 AA** as an acceptance criterion of every screen: contrast, focus not hidden behind sticky bars (2.4.11), a button for every drag (2.5.7, the calendar), target size (2.5.8), help in the same place on every page (3.2.6), no re-typing of what was entered before (3.3.7), live regions for incoming messages and toasts. Checked with axe in Playwright runs.
- **Storybook** holds every component in each of its states (empty, loading, error, AI draft waiting, approved), in both languages and both themes; it is where the owner reviews the UI before it reaches a page.

---

## 6. The backend

### 6.1 Shape: a modular monolith

One repository, one container image, two process types:

- **`api`**: FastAPI. Serves the JSON API under `/api/v1`, the SSE streams, the chat socket and (behind the same reverse proxy) the web app's static files, all on one origin.
- **`worker`** (from phase 3, section 10): runs scheduled jobs (retention purges) and, only under D36 option (b), long AI runs from a job queue. Exports and media never go through it: an export is built in memory by the API and downloaded, and a photo or a voice note stays in the API's memory for its run (section 6.3, T12.16, T12.24).

```
 Browser (React app)                       Mobile app (later, Expo)
   | same origin, __Host- session cookie        | OAuth native flow (PKCE), tokens in secure storage
   v                                            v
 +----------------- Reverse proxy (Caddy or nginx) -------------------------------------------+
 | TLS 1.3, HSTS, security headers, CSP, body-size limits, coarse rate limits, WebSocket upgrade|
 +--------------------------------------------------------------------------------------------+
   | /api/v1/* (JSON)      | /api/v1/.../stream (SSE)      | /realtime/ws (WebSocket)   | /* static files
   v                       v                               v
 +----------------------------- FastAPI "api" -------------------------------------------------+
 | auth:   OIDC sign-in, sessions, CSRF, the acting user                                        |
 | routers (HTTP only) -> services (rules, orchestration) -> src/store (authorisation, SQL)     |
 | agents: the LangGraph graphs, called by services; runs registry; guard before any model call |
 | realtime: the chat socket, as today                                                          |
 +------+-------------------------+--------------------------+----------------------+-----------+
        |                         |                          |                      |
   SQLite now / PostgreSQL     job queue (phase 3)        pub/sub (phase 3,       OpenRouter
   (store, checkpoints,        Postgres or Valkey         Valkey) for sockets     (pinned providers,
   audit log)                  (chosen in T12.24)         across replicas         consent-named)
```

Microservices are not needed for a solo developer; a module is split out only when it needs separate scaling or isolation.

### 6.2 Layers and folders

```
src/
  api/                 new: the HTTP layer only
    app.py             create_app(): routers, middleware, error handlers, OpenAPI
    deps.py            the acting user, the store connection, the language, the rate limiter
    security.py        sessions, CSRF, headers
    routers/           one module per domain: me, profile, diary, workouts, targets, sharing,
                       clients, messages, drafts, reviews, recipes, meal_plans, suggestions,
                       food_requests, bookings, notifications, my_data, chat, media, dishes
    schemas/           Pydantic request and response models (extra="forbid"), never the store's rows
  services/            new: one module per domain; the orchestration that lives in views/ today
  store/  agent/  chat/  tools/  rag/  realtime/  ...   as today
```

- **Routers** do HTTP only: parse with Pydantic, take the acting user from `deps`, call one service function, map errors to responses. No router imports `src.store` (a test scans the imports, as `tests/test_app_layout.py` does for `app.py` today).
- **Services** hold the orchestration that is in `views/` today (section 2): which store calls to make, in which order, the consent checks before a model call, the run registry. They take the acting user's keyed ID and plain values.
- **The store keeps the authorisation.** Every read of another user's data still goes through `access.authorised_read()` or one of the recorded exceptions; a service never adds its own check in place of one. `tests/test_store_access.py` and its refused-cases matrix stay the proof, and every endpoint gets a test that a coach without a share, an ended relationship and a stranger all get the same 404.
- **Response models are separate from rows,** so no field is returned by accident and no field is written by mass assignment (OWASP API3).
- **OpenAPI is the contract.** Each operation has a stable `operation_id` (renaming a Python function must not rename the client's functions); the generated TypeScript client is committed or built in CI and checked for drift.
- **Versioning:** everything under `/api/v1`; within a version only additive changes, because installed mobile apps live for years.

### 6.3 The AI workflows behind an API

Today each workflow (gymer drafts from messages, photo and voice drafts, dish ideas, reply drafts, suggested foods drafts, client notes) keeps its state in an `InMemorySaver` held in the browser session; only the weekly review uses a file checkpointer. An API serves many requests from many processes, so each becomes a **run**:

```
POST /api/v1/drafts/{kind}/runs            start a run    -> 201 {run_id, status, cards?}
GET  /api/v1/drafts/{kind}/runs/{run_id}   read it        -> {status: running|waiting|done|failed, cards}
POST /api/v1/drafts/{kind}/runs/{run_id}/decision   {action: approve|edit|reject, ...}  -> resumes the graph
```

- A run belongs to the acting user and is read or resumed only by them: the run registry stores `(run_id, owner, kind, created_at)` and, for a coach's run, the client it is about, so a client's withdrawal, the end of the relationship, the client's delete-everything or, for the suggested-foods run, the client no longer sharing nutrition drops it; every call checks the owner before touching the graph. A guessed `run_id` gets the same 404 as a missing one.
- The consent checks stay where they are: right before each model call, in the store's own transaction.
- **Where the run's state lives is a privacy decision (D36, section 12).** The rules say a draft not approved is never stored (it lives in the session's memory and is forgotten). Two options:
  - **(a) Memory, as today:** an in-process registry with a time limit, so a run survives page reloads but not a restart. Simple and keeps every current promise; it needs one `api` process (or sticky routing) until phase 3.
  - **(b) A persistent checkpointer** (Postgres), encrypted with a key outside the database and deleted after a time limit; the weekly review's threads are already kept on disk (sealed with the store's key since T11.77, deleted when the run ends, `docs/SECURITY.md`). It scales and survives restarts, but changes what the consent texts, the privacy notes and `docs/SECURITY.md` say about unapproved drafts, so it needs the owner's decision and a compliance run.
  The recommendation is (a) in phases 1-2 and (b) only with phase 3's move to several processes.
- The photo and voice drafts keep their rules: the file is read into memory, cleaned and re-encoded, never written to disk, never traced; upload limits are enforced by the reverse proxy and the app (the Starlette spool fix of today, `media.keep_uploads_in_memory()`, stays).

### 6.4 The coach's chat: streamed over SSE

`POST /api/v1/chat/turns` returns a Server-Sent Events stream: `step` events (searching, reading the client's thread), `text` deltas, then one `result` event with the sources, tool results, usage and cost, then `done`. The guard runs before the first model call, as today; an error ends the stream with a fixed code, never a message. The conversation's memory (`src/agent/memory.py`) moves into the run registry under the same rules as 6.3, except that a coach's conversation is registered without a client (it may hold several clients' threads and notes) and stays under `graph.visible_messages()`'s check of each client before every model call, and the `remember_preference` approval becomes a decision call.

### 6.5 Real-time messages

The WebSocket server in `src/realtime/` already works without Streamlit and is tested: the Origin check, no query string, the token in the first frame only, renewal, the store's check before every push, logs without content. It moves from `serve.py` (mounted on Streamlit's server) to the `api` process. Two changes:

- **The token:** the web app asks `POST /api/v1/messages/threads/{id}/socket-token` (authorised by the session cookie and the CSRF header) for the short-lived token it sends as the first frame. The token's format, lifetime and secret stay as they are.
- **Several processes (phase 3):** messages are written to the store first; then only the message's ID and its thread are published to a pub/sub channel (Valkey, BSD-3; not Redis 8, whose licences are RSALv2, SSPLv1 or AGPLv3, read by T12.2) that every process listens to, and the process that holds a socket reads the text from the store, with the store's check of the recipient before every push as today. No message text, token or session reaches Valkey, and its persistence is off, so no personal data is written to disk outside the store. A client resumes from its last message ID after a reconnect, as `after_id` does today.

The approved-reply mark (`src/realtime/approvals.py`, in process memory today) moves into the store in phase 3 (the text's hash, the prompt version and the expiry, never the text), so the process that serves the socket sees the mark another process made.

### 6.6 Data

- **SQLite stays in phases 1-2,** in WAL mode. While both UIs run, two processes share the file (Streamlit's and the API's), as the pages and the socket share it today on their own connections; the API itself runs as **one** process, so the in-memory run registry (D36, option a), the approval marks of `src/realtime/approvals.py` and the socket's pushes all live in the process that serves the socket. Until the Messages page moves (T12.13), the socket stays mounted on Streamlit's server by `serve.py`; T12.13 moves the socket, the gymer's drafts and the reply drafts together.
- **PostgreSQL in phase 3,** before more than one `api` process: SQLAlchemy Core or constant SQL with parameters (the rule of `tests/test_store_sql_scan.py` carries over), Alembic for migrations (the migration list in `src/store/schema.py` becomes the first Alembic revision), and `asyncpg` (Apache-2.0, read by T12.2) as the driver. psycopg 3 is LGPL-3.0, which the owner's licence decision of T1.11 makes a finding (`tests/test_dependency_licences.py` fails on it, as D5 chose reportlab over fpdf2 for the same reason); it is used only if the owner records an exception.
- **Row-Level Security as a second line,** on the tables of personal data: `FORCE ROW LEVEL SECURITY`, an app role that is not the tables' owner and has no `BYPASSRLS`, the acting user set per transaction with `set_config(..., true)` (never per session: a connection pool would hand it to the next request), and policies on the same `open_shares` rule. The store's own checks stay the first line.
- **Encryption:** the disk and backups encrypted by the host; the most sensitive free text (messages, coach notes, AI drafts, transcripts) encrypted in the application with per-user data keys wrapped by a key-management service, which also allows erasing a user from backups by deleting their key (crypto-shredding). T11.77 weighs this.
- **Retention:** purge jobs per table (T11.76), each logging counts only.

---

## 7. Security

The app's current rules (`.claude/rules/security-privacy.md`, `docs/SECURITY.md`) all carry over: the key read through one function, the guard before any model call, consent checked in the store before each call, untrusted text delimited and never in the system prompt, the model allowlist and token caps fixed when a client is built, structured outputs checked in code, a person's approval before anything reaches the other side, logs on an allowlist of fields, masked tracing. What changes is the web layer around them.

### 7.1 Sign-in and sessions (web)

- **FastAPI is the backend-for-frontend.** It runs the OIDC authorisation-code flow with PKCE against Google (Authlib, BSD, already a dependency through Streamlit's sign-in), validates `iss`, `aud`, `nonce` and the signature, and keys the user by issuer and `sub` through today's `account.user_key()` HMAC. The Google name, email and picture are still never stored. This is the pattern the IETF's best current practice for browser-based OAuth apps recommends for apps with personal data **[verify the RFC number before citing it]**.
- **Sessions are opaque IDs on the server,** never a JWT in the browser. The store keeps only a SHA-256 of the ID (with the keyed user, created and expiry), so a copy of the store file or a backup opens no live session; the table stays in the database in phase 3 too (Postgres), never in Valkey. No row is updated in place: once half the idle time has passed, a request renews the session: in one transaction it deletes the old row, inserts a row for a new ID that keeps the session's `created` (the sign-in time, so the absolute timeout holds across renewals) and inserts the old hash again with its expiry cut to a short grace period from config; a row with no more than the grace period left is served (the app's parallel requests that still carry the old cookie) but never renews, and the renewal reads the row again inside its write transaction (on SQLite the store's `BEGIN IMMEDIATE` serialises it; on Postgres the row is locked with `SELECT ... FOR UPDATE`, T12.23) and renews only if it still has more than the grace period left, so one renewal makes one new session, and a purge soon deletes the old one with the expired rows. The grace period is set much shorter than the idle time, so the idle timeout is in effect the idle time less the grace. A user's export lists their open sessions by created and expiry only, with no ID or hash. The cookie: `__Host-` prefix, `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`, no `Domain`. The ID is rotated at sign-in; idle and absolute timeouts; "sign out everywhere".
- **The sign-in's own cookie:** the short-lived cookie that carries the OIDC `state`, `nonce` and PKCE verifier to the callback is `SameSite=Lax` (the callback arrives as a navigation from Google's site), and the callback ends with a page that moves to the app by a same-site navigation, so the first request of the app carries the `Strict` session cookie. A browser test signs in through a fake provider and checks it.
- **CSRF:** `SameSite=Strict`, plus a required custom header on every state-changing request (which forces a CORS preflight a foreign site cannot pass), plus a check of `Origin` and `Sec-Fetch-Site`. CORS allows no other origin.
- **Step-up:** exporting or deleting data ask for a fresh sign-in (T12.19); a coach's first read of client data after a long idle time asks for the coach's passkey (T12.25).
- **Later:** passkeys (WebAuthn) and MFA required for coaches, who read other people's health data; a self-hosted identity provider (Keycloak, Apache-2.0) only once there are several sign-in methods or coach organisations. Zitadel (AGPL-3.0 since v3, read by T12.2) is excluded by the licence rule; a hosted provider such as Clerk is weighed on where it keeps data, which for Clerk appears to be the US only **[verify]**, the riskier choice under the health-data rules.
- **Demo mode** keeps its closed list of made-up users, picked through an endpoint that exists only while demo mode is on and there is no sign-in configured, as today.

### 7.2 Mobile tokens (later)

OAuth for native apps: the system browser, PKCE, short-lived access tokens (5-15 minutes), refresh tokens rotated with reuse detection, kept in the device's secure storage. The API accepts a bearer token or the session cookie, never both on one request.

### 7.3 The web layer's controls, by OWASP ASVS 5.0 chapter

| Chapter | Controls |
|---|---|
| Encoding and sanitisation | React escapes output; `dangerouslySetInnerHTML` forbidden by a lint rule; model Markdown without raw HTML, images and links as plain text; constant SQL with parameters |
| Validation and business logic | Pydantic models with `extra="forbid"`, ranges and lengths on every field; the domain limits in code (calorie floor, age limit); an idempotency key on every request that starts a model call (a run, a chat turn), so a repeated request makes no second call (T12.12, T12.20) |
| Web frontend | A strict CSP for static files (`default-src 'self'`, `script-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `frame-ancestors 'none'`, `connect-src 'self'`), HSTS with preload, `nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, a `Permissions-Policy` of `camera=(self), microphone=(self)` and every other feature off (a single-page app is one document, so the policy cannot differ by route; the browser still asks the user before either is used); no third-party script, font or image |
| API | Same origin; `/docs` and `/openapi.json` off in production (the client is generated in CI); request-size and time limits at the proxy and in the app; `Cache-Control: no-store` on responses with personal data |
| Files | Upload limits at the proxy and the app; content sniffed by bytes, re-encoded from pixels or samples, kept in memory (today's rules). Voice is recorded as PCM through the Web Audio API (an AudioWorklet) and encoded as WAV in the browser, as `st.audio_input` does today, so the server keeps today's PCM WAV check and needs no audio decoder; a compressed audio file is still refused |
| Authentication, sessions | Section 7.1 |
| Authorisation | The store's checks (first line), RLS (second line, phase 3), a refused-cases test per endpoint, audit rows for a coach's reads as today |
| Cryptography | Vetted libraries only (`cryptography`); keys from a secret manager, one per environment |
| Configuration | Secrets outside git (SOPS + age, or the host's secret manager; not HashiCorp Vault under its BSL licence); a non-root container with a read-only filesystem; debug off |
| Logging | Today's allowlisted JSON logs and canary tests, extended to every new endpoint; an error handler that logs `llm.error_diagnostic(exc)` only (T11.74); no access log line with a client's address or a path (uvicorn's access log off and its loggers routed as `serve.py` routes them today; the proxy's access log off or without address and path), as paths carry thread and run IDs (T12.3, T12.6) |
| Supply chain | `pnpm-lock.yaml` with its integrity hashes, installed frozen in CI, `pnpm audit` and Dependabot for npm next to `pip-audit` and Dependabot for Python (T12.5); a licence check for both languages (T12.2); an SBOM of the image and both lockfiles, Semgrep Community Edition in CI only (its engine LGPL-2.1, never shipped; its registry rules fetched at run time under their own licence, which allows internal use and forbids redistribution, so never copied into the repository; the owner accepted it on 2026-12-14, T12.2), Trivy and an OWASP ZAP baseline scan of a staging copy (T12.6). No CodeQL: its CLI's terms allow free use only on code under an OSI-approved licence, and this repository is all rights reserved (T1.14; excluded on 2026-12-14, T12.2; `docs/SOURCES.md`, "Services and CI tools (T12.2)") |

### 7.4 AI-specific controls (OWASP Top 10 for LLM applications, 2025)

Already in place and kept: the input guard and domain guardrails (prompt injection, LLM01), data minimisation and pinned providers named in the consent texts (sensitive data, LLM02), checked structured outputs and plain-text rendering (output handling, LLM05), tools that run with the acting user's own access and drafts that wait for a person (excessive agency, LLM06), no secrets in prompts (system prompt leakage, LLM07), token caps and loop limits (unbounded consumption, LLM10). Added by the planned tickets T11.68 to T11.70: the rate limit and daily spend ceiling in the store (T11.68), the model judge on client messages (T11.69), bounds in the schemas (T11.70; the drafts' excepted, T11.87). For an EU deployment, OpenRouter's EU in-region routing and zero-data-retention routing are weighed with the compliance reviewer **[verify plan availability]**.

---

## 8. Deployment

- **One container image,** run as `api` (and later `worker`) behind Caddy or nginx, which also serves the web app's files. Infrastructure written as code with OpenTofu (MPL-2.0; Terraform is under the BSL).
- **An EU host** with a processing agreement: a managed Postgres in the EU when phase 3 comes (for example Scaleway or OVHcloud, both offering managed databases, object storage and secret managers), all in one EU region with backups in a second. Hyperscalers' EU regions are possible but carry US-parent transfer questions, as the EU-US Data Privacy Framework's future is still contested in court **[verify]**.
- **Releases:** CI builds the image, runs both test suites, the audits and the licence checks, and deploys to staging; production is a manual promotion. Database migrations run before the new version starts and are backward compatible for one version.
- **Before any real user,** the open items of `docs/REPORT.md` section 6.4 still apply (a DPIA, processing agreements, a privacy notice per flow, retention periods); this architecture does not close them.

---

## 9. Testing

- **Kept:** the tests of `src/` (store, agents, guard, guardrails, retrieval, realtime, evaluation), about 3,450 of them, and the evaluation suites with their baselines.
- **New in the backend:** API tests with FastAPI's `TestClient` per endpoint: the happy path, validation errors, the refused cases (same 404), CSRF and Origin refusals, and log canaries.
- **New in the frontend:** Vitest unit and component tests (today's `test_views_tables.py` and `test_views_charts.py` cases move here), MSW for API mocks, Storybook states, and **Playwright end-to-end runs of both roles** on the demo's made-up users, with axe accessibility checks. The AppTest suites (`tests/test_app_*.py`, about 990 tests) are retired page by page as each page moves; the button sweep of T11.53 becomes a Playwright crawl.

---

## 10. Migration: page by page, Streamlit running until the end

The Streamlit app keeps working while the new app grows; both use the same store and `src/`. Each phase ends with a working app.

| Phase | What | Ends when |
|---|---|---|
| **0. Decisions** | The owner decides section 12; the plan's tickets get criteria; the dependency licences are checked and recorded | The owner approved D33-D38 |
| **1. Foundations** | `src/api/` with `create_app()`, sessions, OIDC, CSRF, headers, the acting user moved out of `views/account.py`, config read without `st.secrets`; the monorepo with `apps/web` (Vite, router, Tailwind, shadcn, tokens, i18n, the generated client, Storybook, Playwright); CI for both | A signed-in user sees an empty shell in both languages; CI green |
| **2. Pages, one domain at a time** | For each domain: the service (moved from `views/`), the router and its tests, the page and its tests, then its Streamlit page removed. Order (T12.8 to T12.21): the gymer's Today and logging, Workouts, Profile, targets and Sharing; the coach's Home, Clients and client week (with targets, meal plans, suggested foods and food requests); the run registry (option a) with the gymer's meal plan page and dish ideas; Messages with the socket, the gymer's drafts and the reply drafts; the coach's other AI drafts; weekly reviews and questions; photo and voice; Recipes; Calendar; Notifications and My data; the coach's chat with SSE; the public demo | Every page is in the new app; `views/`, `app.py` and `serve.py` are deleted |
| **3. Scale** | PostgreSQL with RLS, the job queue and `worker`, Valkey pub/sub for the sockets' pushes (IDs only), the run registry's option (b) if decided, several `api` processes | Two `api` processes serve the same users correctly in a staging test |
| **4. Mobile** | `apps/mobile` with Expo, sharing the packages; the gymer's app first (Today, Log with photo and voice, Coach) | A gymer can log a day from the app |

T11.67 to T11.77 were added by PR NMH1988/fitkompass#222. T11.67 (the in-process service layer) is superseded by phase 1-2's `src/services/` (T12.3 and the domain tickets); its import-scan criterion applies to `src/api/routers/` instead of `views/`. T11.68 (the store-kept rate limit), T11.74 (the uncaught-error handler) and T11.75 (cached tokens in the log) fit inside phase 1 or 2. The others of T11.66-T11.77 stand as they are.

---

## 11. Risks

- **Size.** `views/` is about 12,000 lines and about 990 tests; rebuilding every page is months of work for one person. The page-by-page plan keeps a working app at every step; the owner may stop after the gymer's pages.
- **Learning TypeScript and React while building.** Mitigated by a small, popular stack, typed end to end, with Storybook to review UI in isolation.
- **Two languages, two dependency trees.** Doubled audit and licence work; both are automated in CI.
- **The privacy promises about drafts** (option a or b, D36) and the socket's move out of Streamlit's process need compliance runs; the security rules name files that will move (`serve.py`, `views/messages.py`, `views/resources.py`), so they are rewritten with each step.
- **The public demo** (T11.56) is tied to Streamlit's sessions; it moves last, or stays on the Streamlit app until the new one has an equivalent. Its host today (Streamlit Community Cloud, `docs/PRD.md` feature 44) runs only Streamlit apps, so the new app's showcase needs another host: the owner's decision, with the condition that nothing a visitor does costs the owner or the course anything (T12.21).
- **Young or changing libraries:** TanStack Start (if used later), Base UI as shadcn's default, i18next on React Native are mature enough today, but each is pinned and checked again at adoption.

---

## 12. Decisions for the owner

The numbers continue the list in `docs/ARCHITECTURE.md` section 13. **The owner accepted every recommendation on 2026-12-14** (T12.1); the alternatives stay as the record of what was weighed.

| ID | Decision | Recommendation (accepted) | Alternative |
|---|---|---|---|
| D33 | Web framework | React SPA with Vite and TanStack Router | Next.js App Router |
| D34 | Component approach | Tailwind + shadcn/ui, our own tokens | Mantine 9 (faster to build, less custom) |
| D35 | Where sign-in lives | FastAPI as the BFF, server-side sessions, `__Host-` cookie | A self-hosted identity provider (Keycloak) from the start |
| D36 | Where an unapproved AI draft's state lives | Memory with a time limit (option a) until phase 3 | An encrypted Postgres checkpointer with a time limit (option b), with a compliance run |
| D37 | Database | SQLite until phase 3, then PostgreSQL with RLS | PostgreSQL from phase 1 |
| D38 | Mobile | Expo in the same monorepo, after phase 2 | Capacitor wrapping the web app first |

The work is Epic 12 (T12.1 to T12.26), phase by phase as section 10 lays out; T11.67 is superseded by T12.3 and the domain tickets.

---

## 13. Sources (accessed 2026-12-14)

Frontend: Vite 8 announcement (vite.dev/blog/announcing-vite8); TanStack Router comparison (tanstack.com/router/latest/docs/comparison); TanStack Start 1.0 (tanstack.com/blog/tanstack-start-1-0); Next.js 16.4 (nextjs.org/blog/next-16-4) and its data security guide (nextjs.org/docs/app/guides/data-security); CVE-2025-55182 and CVE-2025-29927 (nvd.nist.gov); shadcn/ui Base UI default (ui.shadcn.com/docs/changelog); Mantine 9 (mantine.dev/changelog/9-0-0); FullCalendar licence (fullcalendar.io/license); Schedule-X (github.com/schedule-x/schedule-x, schedule-x.dev/premium); Expo SDK changelogs (expo.dev/changelog); Capacitor 8 (ionic.io/blog); Flutter web accessibility (docs.flutter.dev/ui/accessibility/web-accessibility); State of JS 2025 (2025.stateofjs.com).

UX (each page checked on 2026-12-14): CoachRx "Needs Attention" (intercom.help/coachrx/en/articles/10047185-needs-attention-section); TrueCoach dashboard (truecoach.co/features/dashboard); Everfit check-in dashboard (help.everfit.io/en/articles/14495409-check-in-dashboard-overview-beta); Trainerize features (trainerize.com/features); MacroFactor timeline logger (macrofactor.com/timeline-based-food-logger); WHOOP home screen (whoop.com/us/en/thelocker/the-all-new-whoop-home-screen/); Oura app redesign (ouraring.com/blog/new-oura-app-experience); Linear command menu on a selection (linear.app/docs/select-issues); Intercom Copilot in the inbox (intercom.com/help/en/articles/8587194-fin-ai-copilot-beta); Cal.com booker (cal.com/docs/atoms/booker-embed); Microsoft HAX guidelines (microsoft.com/en-us/haxtoolkit/ai-guidelines); Google PAIR guidebook (pair.withgoogle.com/guidebook-v2/chapters); NN/g on the AI sparkle icon (nngroup.com/articles/ai-sparkles-icon-problem/), empty states (nngroup.com/articles/empty-state-interface-design/) and dashboards (nngroup.com/articles/dashboards-preattentive/); EU AI Act Article 50 (ai-act-service-desk.ec.europa.eu/en/ai-act/article-50); WCAG 2.2 (w3.org/WAI/standards-guidelines/wcag/new-in-22).

Backend and security: OAuth 2.0 for Browser-Based Applications (IETF OAuth working group, rfc-editor.org) **[verify the RFC number]**; OWASP ASVS 5.0 (github.com/OWASP/ASVS); OWASP Top 10 for LLM Applications 2025 and for Agentic Applications (genai.owasp.org); OWASP LLM Prompt Injection Prevention Cheat Sheet (cheatsheetseries.owasp.org); FastAPI Server-Sent Events (fastapi.tiangolo.com/tutorial/server-sent-events); LangGraph interrupts (docs.langchain.com/oss/python/langgraph/interrupts); Keycloak 26.4 passkeys (keycloak.org); Zitadel licence (zitadel.com/license-faq); Clerk security page (clerk.com/security); Redis licences (redis.io/legal/licenses); Procrastinate (procrastinate.readthedocs.io); OpenRouter in-region routing and privacy (openrouter.ai/docs); PostgreSQL Row-Level Security (postgresql.org/docs/current/ddl-rowsecurity.html).
