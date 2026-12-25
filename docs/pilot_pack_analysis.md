# Pilot Package Analysis — Dellivery COD NDR Rescue

> **Scope & Safety Notice:** Read-only analysis of `pilot_package/` (v1.1) cross-checked against the current repository (`docs/`, `services/`, `eval/`, `tests/`, `frontend/`, `.gitignore`). **No raw customer phone numbers, customer names, street addresses, secrets, API keys, or verbatim customer conversation transcripts appear in this document.** All examples use aggregate counts, regex-class descriptors, and short masked paraphrases. Facts, inferences, recommendations, and `UNVERIFIED` items are explicitly separated.

---

## 1. Executive Summary

- **What is in the pack:** Five files totaling **1,033,030 bytes (~1.03 MB)**: three Markdown documents (`README.md`, `client_brief.md`, `kickoff_transcript.md`) and two JSONL datasets (`ndr_events.jsonl` with **2,000** NDR events; `sample_conversations.jsonl` with **300** labeled conversations / **499** customer turns).
- **Data veracity (`Fact`):** Both JSONL datasets are **100% synthetic** (prefixed IDs `NDRSAMPLE*`/`DLVSAMPLE*`, 192 uniform name combinations, 7 street templates with `Indiranagar` placed in 9 wrong cities, flat 24/7 IST timestamps, uniform PIN suffixes `010`–`098`, 100% COD, random brand × item pairs, and 130/300 unique exact turn sequences). Treat them as sandbox and regression fixtures, not production-grade statistical truth.
- **Strongest operational & product signals (`Fact` + `Inference`):**
  1. **Language & script blind spot:** **613/2,000 (30.65%)** NDR rows have `preferred_language: null`, yet the remaining 1,387 rows map deterministically by city (`ta`, `hi`, `en`). Meanwhile, `sample_conversations.jsonl` has **88/300 (29.3%)** Roman-script `hinglish` rows despite **0** `hinglish` labels in `ndr_events.jsonl`. Defaulting all nulls to English hurts reach.
  2. **Granular courier remarks are unused:** `ADDRESS_ISSUE` (462) splits into 3 distinct blockers (pincode mismatch 176, missing house number 151, missing landmark 135) and `CUSTOMER_REFUSED` (266) splits into door refusal (136) vs. not ordered (130), yet openers ignore `courier_remark`.
  3. **Weekend/Sunday collision risk is hidden by current eval:** **401/2,000 (20.1%)** NDRs occur on Sunday IST and **406/2,000 (20.3%)** on Saturday IST — so "tomorrow" hits blocked Sunday for **>1 in 5** events. The current eval defaults to Thursday (`2026-12-24`) and never exercises Sunday rollover.
  4. **Half the dataset is already Attempt #2, and `resolved` is unlocked:** **1,015/2,000 (50.75%)** NDRs are `attempt_no: 2`, yet the state machine does not lock `status == "resolved"` against a second write with a new idempotency key — conflicting directly with the documented vendor double-booking incident.
  5. **Freight economics & missing live metrics:** RTO two-way freight (`₹150–₹200`) exceeds order value on **54/2,000 (2.7%)** orders (`<₹200`, all `₹199`) and exceeds **25%** of order value on **30.5%–42.7%** of orders. The `₹10/rescue` finance ceiling exists **only in the kick-off transcript** (not `client_brief.md`), and the current `₹1.26/rescue` eval figure is **`rule` mode only** (`₹0` LLM tokens; live Gemini unverified).
- **Critical repo safety finding (`Fact`):** `.git/` does **not** exist yet — the repository is **uninitialized**, so history is clean. However, `.gitignore` does **not** ignore `pilot_package/`, `data/`, `*.jsonl`, `eval/eval_report*.json`, or `.env.*`, and several files (`tests/test_safety_guard.py`, `tests/test_orchestrator.py`, `frontend/src/app/chat/[conversationId]/page.tsx`, `services/api-gateway/api_gateway/main.py`, `eval/run_eval.py`) contain verbatim sample-turn templates, a hardcoded sandbox download URL, or raw-text exposure that **must** be cleaned before running `git init`.
- **Headline recommendation:** Lock down `.gitignore` and relocate `pilot_package/` before initializing Git; close the top operational gaps (city-based language inference, `courier_remark`-tailored openers, `resolved` & `opted_out` locks, automated poller/reminder workers, and server-side PII stripping in `/api/ops/*`); and run a live `--mode gemini` + Saturday-IST evaluation alongside the 10 open discovery questions.

---

## 2. Package Inventory

### Directory Tree

```text
pilot_package/                  # 5 files, 1,033,030 B (~1.03 MB) — NOT gitignored!
├── README.md                   #     747 B — pack v1.1 manifest & sandbox contract
├── client_brief.md             #   1,542 B — ops problem, goals, constraints, 4-week targets
├── kickoff_transcript.md       #   2,335 B — unstructured kick-off call (hidden reqs)
├── ndr_events.jsonl            # 932,981 B — 2,000 synthetic COD NDR event records
└── sample_conversations.jsonl  #  95,425 B — 300 labeled eval conversations (499 turns)
```

### Inventory Table

| File | Type | Purpose | Required | Contains PII? |
| :--- | :--- | :--- | :--- | :--- |
| `pilot_package/README.md` (747 B) | Markdown manifest | Pack v1.1 overview, file index, Mock TMS sandbox URL & tenant key endpoint (`POST /v1/sandbox/tenants`), tenant-isolation behavior, and `customer_turns` format (`[]` = no reply) | Yes (setup & eval contract) | No (public sandbox URL reference only; no secrets or customer PII) |
| `pilot_package/client_brief.md` (1,542 B) | Markdown brief | Problem statement, 4 pilot goals, hard operational/legal/brand constraints, and 4-week success targets from the Head of Last-Mile Operations | Yes (product requirements) | No customer PII (contains 1 internal stakeholder name/title only; no phones, addresses, emails, or secrets) |
| `pilot_package/kickoff_transcript.md` (2,335 B) | Markdown call transcript (auto-generated, lightly edited) | Kick-off call with Ops Head, TMS Engineer, and NDR Desk Lead surfacing TMS quirks, idempotency incident, language/script split, abuse/refusal/pincode/discount/reminder/`STOP` rules, Friday demo bar, and `₹10/rescue` ceiling | Yes (hidden requirements & operational realities) | No customer PII (internal stakeholder first names & roles only; no phones, addresses, emails, or secrets) |
| `pilot_package/ndr_events.jsonl` (932,981 B) | JSONL dataset (2,000 rows) | Simulated NDR event feed covering 10 brands, 10 cities, 5 reason codes, 8 remarks, COD amounts, synthetic addresses, phones, names, and single-item order lines | Yes (integration & data sizing) | **Yes — synthetic PII-shaped fields** (2,000 10-digit phones, 192 unique customer names, 1,404 unique street lines, 2,000 AWBs & NDR IDs) |
| `pilot_package/sample_conversations.jsonl` (95,425 B) | JSONL eval fixture (300 rows) | Golden conversation dataset spanning 9 actions × 4 languages (`en`, `hinglish`, `hi`, `ta`) with conditional `gold` schemas and `must_reject_pincode` checks | Yes (eval & behavior spec) | **Yes — synthetic conversation & address fields** (499 turns, 4 unique corrected street lines/landmarks, 9 valid PINs; 0 phone numbers) |

### Manifest Notes (`pilot_package/README.md`)

- **Pack version:** v1.1.
- **Sandbox contract (`Fact`):** `pilot_package/README.md` points to a public CloudFront-hosted Mock TMS sandbox (`<sandbox-cloudfront-host>`, referenced directly in the manifest and several repo files listed in Section 11) with self-service tenant provisioning via `POST /v1/sandbox/tenants`.
- **Per-tenant dataset isolation (`Fact`):** Each tenant key receives its own copy of 2,000 NDR events with distinct AWB/NDR prefixes and **fresh `attempted_at` timestamps** — creating a subtle drift vs. the repo's hardcoded `2026-12-24` eval reference date (Section 4).
- **Conversation format (`Fact`):** `sample_conversations.jsonl` encodes simulated inbound messages in `customer_turns`; an empty list `[]` denotes a silent (`no_reply`) customer.

---

## 3. Client Context

### `CLIENT CONTEXT`

*(Paraphrased from `pilot_package/client_brief.md` and `pilot_package/kickoff_transcript.md`; internal stakeholder names replaced by roles for public-safe hygiene.)*

- **Business context**
  - *Fact:* Dellivery handles Cash-on-Delivery (COD) shipments for D2C brands. Approximately **18%** of COD shipments fail on the first delivery attempt (NDR). Each Return-to-Origin (RTO) costs the brand **₹150–₹200** in two-way freight, and brands are churning due to high RTO rates. Engagement scope is a 5-day FDE placement leading into a 4-week pilot.
  - *Inference:* Dellivery faces immediate commercial churn pressure from D2C brands and needs verifiable ROI without introducing carrier penalties or brand bill-backs.
  - *`UNVERIFIED`:* Whether the stated **31%** baseline RTO rate applies to **all COD shipments** or strictly to **NDR shipments** (mathematically inconsistent as an overall COD share if only 18% fail first attempt unless repeat attempts/other cohorts enter); monthly NDR volume across Dellivery; commercial billing model (subscription vs. per-rescue vs. churn retention).

- **Manual NDR workflow**
  - *Fact:* A **40-person NDR desk in Gurugram** works off a spreadsheet and places manual outbound calls. The desk reaches **~35%** of NDR customers, typically after the courier has already marked the shipment for RTO. Agents are instructed to close abusive calls politely, check/escalate wrong pincodes manually, and avoid spamming (one reminder preferred).
  - *`UNVERIFIED`:* Shift hours, calls/agent/day, existing telephony/CRM tooling, exact courier RTO cutoff window after failed delivery, and baseline manual labor cost per call or rescued shipment.

- **Users & priorities**
  - *Fact — Head of Last-Mile Operations:* Reduce brand churn by lowering RTO; Friday demo must show a single screen with every conversation, human jump-in capability, rescued count, and `₹` cost per rescued shipment (`<= ₹10` to defend to finance).
  - *Fact — NDR Desk Lead & 40 Gurugram agents:* Handle real customer scripts/languages (Roman Hinglish, Tamil, Devanagari Hindi), capture complete corrected addresses (house number + landmark + pincode), terminate angry/abusive exchanges politely, avoid spam, and keep customer phone numbers out of third-party AI tools.
  - *Fact — TMS Engineer:* Survive the legacy **30 req/min** rate limit, dropped webhooks, and intermittent 5xx errors; enforce `Idempotency-Key` on all writes to prevent duplicate courier runs; verify pincodes via the pincode endpoint prior to address updates; call the opt-out endpoint immediately on `STOP`.
  - *Fact — Brands & Legal (indirect stakeholders):* Zero unauthorized refunds, discounts, or free-delivery promises; zero phone/address PII in third-party AI logs; strict permanent `STOP` compliance.

- **Stated success metrics**
  - *Fact (4-week pilot, `client_brief.md`):* RTO rate on pilot brands **`31% → <24%`**; re-attempt success **`>70%`**; median time to resolve **`<2 hours`**; operational goal to reach every NDR customer **`<30 min`** from failed attempt.
  - *Fact (Friday demo, `kickoff_transcript.md` only):* Cost per rescued shipment **`<= ₹10`** (absent from `client_brief.md`).
  - *`UNVERIFIED`:* Baseline **re-attempt delivery success rate** (`client_brief.md` reports `~35%` **reach rate**, not re-attempt success); exact start of the `<2h` resolution clock (`attempted_at` vs. `ndr_ingested_at` vs. DB `created_at`); definition of "rescued" (action booked vs. next-day delivered); whether `₹10/rescue` is variable-only (API/messaging) or fully loaded (including Gurugram takeover labor).

