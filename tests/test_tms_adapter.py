from __future__ import annotations

import asyncio
import json
import httpx
import pytest

from tms_adapter.base import TMSClientError
from tms_adapter.idempotency import IdempotencyStore, compute_idempotency_key
from tms_adapter.poller import NDRPoller
from tms_adapter.rate_limiter import KeyedRateLimiter
from tms_adapter.sandbox import SandboxTMSProvider


def test_rate_limiter_caps_requests_per_window():
    async def _run():
        now = 100.0
        slept: list[float] = []

        def clock() -> float:
            return now

        async def sleeper(secs: float) -> None:
            nonlocal now
            slept.append(secs)
            now += secs

        limiter = KeyedRateLimiter(max_requests=26, window_seconds=60.0, clock=clock, sleeper=sleeper)
        for _ in range(26):
            waited = await limiter.acquire("tenant-key-1")
            assert waited == 0.0

        # 27th call must wait for the oldest slot to expire (60s window)
        waited = await limiter.acquire("tenant-key-1")
        assert waited == pytest.approx(60.0)
        assert len(slept) == 1

        # Separate tenant key has its own independent bucket
        waited_other = await limiter.acquire("tenant-key-2")
        assert waited_other == 0.0

    asyncio.run(_run())


def test_backoff_retries_on_429_and_5xx():
    async def _run():
        calls = 0
        sleeps: list[float] = []

        async def fake_sleep(secs: float) -> None:
            sleeps.append(secs)

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(429, headers={"Retry-After": "1.5"}, json={"error": {"code": "RATE_LIMIT", "message": "Slow down"}})
            if calls == 2:
                return httpx.Response(503, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}})
            return httpx.Response(
                200,
                json={
                    "awb": "DLVTEST1",
                    "brand": "Wakefit",
                    "status": "NDR",
                    "payment_mode": "COD",
                    "cod_amount": 499,
                    "address": {"line1": "10 Main Rd", "city": "Mumbai", "pincode": "400013"},
                    "next_attempt": None,
                    "opted_out": False,
                    "timeline": [],
                },
            )

        provider = SandboxTMSProvider(
            base_url="https://tms.test",
            default_api_key="test-key",
            max_retries=4,
            idempotency_db_path=":memory:",
            transport=httpx.MockTransport(handler),
            sleeper=fake_sleep,
            jitter_fn=lambda lo, hi: hi,
        )
        try:
            shipment = await provider.get_shipment("DLVTEST1")
            assert shipment.awb == "DLVTEST1"
            assert calls == 3
            assert sleeps[0] == pytest.approx(1.5)  # honored Retry-After
            assert sleeps[1] > 0  # exponential backoff
        finally:
            await provider.close()

    asyncio.run(_run())


def test_lost_response_idempotency_zero_double_reschedule():
    """Simulate TMS committing the reattempt, then dropping the HTTP response (ReadTimeout).

    The adapter MUST check GET /v1/shipments/{awb} before retrying and return verified
    with ONLY ONE POST call — zero double reschedules!
    """
    async def _run():
        post_calls = 0
        get_calls = 0
        seen_idem_keys: list[str] = []
        committed_timeline: list[dict] = []
        next_attempt: dict | None = None

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal post_calls, get_calls, next_attempt
            if request.method == "POST" and request.url.path == "/v1/shipments/DLVLOST1/reattempt":
                post_calls += 1
                seen_idem_keys.append(request.headers.get("Idempotency-Key", ""))
                body = json.loads(request.content.decode())
                # TMS commits the write before dropping the response!
                next_attempt = {"date": body["date"], "slot": body["slot"]}
                committed_timeline.append(
                    {"at": "2026-12-24T12:00:00Z", "event": "REATTEMPT_SCHEDULED", "detail": f"{body['date']} {body['slot']}: {body['note']}"}
                )
                raise httpx.ReadTimeout("Simulated lost response after server commit")

            if request.method == "GET" and request.url.path == "/v1/shipments/DLVLOST1":
                get_calls += 1
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLVLOST1",
                        "brand": "boAt",
                        "status": "REATTEMPT_SCHEDULED" if next_attempt else "NDR",
                        "payment_mode": "COD",
                        "cod_amount": 799,
                        "address": {"line1": "22 MG Road", "city": "Pune", "pincode": "411021"},
                        "next_attempt": next_attempt,
                        "opted_out": False,
                        "timeline": committed_timeline,
                    },
                )

            return httpx.Response(404)

        async def noop_sleep(_: float) -> None:
            return None

        provider = SandboxTMSProvider(
            base_url="https://tms.test",
            default_api_key="test-key",
            max_retries=4,
            idempotency_db_path=":memory:",
            transport=httpx.MockTransport(handler),
            sleeper=noop_sleep,
        )
        try:
            res1 = await provider.schedule_reattempt(
                awb="DLVLOST1",
                ndr_id="NDR1",
                date_str="2026-12-25",
                slot="morning",
                note="Confirmed by customer",
            )
            assert res1.success is True
            assert res1.verified_via_read is True
            assert post_calls == 1
            assert get_calls == 1
            assert len(committed_timeline) == 1
            assert seen_idem_keys[0] == compute_idempotency_key(
                "DLVLOST1", "NDR1", "reattempt",
                {"date": "2026-12-25", "slot": "morning", "note": "Confirmed by customer"},
            )

            # Calling the exact same write again must deduplicate locally (still 1 POST!)
            res2 = await provider.schedule_reattempt(
                awb="DLVLOST1",
                ndr_id="NDR1",
                date_str="2026-12-25",
                slot="morning",
                note="Confirmed by customer",
            )
            assert res2.success is True
            assert res2.deduplicated is True
            assert post_calls == 1
            assert len(committed_timeline) == 1
        finally:
            await provider.close()

    asyncio.run(_run())


