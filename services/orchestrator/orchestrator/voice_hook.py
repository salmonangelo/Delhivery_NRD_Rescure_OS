from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from packages.common.config import get_settings

logger = logging.getLogger(__name__)


class VoiceFallbackHook:
    """Outbound voice call fallback hook triggered when a customer stays silent after 1 reminder.

    Ready for Exotel / Knowlarity / Vobiz webhook integration via VOICE_FALLBACK_WEBHOOK_URL.
    When unset, logs a deterministic queued trigger with zero PII exposure.
    """

    def __init__(self, webhook_url: str | None = None, enabled: bool | None = None) -> None:
        cfg = get_settings()
        self.webhook_url = webhook_url if webhook_url is not None else cfg.voice_fallback_webhook_url
        self.enabled = cfg.voice_fallback_enabled if enabled is None else enabled

    async def trigger(
        self,
        *,
        conversation_id: str,
        awb: str,
        brand: str,
        language: str,
        reason_code: str,
        attempt_no: int,
    ) -> dict[str, Any]:
        payload = {
            "event": "outbound_voice_fallback",
            "conversation_id": conversation_id,
            "awb": awb,
            "brand": brand,
            "language": language,
            "reason_code": reason_code,
            "attempt_no": attempt_no,
            "triggered_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        }

        if not self.enabled:
            return {**payload, "status": "disabled", "provider": "none"}

        if self.webhook_url:
            try:
                async with httpx.AsyncClient(timeout=6.0) as client:
                    resp = await client.post(self.webhook_url, json=payload)
                    return {
                        **payload,
                        "status": "dispatched" if resp.status_code < 400 else "webhook_error",
                        "http_status": resp.status_code,
                        "provider": "webhook",
                    }
            except Exception as exc:
                logger.warning("Voice fallback webhook failed for %s: %s", awb, exc)
                return {**payload, "status": "webhook_error", "error": str(exc)[:200], "provider": "webhook"}

        return {**payload, "status": "queued", "provider": "mock_voice_gateway"}
