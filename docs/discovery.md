# Dellivery NDR Rescue — Discovery Brief

**Prepared for:** Head of Last-Mile Operations, TMS Engineering Lead, NDR Desk Lead  
**Source Inputs:** Pilot Pack v1.1 (client brief, kick-off call transcript, 2,000 synthetic NDR events, 300 labeled conversations), Mock TMS Sandbox live inspection.

---

## 1. Users & Stakeholders

| Stakeholder | Core Job-to-be-Done | Key Pain Today |
| :--- | :--- | :--- |
| **COD Customers** (10 pilot cities) | Reschedule delivery, fix missing house/landmark/pincode, switch COD to UPI, or cancel unwanted orders quickly in their preferred language. | Missed phone calls; automated outreach fails to understand Hinglish, Hindi (Devanagari), or Tamil (Tamil script). |
| **NDR Desk Agents** (40-person Gurugram team) | Rescue recoverable shipments fast and resolve angry, abusive, or unresponsive escalations. | Spreadsheet dialing reaches only ~35% of NDRs, often after couriers have already marked shipments for RTO. |
| **Head of Last-Mile Operations** | Cut brand churn driven by RTO freight loss while keeping unit rescue cost below finance's ceiling (`₹10/rescue`, surfaced during the kick-off call). | No real-time visibility into rescue rate, resolution latency, or ₹ cost per rescued shipment. |
| **TMS Engineering Lead** | Keep carrier runs accurate without overloading the legacy 30 req/min TMS API. | Dropped webhooks, frequent 5xx timeouts, and vendors causing duplicate re-attempts by omitting `Idempotency-Key`. |
| **Legal & Brand Partners** (10 pilot brands) | Enforce strict PII protection, instant `STOP` opt-out compliance, and zero unauthorized discounts/refunds. | Past incidents of desk agents offering 10% off to save an RTO (billed back to Dellivery) and PII exposure risks. |

## 2. Current Process & Pilot Pack Baseline

Today, ~**18% of COD shipments** fail their first delivery attempt (NDR). The Gurugram desk manually dials customers from spreadsheets, reaching **~35%** — frequently too late to intercept the courier before RTO. Every RTO costs brands **₹150–₹200** in two-way freight, driving a **31% baseline RTO rate** (exact denominator — overall COD vs. NDR cohort — `UNVERIFIED`).

Analysis of the **2,000 seeded NDR events** (100% synthetic COD, order value ₹199–₹1,649, mean **₹926.25**, median ₹899; 49.25% attempt 1, 50.75% attempt 2; **54 orders < ₹200** where two-way RTO freight exceeds item value; **401/2,000 = 20.1%** occur on **Sunday IST**):

| Reason Code | Count | Share | Dominant Courier Remarks | Rescue Action |
| :--- | ---: | ---: | :--- | :--- |
| `CUSTOMER_NOT_REACHABLE` | 757 | 37.9% | Phone switched off, no answer at door | Re-attempt slot (today–+3d, no Sundays) |
| `ADDRESS_ISSUE` | 462 | 23.1% | Pincode mismatch (176), missing house no (151), landmark needed (135) | Collect line1 + landmark + verified 6-digit pincode |
| `FUTURE_DELIVERY_REQUESTED` | 270 | 13.5% | Customer asked to come later | Re-attempt slot within allowed IST window |
| `CUSTOMER_REFUSED` | 266 | 13.3% | Refused at door (136), not ordered (130) | Do not fight; confirm & mark RTO |
| `COD_NOT_READY` | 245 | 12.3% | Customer did not have cash | Switch COD → Prepaid (TMS sends UPI link) |

**Language distribution:** `hi` (33.8%), unknown/`null` (30.7%), `en` (22.6%), `ta` (13.0%) across 10 cities (Hyderabad, Delhi, Bengaluru, Pune, Lucknow, Patna, Mumbai, Chennai, Coimbatore, Jaipur) and 10 brands (The Souled Store, Bombay Shaving Co, boAt, Lenskart Lite, Sugar Cosmetics, Snitch, Wakefit, Bewakoof, Plum, Mamaearth). Because **30.7% have no preferred language**, the agent must detect and mirror English, Hinglish (Roman), Hindi (Devanagari), or Tamil dynamically on every turn.

## 3. Pilot Targets (4-Week Window)