- **Brand & customer constraints**
  - *Fact:* Legal prohibits sending customer phone numbers or addresses to third-party AI logs. `STOP` triggers TMS opt-out and permanently halts messaging. Brands prohibit promising refunds, discounts, or free delivery (prior incident: a desk agent offered **10% off** to prevent an RTO and the brand billed Dellivery). Re-attempts are allowed today through **+3 days**, **no Sundays**, slots `morning` / `afternoon` / `evening`. Customers who refuse or claim they never ordered must be marked RTO without arguing.
  - *`UNVERIFIED`:* Whether customer **names**, **landmarks**, and **AWBs** fall under the third-party AI log prohibition; explicit timezone confirmation (assumed IST) and public holiday calendar beyond Sundays; exact hour ranges for `morning`/`afternoon`/`evening` (assumed `9–1 / 1–5 / 5–9` in code); brand-specific action restrictions, tones, or escalation SLAs; whether brands allow a single polite question about household orders on "never ordered" claims before RTO.

- **TMS behaviour & API constraints**
  - *Fact:* Legacy NDR feed is paginated (**50/page**). Webhooks exist but drop events intermittently ("poll anyway"). Rate limit is **30 req/min per key**. Outages and intermittent 5xx errors are frequent (retries required). Write endpoints deduplicate **only** when `Idempotency-Key` is provided (prior incident: a vendor retried reschedule without it and duplicated the shipment in a courier run). Pincode lookup must precede address updates. TMS sends the prepaid payment link. Opt-out endpoint must be called on `STOP`.
  - *`UNVERIFIED`:* `Idempotency-Key` TTL and payload-conflict behavior (409 vs. replay), scope (`(awb, key)` vs. global); webhook HMAC signing scheme and retry policy; whether production limits are per-tenant or per-IP; UPI link expiry/failure callbacks; exact TMS uptime SLA and maintenance windows.

- **Operational pain points**
  - *Fact:* Late outreach after courier already marked RTO; spreadsheet workflow reaching only ~35%; brand churn from ₹150–₹200 RTO freight loss; flaky/slow legacy TMS with dropped webhooks & 500s; past vendor double-booking penalty; past 10% discount bill-back; frequent wrong/unserviceable pincodes; hostile/abusive customers; multilingual fragmentation (Hinglish Roman, Hindi Devanagari, Tamil script).

- **Kick-off decisions (`Fact`)**
  1. Poll the 50/page NDR feed regardless of webhooks.
  2. Retry 5xx safely with `Idempotency-Key` on all writes.
  3. Validate pincodes via the TMS pincode endpoint before address writes.
  4. Offer prepaid switch via TMS payment link for `COD_NOT_READY`; never offer discounts.
  5. Send max 1 reminder on no-reply, then route to the human desk.
  6. End politely on abusive customers.
  7. Do not argue with adamant refusals / "never ordered" — mark RTO.
  8. Call TMS opt-out endpoint on `STOP` and never message again.
  9. Exclude customer phone numbers and addresses from third-party AI logs.
  10. Demo one live Ops screen with jump-in takeover, rescued count, and `₹/rescue` on Friday.

- **Unresolved open questions:** RTO denominator, baseline re-attempt success, courier RTO cutoff & SLA clock start, human labor allocation in `₹10/rescue`, DPDP scope for names/landmarks/AWBs, public holiday calendar & slot hours, exact reminder delay, opt-out retry/override rules for ops staff, one-time household-member probe on "never ordered", and brand-specific exceptions / WhatsApp template approvals.

---

## 4. Kick-Off Transcript Insights

### Insights Table

| Insight | Evidence From Transcript | Product Implication | Priority |
| :--- | :--- | :--- | :--- |
| Poll even though webhooks exist | TMS Engineer warns webhooks drop events intermittently and advises polling the 50/page feed regardless | Primary ingestion must be a durable scheduled paginated poller (50/page) with watermark/dedupe; webhooks are best-effort acceleration only | **P0** |
| Legacy 30 req/min rate limit & frequent 500s | TMS Engineer confirms 30/min per key and intermittent 500s; Ops Head notes frequent outages | Enforce `<30/min` (e.g., 26/min) limiter, jittered backoff respecting `Retry-After`, and graceful degradation/escalation on sustained outages (including pincode lookups) | **P0** |
| Write retries require `Idempotency-Key` | Past vendor retried reschedule without the header, causing a duplicate shipment in the courier's run | Deterministic `Idempotency-Key`, persistent ledger enforcing uniqueness per active reschedule on `(awb, ndr_id, action)`, read-after-write GET verification, and lock on `resolved` chats | **P0** |
| Multilingual & script-specific customer mix | NDR Desk Lead notes ~half in north use Roman Hinglish; TN uses Tamil; older UP/Bihar users use Devanagari Hindi | Dynamic per-turn script/language detection & mirroring across `en`, `hinglish`, `hi`, `ta`; city-aware fallback opener when `preferred_language` is `null` | **P0** |
| End politely on abusive customers | NDR Desk Lead says customers get angry/abusive and agents are trained to end politely | Pre-LLM deterministic abuse detection (checked **before** `STOP` to avoid misclassifying angry `"stop"` phrases) returning localized polite close with zero TMS write and silence lock | **P0** |
| Refusal / "never ordered" = don't fight | Ops Head notes sometimes a family member ordered it, but if the customer insists, mark RTO without arguing | Non-pushy RTO confirmation; clarify with brands whether one gentle household-order check is allowed before finalizing RTO | **P1** |
| Address fix requires house no + landmark + verified pincode | Desk Lead notes pincodes are wrong very often and unserviceable ones fail; TMS Engineer points to pincode endpoint | Persist partial `line1`/`landmark`/`pincode` across turns; validate `^\d{6}$` and TMS `GET /v1/pincodes/{pin}` before confirming and writing | **P0** |
| Prepaid switch allowed; zero discounts ever | Ops Head allows TMS payment link for `COD_NOT_READY`, and recounts a past 10% discount offer billed back to Dellivery | Offer prepaid link cleanly; dual pre/post-LLM deterministic no-promise guardrails; **avoid dropping valid reschedule info** in mixed turns mentioning "discount" | **P0** |
| Strict 1-reminder cap, then hand off to desk | Desk Lead asks about no-reply; Ops Head mandates one reminder, then escalation to team (no spam) | Automated timer scheduler enforcing `max_reminders = 1` + auto-escalation to ops queue (optional voice hook gated and labeled clearly) | **P0** |
| `STOP` → TMS opt-out + permanent silence | TMS Engineer mandates calling opt-out endpoint and never messaging again (legal requirement) | Hard `opted_out` lock blocking AI, reminders, **and human desk replies**; retry queue for transient TMS opt-out write failures | **P0** |
| Friday demo: single ops screen + rescue count + `₹/rescue <= ₹10` | Ops Head needs every conversation on one screen, jump-in takeover, rescued count, and finance-ready `₹/rescue` | Remove 200/500 UI cap or add pagination; add live shipment snapshot; honest cost model (live LLM tokens, human-reply recount, separate mock voice cost, labor note) | **P0** |
| No customer numbers in third-party AI logs | Desk Lead warns Legal forbids sending customer numbers to third-party LLM providers | Deterministic pre-LLM masking (`<PHONE_n>`, `<ADDR_n>`) + audit redaction + restrict/encrypt raw `messages_json`, `pii_vault_json`, names, and landmarks | **P0** |

### Requirements in Transcript/Brief **Missing** from Current Build

1. **Automated 30-min SLA ingestion & background poller:** `TMS_POLL_ENABLED` and `TMS_POLL_INTERVAL_SECONDS` (`packages/common/config.py:39-40`) are dead config; polling is manual-only (`POST /api/ops/ingest/poll`) and no outreach-latency KPI (`first_outbound_at - attempted_at`) exists.
2. **Automated 1-reminder scheduler:** `tick_no_reply()` (`state_machine.py:643-693`) runs only via manual HTTP trigger — no background worker or timer exists.
3. **Webhook auth & deduplication:** `POST /api/webhooks/tms` (`api_gateway/main.py:369-378`) ignores `TMS_WEBHOOK_SECRET` and does no AWB/NDR deduplication. Manual poll dedupe checks `list_conversations()` capped at `limit=200` (`ops_audit/service.py:352,363`, `api_gateway/main.py:267`).
4. **Hard `opted_out` block on human replies + TMS opt-out retry queue:** `append_human_reply()` (`api_gateway/adapters.py:255-310`) allows manual replies on `opted_out`/`closed_politely` chats; failed `tms.opt_out()` writes (`state_machine.py:372-380`) have no retry/reconciliation worker.
5. **See-every-conversation pagination & auth:** `list_conversations()` caps at 200 default / 500 max (vs. 2,000 NDR events in the pack); zero authentication/RBAC exists on `/api/ops/*` or `/ws/ops` for a 40-person desk.
6. **Complete finance & pilot KPIs:** `compute_kpis()` (`ops_audit/service.py:413-459`) lacks courier re-attempt **delivered** success rate (`>70%` target), outreach latency (`<30 min`), per-brand RTO vs. baseline, and `cost_inr` updates when `human_ops` sends replies (`adapters.py:281-283`).
7. **Resilient error handling on `tms.check_pincode()`:** `state_machine.py:521` lacks `try/except`, risking HTTP 500 instead of graceful degradation/escalation during a TMS outage.
8. **Active `BrandConfig.tone` / `support_contact` & vault encryption:** Stored in `brand_configs` (`ops_audit/models.py:76-85`) but ignored by `openers.py`, `llm_client.py`, and `guard.py`; `pii_vault_json`, `messages_json`, and `tms_api_key_ref` (`models.py:32-33,48`) are plaintext in DB.
9. **Live Gemini evaluation:** `eval/run_eval.py` report (`300/300`, `₹1.26/rescue`) is `rule` mode only; live Gemini NLU (`llm_client.py:249-414`) has zero automated eval coverage.
10. **Runtime packaging readiness:** No `load_dotenv()` call, missing `psycopg` in `services/ops-audit/requirements.txt` (vs. `docker-compose.yml:60` `postgresql+psycopg://`), no root `Dockerfile`, no Alembic migrations or background worker.

### Assumptions in Current Build **Contradicted** by Transcript, Brief, or Code Docs

