# Dellivery NDR Rescue

Production-grade, microservice-based AI rescue agent for failed Cash-on-Delivery (COD) shipments, built for the India AI Open Round 2 (FDE Build) pilot with Dellivery.

It contacts NDR customers in **English, Hinglish (Roman), Hindi (Devanagari), and Tamil (Tamil script)**, enforces zero-LLM legal/brand safety guardrails, validates IST delivery windows (no Sundays) and live pincode serviceability, commits **idempotent** TMS write-backs, and gives the NDR desk a live Ops Console with one-click Human Takeover and real-time **₹ cost per rescued shipment**.

## Documentation
- [docs/discovery.md](docs/discovery.md) — Stakeholder brief, Pilot Pack v1.1 baseline metrics, targets, scope, and risks.
- [ARCHITECTURE.md](ARCHITECTURE.md) — Microservice topology diagram, idempotency design, API reference, and real-carrier TMS swap guide.

## Repository Layout
```text
├── packages/common/          # Shared Pydantic schemas, IST date window rules, ₹ cost model
├── services/
│   ├── tms-adapter/          # BaseTMSProvider, SandboxTMSProvider, 26 rpm limiter, idempotency + read-after-write
│   ├── safety-guard/         # Zero-LLM PII masking (<PHONE_1>, <ADDR_1>), STOP opt-out, abuse close, no-promise filter
│   ├── orchestrator/         # Multilingual state machine, tailored openers, Gemini JSON NLU + fallback, voice hook
│   ├── ops-audit/            # Append-only SQLAlchemy timeline (SQLite/Postgres + Redis), brand config, takeover, KPIs
│   └── api-gateway/          # FastAPI BFF, CORS, /ws/ops WebSocket, ENABLE_EVAL_HOOKS-gated /api/eval/*
├── frontend/                 # Standalone remote Next.js app (/ops and /chat/[conversationId])
├── eval/run_eval.py          # Runs all 300 Pilot Pack conversations; prints outcome accuracy & ₹/rescue
├── tests/                    # Unit + integration tests across all services and failure modes
└── docker-compose.yml        # Full multi-container orchestration
```

## Quick Start

### Option A — Full Microservices Stack (Docker Compose)
```bash
cp .env.example .env
# Edit .env with your TMS_API_KEY (and optional GEMINI_API_KEY)
docker compose up --build
```
- API Gateway & OpenAPI docs: `http://localhost:8000/docs`
- Ops Console: `http://localhost:3000/ops`
- Microservices: `tms-adapter:8001`, `safety-guard:8002`, `ops-audit:8003`, `orchestrator:8004`

### Option B — Local Dev (Single-process Gateway + Remote Next.js Frontend)
```bash
# 1. Backend API Gateway (auto-loads root .env when present; explicit env vars still override)
# POSIX:
PYTHONPATH=.:services/api-gateway USE_REMOTE_SERVICES=false LLM_PROVIDER=rule ENABLE_EVAL_HOOKS=true \
  uvicorn api_gateway.main:app --reload --port 8000

# PowerShell:
# $env:PYTHONPATH=".;services/api-gateway"; $env:USE_REMOTE_SERVICES="false"; $env:LLM_PROVIDER="rule"; $env:ENABLE_EVAL_HOOKS="true"
# uvicorn api_gateway.main:app --reload --port 8000

# 2. Frontend (separate terminal)
cd frontend
cp .env.example .env.local
npm ci
npm run dev
```

*(PowerShell users can run `Copy-Item .env.example .env`.)*

## Key Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `USE_REMOTE_SERVICES` | `false` | `true` routes via HTTP to microservices (`docker-compose`); `false` runs in-process |
| `TMS_PROVIDER` | `sandbox` | Carrier provider key in `services/tms-adapter/tms_adapter/factory.py` |
| `TMS_BASE_URL` | `https://d2fx6o52qv8n2b.cloudfront.net` | TMS API base URL |
| `TMS_API_KEY` | — | Default tenant key (eval endpoints override per request) |
| `TMS_RATE_LIMIT_PER_MIN` | `26` | Safe cap under the 30 req/min sandbox limit (25–28 recommended) |
| `LLM_PROVIDER` | `gemini` | `gemini`, `groq`, `openrouter`, `auto` (failover chain → rule), or `rule` (offline deterministic NLU) |
| `LLM_FALLBACK_ORDER` | `gemini,groq,openrouter` | Ordered failover chain across configured providers (each has its own circuit breaker + quota fast-fail) |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Primary Gemini model ID (replaces deprecated `gemini-2.5-flash`; override with e.g. `gemini-4-hydrogen`) |
| `GROQ_API_KEY` / `GROQ_MODEL` | — / `openai/gpt-oss-20b` | Optional free-tier Groq backup provider (OpenAI-compatible JSON mode, zero extra SDKs) |
| `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` | — / `openrouter/free` | Optional free-tier OpenRouter backup provider (OpenAI-compatible JSON mode) |
| `LLM_MAX_RETRIES` | `3` | Bounded retries with exponential backoff + jitter on `429`/`5xx`/timeouts (daily quotas & `401`/`402`/`403` fail over immediately) |
| `LLM_MIN_INTERVAL_SECONDS` | `0.0` | Minimum pacing gap between LLM calls (`eval/run_eval.py` defaults to `4.5`s in non-rule modes) |
| `GEMINI_API_KEY` | — | Optional Gemini API key (never logged; PII is masked before prompting) |
| `DATABASE_URL` | `sqlite:///./data/runtime/ndr_rescue.db` | SQLite locally or `postgresql+psycopg://...` in prod |
| `REDIS_URL` | — | Optional Redis URL for live pub/sub broadcasting |
| `ENABLE_EVAL_HOOKS` | `false` | Fail-closed gate for `POST /api/eval/conversations` and `.../messages` (set `true` only on grading deployment) |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed origins for the remote Next.js app |
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | Public API Gateway URL used by `frontend/` (Vercel env var) |

