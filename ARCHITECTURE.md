# Architecture — Dellivery NDR Rescue

Dellivery NDR Rescue is a microservice-based AI rescue platform with a standalone remote Next.js frontend. Every external boundary — carrier TMS, LLM provider, compliance guard, and voice fallback — is isolated behind clean interfaces so production carriers can be swapped via configuration with zero business-logic edits.

## 1. System Topology

```mermaid
flowchart LR
    Customer["Customer (WhatsApp Simulator /api/chat)"] --> GW["api-gateway (FastAPI BFF + CORS + /ws/ops)"]
    Ops["Ops Desk Console (/ops)"] --> GW
    Eval["Automated Eval Harness (/api/eval/*)"] --> GW
    TMS["Mock TMS Sandbox / Real Carrier TMS"] <--> Adapter["tms-adapter (BaseTMSProvider)"]

    GW --> Orchestrator["orchestrator (State Machine + Multilingual LLM)"]
    GW --> OpsAudit["ops-audit (SQLAlchemy + Redis + KPIs)"]
    GW --> Adapter

    Orchestrator --> Safety["safety-guard (Zero-LLM PII + Compliance)"]
    Orchestrator --> Adapter
    Orchestrator --> OpsAudit
    Orchestrator -.-> Voice["Outbound Voice Fallback Hook (Exotel/Webhook)"]

    OpsAudit --> DB[("PostgreSQL / SQLite")]
    OpsAudit -.-> Redis[("Redis Pub/Sub & Cache")]
    Adapter --> Ledger[("Idempotency Ledger DB")]
```

### Deployment Modes
- **Multi-container Microservices (`docker-compose.yml`, `USE_REMOTE_SERVICES=true`)**: All 5 backend services run in separate containers (`api-gateway:8000`, `tms-adapter:8001`, `safety-guard:8002`, `ops-audit:8003`, `orchestrator:8004`) plus `postgres:16`, `redis:7`, and `frontend:3000`.
- **Single-process Mode (`USE_REMOTE_SERVICES=false`)**: The API Gateway composes the exact same service classes in-process — zero code duplication — ideal for fast local dev, CI, and single-container free-tier hosting (Render/Railway) that stays live through January 31.

## 2. Service Responsibilities

### `services/tms-adapter` (Internal port 8001)
- **Abstract Interface (`tms_adapter/base.py`)**: `BaseTMSProvider` defines `list_open_ndrs`, `get_ndr_by_awb`, `get_shipment`, `check_pincode`, `schedule_reattempt`, `update_address`, `switch_to_prepaid`, `confirm_rto`, and `opt_out`.
- **Rate Limiter (`tms_adapter/rate_limiter.py`)**: Per-API-key async sliding-window limiter capped at **26 req/min** (configurable 25–28 req/min, safely under the 30/min sandbox limit). Using per-key buckets ensures eval requests with different tenant keys never throttle each other globally.
- **Retry Policy (`tms_adapter/sandbox.py`)**: Exponential backoff + full jitter on `429` (honoring `Retry-After`), `5xx`, and network timeouts.
- **Idempotent Write-Backs (`tms_adapter/idempotency.py`)**:
  1. Generates deterministic `Idempotency-Key` = `sha256(f"{awb}:{ndr_id or awb}:{action}:{canonical_payload}")[:32]`.
  2. Persists a write-attempt row (`pending` → `verified` / `failed`) in a durable local SQLite ledger with a partial unique index `UNIQUE(awb, action) WHERE status IN ('pending', 'verified')` and thread lock before calling the TMS.
  3. On timeout / lost response / 5xx after a write attempt, executes a **read-after-write `GET /v1/shipments/{awb}`** check against `next_attempt`, `address`, `payment_mode`, `status`, `opted_out`, and `timeline` (`REATTEMPT_SCHEDULED`, `ADDRESS_UPDATED`, `PAYMENT_LINK_SENT`, `RTO_CONFIRMED`, `CUSTOMER_OPTED_OUT`) before retrying.
  4. Result: **zero duplicate re-attempts**, even when a response is dropped after the TMS already committed the write.