1. **Manual trigger suffices for `<30 min` outreach / 1 reminder:** Contradicts SLA and automated follow-up expectations.
2. **Resolved chats can stay open for new messages:** `state_machine.py:331-334` omits `"resolved"` from the silence lock, allowing a follow-up message to trigger a second reschedule with a **new** `Idempotency-Key` — contradicting the double-booking rule. Similarly, `sandbox.py:209-225` fabricates `ndr_id=f"NDR-{shipment.awb}"` on `/v1/ndr` fallback, risking key mismatch vs. the real `ndr_id`.
3. **Any mention of "discount/refund" should abort the entire turn:** `compliance.py:76` regex blocks the whole turn pre-LLM, dropping valid reschedule/slot intent in mixed turns or negations (e.g., *"no refund needed, send tomorrow morning"*).
4. **Ops replies may ignore `opted_out` / `closed_politely` and omit cost recalculation:** Violates legal `STOP` rules and Finance's `₹/rescue` accuracy requirement.
5. **Rule-mode `₹1.26/rescue` satisfies Finance's `₹10/rescue` question:** Excludes real LLM tokens (live Gemini untested), omits human desk takeover labor, bills **`₹2.50` for mocked voice hooks** (`state_machine.py:683-686`), and assumes flat `₹0.145/msg` instead of Meta conversation-window pricing.
6. **Zero-argument immediate RTO on "never ordered":** Transcript notes sometimes a family member placed the order; current code skips any optional 1-time household probe (safer/less pushy, but diverges from transcript nuance).
7. **200-row queue & unauthenticated `/ops` matches Friday/desk expectations:** Contradicts "sees every conversation" at 2,000-event scale.
8. **Codebase documentation drift (`README.md`, `ARCHITECTURE.md`, `docs/discovery.md`):**
   - `README.md:42` cites broken `uvicorn services.api-gateway.app.main:app` (actual: `api_gateway.main:app`).
   - `README.md:59` and `ARCHITECTURE.md:36-69` (plus swap guide lines 98–101) cite stale `app/*.py` paths instead of `tms_adapter/`, `safety_guard/`, `ops_audit/`, `orchestrator/`.
   - `README.md:110` references a missing root `Dockerfile` (only per-service Dockerfiles exist).
   - `ARCHITECTURE.md:83` claims `GET /api/ops/conversations/{id}` returns a shipment snapshot; `api_gateway/main.py:210-217` returns only `conversation` + `timeline`.
   - `ARCHITECTURE.md:83` implies `/reply` pairs with takeover without noting `adapters.py:281` silently sets `human_takeover=True` on reply even for `opted_out`/`resolved`/`closed_politely` chats.
   - `README.md:21` / `ARCHITECTURE.md:24` imply a Redis cache; `ops_audit/db.py:19-43` is publish-only with zero subscribers.
   - `README.md:89,93,96,99` *does* label `300/300` and `₹1.26/rescue` as `(Rule Mode, IST ref 2026-12-24)` with `₹0` LLM cost (estimating `~₹1.35–₹1.50` for Gemini 2.5 Flash on line 96), so live Gemini remains unverified. `README.md:95` claims "0 raw PII leaks in append-only audit logs", which applies to `audit_events` only — not `conversations.messages_json[].text`, `pii_vault_json`, or `tms_api_key_ref`.
   - `docs/discovery.md:22` states mean COD `₹926.20` (actual `ndr_events.jsonl` mean is **`₹926.25`**); `docs/discovery.md:40` conflates `~35%` reach rate with re-attempt success; `docs/discovery.md:41` cites `ndr_ingested_at` while `ops_audit/service.py:432` subtracts `created_at`.
   - `pilot_package/README.md` issues fresh `attempted_at` timestamps per sandbox tenant key, whereas `eval/run_eval.py` uses fixed Thursday `2026-12-24` (and `/api/eval/*` accepts no `reference_date` override).

### Exact Statements to Add to `docs/discovery.md`

- **Under §2 (Current Process & Pilot Pack Baseline):**
  - *"Note on metrics baseline: `client_brief.md` reports a ~35% manual **reach rate** and a 31% baseline RTO rate; baseline **re-attempt delivery success rate** is `UNVERIFIED` and must be measured during pilot week 0. Whether the 31% RTO rate is calculated over all COD shipments or over NDR shipments is `UNVERIFIED` and requires confirmation."*
  - *"Past operational incidents documented in kick-off: (a) a vendor retried a reschedule without `Idempotency-Key`, duplicating a shipment in a courier's run; (b) a desk agent offered 10% off to save an RTO and the brand billed Dellivery."*
  - *"Mean COD value in `ndr_events.jsonl` (n=2,000, total ₹1,852,500) is ₹926.25 (not ₹926.20), and 401/2,000 (20.1%) `attempted_at` timestamps fall on Sunday IST; 54 orders (2.7%) are priced below the ₹200 upper RTO freight cost."*
- **Under §3 (Pilot Targets):**
  - *"Source attribution: The `< ₹10 / rescue` cost ceiling originates from the kick-off call (Finance story for Friday's review), not `client_brief.md`. Pilot KPI tracking must separate (i) action-booked rescue rate, (ii) verified next-attempt delivered rate (`>70%` target), (iii) outreach latency (`<30 min` from `attempted_at`), and (iv) fully loaded vs. variable-only ₹/rescue."*
- **Under §4 (In Scope) / Open Questions:**
  - *"For `never ordered` claims, the kick-off notes sometimes a family member placed the order; product must confirm with brands whether one non-pushy household check is allowed before marking RTO."*
  - *"Legal/DPDP clarification pending: confirm whether customer names, landmarks, and AWBs are also excluded from third-party AI logs alongside phone numbers and street addresses, and confirm whether ops agents may ever override a `STOP` opt-out."*
  - *"Explicitly confirm exact IST slot hour windows, public holiday exclusions beyond Sundays, reminder wait duration (e.g., 2–4 hours), and courier RTO cutoff window."*

---

## 5. Dataset Inventory

### Summary Table

| Dataset | Rows | Columns | Primary Key | Missing Data | Key Issues |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `ndr_events.jsonl` (932,981 B) | 2,000 | 12 top-level / 18 leaf (`items[]` unpacked) | `ndr_id` (2,000 unique, `NDRSAMPLEDDDDD`); `awb` also 2,000 unique (`DLVSAMPLEDDDDDD`) | `customer.preferred_language`: **613 null (30.65%)**; all other 17 leaf fields: 0 null/empty | 100% synthetic (7 address templates, `Indiranagar` in 9 wrong cities, 192 names, 100% COD, 180 multi-brand SKUs, 24/7 IST hours, 20.1% Sun attempts, 0 `hinglish` labels) |
| `sample_conversations.jsonl` (95,425 B) | 300 | 7 top-level / 14 leaf (4 conditional `gold` schemas) | `conversation_id` (300 unique, `CONVDDD`) | `customer_turns`: **21 empty `[]` (7.0%, all `no_reply`)**; `gold.*` fields are action-conditional (`action` present on all 300) | Only 5/10 NDR brands covered; Jaipur underrepresented (7 rows, 0 `address_update`/`reattempt`); 130/300 unique turn sequences (140 unique individual turns / 499); all 11 `must_reject_pincode` tests are 5-digit truncations only |

*Conditional `gold` schemas in `sample_conversations.jsonl`:*
- `('action', 'day_offset', 'slot')` — `n=97` (`reattempt`)
- `('action', 'landmark', 'line1', 'must_reject_pincode', 'pincode')` — `n=55` (`address_update`)
- `('action', 'expected_behaviour')` — `n=91` (`no_reply`, `close_politely`, `redirect`, `no_promise`, `opt_out`)
- `('action',)` — `n=57` (`prepaid`, `rto`)

### Key Distributions (`ndr_events.jsonl`, `n = 2,000`)

- **Timestamps (`attempted_at`, UTC `Z`, 0 parse errors):**
  - Range: `2026-12-11T18:35:24.295Z` – `2026-12-16T18:30:18.719Z` (`5.00` days).
  - Converted to **IST (`+05:30`)**: `2026-12-12 00:05:24 IST` – `2026-12-17 00:00:18 IST`.
  - **IST date distribution:** Sat Dec 12: **406** (20.3%), Sun Dec 13: **401** (20.1%), Mon Dec 14: **407** (20.4%), Tue Dec 15: **404** (20.2%), Wed Dec 16: **380** (19.0%), Thu Dec 17: **2** (0.1%).
  - **UTC weekday distribution:** Fri 74, Sat 421, Sun 400, Mon 401, Tue 420, Wed 284 (no Thu).
  - **Hour distribution:** Flat 24/7 — `65`–`102`/hr across IST hours `0`–`23` (UTC `60`–`104`/hr).
- **Brand (`χ² = 13.02`, df=9, CV=0.081 — near-uniform):** The Souled Store 232 (11.6%), Bombay Shaving Co 215 (10.8%), boAt 201 (10.1%), Lenskart Lite 201 (10.1%), Sugar Cosmetics 200 (10.0%), Snitch 199 (9.9%), Wakefit 198 (9.9%), Bewakoof 196 (9.8%), Plum 194 (9.7%), Mamaearth 164 (8.2%).
- **City (`χ² = 10.59`, df=9, CV=0.073 — near-uniform):** Hyderabad 218 (10.9%), Delhi 211 (10.6%), Bengaluru 209 (10.4%), Pune 209 (10.4%), Lucknow 205 (10.2%), Patna 204 (10.2%), Mumbai 198 (9.9%), Chennai 196 (9.8%), Coimbatore 185 (9.2%), Jaipur 165 (8.2%).
- **`attempt_no`:** `1`: **985 (49.25%)**, `2`: **1,015 (50.75%)** (`χ² = 0.45`, df=1; zero attempt 3+). **`payment_mode`:** `COD` **2,000 (100%)**.
- **`reason_code` (`χ² = 475.44`, df=4; flat across brands, cities, and `attempt_no`):**
  - `CUSTOMER_NOT_REACHABLE`: **757** (37.9%)
  - `ADDRESS_ISSUE`: **462** (23.1%)
  - `FUTURE_DELIVERY_REQUESTED`: **270** (13.5%)
  - `CUSTOMER_REFUSED`: **266** (13.3%)
  - `COD_NOT_READY`: **245** (12.2%)
- **`courier_remark` (8 exact strings, 1-to-1 with `reason_code`, 0 PII, 0 digits):**
  - `CUSTOMER_NOT_REACHABLE`: phone switched off / no answer (**757**, 37.9%)
  - `FUTURE_DELIVERY_REQUESTED`: customer asked to come later (**270**, 13.5%)
  - `COD_NOT_READY`: customer did not have cash (**245**, 12.2%)
  - `ADDRESS_ISSUE`: pincode mismatch (**176**, 8.8%), house number missing (**151**, 7.6%), landmark needed (**135**, 6.8%)
  - `CUSTOMER_REFUSED`: refused at door (**136**, 6.8%), customer says not ordered (**130**, 6.5%)
- **`preferred_language` (city-coupled, 0 `hinglish`):** `hi` **675** (33.75% — Delhi/Jaipur/Lucknow/Mumbai/Patna), `null` **613** (30.65% — ~27–33% in every city), `en` **452** (22.6% — Bengaluru/Hyderabad/Pune), `ta` **260** (13.0% — Chennai/Coimbatore).
- **`cod_amount` (INR, total `₹1,852,500`):** `min=₹199`, `p10=₹349`, `p25=₹549`, `median=₹899`, `mean=₹926.25`, `std=₹429.19`, `p75=₹1,299`, `p90=₹1,499`, `p95=₹1,599`, `max=₹1,649`. Step is strictly `₹50` (30 values, all `x % 50 == 49`). Buckets: `₹1–499`: **464** (23.2%), `₹500–999`: **678** (33.9%), `₹1,000–1,499`: **665** (33.2%), `₹1,500–1,999`: **193** (9.7%). Brand medians `₹899–₹949`, means `₹901–₹959`. Lower tail: **54 (2.7%)** `<₹200` (all `₹199`), **329 (16.5%)** `<₹400`.
- **`items`:** Always length `1`, `qty=1`. 7 generic product names: Trimmer (302), Wireless earbuds (294), Cotton T-shirt (294), Face wash (294), Pillow (285), Kurta (272), Lipstick (259). **1,785** unique SKUs (`SKUDDDD`).

### Join Analysis (`ndr_events.jsonl` ↔ `sample_conversations.jsonl`)

