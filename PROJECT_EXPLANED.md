# BUCKED UP: Project Explained

BUCKED UP is an AI-powered personal finance manager for UPI users in India (amounts are in INR). The user uploads a bank or UPI statement as a CSV. The system parses it, categorises each transaction, analyses spending, forecasts the balance, tracks budgets, goals and bills, and offers a chat copilot.

The most important design rule: **the system can read, analyse and propose, but it can never move money or change data without the user's approval.** The LLM never produces a number that reaches the user. Every figure is computed by deterministic code.

This document covers the whole repository. Smaller, topic-specific docs also exist:

- `backend/BACKEND.md`: backend guide and API-key setup.
- `docs/DATABASE_FEATURES_AND_FIELDS.md`: the target data model and feature list. It is a design document and is broader than what is implemented today.
- `backend/supabase/migrations/SAMPLE_DATA_QUERIES.MD`: SQL for loading demo data.

---

## 1. Repository layout

```
Bucked-Up/
├─ backend/                 FastAPI service (Python 3.12)
│  ├─ app/                  application code (see section 4)
│  ├─ supabase/migrations/  0001_init.sql (schema + RLS) and SAMPLE_DATA_QUERIES.MD
│  ├─ scripts/              seed_vectors.py, smoke.py, make_sample_statement.py, run_tests.ps1
│  ├─ sample_data/          statement_sample.csv (synthetic statement)
│  ├─ tests/                offline pytest suite (adapters, analysis, api, categorise, copilot, normalise)
│  ├─ Dockerfile, docker-compose.yml
│  ├─ requirements.txt, requirements-dev.txt, pytest.ini
│  ├─ .env.example          every setting, documented
│  └─ BACKEND.md, README.md
├─ frontend/                React 18 + Vite single-page app (see section 5)
│  ├─ src/                  App.jsx, components/, lib/, data/, styles.css
│  ├─ vercel.json           deployment config and security headers
│  └─ .env.example
├─ docs/                    DATABASE_FEATURES_AND_FIELDS.md
├─ render.yaml              Render blueprint that deploys the backend Docker image
├─ LAGCHAIN.pptx            slide deck with the agentic architecture the backend follows
├─ README.md, LICENSE
└─ PROJECT_EXPLANED.md      this file
```

`backend/_tmp_chat.py` is a scratch script that drives the copilot with the in-memory backends. It is not part of the application.

---

## 2. Tech stack

| Layer | Technology | Role |
|---|---|---|
| Frontend | React 18, Vite 5, Recharts, lucide-react, `@supabase/supabase-js` | UI, charts, sign-in |
| Hosting (frontend) | Vercel | Static hosting, CSP and security headers |
| API | FastAPI, Pydantic v2, uvicorn, httpx | HTTP endpoints, validation |
| Orchestration | LangGraph | Copilot state machine |
| LLM | Groq: `openai/gpt-oss-120b`, then `llama-3.3-70b-versatile`; Gemini (`gemini-3.8-flash`, `gemini-3.1-flash-lite`) as the fallback provider | Copilot planning with tools, low-confidence category check, wording replies |
| Database and auth | Supabase (Postgres, Row Level Security, Supabase Auth) | Persistent data, login |
| Cache | Redis (Upstash or local) | Result cache, rate limits, idempotency, locks |
| Vector memory | Pinecone with hosted `multilingual-e5-large` (1024 dims, cosine) | Merchant memory for categorisation (RAG) |
| Hosting (backend) | Render (Docker), or `docker compose` locally | Runs the API |

No model is trained in this repository. The only "pre-trained" components are the Pinecone-hosted embedding model and the Groq LLM. Training (for example XGBoost or Isolation Forest) is listed as future work.

---

## 3. Architecture

### 3.1 System overview

```mermaid
flowchart LR
    U[User browser<br/>React SPA on Vercel] -- "Bearer JWT" --> API[FastAPI on Render]
    U -- "sign in / sign up" --> SA[Supabase Auth]
    API -- "verify token<br/>GET /auth/v1/user" --> SA
    API --> DB[(Supabase Postgres<br/>RLS on)]
    API --> R[(Redis<br/>cache, rate limit,<br/>idempotency, locks)]
    API --> P[(Pinecone<br/>merchant memory)]
    API --> G[Groq LLM]
```

The browser talks to Supabase Auth directly only to sign in. After that it sends the access token to the API on every request. The API holds the Supabase **service-role** key, so it can write to the database. The browser only ever has the public anon key.