def test_paginated_poller_pincode_and_opt_out():
    async def _run():
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/ndr":
                page = int(request.url.params.get("page", "1"))
                if page == 1:
                    return httpx.Response(
                        200,
                        json={
                            "data": [{
                                "ndr_id": "N1", "awb": "A1", "brand": "Plum", "reason_code": "ADDRESS_ISSUE",
                                "courier_remark": "Missing landmark", "attempt_no": 1, "attempted_at": "2026-12-24T08:00:00Z",
                                "payment_mode": "COD", "cod_amount": 399,
                                "customer": {"name": "A", "phone": "9876543210", "preferred_language": "en"},
                                "address": {"line1": "1 St", "city": "Delhi", "pincode": "110016"}, "items": [],
                            }],
                            "page": 1, "per_page": 50, "total": 2, "next_page": 2,
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "data": [{
                            "ndr_id": "N2", "awb": "A2", "brand": "Snitch", "reason_code": "COD_NOT_READY",
                            "courier_remark": "No cash", "attempt_no": 2, "attempted_at": "2026-12-24T09:00:00Z",
                            "payment_mode": "COD", "cod_amount": 899,
                            "customer": {"name": "B", "phone": "9123456789", "preferred_language": "ta"},
                            "address": {"line1": "2 St", "city": "Chennai", "pincode": "600020"}, "items": [],
                        }],
                        "page": 2, "per_page": 50, "total": 2, "next_page": None,
                    },
                )
            if request.url.path == "/v1/pincodes/41102":
                return httpx.Response(200, json={"pincode": "41102", "valid": False, "serviceable": False})
            if request.url.path == "/v1/pincodes/411021":
                return httpx.Response(200, json={"pincode": "411021", "valid": True, "serviceable": True})
            if request.url.path == "/v1/shipments/A1/opt-out":
                return httpx.Response(
                    200,
                    json={
                        "awb": "A1", "status": "NDR", "payment_mode": "COD",
                        "address": {"line1": "1 St", "city": "Delhi", "pincode": "110016"},
                        "next_attempt": None, "opted_out": True,
                    },
                )
            return httpx.Response(404)

        provider = SandboxTMSProvider(
            base_url="https://tms.test",
            default_api_key="k",
            idempotency_db_path=":memory:",
            transport=httpx.MockTransport(handler),
        )
        try:
            poller = NDRPoller(provider, per_page=50)
            events = await poller.poll_open_ndrs()
            assert [e.awb for e in events] == ["A1", "A2"]

            bad = await provider.check_pincode("41102")
            assert bad.valid is False and bad.serviceable is False

            good = await provider.check_pincode("411021")
            assert good.valid is True and good.serviceable is True

            opt = await provider.opt_out("A1", "N1")
            assert opt.success is True and opt.shipment is not None and opt.shipment.opted_out is True
        finally:
            await provider.close()

    asyncio.run(_run())


def test_get_ndr_by_awb_falls_back_to_shipment_on_persistent_500():
    async def _run():
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/ndr":
                return httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}})
            if request.url.path == "/v1/shipments/DLVFB1":
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLVFB1", "brand": "Wakefit", "status": "NDR",
                        "payment_mode": "COD", "cod_amount": 599,
                        "address": {"line1": "10 Civil Lines", "city": "Mumbai", "pincode": "400013"},
                        "next_attempt": None, "opted_out": False,
                        "timeline": [{"at": "2026-12-24T10:00:00Z", "event": "DELIVERY_FAILED", "detail": "ADDRESS_ISSUE"}],
                    },
                )
            return httpx.Response(404)

        async def noop_sleep(_: float) -> None:
            return None

        provider = SandboxTMSProvider(
            base_url="https://tms.test",
            default_api_key="k",
            max_retries=1,
            idempotency_db_path=":memory:",
            transport=httpx.MockTransport(handler),
            sleeper=noop_sleep,
        )
        try:
            ndr = await provider.get_ndr_by_awb("DLVFB1")
            assert ndr is not None
            assert ndr.awb == "DLVFB1"
            assert ndr.ndr_id == ""  # Never fabricate fake TMS NDR ID
            assert ndr.reason_code == "ADDRESS_ISSUE"
        finally:
            await provider.close()

    asyncio.run(_run())


def test_conflicting_active_awb_action_is_blocked():
    """Different payload / different ndr_id for same (awb, action) must be blocked locally."""
    async def _run():
        post_calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal post_calls
            if request.method == "POST":
                post_calls += 1
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLVUNIQ1", "status": "REATTEMPT_SCHEDULED", "payment_mode": "COD",
                        "address": {"line1": "10 Demo St", "city": "Mumbai", "pincode": "400013"},
                        "next_attempt": {"date": "2026-12-25", "slot": "morning"}, "opted_out": False,
                    },
                )
            return httpx.Response(404)

        provider = SandboxTMSProvider(
            base_url="https://tms.test", default_api_key="k",
            idempotency_db_path=":memory:", transport=httpx.MockTransport(handler),
        )
        try:
            r1 = await provider.schedule_reattempt("DLVUNIQ1", "NDR1", "2026-12-25", "morning", "first")
            assert r1.success is True
            # Attempt a DIFFERENT slot + different ndr_id for the same (awb, action)
            r2 = await provider.schedule_reattempt("DLVUNIQ1", "NDR2", "2026-12-26", "evening", "second")
            assert r2.success is False
            assert r2.error_code == "DUPLICATE_ACTION_BLOCKED"
            assert post_calls == 1
        finally:
            await provider.close()

    asyncio.run(_run())
