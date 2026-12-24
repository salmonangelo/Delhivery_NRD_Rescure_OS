from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel

from packages.common.config import get_settings
from packages.common.schemas import CreateDemoNDRRequest
from tms_adapter.base import BaseTMSProvider, TMSAdapterError, TMSClientError
from tms_adapter.factory import create_tms_provider
from tms_adapter.poller import NDRPoller

_provider: BaseTMSProvider | None = None


def get_provider() -> BaseTMSProvider:
    global _provider
    if _provider is None:
        _provider = create_tms_provider(get_settings())
    return _provider


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_provider()
    yield
    if _provider is not None:
        await _provider.close()


app = FastAPI(title="Dellivery TMS Adapter Service", version="1.0.0", lifespan=lifespan)


class ReattemptBody(BaseModel):
    ndr_id: str
    date: str
    slot: str
    note: str = ""


class AddressBody(BaseModel):
    ndr_id: str
    line1: str
    landmark: str
    city: str
    pincode: str


class PrepaidBody(BaseModel):
    ndr_id: str


class RTOBody(BaseModel):
    ndr_id: str
    reason: str = "Customer refused order"


class OptOutBody(BaseModel):
    ndr_id: str


def _key_from_header(x_tms_api_key: str | None) -> str | None:
    return x_tms_api_key.strip() if x_tms_api_key else None


@app.get("/health")
async def health() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "ok",
        "service": "tms-adapter",
        "provider": cfg.tms_provider,
        "rate_limit_per_min": cfg.tms_rate_limit_per_min,
    }


@app.get("/v1/ndr")
async def list_ndr(
    status: str = Query(default="open"),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=50),
    awb: str | None = Query(default=None),
    x_tms_api_key: str | None = Header(default=None),
):
    provider = get_provider()
    key = _key_from_header(x_tms_api_key)
    try:
        if awb:
            event = await provider.get_ndr_by_awb(awb, api_key=key)
            if event is None:
                raise HTTPException(status_code=404, detail=f"NDR not found for AWB {awb}")
            return {"data": [event.model_dump()], "page": 1, "per_page": 1, "total": 1, "next_page": None}
        res = await provider.list_open_ndrs(page=page, per_page=per_page, status=status, api_key=key)
        return {**res, "data": [e.model_dump() for e in res["data"]]}
    except TMSClientError as exc:
        raise HTTPException(status_code=exc.status_code or 400, detail=str(exc)) from exc
    except TMSAdapterError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.post("/v1/ndr/poll")
async def poll_ndrs(
    max_pages: int | None = Query(default=1, ge=1, le=50),
    x_tms_api_key: str | None = Header(default=None),
):
    poller = NDRPoller(get_provider(), per_page=50)
    try:
        events = await poller.poll_open_ndrs(max_pages=max_pages, api_key=_key_from_header(x_tms_api_key))
        return {"count": len(events), "data": [e.model_dump() for e in events]}
    except TMSAdapterError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.get("/v1/shipments/{awb}")
async def get_shipment(awb: str, x_tms_api_key: str | None = Header(default=None)):
    try:
        shipment = await get_provider().get_shipment(awb, api_key=_key_from_header(x_tms_api_key))
        return shipment.model_dump()
    except TMSClientError as exc:
        raise HTTPException(status_code=exc.status_code or 404, detail=str(exc)) from exc
    except TMSAdapterError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.get("/v1/pincodes/{pincode}")
async def check_pincode(pincode: str, x_tms_api_key: str | None = Header(default=None)):
    try:
        res = await get_provider().check_pincode(pincode, api_key=_key_from_header(x_tms_api_key))
        return res.model_dump()
    except TMSAdapterError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.post("/v1/shipments/{awb}/reattempt")
async def reattempt(awb: str, body: ReattemptBody, x_tms_api_key: str | None = Header(default=None)):
    res = await get_provider().schedule_reattempt(
        awb, body.ndr_id, body.date, body.slot, body.note, api_key=_key_from_header(x_tms_api_key)
    )
    return res.model_dump()


@app.post("/v1/shipments/{awb}/address")
async def address_update(awb: str, body: AddressBody, x_tms_api_key: str | None = Header(default=None)):
    res = await get_provider().update_address(
        awb, body.ndr_id, body.line1, body.landmark, body.city, body.pincode, api_key=_key_from_header(x_tms_api_key)
    )
    return res.model_dump()


@app.post("/v1/shipments/{awb}/payment-mode")
async def switch_prepaid(awb: str, body: PrepaidBody, x_tms_api_key: str | None = Header(default=None)):
    res = await get_provider().switch_to_prepaid(awb, body.ndr_id, api_key=_key_from_header(x_tms_api_key))
    return res.model_dump()


@app.post("/v1/shipments/{awb}/rto")
async def confirm_rto(awb: str, body: RTOBody, x_tms_api_key: str | None = Header(default=None)):
    res = await get_provider().confirm_rto(awb, body.ndr_id, body.reason, api_key=_key_from_header(x_tms_api_key))
    return res.model_dump()


@app.post("/v1/shipments/{awb}/opt-out")
async def opt_out(awb: str, body: OptOutBody, x_tms_api_key: str | None = Header(default=None)):
    res = await get_provider().opt_out(awb, body.ndr_id, api_key=_key_from_header(x_tms_api_key))
    return res.model_dump()


@app.post("/v1/sandbox/ndr")
async def create_demo_ndr(body: CreateDemoNDRRequest, x_tms_api_key: str | None = Header(default=None)):
    key = body.tms_api_key or _key_from_header(x_tms_api_key)
    try:
        event = await get_provider().create_sandbox_ndr(
            body.reason_code, body.language, body.customer_name, api_key=key
        )
        return event.model_dump()
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except TMSAdapterError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