- **Paginated Poller (`tms_adapter/poller.py`)**: Polls `GET /v1/ndr?status=open&page=N&per_page=50` until `next_page` is `null` (primary ingestion path because webhooks drop events). Triggered via `POST /api/ops/ingest/poll`; background timer worker is not yet scheduled.
- **Verified Sandbox Quirks Handled**:
  - `GET /v1/ndr?awb=...` intermittently returns `500 Upstream timeout` → retries + falls back to `GET /v1/shipments/{awb}` with empty `ndr_id` (never fabricating a fake TMS ID).
  - `GET /v1/pincodes/{pincode}` returns HTTP `200` with `{"valid": false, "serviceable": false}` for malformed/unserviceable pins (not 404).
  - Sending a *different* `Idempotency-Key` for a second re-attempt appends a second `REATTEMPT_SCHEDULED` timeline entry — hence our deterministic key + active `(awb, action)` guard + `resolved` conversation lock.

### `services/safety-guard` (Internal port 8002)
Deterministic, **zero-LLM** compliance gate executed **before and after** every LLM invocation:
- **PII Masking (`safety_guard/pii.py`)**: Masks Indian phone numbers (`+91`, 10-digit mobiles starting 6–9) to `<PHONE_1>`, street addresses to `<ADDR_1>`, and known customer names to `<NAME_1>`. Returns a local-only vault map used solely to re-hydrate TMS write-backs and customer-facing confirmations — never sent to LLM prompts, audit logs, or `/api/ops/*` responses.
- **Pre-LLM Compliance (`safety_guard/compliance.py`)**:
  - Instant `STOP` / opt-out detection (English, Hinglish, Hindi, Tamil) → calls TMS opt-out endpoint, confirms once, cancels pending reminders, hard-locks conversation.
  - Abuse / hostility detection → closes politely in the customer's language, shares ops contact (`OPS_SUPPORT_EMAIL` / `OPS_SUPPORT_PHONE`), zero TMS write-back.
  - Discount / refund / cashback / free-delivery demand detection → immediately replies with policy-safe refusal (no promise!) and pivots back to valid rescue options.
- **Post-LLM Filter (`safety_guard/compliance.py`)**: Regex blocks any generated or manual-ops reply promising refunds, discounts (`10% off`, `₹100 off`), cashback, free delivery, or waived fees in English, Hinglish, Hindi, or Tamil.

