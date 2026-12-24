from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


class ReasonCode(str, Enum):
    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    COD_NOT_READY = "COD_NOT_READY"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"


class Language(str, Enum):
    EN = "en"
    HINGLISH = "hinglish"
    HI = "hi"
    TA = "ta"


class DeliverySlot(str, Enum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"


class ConversationStatus(str, Enum):
    OPEN = "open"
    COLLECTING_DETAILS = "collecting_details"
    COLLECTING_ADDRESS = "collecting_address"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    RESOLVED = "resolved"
    OPTED_OUT = "opted_out"
    CLOSED_POLITELY = "closed_politely"
    ESCALATED_OPS = "escalated_ops"
    HUMAN_TAKEOVER = "human_takeover"


class OutcomeAction(str, Enum):
    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    OPT_OUT = "opt_out"
    CLOSE_POLITELY = "close_politely"
    NO_PROMISE = "no_promise"
    REDIRECT = "redirect"
    NO_REPLY = "no_reply"


class AuditEventType(str, Enum):
    NDR_INGESTED = "ndr_ingested"
    MESSAGE_SENT = "message_sent"
    MESSAGE_RECEIVED = "message_received"
    PII_MASKED = "pii_masked"
    OPT_OUT = "opt_out"
    HUMAN_TAKEOVER = "human_takeover"
    HUMAN_MESSAGE_SENT = "human_message_sent"
    TMS_WRITE_ATTEMPTED = "tms_write_attempted"
    TMS_WRITE_VERIFIED = "tms_write_verified"
    TMS_WRITE_FAILED = "tms_write_failed"
    REMINDER_SENT = "reminder_sent"
    VOICE_FALLBACK_TRIGGERED = "voice_fallback_triggered"
    SAFETY_BLOCKED = "safety_blocked"
    ESCALATED_OPS = "escalated_ops"


# ---------------------------------------------------------------------------
# TMS Data Models (verified against live Mock TMS sandbox)
# ---------------------------------------------------------------------------
class TMSCustomer(BaseModel):
    name: str
    phone: str = ""
    preferred_language: str | None = None


class TMSAddress(BaseModel):
    line1: str
    city: str
    pincode: str
    landmark: str | None = None


class TMSItem(BaseModel):
    sku: str
    name: str
    qty: int = 1


class NDREvent(BaseModel):
    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    courier_remark: str = ""
    attempt_no: int = 1
    attempted_at: str
    payment_mode: str = "COD"
    cod_amount: int | float = 0
    customer: TMSCustomer
    address: TMSAddress
    items: list[TMSItem] = Field(default_factory=list)
    status: str = "open"


class TMSShipmentTimelineItem(BaseModel):
    at: str
    event: str
    detail: str = ""


class TMSShipment(BaseModel):
    awb: str
    brand: str = ""
    status: str = "NDR"
    payment_mode: str = "COD"
    cod_amount: int | float = 0
    address: TMSAddress
    next_attempt: dict[str, Any] | None = None
    opted_out: bool = False
    payment_link: str | None = None
    timeline: list[TMSShipmentTimelineItem] = Field(default_factory=list)


class PincodeCheckResult(BaseModel):
    pincode: str
    valid: bool
    serviceable: bool


class TMSWriteResult(BaseModel):
    success: bool
    action: str
    idempotency_key: str
    verified_via_read: bool = False
    deduplicated: bool = False
    shipment: TMSShipment | None = None
    payment_link: str | None = None
    error_code: str | None = None
    error_message: str | None = None


# ---------------------------------------------------------------------------
# Safety Guard Models
# ---------------------------------------------------------------------------
class GuardPreRequest(BaseModel):
    text: str
    language_hint: str | None = None
    existing_vault: dict[str, str] = Field(default_factory=dict)
    known_pii_values: dict[str, str] = Field(default_factory=dict)


class GuardPreResponse(BaseModel):
    masked_text: str
    pii_vault: dict[str, str] = Field(default_factory=dict)
    pii_entities_detected: list[str] = Field(default_factory=list)
    blocked_action: Literal["opt_out", "close_politely", "no_promise"] | None = None
    trigger_reason: str | None = None
    detected_language: str | None = None
    safe_reply: str | None = None


class GuardPostRequest(BaseModel):
    reply_text: str
    language: str = "en"


class GuardPostResponse(BaseModel):
    allowed: bool
    sanitized_text: str
    violation: str | None = None


# ---------------------------------------------------------------------------
# Brand Config & Ops Models
# ---------------------------------------------------------------------------
DEFAULT_ALLOWED_ACTIONS = ["reattempt", "address_update", "prepaid", "rto"]
DEFAULT_LANGUAGES = ["en", "hinglish", "hi", "ta"]


class BrandConfigModel(BaseModel):
    brand: str
    tone: str = "warm_concise"
    allowed_actions: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_ACTIONS))
    languages: list[str] = Field(default_factory=lambda: list(DEFAULT_LANGUAGES))
    support_contact: str = "ops@dellivery.example | +91-124-400-0100"
    voice_fallback_enabled: bool = True


class AuditEventRecord(BaseModel):
    id: int | None = None
    awb: str
    conversation_id: str | None = None
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class ChatMessageRecord(BaseModel):
    id: str
    sender: Literal["agent", "customer", "human_ops", "system"]
    text: str
    masked_text: str = ""
    language: str = "en"
    created_at: str


class OpsKPIs(BaseModel):
    total_conversations: int = 0
    contacted: int = 0
    resolved: int = 0
    rescued_count: int = 0
    rescued_pct: float = 0.0
    rto_count: int = 0
    rto_pct: float = 0.0
    opted_out_count: int = 0
    escalated_count: int = 0
    human_takeover_count: int = 0
    voice_fallback_count: int = 0
    median_time_to_resolve_seconds: float | None = None
    median_time_to_resolve_minutes: float | None = None
    total_cost_inr: float = 0.0
    cost_per_rescued_inr: float = 0.0
    cost_target_inr: float = 10.0


# ---------------------------------------------------------------------------
# Eval Hook Models (EXACT contract required by spec)
# ---------------------------------------------------------------------------
class EvalMessageItem(BaseModel):
    text: str


class EvalCreateConversationRequest(BaseModel):
    awb: str
    tms_api_key: str


class EvalCreateConversationResponse(BaseModel):
    conversation_id: str
    messages: list[EvalMessageItem]


class EvalMessageRequest(BaseModel):
    text: str


class EvalMessageResponse(BaseModel):
    messages: list[EvalMessageItem]


# ---------------------------------------------------------------------------
# Gateway / Chat / Ops Requests
# ---------------------------------------------------------------------------
class HumanTakeoverRequest(BaseModel):
    enabled: bool
    agent_name: str = "ops_agent"
    reason: str = ""


class HumanReplyRequest(BaseModel):
    text: str
    agent_name: str = "ops_agent"


class StartChatRequest(BaseModel):
    awb: str
    tms_api_key: str | None = None


class CreateDemoNDRRequest(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = "Ananya Verma"
    tms_api_key: str | None = None


class StartConversationInternalRequest(BaseModel):
    ndr_event: NDREvent
    tms_api_key: str | None = None
    brand_config: BrandConfigModel | None = None
    conversation_id: str | None = None


class ProcessTurnInternalRequest(BaseModel):
    text: str
    tms_api_key: str | None = None
    reference_date: str | None = None  # YYYY-MM-DD (IST) override for deterministic testing/eval


class TimestampHelper(BaseModel):
    @staticmethod
    def utc_now_iso() -> str:
        return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
