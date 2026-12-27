from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from api_gateway.adapters import BackendHub
from api_gateway.ws import OpsWebSocketManager
from packages.common.config import get_settings
from packages.common.schemas import (
    BrandConfigModel,
    CreateDemoNDRRequest,
    EvalCreateConversationRequest,
    EvalCreateConversationResponse,
    EvalMessageItem,
    EvalMessageRequest,
    EvalMessageResponse,
    HumanReplyRequest,
    HumanTakeoverRequest,
    NDREvent,
    StartChatRequest,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

ws_manager = OpsWebSocketManager()
_hub: BackendHub | None = None


def get_hub() -> BackendHub:
    global _hub
    if _hub is None:
        _hub = BackendHub(get_settings())
    return _hub


def set_hub(hub: BackendHub | None) -> None:
    global _hub
    _hub = hub


async def _poll_and_start_open_ndrs(max_pages: int = 1, limit_start: int = 10, api_key: str | None = None) -> tuple[int, list[dict[str, Any]]]:
    hub = get_hub()
    events = await hub.poll_open_ndrs(max_pages=max_pages, api_key=api_key)
    started: list[dict[str, Any]] = []
    existing_awbs = {c["awb"] for c in await hub.list_conversations()}
    for ev in events:
        if len(started) >= limit_start:
            break
        if ev.awb in existing_awbs:
            continue
        conv, _ = await hub.start_conversation(ndr_event=ev, tms_api_key=api_key)
        started.append(_sanitize_conv_for_ops(conv))
        existing_awbs.add(ev.awb)
        await _broadcast_update(conv, "conversation_created")
    return len(events), started


async def _background_poll_loop(interval_seconds: int) -> None:
    while True:
        s = get_settings()
        if s.tms_api_key:
            try:
                polled, started = await _poll_and_start_open_ndrs(max_pages=1, limit_start=10, api_key=s.tms_api_key)
                if started:
                    logger.info("Auto-polled %d open NDRs, started %d conversation(s)", polled, len(started))
            except Exception as exc:
                logger.warning("Background TMS poll skipped/failed: %s", exc)
        if not s.tms_poll_enabled:
            return
        await asyncio.sleep(max(15, interval_seconds))


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_hub()
    s = get_settings()
    poll_task: asyncio.Task[None] | None = None
    if s.tms_api_key:
        # Always run an initial poll on startup so /ops opens populated; loop only when TMS_POLL_ENABLED=true
        poll_task = asyncio.create_task(_background_poll_loop(s.tms_poll_interval_seconds))
    yield
    if poll_task is not None and not poll_task.done():
        poll_task.cancel()
    if _hub is not None:
        await _hub.close()


cfg = get_settings()
app = FastAPI(
    title="Dellivery NDR Rescue — API Gateway",
    version="1.0.0",
    description="Single public BFF entry point with CORS, WebSocket (/ws/ops), and ENABLE_EVAL_HOOKS-gated eval API.",
    lifespan=lifespan,
)

_allow_wildcard_cors = "*" in cfg.cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _allow_wildcard_cors else cfg.cors_origins,
    # Never combine wildcard "*" with allow_credentials=True
    allow_credentials=not _allow_wildcard_cors,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _sanitize_conv_for_ops(conv: dict[str, Any]) -> dict[str, Any]:
    """Strip raw unmasked message text from /api/ops/* and /ws/ops payloads."""
    sanitized = dict(conv)
    clean_msgs = []
    for m in conv.get("messages") or []:
        masked = m.get("masked_text") or m.get("text", "")
        clean_msgs.append(
            {
                "id": m.get("id", ""),
                "sender": m.get("sender", "system"),
                "text": masked,
                "masked_text": masked,
                "pii_redacted": bool(m.get("masked_text") and m.get("masked_text") != m.get("text")),
                "language": m.get("language", conv.get("language", "en")),
                "created_at": m.get("created_at", ""),
            }
        )
    sanitized["messages"] = clean_msgs
    return sanitized


async def _broadcast_update(conversation: dict[str, Any], event_type: str = "conversation_updated") -> None:
    kpis = await get_hub().get_kpis()
    await ws_manager.broadcast(
        {
            "type": event_type,
            "conversation": _sanitize_conv_for_ops(conversation),
            "kpis": kpis.model_dump(),
        }
    )


def _require_eval_enabled() -> None:
    if not get_settings().enable_eval_hooks:
        raise HTTPException(status_code=404, detail="Eval hooks are disabled")


@app.get("/health")
async def health() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "service": "api-gateway",
        "mode": "remote_microservices" if s.use_remote_services else "in_process",
        "eval_hooks_enabled": s.enable_eval_hooks,
        "ws_clients": ws_manager.active_count,
    }


