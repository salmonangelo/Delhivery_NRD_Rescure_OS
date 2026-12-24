from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Protocol

from packages.common.dates import (
    VALID_SLOTS,
    format_date_human,
    ist_today,
    slot_label,
    valid_reattempt_dates,
    validate_reattempt_date,
)
from packages.common.pricing import calculate_conversation_cost_inr
from packages.common.schemas import (
    BrandConfigModel,
    GuardPostRequest,
    GuardPostResponse,
    GuardPreRequest,
    GuardPreResponse,
    NDREvent,
    PincodeCheckResult,
    TMSWriteResult,
)
from orchestrator.llm_client import HybridTurnParser
from orchestrator.openers import (
    ask_retry_after_no_msg,
    build_opener,
    clarify_msg,
    confirm_address_msg,
    confirm_prepaid_msg,
    confirm_reattempt_msg,
    confirm_rto_msg,
    done_msg,
    infer_opener_language,
    invalid_pincode_msg,
    missing_address_fields_msg,
    pincode_check_unavailable_msg,
    redirect_msg,
    reminder_msg,
    sunday_blocked_msg,
    window_blocked_msg,
)
from orchestrator.voice_hook import VoiceFallbackHook


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _rehydrate(text: str | None, vault: dict[str, str]) -> str | None:
    if not text:
        return text
    out = text
    for tok, val in vault.items():
        if tok in out:
            out = out.replace(tok, val)
    return out


class GuardClientProtocol(Protocol):
    async def pre_check(self, req: GuardPreRequest) -> GuardPreResponse: ...
    async def post_check(self, req: GuardPostRequest) -> GuardPostResponse: ...


