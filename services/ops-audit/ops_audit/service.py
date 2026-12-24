from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select

from ops_audit.db import RedisBroadcaster, create_db_session_factory
from ops_audit.models import AuditEventRow, BrandConfigRow, ConversationRow
from packages.common.config import get_settings
from packages.common.schemas import (
    AuditEventRecord,
    BrandConfigModel,
    DEFAULT_ALLOWED_ACTIONS,
    DEFAULT_LANGUAGES,
    OpsKPIs,
)

PILOT_BRANDS = [
    ("Wakefit", "warm_concise"),
    ("Plum", "friendly_polite"),
    ("boAt", "crisp_modern"),
    ("Sugar Cosmetics", "warm_concise"),
    ("Mamaearth", "empathetic_clear"),
    ("Bewakoof", "casual_respectful"),
    ("Lenskart Lite", "professional_clear"),
    ("Bombay Shaving Co", "crisp_modern"),
    ("Snitch", "casual_respectful"),
    ("The Souled Store", "friendly_polite"),
]

RESCUED_ACTIONS = {"reattempt", "address_update", "prepaid"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _redact_api_keys(obj: Any) -> Any:
    """Defense-in-depth: scrub any key/token field before persisting audit payloads."""
    if isinstance(obj, dict):
        return {
            k: ("[REDACTED]" if any(s in k.lower() for s in ("api_key", "authorization", "secret", "password")) else _redact_api_keys(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact_api_keys(item) for item in obj]
    return obj


class OpsAuditService:
    """Append-only event timeline, brand config store, takeover lock, and KPI aggregator."""

    def __init__(self, database_url: str | None = None, redis_url: str | None = None) -> None:
        cfg = get_settings()
        self.database_url = database_url or cfg.database_url
        self.engine, self.session_factory = create_db_session_factory(self.database_url)
        self.broadcaster = RedisBroadcaster(redis_url if redis_url is not None else cfg.redis_url)
        self.default_support_contact = f"{cfg.ops_support_email} | {cfg.ops_support_phone}"
        self._seed_brands()

    def _seed_brands(self) -> None:
        now = _utc_now()
        with self.session_factory() as session:
            for brand_name, tone in PILOT_BRANDS:
                if session.get(BrandConfigRow, brand_name) is None:
                    session.add(
                        BrandConfigRow(
                            brand=brand_name,
                            tone=tone,
                            allowed_actions_json=json.dumps(DEFAULT_ALLOWED_ACTIONS),
                            languages_json=json.dumps(DEFAULT_LANGUAGES),
                            support_contact=self.default_support_contact,
                            voice_fallback_enabled=True,
                            updated_at=now,
                        )
                    )
            session.commit()

    # ------------------------------------------------------------------
    # Append-only Audit Timeline
    # ------------------------------------------------------------------
    def append_event(
        self,
        *,
        awb: str,
        event_type: str,
        conversation_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AuditEventRecord:
        now = _utc_now()
        safe_payload = _redact_api_keys(payload or {})
        row = AuditEventRow(
            awb=awb,
            conversation_id=conversation_id,
            event_type=event_type,
            payload_json=json.dumps(safe_payload, ensure_ascii=False),
            created_at=now,
        )
        with self.session_factory() as session:
            session.add(row)
            session.commit()
            session.refresh(row)

        record = AuditEventRecord(
            id=row.id,
            awb=row.awb,
            conversation_id=row.conversation_id,
            event_type=row.event_type,
            payload=safe_payload,
            created_at=row.created_at,
        )
        self.broadcaster.publish({"type": "audit_event", "event": record.model_dump()})
        return record

    def get_timeline_by_awb(self, awb: str) -> list[AuditEventRecord]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(AuditEventRow).where(AuditEventRow.awb == awb).order_by(AuditEventRow.id.asc())
            ).all()
            return [
                AuditEventRecord(
                    id=r.id,
                    awb=r.awb,
                    conversation_id=r.conversation_id,
                    event_type=r.event_type,
                    payload=json.loads(r.payload_json or "{}"),
                    created_at=r.created_at,
                )
                for r in rows
            ]

    def get_timeline_by_conversation(self, conversation_id: str) -> list[AuditEventRecord]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(AuditEventRow)
                .where(AuditEventRow.conversation_id == conversation_id)
                .order_by(AuditEventRow.id.asc())
            ).all()
            return [
                AuditEventRecord(
                    id=r.id,
                    awb=r.awb,
                    conversation_id=r.conversation_id,
                    event_type=r.event_type,
                    payload=json.loads(r.payload_json or "{}"),
                    created_at=r.created_at,
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Brand Configurations
    # ------------------------------------------------------------------
    def _row_to_brand(self, row: BrandConfigRow) -> BrandConfigModel:
        return BrandConfigModel(
            brand=row.brand,
            tone=row.tone,
            allowed_actions=json.loads(row.allowed_actions_json or "[]"),
            languages=json.loads(row.languages_json or "[]"),
            support_contact=row.support_contact,
            voice_fallback_enabled=row.voice_fallback_enabled,
        )

    def list_brands(self) -> list[BrandConfigModel]:
        with self.session_factory() as session:
            rows = session.scalars(select(BrandConfigRow).order_by(BrandConfigRow.brand.asc())).all()
            return [self._row_to_brand(r) for r in rows]

    def get_brand_config(self, brand: str) -> BrandConfigModel:
        with self.session_factory() as session:
            row = session.get(BrandConfigRow, brand)
            if row is not None:
                return self._row_to_brand(row)
        return BrandConfigModel(brand=brand, support_contact=self.default_support_contact)

    def upsert_brand_config(self, cfg: BrandConfigModel) -> BrandConfigModel:
        now = _utc_now()
        with self.session_factory() as session:
            row = session.get(BrandConfigRow, cfg.brand)
            if row is None:
                row = BrandConfigRow(
                    brand=cfg.brand,
                    tone=cfg.tone,
                    allowed_actions_json=json.dumps(cfg.allowed_actions),
                    languages_json=json.dumps(cfg.languages),
                    support_contact=cfg.support_contact,
                    voice_fallback_enabled=cfg.voice_fallback_enabled,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.tone = cfg.tone
                row.allowed_actions_json = json.dumps(cfg.allowed_actions)
                row.languages_json = json.dumps(cfg.languages)
                row.support_contact = cfg.support_contact
                row.voice_fallback_enabled = cfg.voice_fallback_enabled
                row.updated_at = now
            session.commit()
            return self._row_to_brand(row)

    # ------------------------------------------------------------------
    # Conversation State Persistence
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_dict(row: ConversationRow, *, include_secrets: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "conversation_id": row.conversation_id,
            "awb": row.awb,
            "ndr_id": row.ndr_id,
            "brand": row.brand,
            "reason_code": row.reason_code,
            "courier_remark": row.courier_remark,
            "attempt_no": row.attempt_no,
            "language": row.language,
            "city": row.city,
            "cod_amount": row.cod_amount,
            "payment_mode": row.payment_mode,
            "items": json.loads(row.items_json or "[]"),
            "customer_name": row.customer_name,
            "status": row.status,
            "outcome_action": row.outcome_action,
            "pending_action": json.loads(row.pending_action_json) if row.pending_action_json else None,
            "address_draft": json.loads(row.address_draft_json or "{}"),
            "messages": json.loads(row.messages_json or "[]"),
            "original_pincode": row.original_pincode,
            "reminder_count": row.reminder_count,
            "voice_fallback_triggered": row.voice_fallback_triggered,
            "human_takeover": row.human_takeover,
            "human_agent_name": row.human_agent_name,
            "opted_out": row.opted_out,
            "tms_write_verified": row.tms_write_verified,
            "tms_idempotency_key": row.tms_idempotency_key,
            "payment_link": row.payment_link,
            "llm_input_tokens": row.llm_input_tokens,
            "llm_output_tokens": row.llm_output_tokens,
            "outbound_messages": row.outbound_messages,
            "voice_fallback_calls": row.voice_fallback_calls,
            "cost_inr": round(row.cost_inr, 4),
            "attempted_at": row.attempted_at,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "resolved_at": row.resolved_at,
        }
        if include_secrets:
            data["pii_vault"] = json.loads(row.pii_vault_json or "{}")
            data["tms_api_key_ref"] = row.tms_api_key_ref
        return data

    def upsert_conversation(self, state: dict[str, Any]) -> dict[str, Any]:
        now = _utc_now()
        cid = state["conversation_id"]
        with self.session_factory() as session:
            row = session.get(ConversationRow, cid)
            is_new = row is None
            if row is None:
                row = ConversationRow(
                    conversation_id=cid,
                    awb=state["awb"],
                    ndr_id=state["ndr_id"],
                    brand=state["brand"],
                    reason_code=state["reason_code"],
                    created_at=state.get("created_at") or now,
                    updated_at=now,
                )
                session.add(row)

            row.courier_remark = state.get("courier_remark", row.courier_remark or "")
            row.attempt_no = int(state.get("attempt_no", row.attempt_no or 1))
            row.language = state.get("language", row.language or "en")
            row.city = state.get("city", row.city or "")
            row.cod_amount = float(state.get("cod_amount", row.cod_amount or 0.0))
            row.payment_mode = state.get("payment_mode", row.payment_mode or "COD")
            if "items" in state:
                row.items_json = json.dumps(state["items"], ensure_ascii=False)
            row.customer_name = state.get("customer_name", row.customer_name or "Customer")
            row.status = state.get("status", row.status or "open")
            row.outcome_action = state.get("outcome_action", row.outcome_action)
            if "pending_action" in state:
                row.pending_action_json = (
                    json.dumps(state["pending_action"], ensure_ascii=False) if state["pending_action"] else None
                )
            if "address_draft" in state:
                row.address_draft_json = json.dumps(state["address_draft"] or {}, ensure_ascii=False)
            if "pii_vault" in state:
                row.pii_vault_json = json.dumps(state["pii_vault"] or {}, ensure_ascii=False)
            if "messages" in state:
                row.messages_json = json.dumps(state["messages"] or [], ensure_ascii=False)
            row.original_pincode = state.get("original_pincode", row.original_pincode or "")
            row.reminder_count = int(state.get("reminder_count", row.reminder_count or 0))
            row.voice_fallback_triggered = bool(state.get("voice_fallback_triggered", row.voice_fallback_triggered))
            row.human_takeover = bool(state.get("human_takeover", row.human_takeover))
            row.human_agent_name = state.get("human_agent_name", row.human_agent_name)
            row.opted_out = bool(state.get("opted_out", row.opted_out))
            row.tms_write_verified = bool(state.get("tms_write_verified", row.tms_write_verified))
            row.tms_idempotency_key = state.get("tms_idempotency_key", row.tms_idempotency_key)
            row.payment_link = state.get("payment_link", row.payment_link)
            if "tms_api_key_ref" in state and state["tms_api_key_ref"]:
                row.tms_api_key_ref = state["tms_api_key_ref"]
            row.llm_input_tokens = int(state.get("llm_input_tokens", row.llm_input_tokens or 0))
            row.llm_output_tokens = int(state.get("llm_output_tokens", row.llm_output_tokens or 0))
            row.outbound_messages = int(state.get("outbound_messages", row.outbound_messages or 0))
            row.voice_fallback_calls = int(state.get("voice_fallback_calls", row.voice_fallback_calls or 0))
            row.cost_inr = float(state.get("cost_inr", row.cost_inr or 0.0))
            row.attempted_at = state.get("attempted_at", row.attempted_at or now)
            row.resolved_at = state.get("resolved_at", row.resolved_at)
            row.updated_at = now
            session.commit()
            session.refresh(row)

            public = self._row_to_dict(row, include_secrets=False)
        self.broadcaster.publish({"type": "conversation_updated", "is_new": is_new, "conversation": public})
        return public

    def get_conversation(self, conversation_id: str, *, include_secrets: bool = False) -> dict[str, Any] | None:
        with self.session_factory() as session:
            row = session.get(ConversationRow, conversation_id)
            if row is None:
                return None
            return self._row_to_dict(row, include_secrets=include_secrets)

    def get_conversation_by_awb(self, awb: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            row = session.scalar(
                select(ConversationRow)
                .where(ConversationRow.awb == awb)
                .order_by(desc(ConversationRow.created_at))
                .limit(1)
            )
            return self._row_to_dict(row, include_secrets=False) if row else None

    def list_conversations(
        self,
        *,
        status: str | None = None,
        reason_code: str | None = None,
        language: str | None = None,
        brand: str | None = None,
        q: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            stmt = select(ConversationRow)
            if status:
                stmt = stmt.where(ConversationRow.status == status)
            if reason_code:
                stmt = stmt.where(ConversationRow.reason_code == reason_code)
            if language:
                stmt = stmt.where(ConversationRow.language == language)
            if brand:
                stmt = stmt.where(ConversationRow.brand == brand)
            # Prioritize Attempt #2 (highest RTO urgency, ~50.8% of pilot NDRs)
            stmt = stmt.order_by(desc(ConversationRow.attempt_no), desc(ConversationRow.updated_at)).limit(min(max(limit, 1), 500))
            rows = session.scalars(stmt).all()
            results = [self._row_to_dict(r, include_secrets=False) for r in rows]

        if q:
            ql = q.strip().lower()
            results = [
                r for r in results
                if ql in r["awb"].lower()
                or ql in r["conversation_id"].lower()
                or ql in r["customer_name"].lower()
                or ql in r["brand"].lower()
                or ql in r["city"].lower()
            ]
        return results

    def set_human_takeover(
        self,
        conversation_id: str,
        *,
        enabled: bool,
        agent_name: str = "ops_agent",
        reason: str = "",
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            row = session.get(ConversationRow, conversation_id)
            if row is None:
                return None
            row.human_takeover = enabled
            row.human_agent_name = agent_name if enabled else None
            if enabled and row.status not in {"opted_out", "resolved", "closed_politely"}:
                row.status = "human_takeover"
            elif not enabled and row.status == "human_takeover":
                row.status = "open"
            row.updated_at = _utc_now()
            session.commit()
            session.refresh(row)
            public = self._row_to_dict(row, include_secrets=False)

        self.append_event(
            awb=public["awb"],
            conversation_id=conversation_id,
            event_type="human_takeover",
            payload={"enabled": enabled, "agent_name": agent_name, "reason": reason},
        )
        self.broadcaster.publish({"type": "conversation_updated", "conversation": public})
        return public

    # ------------------------------------------------------------------
    # Live KPI Aggregation (including ₹ cost per rescued shipment)
    # ------------------------------------------------------------------
    def compute_kpis(self) -> OpsKPIs:
        cfg = get_settings()
        with self.session_factory() as session:
            rows = session.scalars(select(ConversationRow)).all()

        total = len(rows)
        contacted = sum(1 for r in rows if r.outbound_messages > 0)
        resolved_rows = [r for r in rows if r.status == "resolved"]
        resolved = len(resolved_rows)
        rescued = sum(1 for r in resolved_rows if (r.outcome_action or "") in RESCUED_ACTIONS)
        rto_count = sum(1 for r in rows if r.outcome_action == "rto")
        opted_out_count = sum(1 for r in rows if r.opted_out or r.status == "opted_out")
        escalated_count = sum(1 for r in rows if r.status == "escalated_ops")
        human_takeover_count = sum(1 for r in rows if r.human_takeover)
        voice_fallback_count = sum(1 for r in rows if r.voice_fallback_triggered)

        durations: list[float] = []
        for r in resolved_rows:
            t0 = _parse_iso(r.created_at)
            t1 = _parse_iso(r.resolved_at)
            if t0 and t1 and t1 >= t0:
                durations.append((t1 - t0).total_seconds())
        median_secs = round(statistics.median(durations), 1) if durations else None
        median_mins = round(median_secs / 60.0, 2) if median_secs is not None else None

        total_cost = round(sum(float(r.cost_inr or 0.0) for r in rows), 4)
        cost_per_rescued = round(total_cost / rescued, 2) if rescued > 0 else 0.0

        return OpsKPIs(
            total_conversations=total,
            contacted=contacted,
            resolved=resolved,
            rescued_count=rescued,
            rescued_pct=round((rescued / total) * 100.0, 1) if total > 0 else 0.0,
            rto_count=rto_count,
            rto_pct=round((rto_count / total) * 100.0, 1) if total > 0 else 0.0,
            opted_out_count=opted_out_count,
            escalated_count=escalated_count,
            human_takeover_count=human_takeover_count,
            voice_fallback_count=voice_fallback_count,
            median_time_to_resolve_seconds=median_secs,
            median_time_to_resolve_minutes=median_mins,
            total_cost_inr=round(total_cost, 2),
            cost_per_rescued_inr=cost_per_rescued,
            cost_target_inr=10.0,
        )

    def dispose(self) -> None:
        self.engine.dispose()