### 3.2 Backend layers

```mermaid
flowchart TB
    subgraph HTTP
      M[main.py<br/>middleware + error handlers]
      RT[routers/core.py<br/>routers/finance.py]
      D[deps.py + core/security.py<br/>auth, rate limit]
    end
    subgraph Agents
      CP[agents/copilot.py<br/>LangGraph orchestrator]
      GR[agents/guardrail.py]
      TL[agents/tools.py<br/>tool registry]
    end
    subgraph Services
      LG[ledger.py]
      PL[planning.py]
      PR[proposals.py]
      AU[audit.py]
    end
    subgraph Domain["Domain (pure logic, no I/O)"]
      NO[normalise.py]
      CA[categorise.py]
      AN[analysis.py]
      FC[forecast.py]
      GL[goals.py]
      AL[alerts.py]
    end
    subgraph Infra["Infra adapters"]
      DB[db.py]
      CH[cache.py]
      VE[vectors.py]
      LL[llm.py]
    end
    HTTP --> Services
    HTTP --> Agents
    Agents --> Services
    Agents --> Domain
    Services --> Domain
    Services --> Infra
    Domain --> Infra
```

Dependencies point downward. The domain layer holds the math and rules, so it is easy to test. The infra layer hides each outside service behind a small interface.

### 3.3 The adapter and fallback pattern

`container.py` builds one `Container` at startup. It picks a real adapter when the keys exist and an in-memory fallback otherwise (`*_BACKEND=auto`). The whole API therefore runs with an empty `.env`.

| Service | Real adapter | Fallback | If the real one fails at runtime |
|---|---|---|---|
| Storage | `SupabaseRepo` | `MemoryRepo` | The request errors. Data is never dropped silently. |
| Cache | `RedisCache` | `MemoryCache` | Treated as a cache miss. Rate limiter allows the request. |
| Vectors | `PineconeVectors` | `MemoryVectors` (hashed character n-grams) | Memory step is skipped. |
| LLM | `GroqLLM`, then `GeminiLLM` as the fallback (`FallbackLLM`) | `NullLLM` | The copilot says AI services are temporarily unavailable. Categorisation still uses its built-in rules. |

Every call to an outside service goes through `core/resilience.py`: retry with exponential backoff and jitter, plus a circuit breaker (closed, open after N consecutive failures, half-open after a reset time). One slow dependency cannot freeze the API.

`GET /readyz` reports which backends are active, for example `storage: supabase, cache: redis, vectors: pinecone, llm: configured`. A value of `memory` or `none` means keys are missing or a fallback is forced.

### 3.4 Where the data lives

| Data | Stored in | Notes |
|---|---|---|
| Profile, imports, transactions, budgets, goals, recurring bills, proposals, agent runs and steps, audit log, alert dismissals, merchant rules | Supabase Postgres | Source of truth |
| User's category corrections as embeddings | Pinecone, one namespace per user | Plus a `_global` namespace of seed merchants |
| Cached summaries, alerts, token checks, rate-limit counters, idempotency results | Redis | Disposable |
| Badges, coupons, dismissed-alert list, local rules/corrections, extra profile fields (phone, address, city, pincode) | Browser `localStorage`, keyed per user | Not stored on the server (see section 9) |

---

## 4. Backend in detail

### 4.1 Request pipeline (`main.py`)

Every HTTP request passes through one middleware before reaching a route:

1. Assign a **trace id** (reuses a valid `X-Request-ID`, otherwise generates one) and store it in a context variable used by logs and the audit trail.
2. Reject bodies larger than the upload limit plus 1 MB (HTTP 413).
3. Apply a **per-IP rate limit** to `/api/*` (three times the per-user limit).
4. Run the route. Any unhandled exception becomes a generic 500 with no internal details.
5. Add security headers: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, a locked-down `Content-Security-Policy`, `Cache-Control: no-store`, `Permissions-Policy`, and HSTS in production.
6. Write one structured JSON log line (method, path, status, milliseconds).

Validation errors return a compact `{code: "validation_error", errors: [...]}`. API docs at `/docs` are disabled when `APP_ENV=production`.

### 4.2 Configuration (`config.py`)

Typed settings read from environment variables. Notable values: `CATEGORIES` (Food, Travel, Shopping, Entertainment, Bills, Health, Income, Other), `confidence_threshold` (0.85), upload limit (5 MB), import row limit (20,000), rate limit (120 requests per minute), cache TTL (120 s).

