from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import httpx

from packages.common.config import Settings, get_settings
from packages.common.schemas import (
    BrandConfigModel,
    GuardPostRequest,
    GuardPostResponse,
    GuardPreRequest,
    GuardPreResponse,
    NDREvent,
    OpsKPIs,
    PincodeCheckResult,
    TMSWriteResult,
)


def _ensure_monorepo_service_paths() -> None:
    # Works both in Docker (/app/api_gateway/adapters.py) and local monorepo (services/api-gateway/api_gateway/adapters.py)
    here = Path(__file__).resolve()
    root = next((p for p in here.parents[1:] if (p / "services").is_dir()), None)
    if root is None:
        return
    for sub in ("tms-adapter", "safety-guard", "ops-audit", "orchestrator"):
        p = str(root / "services" / sub)
        if Path(p).exists() and p not in sys.path:
            sys.path.insert(0, p)


class _InProcessGuardAdapter:
    def __init__(self, guard) -> None:
        self._guard = guard

    async def pre_check(self, req: GuardPreRequest) -> GuardPreResponse:
        return self._guard.pre_llm_check(req)

    async def post_check(self, req: GuardPostRequest) -> GuardPostResponse:
        return self._guard.post_llm_check(req)


class _InProcessAuditAdapter:
    def __init__(self, service) -> None:
        self._svc = service

    async def append_event(self, *, awb: str, event_type: str, conversation_id: str | None = None, payload: dict[str, Any] | None = None) -> Any:
        return self._svc.append_event(awb=awb, conversation_id=conversation_id, event_type=event_type, payload=payload)

    async def upsert_conversation(self, state: dict[str, Any]) -> dict[str, Any]:
        return self._svc.upsert_conversation(state)

    async def get_conversation(self, conversation_id: str, *, include_secrets: bool = False) -> dict[str, Any] | None:
        return self._svc.get_conversation(conversation_id, include_secrets=include_secrets)

    async def get_brand_config(self, brand: str) -> BrandConfigModel:
        return self._svc.get_brand_config(brand)


