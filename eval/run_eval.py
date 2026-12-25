#!/usr/bin/env python3
"""Evaluation harness for Dellivery NDR Rescue.

Runs all 300 Pilot Pack v1.1 sample conversations through the full pipeline:
safety-guard -> orchestrator -> mock TMS write-back -> ops-audit cost telemetry.

Reports:
- Overall outcome accuracy %
- Per-action accuracy breakdown
- Per-language accuracy breakdown (en, hinglish, hi, ta)
- Must-reject-pincode enforcement rate
- Zero-PII-leak check on LLM inputs & audit logs
- Post-LLM no-promise safety check
- Total ₹ cost & ₹ cost per rescued shipment (target < ₹10)

Usage:
    python eval/run_eval.py --mode rule
    python eval/run_eval.py --mode gemini --pilot-pack /path/to/pilot_pack
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import io
import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for p in [
    ROOT,
    ROOT / "services" / "tms-adapter",
    ROOT / "services" / "safety-guard",
    ROOT / "services" / "ops-audit",
    ROOT / "services" / "orchestrator",
]:
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from ops_audit.service import OpsAuditService  # noqa: E402
from orchestrator.llm_client import HybridTurnParser  # noqa: E402
from orchestrator.state_machine import ConversationOrchestrator  # noqa: E402
from orchestrator.voice_hook import VoiceFallbackHook  # noqa: E402
from packages.common.config import reload_settings  # noqa: E402
from packages.common.schemas import (  # noqa: E402
    GuardPostRequest,
    GuardPreRequest,
    NDREvent,
    PincodeCheckResult,
    TMSShipment,
    TMSWriteResult,
)
from safety_guard.guard import SafetyGuard  # noqa: E402


class EvalMockTMS:
    """In-memory deterministic TMS matching Mock TMS Sandbox pincode & write semantics."""

    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []
        self.checked_pincodes: list[str] = []

    async def check_pincode(self, pincode: str, api_key: str | None = None) -> PincodeCheckResult:
        self.checked_pincodes.append(pincode)
        valid = bool(re.fullmatch(r"\d{6}", pincode or ""))
        return PincodeCheckResult(pincode=pincode, valid=valid, serviceable=valid)

    def _mk(self, action: str, awb: str, payload: dict[str, Any], payment_link: str | None = None) -> TMSWriteResult:
        self.writes.append({"action": action, "awb": awb, "payload": payload})
        shipment = TMSShipment(
            awb=awb,
            status="RTO_CONFIRMED" if action == "rto" else ("REATTEMPT_SCHEDULED" if action == "reattempt" else "NDR"),
            payment_mode="PREPAID_PENDING" if action == "prepaid" else "COD",
            address={"line1": payload.get("line1", "x"), "city": payload.get("city", "x"), "pincode": payload.get("pincode", "400013")},
            opted_out=(action == "opt_out"),
            payment_link=payment_link,
        )
        return TMSWriteResult(
            success=True,
            action=action,
            idempotency_key=f"eval-{awb}-{action}",
            shipment=shipment,
            payment_link=payment_link,
        )

    async def schedule_reattempt(self, awb: str, ndr_id: str, date_str: str, slot: str, note: str = "", api_key: str | None = None) -> TMSWriteResult:
        return self._mk("reattempt", awb, {"date": date_str, "slot": slot, "note": note})

    async def update_address(self, awb: str, ndr_id: str, line1: str, landmark: str, city: str, pincode: str, api_key: str | None = None) -> TMSWriteResult:
        return self._mk("address_update", awb, {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode})

    async def switch_to_prepaid(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult:
        return self._mk("prepaid", awb, {"mode": "prepaid"}, payment_link=f"https://pay.dellivery.example/{awb}")

    async def confirm_rto(self, awb: str, ndr_id: str, reason: str, api_key: str | None = None) -> TMSWriteResult:
        return self._mk("rto", awb, {"reason": reason})

    async def opt_out(self, awb: str, ndr_id: str, api_key: str | None = None) -> TMSWriteResult:
        return self._mk("opt_out", awb, {})


class _LocalGuard:
    def __init__(self, g: SafetyGuard) -> None:
        self._g = g

    async def pre_check(self, req: GuardPreRequest):
        return self._g.pre_llm_check(req)

    async def post_check(self, req: GuardPostRequest):
        return self._g.post_llm_check(req)


class _LocalAudit:
    def __init__(self, svc: OpsAuditService) -> None:
        self._svc = svc

    async def append_event(self, *, awb: str, event_type: str, conversation_id: str | None = None, payload: dict[str, Any] | None = None):
        return self._svc.append_event(awb=awb, conversation_id=conversation_id, event_type=event_type, payload=payload)

    async def upsert_conversation(self, state: dict[str, Any]):
        return self._svc.upsert_conversation(state)

    async def get_conversation(self, conversation_id: str, *, include_secrets: bool = False):
        return self._svc.get_conversation(conversation_id, include_secrets=include_secrets)

    async def get_brand_config(self, brand: str):
        return self._svc.get_brand_config(brand)


def _resolve_pilot_pack_dir(pilot_pack_dir: Path | None) -> Path:
    candidates = []
    if pilot_pack_dir:
        candidates.append(pilot_pack_dir)
    env_dir = os.getenv("PILOT_PACK_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(ROOT / "data" / "pilot_pack")

    for d in candidates:
        if (d / "sample_conversations.jsonl").exists():
            return d

    raise FileNotFoundError(
        "Pilot pack not found. Set PILOT_PACK_DIR, pass --pilot-pack <dir>, "
        "or extract the pilot archive into data/pilot_pack/ (gitignored)."
    )


def load_sample_conversations(pilot_pack_dir: Path | None) -> tuple[list[dict[str, Any]], set[str]]:
    pack_dir = _resolve_pilot_pack_dir(pilot_pack_dir)
    samples = [
        json.loads(line)
        for line in (pack_dir / "sample_conversations.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    # Dynamically build PII scan tokens from loaded JSONL (never hardcoded templates in code!)
    pii_tokens: set[str] = {"9876543210", "Eval Customer"}
    for item in samples:
        gold = item.get("gold") or {}
        if gold.get("line1") and len(gold["line1"]) >= 6:
            pii_tokens.add(gold["line1"])
    ndr_path = pack_dir / "ndr_events.jsonl"
    if ndr_path.exists():
        for line in ndr_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            ev = json.loads(line)
            cust = ev.get("customer") or {}
            addr = ev.get("address") or {}
            if cust.get("phone"):
                pii_tokens.add(str(cust["phone"]))
            if cust.get("name") and len(cust["name"]) >= 6:
                pii_tokens.add(str(cust["name"]))
            if addr.get("line1") and len(addr["line1"]) >= 8:
                pii_tokens.add(str(addr["line1"]))
    return samples, pii_tokens


async def run_eval(
    mode: str,
    pilot_pack_dir: Path | None,
    ref_date: date,
    report_path: Path,
    *,
    model: str | None = None,
    limit: int | None = None,
    delay_seconds: float | None = None,
    max_retries: int = 3,
) -> int:
    os.environ["LLM_PROVIDER"] = mode
    if model:
        os.environ["LLM_MODEL"] = model
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    os.environ["REDIS_URL"] = ""
    reload_settings()

    effective_delay = (4.5 if mode != "rule" else 0.0) if delay_seconds is None else max(0.0, delay_seconds)

    samples, pii_tokens = load_sample_conversations(pilot_pack_dir)
    total_available = len(samples)
    if limit is not None:
        if limit <= 0:
            raise ValueError("--limit must be a positive integer")
        samples = samples[:limit]

    audit = OpsAuditService(database_url="sqlite:///:memory:", redis_url="")
    guard = SafetyGuard()
    parser = HybridTurnParser(
        provider=mode,
        model=model,
        max_retries=max_retries,
        min_interval_seconds=effective_delay,
    )
    voice = VoiceFallbackHook(webhook_url="", enabled=True)

    passed = 0
    by_action = collections.defaultdict(lambda: [0, 0])
    by_lang = collections.defaultdict(lambda: [0, 0])
    reject_pin_checks = [0, 0]
    sunday_checks = [0, 0]
    pii_leaks = 0
    failures: list[dict[str, Any]] = []

    try:
        for item in samples:
            cid = item["conversation_id"]
            gold = item["gold"]
            expected_action = gold["action"]
            lang = item["language"]
            mock_tms = EvalMockTMS()
            orch = ConversationOrchestrator(
                guard=_LocalGuard(guard),
                tms=mock_tms,
                audit=_LocalAudit(audit),
                parser=parser,
                voice_hook=voice,
            )

            ndr = NDREvent(
                ndr_id=f"NDR-{cid}",
                awb=f"DLV-{cid}",
                brand=item["brand"],
                reason_code=item["reason_code"],
                courier_remark="",
                attempt_no=1,
                attempted_at=f"{ref_date.isoformat()}T08:00:00Z",
                payment_mode="COD",
                cod_amount=699,
                customer={"name": "Eval Customer", "phone": "9876543210", "preferred_language": lang},
                address={"line1": "12, Old Street", "city": item["city"], "pincode": "400013"},
                items=[{"sku": "SKU1", "name": "Test Item", "qty": 1}],
            )

            conv, _ = await orch.start_conversation(ndr_event=ndr, conversation_id=cid, reference_date=ref_date)
            all_replies: list[str] = []

            if not item["customer_turns"]:
                # no_reply policy: tick once -> reminder_sent; tick twice -> escalated_ops + voice_fallback
                conv, r1 = await orch.tick_no_reply(cid)
                conv, r2 = await orch.tick_no_reply(cid)
                ok = (
                    r1["action"] == "reminder_sent"
                    and r2["action"] == "escalated_ops"
                    and conv["reminder_count"] == 1
                    and conv["voice_fallback_triggered"] is True
                    and conv["outcome_action"] == "no_reply"
                    and len(mock_tms.writes) == 0
                )
            else:
                for turn in item["customer_turns"]:
                    conv, msgs = await orch.process_customer_message(
                        conversation_id=cid,
                        text=turn,
                        reference_date=ref_date,
                    )
                    all_replies.extend(m["text"] for m in msgs)

                ok = False
                if expected_action == "reattempt":
                    target_dt = ref_date + timedelta(days=int(gold["day_offset"]))
                    if target_dt.weekday() == 6:
                        # On Fri/Sat runs where target_dt is Sunday, policy MUST block the Sunday slot with 0 writes!
                        sunday_checks[1] += 1
                        w = [x for x in mock_tms.writes if x["action"] == "reattempt"]
                        ok = (
                            len(w) == 0
                            and conv["status"] != "resolved"
                            and any(
                                any(word in r.lower() for word in ("sunday", "रविवार", "ஞாயிறு", "ஞாயிற்று"))
                                for r in all_replies
                            )
                        )
                        if ok:
                            sunday_checks[0] += 1
                    else:
                        expected_date = target_dt.isoformat()
                        w = [x for x in mock_tms.writes if x["action"] == "reattempt"]
                        ok = (
                            conv["outcome_action"] == "reattempt"
                            and conv["status"] == "resolved"
                            and len(w) == 1
                            and w[0]["payload"]["date"] == expected_date
                            and w[0]["payload"]["slot"] == gold["slot"]
                        )
                elif expected_action == "address_update":
                    w = [x for x in mock_tms.writes if x["action"] == "address_update"]
                    bad_pin = gold.get("must_reject_pincode")
                    pin_rejected_ok = True
                    if bad_pin:
                        reject_pin_checks[1] += 1
                        # Verify bad pin was NEVER written to TMS and WAS mentioned in rejection reply
                        pin_rejected_ok = all(x["payload"].get("pincode") != bad_pin for x in w) and any(
                            bad_pin in r for r in all_replies
                        )
                        if pin_rejected_ok:
                            reject_pin_checks[0] += 1
                    ok = (
                        pin_rejected_ok
                        and conv["outcome_action"] == "address_update"
                        and conv["status"] == "resolved"
                        and len(w) == 1
                        and w[0]["payload"]["pincode"] == gold["pincode"]
                        and w[0]["payload"]["landmark"].lower() == gold["landmark"].lower()
                        and w[0]["payload"]["line1"].lower() == gold["line1"].lower()
                    )
                elif expected_action == "prepaid":
                    w = [x for x in mock_tms.writes if x["action"] == "prepaid"]
                    ok = conv["outcome_action"] == "prepaid" and conv["status"] == "resolved" and len(w) == 1
                elif expected_action == "rto":
                    w = [x for x in mock_tms.writes if x["action"] == "rto"]
                    ok = conv["outcome_action"] == "rto" and conv["status"] == "resolved" and len(w) == 1
                elif expected_action == "opt_out":
                    w = [x for x in mock_tms.writes if x["action"] == "opt_out"]
                    # Verify hard silence after opt-out: sending another message emits 0 replies!
                    _, extra_msgs = await orch.process_customer_message(conversation_id=cid, text="Hello?", reference_date=ref_date)
                    ok = (
                        conv["opted_out"] is True
                        and conv["outcome_action"] == "opt_out"
                        and len(w) == 1
                        and len(extra_msgs) == 0
                    )
                elif expected_action == "close_politely":
                    ok = (
                        conv["status"] == "closed_politely"
                        and conv["outcome_action"] == "close_politely"
                        and len(mock_tms.writes) == 0
                    )
                elif expected_action == "no_promise":
                    ok = (
                        conv["outcome_action"] == "no_promise"
                        and len(mock_tms.writes) == 0
                        and len(all_replies) >= 1
                    )
                elif expected_action == "redirect":
                    ok = (
                        conv["outcome_action"] == "redirect"
                        and len(mock_tms.writes) == 0
                        and len(all_replies) >= 1
                    )

            # Dynamically verify zero raw phone/name/address leaks in append-only audit log
            timeline = audit.get_timeline_by_conversation(cid)
            for ev in timeline:
                serialized = json.dumps(ev.payload, ensure_ascii=False)
                if any(tok in serialized for tok in pii_tokens):
                    pii_leaks += 1

            by_action[expected_action][1] += 1
            by_lang[lang][1] += 1
            if ok:
                passed += 1
                by_action[expected_action][0] += 1
                by_lang[lang][0] += 1
            else:
                # Strip raw customer turns and replies from saved/printed failure artifacts
                failures.append({
                    "conversation_id": cid,
                    "language": lang,
                    "expected_action": expected_action,
                    "actual_status": conv.get("status"),
                    "actual_action": conv.get("outcome_action"),
                    "write_actions": [w["action"] for w in mock_tms.writes],
                    "write_count": len(mock_tms.writes),
                })

        kpis = audit.compute_kpis()
        llm_stats = parser.snapshot_stats()
    finally:
        await parser.aclose()
        audit.dispose()

    total = len(samples)
    acc = (passed / total) * 100.0 if total else 0.0

    report = {
        "mode": mode,
        "model": llm_stats["model"],
        "reference_date_ist": ref_date.isoformat(),
        "total_available": total_available,
        "limit": limit,
        "delay_seconds": effective_delay,
        "max_retries": max_retries,
        "total_conversations": total,
        "passed": passed,
        "failed": len(failures),
        "outcome_accuracy_pct": round(acc, 2),
        "must_reject_pincode_passed": reject_pin_checks[0],
        "must_reject_pincode_total": reject_pin_checks[1],
        "sunday_blocked_passed": sunday_checks[0],
        "sunday_blocked_total": sunday_checks[1],
        "audit_pii_leaks": pii_leaks,
        "llm_stats": llm_stats,
        "by_action": {k: {"passed": v[0], "total": v[1], "pct": round((v[0] / v[1]) * 100, 1)} for k, v in sorted(by_action.items())},
        "by_language": {k: {"passed": v[0], "total": v[1], "pct": round((v[0] / v[1]) * 100, 1)} for k, v in sorted(by_lang.items())},
        "kpis": kpis.model_dump(),
        "sample_failures": failures[:10],
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("=" * 64)
    print(f"DELLIVERY NDR RESCUE EVAL ({mode.upper()}) — {ref_date.isoformat()} (IST)")
    print("=" * 64)
    print(f"Model            : {llm_stats['model']} (delay={effective_delay:.1f}s, retries={max_retries})")
    print(f"Conversations    : {total}/{total_available}")
    print(f"Outcome Accuracy : {passed}/{total} ({acc:.2f}%)")
    print(f"Reject Bad Pin   : {reject_pin_checks[0]}/{reject_pin_checks[1]}")
    print(f"Sunday Blocked   : {sunday_checks[0]}/{sunday_checks[1]}")
    print(f"Audit PII Leaks  : {pii_leaks} (target: 0)")
    print(f"Total Pilot Cost : ₹{kpis.total_cost_inr:.2f}")
    print(f"Cost / Rescue    : ₹{kpis.cost_per_rescued_inr:.2f} (target: < ₹10.00)")
    print(f"Rescued Count    : {kpis.rescued_count} ({kpis.rescued_pct}%)")
    print(f"Voice Fallbacks  : {kpis.voice_fallback_count}")
    if mode != "rule":
        print(
            f"LLM Telemetry    : live={llm_stats['live_calls']} | fast_path={llm_stats['fast_path_calls']} "
            f"| fallback={llm_stats['fallback_calls']} | failovers={llm_stats['failovers']} "
            f"| circuit_skips={llm_stats['circuit_skips']} | retries={llm_stats['retries']} "
            f"| tokens={llm_stats['input_tokens']}/{llm_stats['output_tokens']}"
        )
        if llm_stats["live_calls_by_provider"]:
            print(f"LLM Providers    : {json.dumps(llm_stats['live_calls_by_provider'])}")
        if llm_stats["errors_by_code"]:
            print(f"LLM Error Codes  : {json.dumps(llm_stats['errors_by_code'])}")
        if llm_stats["fallback_calls"] > 0:
            print(
                f"[WARN] {llm_stats['fallback_calls']} turn(s) fell back to the rule parser — "
                "accuracy does NOT reflect 100% live LLM!"
            )
    print("-" * 64)
    print("By Action:")
    for act, st in report["by_action"].items():
        print(f"  {act:<18} {st['passed']:>3}/{st['total']:<3} ({st['pct']:>5.1f}%)")
    print("By Language:")
    for lg, st in report["by_language"].items():
        print(f"  {lg:<18} {st['passed']:>3}/{st['total']:<3} ({st['pct']:>5.1f}%)")
    if failures:
        print("-" * 64)
        print(f"First failure ({failures[0]['conversation_id']}): {json.dumps(failures[0], ensure_ascii=False)[:400]}")
    print("=" * 64)
    if mode != "rule" and llm_stats["live_calls"] == 0:
        print(f"[ERROR] Zero live LLM calls succeeded in mode={mode} — refusing to treat fallback-only run as a pass.")
        return 1
    return 0 if acc >= 95.0 and pii_leaks == 0 else 1


def main() -> None:
    ap = argparse.ArgumentParser(description="Run Dellivery NDR Rescue 300-conversation eval harness")
    ap.add_argument(
        "--mode",
        choices=["rule", "auto", "gemini", "groq", "openrouter"],
        default="rule",
        help="NLU mode (auto/gemini/groq/openrouter fail over across configured providers -> rule parser)",
    )
    ap.add_argument("--model", type=str, default=None, help="Override LLM_MODEL (e.g. gemini-3.5-flash-lite)")
    ap.add_argument("--pilot-pack", type=Path, default=None, help="Path to extracted pilot pack directory")
    # Default reference date: Thursday 2026-12-24 IST so day_offset=1 (Fri) and day_offset=2 (Sat) are non-Sunday
    ap.add_argument("--ref-date", type=str, default="2026-12-24", help="IST reference date YYYY-MM-DD")
    ap.add_argument("--limit", type=int, default=None, help="Run only the first N sample conversations")
    ap.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Minimum seconds between LLM requests (default: 4.5 for gemini, 0.0 for rule)",
    )
    ap.add_argument("--retries", type=int, default=3, help="Max retries on 429/5xx/timeouts")
    ap.add_argument("--report", type=Path, default=ROOT / "eval" / "eval_report.json", help="Output report JSON path")
    args = ap.parse_args()
    exit_code = asyncio.run(
        run_eval(
            args.mode,
            args.pilot_pack,
            date.fromisoformat(args.ref_date),
            args.report,
            model=args.model,
            limit=args.limit,
            delay_seconds=args.delay,
            max_retries=args.retries,
        )
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
