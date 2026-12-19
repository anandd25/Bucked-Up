# BUCKED UP backend

FastAPI service for the UPI Spend Copilot. It follows the architecture in `LAGCHAIN.pptx`:
one orchestrator, specialised agents, a verifier, shared memory, and a human approval gate on every change.

| Concern | Choice |
|---|---|
| API | FastAPI (sync endpoints, threadpool) |
| Orchestration | LangGraph state machine: observe → understand → delegate → verify → (re-plan) → compose → update |
| LLM | Groq (`openai/gpt-oss-120b`, then `llama-3.3-70b-versatile`), then Gemini (`gemini-3.8-flash`, `gemini-3.1-flash-lite`) as the fallback, each behind a circuit breaker |
| Database and auth | Supabase (Postgres with RLS, Supabase Auth tokens) |
| Cache, rate limits, idempotency, locks | Redis (graceful degradation if down) |
| RAG memory | Pinecone with Pinecone-hosted pre-trained embeddings (`multilingual-e5-large`), one namespace per user plus `_global` |
| ML | Pre-trained only. No model training in this batch (see below) |

## Run it

```powershell
cd backend
python -m venv .venv ; .\.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env          # leave keys empty to run fully in memory
.\.venv\Scripts\python -m uvicorn app.main:app_factory --factory --reload
# docs: http://localhost:8000/docs   (disabled when APP_ENV=production)
```

With no keys set, storage, cache and vector memory run in memory. The copilot needs an AI model (Groq or Gemini key); without one it replies "AI services are temporarily unavailable". The tests use scripted models.
`AUTH_MODE=dev` accepts `Authorization: Bearer dev:<any-user-id>` for local work. The app refuses to start in production with it.

Try it: `curl -H "Authorization: Bearer dev:me" -F file=@sample_data/statement_sample.csv localhost:8000/api/v1/imports`,
then approve with `POST /api/v1/imports/{id}/approve`, then `POST /api/v1/copilot/chat {"message":"how much did I spend on food this month?"}`.

## Setting up the services

1. **Supabase**: create a project, run `supabase/migrations/0001_init.sql` in the SQL editor, then set `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `AUTH_MODE=supabase`. The frontend signs users in with Supabase Auth and sends the access token as `Authorization: Bearer <jwt>`.
2. **Redis**: any Redis (Upstash, Redis Cloud, `docker compose up redis`). Set `REDIS_URL`.
3. **Groq**: set `GROQ_API_KEY`.
4. **Pinecone**: set `PINECONE_API_KEY`, then `python scripts/seed_vectors.py` once. It creates the serverless index (1024 dims, cosine) and loads the shared merchant seeds.
5. Set `APP_ENV=production` for deployment. It enforces Supabase, a non-wildcard CORS list and disables dev auth and the docs.

Container: `docker compose up --build` (API + Redis).

## How a request flows

- **Import** `POST /imports` parses the CSV (masking VPAs and phone numbers at the edge), dedupes, categorises and analyses it, then **stages** it. Nothing is stored in the ledger until `POST /imports/{id}/approve`. Rows that cannot be parsed go to a quarantine list with reasons.
- **Categorisation** (`domain/categorise.py`): your rules, keywords, Pinecone memory (your past corrections), Pinecone seeds (pre-trained embeddings), then the Groq validator for anything below 0.85 confidence. If the LLM is unavailable the row is flagged for review, never guessed. One correction (`PATCH /transactions/{id}/category`) is saved as a rule and into vector memory.
- **Copilot** `POST /copilot/chat`: the LLM only classifies intent and words the reply. Every number comes from SQL/Python in `domain/`. The reply is rejected if it quotes a number that is not in the verified facts. Changes become **proposals**; `POST /proposals/{id}/approve` applies them, then re-reads the data to verify.
- **No payment capability exists.** The tool registry has no payment or transfer tool, payment requests are refused by a deterministic guardrail, and "mark as paid" only records that you paid.

## Reliability and security

- Circuit breakers and retries with backoff around Supabase, Groq, Pinecone, Redis and the auth call. Redis down means cache misses, not errors. Groq down means Gemini answers; if both are down the copilot says AI services are temporarily unavailable. Pinecone down means the memory step is skipped.
- Tenancy is enforced in the repository layer (every query is scoped by `user_id`) and again by Supabase RLS.
- Per-IP and per-user rate limits, idempotency keys on import and approve, size limits, strict security headers, JSON logs with a `trace_id` (never raw descriptions or tokens).
- Hash-chained, append-only audit log (`GET /audit/verify`). `DELETE /me/data` erases a user's data and vector memory (audit entries stay and hold no personal data).
- Tokens are verified by asking Supabase Auth and cached for 60 s, so a revoked token stops working within a minute.

## Endpoints (all under `/api/v1`, bearer auth)

`/me` · `/imports` · `/transactions` · `/analytics/{summary,unusual,duplicates,recurring,forecast,health}` · `POST /analytics/what-if` · `/budgets` · `/goals` (+ `/plan`, `/plan/propose-cuts`, `/{id}/contributions`) · `/recurring` · `/alerts` · `/copilot/chat` · `/proposals` · `/audit` · `GET /healthz`, `GET /readyz` (no auth).

## Tests

`scripts/run_tests.ps1` (or `pytest`) runs 90+ offline tests: parsing, categorisation, analysis, forecasting, API flows, copilot guardrails, adapter request shaping against the installed SDKs. They use in-memory backends and a scripted LLM.

## Known limits (be honest in the demo)

- **Untested against live services here.** Supabase, Redis, Groq and Pinecone were not reachable from the build environment, so those adapters are verified against the SDK signatures and fakes, not live. Run the checklist below once you have keys.
- **No model training yet.** Categorisation uses rules, keywords, Pinecone's pre-trained embeddings and Groq. Anomalies use robust statistics (median/MAD) and forecasts a seeded bootstrap, so there is no XGBoost or Isolation Forest until the next batch. The `Categoriser` and `domain/analysis.py` are the seams to plug trained models into.
- **Thresholds need tuning on real data**: `MIN_SCORE` in `domain/categorise.py` (Pinecone similarity 0.90) and the 0.85 confidence cut-off.
- **CSV only.** PDF statements and the Account Aggregator connector are not built.
- Forecasts and health scores are estimates built from your history. They are labelled as such and never presented as guarantees.

### First live check (10 minutes)

1. `GET /readyz` shows `storage: supabase`, `cache: redis`, `vectors: pinecone`, `llm: configured`.
2. Upload the sample CSV, approve it, ask the copilot a spending question and compare its figure with `GET /analytics/summary`.
3. Correct one category and re-import a similar merchant: it should now resolve via `memory`.