# ---------------------------------------------------------------------------
# WebSocket: Live Ops Console Stream
# ---------------------------------------------------------------------------
@app.websocket("/ws/ops")
async def ws_ops(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        kpis = await get_hub().get_kpis()
        await websocket.send_json({"type": "snapshot", "kpis": kpis.model_dump()})
        while True:
            # Keep connection alive; ignore client pings gracefully
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


# ---------------------------------------------------------------------------
# EXACT AUTOMATED EVAL HOOKS (gated by ENABLE_EVAL_HOOKS=true)
# ---------------------------------------------------------------------------
@app.post("/api/eval/conversations", response_model=EvalCreateConversationResponse)
async def eval_create_conversation(body: EvalCreateConversationRequest):
    _require_eval_enabled()
    hub = get_hub()
    try:
        ndr_event = await hub.get_ndr_by_awb(body.awb, api_key=body.tms_api_key)
    except Exception as exc:
        logger.error("Eval TMS lookup failed for AWB %s: %s", body.awb, exc)
        raise HTTPException(status_code=502, detail=f"Failed to read NDR from TMS: {exc}") from exc

    if ndr_event is None:
        raise HTTPException(status_code=404, detail=f"NDR not found for AWB {body.awb}")

    conv, messages = await hub.start_conversation(ndr_event=ndr_event, tms_api_key=body.tms_api_key)
    await _broadcast_update(conv, "conversation_created")
    return EvalCreateConversationResponse(
        conversation_id=conv["conversation_id"],
        messages=[EvalMessageItem(text=m["text"]) for m in messages],
    )


@app.post("/api/eval/conversations/{conversation_id}/messages", response_model=EvalMessageResponse)
async def eval_send_message(conversation_id: str, body: EvalMessageRequest):
    _require_eval_enabled()
    hub = get_hub()
    try:
        conv, messages = await hub.process_customer_message(conversation_id=conversation_id, text=body.text)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found") from exc
    await _broadcast_update(conv, "conversation_updated")
    return EvalMessageResponse(messages=[EvalMessageItem(text=m["text"]) for m in messages])


# ---------------------------------------------------------------------------
# Customer Chat Simulator API (/chat/[conversationId])
# ---------------------------------------------------------------------------
@app.post("/api/chat/start")
async def chat_start(body: StartChatRequest):
    hub = get_hub()
    api_key = body.tms_api_key or get_settings().tms_api_key or None
    ndr_event = await hub.get_ndr_by_awb(body.awb, api_key=api_key)
    if ndr_event is None:
        raise HTTPException(status_code=404, detail=f"NDR not found for AWB {body.awb}")
    conv, messages = await hub.start_conversation(ndr_event=ndr_event, tms_api_key=api_key)
    await _broadcast_update(conv, "conversation_created")
    return {"conversation": conv, "messages": messages}


@app.get("/api/chat/{conversation_id}")
async def chat_get(conversation_id: str):
    conv = await get_hub().get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"conversation": conv}


@app.post("/api/chat/{conversation_id}/messages")
async def chat_send(conversation_id: str, body: EvalMessageRequest):
    hub = get_hub()
    try:
        conv, messages = await hub.process_customer_message(conversation_id=conversation_id, text=body.text)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    await _broadcast_update(conv, "conversation_updated")
    return {"conversation": conv, "messages": messages}


# ---------------------------------------------------------------------------
# Live Ops Console API (/ops)
# ---------------------------------------------------------------------------
@app.get("/api/ops/kpis")
async def ops_kpis():
    return (await get_hub().get_kpis()).model_dump()


