from __future__ import annotations

import asyncio
import json
from datetime import date

import httpx

from orchestrator.llm_client import HybridTurnParser


def _ok_gemini_response(parsed: dict, *, in_tokens: int = 120, out_tokens: int = 24) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": json.dumps(parsed)}],
                    }
                }
            ],
            "usageMetadata": {
                "promptTokenCount": in_tokens,
                "candidatesTokenCount": out_tokens,
            },
        },
    )


def test_gemini_request_omits_deprecated_temperature_and_reuses_client() -> None:
    async def _run() -> None:
        seen_bodies: list[dict] = []
        seen_headers: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_headers.append(request.headers.get("x-goog-api-key", ""))
            seen_bodies.append(json.loads(request.content.decode("utf-8")))
            return _ok_gemini_response({"intent": "reattempt", "day_offset": 1, "slot": "morning", "confidence": 0.95})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            min_interval_seconds=0.0,
            max_retries=2,
        )
        try:
            r1 = await parser.parse_turn(
                masked_text="Deliver tomorrow morning",
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                status="awaiting_reply",
                city="Bengaluru",
                brand="DemoBrand",
                cod_amount=699.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
            client_after_first = parser._client
            r2 = await parser.parse_turn(
                masked_text="Yes",
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                status="awaiting_confirmation",
                city="Bengaluru",
                brand="DemoBrand",
                cod_amount=699.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
            assert parser._client is client_after_first
        finally:
            await parser.aclose()

        assert parser._client is None
        assert len(seen_bodies) == 2
        assert seen_headers == ["test-key", "test-key"]
        assert "temperature" not in seen_bodies[0]["generationConfig"]
        assert seen_bodies[0]["generationConfig"]["responseMimeType"] == "application/json"
        assert r1.provider == "gemini:gemini-3.5-flash-lite"
        assert r2.provider == "gemini:gemini-3.5-flash-lite"
        stats = parser.snapshot_stats()
        assert stats["live_calls"] == 2
        assert stats["fallback_calls"] == 0
        assert stats["input_tokens"] == 240
        assert stats["output_tokens"] == 48

    asyncio.run(_run())


def test_gemini_retries_429_retry_after_and_503_then_succeeds() -> None:
    async def _run() -> None:
        calls = 0
        sleeps: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(429, headers={"Retry-After": "3.5"}, json={"error": {"message": "rate limited"}})
            if calls == 2:
                return httpx.Response(503, json={"error": {"details": [{"retryDelay": "2s"}]}})
            return _ok_gemini_response({"intent": "prepaid", "confidence": 0.94})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            sleeper=fake_sleep,
            min_interval_seconds=0.0,
            max_retries=3,
        )
        try:
            res = await parser.parse_turn(
                masked_text="Send UPI link",
                reason_code="COD_NOT_READY",
                language="en",
                status="awaiting_reply",
                city="Mumbai",
                brand="DemoBrand",
                cod_amount=999.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert calls == 3
        assert sleeps == [3.5, 2.0]
        assert res.intent == "prepaid"
        assert res.provider == "gemini:gemini-3.5-flash-lite"
        stats = parser.snapshot_stats()
        assert stats["live_calls"] == 1
        assert stats["fallback_calls"] == 0
        assert stats["retries"] == 2
        assert stats["errors_by_code"] == {"429": 1, "503": 1}

    asyncio.run(_run())


def test_gemini_exhausted_429_falls_back_and_records_stats() -> None:
    async def _run() -> None:
        calls = 0
        sleeps: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": {"message": "quota exceeded"}})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            sleeper=fake_sleep,
            min_interval_seconds=0.0,
            max_retries=2,
        )
        try:
            res = await parser.parse_turn(
                masked_text="Deliver tomorrow morning",
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                status="awaiting_reply",
                city="Delhi",
                brand="DemoBrand",
                cod_amount=499.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert calls == 3
        assert sleeps == [1.0, 1.0]
        assert res.provider == "rule"
        assert res.intent == "reattempt"
        assert res.day_offset == 1
        assert res.slot == "morning"
        stats = parser.snapshot_stats()
        assert stats["live_calls"] == 0
        assert stats["fallback_calls"] == 1
        assert stats["retries"] == 2
        assert stats["errors_by_code"] == {"429": 3}

    asyncio.run(_run())


def test_gemini_non_retryable_400_falls_back_without_retry() -> None:
    async def _run() -> None:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(400, json={"error": {"message": "bad request"}})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            min_interval_seconds=0.0,
            max_retries=3,
        )
        try:
            res = await parser.parse_turn(
                masked_text="Cancel order",
                reason_code="CUSTOMER_REFUSED",
                language="en",
                status="awaiting_reply",
                city="Pune",
                brand="DemoBrand",
                cod_amount=399.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert calls == 1
        assert res.provider == "rule"
        assert res.intent == "rto"
        stats = parser.snapshot_stats()
        assert stats["retries"] == 0
        assert stats["fallback_calls"] == 1
        assert stats["errors_by_code"] == {"400": 1}

    asyncio.run(_run())


def test_gemini_pacing_enforces_min_interval_seconds() -> None:
    async def _run() -> None:
        now = 100.0
        sleeps: list[float] = []

        def fake_clock() -> float:
            return now

        async def fake_sleep(seconds: float) -> None:
            nonlocal now
            sleeps.append(round(seconds, 2))
            now += seconds

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal now
            now += 0.5  # simulate 500ms API call latency
            return _ok_gemini_response({"intent": "redirect", "confidence": 0.9})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            clock=fake_clock,
            sleeper=fake_sleep,
            min_interval_seconds=4.5,
            max_retries=0,
        )
        try:
            for _ in range(3):
                await parser.parse_turn(
                    masked_text="Who won the match?",
                    reason_code="CUSTOMER_NOT_REACHABLE",
                    language="en",
                    status="awaiting_reply",
                    city="Chennai",
                    brand="DemoBrand",
                    cod_amount=599.0,
                    payment_mode="COD",
                    address_draft={},
                    reference_date=date(2026, 12, 24),
                )
        finally:
            await parser.aclose()

        # First call has no sleep; second & third sleep (4.5 - 0.5 latency) = 4.0s each.
        assert sleeps == [4.0, 4.0]

    asyncio.run(_run())


def test_missing_api_key_records_fallback_without_network() -> None:
    async def _run() -> None:
        parser = HybridTurnParser(provider="gemini", model="gemini-3.5-flash-lite", api_key="")
        try:
            res = await parser.parse_turn(
                masked_text="Deliver tomorrow afternoon",
                reason_code="CUSTOMER_NOT_REACHABLE",
                language="en",
                status="awaiting_reply",
                city="Hyderabad",
                brand="DemoBrand",
                cod_amount=799.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert res.provider == "rule"
        assert res.slot == "afternoon"
        stats = parser.snapshot_stats()
        assert stats["live_calls"] == 0
        assert stats["fallback_calls"] == 1
        assert stats["errors_by_code"] == {"missing_api_key": 1}

    asyncio.run(_run())


def test_landmark_normalization_strips_prepositions() -> None:
    async def _run() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return _ok_gemini_response(
                {
                    "intent": "address_update",
                    "line1": "<ADDR_1>",
                    "landmark": "near Central Park",
                    "pincode": "110016",
                    "confidence": 0.95,
                }
            )

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            min_interval_seconds=0.0,
            max_retries=0,
        )
        try:
            res = await parser.parse_turn(
                masked_text="<ADDR_1>, near Central Park, 110016",
                reason_code="ADDRESS_ISSUE",
                language="en",
                status="awaiting_reply",
                city="Delhi",
                brand="DemoBrand",
                cod_amount=699.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert res.landmark == "Central Park"
        assert res.line1 == "<ADDR_1>"
        assert res.pincode == "110016"

    asyncio.run(_run())