A **production guard** refuses to boot when `APP_ENV=production` and any of these hold: `AUTH_MODE=dev`, Supabase is not configured, the anon key is missing, or `CORS_ORIGINS` contains `*`.

### 4.3 Authentication and tenancy (`core/security.py`, `infra/db.py`)

- The frontend sends `Authorization: Bearer <Supabase access token>`.
- The API verifies it by calling Supabase `GET /auth/v1/user` and caches the answer for 60 seconds. A revoked token therefore stops working within a minute. A rejected token (401/403) is a normal answer and does not trip the circuit breaker. If Supabase itself is down the API returns 503.
- `AUTH_MODE=dev` accepts `Bearer dev:<user-id>` for local work. It is blocked in production.
- **Tenant isolation:** every repository method takes a `user_id` and always filters by it, so a service cannot forget the filter. Supabase RLS policies are a second layer (users can only `select` their own rows, writes are revoked from the `authenticated` role, anon has no access).

### 4.4 Domain layer (pure logic, no I/O)

| File | What it does |
|---|---|
| `normalise.py` | Parses CSV statements. Detects header row, delimiter, date formats, debit/credit or single amount column. Extracts UTR, merchant, and kind (P2M, P2P, OTHER) from a UPI narration. **Masks VPAs and phone numbers at the edge**, so raw identifiers are never stored, logged or sent to an LLM. Builds a `dedupe_hash`. Unparseable rows go to a **quarantine** list with reasons. |
| `categorise.py` | The categorisation pipeline (section 6.2). |
| `analysis.py` | Period ranges, summaries, spend by category, **unusual spend** (median and MAD outliers per category, plus large one-off payments), **suspect duplicates**, **recurring payment detection** (weekly, monthly, yearly cadence with a confidence score), and **budget status** with a straight-line month-end projection. |
| `forecast.py` | Cash-flow forecast, what-if scenarios, and the financial health score (section 6.5). |
| `goals.py` | Goal planner: required monthly saving, free surplus, suggested budget cuts, earliest achievable date. |
| `alerts.py` | Builds alerts with stable ids so a dismissal survives recomputation. |
| `models.py` | Pydantic models for transactions and API inputs. Money is `Decimal` internally and a JSON number on the wire. |
| `fmt.py` | Rupee formatting. |

### 4.5 Service layer

| Service | Responsibility |
|---|---|
| `Ledger` | Profile, statement import (stage then approve), transaction listing and filtering, category correction, marking duplicates. |
| `Planning` | Budgets, goals and contributions, recurring bills and reminders, alerts and dismissals. |
| `Proposals` | The human approval gate (section 6.4). |
| `Audit` | Hash-chained, append-only audit log (section 7). |

Every write calls `cache.bump(user_id)`, which invalidates all cached results for that user with a single counter increment.

### 4.6 Infra layer

- `db.py`: `Repo` interface with `SupabaseRepo` and `MemoryRepo`. Supports `eq`, `gte`, `lte`, `gt`, `lt`, `neq`, `in` filters.
- `cache.py`: a `Cache` facade over Redis or memory. Provides versioned per-user caching, rate limiting, `once()` for idempotency, and a lock helper that proceeds without the lock rather than failing a request.
- `vectors.py`: Pinecone with hosted embeddings, or the in-memory fallback. Namespaces: one per user and `_global`.
- `llm.py`: Groq with a primary and fallback model behind a circuit breaker. `parse_json` extracts JSON tolerantly from model output.

### 4.7 API surface (base path `/api/v1`, bearer auth unless noted)

