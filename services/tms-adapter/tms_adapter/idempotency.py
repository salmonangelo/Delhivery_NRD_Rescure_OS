from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from packages.common.schemas import TMSShipment


def compute_idempotency_key(awb: str, ndr_id: str, action: str, payload: dict[str, Any]) -> str:
    """Compute a deterministic Idempotency-Key for a TMS write operation."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    raw = f"{awb}:{ndr_id}:{action}:{canonical}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class IdempotencyStore:
    """Durable SQLite ledger tracking every TMS write attempt and verification state.

    Guarantees:
    - Same `(awb, ndr_id, action, payload)` always maps to the same `Idempotency-Key`.
    - Already-verified writes return deduplicated immediately without re-POSTing.
    - Pending/ambiguous writes trigger a read-after-write GET check before retrying.
    """

    def __init__(self, db_path: str = "./data/runtime/tms_idempotency.db") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS write_attempts (
                    idempotency_key TEXT PRIMARY KEY,
                    awb TEXT NOT NULL,
                    ndr_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    payment_link TEXT,
                    response_json TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_write_attempts_awb ON write_attempts (awb)"
            )
            self._conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_write_attempts_active_awb_action
                ON write_attempts (awb, action)
                WHERE status IN ('pending', 'verified')
                """
            )

    def get(self, idempotency_key: str) -> dict[str, Any] | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM write_attempts WHERE idempotency_key = ?", (idempotency_key,)
            )
            row = cur.fetchone()
            return dict(row) if row else None

    def get_active_by_awb_action(self, awb: str, action: str) -> dict[str, Any] | None:
        """Return any existing pending or verified write for (awb, action), independent of ndr_id/payload."""
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT * FROM write_attempts
                WHERE awb = ? AND action = ? AND status IN ('pending', 'verified')
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (awb, action),
            )
            row = cur.fetchone()
            return dict(row) if row else None

    def record_attempt(self, idempotency_key: str, awb: str, ndr_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        now = _utc_now()
        payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        with self._lock:
            existing = self.get(idempotency_key)
            with self._conn:
                if existing is None:
                    self._conn.execute(
                        """
                        INSERT INTO write_attempts (
                            idempotency_key, awb, ndr_id, action, payload_json,
                            status, attempt_count, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 'pending', 1, ?, ?)
                        """,
                        (idempotency_key, awb, ndr_id, action, payload_json, now, now),
                    )
                else:
                    self._conn.execute(
                        """
                        UPDATE write_attempts
                        SET attempt_count = attempt_count + 1, updated_at = ?
                        WHERE idempotency_key = ?
                        """,
                        (now, idempotency_key),
                    )
            return self.get(idempotency_key) or {}

    def mark_verified(
        self,
        idempotency_key: str,
        response_data: dict[str, Any] | None = None,
        payment_link: str | None = None,
    ) -> None:
        now = _utc_now()
        resp_json = json.dumps(response_data, ensure_ascii=False) if response_data is not None else None
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE write_attempts
                SET status = 'verified', payment_link = COALESCE(?, payment_link),
                    response_json = COALESCE(?, response_json), last_error = NULL, updated_at = ?
                WHERE idempotency_key = ?
                """,
                (payment_link, resp_json, now, idempotency_key),
            )

    def mark_failed(self, idempotency_key: str, error: str, terminal: bool = False) -> None:
        now = _utc_now()
        status = "failed" if terminal else "pending"
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE write_attempts
                SET status = ?, last_error = ?, updated_at = ?
                WHERE idempotency_key = ?
                """,
                (status, error[:500], now, idempotency_key),
            )

    def list_by_awb(self, awb: str) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM write_attempts WHERE awb = ? ORDER BY created_at ASC", (awb,)
            )
            return [dict(r) for r in cur.fetchall()]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def verify_write_on_shipment(shipment: TMSShipment, action: str, payload: dict[str, Any]) -> bool:
    """Read-after-write predicate verified against live Mock TMS sandbox timeline events."""
    if action == "reattempt":
        target_date = payload.get("date")
        target_slot = payload.get("slot")
        if (
            shipment.next_attempt
            and shipment.next_attempt.get("date") == target_date
            and shipment.next_attempt.get("slot") == target_slot
        ):
            return True
        expected_prefix = f"{target_date} {target_slot}"
        return any(
            item.event == "REATTEMPT_SCHEDULED" and item.detail.startswith(expected_prefix)
            for item in shipment.timeline
        )

    if action == "address_update":
        line1 = (payload.get("line1") or "").strip()
        pincode = (payload.get("pincode") or "").strip()
        if (
            shipment.address.pincode == pincode
            and shipment.address.line1.strip().lower() == line1.lower()
        ):
            return True
        return any(
            item.event == "ADDRESS_UPDATED" and pincode in item.detail and line1.lower() in item.detail.lower()
            for item in shipment.timeline
        )

    if action == "prepaid":
        if shipment.payment_mode == "PREPAID_PENDING":
            return True
        return any(item.event == "PAYMENT_LINK_SENT" for item in shipment.timeline)

    if action == "rto":
        if shipment.status == "RTO_CONFIRMED":
            return True
        return any(item.event == "RTO_CONFIRMED" for item in shipment.timeline)

    if action == "opt_out":
        if shipment.opted_out:
            return True
        return any(item.event == "CUSTOMER_OPTED_OUT" for item in shipment.timeline)

    return False
