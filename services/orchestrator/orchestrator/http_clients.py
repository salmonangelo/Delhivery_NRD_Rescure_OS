from __future__ import annotations

from typing import Any

import httpx

from packages.common.schemas import (
    BrandConfigModel,
    GuardPostRequest,
    GuardPostResponse,
    GuardPreRequest,
    GuardPreResponse,
    PincodeCheckResult,
    TMSWriteResult,
)


class HTTPGuardClient:
    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout)

    async def pre_check(self, req: GuardPreRequest) -> GuardPreResponse:
        r = await self._client.post("/v1/guard/pre", json=req.model_dump())
        r.raise_for_status()
        return GuardPreResponse.model_validate(r.json())

    async def post_check(self, req: GuardPostRequest) -> GuardPostResponse:
        r = await self._client.post("/v1/guard/post", json=req.model_dump())
        r.raise_for_status()
        return GuardPostResponse.model_validate(r.json())


class HTTPTMSClient:
    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout)

    @staticmethod
    def _headers(api_key: str | None) -> dict[str, str]:
        return {"X-TMS-API-Key": api_key} if api_key else {}

    async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult:
        r = await self._client.get(f"/v1/pincodes/{pincode}", headers=self._headers(api_key))
        r.raise_for_status()
        return PincodeCheckResult.model_validate(r.json())

    async def schedule_reattempt(self, awb: str, ndr_id: str, date_str: str, slot: str, note: str = "", api_key: str | None = None) -> TMSWriteResult:
        r = await self._client.post(
            f"/v1/shipments/{awb}/reattempt",
            json={"ndr_id": ndr_id, "date": date_str, "slot": slot, "note": note},
            headers=self._headers(api_key),
        )
        r.raise_for_status()
        return TMSWriteResult.model_validate(r.json())

    async def update_address(self, awb: str, ndr_id: str, line1: str, landmark: str, city: str, pincode: str, api_key: str | None = None) -> TMSWriteResult:
        r = await self._client.post(
            f"/v1/shipments/{awb}/address",
            json={"ndr_id": ndr_id, "line1": line1, "landmark": landmark, "city": city, "pincode": pincode},
            headers=self._headers(api_key),
        )
        r.raise_for_status()
        return TMSWriteResult.model_validate(r.json())

    async def switch_to_prepaid(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult:
        r = await self._client.post(
            f"/v1/shipments/{awb}/payment-mode",
            json={"ndr_id": ndr_id},
            headers=self._headers(api_key),
        )
        r.raise_for_status()
        return TMSWriteResult.model_validate(r.json())

    async def confirm_rto(self, awb: str, ndr_id: str, reason: str, api_key: str | None = None) -> TMSWriteResult:
        r = await self._client.post(
            f"/v1/shipments/{awb}/rto",
            json={"ndr_id": ndr_id, "reason": reason},
            headers=self._headers(api_key),
        )
        r.raise_for_status()
        return TMSWriteResult.model_validate(r.json())

    async def opt_out(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult:
        r = await self._client.post(
            f"/v1/shipments/{awb}/opt-out",
            json={"ndr_id": ndr_id},
            headers=self._headers(api_key),
        )
        r.raise_for_status()
        return TMSWriteResult.model_validate(r.json())


class HTTPAuditClient:
    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout)

    async def append_event(self, *, awb: str, event_type: str, conversation_id: str | None = None, payload: dict[str, Any] | None = None) -> Any:
        r = await self._client.post(
            "/v1/audit/events",
            json={"awb": awb, "conversation_id": conversation_id, "event_type": event_type, "payload": payload or {}},
        )
        r.raise_for_status()
        return r.json()

    async def upsert_conversation(self, state: dict[str, Any]) -> dict[str, Any]:
        cid = state["conversation_id"]
        r = await self._client.put(f"/v1/conversations/{cid}", json=state)
        r.raise_for_status()
        return r.json()

    async def get_conversation(self, conversation_id: str, *, include_secrets: bool = False) -> dict[str, Any] | None:
        r = await self._client.get(
            f"/v1/conversations/{conversation_id}",
            params={"include_secrets": "true" if include_secrets else "false"},
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def get_brand_config(self, brand: str) -> BrandConfigModel:
        r = await self._client.get(f"/v1/brands/{brand}")
        r.raise_for_status()
        return BrandConfigModel.model_validate(r.json())