@app.get("/api/ops/conversations")
async def ops_list_conversations(
    status: str | None = Query(default=None),
    reason_code: str | None = Query(default=None),
    language: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    q: str | None = Query(default=None),
):
    items = await get_hub().list_conversations(
        status=status, reason_code=reason_code, language=language, brand=brand, q=q
    )
    return {"data": [_sanitize_conv_for_ops(c) for c in items]}


@app.get("/api/ops/conversations/{conversation_id}")
async def ops_get_conversation(conversation_id: str):
    hub = get_hub()
    conv = await hub.get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    timeline = await hub.get_timeline(conversation_id)
    return {"conversation": _sanitize_conv_for_ops(conv), "timeline": timeline}


@app.get("/api/ops/shipments/{awb}/timeline")
async def ops_awb_timeline(awb: str):
    return {"awb": awb, "timeline": await get_hub().get_timeline_by_awb(awb)}


@app.post("/api/ops/conversations/{conversation_id}/takeover")
async def ops_takeover(conversation_id: str, body: HumanTakeoverRequest):
    conv = await get_hub().set_takeover(
        conversation_id, enabled=body.enabled, agent_name=body.agent_name, reason=body.reason
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    await _broadcast_update(conv, "human_takeover")
    return {"conversation": _sanitize_conv_for_ops(conv)}


@app.post("/api/ops/conversations/{conversation_id}/reply")
async def ops_human_reply(conversation_id: str, body: HumanReplyRequest):
    try:
        conv = await get_hub().append_human_reply(conversation_id, body.text, body.agent_name)
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    await _broadcast_update(conv, "human_message_sent")
    return {"conversation": _sanitize_conv_for_ops(conv)}


@app.post("/api/ops/conversations/{conversation_id}/reminder")
async def ops_tick_reminder(conversation_id: str):
    try:
        conv, result = await get_hub().tick_reminder(conversation_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    await _broadcast_update(conv, "reminder_tick")
    return {"conversation": _sanitize_conv_for_ops(conv), "result": result}


class PollRequest(BaseModel):
    max_pages: int = 1
    limit_start: int = 5
    tms_api_key: str | None = None


@app.post("/api/ops/ingest/poll")
async def ops_poll_ndrs(body: PollRequest):
    api_key = (body.tms_api_key or get_settings().tms_api_key or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="TMS_API_KEY is not configured on the backend. Add it in Render Environment (or pass tms_api_key) to poll live TMS NDRs.",
        )
    try:
        polled, started = await _poll_and_start_open_ndrs(
            max_pages=body.max_pages,
            limit_start=body.limit_start,
            api_key=api_key,
        )
    except Exception as exc:
        logger.warning("TMS poll failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"TMS poll failed: {exc}") from exc
    return {"polled": polled, "started": len(started), "conversations": started}


@app.post("/api/ops/sandbox/demo-ndr")
async def ops_create_demo_ndr(body: CreateDemoNDRRequest):
    hub = get_hub()
    api_key = body.tms_api_key or get_settings().tms_api_key or None
    if not api_key:
        raise HTTPException(status_code=400, detail="TMS_API_KEY is not configured")
    ndr_event = await hub.create_sandbox_ndr(body.reason_code, body.language, body.customer_name, api_key=api_key)
    conv, messages = await hub.start_conversation(ndr_event=ndr_event, tms_api_key=api_key)
    await _broadcast_update(conv, "conversation_created")
    return {"ndr": ndr_event.model_dump(), "conversation": conv, "messages": messages}


@app.post("/api/ops/seed-demo")
async def ops_seed_demo():
    """Seed 5 representative multilingual NDR conversations for instant local UI preview."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    samples = [
        NDREvent(
            ndr_id="NDRDEMO001", awb="DLVDEMO10001", brand="Wakefit",
            reason_code="CUSTOMER_NOT_REACHABLE", courier_remark="Phone switched off, no answer at door",
            attempt_no=1, attempted_at=now, payment_mode="COD", cod_amount=799,
            customer={"name": "Demo Customer A", "phone": "9000000001", "preferred_language": "hinglish"},
            address={"line1": "101, Demo Residency", "city": "Mumbai", "pincode": "400013"},
            items=[{"sku": "SKU101", "name": "Pillow Set", "qty": 1}],
        ),
        NDREvent(
            ndr_id="NDRDEMO002", awb="DLVDEMO10002", brand="Bewakoof",
            reason_code="ADDRESS_ISSUE", courier_remark="Pincode mismatch",
            attempt_no=2, attempted_at=now, payment_mode="COD", cod_amount=649,
            customer={"name": "Demo Customer B", "phone": "9000000002", "preferred_language": "en"},
            address={"line1": "102, Example Towers", "city": "Bengaluru", "pincode": "560038"},
            items=[{"sku": "SKU202", "name": "Oversized Tee", "qty": 1}],
        ),
        NDREvent(
            ndr_id="NDRDEMO003", awb="DLVDEMO10003", brand="Mamaearth",
            reason_code="COD_NOT_READY", courier_remark="Customer did not have cash",
            attempt_no=1, attempted_at=now, payment_mode="COD", cod_amount=949,
            customer={"name": "Demo Customer C", "phone": "9000000003", "preferred_language": "hi"},
            address={"line1": "103, Sample Colony", "city": "Lucknow", "pincode": "226010"},
            items=[{"sku": "SKU303", "name": "Vitamin C Serum", "qty": 2}],
        ),
        NDREvent(
            ndr_id="NDRDEMO004", awb="DLVDEMO10004", brand="boAt",
            reason_code="FUTURE_DELIVERY_REQUESTED", courier_remark="Customer asked to come later",
            attempt_no=1, attempted_at=now, payment_mode="COD", cod_amount=1299,
            customer={"name": "Demo Customer D", "phone": "9000000004", "preferred_language": "ta"},
            address={"line1": "104, Test Main Rd", "city": "Chennai", "pincode": "600020"},
            items=[{"sku": "SKU404", "name": "Wireless Earbuds", "qty": 1}],
        ),
        NDREvent(
            ndr_id="NDRDEMO005", awb="DLVDEMO10005", brand="Snitch",
            reason_code="CUSTOMER_REFUSED", courier_remark="Customer says not ordered",
            attempt_no=2, attempted_at=now, payment_mode="COD", cod_amount=1149,
            customer={"name": "Demo Customer E", "phone": "9000000005", "preferred_language": "en"},
            address={"line1": "105, Placeholder Park", "city": "Delhi", "pincode": "110016"},
            items=[{"sku": "SKU505", "name": "Linen Shirt", "qty": 1}],
        ),
    ]
    hub = get_hub()
    existing_awbs = {c["awb"] for c in await hub.list_conversations()}
    created = []
    for ev in samples:
        if ev.awb in existing_awbs:
            continue
        conv, _ = await hub.start_conversation(ndr_event=ev, tms_api_key=None)
        created.append(_sanitize_conv_for_ops(conv))
        await _broadcast_update(conv, "conversation_created")
    return {"created": len(created), "conversations": created}


# ---------------------------------------------------------------------------
# Brand Config API
# ---------------------------------------------------------------------------
@app.get("/api/brands")
async def list_brands():
    return {"data": [b.model_dump() for b in await get_hub().list_brands()]}


@app.put("/api/brands/{brand}")
async def update_brand(brand: str, body: BrandConfigModel):
    body.brand = brand
    saved = await get_hub().upsert_brand(body)
    return saved.model_dump()


# ---------------------------------------------------------------------------
# TMS Webhook Receiver (supplement to 50/page polling)
# ---------------------------------------------------------------------------
@app.post("/api/webhooks/tms")
async def tms_webhook(payload: dict[str, Any]):
    event_data = payload.get("data") or payload
    try:
        ndr_event = NDREvent.model_validate(event_data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid NDR webhook payload: {exc}") from exc
    conv, _ = await get_hub().start_conversation(ndr_event=ndr_event, tms_api_key=get_settings().tms_api_key or None)
    await _broadcast_update(conv, "conversation_created")
    return {"status": "accepted", "conversation_id": conv["conversation_id"]}