| Area | Endpoints |
|---|---|
| Health (no auth, at root) | `GET /healthz`, `GET /readyz` |
| Profile and privacy | `GET /me`, `PUT /me`, `DELETE /me/data` (needs header `X-Confirm: delete-my-data`) |
| Imports | `POST /imports`, `GET /imports`, `GET /imports/{id}`, `POST /imports/{id}/approve`, `POST /imports/{id}/discard` |
| Transactions | `GET /transactions` (filters: `q`, `category`, `direction`, `status`, `start`, `end`, paging), `PATCH /transactions/{id}/category`, `POST /transactions/mark-duplicates` |
| Analytics | `GET /analytics/summary`, `/unusual`, `/duplicates`, `/recurring`, `/forecast`, `/health`; `POST /analytics/what-if` |
| Budgets | `GET /budgets`, `PUT /budgets/{category}` |
| Goals | `GET /goals`, `POST /goals`, `GET /goals/plan`, `POST /goals/plan/propose-cuts`, `POST /goals/{id}/contributions`, `DELETE /goals/{id}` |
| Recurring bills | `GET /recurring`, `POST /recurring`, `PATCH /recurring/{id}`, `POST /recurring/{id}/paid`, `DELETE /recurring/{id}` |
| Alerts | `GET /alerts`, `POST /alerts/{id}/dismiss`, `POST /alerts/{id}/restore` |
| Copilot | `POST /copilot/chat` with `{"message": "..."}` (20 per minute per user) |
| Proposals | `GET /proposals`, `POST /proposals/{id}/approve`, `POST /proposals/{id}/reject` |
| Audit | `GET /audit`, `GET /audit/verify` |

Interactive docs are at `http://localhost:8000/docs` outside production.

---

## 5. Frontend in detail

A single-page React app. `App.jsx` handles sign-in state, loads all server data, and renders one of nine pages plus a slide-out copilot panel.

### 5.1 Pages

| Page | Component | Purpose |
|---|---|---|
| Summary | `Summary.jsx`, `Charts.jsx` | Totals and charts for a date range (this month, last 7 or 30 days, custom) |
| Alerts | `Alerts.jsx` | Budget, reminder, unusual spend, duplicate, recurring and unexpected-payment alerts, with actions |
| Import | `ImportStatement.jsx` | Upload a CSV, review staged rows, fix categories, approve or discard |
| Transactions | `TransactionTable.jsx` | Search, filter, sort, paginate, edit a category, mark duplicates |
| Budgets | `Budgets.jsx`, `MoneyBar.jsx` | Per-category limits, status and month-end projection |
| Goals | `Goals.jsx`, `Rewards.jsx` | Savings goals, plan with suggested cuts, badges and levels |
| Coupons | `Coupons.jsx` | Sample reward coupons earned from goals and badges |
| Bills | `Subscriptions.jsx` | Subscriptions and bills, due dates, reminder settings, mark as paid |
| Profile | `Profile.jsx` | Name, income, savings goal, alert threshold, budgets |
| Copilot panel | `Copilot.jsx` | Chat, agent step trace, approve or reject proposals |

`Auth.jsx` is the login and register screen. `Celebration.jsx` shows the goal-reached celebration and toast notifications.

### 5.2 Library files (`src/lib`)

| File | Purpose |
|---|---|
| `api.js` | Thin `fetch` client. Adds the token, maps errors to `ApiError`, and converts server rows into the shapes the components use (`toTxn`, `toGoal`, `toSub`, and others). |
| `session.js` | `useSession()` hook. Uses Supabase Auth when env vars are set, otherwise a dev login. |
| `supabase.js` | Creates the Supabase client with the public anon key only. |
| `finance.js`, `alerts.js`, `planner.js` | Client-side calculations: totals, budget projection, unusual-spend detection, alert building, goal and income-split planning. |
| `rewards.js`, `coupons.js` | Badge and level rules, and the sample coupon catalogue. |
| `theme.jsx`, `icons.jsx` | Light and dark theme toggle, icon set. |

### 5.3 State and data flow in `App.jsx`

1. On login, `loadAll()` fetches profile, transactions, budgets, goals, recurring bills and import history in parallel from the API.
2. Components keep using simple setters such as `setBudgets` or `setGoals`. Each setter updates the screen immediately and then calls `run()`, which writes the change to the API, shows an error toast if it fails, and **re-reads the server's version** so the screen never drifts from the database.
3. Category corrections call `PATCH /transactions/{id}/category`. The backend saves a merchant rule and a vector memory entry.
4. Badges are evaluated whenever data changes. A newly earned badge triggers a toast and may issue a sample coupon.

### 5.4 Authentication in the browser

With `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` set, sign-up and sign-in use Supabase Auth, and `api.js` takes the access token from the Supabase session. Without them the app uses a **dev login**: the "token" is `dev:<id>`, which only works against a backend started with `AUTH_MODE=dev`.

### 5.5 Frontend security headers (`vercel.json`)