| Metric | Baseline | 4-Week Pilot Target | How Measured |
| :--- | :--- | :--- | :--- |
| **First Outreach Latency** | Manual (hours/missed) | **< 30 min** of failed attempt | `message_sent - attempted_at` |
| **RTO Rate (pilot brands)** | 31% | **< 24%** (≥ 7 pp reduction) | Closed RTOs / total pilot NDRs |
| **Re-attempt Success** | `UNVERIFIED` (~35% **reached**, not success rate) | **> 70%** | Delivered re-attempts ÷ scheduled re-attempts |
| **Median Time to Resolve** | Spreadsheet queue | **< 2 hours** | Median `resolved_at - created_at` (also track from `attempted_at` in prod) |
| **Cost per Rescued Shipment** | Manual desk labor (`UNVERIFIED`) | **< ₹10 / rescue** *(from kick-off call)* | Actual LLM tokens + WhatsApp msgs + infra + dispatched voice calls ÷ rescued |

## 4. Scope vs. Non-Scope

**In Scope (Pilot v1):**
- Automated NDR ingestion via paginated polling (50/page, resilient to dropped webhooks) under a hard 26 req/min rate cap, with optional webhook trigger.
- Multilingual WhatsApp-style rescue chat (English, Hinglish, Hindi Devanagari, Tamil script) with tailored openers per `reason_code`.
- Deterministic zero-LLM compliance guard: PII masking (`<PHONE_1>`, `<ADDR_1>`), instant `STOP` opt-out + TMS call, abuse polite close, and post-LLM no-promise filter (blocks discounts, refunds, cashback, free delivery).
- Explicit customer confirmation before every TMS write-back; idempotent writes (`Idempotency-Key` + local ledger + read-after-write `GET` verification).
- Live TMS pincode serviceability validation before address updates; IST delivery window enforcement (today to +3 days, no Sundays; morning/afternoon/evening).
- Exactly 1 reminder on `no_reply`, followed by ops escalation + outbound voice-call fallback hook.
- Remote Next.js Ops Console (filters, KPIs including ₹/rescue, full timeline, one-click Human Takeover, per-brand config) and WhatsApp simulator.

**Out of Scope (Non-Goals):**
- Offering brand discounts, coupons, refunds, cashback, or waived delivery fees.
- Persuading customers who refuse or say "never ordered" (confirm & mark RTO immediately).
- Live payment gateway checkout or real telephony carrier billing (TMS generates the payment link; voice fallback exposes a clean webhook trigger ready for Exotel/Knowlarity).
- Multi-hop carrier routing changes or dates beyond +3 days / Sundays.

## 5. Key Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **Double-booking courier re-attempts on retry** (verified live: different `Idempotency-Key` appends a 2nd `REATTEMPT_SCHEDULED`) | Courier penalty, bad CX | Deterministic `Idempotency-Key` (`awb:ndr_id:action:payload_hash`), local write-attempt ledger, and mandatory `GET /v1/shipments/{awb}` read-after-write check on timeouts/5xx. |
| **TMS 429 / 5xx flakiness** (verified live: `GET /v1/ndr?awb=` returns transient 500s) | Dropped updates or stuck chats | Async rate limiter capped at 26 req/min (under 30/min limit), exponential backoff with jitter respecting `Retry-After`, and shipment `GET` fallback when list filter fails. |
| **Customer PII leaked to third-party LLM logs** | Legal/compliance breach | Deterministic regex masking replaces phone numbers and street addresses with `<PHONE_1>` / `<ADDR_1>` pre-LLM and in logs; vault re-hydrates strictly for TMS write-back. |
| **Unauthorized promise of discount/refund** | Brand bill-back penalty | Dual defense: pre-LLM policy trigger plus zero-LLM post-LLM regex filter blocking discount/refund/cashback/free-delivery commitments across all 4 languages. |
| **Message fatigue / `STOP` non-compliance** | Legal risk, spam blocks | Hard `opted_out` lock after single confirmation, cancels pending reminders, blocks all future sends; non-responders get max 1 reminder before ops escalation. |
| **Invalid or unserviceable pincode** (11/55 address sample cases include bad 5-digit pins) | Failed 2nd delivery attempt | Strict `^\d{6}$` check plus `GET /v1/pincodes/{pincode}` (`valid && serviceable`) prior to confirmation and TMS write-back; preserves collected `line1`/`landmark` across turns. |