### `services/orchestrator` (Internal port 8004)
- **Tailored Openers (`orchestrator/openers.py`)**: Reason-code and `courier_remark`-specific openers across English, Hinglish (Roman), Hindi (Devanagari), and Tamil (Tamil script), with city-based language fallback when `preferred_language` is `null` (Tamil for Chennai/Coimbatore, bilingual EN+Hinglish for Delhi/Jaipur/Lucknow/Patna/Mumbai, English for Bengaluru/Hyderabad/Pune) and Friday/Saturday Sunday-rollover notes.
- **Hybrid Structured-JSON NLU & Multi-Provider Failover (`orchestrator/llm_client.py`)**:
  - **Confirm fast-path:** Unambiguous English/Hinglish/Hindi/Tamil yes/no replies when `status == "awaiting_confirmation"` bypass the LLM (`provider="rule:fast_path"`), cutting **41.9%** of turns on the pilot pack (499 → 290 LLM calls).
  - **Failover chain:** `Gemini` (`gemini-3.5-flash-lite`, `x-goog-api-key`, `responseMimeType: "application/json"`, `responseSchema`, deprecated `temperature` omitted) → optional `Groq` (`openai/gpt-oss-20b`, OpenAI-compatible JSON mode) → optional `OpenRouter` (`openrouter/free`, OpenAI-compatible JSON mode) → deterministic `RuleBasedMultilingualParser`.
  - **Resilience:** Pooled `httpx.AsyncClient`, optional async pacing (`LLM_MIN_INTERVAL_SECONDS`), bounded retries with exponential backoff + jitter (honoring `Retry-After` and Gemini `retryDelay`), fenced-JSON stripping, and **per-provider circuit breakers** (daily `PerDay` `429` quota or `401`/`402`/`403` fail over immediately with zero wasted retries; 3 consecutive transient failures open that provider's circuit for 60s before a half-open probe).
  - Only PII-masked text leaves `safety-guard` regardless of which provider responds; tracks per-provider live calls, failovers, retries, circuit skips, and token counts.
- **State Machine (`orchestrator/state_machine.py`)**:
  - States: `open` → `collecting_details` / `collecting_address` → `awaiting_confirmation` → `resolved` (locked against follow-up writes; `STOP` still honored) | `opted_out` | `closed_politely` | `escalated_ops`.
  - **IST Date Guard**: Allows only `today` through `today + 3 days` (IST); strictly blocks **Sundays** and proposes valid alternatives.
  - **Pincode Guard**: Requires `line1`, `landmark`, and 6-digit `pincode` verified via TMS `GET /v1/pincodes/{pincode}` (`valid && serviceable`). Handles TMS 5xx gracefully without crashing HTTP requests and preserves partial address slots across turns.
  - **Confirm-Before-Write**: Always echoes the full structured action back to the customer and requires explicit confirmation before committing TMS write-back.
  - **No-Reply & Voice Fallback (`orchestrator/voice_hook.py`)**: Sends **exactly 1 reminder** on first idle tick; on next idle tick escalates to `escalated_ops` and triggers the pluggable outbound voice call webhook hook (suppressed when `cod_amount < ₹200`, and billed at `₹2.50` only when actually dispatched via webhook).

### `services/ops-audit` (Internal port 8003)
- **Database (`ops_audit/db.py`, `ops_audit/models.py`)**: SQLAlchemy 2.0 ORM supporting SQLite (default local) and PostgreSQL (`postgresql+psycopg://...` via `psycopg[binary]`). Optional Redis pub/sub publishes live events (`ndr_rescue:events`; subscriber/cache integration is planned for multi-replica gateways).
- **Append-Only Event Timeline**: Every state transition writes an immutable row: `ndr_ingested`, `message_sent`, `message_received`, `pii_masked`, `opt_out`, `human_takeover`, `human_message_sent`, `tms_write_attempted`, `tms_write_verified`, `tms_write_failed`, `reminder_sent`, `voice_fallback_triggered`, `safety_blocked`, `escalated_ops`.
- **Per-Brand Configuration**: Stores `tone`, `allowed_actions`, `languages`, `support_contact`, and `voice_fallback_enabled` for all 10 pilot brands (`allowed_actions`, `languages`, and `voice_fallback_enabled` enforced at runtime; `tone` and `support_contact` stored for upcoming prompt/template injection).
- **Human Takeover Lock**: One-click lock suppresses AI auto-replies and automatic TMS writes; manual replies are blocked (`409`) on `opted_out`/`closed_politely`, checked by the no-promise filter (`422`), and update `cost_inr`.
- **Queue Prioritization & KPIs (`packages/common/pricing.py`)**: Queue sorts `attempt_no DESC, updated_at DESC` so Attempt #2 NDRs surface first. Live metrics include `contacted`, `resolved`, `rescued_count`, `rescued_pct`, `rto_count`, `opted_out_count`, `escalated_count`, `median_resolve_seconds`, `total_cost_inr`, and **`cost_per_rescued_inr`** (real LLM tokens + WhatsApp utility msg rate + amortized infra + dispatched voice calls).

### `services/api-gateway` (Port 8000)
Single public entry point with CORS and WebSocket (`/ws/ops`):
- **Eval Hooks** (strictly gated by `ENABLE_EVAL_HOOKS=true`; returns `404` when disabled):
  - `POST /api/eval/conversations` `{ "awb", "tms_api_key" }` → `{ "conversation_id", "messages": [{"text"}] }`
  - `POST /api/eval/conversations/{id}/messages` `{ "text" }` → synchronous full pipeline → `{ "messages": [{"text"}] }`
- **Customer Chat API**: `GET /api/chat/{conversation_id}`, `POST /api/chat/{conversation_id}/messages`
- **Ops Console API**: `GET /api/ops/kpis`, `GET /api/ops/conversations` (filters: `status`, `reason_code`, `language`, `brand`, `q`; raw `messages[].text` stripped), `GET /api/ops/conversations/{id}` (sanitized conversation + append-only timeline), `POST /api/ops/conversations/{id}/takeover`, `POST /api/ops/conversations/{id}/reply` (auto-locks takeover, blocked `409` on `opted_out`/`closed_politely`, no-promise checked `422`), `POST /api/ops/conversations/{id}/reminder`, `GET/PUT /api/brands`, `POST /api/ops/ingest/poll`, `POST /api/ops/sandbox/demo-ndr`
- **TMS Webhook**: `POST /api/webhooks/tms`
- **WebSocket**: `WS /ws/ops` streams real-time conversation updates, audit events, and KPI refreshes.

### `frontend/` (Remote Next.js App, Port 3000)
Standalone App Router application deployable directly to Vercel. Communicates exclusively with `api-gateway` via `NEXT_PUBLIC_API_BASE_URL` (deriving `ws://` / `wss://` for `/ws/ops`):
- `/chat/[conversationId]` — WhatsApp-style customer chat simulator (language/status strip, quick-reply test chips, read ticks, delivery metadata).
- `/ops` — Live Ops Console with KPI strip (including **₹ cost/rescue** vs ₹10 ceiling), filters, conversation queue, live thread with redacted PII markers, append-only shipment timeline, one-click **Human Takeover** toggle + agent reply box, reminder/voice-fallback trigger, and per-brand config panel.

## 3. Data Model

Operational state is stored via SQLAlchemy 2.0 (`services/ops-audit/ops_audit/models.py`, SQLite locally or PostgreSQL in production), while `services/tms-adapter` maintains a separate durable SQLite write-idempotency ledger (`services/tms-adapter/tms_adapter/idempotency.py`).

```mermaid
erDiagram
    conversations ||--o{ audit_events : "logs"
    brand_configs ||--o{ conversations : "configures"
    conversations ||--o{ write_attempts : "awb (logical)"

    conversations {
        string conversation_id PK
        string awb
        string ndr_id
        string brand
        string reason_code
        int attempt_no
        string language
        float cod_amount
        string status
        string outcome_action
        bool opted_out
        bool human_takeover
        bool tms_write_verified
        string tms_idempotency_key
        float cost_inr
        string created_at
        string resolved_at
    }
    audit_events {
        int id PK
        string awb
        string conversation_id
        string event_type
        text payload_json
        string created_at
    }
    brand_configs {
        string brand PK
        string tone
        text allowed_actions_json
        text languages_json
        string support_contact
        bool voice_fallback_enabled
        string updated_at
    }
    write_attempts {
        string idempotency_key PK
        string awb
        string ndr_id
        string action
        text payload_json
        string status
        int attempt_count
        string payment_link
        text last_error
        string updated_at
    }
```

| Table | Store | Key Constraints & Privacy Notes |
| :--- | :--- | :--- |
| `conversations` | `ops-audit` DB | PK `conversation_id`; indexed on `awb`, `ndr_id`, `brand`, `reason_code`, `language`, `status`, `outcome_action`, `created_at`. Holds `pii_vault_json` and `tms_api_key_ref` strictly server-side (raw message text and vault/key fields are stripped from `/api/ops/*` and `/ws/ops`). |
| `audit_events` | `ops-audit` DB | Append-only (`id` auto-increment PK); indexed on `awb`, `conversation_id`, `event_type`, `created_at`. Stores masked previews and structured metadata only (0 PII leaks verified on 300-conv eval). |
| `brand_configs` | `ops-audit` DB | PK `brand`; pre-seeded for all 10 pilot brands. `allowed_actions`, `languages`, and `voice_fallback_enabled` are enforced at runtime; `tone` and `support_contact` are stored for future prompt/template customization. |
| `write_attempts` | `tms-adapter` SQLite (WAL) | PK `idempotency_key` (SHA-256 prefix of `awb:ndr_id:action:canonical_payload`); **partial unique index** `UNIQUE(awb, action) WHERE status IN ('pending', 'verified')` prevents conflicting or duplicate active writes even when `ndr_id` is empty. |

## 4. Key Design Trade-offs

| Decision | Chosen Approach | Alternative | Why Chosen & Accepted Trade-off |
| :--- | :--- | :--- | :--- |
| **Deployment shape** | Modular microservices + `USE_REMOTE_SERVICES=false` in-process mode | Pure monolith or mandatory Kubernetes | Real service boundaries for Docker Compose/prod while keeping single-container free-tier hosting (Render/Railway) simple and fast. Trade-off: in-process mode shares one process failure domain. |
| **Ingestion** | Paginated polling (`50/page`) + webhook endpoint | Webhooks only | Kick-off/sandbox note dropped webhooks; polling catches missed NDRs safely under 26 req/min. Trade-off: background cron scheduler isn't wired yet (manual trigger via `/api/ops/ingest/poll`). |
| **Idempotency & storage** | Local SQLite WAL ledger + read-after-write `GET` | Trusting TMS header alone / Postgres advisory locks | Protects against lost responses and duplicate writes with different keys; zero external dependency for `tms-adapter`. Trade-off: multi-replica `tms-adapter` deployments should migrate `write_attempts` to Postgres. |
| **Compliance guardrails** | Deterministic regex pre- and post-LLM (`safety-guard`) | LLM-as-a-judge moderation | Zero latency, zero cost, guaranteed deterministic enforcement of `STOP`, PII masking, and no-promise rules. Trade-off: novel phrasing can occasionally miss a regex and relies on both prompt rules + regex. |
| **LLM resilience** | Confirm fast-path + multi-provider free failover (`Gemini → Groq → OpenRouter → rule`) + circuit breakers | Single paid vendor | Survives free-tier daily caps, `401`/`402`/`403`, and `503` blips without crashing live jury demos, while keeping cost ~₹1/rescue. Trade-off: subtle phrasing extraction accuracy is slightly lower when degraded to the rule parser; prod should enable Tier 1 billing. |
| **Eval hook execution** | Synchronous pipeline inside `POST /api/eval/conversations/{id}/messages` | Async queue + polling | Matches the exact automated eval contract (writes finish before HTTP `200`). Trade-off: holds HTTP connection open during TMS retry/backoff on transient `5xx`. |
| **Ops auth & webhook security** | No login on `/ops` (demo requirement); `ENABLE_EVAL_HOOKS` defaults `false` | Full OAuth/JWT + HMAC enforcement | Lets reviewers open the live link directly without login cookies. Trade-off: production rollout must add SSO/RBAC on `/ops`, verify `TMS_WEBHOOK_SECRET`, and encrypt `tms_api_key_ref` at rest. |

## 5. Swapping in a Real Carrier TMS

Zero changes are needed in `safety-guard`, `orchestrator`, `ops-audit`, `api-gateway`, or `frontend`:

1. Create `services/tms-adapter/tms_adapter/providers/delhivery_live.py` implementing `BaseTMSProvider` from `tms_adapter/base.py`.
2. Reuse `KeyedRateLimiter` and `IdempotencyStore` so rate caps and lost-response read-after-write verification carry over automatically.
3. Register the provider key in `services/tms-adapter/tms_adapter/factory.py`:
   ```python
   PROVIDERS["delhivery_live"] = lambda cfg: DelhiveryLiveTMSProvider(cfg)
   ```
4. Set environment variables:
   ```env
   TMS_PROVIDER=delhivery_live
   TMS_BASE_URL=https://track.carrier.example
   TMS_API_KEY=<production_secret>
   TMS_RATE_LIMIT_PER_MIN=<carrier_limit_minus_buffer>
   ```
5. Restart `tms-adapter`.
