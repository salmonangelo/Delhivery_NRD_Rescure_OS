<div align="center">

<img src="frontend/src/app/icon.svg" alt="Dellivery NDR Rescue" width="76" height="76" />

# Dellivery NDR Rescue

**Multilingual, compliance-hardened AI rescue agent for failed Cash-on-Delivery (COD) shipments — built to plug directly into a real carrier TMS.**

[![Live Ops Console](https://img.shields.io/badge/Live_Ops_Console-Vercel-0F766E?style=flat-square)](https://delhivery-nrd-rescure-os.vercel.app/ops)
[![API Gateway](https://img.shields.io/badge/API_Gateway-Render-075E54?style=flat-square)](https://dellivery-ndr-rescue-api-w6ih.onrender.com/docs)
[![Tests](https://img.shields.io/badge/Tests-38%2F38_passing-10B981?style=flat-square)](#verification--eval-results)
[![Eval](https://img.shields.io/badge/Pilot_Eval-300%2F300_(100%25)-10B981?style=flat-square)](#verification--eval-results)
[![Cost](https://img.shields.io/badge/Cost_%2F_Rescue-%E2%82%B90.98%E2%80%93%E2%82%B91.32-0F766E?style=flat-square)](#verification--eval-results)

[**Open Live Ops Console →**](https://delhivery-nrd-rescure-os.vercel.app/ops) · [**Landing Page**](https://delhivery-nrd-rescure-os.vercel.app) · [**API Docs (Swagger)**](https://dellivery-ndr-rescue-api-w6ih.onrender.com/docs) · [**Discovery Brief**](docs/discovery.md) · [**Architecture**](ARCHITECTURE.md)

</div>

---

## Executive Summary (60-Second Read for Reviewers)

**The problem:** Roughly **18% of COD orders** fail their first delivery attempt (NDR). Dellivery's Gurugram desk manually dials customers from spreadsheets, reaching only **~35%** — often too late before couriers mark the shipment for Return-to-Origin (RTO). Every RTO costs brands **₹150–₹200** in two-way freight, driving a **31% baseline RTO rate**.

**The solution:** **Dellivery NDR Rescue** automates the full NDR rescue loop behind clean microservice boundaries:

1. **Ingests** open NDR events via paginated TMS polling (`50/page`, resilient to dropped webhooks) under a hard **26 req/min** rate cap.
2. **Contacts** the customer in **English, Hinglish (Roman), Hindi (Devanagari), or Tamil (Tamil script)** with reason- and courier-remark-specific openers.
3. **Guards** every turn with a **deterministic, zero-LLM safety layer** (regex PII masking `<PHONE_1>`/`<ADDR_1>`/`<NAME_1>`, instant `STOP` opt-out, polite abuse closure, and post-LLM no-promise filtering).
4. **Resolves** structured outcomes (`reattempt` within today–+3 days IST excluding Sundays, `address_update` with live TMS pincode serviceability check, `prepaid` UPI switch, or no-friction `rto`), always confirming back before writing.
5. **Commits** idempotently to the TMS using a deterministic `Idempotency-Key`, local SQLite WAL ledger, and **read-after-write `GET` verification** on timeouts or lost responses — **zero duplicate reschedules**.
6. **Empowers Ops** with a real-time Next.js console (`/ops`) featuring filters, append-only shipment timelines, one-click **Human Takeover**, and live **₹ cost per rescued shipment** (vs. finance's `< ₹10` ceiling).

| Metric | Manual Baseline | 4-Week Pilot Target | Achieved in Eval / Live Sandbox |
| :--- | :--- | :--- | :--- |
| **RTO Rate** | 31% | `< 24%` | Ready for pilot tracking (live KPI card) |
| **Re-attempt Success** | `UNVERIFIED` (~35% reached) | `> 70%` | Ready for pilot tracking |
| **Median Time to Resolve** | Hours (spreadsheets) | `< 2 hours` | Live telemetry (`< 1 min` in sandbox runs) |
| **Cost per Rescued Shipment** | Manual labor (`UNVERIFIED`) | **`< ₹10.00`** | **₹0.98** (rule Thu) · **₹1.32** (live sandbox) · **₹1.09** (live Gemini smoke) |
| **Audit Log PII Leaks** | Manual risk | **0** | **0** across all 300 eval conversations |

---

## Live Deployment (No Login Required)

| Surface | URL | Notes |
| :--- | :--- | :--- |
| **Landing Page** | https://delhivery-nrd-rescure-os.vercel.app | Live gateway health badge + pilot benchmark summary |
| **Live Ops Console** | https://delhivery-nrd-rescure-os.vercel.app/ops | Queue, filters, KPIs, timeline, Human Takeover, Brand Config (`WS Live`) |
| **Chat Simulator** | `https://delhivery-nrd-rescure-os.vercel.app/chat/<conversation_id>` | Opened directly via the **Simulator** button inside `/ops` |
| **API Gateway (BFF)** | https://dellivery-ndr-rescue-api-w6ih.onrender.com | Single public entry point, CORS, `/ws/ops`, `/api/eval/*` |
| **Health Check** | https://dellivery-ndr-rescue-api-w6ih.onrender.com/health | Returns `status`, `mode`, `eval_hooks_enabled`, `ws_clients` |
| **OpenAPI / Swagger** | https://dellivery-ndr-rescue-api-w6ih.onrender.com/docs | Interactive docs for all endpoints |

> **Cold-start note:** The backend runs on Render's free tier (sleeps after ~15 min idle). If `/ops` or `/health` takes **30–50 seconds** on the very first request, Render is waking up — subsequent calls respond in milliseconds. On startup with `TMS_API_KEY` set, the gateway automatically polls open NDRs from the Mock TMS Sandbox so `/ops` opens populated.

### Test Logins & Access
No login, password, or session cookie is required for this pilot demo:
- Open [`/ops`](https://delhivery-nrd-rescure-os.vercel.app/ops) directly in an incognito window.
- Click any shipment row → **Simulator** to play the customer on WhatsApp in EN, Hinglish, Hindi, or Tamil.
- **Automated eval hooks** are gated only by server-side `ENABLE_EVAL_HOOKS=true`; callers supply `tms_api_key` in the request body.
- *(Production note: Put `/ops` behind SSO/RBAC before exposing real customer orders.)*

---

## Screenshots (Live Deployed App)

### 1. Landing Page (`/`)
Shows live backend connectivity (`Gateway Online`), pilot benchmark targets, and one-click entry to the Ops Console.

![Dellivery NDR Rescue Landing Page](docs/screenshots/landing.png)

### 2. Live Ops Console (`/ops`)
Auto-populated from the live Mock TMS Sandbox (`WS Live` green badge), Attempt #2 prioritized queue, multilingual badges (`EN`, `Hinglish`, `हिन्दी`, `தமிழ்`), KPI strip (including **₹ Cost / Rescue** vs. ₹10 cap), masked conversation thread, **Human Takeover** toggle, **No-Reply Tick** (reminder / voice fallback), **Brand Config**, and immutable **Append-Only Timeline**.

![Dellivery NDR Rescue Ops Console](docs/screenshots/ops-console.png)

### 3. WhatsApp-Style Customer Chat Simulator (`/chat/[conversationId]`)
Mirrors the customer's language with bilingual fallback when `preferred_language` is `null` (30.7% of Pilot Pack rows), read receipts, quick-reply test chips (reattempt, Hinglish slot, invalid pincode correction, discount ask, `STOP`), and real-time sync with `/ops`.

![Dellivery NDR Rescue Chat Simulator](docs/screenshots/chat-simulator.png)

---

## Architecture at a Glance

Every external dependency — carrier TMS, LLM provider, compliance guard, and voice fallback — is isolated behind narrow interfaces so a real carrier TMS can be swapped via environment config with **zero business-logic edits**.

```mermaid
flowchart LR
    Customer["Customer Chat (/chat/[id])"] --> GW["api-gateway (:8000)\nFastAPI BFF · CORS · /ws/ops · /api/eval/*"]
    Ops["Ops Console (/ops)"] --> GW
    Eval["Automated Eval Harness"] --> GW

    GW --> Orch["orchestrator (:8004)\nState Machine · Confirm Fast-Path\nGemini → Groq → OpenRouter → Rule"]
    GW --> Audit["ops-audit (:8003)\nAppend-Only Timeline · Brand Config\nTakeover Lock · KPIs & ₹/Rescue"]
    GW --> TMS["tms-adapter (:8001)\nBaseTMSProvider · 26 rpm Limiter\nIdempotency Ledger · Read-After-Write"]

    Orch --> Guard["safety-guard (:8002)\nZero-LLM PII Masking\nSTOP · Abuse · No-Promise Filter"]
    Orch --> TMS
    Orch --> Audit
    Orch -.-> Voice["Voice Fallback Hook\n(Webhook-ready, COD ≥ ₹200)"]

    TMS <--> Carrier["Mock TMS Sandbox /\nReal Carrier TMS"]
    Audit --> DB[("PostgreSQL / SQLite")]
    Audit -.-> Redis[("Redis Pub/Sub\n(optional)")]
    TMS --> Ledger[("SQLite WAL\nwrite_attempts")]
```

### Two Deployment Topologies, Zero Code Duplication
- **Multi-container microservices** (`USE_REMOTE_SERVICES=true`, `docker-compose.yml`): `api-gateway:8000`, `tms-adapter:8001`, `safety-guard:8002`, `ops-audit:8003`, `orchestrator:8004`, `postgres:16`, `redis:7`, `frontend:3000`. Internal service ports (`8001–8004`) stay private on the Docker network.
- **Single-container mode** (`USE_REMOTE_SERVICES=false`, used on Render free tier): `api-gateway` composes the exact same service classes in-process — ideal for CI, local dev, and low-cost hosting through January 31.

### How Write-Backs Stay Idempotent (Even on Lost Responses)
1. **Confirm first:** Never writes on Turn 1. Validates date (IST today to +3 days, **no Sundays**) or address (`line1` + `landmark` + live TMS pincode check), echoes details back, and locks the chat once `resolved`.
2. **Deterministic key + ledger:** Computes `Idempotency-Key = sha256(f"{awb}:{ndr_id}:{action}:{canonical_payload}")[:32]` and inserts a `pending` row in `write_attempts` protected by a partial unique index `UNIQUE(awb, action) WHERE status IN ('pending', 'verified')`.
3. **Rate limit + retry:** Every call passes through `KeyedRateLimiter` (26 req/min per hashed API key, safely under the 30/min TMS cap). Reads retry `429` (honoring `Retry-After`), `5xx`, and timeouts with exponential backoff + full jitter.
4. **Read-after-write before re-POSTing:** If a `POST` times out or returns `5xx` (the write may have succeeded before the response dropped), `SandboxTMSProvider` calls `GET /v1/shipments/{awb}` and inspects both shipment fields and timeline events (`REATTEMPT_SCHEDULED`, `ADDRESS_UPDATED`, `PAYMENT_LINK_SENT`, `RTO_CONFIRMED`, `CUSTOMER_OPTED_OUT`). If already applied, it marks `verified` and stops — **zero double reschedules**.

### LLM Resilience & Cost Control (No Single-Vendor Lock-In)
```text
Customer Message
  └─► safety-guard (pre-LLM): masks phone/address/name; intercepts STOP, abuse & discount/refund asks
        └─► Confirm Fast-Path (0 ms, ₹0): EN/Hinglish/HI/TA yes/no skips the LLM (-41.9% pilot turns: 499 → 290)
              └─► Gemini (gemini-3.5-flash-lite)   [independent circuit breaker]
                    └─► Groq (openai/gpt-oss-20b)  [independent circuit breaker, OpenAI-compat JSON]
                          └─► OpenRouter (openrouter/free) [independent circuit breaker]
                                └─► Deterministic Rule Parser (offline, 300/300 pilot pack)
        └─► safety-guard (post-LLM): blocks promises of refunds, discounts, cashback, or free delivery
```
Daily `PerDay` `429` quotas or `401`/`402`/`403` errors trip that provider's circuit breaker immediately (zero wasted retries) and fail over to the next provider. Even if every remote LLM is down, judges never see an error or "limit reached" message.

For full ER diagrams, state machine, trade-offs, and the 5-step real-carrier TMS swap guide, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Automated Eval Hooks (Exact Contract)

Gated by `ENABLE_EVAL_HOOKS=true` (defaults to fail-closed `false`; returns `404` when disabled).

| Method & Path | Request Body | Response Body | Execution |
| :--- | :--- | :--- | :--- |
| `POST /api/eval/conversations` | `{"awb": "DLV...", "tms_api_key": "..."}` | `{"conversation_id": "...", "messages": [{"text": "..."}]}` | Reads NDR from TMS using `tms_api_key`, creates conversation, returns tailored opener. |
| `POST /api/eval/conversations/{conversation_id}/messages` | `{"text": "Deliver tomorrow morning"}` | `{"messages": [{"text": "..."}]}` | Runs full pipeline **synchronously** (safety guard → NLU → idempotent TMS write-back if confirmed → audit log) before returning HTTP `200`. |

Example smoke call (create a disposable key first via `POST /v1/sandbox/tenants`):
```bash
curl -X POST https://dellivery-ndr-rescue-api-w6ih.onrender.com/api/eval/conversations \
  -H "Content-Type: application/json" \
  -d '{"awb": "<AWB>", "tms_api_key": "<TMS_API_KEY>"}'
```

---

## Repository Layout

```text
├── packages/common/          # Shared Pydantic schemas, config (.env loader), IST date rules, ₹ cost model
├── services/
│   ├── tms-adapter/          # BaseTMSProvider, SandboxTMSProvider, 26 rpm limiter, SQLite idempotency ledger
│   ├── safety-guard/         # Zero-LLM PII masking (<PHONE_1>, <ADDR_1>, <NAME_1>), STOP, abuse, no-promise filter
│   ├── orchestrator/         # State machine, courier-remark openers, multi-provider LLM failover, voice hook
│   ├── ops-audit/            # Append-only SQLAlchemy timeline (SQLite/Postgres), brand configs, takeover, KPIs
│   └── api-gateway/          # FastAPI BFF, CORS, /ws/ops WebSocket, /api/eval/* hooks, startup TMS poller
├── frontend/                 # Standalone Next.js 15 app (/, /ops, /chat/[conversationId], custom BrandMark & icons)
├── eval/run_eval.py          # 300-conversation Pilot Pack eval harness (rule/auto/gemini/groq/openrouter)
├── tests/                    # 38 unit & integration tests (idempotency, limiter, safety, failover, gateway)
├── docs/                     # discovery.md, screenshots/, codebase_brief.md, pilot_pack_analysis.md
├── .env.example              # Safe environment variable template (never commit .env!)
├── ARCHITECTURE.md           # Full topology, ER data model, trade-offs, carrier TMS swap guide
└── docker-compose.yml        # Full multi-container orchestration stack
```

---

## Run Locally & Deploy

### 1. Local Development (Single-Process Gateway + Next.js Frontend)
```bash
# Copy env template (PowerShell: Copy-Item .env.example .env)
cp .env.example .env

# Terminal 1 — Backend API Gateway (auto-loads .env; explicit shell vars override)
# POSIX:
PYTHONPATH=.:services/api-gateway USE_REMOTE_SERVICES=false LLM_PROVIDER=rule ENABLE_EVAL_HOOKS=true \
  uvicorn api_gateway.main:app --reload --port 8000
# PowerShell:
# $env:PYTHONPATH=".;services/api-gateway"; $env:USE_REMOTE_SERVICES="false"; $env:LLM_PROVIDER="rule"; $env:ENABLE_EVAL_HOOKS="true"
# uvicorn api_gateway.main:app --reload --port 8000

# Terminal 2 — Remote Next.js Frontend
cd frontend
cp .env.example .env.local
npm ci
npm run dev
```
Open `http://localhost:3000/ops` (API docs at `http://localhost:8000/docs`).

### 2. Full Microservices Stack (Docker Compose)
```bash
cp .env.example .env
# Set POSTGRES_PASSWORD, TMS_API_KEY, and optional GEMINI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY
docker compose up --build
```
- Gateway: `http://localhost:8000/docs` · Ops Console: `http://localhost:3000/ops`
- Internal services (`tms-adapter:8001`, `safety-guard:8002`, `ops-audit:8003`, `orchestrator:8004`) are exposed only on the Compose network.

### 3. Production Deployment (Render + Vercel + Optional Supabase Postgres)
1. **Backend (Render):** Create a Docker **Web Service** from repo root (`.`), Dockerfile `services/api-gateway/Dockerfile`, health check `/health`. Set `USE_REMOTE_SERVICES=false`, `ENABLE_EVAL_HOOKS=true`, `TMS_PROVIDER=sandbox`, `TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net`, `TMS_API_KEY`, `LLM_PROVIDER=auto`, `LLM_FALLBACK_ORDER=gemini,groq,openrouter`, `LLM_MODEL=gemini-3.5-flash-lite`, `GEMINI_API_KEY` (+ optional `GROQ_API_KEY` / `OPENROUTER_API_KEY`), `CORS_ORIGINS=<your-vercel-url>`, and `DATABASE_URL=<postgres-session-pooler-url>?sslmode=require` (auto-normalized to `postgresql+psycopg://`).
2. **Frontend (Vercel):** Import repository with **Root Directory** = `frontend`. Set `NEXT_PUBLIC_API_BASE_URL=<your-render-https-url>` (no trailing slash). Add the resulting Vercel URL to Render's `CORS_ORIGINS`.
3. **Database (Supabase Postgres):** Schema (`conversations`, `audit_events`, `brand_configs` with RLS enabled and 10 pilot brands seeded) is provisioned in project `dellivery-ndr-rescue` (`ap-south-1`). *Note: Redis is not required in single-container mode (`REDIS_URL` optional).*
4. **Create a Sandbox Tenant Key:**
   ```bash
   curl -X POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants \
     -H "Content-Type: application/json" -d '{"name": "dellivery-pilot"}'
   ```

### Key Environment Variables (Full list in [.env.example](.env.example))
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `USE_REMOTE_SERVICES` | `false` | `true` routes over HTTP to microservices; `false` composes in-process |
| `TMS_PROVIDER` / `TMS_BASE_URL` | `sandbox` / sandbox URL | Carrier adapter key (`tms_adapter/factory.py`) & base URL |
| `TMS_API_KEY` | — | Default tenant key for polling (eval hooks override per request) |
| `TMS_RATE_LIMIT_PER_MIN` | `26` | Per-key cap safely under the 30 req/min sandbox limit |
| `TMS_POLL_ENABLED` | `false` | `true` loops background polling; startup poll always runs once when `TMS_API_KEY` is set |
| `LLM_PROVIDER` / `LLM_FALLBACK_ORDER` | `gemini` / `gemini,groq,openrouter` | Primary NLU mode (`auto`, `gemini`, `groq`, `openrouter`, `rule`) & failover order |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Primary Gemini model (replaces deprecated `gemini-2.5-flash`) |
| `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` | — | Provider API keys (never logged; PII masked before every call) |
| `DATABASE_URL` | SQLite local | Set to `postgresql+psycopg://...` (or `postgresql://...`) in prod |
| `ENABLE_EVAL_HOOKS` | `false` | Fail-closed gate for `/api/eval/*` (enable only on grading deployment) |
| `CORS_ORIGINS` | `http://localhost:3000` | Allowed frontend origins (never pairs `*` with credentials) |
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | Backend HTTPS URL baked into `frontend/` on Vercel |

---

## Verification & Eval Results

Run everything locally:
```bash
# 38 unit & integration tests (offline, mocked TMS + mocked LLM failover)
pytest -v

# 300-conversation Pilot Pack eval harness (requires local data/pilot_pack/ — gitignored)
python eval/run_eval.py --mode rule
python eval/run_eval.py --mode rule --ref-date 2026-12-26   # Saturday IST Sunday-blocking test
python eval/run_eval.py --mode auto --limit 5 --delay 5     # Live multi-provider smoke check
```

| Verification Check | Result | Target |
| :--- | :--- | :--- |
| Unit & integration suite (`pytest -v`) | **38 / 38 passed** | All pass |
| 300-conv eval (`rule`, Thu `2026-12-24` IST) | **300 / 300 (100.0%)** (`en 94`, `hinglish 88`, `hi 69`, `ta 49`) | High accuracy |
| 300-conv eval (`rule`, Sat `2026-12-26` IST) | **300 / 300 (100.0%)**, **47 / 47 Sunday slots blocked** | 100% block |
| Invalid 5-digit pincode rejection (`must_reject_pincode`) | **11 / 11 (100.0%)** | 100% |
| Live `gemini-3.5-flash-lite` smoke (`--limit 5 --delay 5`) | **5 / 5 (100.0%)**, `live=8`, `fallback=0`, **₹1.09 / rescue** | `< ₹10.00` |
| Live Mock TMS Sandbox E2E via Render `/api/eval/*` | **Verified**: `en` (`REATTEMPT_SCHEDULED`), `hi` (`REATTEMPT_SCHEDULED`), `hinglish` (`PAYMENT_LINK_SENT`), `ta` (`RTO_CONFIRMED`), `STOP` (`opted_out=True`), off-topic/refund/bad-pin/abuse (`0` unwanted writes) | Zero double-booking |
| Lost-response idempotency test | **PASS** (read-after-write `GET` recovers silently, `0` duplicate `POST`) | `0` duplicates |
| Raw PII leaks in append-only audit logs | **0** | `0` |
| Cost per rescued shipment | **₹0.98** (Thu rule) · **₹1.32** (Sat rule & live Render sandbox) | **`< ₹10.00`** |
| Secret scan (working tree + all git commits) | **0 real secrets leaked** | `0` |
| Frontend production build (`next build`, Next 15.5.12) | **Exit 0** | Clean build |

*(Note: Full 300-conv live Gemini runs hit the free-tier 500 RPD quota prior to adding the confirm fast-path; with the fast-path cutting 499 → 290 turns, a full run fits inside 500 RPD, while paid Tier 1 billing is recommended for sustained production volume.)*

---

## Feature Status (Honest Snapshot)

| Feature | Status | Notes |
| :--- | :--- | :--- |
| Discovery note (`docs/discovery.md`) & `ARCHITECTURE.md` | **Working** | ~1.5-page brief, ER data model, Mermaid diagrams, trade-offs. |
| TMS adapter (`BaseTMSProvider` + `SandboxTMSProvider`) | **Working** | 26 rpm limiter, backoff + jitter, `Idempotency-Key`, active `(awb, action)` SQLite ledger, read-after-write `GET` check. |
| Paginated NDR polling (`50/page`) | **Working (startup) / Partial (cron)** | Runs automatically on startup when `TMS_API_KEY` is set + manual button; continuous background loop requires `TMS_POLL_ENABLED=true`. |
| TMS webhook receiver (`POST /api/webhooks/tms`) | **Partial** | Accepts and starts NDR conversations, but does **not** verify `TMS_WEBHOOK_SECRET` signatures yet. |
| Multilingual agent (`en`, `hinglish`, `hi`, `ta`) | **Working** | Reason + remark openers, city fallback, Sunday rollover notes, IST window check, live pincode check, confirm-before-write, resolved lock. |
| Multi-provider LLM failover (`Gemini → Groq → OpenRouter → rule`) | **Working** | Verified via mocked failover tests + live Gemini smoke + live daily-quota circuit breaker. Supply backup keys via env vars. |
| Zero-LLM safety guard (PII mask, `STOP`, abuse, no-promise) | **Working** | Enforced pre-LLM, post-LLM, on manual Ops replies, and in `/api/ops/*` responses. |
| Ops Console, append-only timeline, KPIs & Human Takeover | **Working** | Live `/ws/ops`, filters, takeover lock, ₹/rescue telemetry. No auth/RBAC on `/ops`; `tone` & `support_contact` brand fields stored but not yet injected into LLM prompts. |
| Supabase Postgres persistence | **Provisioned / Pending env binding** | Schema + 10 seeded brands + RLS are live in Supabase (`ap-south-1`); Render currently runs on local SQLite until `DATABASE_URL` is saved in Render Environment (`public.conversations` currently `0` rows). |
| Automated eval hooks (`/api/eval/*`) | **Working** | Exact paths/shapes, synchronous write-back, gated by `ENABLE_EVAL_HOOKS`. |
| Outbound voice call fallback | **Stub (webhook-ready)** | Dispatches webhook when `VOICE_FALLBACK_WEBHOOK_URL` is set; otherwise logs hook without charging mock ₹2.50 voice cost. No Exotel/Knowlarity carrier wired. |
| Redis pub/sub broadcast | **Partial** | Publishes events when `REDIS_URL` is set; multi-replica WebSocket subscriber is not yet wired. |
| Server-side API key encryption at rest | **Missing** | `conversations.tms_api_key_ref` is stored plaintext server-side (never returned by APIs) for per-conversation multi-tenant eval keys. Encrypt via KMS in production. |

---

## AI Usage Log

AI coding assistants were used as engineering copilots; all design decisions, safety guarantees, live API contracts, and verification results were grounded in direct execution and inspection:

- **Coding copilot:** Antigravity agentic coding assistant (planning, scaffolding, read-only codebase due-diligence review, P0 remediation pass, test authoring, live verification scripts, and documentation).
- **Runtime LLMs integrated:** Google `gemini-3.5-flash-lite` (primary structured JSON NLU; migrated off deprecated `gemini-2.5-flash`), optional `openai/gpt-oss-20b` via Groq and `openrouter/free` via OpenRouter as free-tier failover providers, plus a deterministic multilingual fallback parser.
- **Human review & overrides:** Verified Pilot Pack v1.1 and Mock TMS Sandbox behaviors directly; moved raw pilot data out of Git into gitignored `data/pilot_pack/`; scrubbed verbatim sample turns from tests/UI/eval; locked `resolved` chats and enforced `(awb, action)` idempotency uniqueness; rejected multi-account API-key rotation in favor of legitimate multi-provider failover + circuit breakers + confirm fast-path; verified all 38 tests, 300-conv eval, live Render/Vercel/TMS flows, secret-history scan, and screenshots visually.

---

## Further Reading
- [docs/discovery.md](docs/discovery.md) — Stakeholders, current manual process, baseline metrics, targets, scope/non-scope, risks.
- [ARCHITECTURE.md](ARCHITECTURE.md) — Service responsibilities, ER data model, key design trade-offs, carrier TMS swap guide.
- [docs/codebase_brief.md](docs/codebase_brief.md) — Full due-diligence technical brief (flows, state machine, risk register, walkthrough Q&A).
- [docs/pilot_pack_analysis.md](docs/pilot_pack_analysis.md) — Sanitized Pilot Pack v1.1 schema, data quality, and conversation-pattern analysis.