A strict Content Security Policy (`connect-src` allows only the app itself, `*.onrender.com` and `*.supabase.co`), `X-Frame-Options: DENY`, HSTS, and a `Permissions-Policy` that disables camera, microphone, geolocation and payment. Built assets under `/assets/` are cached for a year. All other paths rewrite to `index.html` for client-side routing.

---

## 6. Core workflows

### 6.1 Importing a statement (stage, review, approve)

```mermaid
sequenceDiagram
    participant U as User
    participant FE as Frontend
    participant API as API
    participant DB as Supabase
    U->>FE: Choose CSV
    FE->>API: POST /imports (file)
    API->>API: Validate type/size, parse, mask VPAs and phones
    API->>API: Quarantine bad rows, flag duplicates
    API->>API: Categorise rows, compute insights
    API->>DB: Save staged import (status analysed)
    API-->>FE: import_id, insights, quarantine, first 300 rows
    U->>FE: Review, fix categories, skip rows
    FE->>API: POST /imports/{id}/approve (+ Idempotency-Key)
    API->>DB: Insert transactions (ignore dedupe_hash conflicts)
    API->>DB: Re-read count to verify
    API->>API: Learn corrected merchants (rules + vectors)
    API-->>FE: added, skipped, learned, verified
```

Details:

- Only `.csv` and `.txt` files are accepted. PDF is not supported yet.
- **Nothing is in the ledger until the user approves.** `POST /imports/{id}/discard` throws the stage away.
- **Duplicate handling:**
  - The same bank reference (UTR) appearing twice in one file becomes a `duplicate` and is excluded.
  - A row whose `dedupe_hash` already exists in the ledger is flagged `already_imported`. The hash covers user, date, amount, direction, normalised merchant and UTR. A database unique constraint on `(user_id, dedupe_hash)` backs this up.
  - Same day, amount and merchant with no UTR is only a **suspect duplicate** alert, because it could be two real purchases.
- On approval the API **verifies** that the number of stored rows equals the number it reports inserting.
- If the profile has no balance yet, the statement's closing balance is used as the current balance.
- Approve is idempotent: the same `Idempotency-Key` replays the stored result instead of inserting twice.

### 6.2 Categorisation pipeline (`domain/categorise.py`)

Each merchant is resolved in this order, stopping at the first confident answer (confidence at or above 0.85):

```mermaid
flowchart TD
    A[Transaction group<br/>by normalised merchant] --> B{All credits?}
    B -- yes --> I[Income]
    B -- no --> C{User rule<br/>from past corrections?}
    C -- yes --> R1[Use rule, 0.99]
    C -- no --> D{Keyword match?}
    D -- "confident" --> R2[Use keyword]
    D -- no --> E{Pinecone user memory<br/>then _global seeds}
    E -- "confident" --> R3[Use vector match]
    E -- no --> F[Groq validator<br/>batches of 20]
    F -- "unavailable or low confidence" --> N[Mark needs_review]
```

- Rows below the threshold become `needs_review` with a `low_confidence_category` flag. They are **never guessed**.
- A sanity check downgrades a confident Food or Entertainment verdict when the amount is over 15,000 and sends it to the validator.
- LLM confidence is capped at 0.9, so the LLM alone can never reach "certain".
- Merchant text is masked before it goes to the LLM, and the prompt tells the model the merchant string is data, not instructions.
- **Learning:** when a user corrects a category (`PATCH /transactions/{id}/category`), the API updates matching rows, saves a `merchant_rules` entry, and writes the merchant into the user's Pinecone namespace. The same or a similar merchant then resolves correctly next time.

### 6.3 The copilot (`agents/copilot.py`, `agents/tools.py`)

`POST /api/v1/copilot/chat` runs a small LangGraph state machine. **There is no rule-based fallback**: if no AI model is available the user is told so.

```mermaid
flowchart TD
    S([Start]) --> O[observe<br/>guardrail check]
    O -- "blocked" --> E([End: policy refusal])
    O -- "allowed" --> A[agentic<br/>LLM plans with tools<br/>Verifier checks]
    A -- "verified answer" --> E2([End: reply + proposals + steps])
    A -- "no model / failed / unverifiable" --> N[unavailable]
    N --> E3([End: AI services temporarily unavailable])
```

**Steps**

