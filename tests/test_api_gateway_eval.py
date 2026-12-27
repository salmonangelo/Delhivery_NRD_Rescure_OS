from __future__ import annotations

import os
from datetime import date, timedelta

import httpx
from fastapi.testclient import TestClient

from api_gateway import main as gw_main
from api_gateway.adapters import BackendHub
from packages.common.config import Settings, reload_settings
from packages.common.dates import ist_today
from tms_adapter.sandbox import SandboxTMSProvider


def _build_test_hub() -> BackendHub:
    # Build mock TMS transport simulating real sandbox responses
    state: dict[str, dict] = {
        "DLVEVAL1": {
            "awb": "DLVEVAL1",
            "brand": "Wakefit",
            "status": "NDR",
            "payment_mode": "COD",
            "cod_amount": 799,
            "address": {"line1": "10 Main St", "city": "Bengaluru", "pincode": "560038"},
            "next_attempt": None,
            "opted_out": False,
            "timeline": [{"at": "2026-12-24T08:00:00Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}],
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer tenant_eval_key_123"
        if request.url.path == "/v1/ndr" and request.url.params.get("awb") == "DLVEVAL1":
            return httpx.Response(
                200,
                json={
                    "data": [{
                        "ndr_id": "NDREVAL1", "awb": "DLVEVAL1", "brand": "Wakefit",
                        "reason_code": "CUSTOMER_NOT_REACHABLE",
                        "courier_remark": "Phone switched off",
                        "attempt_no": 1, "attempted_at": "2026-12-24T08:00:00Z",
                        "payment_mode": "COD", "cod_amount": 799,
                        "customer": {"name": "Rohan", "phone": "9876543210", "preferred_language": "en"},
                        "address": {"line1": "10 Main St", "city": "Bengaluru", "pincode": "560038"},
                        "items": [{"sku": "SKU1", "name": "Pillow", "qty": 1}],
                    }],
                    "page": 1, "per_page": 50, "total": 1, "next_page": None,
                },
            )
        if request.url.path == "/v1/shipments/DLVEVAL1/reattempt":
            import json
            body = json.loads(request.content.decode())
            s = state["DLVEVAL1"]
            s["status"] = "REATTEMPT_SCHEDULED"
            s["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            s["timeline"].append({"at": "2026-12-24T12:00:00Z", "event": "REATTEMPT_SCHEDULED", "detail": f"{body['date']} {body['slot']}: {body['note']}"})
            return httpx.Response(200, json=s)
        if request.url.path == "/v1/shipments/DLVEVAL1":
            return httpx.Response(200, json=state["DLVEVAL1"])
        return httpx.Response(404)

    settings = Settings(
        use_remote_services=False,
        database_url="sqlite:///:memory:",
        idempotency_db_path=":memory:",
        redis_url="",
        llm_provider="rule",
        gemini_api_key="",
        enable_eval_hooks=True,
    )
    hub = BackendHub(settings)
    hub._tms = SandboxTMSProvider(
        base_url="https://tms.mock",
        default_api_key="",
        idempotency_db_path=":memory:",
        transport=httpx.MockTransport(handler),
    )
    hub._orch.tms = hub._tms
    return hub


def test_eval_hooks_end_to_end_and_gate():
    os.environ["ENABLE_EVAL_HOOKS"] = "true"
    reload_settings()
    hub = _build_test_hub()
    gw_main.set_hub(hub)
    try:
        with TestClient(gw_main.app) as client:
            # 1. POST /api/eval/conversations
            r1 = client.post(
                "/api/eval/conversations",
                json={"awb": "DLVEVAL1", "tms_api_key": "tenant_eval_key_123"},
            )
            assert r1.status_code == 200
            d1 = r1.json()
            cid = d1["conversation_id"]
            assert cid and isinstance(d1["messages"], list) and d1["messages"][0]["text"]

            # 2. Pick a guaranteed non-Sunday date within today..+2 IST
            base = ist_today()
            if (base + timedelta(days=1)).weekday() == 6:
                phrase = "Deliver day after tomorrow morning"
            else:
                phrase = "Deliver tomorrow morning"

            # Turn 1 -> confirm prompt
            r2 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": phrase})
            assert r2.status_code == 200
            assert "confirm" in r2.json()["messages"][0]["text"].lower()

            # Turn 2 -> commit idempotent TMS write-back synchronously!
            r3 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes, correct"})
            assert r3.status_code == 200
            assert "confirmed" in r3.json()["messages"][0]["text"].lower()

            # Ops Console reflects resolved conversation + timeline + KPIs
            ops_conv = client.get(f"/api/ops/conversations/{cid}").json()
            assert ops_conv["conversation"]["status"] == "resolved"
            assert ops_conv["conversation"]["tms_write_verified"] is True
            assert any(e["event_type"] == "tms_write_verified" for e in ops_conv["timeline"])

            kpis = client.get("/api/ops/kpis").json()
            assert kpis["rescued_count"] == 1
            assert kpis["cost_per_rescued_inr"] < 10.0

            # 3. Verify eval hooks return 404 when ENABLE_EVAL_HOOKS=false
            os.environ["ENABLE_EVAL_HOOKS"] = "false"
            reload_settings()
            r_blocked = client.post("/api/eval/conversations", json={"awb": "DLVEVAL1", "tms_api_key": "tenant_eval_key_123"})
            assert r_blocked.status_code == 404
    finally:
        os.environ["ENABLE_EVAL_HOOKS"] = "true"
        reload_settings()
        gw_main.set_hub(None)


def test_ops_strips_raw_pii_and_blocks_human_reply_on_opt_out_and_promises():
    hub = _build_test_hub()
    gw_main.set_hub(hub)
    try:
        with TestClient(gw_main.app) as client:
            seeded = client.post("/api/ops/seed-demo").json()
            assert seeded["created"] == 5
            cid_opt = seeded["conversations"][0]["conversation_id"]
            cid_live = seeded["conversations"][1]["conversation_id"]

            # Customer sends raw phone + fictional address
            client.post(
                f"/api/chat/{cid_live}/messages",
                json={"text": "Call +91 90000 54321 at Flat 77, Demo Enclave, Test Block, near City Mall, pincode 560038"},
            )
            ops_detail = client.get(f"/api/ops/conversations/{cid_live}").json()
            raw_joined = " ".join(m["text"] for m in ops_detail["conversation"]["messages"])
            assert "90000 54321" not in raw_joined
            assert "Demo Enclave" not in raw_joined
            assert "<PHONE_" in raw_joined and "<ADDR_" in raw_joined

            # Forbidden promise blocked on manual reply (422)
            r_prom = client.post(
                f"/api/ops/conversations/{cid_live}/reply",
                json={"text": "We will give you a 20% discount to accept delivery", "agent_name": "Ops Lead"},
            )
            assert r_prom.status_code == 422

            # Valid manual reply updates cost_inr
            before_cost = ops_detail["conversation"]["cost_inr"]
            r_ok = client.post(
                f"/api/ops/conversations/{cid_live}/reply",
                json={"text": "Our team will call you shortly.", "agent_name": "Ops Lead"},
            )
            assert r_ok.status_code == 200
            assert r_ok.json()["conversation"]["cost_inr"] > before_cost
            assert r_ok.json()["conversation"]["status"] == "human_takeover"

            # Opt out first conversation -> manual reply must be hard-blocked (409)
            client.post(f"/api/chat/{cid_opt}/messages", json={"text": "STOP"})
            r_opt_reply = client.post(
                f"/api/ops/conversations/{cid_opt}/reply",
                json={"text": "Following up on your order", "agent_name": "Ops Lead"},
            )
            assert r_opt_reply.status_code == 409
    finally:
        gw_main.set_hub(None)


def test_poll_without_tms_api_key_returns_400_not_500():
    prev = os.environ.get("TMS_API_KEY")
    os.environ["TMS_API_KEY"] = ""
    reload_settings()
    hub = _build_test_hub()
    gw_main.set_hub(hub)
    try:
        with TestClient(gw_main.app) as client:
            r = client.post("/api/ops/ingest/poll", json={"max_pages": 1, "limit_start": 5})
            assert r.status_code == 400
            assert "TMS_API_KEY" in r.json()["detail"]
    finally:
        if prev is None:
            os.environ.pop("TMS_API_KEY", None)
        else:
            os.environ["TMS_API_KEY"] = prev
        reload_settings()
        gw_main.set_hub(None)