## Automated Eval Endpoints (`ENABLE_EVAL_HOOKS=true`)
- `POST /api/eval/conversations`
  - Body: `{"awb": "DLV...", "tms_api_key": "tms_..."}`
  - Reads the NDR from the TMS sandbox using `tms_api_key`, creates the conversation, returns `{"conversation_id": "...", "messages": [{"text": "..."}]}`.
- `POST /api/eval/conversations/{conversation_id}/messages`
  - Body: `{"text": "Deliver tomorrow morning"}`
  - Runs the full pipeline **synchronously** (`safety-guard` → `orchestrator` → idempotent TMS write-back if confirmed → `ops-audit` timeline) and returns `{"messages": [{"text": "..."}]}`.

## Running Tests & Eval Harness
```bash
# Unit & integration test suite
pytest -v

# 300-conversation Pilot Pack evaluation harness
python eval/run_eval.py --mode rule
# With live Gemini LLM (paced at 4.5s/call + retry/backoff by default; use --limit for quick smoke checks):
python eval/run_eval.py --mode gemini --limit 5 --delay 5
# Full live Gemini run on free tier (~4.5s gap) or --delay 0 on paid tier:
python eval/run_eval.py --mode gemini --delay 4.5 --retries 3
```

### Verified Pilot Results (Rule Mode, IST ref `2026-12-24` & Sat `2026-12-26`)
| Check | Result | Target |
| :--- | :--- | :--- |
| Automated unit & integration tests (`pytest -v`) | **25 / 25 passed** | All pass |
| 300-conv eval (`--ref-date 2026-12-24`, Thu IST) | **300 / 300 (100.0%)** (`en`, `hinglish`, `hi`, `ta`) | High accuracy |
| 300-conv eval (`--ref-date 2026-12-26`, Sat IST) | **300 / 300 (100.0%)**, **47 / 47 Sunday slots blocked** | 100% Sunday block |
| Invalid 5-digit pincode rejection (`must_reject_pincode`) | **11 / 11 (100.0%)** | 100% |
| Raw PII leaks in append-only audit logs | **0** | 0 |
| Cost per rescued shipment (rule mode, zero mock voice billing) | **₹0.98** Thu / **₹1.32** Sat (est. ~₹1.05–₹1.50 w/ live Gemini 3.5 Flash-Lite) | < ₹10.00 |
| Live Mock TMS Sandbox E2E (`reattempt` + `address_update`) | **Verified** (`REATTEMPT_SCHEDULED`, `ADDRESS_UPDATED`, single write each) | Zero double-booking |

*(In `rule` mode the LLM token cost is ₹0; live Gemini mode tracks actual `usageMetadata` tokens at `LLM_INPUT_COST_PER_1M_USD` / `LLM_OUTPUT_COST_PER_1M_USD` × `USD_TO_INR`.)*

## Creating a Sandbox Tenant Key
```bash
curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants \
  -H "Content-Type: application/json" \
  -d '{"name": "dellivery-pilot"}'
```
Set the returned `api_key` in `.env` as `TMS_API_KEY`. Never commit `.env` or API keys to Git.

## Live Deployment Notes (Stay Live Through Jan 31)
1. **Backend (`api-gateway` + services):** Deploy via `docker-compose.yml` (set `POSTGRES_PASSWORD` in `.env`) on a VPS/cloud host, or deploy `services/api-gateway/Dockerfile` (using repo root as build context) with `USE_REMOTE_SERVICES=false` and a persistent volume for SQLite (or managed Postgres) to Render / Railway / Fly.io. Set `ENABLE_EVAL_HOOKS=true` only on the grading environment.
2. **Frontend (`frontend/`):** Import `frontend/` into Vercel and set `NEXT_PUBLIC_API_BASE_URL` to the deployed API Gateway HTTPS URL. Add the Vercel domain to `CORS_ORIGINS` on the backend.