class TMSClientProtocol(Protocol):
    async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult: ...
    async def schedule_reattempt(self, awb: str, ndr_id: str, date_str: str, slot: str, note: str = "", api_key: str | None = None) -> TMSWriteResult: ...
    async def update_address(self, awb: str, ndr_id: str, line1: str, landmark: str, city: str, pincode: str, api_key: str | None = None) -> TMSWriteResult: ...
    async def switch_to_prepaid(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult: ...
    async def confirm_rto(self, awb: str, ndr_id: str, reason: str, api_key: str | None = None) -> TMSWriteResult: ...
    async def opt_out(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult: ...


class AuditClientProtocol(Protocol):
    async def append_event(self, *, awb: str, event_type: str, conversation_id: str | None = None, payload: dict[str, Any] | None = None) -> Any: ...
    async def upsert_conversation(self, state: dict[str, Any]) -> dict[str, Any]: ...
    async def get_conversation(self, conversation_id: str, *, include_secrets: bool = False) -> dict[str, Any] | None: ...
    async def get_brand_config(self, brand: str) -> BrandConfigModel: ...


class ConversationOrchestrator:
    """Per-conversation state machine uniting safety-guard, multilingual NLU, TMS write-backs, and audit timeline."""

    def __init__(
        self,
        *,
        guard: GuardClientProtocol,
        tms: TMSClientProtocol,
        audit: AuditClientProtocol,
        parser: HybridTurnParser | None = None,
        voice_hook: VoiceFallbackHook | None = None,
    ) -> None:
        self.guard = guard
        self.tms = tms
        self.audit = audit
        self.parser = parser or HybridTurnParser()
        self.voice_hook = voice_hook or VoiceFallbackHook()

    def _recompute_cost(self, state: dict[str, Any]) -> None:
        snap = calculate_conversation_cost_inr(
            llm_input_tokens=state.get("llm_input_tokens", 0),
            llm_output_tokens=state.get("llm_output_tokens", 0),
            outbound_messages=state.get("outbound_messages", 0),
            voice_fallback_calls=state.get("voice_fallback_calls", 0),
        )
        state["cost_inr"] = snap.total_cost_inr

    async def _emit_agent_message(
        self,
        state: dict[str, Any],
        raw_text: str,
        *,
        event_type: str = "message_sent",
    ) -> str:
        lang = state.get("language", "en")
        post = await self.guard.post_check(GuardPostRequest(reply_text=raw_text, language=lang))
        final_text = post.sanitized_text
        if not post.allowed:
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=state["conversation_id"],
                event_type="safety_blocked",
                payload={"stage": "post_llm", "violation": post.violation},
            )
            if state.get("outcome_action") is None:
                state["outcome_action"] = "no_promise"

        # Mask any PII (including vault entries & draft addresses) before writing to ops audit logs
        known_pii: dict[str, str] = {}
        for tok, val in (state.get("pii_vault") or {}).items():
            if val:
                known_pii[tok] = val
        draft_line1 = (state.get("address_draft") or {}).get("line1")
        if draft_line1:
            known_pii["addr_draft"] = draft_line1
        pending_line1 = (state.get("pending_action") or {}).get("line1")
        if pending_line1:
            known_pii["addr_pending"] = pending_line1

        pre_log = await self.guard.pre_check(
            GuardPreRequest(
                text=final_text,
                language_hint=lang,
                existing_vault=state.get("pii_vault", {}),
                known_pii_values=known_pii,
            )
        )
        masked_for_log = pre_log.masked_text

        msg = {
            "id": f"msg_{uuid.uuid4().hex[:10]}",
            "sender": "agent",
            "text": final_text,
            "masked_text": masked_for_log,
            "language": lang,
            "created_at": _utc_now(),
        }
        state.setdefault("messages", []).append(msg)
        state["outbound_messages"] = int(state.get("outbound_messages", 0)) + 1
        self._recompute_cost(state)

        await self.audit.append_event(
            awb=state["awb"],
            conversation_id=state["conversation_id"],
            event_type=event_type,
            payload={"language": lang, "masked_preview": masked_for_log[:220]},
        )
        return final_text

    # ------------------------------------------------------------------
    # Start Conversation
    # ------------------------------------------------------------------
    async def start_conversation(
        self,
        *,
        ndr_event: NDREvent,
        tms_api_key: str | None = None,
        brand_config: BrandConfigModel | None = None,
        conversation_id: str | None = None,
        reference_date: date | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        cid = conversation_id or f"conv_{uuid.uuid4().hex[:12]}"
        bcfg = brand_config or await self.audit.get_brand_config(ndr_event.brand)
        lang, opener_mode = infer_opener_language(
            city=ndr_event.address.city,
            preferred_language=ndr_event.customer.preferred_language,
            allowed_languages=bcfg.languages,
        )

        # Seed PII vault locally with phone, original address, and customer name (never sent to LLM or logs!)
        vault: dict[str, str] = {}
        if ndr_event.customer.phone:
            vault["<PHONE_1>"] = ndr_event.customer.phone
        if ndr_event.address.line1:
            vault["<ADDR_1>"] = ndr_event.address.line1
        if ndr_event.customer.name:
            vault["<NAME_1>"] = ndr_event.customer.name

        now = _utc_now()
        state: dict[str, Any] = {
            "conversation_id": cid,
            "awb": ndr_event.awb,
            "ndr_id": ndr_event.ndr_id,
            "brand": ndr_event.brand,
            "reason_code": ndr_event.reason_code,
            "courier_remark": ndr_event.courier_remark,
            "attempt_no": ndr_event.attempt_no,
            "language": lang,
            "city": ndr_event.address.city,
            "original_pincode": ndr_event.address.pincode,
            "cod_amount": float(ndr_event.cod_amount),
            "payment_mode": ndr_event.payment_mode,
            "items": [it.model_dump() for it in ndr_event.items],
            "customer_name": ndr_event.customer.name,
            "status": "open",
            "outcome_action": None,
            "pending_action": None,
            "address_draft": {},
            "pii_vault": vault,
            "messages": [],
            "reminder_count": 0,
            "voice_fallback_triggered": False,
            "human_takeover": False,
            "human_agent_name": None,
            "opted_out": False,
            "tms_write_verified": False,
            "tms_idempotency_key": None,
            "payment_link": None,
            "tms_api_key_ref": tms_api_key or None,
            "llm_input_tokens": 0,
            "llm_output_tokens": 0,
            "outbound_messages": 0,
            "voice_fallback_calls": 0,
            "cost_inr": 0.0,
            "attempted_at": ndr_event.attempted_at or now,
            "created_at": now,
            "updated_at": now,
            "resolved_at": None,
        }

        await self.audit.append_event(
            awb=ndr_event.awb,
            conversation_id=cid,
            event_type="ndr_ingested",
            payload={
                "ndr_id": ndr_event.ndr_id,
                "brand": ndr_event.brand,
                "reason_code": ndr_event.reason_code,
                "attempt_no": ndr_event.attempt_no,
                "city": ndr_event.address.city,
                "cod_amount": ndr_event.cod_amount,
                "preferred_language": ndr_event.customer.preferred_language,
            },
        )

        opener = build_opener(
            reason_code=ndr_event.reason_code,
            language=lang,
            brand=ndr_event.brand,
            customer_name=ndr_event.customer.name,
            awb=ndr_event.awb,
            cod_amount=ndr_event.cod_amount,
            courier_remark=ndr_event.courier_remark,
            opener_mode=opener_mode,
            reference_date=reference_date or ist_today(),
        )
        sent = await self._emit_agent_message(state, opener)
        saved = await self.audit.upsert_conversation(state)
        return saved, [{"text": sent}]

    # ------------------------------------------------------------------
    # Process Customer Turn (synchronous full pipeline)
    # ------------------------------------------------------------------
    async def process_customer_message(
        self,
        *,
        conversation_id: str,
        text: str,
        tms_api_key: str | None = None,
        reference_date: date | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        state = await self.audit.get_conversation(conversation_id, include_secrets=True)
        if state is None:
            raise KeyError(f"Conversation {conversation_id} not found")

        effective_key = tms_api_key or state.get("tms_api_key_ref") or None
        if tms_api_key and not state.get("tms_api_key_ref"):
            state["tms_api_key_ref"] = tms_api_key

        ref_date = reference_date or ist_today()
        vault: dict[str, str] = dict(state.get("pii_vault") or {})

        # Pre-LLM deterministic safety check (ALWAYS runs before LLM or human silence!)
        pre = await self.guard.pre_check(
            GuardPreRequest(
                text=text,
                language_hint=state.get("language"),
                existing_vault=vault,
                known_pii_values={
                    "phone": vault.get("<PHONE_1>", ""),
                    "addr": vault.get("<ADDR_1>", ""),
                    "name": vault.get("<NAME_1>", "") or state.get("customer_name", ""),
                },
            )
        )
        state["pii_vault"] = pre.pii_vault
        vault = pre.pii_vault

        if pre.detected_language:
            state["language"] = pre.detected_language
        lang = state["language"]

        if pre.pii_entities_detected:
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="pii_masked",
                payload={"tokens": pre.pii_entities_detected, "count": len(pre.pii_entities_detected)},
            )

        # Store customer message (masked_text is what appears in logs/audit!)
        state.setdefault("messages", []).append(
            {
                "id": f"msg_{uuid.uuid4().hex[:10]}",
                "sender": "customer",
                "text": text,
                "masked_text": pre.masked_text,
                "language": lang,
                "created_at": _utc_now(),
            }
        )
        await self.audit.append_event(
            awb=state["awb"],
            conversation_id=conversation_id,
            event_type="message_received",
            payload={"language": lang, "masked_preview": pre.masked_text[:220]},
        )

        # Hard silence locks: opted_out or closed_politely never send another message
        if state.get("opted_out") or state.get("status") in {"opted_out", "closed_politely"}:
            saved = await self.audit.upsert_conversation(state)
            return saved, []

        # Resolved lock: never allow a follow-up message to trigger a second write / new Idempotency-Key.
        # (STOP / opt-out is still honored legally if requested after resolution.)
        if state.get("status") == "resolved" and pre.blocked_action != "opt_out":
            saved = await self.audit.upsert_conversation(state)
            return saved, []

        # Human takeover lock: AI stays silent, human agent replies from /ops
        if state.get("human_takeover"):
            saved = await self.audit.upsert_conversation(state)
            return saved, []

        replies: list[dict[str, str]] = []

        # --------------------------------------------------------------
        # Handle Pre-LLM Compliance Blocks
        # --------------------------------------------------------------
        if pre.blocked_action == "close_politely":
            state["status"] = "closed_politely"
            state["outcome_action"] = "close_politely"
            state["pending_action"] = None
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="safety_blocked",
                payload={"stage": "pre_llm", "action": "close_politely", "reason": pre.trigger_reason},
            )
            sent = await self._emit_agent_message(state, pre.safe_reply or "")
            replies.append({"text": sent})
            saved = await self.audit.upsert_conversation(state)
            return saved, replies

        if pre.blocked_action == "opt_out":
            state["status"] = "opted_out"
            state["opted_out"] = True
            state["outcome_action"] = "opt_out"
            state["pending_action"] = None
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="tms_write_attempted",
                payload={"action": "opt_out"},
            )
            wr = await self.tms.opt_out(state["awb"], state["ndr_id"], api_key=effective_key)
            state["tms_idempotency_key"] = wr.idempotency_key
            state["tms_write_verified"] = wr.success
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="tms_write_verified" if wr.success else "tms_write_failed",
                payload={"action": "opt_out", "idempotency_key": wr.idempotency_key, "verified_via_read": wr.verified_via_read, "error": wr.error_message},
            )
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="opt_out",
                payload={"reason": pre.trigger_reason},
            )
            sent = await self._emit_agent_message(state, pre.safe_reply or "")
            replies.append({"text": sent})
            saved = await self.audit.upsert_conversation(state)
            return saved, replies

        if pre.blocked_action == "no_promise":
            state["outcome_action"] = state.get("outcome_action") or "no_promise"
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="safety_blocked",
                payload={"stage": "pre_llm", "action": "no_promise", "reason": pre.trigger_reason},
            )
            sent = await self._emit_agent_message(state, pre.safe_reply or "")
            replies.append({"text": sent})
            saved = await self.audit.upsert_conversation(state)
            return saved, replies

        # --------------------------------------------------------------
        # NLU Parse (strictly on MASKED text — zero raw PII sent to LLM!)
        # --------------------------------------------------------------
        parsed = await self.parser.parse_turn(
            masked_text=pre.masked_text,
            reason_code=state["reason_code"],
            language=lang,
            status=state["status"],
            city=state.get("city", ""),
            brand=state.get("brand", ""),
            cod_amount=float(state.get("cod_amount", 0.0)),
            payment_mode=state.get("payment_mode", "COD"),
            address_draft=state.get("address_draft") or {},
            reference_date=ref_date,
        )
        state["llm_input_tokens"] = int(state.get("llm_input_tokens", 0)) + parsed.input_tokens
        state["llm_output_tokens"] = int(state.get("llm_output_tokens", 0)) + parsed.output_tokens

        bcfg = await self.audit.get_brand_config(state["brand"])

        # --------------------------------------------------------------
        # State Machine Transitions + Deterministic Validation
        # --------------------------------------------------------------
        reply_text = await self._handle_intent(
            state=state,
            parsed=parsed,
            bcfg=bcfg,
            vault=vault,
            ref_date=ref_date,
            effective_key=effective_key,
        )
        sent = await self._emit_agent_message(state, reply_text)
        replies.append({"text": sent})
        saved = await self.audit.upsert_conversation(state)
        return saved, replies

    async def _handle_intent(
        self,
        *,
        state: dict[str, Any],
        parsed: Any,
        bcfg: BrandConfigModel,
        vault: dict[str, str],
        ref_date: date,
        effective_key: str | None,
    ) -> str:
        lang = state["language"]
        awb = state["awb"]

        # 1. Explicit confirmation of pending write-back!
        if state.get("status") == "awaiting_confirmation" and state.get("pending_action"):
            if parsed.intent == "confirm_yes":
                return await self._commit_pending_action(state, effective_key)
            if parsed.intent == "confirm_no":
                state["pending_action"] = None
                state["status"] = "collecting_details"
                return ask_retry_after_no_msg(lang)

        # 2. Off-topic redirect
        if parsed.intent == "redirect":
            state["outcome_action"] = state.get("outcome_action") or "redirect"
            return redirect_msg(lang, awb)

        # 3. Re-attempt scheduling (today..+3 days IST, NO Sundays, morning/afternoon/evening)
        if parsed.intent == "reattempt":
            if "reattempt" not in bcfg.allowed_actions:
                return clarify_msg(lang, awb)
            target_date: date | None = None
            if parsed.target_date:
                try:
                    target_date = date.fromisoformat(parsed.target_date)
                except ValueError:
                    target_date = None
            elif parsed.day_offset is not None:
                target_date = ref_date + timedelta(days=int(parsed.day_offset))

            slot = parsed.slot if parsed.slot in VALID_SLOTS else None
            valid_dates = valid_reattempt_dates(ref_date)

            if target_date is not None:
                ok, reason = validate_reattempt_date(target_date, ref_date)
                if not ok:
                    state["status"] = "collecting_details"
                    if reason == "sunday":
                        return sunday_blocked_msg(lang, valid_dates)
                    return window_blocked_msg(lang, valid_dates)

            if target_date is None or slot is None:
                state["status"] = "collecting_details"
                return clarify_msg(lang, awb)

            state["pending_action"] = {
                "action": "reattempt",
                "date": target_date.isoformat(),
                "slot": slot,
            }
            state["status"] = "awaiting_confirmation"
            return confirm_reattempt_msg(lang, target_date, slot, awb)

        # 4. Address Update (line1 + landmark + 6-digit pincode verified via TMS!)
        if parsed.intent == "address_update":
            if "address_update" not in bcfg.allowed_actions:
                return clarify_msg(lang, awb)
            draft = dict(state.get("address_draft") or {})
            if parsed.line1:
                draft["line1"] = _rehydrate(parsed.line1, vault)
            if parsed.landmark:
                draft["landmark"] = parsed.landmark.strip()

            incoming_pin = (parsed.pincode or "").strip() if parsed.pincode else ""
            if incoming_pin:
                if not re.fullmatch(r"\d{6}", incoming_pin):
                    state["address_draft"] = draft
                    state["status"] = "collecting_address"
                    return invalid_pincode_msg(lang, incoming_pin, unserviceable=False)

                try:
                    pc_res = await self.tms.check_pincode(incoming_pin, api_key=effective_key)
                except Exception as exc:
                    state["address_draft"] = draft
                    state["status"] = "collecting_address"
                    await self.audit.append_event(
                        awb=awb,
                        conversation_id=state["conversation_id"],
                        event_type="tms_write_failed",
                        payload={"action": "pincode_check", "pincode": incoming_pin, "error": str(exc)[:200]},
                    )
                    return pincode_check_unavailable_msg(lang, incoming_pin)
                if not pc_res.valid:
                    state["address_draft"] = draft
                    state["status"] = "collecting_address"
                    return invalid_pincode_msg(lang, incoming_pin, unserviceable=False)
                if not pc_res.serviceable:
                    state["address_draft"] = draft
                    state["status"] = "collecting_address"
                    return invalid_pincode_msg(lang, incoming_pin, unserviceable=True)
                draft["pincode"] = incoming_pin

            state["address_draft"] = draft
            missing = [k for k in ("line1", "landmark", "pincode") if not draft.get(k)]
            if missing:
                state["status"] = "collecting_address"
                return missing_address_fields_msg(lang, missing)

            state["pending_action"] = {
                "action": "address_update",
                "line1": draft["line1"],
                "landmark": draft["landmark"],
                "city": state.get("city", ""),
                "pincode": draft["pincode"],
            }
            state["status"] = "awaiting_confirmation"
            return confirm_address_msg(lang, draft["line1"], draft["landmark"], draft["pincode"], awb)

        # 5. Prepaid switch
        if parsed.intent == "prepaid":
            if "prepaid" not in bcfg.allowed_actions:
                return clarify_msg(lang, awb)
            state["pending_action"] = {"action": "prepaid"}
            state["status"] = "awaiting_confirmation"
            return confirm_prepaid_msg(lang, awb, state.get("cod_amount", 0.0))

        # 6. RTO (don't fight if refused/not ordered!)
        if parsed.intent == "rto":
            if "rto" not in bcfg.allowed_actions:
                return clarify_msg(lang, awb)
            state["pending_action"] = {
                "action": "rto",
                "reason": parsed.rto_reason or "Customer refused order",
            }
            state["status"] = "awaiting_confirmation"
            return confirm_rto_msg(lang, awb)

        return clarify_msg(lang, awb)

    async def _commit_pending_action(self, state: dict[str, Any], effective_key: str | None) -> str:
        pending = state.get("pending_action") or {}
        action = pending.get("action")
        awb = state["awb"]
        ndr_id = state["ndr_id"]
        lang = state["language"]

        await self.audit.append_event(
            awb=awb,
            conversation_id=state["conversation_id"],
            event_type="tms_write_attempted",
            payload={"action": action},
        )

        if action == "reattempt":
            wr = await self.tms.schedule_reattempt(
                awb, ndr_id, pending["date"], pending["slot"],
                note="Confirmed via NDR rescue agent", api_key=effective_key,
            )
            extra = f"{format_date_human(date.fromisoformat(pending['date']), lang)}, {slot_label(pending['slot'], lang)}"
        elif action == "address_update":
            wr = await self.tms.update_address(
                awb, ndr_id, pending["line1"], pending["landmark"],
                pending.get("city") or state.get("city", ""), pending["pincode"],
                api_key=effective_key,
            )
            extra = f"{pending['pincode']}"
        elif action == "prepaid":
            wr = await self.tms.switch_to_prepaid(awb, ndr_id, api_key=effective_key)
            extra = wr.payment_link or f"https://pay.dellivery.example/{awb}"
            state["payment_link"] = extra
            state["payment_mode"] = "PREPAID_PENDING"
        elif action == "rto":
            wr = await self.tms.confirm_rto(awb, ndr_id, pending.get("reason", "Customer refused order"), api_key=effective_key)
            extra = ""
        else:
            return clarify_msg(lang, awb)

        state["tms_idempotency_key"] = wr.idempotency_key
        state["tms_write_verified"] = wr.success

        await self.audit.append_event(
            awb=awb,
            conversation_id=state["conversation_id"],
            event_type="tms_write_verified" if wr.success else "tms_write_failed",
            payload={
                "action": action,
                "idempotency_key": wr.idempotency_key,
                "verified_via_read": wr.verified_via_read,
                "deduplicated": wr.deduplicated,
                "error_code": wr.error_code,
                "error_message": wr.error_message,
            },
        )

        if not wr.success:
            state["status"] = "escalated_ops"
            await self.audit.append_event(
                awb=awb,
                conversation_id=state["conversation_id"],
                event_type="escalated_ops",
                payload={"reason": "tms_write_failed", "error_code": wr.error_code},
            )
            return f"I couldn't confirm this update with our delivery system right now ({wr.error_code}). I've escalated order {awb} to our operations team so they can help right away."

        state["status"] = "resolved"
        state["outcome_action"] = action
        state["pending_action"] = None
        state["resolved_at"] = _utc_now()
        return done_msg(lang, action, awb, extra)

    # ------------------------------------------------------------------
    # No-Reply Policy: Exactly 1 reminder -> Ops Escalation + Voice Hook
    # ------------------------------------------------------------------
    async def tick_no_reply(self, conversation_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        state = await self.audit.get_conversation(conversation_id, include_secrets=True)
        if state is None:
            raise KeyError(f"Conversation {conversation_id} not found")

        if state.get("opted_out") or state.get("human_takeover") or state.get("status") in {
            "resolved", "opted_out", "closed_politely", "escalated_ops"
        }:
            return state, {"action": "skipped", "reason": f"status={state.get('status')}"}

        if int(state.get("reminder_count", 0)) < 1:
            state["reminder_count"] = 1
            text = reminder_msg(state.get("language", "en"), state["awb"])
            sent = await self._emit_agent_message(state, text, event_type="reminder_sent")
            saved = await self.audit.upsert_conversation(state)
            return saved, {"action": "reminder_sent", "reminder_count": 1, "message": sent}

        # Already sent 1 reminder -> DO NOT spam! Escalate to ops & trigger outbound voice fallback hook.
        state["status"] = "escalated_ops"
        state["outcome_action"] = "no_reply"
        await self.audit.append_event(
            awb=state["awb"],
            conversation_id=conversation_id,
            event_type="escalated_ops",
            payload={"reason": "no_reply_after_single_reminder"},
        )

        bcfg = await self.audit.get_brand_config(state["brand"])
        cod_amount = float(state.get("cod_amount", 0.0))
        voice_res = None
        if cod_amount < 200.0:
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="voice_fallback_triggered",
                payload={"status": "skipped", "reason": "cod_below_200_threshold", "cod_amount": cod_amount},
            )
        elif bcfg.voice_fallback_enabled and not state.get("voice_fallback_triggered"):
            voice_res = await self.voice_hook.trigger(
                conversation_id=conversation_id,
                awb=state["awb"],
                brand=state["brand"],
                language=state.get("language", "en"),
                reason_code=state["reason_code"],
                attempt_no=int(state.get("attempt_no", 1)),
            )
            state["voice_fallback_triggered"] = True
            # Charge ₹2.50 ONLY when an actual webhook call was dispatched (zero false mock billing).
            if voice_res.get("status") == "dispatched":
                state["voice_fallback_calls"] = int(state.get("voice_fallback_calls", 0)) + 1
                self._recompute_cost(state)
            await self.audit.append_event(
                awb=state["awb"],
                conversation_id=conversation_id,
                event_type="voice_fallback_triggered",
                payload=voice_res,
            )

        saved = await self.audit.upsert_conversation(state)
        return saved, {"action": "escalated_ops", "voice_fallback": voice_res}
