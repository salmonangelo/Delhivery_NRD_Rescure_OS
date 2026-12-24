from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any, Awaitable, Callable

import httpx

from packages.common.schemas import NDREvent, PincodeCheckResult, TMSAddress, TMSShipment, TMSWriteResult
from tms_adapter.base import BaseTMSProvider, TMSClientError, TMSRetryableError
from tms_adapter.idempotency import IdempotencyStore, compute_idempotency_key, verify_write_on_shipment
from tms_adapter.rate_limiter import KeyedRateLimiter

logger = logging.getLogger(__name__)


class SandboxTMSProvider(BaseTMSProvider):
    """Concrete TMS adapter matching the live Dellivery Mock TMS sandbox contract.

    Features:
    - Per-API-key rate limiting (default 26 req/min, safely under 30 req/min limit).
    - Exponential backoff + jitter retries on 429 (honoring Retry-After), 5xx, and timeouts.
    - Deterministic Idempotency-Key + local SQLite write ledger + read-after-write GET check
      so lost responses never cause duplicate courier re-attempts.
    """

    def __init__(
        self,
        base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net",
        default_api_key: str = "",
        rate_limit_per_min: int = 26,
        timeout_seconds: float = 12.0,
        max_retries: int = 4,
        base_backoff_seconds: float = 0.35,
        idempotency_db_path: str = "./data/runtime/tms_idempotency.db",
        transport: httpx.AsyncBaseTransport | None = None,
        rate_limiter: KeyedRateLimiter | None = None,
        idempotency_store: IdempotencyStore | None = None,
        sleeper: Callable[[float], Awaitable[None]] | None = None,
        jitter_fn: Callable[[float, float], float] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.default_api_key = default_api_key
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self._sleep = sleeper or asyncio.sleep
        self._jitter = jitter_fn or random.uniform
        self.rate_limiter = rate_limiter or KeyedRateLimiter(max_requests=rate_limit_per_min, window_seconds=60.0)
        self.idempotency = idempotency_store or IdempotencyStore(db_path=idempotency_db_path)
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout_seconds,
            transport=transport,
        )

    def _resolve_key(self, api_key: str | None) -> str:
        key = (api_key or self.default_api_key or "").strip()
        if not key:
            raise TMSClientError("TMS API key is required", status_code=401, error_code="MISSING_API_KEY")
        return key

    def _backoff_delay(self, attempt: int, retry_after_header: str | None = None) -> float:
        if retry_after_header:
            try:
                parsed = float(retry_after_header.strip())
                if parsed > 0:
                    return min(parsed, 15.0)
            except ValueError:
                pass
        cap = min(8.0, self.base_backoff_seconds * (2 ** attempt))
        return max(0.05, self._jitter(cap * 0.4, cap))

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        api_key: str | None = None,
        retry_on_ambiguous_error: bool = True,
    ) -> dict[str, Any]:
        key = self._resolve_key(api_key)
        req_headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)

        last_exc: Exception | None = None
        max_attempts = (self.max_retries + 1) if retry_on_ambiguous_error else 1

        for attempt in range(max_attempts):
            await self.rate_limiter.acquire(key)
            try:
                resp = await self._client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    headers=req_headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = TMSRetryableError(f"TMS network error on {method} {path}: {exc}", error_code="NETWORK_ERROR")
                if attempt + 1 >= max_attempts:
                    raise last_exc from exc
                await self._sleep(self._backoff_delay(attempt))
                continue

            if resp.status_code == 429:
                err_msg = self._extract_error_message(resp)
                last_exc = TMSRetryableError(err_msg, status_code=429, error_code="RATE_LIMITED")
                if attempt + 1 >= max_attempts:
                    raise last_exc
                await self._sleep(self._backoff_delay(attempt, resp.headers.get("Retry-After")))
                continue

            if resp.status_code >= 500:
                err_msg = self._extract_error_message(resp)
                last_exc = TMSRetryableError(err_msg, status_code=resp.status_code, error_code="SERVER_ERROR")
                if attempt + 1 >= max_attempts:
                    raise last_exc
                await self._sleep(self._backoff_delay(attempt))
                continue

            if resp.status_code >= 400:
                code, msg = self._extract_error(resp)
                raise TMSClientError(msg, status_code=resp.status_code, error_code=code)

            try:
                return resp.json()
            except ValueError as exc:
                last_exc = TMSRetryableError(f"Invalid JSON from TMS on {method} {path}", status_code=resp.status_code)
                if attempt + 1 >= max_attempts:
                    raise last_exc from exc
                await self._sleep(self._backoff_delay(attempt))

        raise last_exc or TMSRetryableError("TMS request exhausted retries")

    @staticmethod
    def _extract_error(resp: httpx.Response) -> tuple[str | None, str]:
        try:
            payload = resp.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                return err.get("code"), err.get("message") or resp.text
        except ValueError:
            pass
        return None, resp.text or f"HTTP {resp.status_code}"

    @classmethod
    def _extract_error_message(cls, resp: httpx.Response) -> str:
        _, msg = cls._extract_error(resp)
        return f"HTTP {resp.status_code}: {msg}"

    # ------------------------------------------------------------------
    # Read Endpoints
    # ------------------------------------------------------------------
    async def list_open_ndrs(
        self,
        page: int = 1,
        per_page: int = 50,
        status: str = "open",
        api_key: str | None = None,
    ) -> dict[str, Any]:
        payload = await self._request_json(
            "GET",
            "/v1/ndr",
            params={"status": status, "page": page, "per_page": min(max(per_page, 1), 50)},
            api_key=api_key,
        )
        events = [NDREvent.model_validate(item) for item in payload.get("data", [])]
        return {
            "data": events,
            "page": payload.get("page", page),
            "per_page": payload.get("per_page", per_page),
            "total": payload.get("total", len(events)),
            "next_page": payload.get("next_page"),
        }

    async def get_shipment(self, awb: str, api_key: str | None = None) -> TMSShipment:
        payload = await self._request_json("GET", f"/v1/shipments/{awb}", api_key=api_key)
        return TMSShipment.model_validate(payload)

    async def get_ndr_by_awb(self, awb: str, api_key: str | None = None) -> NDREvent | None:
        try:
            payload = await self._request_json("GET", "/v1/ndr", params={"awb": awb}, api_key=api_key)
            items = payload.get("data", [])
            if items:
                return NDREvent.model_validate(items[0])
        except TMSRetryableError as exc:
            logger.warning("GET /v1/ndr?awb=%s failed transiently (%s); falling back to shipment endpoint", awb, exc)
        except TMSClientError as exc:
            if exc.status_code != 404:
                raise

        # Resilient fallback using GET /v1/shipments/{awb}
        try:
            shipment = await self.get_shipment(awb, api_key=api_key)
        except TMSClientError as exc:
            if exc.status_code == 404:
                return None
            raise

        reason_code = "CUSTOMER_NOT_REACHABLE"
        attempted_at = ""
        for item in shipment.timeline:
            if item.event == "DELIVERY_FAILED":
                if item.detail:
                    reason_code = item.detail
                attempted_at = item.at
                break

        return NDREvent(
            # Leave ndr_id empty when falling back so we never fabricate a fake TMS ID.
            ndr_id="",
            awb=shipment.awb,
            brand=shipment.brand or "Dellivery",
            reason_code=reason_code,
            courier_remark="",
            attempt_no=1,
            attempted_at=attempted_at,
            payment_mode=shipment.payment_mode,
            cod_amount=shipment.cod_amount,
            customer={"name": "Customer", "phone": "", "preferred_language": None},
            address=TMSAddress.model_validate(shipment.address.model_dump()),
            items=[],
            status="closed" if shipment.status in {"REATTEMPT_SCHEDULED", "RTO_CONFIRMED"} else "open",
        )

    async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult:
        clean = (pincode or "").strip()
        payload = await self._request_json("GET", f"/v1/pincodes/{clean}", api_key=api_key)
        return PincodeCheckResult.model_validate(payload)

    async def create_sandbox_ndr(
        self,
        reason_code: str,
        language: str = "en",
        customer_name: str = "Demo Customer",
        api_key: str | None = None,
    ) -> NDREvent:
        payload = await self._request_json(
            "POST",
            "/v1/sandbox/ndr",
            json_body={"reason_code": reason_code, "language": language, "customer_name": customer_name},
            api_key=api_key,
        )
        return NDREvent.model_validate(payload)

    # ------------------------------------------------------------------
    # Idempotent Write-Back Engine with Read-After-Write Verification
    # ------------------------------------------------------------------
    async def _idempotent_write(
        self,
        *,
        awb: str,
        ndr_id: str,
        action: str,
        path: str,
        payload: dict[str, Any],
        api_key: str | None = None,
    ) -> TMSWriteResult:
        idem_key = compute_idempotency_key(awb, ndr_id or awb, action, payload)
        existing = self.idempotency.get(idem_key)

        # 0. Guard against conflicting/duplicate active writes for the same (awb, action)
        #    even if ndr_id was unknown (empty) or payload differed.
        active = self.idempotency.get_active_by_awb_action(awb, action)
        if active and active["idempotency_key"] != idem_key:
            active_status = active.get("status")
            active_payload = json.loads(active.get("payload_json") or "{}")
            canonical_new = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            if active_status == "verified" and json.dumps(active_payload, sort_keys=True, ensure_ascii=False) == canonical_new:
                return TMSWriteResult(
                    success=True,
                    action=action,
                    idempotency_key=active["idempotency_key"],
                    verified_via_read=False,
                    deduplicated=True,
                    payment_link=active.get("payment_link"),
                )
            return TMSWriteResult(
                success=False,
                action=action,
                idempotency_key=active["idempotency_key"],
                deduplicated=False,
                error_code="DUPLICATE_ACTION_BLOCKED",
                error_message=f"An active '{action}' write already exists ({active_status}) for {awb}",
            )

        # 1. Already verified locally -> zero duplicate TMS call
        if existing and existing.get("status") == "verified":
            cached_resp = json.loads(existing["response_json"]) if existing.get("response_json") else None
            shipment_obj = None
            if cached_resp and isinstance(cached_resp, dict) and "awb" in cached_resp and "address" in cached_resp:
                try:
                    shipment_obj = TMSShipment.model_validate(cached_resp)
                except Exception:
                    shipment_obj = None
            return TMSWriteResult(
                success=True,
                action=action,
                idempotency_key=idem_key,
                verified_via_read=False,
                deduplicated=True,
                shipment=shipment_obj,
                payment_link=existing.get("payment_link"),
            )

        # 2. Previous attempt left in 'pending' (crash/timeout) -> check TMS via GET BEFORE re-POSTing
        if existing and existing.get("status") == "pending":
            verified_shipment = await self._try_read_after_write(awb, action, payload, api_key)
            if verified_shipment is not None:
                self.idempotency.mark_verified(
                    idem_key,
                    response_data=verified_shipment.model_dump(),
                    payment_link=verified_shipment.payment_link,
                )
                return TMSWriteResult(
                    success=True,
                    action=action,
                    idempotency_key=idem_key,
                    verified_via_read=True,
                    deduplicated=True,
                    shipment=verified_shipment,
                    payment_link=verified_shipment.payment_link,
                )

        # 3. Record pending attempt & execute with read-after-write check on every ambiguous failure
        self.idempotency.record_attempt(idem_key, awb, ndr_id, action, payload)
        last_err: TMSRetryableError | None = None

        for attempt in range(self.max_retries + 1):
            try:
                resp_data = await self._request_json(
                    "POST",
                    path,
                    json_body=payload,
                    headers={"Idempotency-Key": idem_key},
                    api_key=api_key,
                    retry_on_ambiguous_error=False,  # Handle retries right here with GET check!
                )
                payment_link = resp_data.get("payment_link") if isinstance(resp_data, dict) else None
                shipment_obj = None
                if isinstance(resp_data, dict) and "awb" in resp_data and "address" in resp_data:
                    try:
                        shipment_obj = TMSShipment.model_validate(resp_data)
                    except Exception:
                        shipment_obj = None
                self.idempotency.mark_verified(idem_key, response_data=resp_data, payment_link=payment_link)
                return TMSWriteResult(
                    success=True,
                    action=action,
                    idempotency_key=idem_key,
                    verified_via_read=False,
                    deduplicated=False,
                    shipment=shipment_obj,
                    payment_link=payment_link,
                )
            except TMSClientError as exc:
                self.idempotency.mark_failed(idem_key, str(exc), terminal=True)
                return TMSWriteResult(
                    success=False,
                    action=action,
                    idempotency_key=idem_key,
                    error_code=exc.error_code or f"HTTP_{exc.status_code}",
                    error_message=str(exc),
                )
            except TMSRetryableError as exc:
                last_err = exc
                self.idempotency.mark_failed(idem_key, str(exc), terminal=False)
                # CRITICAL: Read-after-write check before retrying so lost responses NEVER double-book!
                verified_shipment = await self._try_read_after_write(awb, action, payload, api_key)
                if verified_shipment is not None:
                    self.idempotency.mark_verified(
                        idem_key,
                        response_data=verified_shipment.model_dump(),
                        payment_link=verified_shipment.payment_link,
                    )
                    return TMSWriteResult(
                        success=True,
                        action=action,
                        idempotency_key=idem_key,
                        verified_via_read=True,
                        deduplicated=False,
                        shipment=verified_shipment,
                        payment_link=verified_shipment.payment_link,
                    )

                if attempt >= self.max_retries:
                    break
                await self._sleep(self._backoff_delay(attempt))

        return TMSWriteResult(
            success=False,
            action=action,
            idempotency_key=idem_key,
            error_code=(last_err.error_code if last_err else "RETRY_EXHAUSTED"),
            error_message=str(last_err) if last_err else "Write failed after retries",
        )

    async def _try_read_after_write(
        self,
        awb: str,
        action: str,
        payload: dict[str, Any],
        api_key: str | None,
    ) -> TMSShipment | None:
        try:
            shipment = await self.get_shipment(awb, api_key=api_key)
        except Exception as exc:
            logger.warning("Read-after-write GET /v1/shipments/%s failed: %s", awb, exc)
            return None
        if verify_write_on_shipment(shipment, action, payload):
            return shipment
        return None

    async def schedule_reattempt(
        self,
        awb: str,
        ndr_id: str,
        date_str: str,
        slot: str,
        note: str = "",
        api_key: str | None = None,
    ) -> TMSWriteResult:
        return await self._idempotent_write(
            awb=awb,
            ndr_id=ndr_id,
            action="reattempt",
            path=f"/v1/shipments/{awb}/reattempt",
            payload={"date": date_str, "slot": slot, "note": note or "Confirmed via NDR rescue agent"},
            api_key=api_key,
        )

    async def update_address(
        self,
        awb: str,
        ndr_id: str,
        line1: str,
        landmark: str,
        city: str,
        pincode: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        return await self._idempotent_write(
            awb=awb,
            ndr_id=ndr_id,
            action="address_update",
            path=f"/v1/shipments/{awb}/address",
            payload={"line1": line1, "landmark": landmark, "city": city, "pincode": pincode},
            api_key=api_key,
        )

    async def switch_to_prepaid(
        self,
        awb: str,
        ndr_id: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        return await self._idempotent_write(
            awb=awb,
            ndr_id=ndr_id,
            action="prepaid",
            path=f"/v1/shipments/{awb}/payment-mode",
            payload={"mode": "prepaid"},
            api_key=api_key,
        )

    async def confirm_rto(
        self,
        awb: str,
        ndr_id: str,
        reason: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        return await self._idempotent_write(
            awb=awb,
            ndr_id=ndr_id,
            action="rto",
            path=f"/v1/shipments/{awb}/rto",
            payload={"reason": reason or "Customer refused order"},
            api_key=api_key,
        )

    async def opt_out(
        self,
        awb: str,
        ndr_id: str,
        api_key: str | None = None,
    ) -> TMSWriteResult:
        return await self._idempotent_write(
            awb=awb,
            ndr_id=ndr_id,
            action="opt_out",
            path=f"/v1/shipments/{awb}/opt-out",
            payload={},
            api_key=api_key,
        )

    async def close(self) -> None:
        await self._client.aclose()
        self.idempotency.close()
