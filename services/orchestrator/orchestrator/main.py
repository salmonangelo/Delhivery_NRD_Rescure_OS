from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, HTTPException

from orchestrator.http_clients import HTTPAuditClient, HTTPGuardClient, HTTPTMSClient
from orchestrator.state_machine import ConversationOrchestrator
from packages.common.config import get_settings
from packages.common.schemas import ProcessTurnInternalRequest, StartConversationInternalRequest

_orch: ConversationOrchestrator | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    if _orch is not None:
        await _orch.parser.aclose()


app = FastAPI(title="Dellivery Orchestrator Service", version="1.0.0", lifespan=lifespan)


def get_orchestrator() -> ConversationOrchestrator:
    global _orch
    if _orch is None:
        cfg = get_settings()
        _orch = ConversationOrchestrator(
            guard=HTTPGuardClient(cfg.safety_guard_url),
            tms=HTTPTMSClient(cfg.tms_adapter_url),
            audit=HTTPAuditClient(cfg.ops_audit_url),
        )
    return _orch


@app.get("/health")
async def health() -> dict[str, str]:
    cfg = get_settings()
    return {"status": "ok", "service": "orchestrator", "llm_provider": cfg.llm_provider}


@app.post("/v1/conversations")
async def start_conversation(req: StartConversationInternalRequest):
    conv, messages = await get_orchestrator().start_conversation(
        ndr_event=req.ndr_event,
        tms_api_key=req.tms_api_key,
        brand_config=req.brand_config,
        conversation_id=req.conversation_id,
    )
    return {"conversation": conv, "messages": messages}


@app.post("/v1/conversations/{conversation_id}/messages")
async def process_message(conversation_id: str, req: ProcessTurnInternalRequest):
    ref_date = date.fromisoformat(req.reference_date) if req.reference_date else None
    try:
        conv, messages = await get_orchestrator().process_customer_message(
            conversation_id=conversation_id,
            text=req.text,
            tms_api_key=req.tms_api_key,
            reference_date=ref_date,
        )
        return {"conversation": conv, "messages": messages}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/conversations/{conversation_id}/reminder")
async def tick_reminder(conversation_id: str):
    try:
        conv, result = await get_orchestrator().tick_no_reply(conversation_id)
        return {"conversation": conv, "result": result}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