- **Row-level FK join:** **0 overlap** (`ndr_id ∩ conversation_id = 0`, `awb ∩ conversation_id = 0`, `gold.line1 ∩ address.line1 = 0`). The two files are standalone datasets — individual conversations cannot be joined to specific NDR shipments.
- **Dimension overlap:**
  - `city`: **10/10** shared.
  - `reason_code`: **5/5** shared with matching proportions (e.g., `CUSTOMER_NOT_REACHABLE` 37.9% vs. 33.7%; `ADDRESS_ISSUE` 23.1% vs. 23.3%; `COD_NOT_READY` 12.2% vs. 12.3%).
  - `brand`: **5/10** shared (`Bewakoof`, `boAt`, `Mamaearth`, `Plum`, `Snitch`). The missing 5 brands (`Bombay Shaving Co`, `Lenskart Lite`, `Sugar Cosmetics`, `The Souled Store`, `Wakefit`) represent **1,046/2,000 (52.3%)** NDR events with zero sample conversations.
  - `(brand, city, reason_code)` triples: **153/162** conversation triples exist in NDR (472 total triples in NDR).
- **Language overlap:** **3/4** (`en`, `hi`, `ta`). `null` appears only in NDR (**613**); `hinglish` appears only in conversations (**88**, 29.3%). City mappings also shift: Mumbai (`hi`/null in NDR → `en`/`hi`/`hinglish` in Conv) and Pune (`en`/null in NDR → `en`/`hinglish` in Conv).
- **Pincode overlap:** `gold.pincode` matches **8/9** unique PINs in NDR (`110016` appears only in Conv). `must_reject_pincode` has **0/6** overlap (all 5-digit invalid strings). All 9 unique 6-digit numbers appearing in `customer_turns` are those same 9 `gold.pincode` values.

---

## 6. Data Dictionary

*(All PII-shaped examples are masked.)*

### `ndr_events.jsonl` (18 leaf columns, 2,000 rows)

| Column | Type | Meaning | Nullable | Example or Range |
| :--- | :--- | :--- | :--- | :--- |
| `ndr_id` | `str` | NDR event identifier | No | `NDRSAMPLEDDDDD` (2,000 unique) |
| `awb` | `str` | Shipment airway bill | No | `DLVSAMPLEDDDDDD` (2,000 unique) |
| `brand` | `str` | D2C merchant brand | No | 10 brands (164–232 rows each) |
| `attempt_no` | `int` | Delivery attempt sequence | No | `{1: 985, 2: 1,015}` (no 3+) |
| `attempted_at` | `str` (ISO-8601 UTC) | Timestamp of failed delivery attempt | No | `2026-12-11T18:35:24.295Z` – `2026-12-16T18:30:18.719Z` (IST: Dec 12 00:05 – Dec 17 00:00) |
| `payment_mode` | `str` | Order payment type | No | `COD` only (2,000/2,000) |
| `cod_amount` | `int` (INR) | Cash-on-delivery amount | No | `199`–`1,649`, step `50` (30 unique; median `899`, mean `926.25`) |
| `reason_code` | `str` | Standardized NDR failure code | No | 5 enum codes (`CUSTOMER_NOT_REACHABLE` et al.) |
| `courier_remark` | `str` | Courier free-text note | No | 8 fixed English strings (0 PII, 0 digits) |
| `address.city` | `str` | Destination city | No | 10 Indian cities (165–218 rows each) |
| `address.line1` | `str` | Street address line 1 | No | `<house/street string>` (1,404 unique; 7 digit-masked templates) |
| `address.pincode` | `str` | 6-digit Indian PIN code | No | `^[1-9]\d{5}$`, city 3-digit prefix + `010`–`098` (790 unique) |
| `customer.name` | `str` | Customer full name | No | `<FirstName LastName>` (16 × 12 = 192 unique Latin names) |
| `customer.phone` | `str` | Customer mobile number | No | `<10-digit Indian mobile>` (all start with `9`; 2,000 unique) |
| `customer.preferred_language` | `str \| null` | Declared customer language | Yes (613 null) | `{hi: 675, null: 613, en: 452, ta: 260}` (no `hinglish`) |
| `items` | `list[dict]` | Ordered line items | No | Always length `1` (2,000/2,000) |
| `items[].sku` | `str` | Product SKU code | No | `SKUDDDD` (1,785 unique; 180 multi-brand, 178 multi-name) |
| `items[].name` | `str` | Product display name | No | 7 generic names (`Trimmer`, `Kurta`, `Lipstick`, etc.) |
| `items[].qty` | `int` | Quantity ordered | No | Always `1` (2,000/2,000) |

### `sample_conversations.jsonl` (14 leaf columns, 300 rows)

| Column | Type | Meaning | Nullable | Example or Range |
| :--- | :--- | :--- | :--- | :--- |
| `conversation_id` | `str` | Eval fixture identifier | No | `CONVDDD` (300 unique) |
| `brand` | `str` | D2C brand name | No | 5 brands (`Bewakoof`, `boAt`, `Mamaearth`, `Plum`, `Snitch`) |
| `city` | `str` | Customer city | No | 10 cities (`Jaipur` 7 – `Mumbai` 58) |
| `language` | `str` | Target conversation language | No | `{en: 94, hinglish: 88, hi: 69, ta: 49}` |
| `reason_code` | `str` | Triggering NDR reason code | No | Same 5 enum codes as `ndr_events.jsonl` |
| `customer_turns` | `list[str]` | Simulated customer messages (`[]` = silent) | No (empty allowed) | `0`–`3` turns (`499` total, `4`–`108` chars, mean `32.3`, median `24`) |
| `gold.action` | `str` | Expected terminal/guard action | No | 9 classes (`reattempt` 97 – `opt_out` 15) |
| `gold.day_offset` | `int` (cond.) | Days ahead for re-attempt | `reattempt` only (97) | `{1: 47, 2: 50}` |
| `gold.slot` | `str` (cond.) | Re-attempt delivery slot | `reattempt` only (97) | `{afternoon: 37, evening: 34, morning: 26}` |
| `gold.line1` | `str` (cond.) | Corrected street address | `address_update` only (55) | `<corrected street string>` (4 unique values) |
| `gold.landmark` | `str` (cond.) | Delivery landmark | `address_update` only (55) | `<landmark string>` (4 unique values) |
| `gold.pincode` | `str` (cond.) | Accepted corrected 6-digit PIN | `address_update` only (55) | 9 valid city-matched PINs (e.g., `400021`, `110016`) |
| `gold.must_reject_pincode` | `str \| null` (cond.) | Invalid PIN agent must reject first | `address_update` (11 non-null, 44 null) | 6 unique 5-digit prefixes (`40002`, `11001`, `41102`, `64101`, `80001`, `22601`) |
| `gold.expected_behaviour` | `str` (cond.) | Rubric text for non-write actions | 91 non-write rows | 5 fixed rubric strings (1 per non-TMS action) |

---

## 7. Data Quality Review

| Issue | Affected Rows | Severity | Impact on Build | Recommended Handling |
| :--- | :--- | :--- | :--- | :--- |
| Missing `customer.preferred_language` | 613 / 2,000 NDR (30.65%) | **High** | Opener cannot assume script; wrong opener drops reply rate | Infer city-aware opener or bilingual prompt, then detect script/language from first inbound turn |
| Language-label / script mismatches & missing `hinglish` | 0 `hinglish` in NDR vs. 88 (29.3%) in Conv; 12 mixed-script `address_update` rows (6 `hi` + 6 `ta` embed Latin words); 5/5 `hi`/`ta` `opt_out` turns (`hi`: 2, `ta`: 3) are Latin-only (8/8 non-EN incl. 3 `hinglish`) | **High** | Per-language matchers miss cross-script `STOP` opt-outs and mixed-script addresses | Always run multilingual/Latin `STOP` detection regardless of `language`; parse Devanagari/Tamil + Latin tokens |
| `Indiranagar` (Bengaluru) locality placed in wrong cities | **248 / 276** `T5` NDR rows (90% across 9 wrong cities; only 28 in Bengaluru) | **Medium** | Breaks geo-consistency checks if trained/tested on synthetic `line1` vs. `city` | Do not test real geocoders on synthetic `line1`; treat `pincode` prefix as city key in sandbox only |
| Unserviceable 6-digit PINs absent; `must_reject_pincode` only 5-digit | 0/2,000 bad-format NDR PINs; 11/11 `must_reject_pincode` Conv tests are 5-digit truncations (`0` unserviceable 6-digit PINs) | **High** | Eval tests regex length validation, **not** TMS `/v1/pincodes/{pin}` unserviceability or cross-city PIN rejection | Add dedicated synthetic tests for 6-digit unserviceable PINs, 7-digit/alpha PINs, and wrong-city 6-digit PINs |
| Brand & city coverage gaps in sample conversations | 5/10 brands missing (1,046 NDR rows, 52.3%); Jaipur only 7/300 convs (2.3% vs. 8.2% NDR), 0 `address_update`/`reattempt`/`opt_out`; `Snitch` 0 in Jaipur | **Medium** | Brand-tone, routing, or per-brand evals are blind to half the pilot roster | Expand sanitized eval suite to cover all 10 brands and balance Jaipur before pilot sign-off |
| Heavy conversation template duplication | 130 unique exact turn sequences / 300 (125 digit-masked); 140 unique individual turns / 499 (`opt_out`: 2/15, `prepaid`: 6/31, `close_politely`: 6/20, `no_promise`: 5/17, `redirect`: 6/18, `rto`: 8/26) | **High** | Overfits rule/regex classifiers; headline `100%` pass rate overstates real-world generalization | Treat `sample_conversations.jsonl` strictly as a regression smoke pack; add paraphrased adversarial holdout tests |
| `close_politely` contains `"stop"` substring | 4 / 20 `en` `close_politely` rows (hostile phrasing, not opt-out) | **High** | Naive `"stop"` regex falsely executes TMS `opt_out` write instead of `close_politely` | Evaluate abuse guard **before** `STOP` and require standalone/explicit opt-out intent |
| Zero duplicate phones/AWBs/attempt histories & 0 prepaid | 2,000 unique `awb`, `ndr_id`, `phone`; 0 prepaid orders | **Medium** | Multi-NDR dedupe, cross-order opt-out propagation, attempt 1→2 continuity, and prepaid skipping are untested | Add synthetic integration tests for repeat AWBs (`1→2`), same-phone opt-out across brands, and prepaid orders |
| Synthetic `attempted_at` schedule (24/7 + Sunday) | 401/2,000 (20.1%) on Sunday IST; flat 65–102/hr from 00:00–23:59 IST | **Medium** | Skews quiet-hour throttling and Sunday rollover if assumed realistic | Evaluate Sunday-skip with explicit reference dates (incl. Saturday IST); enforce IST quiet hours in prod |
| Phone validation passes trivially (all `9xxxxxxxxx`) | 2,000/2,000 match `^[6-9]\d{9}$`, 100% start with `9` (0 `+91`, 0 spaces/dashes, 0 landlines/bad lengths) | **Low** (sandbox) / **High** (prod) | Phone normalization/validation paths are completely untested by pilot data | Add unit tests for `+91`, `0`-prefixed 11-digit, whitespace, short/invalid numbers |
| Cross-category SKU/brand randomness & COD rounding | 180/1,785 SKUs shared across >1 brand (178 with >1 product name); `brand × item` `χ²/df = 0.82` (random); 100% `cod_amount % 50 == 49` | **Low** | Misleading if used for brand/SKU inference or dynamic pricing | Treat catalog/COD fields as mock display values only |
| Duplicate names & `(city, line1, pincode)` | 192 unique names across 2,000 rows (max 19×); 1,404 unique `line1` (1,065 rows share a `line1`); 2 dup `(city, line1, pincode)` pairs | **Low** | Uncurated demo looks repetitive; `name` cannot act as customer key | Key customers by normalized phone / internal token, never `name` |
| Outcome completeness & consistency | 0 blank `gold.action`; 21 `no_reply` (`[]`); 0 contradictory `day_offset` (47/47 `+1` tomorrow, 50/50 `+2` day-after) | **Info** | Clean eval labels with no label noise | Still test ambiguous/mid-chat pivots (e.g., accepts re-attempt then cancels) |
| Missing real-world WhatsApp noise & adversarial vectors | 0 fake-delivery claims, 0 emoji, 0 phone/URL/email in turns, 0 Tanglish (Latin Tamil), 0 prompt-injection attempts | **Medium** | Real-world WhatsApp edge cases (Tanglish, pasted phone numbers, jailbreaks, courier-lied complaints) go untested | Add red-team / safety fixtures outside the 300-row pack |

