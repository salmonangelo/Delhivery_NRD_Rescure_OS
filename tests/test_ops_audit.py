from __future__ import annotations

from ops_audit.service import OpsAuditService
from packages.common.schemas import BrandConfigModel


def test_audit_timeline_takeover_brand_config_and_kpis():
    svc = OpsAuditService("sqlite:///:memory:", "")
    try:
        # 10 pilot brands seeded automatically
        brands = svc.list_brands()
        assert len(brands) >= 10

        # Update brand config
        updated = svc.upsert_brand_config(
            BrandConfigModel(
                brand="Wakefit",
                tone="empathetic_clear",
                allowed_actions=["reattempt", "prepaid"],
                languages=["en", "hi"],
                voice_fallback_enabled=False,
            )
        )
        assert updated.allowed_actions == ["reattempt", "prepaid"]
        assert updated.voice_fallback_enabled is False

        # Upsert two conversations (1 rescued, 1 RTO; c2 is Attempt #2 so it must sort first!)
        svc.upsert_conversation({
            "conversation_id": "c1", "awb": "A1", "ndr_id": "N1", "brand": "Wakefit",
            "reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "city": "Mumbai",
            "attempt_no": 1,
            "status": "resolved", "outcome_action": "reattempt", "outbound_messages": 3,
            "cost_inr": 1.25, "created_at": "2026-12-24T10:00:00Z", "resolved_at": "2026-12-24T10:04:00Z",
            "tms_api_key_ref": "tms_super_secret_should_never_leak",
        })
        svc.upsert_conversation({
            "conversation_id": "c2", "awb": "A2", "ndr_id": "N2", "brand": "boAt",
            "reason_code": "CUSTOMER_REFUSED", "language": "hi", "city": "Delhi",
            "attempt_no": 2,
            "status": "resolved", "outcome_action": "rto", "outbound_messages": 3,
            "cost_inr": 0.95, "created_at": "2026-12-24T10:00:00Z", "resolved_at": "2026-12-24T10:06:00Z",
        })
        ordered = svc.list_conversations()
        assert ordered[0]["conversation_id"] == "c2"  # Attempt #2 prioritized!

        # Ensure secrets are NEVER returned in public conversation reads
        pub = svc.get_conversation("c1", include_secrets=False)
        assert pub is not None and "tms_api_key_ref" not in pub and "pii_vault" not in pub

        # Redaction on audit payloads
        svc.append_event(
            awb="A1", conversation_id="c1", event_type="tms_write_attempted",
            payload={"action": "reattempt", "tms_api_key": "tms_secret"},
        )
        tl = svc.get_timeline_by_awb("A1")
        assert tl[0].payload["tms_api_key"] == "[REDACTED]"

        # Human takeover lock
        locked = svc.set_human_takeover("c2", enabled=True, agent_name="Fatima", reason="Angry customer")
        assert locked is not None and locked["human_takeover"] is True

        # KPIs & ₹ cost per rescued shipment
        kpis = svc.compute_kpis()
        assert kpis.total_conversations == 2
        assert kpis.rescued_count == 1
        assert kpis.rto_count == 1
        assert kpis.median_time_to_resolve_minutes == 5.0
        assert kpis.total_cost_inr == 2.2
        assert kpis.cost_per_rescued_inr == 2.2
        assert kpis.cost_per_rescued_inr < 10.0
    finally:
        svc.dispose()
