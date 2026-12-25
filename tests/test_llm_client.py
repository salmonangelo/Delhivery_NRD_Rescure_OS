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
                masked_text="Deliver evening instead",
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


def test_confirm_fast_path_skips_llm_across_languages() -> None:
    async def _run() -> None:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return _ok_gemini_response({"intent": "clarify", "confidence": 0.5})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            min_interval_seconds=0.0,
        )
        try:
            for msg, expected in [
                ("Yes", "confirm_yes"),
                ("Haan, sahi hai", "confirm_yes"),
                ("हाँ, सही है", "confirm_yes"),
                ("ஆம், சரி", "confirm_yes"),
                ("No", "confirm_no"),
                ("Galat hai", "confirm_no"),
                ("இல்லை", "confirm_no"),
            ]:
                res = await parser.parse_turn(
                    masked_text=msg,
                    reason_code="CUSTOMER_NOT_REACHABLE",
                    language="en",
                    status="awaiting_confirmation",
                    city="Mumbai",
                    brand="DemoBrand",
                    cod_amount=699.0,
                    payment_mode="COD",
                    address_draft={},
                    reference_date=date(2026, 12, 24),
                )
                assert res.intent == expected
                assert res.provider == "rule:fast_path"
        finally:
            await parser.aclose()

        assert calls == 0
        stats = parser.snapshot_stats()
        assert stats["fast_path_calls"] == 7
        assert stats["live_calls"] == 0
        assert stats["fallback_calls"] == 0

    asyncio.run(_run())