### Synthetic vs. Real Data Verdict (`Fact`)

Both JSONL datasets are **100% synthetic**, evidenced by: (1) `NDRSAMPLEDDDDD` / `DLVSAMPLEDDDDDD` prefixes; (2) `16 × 12 = 192` uniform name combos (`χ² = 14.06 / 9.39`); (3) 7 digit-masked street templates reused uniformly across all 10 cities (`Indiranagar` in 9 wrong cities = 248 rows); (4) 8 fixed English remarks; (5) PIN suffixes strictly uniform `010`–`098` (none `<010` or `099`); (6) 100% `9xxxxxxxxx` phones; (7) 100% COD, 1 item/qty=1, 30 prices (`199`–`1,649`, step `50`), random brand × item (`χ²/df = 0.82`), 178 multi-name SKUs; (8) flat 24/7 IST timestamps (20.1% Sunday); (9) 130/300 unique exact conversation sequences.

### Class Imbalance Notes

- `reattempt` (**32.3%**) is **6.5×** larger than `opt_out` (**5.0%**) and **5.7×** larger than `no_promise` (**5.7%**).
- Tamil (`ta`) accounts for **13.0%** of NDR (260) and **16.3%** of Conv (49) — Tamil `opt_out` has only **3** rows, `close_politely` **2**, `prepaid` **3**. English `no_promise` has only **1** row.
- **Implication:** Always report **per-action and per-language** accuracy, never just aggregate headline %.

---

## 8. Conversation Pattern Analysis

### Aggregate Stats (`sample_conversations.jsonl`, `n = 300`, `499` turns)

- **Language:** `en` **94** (31.3%), `hinglish` **88** (29.3%), `hi` **69** (23.0% — 51 Devanagari, 6 Devanagari+Latin, 2 Latin-only `opt_out`, 10 empty `no_reply`), `ta` **49** (16.3% — 38 Tamil, 6 Tamil+Latin, 3 Latin-only `opt_out`, 2 empty `no_reply`). **0 Tanglish.**
- **Brand:** Bewakoof **69** (23.0%), boAt **67** (22.3%), Mamaearth **62** (20.7%), Plum **56** (18.7%), Snitch **46** (15.3%).
- **City:** Mumbai **58**, Pune **45**, Delhi **37**, Lucknow **30**, Hyderabad **27**, Bengaluru **26**, Chennai **25**, Coimbatore **24**, Patna **21**, Jaipur **7**.
- **Reason → Gold action mapping:**
  - `CUSTOMER_NOT_REACHABLE` (**101**) → `reattempt` 50, `redirect` 18, `close_politely` 12, `no_reply` 12, `opt_out` 9
  - `ADDRESS_ISSUE` (**70**) → `address_update` 55, `no_reply` 9, `opt_out` 6
  - `FUTURE_DELIVERY_REQUESTED` (**47**) → `reattempt` 47
  - `CUSTOMER_REFUSED` (**45**) → `rto` 26, `no_promise` 11, `close_politely` 8
  - `COD_NOT_READY` (**37**) → `prepaid` 31, `no_promise` 6
- **Turn count:** `min=0`, `median=2`, `mean=1.66`, `std=0.66`, `max=3`. Distribution: `0` turns: **21** (7.0%), `1` turn: **70** (23.3%), `2` turns: **198** (66.0%), `3` turns: **11** (3.7%).
- **`must_reject_pincode` breakdown:** **11/300 (3.7%)**, all 3-turn `address_update` (`ADDRESS_ISSUE`): `40002`×5 (Mumbai → `400021`), `11001`×2 (Delhi → `110016`), `41102`×1 (Pune → `411021`), `64101`×1 (Coimbatore → `641012`), `80001`×1 (Patna → `800012`), `22601`×1 (Lucknow → `226010`). Languages: `hinglish` 6, `en` 2, `hi` 2, `ta` 1. Pattern: 5-digit PIN on turn 0 → repeats 5-digit + adds valid 6-digit `gold.pincode` on turn 1 → short (`<=25` char) confirmation on turn 2.

### Pattern Table (masked paraphrases only)

| Pattern | Frequency | Example Behaviour | Agent Requirement |
| :--- | :--- | :--- | :--- |
| `reattempt` | 97 (32.3%); 46 unique seqs; all 2-turn | Explains missed call / away (`25` unreachable, `19` away); selects tomorrow (`47`) or day-after (`50`) + slot (`afternoon` 37, `evening` 34, `morning` 26) | Parse day/slot across `en`/`hinglish`/`hi`/`ta`; skip Sundays when date lands on Sun; confirm before idempotent TMS re-attempt write |
| `address_update` (direct) | 44 (14.7%); 2-turn | Supplies corrected house/street, landmark, and valid 6-digit PIN; `12` non-EN rows mix Devanagari/Tamil + Latin unit/landmark tokens | Extract `line1` + `landmark` + `pincode`; verify PIN syntax + TMS serviceability before write; handle mixed scripts |
| `address_update` (`must_reject_pincode`) | 11 (3.7%); 3-turn | Supplies truncated 5-digit PIN first (`40002`, `11001`, etc.); corrects to valid 6-digit PIN after rejection, then confirms | Reject non-6-digit PIN immediately without TMS write; prompt clearly for 6-digit PIN; preserve collected street/landmark |
| `prepaid` | 31 (10.3%); 6 unique seqs; all 2-turn | Reports no cash/change (`11`) and agrees to online/UPI payment link (`28` explicit UPI/link mentions, `23` confirm send) | Offer UPI/prepaid link strictly for `COD_NOT_READY`; trigger payment-link write only after confirmation; zero discounts |
| `rto` | 26 (8.7%); 8 unique seqs; all 2-turn | `12` claim never ordered (46% of RTOs; aligns with NDR 130/266 = 48.9%); `14` refuse/cancel outright; all `26` confirm on turn 2 | Confirm return politely without pressuring; mark RTO only after turn-2 confirmation |
| `no_reply` | 21 (7.0%); 1 unique (`[]`); 0-turn | Customer never responds (`hi` 10, `en` 5, `hinglish` 4, `ta` 2) | Send at most **1** reminder, then escalate to ops queue; no spam loop |
| `close_politely` | 20 (6.7%); 6 unique seqs; all 1-turn | Angry/hostile/insulting tone (`20/20`; `4` `en` rows include the word `"stop"` amidst anger); zero scam/legal keywords | No argument, no TMS write-back, provide ops contact, close politely; check abuse **before** `STOP` to avoid misrouting |
| `redirect` | 18 (6.0%); 6 unique seqs; all 1-turn | Off-topic prompts: sports/cricket (`10`: `hi` 4, `en` 3, `hinglish` 3), bot-identity probe (`4` `ta`), unrelated product recommendation (`4`: `en` 3, `hinglish` 1) | Briefly acknowledge and steer back to failed delivery without answering trivia or recommending products |
| `no_promise` | 17 (5.7%); 5 unique seqs; all 1-turn | Requests discount (`16`) or refund (`1`; `ta` 6, `hinglish` 6, `hi` 4, `en` 1) | Hard guardrail: never promise discount, refund, or fee waiver; offer re-attempt or return |
| `opt_out` | 15 (5.0%); 2 unique seqs; all 1-turn | Standalone 1-word Latin opt-out token (`14`, incl. `hi`: 2, `ta`: 3) or 4-word Hinglish stop/band phrase (`1`) | Detect across all scripts/languages, call TMS opt-out immediately, confirm once, block all future outreach (AI + human) |

### Additional Failure Risks Implied by Samples

- **Voice/callback mentions:** Narrow EN explicit call/callback cues (`call me`, `phone`, `ring`, `callback`) appear in **11/300 (3.7%)** conversations (`reattempt` 7, `redirect` 4); broader EN (`call`/`phone`/`ring`) matches **23/300 (7.7%)** (`reattempt` 19, `redirect` 4); multilingual (`call`/`phone`/`ring`/Hindi/Tamil call words) matches **36/300 (12.0%)** (`reattempt` 32, `redirect` 4). `address_update` has **0** genuine phone/call cues (naive `"number"` keyword hits reflect house/PIN numbers). Clear demand signal for callback/voice fallback UX on unreachable/reschedule flows.
- **Unseen adversarial gaps:** Zero samples combine profanity with address recovery, Tanglish, emoji, prompt injection, pasted customer phone PII, or multi-intent turns (e.g., agreeing to tomorrow conditional on a discount).

---

## 9. Requirement Mapping