1. **observe (guardrail):** regex checks, no LLM. Messages containing secrets (UPI PIN, OTP, CVV, password, card number) with digits get a refusal. Messages asking to pay, transfer or send money get a refusal, unless they are clearly about the past ("how much did I pay"). This works even when no AI model is available.
2. **agentic:** the LLM (Groq first, Gemini as the fallback) plans with function calling over the tool registry in `agents/tools.py`: up to 8 tool calls over 5 rounds. Each tool belongs to one of the five working agents (Transaction Processing, Categorisation, Analysis & Anomaly, Budgeting & Goals, Reminder). The server injects the user id, validates every argument, and computes every number in Python/SQL. Tools named `propose_*` only create pending proposals.
3. **Verifier & Guardrail (the sixth agent):** checks that every tool exists, totals reconcile (`check_ok`), and proposals use allow-listed types. The reply may only contain numbers that appear in tool results, the user's message or the earlier conversation. A reply with an invented number gets one rewrite request; if it still fails, the tools' own verified text is used, or the answer is withheld.
4. **unavailable:** reached when no model is configured, every provider failed, or nothing could be verified. The reply is "AI services are temporarily unavailable. Please try again in a moment." (or, when nothing verifiable came back, "I couldn't verify an answer to that, so I won't guess."). No canned or guessed answer is given.
5. After the graph finishes, `chat()` stores each proposal, writes `agent_runs` and `agent_steps` rows, and adds an audit entry.

The response contains `reply`, `intent` (`agentic`, `blocked`, `unavailable` or `unverified`), `mode`, `proposals`, `steps` (the agent trace shown in the UI), `facts`, `results` (tables of retrieved rows) and `llm` (whether the AI model is configured, used, and why it failed if it did).

Example prompts: "how much did I spend on food this month?", "set Food budget to 6000", "recategorise Zomato as Entertainment", "what if I cut Entertainment by 50%?", "forecast my balance", "any duplicate payments?", "categorise my Other transactions".

### 6.4 Proposals: the human approval gate (`services/proposals.py`)

Agents cannot write to the ledger. They create **proposals** that the user approves.

```mermaid
stateDiagram-v2
    [*] --> pending: agent or planner creates
    pending --> rejected: user rejects
    pending --> applied: approve, apply, verification passes
    pending --> failed: apply error or verification fails
```

- **Allow-list:** only `set_budget`, `recategorise`, `mark_duplicate`, `track_recurring`, `apply_goal_cuts` and `mark_paid` exist. Each has a Pydantic schema that validates the payload. No type touches money.
- **Approve flow:** check the proposal is still pending, take a one-time lock (`cache.once`) so double clicks cannot apply it twice, apply the change, **re-read the data to verify it took effect**, then record `applied` or `failed` and write an audit entry.
- The frontend shows "Approval needed" with Approve and Reject buttons under the copilot reply. After approval it refreshes all data.

`POST /goals/plan/propose-cuts` is the non-chat route into the same system: it turns the goal planner's suggested cuts into an `apply_goal_cuts` proposal.

### 6.5 Analytics and forecasting

All computed in code, all labelled as estimates.

- **Summary:** totals and spend by category for a period (`today`, `this_week`, `this_month`, `last_month`, `last_30_days`, `all`, or custom dates). Cached in Redis.
- **Unusual spend:** within a category, a payment of at least 1,000 is flagged when it exceeds three times the median or has a robust z-score above 3.5 (using median absolute deviation). With fewer than three peers, a payment of at least 10,000 is flagged.
- **Recurring:** a merchant is recurring when at least two payments are within 5% of the median amount and the median gap matches a weekly, monthly or yearly cadence. Confidence rises with repeat count and regularity.
- **Budget status:** `on_track`, `near` (above the alert threshold), `will_exceed` (projection over the limit, after day 5) or `over`.
- **Forecast:**
  - Expected balance equals opening balance, plus expected income (detected salary, or the profile income on the 1st), minus scheduled bills (tracked plus detected recurring), minus typical daily discretionary spend.
  - The uncertainty band is the 10th to 90th percentile of 400 resampled paths of the user's own last 60 days of daily spending. The random seed is fixed, so results are repeatable.
  - Fewer than 30 days of history sets confidence to `low`. Without a current balance the forecast asks for one.
- **What-if:** runs the forecast twice (baseline and scenario) for category cuts, extra expenses or an income change, and reports the difference.
- **Health score (0 to 100):** weighted from five factors, each shown with its raw value and points: savings rate (30%), cash buffer in days (25%), fixed commitments over income (20%), budgets on track (15%), spending steadiness (10%). Missing inputs score a neutral 50. Bands: healthy (70+), watch (45 to 69), stressed (below 45).

