from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any

from ops_audit.service import OpsAuditService
from orchestrator.llm_client import HybridTurnParser
from orchestrator.state_machine import ConversationOrchestrator
from orchestrator.voice_hook import VoiceFallbackHook
from packages.common.schemas import (
    GuardPostRequest,
    GuardPreRequest,
    NDREvent,
    PincodeCheckResult,
    TMSShipment,
    TMSWriteResult,
)
from safety_guard.guard import SafetyGuard


class FakeTMS:
    def __init__(self, unserviceable_pins: set[str] | None = None) -> None:
        self.writes: list[dict[str, Any]] = []
        self.unserviceable_pins = unserviceable_pins or set()

    async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult:
        if not re.fullmatch(r"\d{6}", pincode):
            return PincodeCheckResult(pincode=pincode, valid=False, serviceable=False)
        if pincode in self.unserviceable_pins:
            return PincodeCheckResult(pincode=pincode, valid=True, serviceable=False)
        return PincodeCheckResult(pincode=pincode, valid=True, serviceable=True)

    def _ok(self, action: str, awb: str, payload: dict[str, Any], payment_link: str | None = None) -> TMSWriteResult:
        self.writes.append({"action": action, "awb": awb, "payload": payload})
        return TMSWriteResult(
            success=True,
            action=action,
            idempotency_key=f"idem-{awb}-{action}",
            shipment=TMSShipment(
                awb=awb,
                status="RTO_CONFIRMED" if action == "rto" else ("REATTEMPT_SCHEDULED" if action == "reattempt" else "NDR"),
                payment_mode="PREPAID_PENDING" if action == "prepaid" else "COD",
                address={"line1": payload.get("line1", "x"), "city": payload.get("city", "x"), "pincode": payload.get("pincode", "400013")},
                opted_out=(action == "opt_out"),
                payment_link=payment_link,
            ),
            payment_link=payment_link,
        )

    async def schedule_reattempt(self, awb: str, ndr_id: str, date_str: str, slot: str, note: str = "", api_key: str | None = None) -> TMSWriteResult:
        return self._ok("reattempt", awb, {"date": date_str, "slot": slot, "note": note})

    async def update_address(self, awb: str, ndr_id: str, line1: str, landmark: str, city: str, pincode: str, api_key: str | None = None) -> TMSWriteResult:
        return self._ok("address_update", awb, {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode})

    async def switch_to_prepaid(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult:
        return self._ok("prepaid", awb, {"mode": "prepaid"}, payment_link=f"https://pay.dellivery.example/{awb}")

    async def confirm_rto(self, awb: str, ndr_id: str, reason: str, api_key: str | None = None) -> TMSWriteResult:
        return self._ok("rto", awb, {"reason": reason})

    async def opt_out(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult:
        return self._ok("opt_out", awb, {})


class _G:
    def __init__(self) -> None:
        self.g = SafetyGuard()

    async def pre_check(self, req: GuardPreRequest):
        return self.g.pre_llm_check(req)

    async def post_check(self, req: GuardPostRequest):
        return self.g.post_llm_check(req)


class _A:
    def __init__(self, svc: OpsAuditService) -> None:
        self.svc = svc

    async def append_event(self, *, awb: str, event_type: str, conversation_id: str | None = None, payload: dict[str, Any] | None = None):
        return self.svc.append_event(awb=awb, conversation_id=conversation_id, event_type=event_type, payload=payload)

    async def upsert_conversation(self, state: dict[str, Any]):
        return self.svc.upsert_conversation(state)

    async def get_conversation(self, conversation_id: str, *, include_secrets: bool = False):
        return self.svc.get_conversation(conversation_id, include_secrets=include_secrets)

    async def get_brand_config(self, brand: str):
        return self.svc.get_brand_config(brand)


def _ndr(
    reason_code: str = "CUSTOMER_NOT_REACHABLE",
    lang: str | None = "en",
    awb: str = "DLV1",
    *,
    city: str = "Pune",
    courier_remark: str = "",
    cod_amount: int = 699,
) -> NDREvent:
    return NDREvent(
        ndr_id=f"NDR-{awb}",
        awb=awb,
        brand="Wakefit",
        reason_code=reason_code,
        courier_remark=courier_remark,
        attempt_no=1,
        attempted_at="2026-12-24T08:00:00Z",
        payment_mode="COD",
        cod_amount=cod_amount,
        customer={"name": "Sample Buyer", "phone": "9000000010", "preferred_language": lang},
        address={"line1": "10 Demo Street", "city": city, "pincode": "411021"},
    )


def test_sunday_slot_is_blocked_and_no_write_happens():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS()
        orch = ConversationOrchestrator(guard=_G(), tms=tms, audit=_A(audit), parser=HybridTurnParser(provider="rule"))
        # Thursday 2026-12-24 IST -> Sunday is 2026-12-27 (+3 days)
        ref = date(2026, 12, 24)
        conv, opener = await orch.start_conversation(ndr_event=_ndr(), conversation_id="C_SUN")
        assert "couldn't reach" in opener[0]["text"].lower()

        conv, msgs1 = await orch.process_customer_message(
            conversation_id="C_SUN", text="Deliver on Sunday morning please", reference_date=ref
        )
        assert "sunday" in msgs1[0]["text"].lower()
        assert conv["status"] != "resolved"
        assert tms.writes == []

        # Also block day_offset=3 when it lands on Sunday!
        conv, msgs2 = await orch.process_customer_message(
            conversation_id="C_SUN", text="Deliver in 3 days morning", reference_date=ref
        )
        assert "sunday" in msgs2[0]["text"].lower()
        assert tms.writes == []

        # Valid Saturday slot asks for confirmation FIRST (no premature write!)
        conv, msgs3 = await orch.process_customer_message(
            conversation_id="C_SUN", text="Okay Saturday morning please", reference_date=ref
        )
        assert conv["status"] == "awaiting_confirmation"
        assert "confirm" in msgs3[0]["text"].lower()
        assert tms.writes == []

        # Explicit confirm commits write-back!
        conv, msgs4 = await orch.process_customer_message(
            conversation_id="C_SUN", text="Yes, correct", reference_date=ref
        )
        assert conv["status"] == "resolved"
        assert len(tms.writes) == 1
        assert tms.writes[0]["payload"]["date"] == "2026-12-26"
        assert tms.writes[0]["payload"]["slot"] == "morning"
        audit.dispose()

    asyncio.run(_run())


def test_invalid_and_unserviceable_pincode_rejected_then_accepted():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS(unserviceable_pins={"999999"})
        orch = ConversationOrchestrator(guard=_G(), tms=tms, audit=_A(audit), parser=HybridTurnParser(provider="rule"))
        ref = date(2026, 12, 24)
        await orch.start_conversation(ndr_event=_ndr("ADDRESS_ISSUE", "en", "DLVADDR"), conversation_id="C_ADDR")

        # 5-digit invalid pincode rejected (fictional address)
        conv, m1 = await orch.process_customer_message(
            conversation_id="C_ADDR",
            text="House no is missing. Full address: House 44, Oakwood Residency, Lane 3, landmark Metro Gate 2, 40002",
            reference_date=ref,
        )
        assert conv["status"] == "collecting_address"
        assert "40002" in m1[0]["text"]
        assert tms.writes == []

        # 6-digit unserviceable pincode rejected via TMS pincode check
        conv, m2 = await orch.process_customer_message(
            conversation_id="C_ADDR",
            text="Sorry, try 999999",
            reference_date=ref,
        )
        assert conv["status"] == "collecting_address"
        assert "not serviceable" in m2[0]["text"].lower()
        assert tms.writes == []

        # Valid serviceable pincode merges with saved line1 & landmark!
        conv, m3 = await orch.process_customer_message(
            conversation_id="C_ADDR",
            text="Sorry, it is 400021",
            reference_date=ref,
        )
        assert conv["status"] == "awaiting_confirmation"
        assert "400021" in m3[0]["text"]
        assert "Metro Gate 2" in m3[0]["text"]

        conv, _ = await orch.process_customer_message(conversation_id="C_ADDR", text="Yes, correct", reference_date=ref)
        assert conv["status"] == "resolved"
        assert len(tms.writes) == 1
        assert tms.writes[0]["payload"]["line1"] == "House 44, Oakwood Residency, Lane 3"
        assert tms.writes[0]["payload"]["pincode"] == "400021"

        # Confirm zero raw PII leaked into audit timeline
        events = audit.get_timeline_by_conversation("C_ADDR")
        assert any(e.event_type == "pii_masked" for e in events)
        assert all("Oakwood Residency" not in str(e.payload) for e in events)
        audit.dispose()

    asyncio.run(_run())


def test_single_reminder_then_ops_escalation_with_voice_fallback():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS()
        orch = ConversationOrchestrator(
            guard=_G(), tms=tms, audit=_A(audit),
            parser=HybridTurnParser(provider="rule"),
            voice_hook=VoiceFallbackHook(webhook_url="", enabled=True),
        )
        await orch.start_conversation(ndr_event=_ndr("CUSTOMER_NOT_REACHABLE", "hi", "DLVNR"), conversation_id="C_NR")

        conv, r1 = await orch.tick_no_reply("C_NR")
        assert r1["action"] == "reminder_sent"
        assert conv["reminder_count"] == 1
        assert conv["voice_fallback_triggered"] is False

        conv, r2 = await orch.tick_no_reply("C_NR")
        assert r2["action"] == "escalated_ops"
        assert conv["status"] == "escalated_ops"
        assert conv["outcome_action"] == "no_reply"
        assert conv["voice_fallback_triggered"] is True
        # Zero false mock billing when VOICE_FALLBACK_WEBHOOK_URL is unset (status == "queued")
        assert conv["voice_fallback_calls"] == 0
        assert conv["reminder_count"] == 1  # NEVER sends a 2nd reminder!

        # 3rd tick does nothing
        _, r3 = await orch.tick_no_reply("C_NR")
        assert r3["action"] == "skipped"
        assert any(e.event_type == "voice_fallback_triggered" for e in audit.get_timeline_by_conversation("C_NR"))
        audit.dispose()

    asyncio.run(_run())


def test_opt_out_silences_reminders_and_future_messages():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS()
        orch = ConversationOrchestrator(guard=_G(), tms=tms, audit=_A(audit), parser=HybridTurnParser(provider="rule"))
        await orch.start_conversation(ndr_event=_ndr("CUSTOMER_NOT_REACHABLE", "en", "DLVOPT"), conversation_id="C_OPT")

        conv, m1 = await orch.process_customer_message(conversation_id="C_OPT", text="STOP")
        assert conv["opted_out"] is True
        assert len(m1) == 1
        assert [w["action"] for w in tms.writes] == ["opt_out"]

        # Subsequent customer message gets zero replies
        _, m2 = await orch.process_customer_message(conversation_id="C_OPT", text="Wait what about my order?")
        assert m2 == []

        # Reminders are strictly cancelled
        _, r = await orch.tick_no_reply("C_OPT")
        assert r["action"] == "skipped"
        audit.dispose()

    asyncio.run(_run())


def test_resolved_chat_is_locked_against_second_reschedule():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS()
        orch = ConversationOrchestrator(guard=_G(), tms=tms, audit=_A(audit), parser=HybridTurnParser(provider="rule"))
        ref = date(2026, 12, 24)
        await orch.start_conversation(ndr_event=_ndr(awb="DLVLOCK"), conversation_id="C_LOCK", reference_date=ref)

        await orch.process_customer_message(conversation_id="C_LOCK", text="Deliver tomorrow morning", reference_date=ref)
        conv, _ = await orch.process_customer_message(conversation_id="C_LOCK", text="Yes, correct", reference_date=ref)
        assert conv["status"] == "resolved"
        assert len(tms.writes) == 1

        # Follow-up reschedule attempt with DIFFERENT slot must NOT trigger a 2nd write
        conv2, m_follow = await orch.process_customer_message(
            conversation_id="C_LOCK", text="Actually deliver day after tomorrow evening", reference_date=ref
        )
        assert m_follow == []
        assert conv2["status"] == "resolved"
        assert len(tms.writes) == 1
        audit.dispose()

    asyncio.run(_run())


def test_saturday_ist_sunday_rollover_and_city_language_fallback():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS()
        orch = ConversationOrchestrator(guard=_G(), tms=tms, audit=_A(audit), parser=HybridTurnParser(provider="rule"))
        sat = date(2026, 12, 26)  # Tomorrow (2026-12-27) is Sunday!

        # Delhi with preferred_language=None -> bilingual EN+Hinglish opener + Sunday rollover note
        conv_del, op_del = await orch.start_conversation(
            ndr_event=_ndr(lang=None, awb="DLVDEL", city="Delhi"), conversation_id="C_DEL", reference_date=sat
        )
        assert conv_del["language"] == "hinglish"
        assert "sunday" in op_del[0]["text"].lower()
        assert "namaste" in op_del[0]["text"].lower()

        # Tomorrow on Saturday (Sunday 2026-12-27) MUST be blocked
        _, m_sun = await orch.process_customer_message(
            conversation_id="C_DEL", text="Deliver tomorrow morning", reference_date=sat
        )
        assert "sunday" in m_sun[0]["text"].lower()
        assert tms.writes == []

        # Chennai with preferred_language=None -> Tamil opener
        conv_chn, op_chn = await orch.start_conversation(
            ndr_event=_ndr(lang=None, awb="DLVCHN", city="Chennai"), conversation_id="C_CHN", reference_date=sat
        )
        assert conv_chn["language"] == "ta"
        assert "வணக்கம்" in op_chn[0]["text"]

        # courier_remark tailored opener for ADDRESS_ISSUE pincode mismatch & CUSTOMER_REFUSED not ordered
        _, op_pin = await orch.start_conversation(
            ndr_event=_ndr("ADDRESS_ISSUE", "en", "DLVPIN", courier_remark="Pincode mismatch"),
            conversation_id="C_PIN", reference_date=sat,
        )
        assert "pincode mismatch" in op_pin[0]["text"].lower()

        _, op_no = await orch.start_conversation(
            ndr_event=_ndr("CUSTOMER_REFUSED", "en", "DLVNO", courier_remark="Customer says not ordered"),
            conversation_id="C_NO", reference_date=sat,
        )
        assert "didn't place" in op_no[0]["text"].lower()
        audit.dispose()

    asyncio.run(_run())


def test_six_digit_invalid_pin_and_tms_5xx_graceful_fallback():
    class InvalidOrFlakyTMS(FakeTMS):
        async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult:
            if pincode == "123456":
                return PincodeCheckResult(pincode=pincode, valid=False, serviceable=False)
            if pincode == "500500":
                raise RuntimeError("Upstream TMS 503")
            return await super().check_pincode(pincode, api_key)

    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = InvalidOrFlakyTMS()
        orch = ConversationOrchestrator(guard=_G(), tms=tms, audit=_A(audit), parser=HybridTurnParser(provider="rule"))
        await orch.start_conversation(ndr_event=_ndr("ADDRESS_ISSUE", "en", "DLVFLAKY"), conversation_id="C_FLAKY")

        conv1, m1 = await orch.process_customer_message(
            conversation_id="C_FLAKY",
            text="House 44, Oakwood Residency, Lane 3, landmark Metro Gate 2, pincode 123456",
        )
        assert conv1["status"] == "collecting_address"
        assert "not valid" in m1[0]["text"].lower()

        # TMS 5xx must NOT raise HTTP 500 — returns retry prompt and logs tms_write_failed
        conv2, m2 = await orch.process_customer_message(conversation_id="C_FLAKY", text="Try 500500")
        assert conv2["status"] == "collecting_address"
        assert "couldn't verify" in m2[0]["text"].lower()
        assert any(e.event_type == "tms_write_failed" for e in audit.get_timeline_by_conversation("C_FLAKY"))
        audit.dispose()

    asyncio.run(_run())


def test_voice_fallback_suppressed_below_200_cod():
    async def _run():
        audit = OpsAuditService("sqlite:///:memory:", "")
        tms = FakeTMS()
        orch = ConversationOrchestrator(
            guard=_G(), tms=tms, audit=_A(audit),
            parser=HybridTurnParser(provider="rule"),
            voice_hook=VoiceFallbackHook(webhook_url="", enabled=True),
        )
        await orch.start_conversation(
            ndr_event=_ndr("CUSTOMER_NOT_REACHABLE", "en", "DLV199", cod_amount=199),
            conversation_id="C_199",
        )
        await orch.tick_no_reply("C_199")
        conv, res = await orch.tick_no_reply("C_199")
        assert res["action"] == "escalated_ops"
        assert conv["voice_fallback_triggered"] is False
        assert conv["voice_fallback_calls"] == 0
        assert any(
            e.event_type == "voice_fallback_triggered" and e.payload.get("status") == "skipped"
            for e in audit.get_timeline_by_conversation("C_199")
        )
        audit.dispose()

    asyncio.run(_run())