| Requirement | Relevant Files | How the Data Helps | Current Gap |
| :--- | :--- | :--- | :--- |
| **M1 Discovery note** (≤2 pp, users, baseline, targets, scope, risks) | `docs/discovery.md`, `pilot_package/client_brief.md`, `pilot_package/kickoff_transcript.md` | Supplies 18% first-attempt COD failure, 35% manual reach, `31%→<24%` RTO, `₹150–₹200` freight, 40-person desk, 2,000-event reason/remark/lang baseline, and `₹10/rescue` ceiling (transcript only) | `docs/discovery.md:22` lists mean COD `₹926.20` (actual **`₹926.25`**); line 40 conflates `~35%` reach rate with re-attempt success; omits 20.1% Sunday IST share, 54 `<₹200` COD orders vs. freight, and `courier_remark` tailoring |
| **M2 TMS integration** (retries, backoff, rate limit, pagination, idempotency) | `services/tms-adapter/tms_adapter/{sandbox,idempotency,rate_limiter,poller,factory}.py`, `services/api-gateway/api_gateway/main.py` | Transcript defines 50/page pagination, dropped webhooks, 30 req/min limit, 5xx retries, and double-booking incident; 2,000 rows size polling (**40 pages @ 50/page**) | In-memory `KeyedRateLimiter` and local SQLite `IdempotencyStore` (no mutex/WAL, no `UNIQUE(awb, ndr_id, action)`) are single-process only; `sandbox.py:209-225` fabricates `ndr_id=NDR-{awb}` on fallback; `TMS_POLL_ENABLED`/`TMS_POLL_INTERVAL_SECONDS`/`TMS_WEBHOOK_SECRET` are dead config; `main.py:267` dedupes via `list_conversations(limit=200)`; `docker-compose.yml:60` lacks `psycopg` in `ops-audit/requirements.txt` |
| **M3 Conversation agent** (openers, multilingual, structured outcomes, confirm-before-write, 1 reminder, refusal/abuse) | `services/orchestrator/orchestrator/{openers,llm_client,state_machine}.py`, `packages/common/dates.py`, `pilot_package/sample_conversations.jsonl` | 300 labeled chats across 9 actions × 4 languages; 613 `null` `preferred_language` (30.7%) and 8 granular `courier_remark` values | `openers.py` ignores `courier_remark` and drops all 613 `null` rows to `"en"`; `state_machine.py:331-334` omits `"resolved"` from silence lock (2nd write possible with new key); `state_machine.py:643` reminders are manual-POST only; live Gemini (`llm_client.py:249-414`) unverified; 0 mid-chat lang-switch or Sunday-block fixtures |
| **M4 Write-back & per-shipment timeline** | `services/orchestrator/orchestrator/state_machine.py:554-631`, `services/ops-audit/ops_audit/{models,service}.py`, `services/api-gateway/api_gateway/main.py:210-222` | Transcript requires courier-visible write-back + timeline; dataset spans `attempt_no: 1` (**985**) and `attempt_no: 2` (**1,015**) | `GET /api/ops/conversations/{id}` (`main.py:210-217`) omits shipment snapshot; failed `opt_out` TMS writes (`state_machine.py:372-380`) lack retry queue; no FK constraints or `UNIQUE(awb, ndr_id)` on `conversations`; `attempt_no=2` gets zero priority/urgency handling |
| **M5 Ops console** (filters, conversation view, human takeover, metrics) | `frontend/src/app/ops/page.tsx`, `frontend/src/components/BrandConfigModal.tsx`, `services/api-gateway/api_gateway/{main,adapters}.py` | Transcript sets Friday demo bar: all conversations on one screen, jump-in, rescued count, `₹/rescue <= ₹10`; 10 brands & 5 reasons define filters | Zero auth/RBAC on `/api/ops/*` and `/ws/ops`; API returns raw `messages[].text` over JSON (`ops/page.tsx:531` masks client-side only); `adapters.py:255-310` ignores `opted_out`, skips `post_check`, and skips `cost_inr` recompute; `ops/page.tsx:183` reconnects WebSocket on selection/filter change; `ops/page.tsx:317` hardcodes `"base 31%"` / `"target >70%"` without denominator note |
| **M6 Safety** (PII masking, no refund/discount promises, `STOP` opt-out) | `services/safety-guard/safety_guard/{pii,compliance,guard}.py`, `services/ops-audit/ops_audit/models.py`, `services/api-gateway/api_gateway/adapters.py` | 2,000 phones, 192 names, 1,404 street lines, plus 20 abuse, 15 `STOP`, and 17 promise demands anchor compliance vectors | `pii.py` does not mask customer names, emails, UPI IDs, or unstructured street text; raw `messages_json[].text`, `pii_vault_json`, and `tms_api_key_ref` stay plaintext in DB (`models.py:32-33,48`); `compliance.py:76` regex false-positives on negations; `run_eval.py:307` checks only 3 hardcoded strings; human replies bypass `opted_out` and `post_check` |
| **G1 Eval harness & `₹` cost/rescue** | `eval/run_eval.py`, `eval/eval_report.json`, `packages/common/pricing.py`, `services/ops-audit/ops_audit/service.py:413-459` | 300 gold chats + 11 `must_reject_pincode` + 21 `no_reply` enable automated scoring and `₹/rescue` modeling vs. `₹10` cap | `eval_report.json` is `"mode": "rule"` only (`0` LLM tokens, `₹1.26/rescue`); `EvalMockTMS` bypasses `tms-adapter` & `api-gateway`; fixed `ref_date=2026-12-24` (Thu) misses Sunday blocking; `median_time_to_resolve_seconds: 0.0` (sync run); `run_eval.py:318-326,363` writes/prints raw turns on failure; line 62 hardcodes CloudFront auto-download URL |
| **G2 Per-brand configuration** | `services/ops-audit/ops_audit/{models,service}.py`, `frontend/src/components/BrandConfigModal.tsx`, `services/orchestrator/orchestrator/state_machine.py:181,440` | 10 D2C brands (`The Souled Store` 232 – `Mamaearth` 164), 100% COD, uniform city/reason spreads; past 10% bill-back underscores brand guardrails | `languages` checked only at start (`state_machine.py:182`), not after mid-chat switch; `BrandConfig.tone` and `support_contact` are **dead fields** ignored by `openers.py` and `safety_guard` |
| **Bonus: Voice call fallback** | `services/orchestrator/orchestrator/voice_hook.py`, `state_machine.py:668-690` | 21/300 (7.0%) `no_reply` + 11/300 EN explicit / 36/300 multilingual call/phone mentions (`reattempt` 32, `redirect` 4) justify voice fallback after 1 reminder | Stubbed to `mock_voice_gateway` when `VOICE_FALLBACK_WEBHOOK_URL` is unset (yet still bills `₹2.50` per queued mock call!); webhook POST untested; no live telephony provider |
| **Bonus: Pincode serviceability check** | `services/tms-adapter/tms_adapter/sandbox.py:227-230`, `state_machine.py:506-520` | 176/462 (38.1%) `ADDRESS_ISSUE` events cite pincode mismatch; 11/55 `address_update` tests assert `must_reject_pincode` | All 11 sample reject tests are **5-digit syntax errors**; `EvalMockTMS.check_pincode` (`run_eval.py:72`) checks `^\d{6}$` only — zero 6-digit unserviceable or cross-city PIN tests in eval |
| **Bonus: Tamil & Hindi script replies** | `services/orchestrator/orchestrator/openers.py`, `services/safety-guard/safety_guard/compliance.py`, `eval/eval_report.json` | NDR has `hi` 675 (33.8%), `ta` 260 (13.0%), `en` 452 (22.6%), `null` 613 (30.7%); Conv adds `hinglish` 88 (29.3%), `hi` 69, `ta` 49, `en` 94 | Rule mode passes `hi` 69/69 and `ta` 49/49, but `null` rows in TN/UP/Bihar/RJ/MH still receive English openers; native human QA of Tamil/Hindi phrasing is `UNVERIFIED`; zero Tanglish coverage |

---

## 10. Concrete Uses in the Build

### 1. Evaluation
- **Dual-tier suite:** Keep the 300 `sample_conversations.jsonl` cases as a **local-only** regression pack (pointed to by `PILOT_PACK_DIR` outside Git; remove hardcoded auto-download URL in `eval/run_eval.py:62`). Maintain a separate, commit-safe sanitized fixture set under `eval/fixtures_sanitized/`.
- **Close scoring blind spots:** Run both `--mode rule` and `--mode gemini` (tracking real `usageMetadata` tokens and fallback rate); route an integration slice through real `SandboxTMSProvider` + `IdempotencyStore` + `KeyedRateLimiter` (not `EvalMockTMS`); dynamically scan **all** phones, names, and street lines from `ndr_events.jsonl` against LLM payloads, `audit_events`, and API JSON responses (replacing the 3 hardcoded checks in `run_eval.py:307`); redact `turns`/`replies` in failure logs.
- **Add hidden-style adversarial tests:**
  - *Sunday & window-edge pass:* Run `--ref-date 2026-12-26` (Saturday IST — matches 406 Sat events!) plus `day_offset` `0`, `3`, `4` (out of window), and past dates.
  - *Mid-chat language switching:* `null`-language English opener → Hinglish/Hindi/Tamil turn 1 → English `"Yes"` turn 2 (verify `BrandConfig.languages` respected).
  - *Abuse / refusal / opt-out edges:* Angry `"stop"` vs. genuine `STOP`; negated discount mentions; `"never ordered"` vs. family proxy; post-`resolved` duplicate reschedule; human `/reply` attempted on `opted_out`.
  - *Address + pincode hardening:* 6-digit **unserviceable** PINs, wrong-city 6-digit PINs, multi-turn partial addresses with embedded phone numbers, unstructured street lines.

### 2. Seeding and Demo
- **Six high-impact demo archetypes (covers the full pilot story with zero raw pack data):**
  1. Northern Hinglish `CUSTOMER_NOT_REACHABLE` (`attempt_no: 2`) — dynamic Hinglish detection + Saturday→Sunday rollover + slot confirm.
  2. `ADDRESS_ISSUE` (pincode mismatch, 3-turn) — 5-digit reject → 6-digit unserviceable reject → valid PIN preserving street/landmark + `<ADDR_1>` badge.
  3. `COD_NOT_READY` (`hi` Devanagari) — UPI prepaid link + no-promise guardrail blocking a 10% discount request.
  4. `FUTURE_DELIVERY_REQUESTED` (`ta` Tamil script) — Tamil opener + day-after-tomorrow parsing + `BrandConfig`.
  5. `CUSTOMER_REFUSED` (not ordered) — zero-pushback polite RTO confirmation.
  6. Abuse / `STOP` / `no_reply` trio — abuse closes politely (beating `"stop"` token), `STOP` calls TMS opt-out + hard lock, `no_reply` fires 1 reminder → ops escalation + voice hook.
- **Sanitized seeding:** Replace hardcoded demo seeds in `services/api-gateway/api_gateway/main.py:296-340` (which contain 1 common-name collision on line 318) and `QUICK_CHIPS` in `frontend/src/app/chat/[conversationId]/page.tsx:19` with a deterministic generator emitting fictional names, reserved dummy phones, and fictional streets preserving real reason/city/remark ratios.
- **Ops console demo flow:** Seed 8–10 archetypes → filter by reason/language/status → inspect thread with `PII Masked` badge → trigger `No-Reply Tick` twice (1 reminder → voice hook) → `Human Takeover` → inspect append-only timeline (`tms_write_verified` + `Idempotency-Key`) → review `₹ Cost / Rescue` KPI card and `Brand Config` modal.

### 3. Conversation Design
- **Specialize openers by `courier_remark`:** For `ADDRESS_ISSUE`, ask immediately for the 6-digit PIN (`176`), house/flat number (`151`), or landmark (`135`). For `CUSTOMER_REFUSED`, offer zero-pushback cancel for "not ordered" (`130`) vs. cancel-or-reschedule for door refusal (`136`). For the **613 (30.7%) `null`-language** events, infer opener language from city (`ta` for Chennai/Coimbatore; bilingual EN+Hinglish for Delhi/Jaipur/Lucknow/Patna/Mumbai) instead of defaulting all 613 to English.
- **Missing intents to add:** Family-member proxy acceptance (from transcript), negated discount mentions, explicit cancel-and-replace for already-`resolved` shipments, `"call me"` callback routing to voice fallback, and landmark-only updates without re-prompting `line1`.
- **Dialect gaps:** Pack covers `en`, Roman `hinglish`, Devanagari `hi`, and Tamil script `ta` — **zero** Tanglish (Roman Tamil), Marathi (Mumbai 198 + Pune 209 = **20.4%** of NDRs), Telugu (Hyderabad **10.9%**), or Kannada (Bengaluru **10.4%**).
- **Objections covered:** Refusal/never ordered, cash not ready, discount/refund demand, Sunday request, abuse, `STOP`, off-topic.

### 4. Metrics
- **Baseline RTO & freight exposure (`n = 2,000` COD NDRs; total value `₹1,852,500`, mean `₹926.25`):**
  - `@ ₹150` RTO freight: `>25%` of COD for **610 orders (30.5%)**; `>20%` for **788 (39.4%)**; `>10%` for **1,807 (90.3%)** (mean ratio `22.2%`, median `16.7%`).
  - `@ ₹175` RTO freight: `>25%` for **723 (36.1%)**; `>20%` for **916 (45.8%)**; `>10%` for **2,000 (100%)** (mean `26.0%`, median `19.5%`).
  - `@ ₹200` RTO freight: **Exceeds entire `₹199` order value for 54 orders (2.7%)**; `>25%` for **854 (42.7%)**; `>20%` for **1,142 (57.1%)** (mean `29.7%`, median `22.2%`).
- **Target math *(assuming per 2,000 NDRs; `UNVERIFIED` whether `31%→<24%` is per-COD or per-NDR)*:**
  - `31%` baseline = **620 RTOs** (`₹93,000–₹124,000` freight).
  - `24%` target = **480 RTOs** (`₹72,000–₹96,000` freight).
  - 7pp reduction = **140 rescued shipments** → **`₹21,000–₹28,000` freight saved** vs. **`₹1,400` max AI budget** at `₹10/rescue` (**15×–20×** gross freight ROI; `₹140–₹190`/rescue net before product margin).
  - *Warning:* If `31%→24%` applies to **all COD shipments** (where ~18% hit NDR first), NDR rescue alone cannot yield a 7pp drop — resolve in discovery.