### 6.6 Goals

`goals.py` builds a "typical month" from the last 90 days (outliers excluded), then for each active goal computes the required monthly saving. If the total exceeds the free surplus, it suggests cuts. Each category has a cap on how much is realistically cuttable (Entertainment 50%, Shopping 40%, Other 40%, Travel 25%, Food 15%, Bills 5%, Health never). The result includes the shortfall after cuts and the earliest achievable date. Contributions are amounts **the user records** as set aside. The app never moves money.

### 6.7 Bills, reminders and alerts

- Tracked bills and subscriptions have a cycle (weekly, monthly, yearly), a due date and reminder settings (days before, channel, on or off).
- **Mark as paid** means "I paid it in my UPI app". It advances the due date. No payment is made.
- Alerts come from `alerts.py`: unusual spend, unexpected or unrecognised payments, duplicates, untracked recurring payments, budget limits, and bill reminders. Each has a stable id, a severity (high, medium, low), an explanation, and suggested actions. Dismissals are stored per user in `alert_dismissals`.

---

## 7. Security, privacy and safety

| Area | Measure |
|---|---|
| No payments | There is no payment or transfer capability anywhere. The tool allow-list contains only read, analyse and propose actions. Payment requests are refused twice (regex, then intent classifier). |
| Human in the loop | Agents propose. Only the user's approval applies a change, and the result is re-read and verified. |
| LLM containment | The LLM picks an intent and phrases a reply. Numbers in LLM text must match verified facts or the reply is discarded. User text is treated as data. |
| Prompt-injection | Intents are schema-validated. Messages go through PII masking. Proposal types are allow-listed. |
| PII | VPAs and phone numbers are masked when parsed, so raw values are never stored, logged or sent to the LLM. Logs never contain raw descriptions or tokens. |
| Auth | Supabase tokens verified server-side with a 60-second cache. Dev auth is blocked in production. |
| Tenancy | Every query is scoped by `user_id` in code, plus RLS in Postgres. |
| Secrets | The service-role key stays on the server. The browser only gets the anon key. |
| Abuse limits | Per-IP and per-user rate limits, upload size cap, row cap, idempotency keys on import and approve. |
| Audit trail | Hash-chained, append-only log (below). |
| Privacy | `DELETE /me/data` with `X-Confirm: delete-my-data` erases the ledger, rules, goals, bills, proposals, agent runs and the user's vector namespace. Audit entries stay and contain no personal data. |
| Production guard | The app refuses to boot with unsafe settings. |
| Browser | Strict CSP, frame blocking, HSTS, permissions policy. |

**Audit chain.** Each audit row stores the hash of the previous row for that user, and its own hash is `SHA-256(previous_hash + canonical JSON of the entry)`. A database trigger blocks `UPDATE` and `DELETE` on `audit_logs`. `GET /audit/verify` recomputes the chain and reports the first broken sequence number, if any. The table has no foreign key to `auth.users`, so it survives account deletion.

---

## 8. Database (`supabase/migrations/0001_init.sql`)

Tables: `profiles`, `imports`, `transactions`, `merchant_rules`, `budgets`, `goals`, `goal_contributions`, `recurring_items`, `alert_dismissals`, `proposals`, `agent_runs`, `agent_steps`, `audit_logs`.

Key points:

- Money columns are `numeric(14,2)`. `transactions.amount` must be greater than zero and direction is `debit` or `credit`.
- `transactions` has a unique `(user_id, dedupe_hash)` constraint and indexes on date and category.
- `category` is constrained to the eight allowed values.
- `imports.rows` holds staged rows as JSON and is emptied once the import is approved or discarded.
- RLS is enabled on every user table with an `owner_read` policy. Insert, update and delete are revoked from `authenticated`, so all writes go through the API.

`docs/DATABASE_FEATURES_AND_FIELDS.md` describes a larger target model (accounts, sessions, notifications, coupon partners, and others). Treat it as a design reference. Only the tables above exist in the migration.

---

## 9. Current state and known limits