def test_daily_quota_429_fails_fast_and_opens_circuit_breaker() -> None:
    async def _run() -> None:
        calls = 0
        sleeps: list[float] = []
        now = 50.0

        def fake_clock() -> float:
            return now

        async def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(
                429,
                json={
                    "error": {
                        "status": "RESOURCE_EXHAUSTED",
                        "details": [
                            {
                                "violations": [
                                    {
                                        "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                                        "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                                        "quotaValue": "500",
                                    }
                                ]
                            },
                            {"retryDelay": "59201s"},
                        ],
                    }
                },
            )

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            clock=fake_clock,
            sleeper=fake_sleep,
            min_interval_seconds=0.0,
            max_retries=3,
        )
        try:
            r1 = await parser.parse_turn(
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
            r2 = await parser.parse_turn(
                masked_text="Cancel order",
                reason_code="CUSTOMER_REFUSED",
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

        assert calls == 1  # zero wasted retries AND second turn skipped network completely!
        assert sleeps == []
        assert r1.intent == "reattempt"
        assert r2.intent == "rto"
        stats = parser.snapshot_stats()
        assert stats["circuit_open"] is True
        assert stats["circuit_opens"] == 1
        assert stats["circuit_skips"] == 1
        assert stats["retries"] == 0
        assert stats["fallback_calls"] == 2
        assert stats["errors_by_code"]["daily_quota_exhausted"] == 1

    asyncio.run(_run())


def test_transient_circuit_breaker_opens_and_recovers_after_cooldown() -> None:
    async def _run() -> None:
        calls = 0
        now = 10.0

        def fake_clock() -> float:
            return now

        async def fake_sleep(seconds: float) -> None:
            pass

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls <= 2:
                return httpx.Response(503, json={"error": {"message": "overloaded"}})
            return _ok_gemini_response({"intent": "prepaid", "confidence": 0.92})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="test-key",
            transport=httpx.MockTransport(handler),
            clock=fake_clock,
            sleeper=fake_sleep,
            min_interval_seconds=0.0,
            max_retries=0,
            circuit_failure_threshold=2,
            circuit_cooldown_seconds=60.0,
        )
        try:
            for _ in range(2):
                await parser.parse_turn(
                    masked_text="Send UPI link",
                    reason_code="COD_NOT_READY",
                    language="en",
                    status="awaiting_reply",
                    city="Mumbai",
                    brand="DemoBrand",
                    cod_amount=699.0,
                    payment_mode="COD",
                    address_draft={},
                    reference_date=date(2026, 12, 24),
                )
            # Circuit is now open -> skipped without HTTP call
            r_skip = await parser.parse_turn(
                masked_text="Send UPI link",
                reason_code="COD_NOT_READY",
                language="en",
                status="awaiting_reply",
                city="Mumbai",
                brand="DemoBrand",
                cod_amount=699.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
            # Advance past cooldown -> half-open probe succeeds and closes circuit
            now += 61.0
            r_ok = await parser.parse_turn(
                masked_text="Send UPI link",
                reason_code="COD_NOT_READY",
                language="en",
                status="awaiting_reply",
                city="Mumbai",
                brand="DemoBrand",
                cod_amount=699.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert calls == 3
        assert r_skip.provider == "rule"
        assert r_ok.provider == "gemini:gemini-3.5-flash-lite"
        stats = parser.snapshot_stats()
        assert stats["circuit_opens"] == 1
        assert stats["circuit_skips"] == 1
        assert stats["circuit_open"] is False
        assert stats["live_calls"] == 1

    asyncio.run(_run())


def _ok_openai_response(content: str, *, in_tokens: int = 110, out_tokens: int = 20) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": in_tokens, "completion_tokens": out_tokens},
        },
    )


def test_multi_provider_failover_gemini_to_groq_to_openrouter() -> None:
    async def _run() -> None:
        hits: list[str] = []
        now = 100.0

        def fake_clock() -> float:
            return now

        def handler(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            hits.append(host)
            if "googleapis" in host:
                return httpx.Response(
                    429,
                    json={
                        "error": {
                            "details": [
                                {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
                                {"retryDelay": "59201s"},
                            ]
                        }
                    },
                )
            if "groq" in host:
                assert request.headers.get("Authorization") == "Bearer groq-key"
                body = json.loads(request.content.decode("utf-8"))
                assert body["response_format"] == {"type": "json_object"}
                if hits.count(host) == 1:
                    fenced = '```json\n{"intent": "reattempt", "day_offset": 1, "slot": "morning", "confidence": 0.93}\n```'
                    return _ok_openai_response(fenced, in_tokens=140, out_tokens=30)
                return httpx.Response(401, json={"error": {"message": "invalid api key"}})
            if "openrouter" in host:
                assert request.headers.get("Authorization") == "Bearer or-key"
                return _ok_openai_response('{"intent": "prepaid", "confidence": 0.91}', in_tokens=150, out_tokens=25)
            raise AssertionError(f"Unexpected host: {host}")

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="gem-key",
            extra_providers=[
                {
                    "name": "groq",
                    "kind": "openai_compat",
                    "model": "openai/gpt-oss-20b",
                    "api_key": "groq-key",
                    "base_url": "https://api.groq.com/openai/v1",
                },
                {
                    "name": "openrouter",
                    "kind": "openai_compat",
                    "model": "openrouter/free",
                    "api_key": "or-key",
                    "base_url": "https://openrouter.ai/api/v1",
                },
            ],
            transport=httpx.MockTransport(handler),
            clock=fake_clock,
            min_interval_seconds=0.0,
            max_retries=3,
        )
        try:
            # Turn 1: Gemini daily quota -> Groq (fenced JSON) succeeds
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
            # Turn 2: Gemini skipped -> Groq 401 invalid key -> OpenRouter succeeds
            r2 = await parser.parse_turn(
                masked_text="Pay online",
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
            # Turn 3: Both Gemini & Groq skipped -> OpenRouter answers directly
            r3 = await parser.parse_turn(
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

        assert r1.provider == "groq:openai/gpt-oss-20b"
        assert r1.intent == "reattempt"
        assert r2.provider == "openrouter:openrouter/free"
        assert r2.intent == "prepaid"
        assert r3.provider == "openrouter:openrouter/free"
        assert hits == [
            "generativelanguage.googleapis.com",
            "api.groq.com",
            "api.groq.com",
            "openrouter.ai",
            "openrouter.ai",
        ]
        stats = parser.snapshot_stats()
        assert stats["live_calls"] == 3
        assert stats["failovers"] == 3
        assert stats["retries"] == 0
        assert stats["circuit_opens"] == 2
        assert stats["circuit_skips"] == 3
        assert stats["circuit_open"] is False
        assert stats["live_calls_by_provider"] == {
            "groq:openai/gpt-oss-20b": 1,
            "openrouter:openrouter/free": 2,
        }
        assert stats["input_tokens"] == 440
        assert stats["output_tokens"] == 80

    asyncio.run(_run())


def test_all_providers_auth_billing_failed_falls_back_to_rule_cleanly() -> None:
    async def _run() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "googleapis" in request.url.host:
                return httpx.Response(401, json={"error": {"message": "revoked"}})
            return httpx.Response(402, json={"error": {"message": "credits exhausted"}})

        parser = HybridTurnParser(
            provider="gemini",
            model="gemini-3.5-flash-lite",
            api_key="bad-key",
            extra_providers=[
                {
                    "name": "groq",
                    "kind": "openai_compat",
                    "model": "openai/gpt-oss-20b",
                    "api_key": "empty-credit-key",
                    "base_url": "https://api.groq.com/openai/v1",
                }
            ],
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
                cod_amount=499.0,
                payment_mode="COD",
                address_draft={},
                reference_date=date(2026, 12, 24),
            )
        finally:
            await parser.aclose()

        assert res.provider == "rule"
        assert res.intent == "rto"
        stats = parser.snapshot_stats()
        assert stats["circuit_open"] is True
        assert stats["circuit_opens"] == 2
        assert stats["retries"] == 0
        assert stats["fallback_calls"] == 1
        assert stats["errors_by_code"] == {"401": 1, "402": 1}

    asyncio.run(_run())