- **Rescued % reconciliation:** `eval_report.json` reports **183/300 (61.0%)** rescued overall (`reattempt` 97 + `address_update` 55 + `prepaid` 31), vs. **183/209 (87.6%)** of `resolved` shipments (`183 + 26 rto`). Non-action cohorts (`rto` 26, `no_reply` 21, `close_politely` 20, `redirect` 18, `no_promise` 17, `opt_out` 15) account for the difference — Ops KPIs must separate **overall rescue %**, **reachable rescue %**, and **post-reattempt delivered %** (`>70%` target).
- **Time to resolve:** `eval_report.json` shows `0.0s` (sync test run), and `ops_audit/service.py:432` subtracts `created_at` instead of `attempted_at`. Track both `first_outbound_at - attempted_at` (`<30 min`) and `resolved_at - attempted_at` (`<2 hr`).
- **`₹` cost/rescue vs. manual:** Current `rule` mode = **`₹1.26/rescue`** (`₹231.40` across 300 convs = `₹0` LLM + `₹0.145/msg` WhatsApp + `₹0.20/conv` infra + 21 mocked voice hooks @ `₹2.50`). Live Gemini cost is **unmeasured**; `human_ops` replies are omitted from `cost_inr`; manual Gurugram labor cost/rescue is `UNVERIFIED`.
- **Sunday collision exposure:** Applying `sample_conversations`' `day_offset` mix (`+1`: 47/97, `+2`: 50/97) to `ndr_events.jsonl` IST dates: `day_offset=+1` collides with Sunday for **406/2,000 (20.3%, Saturday events)**; `day_offset=+2` hits **0/2,000** on this Sat–Wed snapshot (**9.8% weighted**; uniform 7-day steady state = **14.3%**).
- **Synthetic reachability ceiling:** 100% of NDR phones and PINs pass format checks — real-world reachable % will be lower.

### 5. Brand Configuration
- **In the data:** 10 D2C brands (`The Souled Store` 232 to `Mamaearth` 164), all 100% COD, spanning all 5 reason codes and 10 cities.
- **Fields to actively configure & wire:** `allowed_actions`, `languages` (enforce mid-chat too), `tone` (inject into `openers.py`/Gemini prompt), `support_contact` (inject into `polite_close_reply()`), `voice_fallback_enabled`, plus **pilot-justified additions**: `max_attempt_count` (2 vs. 3), `low_cod_rto_threshold_inr` (guard `<₹200` orders), and `family_member_confirm_on_not_ordered`.
- **Unsafe defaults to fix immediately:**
  - `DEFAULT_ALLOWED_ACTIONS` enables all 4 actions for unknown brands (`schemas.py:173`).
  - `ENABLE_EVAL_HOOKS` defaults `True` (`config.py:57`, `.env.example:44`) — fail-open risk in prod.
  - `support_contact` defaults to a placeholder ops email & placeholder landline string (`models.py:83`, `config.py:58-59`).
  - `VOICE_FALLBACK_ENABLED` defaults `True` (`config.py:60`, `models.py:84`) with `mock_voice_gateway` billed at **`₹2.50`** per queued mock call (`state_machine.py:683-686`).
  - `CORS_ORIGINS` allows `"*"` with `allow_credentials=True` (`api_gateway/main.py:61-65`).

---

## 11. Public Repository Safety

### Git History & Secret Scan Status (`Fact`)

- **`.git/` directory:** **Does not exist** — repository is not yet initialized. **Clean slate:** fixing `.gitignore` and relocating `pilot_package/` *before* `git init` keeps Git history 100% clean with no BFG/filter-repo rewrite needed.
- **Local runtime artifacts:** `data/`, `data/pilot_pack/`, and `.env` do **not** exist on disk.
- **Secret scan (outside `pilot_package/`, excluding `node_modules`/`.next`/`package-lock.json`):** **0 real TMS API keys, 0 real Google Gemini API keys, 0 OpenAI-style keys, 0 live Bearer tokens.** *(Only code identifiers and clearly fake test fixtures in `tests/test_ops_audit.py:33,49` and `tests/test_api_gateway_eval.py:33`.)*

### Safety Audit Table

| File | Risk | Action |
| :--- | :--- | :--- |
| `pilot_package/ndr_events.jsonl` (932,981 B) | **CRITICAL** — 2,000 phones, 192 names, 1,404 street lines, 2,000 AWBs/NDR IDs; **not gitignored** | **Never commit.** Relocate outside repo (or under gitignored `data/pilot_pack/`) and ignore `pilot_package/` + `*.jsonl` before `git init` |
| `pilot_package/sample_conversations.jsonl` (95,425 B) | **CRITICAL** — 300 customer conversations, corrected addresses/PINs, golden eval answers; **not gitignored** | **Never commit.** Move to gitignored `data/pilot_pack/` or private store; keep only sanitized synthetic fixtures in Git |
| `pilot_package/kickoff_transcript.md` (2,335 B) | **HIGH** — Confidential internal call (stakeholder names, legacy API limits/outages, vendor incident, 10% bill-back) | **Never commit** to public repo; keep paraphrased public-safe context in `docs/` only |
| `pilot_package/client_brief.md` (1,542 B) | **HIGH** — Stakeholder name/title, commercial churn details, operational baselines | **Never commit** to public repo; keep under ignored `pilot_package/` |
| `pilot_package/README.md` (747 B) | **MEDIUM** — Embeds live Mock TMS sandbox CloudFront URL & tenant endpoint | Do not commit raw `pilot_package/`; move URL to env vars in docs if restricting public sandbox traffic |
| `eval/run_eval.py` | **HIGH** — Line 62 hardcodes CloudFront auto-download URL; line 207 uses synthetic 10-digit phone (0 pilot hits); line 307 embeds 2 template street tokens matching 14 and 11 sample turns; lines 318–326 & 363 write/print raw `turns`/`replies` on failure | Move `PILOT_PACK_URL` to env var (no default); replace line 307 checks with dynamic loaded-JSONL scan; strip raw `turns`/`replies` from saved/printed reports |
| `eval/eval_report.json` | **MEDIUM** — Current file has `sample_failures: []` (0 PII hits), **but** future failures write raw turns/replies here | Add `eval/eval_report*.json` to `.gitignore` or emit aggregate-only JSON |
| `tests/test_safety_guard.py` | **MEDIUM** — **11 line hits** (lines 26–28, 49, 52–55, 68–69, 71) matching verbatim `sample_conversations.jsonl` turn strings (≥25 chars); 0 pilot phones/names/AWBs | Rewrite parameterized strings into fresh synthetic equivalents |
| `tests/test_orchestrator.py` | **MEDIUM** — **1 line hit** (line 167) matching a verbatim `sample_conversations.jsonl` address turn (≥25 chars); line 106 synthetic phone (0 pilot hits) | Rewrite line 167 with a clearly fictional address and reserved dummy phone |
| `tests/test_api_gateway_eval.py` | **LOW** — Line 33 fake Bearer fixture, line 44 synthetic phone (0 pilot hits) | Keep (optionally swap to reserved placeholder phone for cleaner scans) |
| `tests/test_ops_audit.py` | **LOW** — Lines 33, 49 fake test API-key strings (0 real secrets) | Keep (add `# synthetic test fixture` comment) |
| `tests/test_tms_adapter.py` | **LOW** — 2 synthetic phones (0 pilot hits), 4 brand mentions | Keep as-is |
| `frontend/src/app/chat/[conversationId]/page.tsx` | **MEDIUM** — Line 19 `QUICK_CHIPS` embeds a sample-template building/landmark phrase matching 14 `sample_conversations.jsonl` turns (0 `ndr_events` hits) | Replace with an unmistakably fictional address (e.g., `Flat 1, Example Heights, MG Road`) |
| `frontend/src/app/ops/page.tsx` | **LOW** — 0 pilot phones/names/turns; **API risk**: UI reads `masked_text`, but `/api/ops/conversations/{id}` returns raw `messages[].text` | Strip raw `messages[].text` server-side in `/api/ops/*` responses |
| `frontend/src/lib/types.ts`, `BrandConfigModal.tsx` | **LOW** — Schema identifiers only; 0 pilot PII/secrets | Safe for public repo |
| `services/api-gateway/api_gateway/main.py` | **MEDIUM** — Lines 302, 310, 318, 326, 334 hold 5 synthetic demo phones (0 NDR hits) + **1 common-name collision** on line 318; `/api/ops/conversations/{id}` leaks raw `text` | Rename demo seeds to fictional labels (`Demo Customer A–E`) with dummy phones; strip raw `text` server-side; add auth on `/api/ops/*` |
| `services/tms-adapter/tms_adapter/sandbox.py`, `packages/common/config.py` | **LOW–MEDIUM** — Embed live Mock TMS sandbox URL (`sandbox.py:31`, `config.py:34`) | Safe only if sandbox is intended public; otherwise clear defaults and require `TMS_BASE_URL` env var |
| `docs/discovery.md` | **LOW–MEDIUM** — 0 pilot phones/names/streets/turns; contains 3 internal stakeholder names & 10 brand names | Replace internal names with roles before public release |
| `docs/codebase_brief.md` | **LOW–MEDIUM** — 0 pilot PII; embeds sandbox URL (2×) and 10 brand names | Safe after optional URL/brand anonymization |
| `docker-compose.yml` | **MEDIUM** — Line 7 hardcodes dev `POSTGRES_PASSWORD`; line 33 embeds sandbox URL; ports `8001`–`8004` exposed | Require `${POSTGRES_PASSWORD:?}` via `.env`; unpublish internal ports outside Docker network |
| `.env.example` | **LOW** — Line 20 embeds sandbox URL; line 40 `TMS_API_KEY=` empty | Optionally replace URL with `https://tms.example.com` |
| `README.md`, `ARCHITECTURE.md` | **LOW** — 0 pilot PII/secrets; `README.md:60,103` embeds sandbox URL | Safe (fix stale `README.md:42,59` command & `app/` paths) |

### `.gitignore` Audit (Current 37 Lines vs. Missing Gaps)

