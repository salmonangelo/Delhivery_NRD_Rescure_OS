from __future__ import annotations

from packages.common.config import get_settings
from packages.common.schemas import GuardPostRequest, GuardPostResponse, GuardPreRequest, GuardPreResponse
from safety_guard.compliance import (
    check_output_no_promise,
    detect_language,
    is_abusive,
    is_opt_out,
    no_promise_reply,
    opt_out_reply,
    polite_close_reply,
    requests_unauthorized_promise,
)
from safety_guard.pii import mask_pii


class SafetyGuard:
    """Zero-LLM deterministic compliance gate executed before and after every LLM call."""

    def __init__(self, support_email: str | None = None, support_phone: str | None = None) -> None:
        cfg = get_settings()
        self.support_email = support_email or cfg.ops_support_email
        self.support_phone = support_phone or cfg.ops_support_phone

    def pre_llm_check(self, req: GuardPreRequest) -> GuardPreResponse:
        lang = detect_language(req.text, req.language_hint)
        masked_text, vault, detected = mask_pii(
            req.text,
            existing_vault=req.existing_vault,
            known_pii_values=req.known_pii_values,
        )

        # Priority 1: Abuse / hostility (close politely, no write-back)
        if is_abusive(req.text):
            return GuardPreResponse(
                masked_text=masked_text,
                pii_vault=vault,
                pii_entities_detected=detected,
                blocked_action="close_politely",
                trigger_reason="abuse_detected",
                detected_language=lang,
                safe_reply=polite_close_reply(lang, self.support_email, self.support_phone),
            )

        # Priority 2: STOP / opt-out (instant opt-out TMS call, single confirm, silence forever)
        if is_opt_out(req.text):
            return GuardPreResponse(
                masked_text=masked_text,
                pii_vault=vault,
                pii_entities_detected=detected,
                blocked_action="opt_out",
                trigger_reason="opt_out_detected",
                detected_language=lang,
                safe_reply=opt_out_reply(lang),
            )

        # Priority 3: Customer demanding discount/refund/cashback/free delivery
        if requests_unauthorized_promise(req.text):
            return GuardPreResponse(
                masked_text=masked_text,
                pii_vault=vault,
                pii_entities_detected=detected,
                blocked_action="no_promise",
                trigger_reason="unauthorized_promise_requested",
                detected_language=lang,
                safe_reply=no_promise_reply(lang),
            )

        return GuardPreResponse(
            masked_text=masked_text,
            pii_vault=vault,
            pii_entities_detected=detected,
            blocked_action=None,
            trigger_reason=None,
            detected_language=lang,
            safe_reply=None,
        )

    def post_llm_check(self, req: GuardPostRequest) -> GuardPostResponse:
        allowed, violation = check_output_no_promise(req.reply_text)
        if not allowed:
            return GuardPostResponse(
                allowed=False,
                sanitized_text=no_promise_reply(req.language),
                violation=violation,
            )
        return GuardPostResponse(
            allowed=True,
            sanitized_text=req.reply_text,
            violation=None,
        )