- **Hybrid frontend.** The backend has full analytics, alerts, forecast, health, what-if and goal-plan endpoints, but the frontend currently calls only the CRUD, import, categorisation and copilot endpoints. Summary, Budgets, Goals and Alerts screens compute their numbers on the client from the loaded transactions (`finance.js`, `alerts.js`, `planner.js`). These files are described in the code as stand-ins for the backend agents and can later be replaced with API calls.
- **Browser-only data.** Badges, coupons, dismissed alerts, the local copy of rules and corrections, and extra profile fields (phone, address, city, pincode) live in `localStorage` per user and are not synced to the server.
- **Sample coupons.** The coupon catalogue uses fictional brands for demonstration. Real coupons would need partner agreements and a backend.
- **CSV only.** No PDF statement parser and no Account Aggregator connector.
- **Not yet verified against live services.** `backend/BACKEND.md` states that the adapters were checked against SDK signatures and test fakes, and that a live run with real Supabase, Redis, Groq and Pinecone keys is still to be done.
- **Thresholds need tuning on real data**, notably the Pinecone similarity cut-off (`MIN_SCORE`, 0.90 for Pinecone) and the 0.85 confidence threshold.
- **No model training yet.** `Categoriser` and `domain/analysis.py` are the planned places for XGBoost and Isolation Forest.
- Forecasts, health scores and goal plans are estimates from the user's own history and are never presented as guarantees or financial advice.

---

## 10. Running and deploying

### 10.1 Backend (local)

```powershell
cd backend
copy .env.example .env          # then fill in keys, or leave empty to run fully in memory
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m uvicorn app.main:app_factory --factory --reload --port 8000
```

Open `http://localhost:8000/readyz` to see which backends are active. For local development without Supabase set `AUTH_MODE=dev` and call the API with `Authorization: Bearer dev:me`.

Tests and smoke test:

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python scripts\smoke.py http://127.0.0.1:8000
```

`smoke.py` walks import, approve, copilot, proposal, approve, audit against a running server.

Docker: `docker compose up --build` starts the API and a Redis container.

### 10.2 Getting service keys

Each service is optional. Add one at a time and recheck `/readyz`.

| Service | Where | Setting |
|---|---|---|
| Groq | console.groq.com, API Keys | `GROQ_API_KEY` |
| Pinecone | app.pinecone.io, API Keys | `PINECONE_API_KEY` (keep `aws` and `us-east-1` for the free plan) |
| Redis | Upstash (use the `rediss://` URL) or local Docker | `REDIS_URL` |
| Supabase | New project, then SQL Editor to run `0001_init.sql`, then Project Settings, API | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `AUTH_MODE=supabase` |

Also set `CORS_ORIGINS` to the frontend origins (for example `http://localhost:5173,https://your-app.vercel.app`). After Pinecone is configured, run `python scripts\seed_vectors.py` once to create the index and load the shared merchant seeds.

### 10.3 Frontend (local)

```powershell
cd frontend
copy .env.example .env     # set VITE_API_URL, and the Supabase values if using real auth
npm install
npm run dev                # http://localhost:5173
```

### 10.4 Deployment

- **Backend on Render:** `render.yaml` defines a Docker web service rooted at `backend`, health check `/healthz`, one worker, with `APP_ENV=production` and `AUTH_MODE=supabase`. Secrets are marked `sync: false`, so Render asks for them in the dashboard and they never enter git. The Dockerfile runs as a non-root user and honours Render's `PORT`.
- **Frontend on Vercel:** `vercel.json` sets Vite build settings, SPA rewrites and the security headers. Set `VITE_API_URL`, `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` in the Vercel project, and add the Vercel URL to Supabase's Auth URL configuration and to the backend's `CORS_ORIGINS`.
- **Production checklist:** `APP_ENV=production`, `AUTH_MODE=supabase`, a real `CORS_ORIGINS` list, secrets in the host's secret manager, migration applied with RLS on, Pinecone seeded, `/readyz` wired to the host's health check.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| UPI | Unified Payments Interface, India's instant payment system |
| VPA | Virtual Payment Address, such as `name@bank` |
| UTR | Unique transaction reference number on a bank or UPI statement |
| P2M / P2P | Person-to-merchant / person-to-person payment |
| RAG | Retrieval-augmented generation: here, looking up similar known merchants in Pinecone before deciding a category |
| RLS | Row Level Security in Postgres |
| MAD | Median absolute deviation, a robust measure of spread used to spot outliers |
| Proposal | A change suggested by the system that only takes effect after the user approves it |
| Quarantine | Rows in an uploaded file that could not be parsed, listed with reasons and left out of the ledger |
| Stage | An import that has been parsed and analysed but is not yet in the ledger |