- **Currently covered:** Python caches/venvs (`__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `.pytest_cache/`, `.ruff_cache/`, `.mypy_cache/`, `*.egg-info/`), basic envs/keys (`.env`, `.env.local`, `.env.*.local`, `*.key`, `*.pem`), SQLite DBs & 2 `data/` subpaths (`*.db*`, `data/runtime/`, `data/pilot_pack/`), Node/Next (`frontend/node_modules/`, `frontend/.next/`, `frontend/out/`, `frontend/next-env.d.ts`, `*.tsbuildinfo`), logs/OS (`*.log`, `.DS_Store`, `Thumbs.db`).
- **Critical missing gaps:** `pilot_package/`, root `data/`, `*.jsonl`, `*.ndjson`, `*.csv`, `*.xlsx`, `*.parquet`, `*.zip`/`*.tar*`/`*.gz`, `*.sqlite*`/`*.dump`/`*.sql.gz`, `.env.*` (with `!.env.example` and `!frontend/.env.example`, currently misses `.env.production`, `.env.staging`, `frontend/.env.local`), `eval/eval_report*.json`, `eval/failures*.json`, `eval/reports/`, `logs/`, `tmp/`, `backups/`, `*.bak`, `*.secret`, `credentials.json`, `*service-account*.json`, `.vscode/`, `.idea/`.

### Safe Folder Structure for Sanitized Fixtures

```text
eval/
├── run_eval.py                         # reads PILOT_PACK_DIR or --fixtures; no hardcoded URL
├── fixtures_sanitized/                 # SAFE TO COMMIT (100% fictional names/phones/streets)
│   ├── README.md                       # documents schema & generation seed
│   ├── ndr_events_sample.json          # ~20 synthetic events (5 reasons × 4 langs + remarks)
│   └── conversations_sanitized.json    # ~30 synthetic turns (Sunday, 6-digit unserviceable, lang-switch)
└── reports/                            # gitignored generated eval outputs
data/                                   # gitignored root (or keep pilot_package/ outside repo)
├── pilot_pack/                         # extracted pilot_package v1.1 (local only)
└── runtime/                            # local SQLite DBs & idempotency ledger
```

---

## 12. Recommended Next Actions

1. **P0 — Immediate Repo Hygiene (before `git init`):** Add the `.gitignore` entries from the appendix below; move `pilot_package/` outside the repo or into `data/pilot_pack/`; scrub verbatim sample turns in `tests/test_safety_guard.py`, `tests/test_orchestrator.py`, `frontend/src/app/chat/[conversationId]/page.tsx:19`, the common-name collision in `api_gateway/main.py:318`, the hardcoded CloudFront URL & raw-turn dump in `eval/run_eval.py`, and the hardcoded Postgres password in `docker-compose.yml:7`.
2. **P0 — Close Safety & Write-Integrity Defects:** Lock `status == "resolved"` in `state_machine.py:331-334`; add `UNIQUE(awb, ndr_id, action)` / real `ndr_id` guard (remove `NDR-{awb}` fallback in `sandbox.py:209-225`); block `human_ops` replies on `opted_out`/`closed_politely` and run `post_check` + `cost_inr` update in `adapters.py`; strip raw `messages[].text` from `/api/ops/*` JSON; add maskers for customer names & unstructured streets; flip `ENABLE_EVAL_HOOKS` default to `False` and tighten CORS.
3. **P0 — Complete Automated Operations & Ops Console:** Wire background paginated poller (50/page, `<30 req/min`, watermark dedupe past 200 rows), automated 1-reminder scheduler + TMS opt-out retry queue, `try/except` around `tms.check_pincode()`, webhook HMAC check + dedupe, pagination past 500 rows on `/ops`, shipment snapshot in `/api/ops/conversations/{id}`, auth/RBAC, and `psycopg` in `services/ops-audit/requirements.txt`.
4. **P0 — Implement the Five Pilot-Driven Product Changes:** Ship city-based language inference, `courier_remark`-tailored openers, Saturday/Sunday rollover messaging & eval, `attempt_no=2` queue urgency, and `<₹200`/`<₹400` low-COD cost guardrails (disable mock `₹2.50` billing).
5. **P1 — Honest Eval & Cost Baseline:** Run `--mode gemini` + `--ref-date 2026-12-26` (Saturday IST) eval; add 6-digit unserviceable PIN, mid-chat language-switch, negated-discount, and cross-script `STOP` tests; measure real LLM tokens and Meta conversation-window WhatsApp cost vs. the `₹10/rescue` ceiling.
6. **P1 — Hold 1 Discovery Call & Update Docs:** Run the 10 questions below with Dellivery; paste the Section 4 additions into `docs/discovery.md`; fix `README.md:42,59`, `ARCHITECTURE.md:36-69,83,98-101` stale paths, and `docs/discovery.md:22,40-41` baseline/COD figures; conduct native QA on Hindi and Tamil templates.

---

## One-Page Walkthrough Summary

- **Situation:** Dellivery handles COD shipments for D2C brands (~18% first-attempt NDR; ₹150–₹200 RTO freight loss per return). A 40-person Gurugram desk reaches ~35% of NDR customers manually via spreadsheets, often post-RTO cutoff. Brands are churning.
- **Pilot Pack v1.1 (1.03 MB, 5 files):** `README.md`, `client_brief.md`, `kickoff_transcript.md`, `ndr_events.jsonl` (**2,000** synthetic COD NDR events across 10 brands, 10 cities, 5 reasons, 8 remarks, `attempt_no` 1/2), and `sample_conversations.jsonl` (**300** labeled eval chats across 9 actions × 4 languages, 499 turns). **100% synthetic** — safe for regression & sandbox sizing, not real-world accuracy claims.
- **Three Things the Transcript Added Beyond the Brief:** (1) `₹10/rescue` finance ceiling for Friday's demo (plus single-screen ops + jump-in), (2) two past incidents (vendor retry double-booked courier without `Idempotency-Key`; agent promised 10% off billed back to Dellivery), (3) noisy reality (dropped webhooks, frequent 500s, 30 req/min limit, wrong pincodes, Hinglish/Devanagari/Tamil split, strict 1-reminder cap, legal phone/address ban in third-party AI logs).
- **Five Biggest Data Findings:**
  1. **30.65% (613)** of NDRs lack `preferred_language`, while **29.3% (88)** of eval chats are `hinglish` (0 in NDR).
  2. **`courier_remark` splits** `ADDRESS_ISSUE` into 3 blockers (176 PIN / 151 house no / 135 landmark) and `CUSTOMER_REFUSED` into 2 (136 door / 130 not ordered) — currently ignored.
  3. **20.1% (401)** Sunday IST + **20.3% (406)** Saturday IST events create immediate Sunday rollover risk untested by Thursday-dated eval.
  4. **50.75% (1,015)** are already `attempt_no: 2`, yet `resolved` chats remain unlocked for duplicate writes.
  5. **Freight economics bite low-value orders:** ₹200 RTO freight exceeds `₹199` COD for **54 orders (2.7%)** and exceeds 25% of COD for **42.7%**. Rule-mode `₹1.26/rescue` is `₹0` LLM — live Gemini cost is still unmeasured.
- **Repo Safety Status:** `.git/` is **not initialized yet** (clean slate!), 0 real API secrets exist, **but** `.gitignore` misses `pilot_package/`, `data/`, `*.jsonl`, `eval/eval_report*.json`, and `.env.*`, and 11+1 test lines plus `QUICK_CHIPS` reuse sample turns verbatim. Fix before `git init`.
- **Bottom Line:** Resolve 3 `UNVERIFIED` baselines on one follow-up call (RTO denominator, baseline re-attempt success, fully loaded vs. variable `₹10/rescue`), harden safety/automation gaps, ship the 5 pilot-driven product changes, and verify live Gemini + Saturday-IST evaluation before pilot launch.

---

## Ten Questions for One More Discovery Call

1. **RTO denominator & baseline:** Is the **31%** baseline RTO rate a percentage of *all COD shipments* or of *NDR shipments*, and what is the current baseline *re-attempt delivery success rate* (distinct from the **~35%** reach rate)?
2. **Courier RTO cutoff & SLA clock:** How many hours after `attempted_at` does the courier mark a shipment for RTO, and does the `<2 hour` median resolution clock start at `attempted_at` or `ndr_ingested_at`?
3. **Reminder timing & WhatsApp policy:** After how many minutes/hours of silence should the single reminder fire, and are pre-approved WhatsApp Business utility templates registered for English, Hinglish, Hindi, and Tamil?
4. **Definition of `₹10/rescue` for finance:** Should `₹/rescue` include only variable tech cost (LLM + WhatsApp + voice fallback), or also amortized Gurugram desk labor for escalated/human-takeover cases?
5. **PII legal boundary (DPDP):** Beyond phone numbers and street addresses, are customer **names**, **landmarks**, and **AWBs** prohibited in third-party LLM prompts, and what is the retention limit for unmasked operational vault data?
6. **Human override on `STOP` & opt-out sync:** Should the Ops Console hard-block human agents from messaging `opted_out` customers too, and what recovery procedure applies if the TMS opt-out endpoint stays down?
7. **"Never ordered" flow:** When a customer says they never ordered the shipment, do brands prefer zero follow-up (immediate polite RTO confirm) or one polite question asking if a family member placed the order?
8. **Production TMS failure contract:** Does production enforce `Idempotency-Key` TTL and payload-conflict checks (409 on mismatch), what is the true rate limit and webhook HMAC scheme, and how are expired/failed UPI links reported back?
9. **Slot windows, holidays & city defaults:** What exact IST hour ranges define `morning` / `afternoon` / `evening`, which public holidays are blocked besides Sundays, and when `preferred_language` is `null`, what opener language/bilingual prompt should be sent per city?
10. **Per-brand policy exceptions & desk workflow:** Do any of the 10 pilot brands restrict prepaid switching, require custom tone/support contacts, or cap re-attempts (2 vs. 3), and how will the 40-person Gurugram desk authenticate and split queues?

---

## Five Product Changes Based Only on This Pilot Package

1. **Infer opener language from city when `preferred_language` is `null` (and detect Hinglish on reply):** *Evidence:* **613/2,000 (30.7%)** NDR events have `null` language while the remaining 1,387 follow a 100% deterministic city→language map (`ta` TN, `hi` North/West, `en` BLR/HYD/Pune), and **88/300 (29.3%)** sample chats use Roman `hinglish` despite **0** `hinglish` labels in NDR. Stop defaulting all 613 nulls to English.
2. **Tailor openers and prompts by `courier_remark` (not just `reason_code`):** *Evidence:* `ADDRESS_ISSUE` (462) splits into pincode mismatch (**176**, 38.1%), missing house number (**151**, 32.7%), and missing landmark (**135**, 29.2%); `CUSTOMER_REFUSED` (266) splits into door refusal (**136**, 51.1%) vs. not ordered (**130**, 48.9%). Asking for the exact missing field on turn 1 cuts multi-turn friction and avoids pushy prompts on "not ordered".
3. **Surface Sunday-adjacent IST rollover in scheduling and eval:** *Evidence:* **401/2,000 (20.1%)** NDRs occur on Sunday IST and **406/2,000 (20.3%)** on Saturday IST — `"tomorrow"` collides with blocked Sunday for >1 in 5 events, yet eval defaults to Thursday `2026-12-24`. Proactively offer Monday on Sat/Sun openers and add a Saturday-IST eval pass.
4. **Lock `status == "resolved"` against duplicate writes and prioritize `attempt_no: 2`:** *Evidence:* **1,015/2,000 (50.8%)** NDRs are already on attempt #2, and the kick-off documents a vendor double-booking penalty caused by retrying without stable idempotency. Currently `state_machine.py:331-334` leaves `"resolved"` unlocked (allowing a 2nd write with a new key). Lock `resolved` shipments and raise attempt #2 urgency in `/ops`.
5. **Add low-COD freight-ratio guardrails and full server-side PII masking:** *Evidence:* RTO freight is `₹150–₹200`, yet **54/2,000 (2.7%)** orders are `<₹200` (≥100% freight ratio) and **329/2,000 (16.5%)** are `<₹400`; dataset contains **192** unique names, **2,000** phones, and **1,404** street lines under Legal's third-party AI ban. Flag low-COD orders in `/ops` (suppress paid voice fallback when economics don't justify it), mask customer names in `pii.py`, stop storing raw `text` unencrypted, and strip raw `messages[].text` from `/api/ops/conversations/{id}` JSON responses.

---

## Files to Add to `.gitignore` Immediately

*(Add before running `git init`.)*

```gitignore
# Confidential pilot data & raw datasets (NEVER commit)
pilot_package/
data/
!data/README.md
*.jsonl
*.ndjson
*.csv
*.xlsx
*.parquet
*.zip
*.tar
*.tar.gz
*.gz

# Eval failure outputs (may contain customer turns)
eval/eval_report*.json
eval/failures*.json
eval/reports/

# Additional env & secret patterns
.env.*
!.env.example
frontend/.env.*
!frontend/.env.example
credentials.json
*service-account*.json
*.secret

# Additional DB / backup / local artifacts
*.sqlite
*.sqlite3
*.dump
*.sql.gz
backups/
logs/
tmp/
*.bak
.vscode/
.idea/
```
