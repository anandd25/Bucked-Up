# BUCKED UP backend: full guide

This document explains what the backend does, how the code is organised, how a request moves through it, and how to get API keys and run it. For a shorter quick start see `README.md`.

---

## 1. What it is

A FastAPI service behind the UPI Spend Copilot. It follows the agentic architecture in `LAGCHAIN.pptx`:

- One **orchestrator** (a LangGraph state machine) that understands a request and delegates.
- **Specialised steps** for categorising, analysing, forecasting, planning.
- A **verifier** that rejects any reply containing a number the code did not compute.
- **Shared memory** (Pinecone) that learns from the user's corrections.
- A **human approval gate**: the copilot proposes, the user approves, only then is anything changed.
- **No payment capability at all.** It reads statements and gives advice. It never moves money.

| Concern | Choice |
|---|---|
| API | FastAPI, sync endpoints (run in FastAPI's threadpool) |
| Orchestration | LangGraph: observe → understand → delegate → verify → (re-plan) → compose → update |
| LLM | Groq (`openai/gpt-oss-120b`, then `llama-3.3-70b-versatile`), with Gemini (`gemini-3.8-flash`, then `gemini-3.1-flash-lite`) as the fallback provider |
| Database and auth | Supabase (Postgres, Row Level Security, Supabase Auth) |
| Cache, rate limits, idempotency | Redis |
| RAG memory | Pinecone with hosted pre-trained embeddings (`multilingual-e5-large`, 1024 dims) |
| ML | Pre-trained models only. Training is deferred to the next batch |

---

## 2. Folder map

```
backend/
├─ app/
│  ├─ main.py            app factory: middleware, routers, error handlers
│  ├─ config.py          typed settings read from .env (+ production safety checks)
│  ├─ container.py       builds the real or in-memory services once at startup
│  ├─ deps.py            FastAPI dependencies: current user, rate limiting
│  ├─ core/              resilience (retry, circuit breaker), logging, errors, security, JSON serialisation
│  ├─ infra/             adapters for the outside world
│  │   ├─ db.py            SupabaseRepo / MemoryRepo
│  │   ├─ cache.py         RedisCache / MemoryCache
│  │   ├─ vectors.py       PineconeVectors / MemoryVectors
│  │   └─ llm.py           GroqLLM / NullLLM
│  ├─ domain/            pure logic, no I/O. Easy to test
│  │   ├─ normalise.py     CSV parsing, VPA/phone masking, quarantine of bad rows
│  │   ├─ categorise.py    category pipeline and merchant rules
│  │   ├─ analysis.py      summaries, unusual spends, duplicates, recurring detection
│  │   ├─ forecast.py      month-end forecast, what-if, financial health score
│  │   ├─ goals.py         goal planner and suggested cuts
│  │   └─ alerts.py        alerts and reminders
│  ├─ services/          business operations that use repo + domain
│  │   ├─ ledger.py        imports, transactions, corrections, profile, data erase
│  │   ├─ planning.py      budgets, goals, recurring bills
│  │   ├─ proposals.py     create / approve / reject / apply / verify proposals
│  │   └─ audit.py         hash-chained audit log
│  ├─ agents/
│  │   ├─ guardrail.py     blocks payment and credential requests (regex, no LLM)
│  │   ├─ tools.py         the tool registry the LLM calls (five working agents)
│  │   └─ copilot.py       the LangGraph orchestrator
│  └─ routers/           HTTP endpoints (core.py, finance.py)
├─ supabase/migrations/0001_init.sql   tables, RLS policies, append-only audit trigger
├─ scripts/              seed_vectors.py, smoke.py, make_sample_statement.py, run_tests.ps1
├─ sample_data/          statement_sample.csv
├─ tests/                offline tests (scripted LLMs, in-memory backends)
├─ .env.example          every setting, documented
├─ Dockerfile, docker-compose.yml
└─ requirements.txt, requirements-dev.txt
```

---

## 3. The four swappable services

Each outside service has a real adapter and an in-memory fallback. The `*_BACKEND=auto` setting picks the real one only when its keys exist. This means you can run the whole API with an empty `.env`.

| Service | Real | Fallback | If the real one fails at runtime |
|---|---|---|---|
| Storage | Supabase | in-memory dict | request errors (data must not be lost silently) |
| Cache | Redis | in-memory | treated as a cache miss, request still works |
| Vectors | Pinecone | hashed n-gram memory | memory step skipped |
| LLM | Groq, then Gemini | none | the copilot replies "AI services are temporarily unavailable" (no rule-based answers). Category rules still work. |

All calls to outside services go through retries with backoff and a circuit breaker (`core/resilience.py`), so one slow service does not freeze the API.

---

## 4. How the main flows work

### 4.1 Importing a statement
1. `POST /api/v1/imports` with a CSV file.
2. The parser reads rows, masks VPAs and phone numbers, and sends unparseable rows to a **quarantine** list with reasons.
3. Duplicates are flagged: the same UTR twice is a `duplicate`. Same day, amount and merchant without a UTR is only a "suspect duplicate" alert.
4. Each row is categorised and analysed.
5. The result is **staged** in `imports`. Nothing is in the ledger yet.
6. `POST /api/v1/imports/{id}/approve` writes the rows to `transactions`, then re-reads them to verify. `POST .../discard` throws the stage away.

### 4.2 Categorisation (`domain/categorise.py`)
Order of attempts, stopping at the first confident answer:
1. The user's own **rules** (saved from past corrections).
2. **Keywords** (Swiggy, Uber, Netflix and so on).
3. **Pinecone user memory**: the user's previously corrected merchants.
4. **Pinecone `_global` seeds**: shared merchant examples, matched with pre-trained embeddings.
5. **Groq validator** for anything under 0.85 confidence.

**AI layer for low-confidence rows.** A row below 0.85 is not dumped into Other. It keeps the best available guess and is marked `needs_review`:
- Registered company names seen in narrations (Jubilant Foodworks = Domino's, Bundl = Swiggy, ANI = Ola, Bigtree = BookMyShow ...) are recognised with high confidence.
- Everyday words (sweets, medicals, petroleum, garments, a P2P note like "lunch") give a weak guess (0.72).
- With Pinecone, a weaker embedding match (similarity 0.80 to 0.90) is also used as a guess.
- The Groq validator then sees merchant, masked narration, P2P/P2M, direction and amounts, and confirms or corrects. An unsure "Other" from the model never overwrites a guess. Its confidence is capped at 0.9.
- P2P transfers to a person with no note stay in Other: there is nothing to infer from.

Rows imported before, or while Groq was off, can be re-run: `POST /transactions/ai-categorise` (Transactions page, "Suggest categories", or ask the copilot "categorise my Other transactions"). It returns the suggestions and ONE pending proposal; approving applies them, verifies them, and learns a rule for shops (never for a person's UPI handle). Your own corrections are never changed. When the user fixes a category with `PATCH /transactions/{id}/category`, the fix is saved as a rule and into vector memory, so the same merchant resolves correctly next time.

### 4.3a Six agents and the tool registry (`agents/tools.py`)
The orchestrator plans with **function calling** over a registry of tools (Groq first, Gemini as the fallback). Each tool belongs to one agent:

| Agent | Tools (read = looks up data, propose = prepares a change for approval) |
|---|---|
| 1 Transaction Processing | `list_imports`, `review_queue` (read); `propose_mark_duplicate` |
| 2 Categorisation | `category_breakdown`, `list_category_rules` (read); `propose_recategorise_merchant`, `propose_recategorise_transactions`, `propose_ai_categorise` |
| 3 Analysis & Anomaly | `search_transactions`, `spending_summary`, `top_merchants`, `compare_periods`, `unusual_expenses`, `find_duplicates`, `recurring_charges`, `financial_health` (read) |
| 4 Budgeting & Goals | `budget_status`, `goal_plan`, `forecast_balance`, `what_if` (read); `propose_set_budget`, `propose_goal_cuts` |
| 5 Reminder | `upcoming_bills` (read); `propose_reminder`, `propose_mark_paid` |
| 6 Verifier & Guardrail | Not callable. It checks every call: tool exists, arguments valid, totals reconcile, proposal type allow-listed, every number in the reply comes from a tool result |

How one message runs: the model may call up to 8 tools over 5 rounds (for example "find my biggest payment, then move it to Other" = `search_transactions` then `propose_recategorise_transactions`). The server injects the user id, so a tool can only read that user's rows. If the reply quotes a number no tool returned, the verifier asks for one rewrite and otherwise uses the tools' own verified text. **There is no rule-based fallback**: if no AI model answers, the copilot replies "AI services are temporarily unavailable. Please try again in a moment." If a model answered but nothing could be verified, it says it can't verify an answer instead of guessing.

Changes are never applied by the copilot. Every `propose_*` tool creates a pending proposal; the chat shows Approve / Reject; approval applies the change and re-reads it to verify. Retrieved rows are returned as `results` tables, shown under the reply.

### 4.3 The copilot (`agents/copilot.py`)
`POST /api/v1/copilot/chat` runs this graph:

1. **Guardrail** (`observe`): payment, transfer and credential requests are refused immediately. This is deterministic and works even with no AI model.
2. **Agentic**: the LLM calls tools (section 4.3a) to read data and prepare changes. Every number comes from the tools.
3. **Verifier**: checks tools, totals, proposal types and that the reply only quotes verified numbers.
4. **Unavailable**: if there is no model, it failed, or nothing could be verified, the user gets a plain "temporarily unavailable" or "can't verify" message.
5. **Update**: a useful change becomes a **proposal**, never an action.

The response includes `llm`: whether an AI model is configured and used, and the reason when a provider failed. The chat shows it as a banner.

### 4.4 Proposals and the audit log
- `GET /proposals` lists pending suggestions.
- `POST /proposals/{id}/approve` applies the change, then reads it back to confirm it took effect. `.../reject` drops it.
- Every important event is written to `audit_logs`. Each entry stores a hash of the previous one, and the table is append-only (database trigger). `GET /audit/verify` re-checks the chain.

### 4.5 Analytics (all computed in code)
- **Summary**: totals by category and period.
- **Unusual**: spends far from the user's normal, using median and MAD (a robust statistic).
- **Recurring**: detects subscriptions and repeat bills.
- **Forecast**: seeded bootstrap of past spending to estimate month end, with a range.
- **What-if**: change a category or income and see the effect.
- **Health**: transparent weighted score (savings rate, budget adherence, bills coverage, and similar).

These are estimates from the user's own history and are labelled so.

---

## 5. Security and reliability

- **Auth**: the bearer token is checked by asking Supabase (`GET /auth/v1/user`), cached 60 seconds. A revoked token stops working within a minute. `AUTH_MODE=dev` is for local work only and the app refuses to start with it when `APP_ENV=production`.
- **Tenant isolation**: every repository call is scoped by `user_id`. Supabase RLS is a second layer.
- **Service-role key** is used only on the server. Never send it to the frontend.
- **Rate limits** per IP and per user, **idempotency keys** on import and approve, upload size limits, security headers.
- **Logs** are JSON with a `trace_id`. They never contain raw descriptions or tokens.
- **Privacy**: `DELETE /api/v1/me/data` (with a confirm header) erases a user's ledger, rules, goals and vector memory. Audit entries stay and contain no personal data.
- **Production guard** (`config.py`): refuses to boot with dev auth, without Supabase, without the anon key, or with `*` in CORS.

---

## 6. API reference (base path `/api/v1`, bearer auth unless noted)

| Area | Endpoints |
|---|---|
| Health (no auth, at the root, not under `/api/v1`) | `GET /healthz`, `GET /readyz` (shows which backends are active) |
| Profile | `GET /me`, `PUT /me`, `DELETE /me/data` |
| Imports | `GET /imports` (approved history), `POST /imports`, `GET /imports/{id}`, `POST /imports/{id}/approve`, `POST /imports/{id}/discard` |
| Transactions | `GET /transactions` (filters: q, category, direction, status, start, end), `PATCH /transactions/{id}/category`, `POST /transactions/mark-duplicates`, `POST /transactions/ai-categorise` |
| Analytics | `GET /analytics/summary`, `/unusual`, `/duplicates`, `/recurring`, `/forecast`, `/health`; `POST /analytics/what-if` |
| Budgets | `GET /budgets`, `PUT /budgets/{category}` |
| Goals | `GET/POST /goals`, `GET /goals/plan`, `POST /goals/plan/propose-cuts`, `POST /goals/{id}/contributions`, `DELETE /goals/{id}` |
| Recurring bills | `GET/POST /recurring`, `PATCH /recurring/{id}` (reminder settings), `POST /recurring/{id}/paid`, `DELETE /recurring/{id}` |
| Alerts | `GET /alerts`, `POST /alerts/{id}/dismiss`, `POST /alerts/{id}/restore` |
| Copilot | `POST /copilot/chat` with `{"message": "..."}` |
| Proposals | `GET /proposals`, `POST /proposals/{id}/approve`, `POST /proposals/{id}/reject` |
| Audit | `GET /audit`, `GET /audit/verify` |

Interactive docs are at `http://localhost:8000/docs` (disabled in production).

---

## 7. Database tables (`supabase/migrations/0001_init.sql`)

`profiles`, `imports`, `transactions`, `merchant_rules`, `budgets`, `goals`, `goal_contributions`, `recurring_items`, `alert_dismissals`, `proposals`, `agent_runs`, `agent_steps`, `audit_logs`.

All user tables have RLS on, so a user can only see their own rows. `audit_logs` has no foreign key to `auth.users` and a trigger that blocks update and delete.

---

## 8. Getting your API keys

Do these in any order. You can start with none: the API runs in memory. Add one service at a time and check `GET /readyz` after each.

### Step 0. Create `.env`
```powershell
cd backend
copy .env.example .env
```
Open `backend\.env` in the editor and fill in values as below. Do not add quotes or spaces around `=`. `.env` is already in `.gitignore`.

### 8.1 Groq (LLM). Free, 2 minutes
1. Go to https://console.groq.com and sign in.
2. Open **API Keys** → **Create API Key**. Name it `bucked-up`.
3. Copy the key now (starts with `gsk_`). It is shown once.
4. In `.env`:
   ```
   GROQ_API_KEY=gsk_xxxxxxxxxxxxxxxx
   ```
   Leave `GROQ_MODEL` (`openai/gpt-oss-120b`) and `GROQ_FALLBACK_MODEL` as they are. If you set them on Render, they override these defaults.

### 8.1b Gemini (fallback LLM). Free tier
1. Go to https://aistudio.google.com/apikey and create an API key. Never paste it into chat, code or git.
2. In `.env` (and in Render, under Environment): `GEMINI_API_KEY=...`
3. The copilot tries Groq first. If Groq fails (bad key, rate limit, outage) or has no key, Gemini answers, and the chat shows a note saying which provider failed. `LLM_BACKEND=groq` or `gemini` forces one provider.
4. Free-tier prompts may be used by Google to improve its products (outside the EEA, Switzerland and the UK). VPAs and phone numbers are already masked before any LLM call, but treat the free tier as non-private.

### 8.2 Pinecone (RAG memory). Free Starter plan
1. Go to https://app.pinecone.io and sign up.
2. Open **API Keys** → copy the default key (or create one).
3. In `.env`:
   ```
   PINECONE_API_KEY=pcsk_xxxxxxxx
   ```
   Keep `PINECONE_CLOUD=aws` and `PINECONE_REGION=us-east-1`. These match the free plan.
4. You do **not** create the index by hand. The seed script does it (step 8.6).
5. You do not need an OpenAI or other embedding key. Pinecone hosts `multilingual-e5-large`.

### 8.3 Redis (Upstash). Free tier
1. Go to https://console.upstash.com and sign in.
2. **Create Database** → type **Redis**, pick a region near you, leave TLS on.
3. On the database page find the connection URL. Use the TLS form with the `rediss://` prefix:
   ```
   REDIS_URL=rediss://default:YOUR_PASSWORD@YOUR-HOST.upstash.io:6379
   ```
4. Local alternative with Docker: `docker run -p 6379:6379 redis:7` and `REDIS_URL=redis://localhost:6379/0`.

### 8.4 Supabase (database + login). Free tier
1. Go to https://supabase.com → **New project**. Save the database password somewhere safe. Wait until the project finishes provisioning.
2. **Create the tables**: left menu **SQL Editor** → **New query** → paste the whole of `backend/supabase/migrations/0001_init.sql` → **Run**. You should see "Success".
3. Get the keys: **Project Settings** → **API** (or **API Keys**).
   - **Project URL** → `SUPABASE_URL`
   - **anon / publishable key** → `SUPABASE_ANON_KEY`
   - **service_role / secret key** → `SUPABASE_SERVICE_ROLE_KEY`
4. In `.env`:
   ```
   SUPABASE_URL=https://abcdefgh.supabase.co
   SUPABASE_ANON_KEY=eyJ...
   SUPABASE_SERVICE_ROLE_KEY=eyJ...
   AUTH_MODE=supabase
   ```
   The service-role key bypasses security rules. Keep it on the server only, never in the frontend or in git.
5. **Auth**: **Authentication** → **Providers** → keep Email enabled. For quick testing turn off "Confirm email". Under **URL Configuration** add your frontend URL (`http://localhost:5173` and your Vercel URL).
6. The frontend signs users in with the anon key and sends `Authorization: Bearer <access_token>` to this API. (The current frontend still uses localStorage; wiring it is the next task.)

Supabase's dashboard may label the new keys "publishable" and "secret". If it shows both new and legacy keys, use the legacy `anon` and `service_role` JWT keys, which the Supabase client library in this project is built for.

### 8.5 CORS
Set the origins that may call the API:
```
CORS_ORIGINS=http://localhost:5173,https://your-app.vercel.app
```

### 8.6 Load starting data into Pinecone (once)
```powershell
cd backend
.\.venv\Scripts\python scripts\seed_vectors.py
```
This creates the index (1024 dims, cosine, serverless) and loads the shared merchant examples into the `_global` namespace.

---

## 9. Run, test, verify

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt

# start the API
.\.venv\Scripts\python -m uvicorn app.main:app_factory --factory --reload --port 8000

# in another terminal: tests and smoke test
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python scripts\smoke.py http://127.0.0.1:8000
```

Docker: `docker compose up --build` starts the API and a Redis.

**Check the real services are connected.** Open `http://localhost:8000/readyz` and look for:
```
storage: supabase   cache: redis   vectors: pinecone   llm: configured
```
Any value showing `memory` or `none` means the keys for that service are missing or the backend setting forces the fallback.

**First live check (10 minutes)**
1. Readiness shows the four real services.
2. Upload `sample_data/statement_sample.csv`, approve it, ask the copilot "how much did I spend on food this month?" and compare with `GET /analytics/summary`.
3. Correct one category, import a similar merchant, and confirm it resolves through memory.

**Quick local call with dev auth** (`AUTH_MODE=dev`):
```powershell
curl.exe -H "Authorization: Bearer dev:me" -F file=@sample_data/statement_sample.csv http://localhost:8000/api/v1/imports
```

---

## 10. Production checklist

- `APP_ENV=production`, `AUTH_MODE=supabase`, a real `CORS_ORIGINS` list.
- Secrets in the host's secret manager (Render, Railway, Fly, AWS and so on), not in a file.
- Supabase migration applied, RLS confirmed on.
- Pinecone seeded.
- `/readyz` wired to the host's health check.

---

## 11. Known limits

- **Not tested against live Supabase, Redis, Groq or Pinecone yet.** The adapters were checked against SDK signatures and test fakes. Run the live check above once you have keys, and report any failure.
- **No model training yet.** XGBoost and Isolation Forest are planned for the next batch. `Categoriser` and `domain/analysis.py` are where they plug in.
- **CSV only.** No PDF statement parser or Account Aggregator connector.
- **Thresholds need tuning on real data**: the Pinecone similarity cut-off (`MIN_SCORE` in `domain/categorise.py`) and the 0.85 confidence threshold.
- Forecasts and health scores are estimates and are never presented as guarantees.