class BackendHub:
    """Unified gateway adapter routing to either remote HTTP microservices or in-process service modules."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.cfg = settings or get_settings()
        self.remote = self.cfg.use_remote_services
        self._http: httpx.AsyncClient | None = None
        self._tms = None
        self._guard = None
        self._audit = None
        self._orch = None

        if self.remote:
            self._http = httpx.AsyncClient(timeout=30.0)
        else:
            _ensure_monorepo_service_paths()
            from ops_audit.service import OpsAuditService
            from orchestrator.state_machine import ConversationOrchestrator
            from safety_guard.guard import SafetyGuard
            from tms_adapter.factory import create_tms_provider

            self._tms = create_tms_provider(self.cfg)
            self._guard = SafetyGuard(
                support_email=self.cfg.ops_support_email,
                support_phone=self.cfg.ops_support_phone,
            )
            self._audit = OpsAuditService(database_url=self.cfg.database_url, redis_url=self.cfg.redis_url)
            self._orch = ConversationOrchestrator(
                guard=_InProcessGuardAdapter(self._guard),
                tms=self._tms,
                audit=_InProcessAuditAdapter(self._audit),
            )

    @staticmethod
    def _tms_headers(api_key: str | None) -> dict[str, str]:
        return {"X-TMS-API-Key": api_key} if api_key else {}

    # ---------------- TMS Operations ----------------
    async def get_ndr_by_awb(self, awb: str, api_key: str | None = None) -> NDREvent | None:
        if self.remote:
            r = await self._http.get(
                f"{self.cfg.tms_adapter_url}/v1/ndr",
                params={"awb": awb},
                headers=self._tms_headers(api_key),
            )
            if r.status_code == 404:
                return None
            r.raise_for_status()
            items = r.json().get("data", [])
            return NDREvent.model_validate(items[0]) if items else None
        return await self._tms.get_ndr_by_awb(awb, api_key=api_key)

    async def get_shipment(self, awb: str, api_key: str | None = None) -> dict[str, Any]:
        if self.remote:
            r = await self._http.get(
                f"{self.cfg.tms_adapter_url}/v1/shipments/{awb}",
                headers=self._tms_headers(api_key),
            )
            r.raise_for_status()
            return r.json()
        s = await self._tms.get_shipment(awb, api_key=api_key)
        return s.model_dump()

    async def poll_open_ndrs(self, max_pages: int = 1, api_key: str | None = None) -> list[NDREvent]:
        if self.remote:
            r = await self._http.post(
                f"{self.cfg.tms_adapter_url}/v1/ndr/poll",
                params={"max_pages": max_pages},
                headers=self._tms_headers(api_key),
            )
            r.raise_for_status()
            return [NDREvent.model_validate(x) for x in r.json().get("data", [])]
        from tms_adapter.poller import NDRPoller

        poller = NDRPoller(self._tms, per_page=50)
        return await poller.poll_open_ndrs(max_pages=max_pages, api_key=api_key)

    async def create_sandbox_ndr(
        self, reason_code: str, language: str, customer_name: str, api_key: str | None = None
    ) -> NDREvent:
        if self.remote:
            r = await self._http.post(
                f"{self.cfg.tms_adapter_url}/v1/sandbox/ndr",
                json={"reason_code": reason_code, "language": language, "customer_name": customer_name, "tms_api_key": api_key},
                headers=self._tms_headers(api_key),
            )
            r.raise_for_status()
            return NDREvent.model_validate(r.json())
        return await self._tms.create_sandbox_ndr(reason_code, language, customer_name, api_key=api_key)

    # ---------------- Orchestrator Operations ----------------
    async def start_conversation(self, ndr_event: NDREvent, tms_api_key: str | None = None) -> tuple[dict[str, Any], list[dict[str, str]]]:
        if self.remote:
            r = await self._http.post(
                f"{self.cfg.orchestrator_url}/v1/conversations",
                json={"ndr_event": ndr_event.model_dump(), "tms_api_key": tms_api_key},
            )
            r.raise_for_status()
            d = r.json()
            return d["conversation"], d["messages"]
        return await self._orch.start_conversation(ndr_event=ndr_event, tms_api_key=tms_api_key)

    async def process_customer_message(
        self, conversation_id: str, text: str, tms_api_key: str | None = None, reference_date: str | None = None
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        if self.remote:
            r = await self._http.post(
                f"{self.cfg.orchestrator_url}/v1/conversations/{conversation_id}/messages",
                json={"text": text, "tms_api_key": tms_api_key, "reference_date": reference_date},
            )
            if r.status_code == 404:
                raise KeyError(conversation_id)
            r.raise_for_status()
            d = r.json()
            return d["conversation"], d["messages"]
        from datetime import date

        ref = date.fromisoformat(reference_date) if reference_date else None
        return await self._orch.process_customer_message(
            conversation_id=conversation_id, text=text, tms_api_key=tms_api_key, reference_date=ref
        )

    async def tick_reminder(self, conversation_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.remote:
            r = await self._http.post(f"{self.cfg.orchestrator_url}/v1/conversations/{conversation_id}/reminder")
            if r.status_code == 404:
                raise KeyError(conversation_id)
            r.raise_for_status()
            d = r.json()
            return d["conversation"], d["result"]
        return await self._orch.tick_no_reply(conversation_id)

    # ---------------- Ops & Audit Operations ----------------
    async def get_kpis(self) -> OpsKPIs:
        if self.remote:
            r = await self._http.get(f"{self.cfg.ops_audit_url}/v1/kpis")
            r.raise_for_status()
            return OpsKPIs.model_validate(r.json())
        return self._audit.compute_kpis()

    async def list_conversations(
        self,
        *,
        status: str | None = None,
        reason_code: str | None = None,
        language: str | None = None,
        brand: str | None = None,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        if self.remote:
            params = {k: v for k, v in {"status": status, "reason_code": reason_code, "language": language, "brand": brand, "q": q}.items() if v}
            r = await self._http.get(f"{self.cfg.ops_audit_url}/v1/conversations", params=params)
            r.raise_for_status()
            return r.json().get("data", [])
        return self._audit.list_conversations(status=status, reason_code=reason_code, language=language, brand=brand, q=q)

    async def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        if self.remote:
            r = await self._http.get(f"{self.cfg.ops_audit_url}/v1/conversations/{conversation_id}")
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        return self._audit.get_conversation(conversation_id, include_secrets=False)

    async def get_timeline(self, conversation_id: str) -> list[dict[str, Any]]:
        if self.remote:
            r = await self._http.get(f"{self.cfg.ops_audit_url}/v1/audit/conversations/{conversation_id}")
            r.raise_for_status()
            return r.json().get("events", [])
        return [e.model_dump() for e in self._audit.get_timeline_by_conversation(conversation_id)]

    async def get_timeline_by_awb(self, awb: str) -> list[dict[str, Any]]:
        if self.remote:
            r = await self._http.get(f"{self.cfg.ops_audit_url}/v1/audit/awb/{awb}")
            r.raise_for_status()
            return r.json().get("events", [])
        return [e.model_dump() for e in self._audit.get_timeline_by_awb(awb)]

    async def set_takeover(self, conversation_id: str, enabled: bool, agent_name: str, reason: str) -> dict[str, Any] | None:
        if self.remote:
            r = await self._http.post(
                f"{self.cfg.ops_audit_url}/v1/conversations/{conversation_id}/takeover",
                json={"enabled": enabled, "agent_name": agent_name, "reason": reason},
            )
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        return self._audit.set_human_takeover(conversation_id, enabled=enabled, agent_name=agent_name, reason=reason)

    async def append_human_reply(self, conversation_id: str, text: str, agent_name: str) -> dict[str, Any] | None:
        import uuid
        from datetime import datetime, timezone
        from packages.common.pricing import calculate_conversation_cost_inr

        conv = await self.get_conversation(conversation_id)
        if conv is None:
            return None
        # Hard-block manual replies on opted_out / closed_politely conversations
        if conv.get("opted_out") or conv.get("status") in {"opted_out", "closed_politely"}:
            raise PermissionError(f"Cannot send manual reply: conversation is {conv.get('status')}")

        lang = conv.get("language", "en")
        masked = text
        post_allowed = True
        post_violation: str | None = None
        if self.remote:
            post_resp = await self._http.post(
                f"{self.cfg.safety_guard_url}/v1/guard/post",
                json={"reply_text": text, "language": lang},
            )
            if post_resp.status_code < 400:
                pj = post_resp.json()
                post_allowed = bool(pj.get("allowed", True))
                post_violation = pj.get("violation")
            if post_allowed:
                r = await self._http.post(
                    f"{self.cfg.safety_guard_url}/v1/guard/pre",
                    json={"text": text, "language_hint": lang},
                )
                if r.status_code < 400:
                    masked = r.json().get("masked_text", text)
        else:
            post = self._guard.post_llm_check(GuardPostRequest(reply_text=text, language=lang))
            post_allowed = post.allowed
            post_violation = post.violation
            if post_allowed:
                pre = self._guard.pre_llm_check(
                    GuardPreRequest(
                        text=text,
                        language_hint=lang,
                        known_pii_values={"name": conv.get("customer_name", "")},
                    )
                )
                masked = pre.masked_text

        if not post_allowed:
            event_payload = {"stage": "human_ops", "violation": post_violation}
            if self.remote:
                await self._http.post(
                    f"{self.cfg.ops_audit_url}/v1/audit/events",
                    json={
                        "awb": conv["awb"],
                        "conversation_id": conversation_id,
                        "event_type": "safety_blocked",
                        "payload": event_payload,
                    },
                )
            else:
                self._audit.append_event(
                    awb=conv["awb"],
                    conversation_id=conversation_id,
                    event_type="safety_blocked",
                    payload=event_payload,
                )
            raise ValueError(f"Blocked forbidden promise in manual reply: {post_violation}")

        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        msg = {
            "id": f"msg_{uuid.uuid4().hex[:10]}",
            "sender": "human_ops",
            "text": text,
            "masked_text": masked,
            "language": lang,
            "created_at": now,
        }
        conv.setdefault("messages", []).append(msg)
        conv["human_takeover"] = True
        conv["human_agent_name"] = agent_name
        if conv.get("status") != "resolved":
            conv["status"] = "human_takeover"
        conv["outbound_messages"] = int(conv.get("outbound_messages", 0)) + 1
        snap = calculate_conversation_cost_inr(
            llm_input_tokens=int(conv.get("llm_input_tokens", 0)),
            llm_output_tokens=int(conv.get("llm_output_tokens", 0)),
            outbound_messages=conv["outbound_messages"],
            voice_fallback_calls=int(conv.get("voice_fallback_calls", 0)),
            settings=self.cfg,
        )
        conv["cost_inr"] = snap.total_cost_inr

        if self.remote:
            r = await self._http.put(f"{self.cfg.ops_audit_url}/v1/conversations/{conversation_id}", json=conv)
            r.raise_for_status()
            saved = r.json()
            await self._http.post(
                f"{self.cfg.ops_audit_url}/v1/audit/events",
                json={
                    "awb": saved["awb"],
                    "conversation_id": conversation_id,
                    "event_type": "human_message_sent",
                    "payload": {"agent_name": agent_name, "masked_preview": masked[:220]},
                },
            )
            return saved

        saved = self._audit.upsert_conversation(conv)
        self._audit.append_event(
            awb=saved["awb"],
            conversation_id=conversation_id,
            event_type="human_message_sent",
            payload={"agent_name": agent_name, "masked_preview": masked[:220]},
        )
        return saved

    async def list_brands(self) -> list[BrandConfigModel]:
        if self.remote:
            r = await self._http.get(f"{self.cfg.ops_audit_url}/v1/brands")
            r.raise_for_status()
            return [BrandConfigModel.model_validate(b) for b in r.json().get("data", [])]
        return self._audit.list_brands()

    async def upsert_brand(self, cfg: BrandConfigModel) -> BrandConfigModel:
        if self.remote:
            r = await self._http.put(f"{self.cfg.ops_audit_url}/v1/brands/{cfg.brand}", json=cfg.model_dump())
            r.raise_for_status()
            return BrandConfigModel.model_validate(r.json())
        return self._audit.upsert_brand_config(cfg)

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
        if self._orch is not None:
            await self._orch.parser.aclose()
        if self._tms is not None:
            await self._tms.close()
        if self._audit is not None:
            self._audit.dispose()
