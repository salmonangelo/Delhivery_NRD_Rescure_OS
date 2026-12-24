from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from ops_audit.service import OpsAuditService
from packages.common.schemas import BrandConfigModel, HumanTakeoverRequest

app = FastAPI(title="Dellivery Ops & Audit Service", version="1.0.0")
_service: OpsAuditService | None = None


def get_service() -> OpsAuditService:
    global _service
    if _service is None:
        _service = OpsAuditService()
    return _service


class AppendEventBody(BaseModel):
    awb: str
    event_type: str
    conversation_id: str | None = None
    payload: dict[str, Any] = {}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "ops-audit"}


@app.post("/v1/audit/events")
async def append_event(body: AppendEventBody):
    rec = get_service().append_event(
        awb=body.awb,
        conversation_id=body.conversation_id,
        event_type=body.event_type,
        payload=body.payload,
    )
    return rec.model_dump()


@app.get("/v1/audit/awb/{awb}")
async def timeline_by_awb(awb: str):
    return {"awb": awb, "events": [e.model_dump() for e in get_service().get_timeline_by_awb(awb)]}


@app.get("/v1/audit/conversations/{conversation_id}")
async def timeline_by_conversation(conversation_id: str):
    return {
        "conversation_id": conversation_id,
        "events": [e.model_dump() for e in get_service().get_timeline_by_conversation(conversation_id)],
    }


@app.put("/v1/conversations/{conversation_id}")
async def upsert_conversation(conversation_id: str, body: dict[str, Any]):
    body["conversation_id"] = conversation_id
    return get_service().upsert_conversation(body)


@app.get("/v1/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, include_secrets: bool = Query(default=False)):
    conv = get_service().get_conversation(conversation_id, include_secrets=include_secrets)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@app.get("/v1/conversations")
async def list_conversations(
    status: str | None = None,
    reason_code: str | None = None,
    language: str | None = None,
    brand: str | None = None,
    q: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
):
    return {
        "data": get_service().list_conversations(
            status=status, reason_code=reason_code, language=language, brand=brand, q=q, limit=limit
        )
    }


@app.post("/v1/conversations/{conversation_id}/takeover")
async def toggle_takeover(conversation_id: str, body: HumanTakeoverRequest):
    conv = get_service().set_human_takeover(
        conversation_id, enabled=body.enabled, agent_name=body.agent_name, reason=body.reason
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@app.get("/v1/brands")
async def list_brands():
    return {"data": [b.model_dump() for b in get_service().list_brands()]}


@app.get("/v1/brands/{brand}")
async def get_brand(brand: str):
    return get_service().get_brand_config(brand).model_dump()


@app.put("/v1/brands/{brand}")
async def put_brand(brand: str, body: BrandConfigModel):
    body.brand = brand
    return get_service().upsert_brand_config(body).model_dump()


@app.get("/v1/kpis")
async def get_kpis():
    return get_service().compute_kpis().model_dump()
