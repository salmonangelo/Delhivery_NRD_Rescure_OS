from __future__ import annotations

from sqlalchemy import Boolean, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ops_audit.db import Base


class ConversationRow(Base):
    __tablename__ = "conversations"

    conversation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    ndr_id: Mapped[str] = mapped_column(String(64), index=True)
    brand: Mapped[str] = mapped_column(String(100), index=True)
    reason_code: Mapped[str] = mapped_column(String(64), index=True)
    courier_remark: Mapped[str] = mapped_column(Text, default="")
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    language: Mapped[str] = mapped_column(String(24), index=True, default="en")
    city: Mapped[str] = mapped_column(String(64), default="")
    cod_amount: Mapped[float] = mapped_column(Float, default=0.0)
    payment_mode: Mapped[str] = mapped_column(String(32), default="COD")
    items_json: Mapped[str] = mapped_column(Text, default="[]")
    customer_name: Mapped[str] = mapped_column(String(120), default="Customer")
    status: Mapped[str] = mapped_column(String(40), index=True, default="open")
    outcome_action: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)

    # Conversation state (PII vault stored only internally, never exposed in public Ops list/eval APIs)
    pending_action_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    address_draft_json: Mapped[str] = mapped_column(Text, default="{}")
    pii_vault_json: Mapped[str] = mapped_column(Text, default="{}")
    messages_json: Mapped[str] = mapped_column(Text, default="[]")
    original_pincode: Mapped[str] = mapped_column(String(16), default="")

    # Control flags
    reminder_count: Mapped[int] = mapped_column(Integer, default=0)
    voice_fallback_triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    human_takeover: Mapped[bool] = mapped_column(Boolean, default=False)
    human_agent_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)

    # TMS write state
    tms_write_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    tms_idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payment_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Kept strictly server-side so multi-tenant eval keys stay bound per conversation (never returned in API!)
    tms_api_key_ref: Mapped[str | None] = mapped_column(String(160), nullable=True)

    # Cost telemetry
    llm_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    llm_output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    outbound_messages: Mapped[int] = mapped_column(Integer, default=0)
    voice_fallback_calls: Mapped[int] = mapped_column(Integer, default=0)
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0)

    # Timestamps (ISO UTC)
    attempted_at: Mapped[str] = mapped_column(String(40), default="")
    created_at: Mapped[str] = mapped_column(String(40), index=True)
    updated_at: Mapped[str] = mapped_column(String(40))
    resolved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class AuditEventRow(Base):
    """Append-only event log per AWB."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class BrandConfigRow(Base):
    __tablename__ = "brand_configs"

    brand: Mapped[str] = mapped_column(String(100), primary_key=True)
    tone: Mapped[str] = mapped_column(String(40), default="warm_concise")
    allowed_actions_json: Mapped[str] = mapped_column(Text, default='["reattempt","address_update","prepaid","rto"]')
    languages_json: Mapped[str] = mapped_column(Text, default='["en","hinglish","hi","ta"]')
    support_contact: Mapped[str] = mapped_column(String(180), default="ops@dellivery.example | +91-124-400-0100")
    voice_fallback_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[str] = mapped_column(String(40))
