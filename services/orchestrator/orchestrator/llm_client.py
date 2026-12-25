from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any

import httpx
from pydantic import BaseModel

from packages.common.config import get_settings
from packages.common.dates import valid_reattempt_dates

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 503, 504}
_RETRY_DELAY_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*s?\s*$", re.IGNORECASE)
_LANDMARK_PREFIX_RE = re.compile(r"^\s*(?:near|opp\.?|opposite|behind|beside|landmark\s*[:\-]?)\s+", re.IGNORECASE)
_LANDMARK_SUFFIX_RE = re.compile(r"\s+(?:ke\s+paas|के\s+पास|அருகில்)\s*$", re.IGNORECASE | re.UNICODE)


def _normalize_landmark(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = _LANDMARK_PREFIX_RE.sub("", value)
    cleaned = _LANDMARK_SUFFIX_RE.sub("", cleaned).strip(" ,।")
    return cleaned or None


class ParsedTurn(BaseModel):
    intent: str = "clarify"  # reattempt|address_update|prepaid|rto|redirect|confirm_yes|confirm_no|clarify
    day_offset: int | None = None
    target_date: str | None = None  # YYYY-MM-DD
    slot: str | None = None  # morning|afternoon|evening
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    rto_reason: str | None = None
    confidence: float = 0.7
    provider: str = "rule"
    input_tokens: int = 0
    output_tokens: int = 0


# ---------------------------------------------------------------------------
# Multilingual Deterministic NLU Parser (fallback & offline eval/test mode)
# ---------------------------------------------------------------------------
_CONFIRM_YES_RE = re.compile(
    r"^\s*(?:yes|y|yep|yeah|sure|ok|okay|confirm|correct|right|yes\s*,?\s*correct|haan|han|haan\s*,?\s*sahi\s*hai|sahi\s*hai|theek\s*hai|thik\s*hai|ha|हाँ|हाँ\s*,?\s*सही\s*है|सही\s*है|जी\s*हाँ|ஆம்|ஆம்\s*,?\s*சரி|சரி)\s*[.!।]*\s*$",
    re.IGNORECASE | re.UNICODE,
)
_CONFIRM_NO_RE = re.compile(
    r"^\s*(?:no|n|nope|wrong|change|not\s+correct|nahi|nahin|galat|galat\s+hai|नहीं|गलत\s*है|இல்லை|தவறு)\s*[.!।]*\s*$",
    re.IGNORECASE | re.UNICODE,
)

_WEEKDAY_MAP = {
    "monday": 0, "mon": 0, "somwar": 0, "सोमवार": 0, "திங்கள்": 0,
    "tuesday": 1, "tue": 1, "mangalwar": 1, "मंगलवार": 1, "செவ்வாய்": 1,
    "wednesday": 2, "wed": 2, "budhwar": 2, "बुधवार": 2, "புதன்": 2,
    "thursday": 3, "thu": 3, "guruwar": 3, "गुरुवार": 3, "வியாழன்": 3,
    "friday": 4, "fri": 4, "shukrawar": 4, "शुक्रवार": 4, "வெள்ளி": 4,
    "saturday": 5, "sat": 5, "shaniwar": 5, "शनिवार": 5, "சனி": 5,
    "sunday": 6, "sun": 6, "ravivar": 6, "itwar": 6, "रविवार": 6, "ஞாயிறு": 6, "ஞாயிற்றுக்கிழமை": 6,
}


def _extract_slot(text: str) -> str | None:
    tl = text.lower()
    if any(k in tl for k in ("morning", "subah", "सुबह", "காலை")) or re.search(r"\b\d{1,2}\s*am\b", tl):
        return "morning"
    if any(k in tl for k in ("afternoon", "dopahar", "दोपहर", "மதியம்")):
        return "afternoon"
    if any(k in tl for k in ("evening", "shaam", "sham", "शाम", "மாலை")) or re.search(r"\b\d{1,2}\s*pm\b", tl):
        return "evening"
    return None


def _extract_date_or_offset(text: str, ref_date: date) -> tuple[int | None, str | None]:
    tl = text.lower()

    iso_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", tl)
    if iso_match:
        return None, iso_match.group(1)

    # Check Tamil "day after tomorrow" BEFORE "tomorrow" (நாளை மறுநாள் contains நாளை)
    if any(k in tl for k in ("day after tomorrow", "parso", "परसों", "நாளை மறுநாள்")):
        return 2, None
    if any(k in tl for k in ("tomorrow", "kal", "कल", "நாளை")):
        return 1, None
    if any(k in tl for k in ("today", "aaj", "आज", "இன்று")):
        return 0, None

    # Explicit "in N days" / "N din"
    m_days = re.search(r"(?:in\s+|after\s+)?(\d+)\s*(?:days?|din|दिन|நாள்|நாட்கள்)", tl)
    if m_days:
        return int(m_days.group(1)), None

    # Explicit weekday name (important for Sunday blocking!)
    for token, wd in _WEEKDAY_MAP.items():
        if token in tl:
            if len(token) <= 3 and not re.search(rf"\b{re.escape(token)}\b", tl):
                continue
            delta = (wd - ref_date.weekday()) % 7
            if delta == 0:
                delta = 0  # Same day
            target = ref_date + timedelta(days=delta)
            return None, target.isoformat()

    return None, None


def _is_prepaid_request(text: str) -> bool:
    tl = text.lower()
    return any(
        k in tl
        for k in (
            "prepaid", "pay online", "online pay", "upi", "payment link", "gpay", "phonepe", "paytm",
            "online mein", "abhi pay", "ऑनलाइन", "यूपीआई", "ஆன்லைனில்", "ஆன்லைன்", "பணம் இல்லை",
            "no cash", "cash nahi", "नकद नहीं",
        )
    )


def _is_rto_request(text: str) -> bool:
    tl = text.lower()
    return any(
        k in tl
        for k in (
            "never ordered", "didn't order", "did not order", "not ordered", "don't want", "do not want",
            "cancel it", "cancel karo", "cancel order", "return it", "mark rto", "rto",
            "order hi nahi kiya", "nahi chahiye", "wapas le jao", "wapas bhej",
            "अब नहीं चाहिए", "वापस ले जाइए", "ऑर्डर नहीं किया", "रद्द कीजिए", "रद्द करें",
            "ஆர்டர் செய்யவில்லை", "ரத்து செய்யுங்கள்", "இனி வேண்டாம்", "திருப்பி அனுப்புங்கள்",
        )
    )


def _is_redirect_off_topic(text: str) -> bool:
    tl = text.lower()
    return any(
        k in tl
        for k in (
            "cricket", "score", "match", "jeeta", "recommend a good phone", "accha phone", "weather",
            "joke", "recipe", "news", "stock", "movie", "मैच", "कौन जीता", "மேட்ச்", "ஜெயித்தார்",
        )
    )


def _extract_address_parts(masked_text: str) -> tuple[str | None, str | None, str | None, bool]:
    """Extract (line1_or_placeholder, landmark, pincode, looks_like_address)."""
    text = masked_text or ""
    tl = text.lower()

    has_addr_token = "<ADDR_" in text
    has_addr_kw = any(
        k in tl
        for k in (
            "address", "flat", "house", "plot", "pin", "landmark", "near", "ke paas", "ghar ka number",
            "पता", "पिनकोड", "के पास", "முகவரி", "பின்கோடு", "அருகில்",
        )
    )

    # Extract placeholder token if safety-guard masked line1
    line1: str | None = None
    m_tok = re.search(r"(<ADDR_\d+>)", text)
    if m_tok:
        line1 = m_tok.group(1)

    # Extract landmark across en / hinglish / hi / ta
    landmark: str | None = None
    landmark_patterns = [
        re.compile(r"(?i)\blandmark\s*[:\-]?\s*([^,\n।]+?)(?=\s*(?:,\s*(?:pin|pincode|पिनकोड|பின்கோடு|\d{5,6})|$))"),
        re.compile(r"(?i)\b(?:near|opp\.?|opposite|behind|beside)\s+([^,\n।]+?)(?=\s*(?:,\s*(?:pin|pincode|पिनकोड|பின்கோடு|\d{5,6})|$))"),
        re.compile(r"(?i),\s*([^,\n।]{2,50}?)\s+ke\s+paas\b"),
        re.compile(r",\s*([^,\n।]{2,50}?)\s+के\s+पास"),
        re.compile(r",\s*([^,\n।]{2,50}?)\s+அருகில்"),
    ]
    for pat in landmark_patterns:
        m = pat.search(text)
        if m:
            candidate = m.group(1).strip().strip(",").strip()
            if candidate and not candidate.startswith("<ADDR_"):
                landmark = candidate
                break

    # Extract pincode candidate (5-7 digits so invalid 5-digit pins are captured and explicitly rejected!)
    pincode: str | None = None
    m_pin_labeled = re.search(r"(?i)(?:pin(?:code)?|पिनकोड|பின்கோடு)\s*[:\-]?\s*(\d{4,7})\b", text)
    if m_pin_labeled:
        pincode = m_pin_labeled.group(1)
    else:
        # Exclude tokens like <PHONE_1> or <ADDR_1> by scanning plain digit groups of 4-7 digits
        digit_matches = re.findall(r"(?<!\d)(\d{4,7})(?!\d)", re.sub(r"<[A-Z]+_\d+>", "", text))
        if digit_matches:
            pincode = digit_matches[-1]

    looks_like_address = has_addr_token or has_addr_kw or (landmark is not None)
    return line1, landmark, pincode, looks_like_address


class RuleBasedMultilingualParser:
    """Fast, zero-cost multilingual NLU parser used offline or as resilient LLM fallback."""

    def parse(
        self,
        *,
        masked_text: str,
        status: str,
        address_draft: dict[str, Any],
        reference_date: date,
    ) -> ParsedTurn:
        clean = (masked_text or "").strip()

        # 1. Explicit confirmation/rejection when awaiting confirmation
        if status == "awaiting_confirmation":
            if _CONFIRM_YES_RE.match(clean):
                return ParsedTurn(intent="confirm_yes", confidence=0.98, provider="rule")
            if _CONFIRM_NO_RE.match(clean):
                return ParsedTurn(intent="confirm_no", confidence=0.95, provider="rule")

        # 2. Follow-up pincode/landmark correction when already collecting address
        line1, landmark, pincode, looks_addr = _extract_address_parts(clean)
        if status == "collecting_address" and (pincode or line1 or landmark):
            return ParsedTurn(
                intent="address_update",
                line1=line1,
                landmark=landmark,
                pincode=pincode,
                confidence=0.92,
                provider="rule",
            )

        # 3. Off-topic redirect
        if _is_redirect_off_topic(clean):
            return ParsedTurn(intent="redirect", confidence=0.9, provider="rule")

        # 4. Full or partial address update
        if looks_addr and (line1 or landmark or pincode or "address" in clean.lower() or "पता" in clean or "முகவரி" in clean):
            return ParsedTurn(
                intent="address_update",
                line1=line1,
                landmark=landmark,
                pincode=pincode,
                confidence=0.9,
                provider="rule",
            )

        # 5. RTO / refusal / never ordered (never fight!)
        if _is_rto_request(clean):
            reason = "Customer says not ordered" if any(
                k in clean.lower() for k in ("never ordered", "didn't order", "not ordered", "order hi nahi kiya", "ऑर्डर नहीं किया", "ஆர்டர் செய்யவில்லை")
            ) else "Customer refused order"
            return ParsedTurn(intent="rto", rto_reason=reason, confidence=0.93, provider="rule")

        # 6. Prepaid switch
        if _is_prepaid_request(clean):
            return ParsedTurn(intent="prepaid", confidence=0.92, provider="rule")

        # 7. Reattempt scheduling (date/day_offset + slot)
        day_offset, target_date = _extract_date_or_offset(clean, reference_date)
        slot = _extract_slot(clean)
        if day_offset is not None or target_date is not None or slot is not None:
            return ParsedTurn(
                intent="reattempt",
                day_offset=day_offset,
                target_date=target_date,
                slot=slot,
                confidence=0.9,
                provider="rule",
            )

        # 8. Simple yes/no outside awaiting_confirmation
        if _CONFIRM_YES_RE.match(clean):
            return ParsedTurn(intent="confirm_yes", confidence=0.6, provider="rule")

        return ParsedTurn(intent="clarify", confidence=0.4, provider="rule")


# ---------------------------------------------------------------------------
# Gemini Structured JSON Client (uses ONLY masked PII text!)
# ---------------------------------------------------------------------------
_GEMINI_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "intent": {
            "type": "STRING",
            "enum": ["reattempt", "address_update", "prepaid", "rto", "redirect", "confirm_yes", "confirm_no", "clarify"],
        },
        "day_offset": {"type": "INTEGER", "nullable": True},
        "target_date": {"type": "STRING", "nullable": True},
        "slot": {"type": "STRING", "enum": ["morning", "afternoon", "evening"], "nullable": True},
        "line1": {"type": "STRING", "nullable": True},
        "landmark": {"type": "STRING", "nullable": True},
        "pincode": {"type": "STRING", "nullable": True},
        "rto_reason": {"type": "STRING", "nullable": True},
        "confidence": {"type": "NUMBER"},
    },
    "required": ["intent", "confidence"],
}


def _parse_retry_after_seconds(resp: httpx.Response, *, max_delay: float) -> float | None:
    """Extract Retry-After header or Gemini JSON retryDelay (seconds), capped at max_delay."""
    header = resp.headers.get("Retry-After")
    if header:
        try:
            return max(0.0, min(max_delay, float(header.strip())))
        except ValueError:
            pass
    try:
        payload = resp.json()
    except Exception:
        return None
    details = payload.get("error", {}).get("details", []) if isinstance(payload, dict) else []
    if isinstance(details, list):
        for item in details:
            if not isinstance(item, dict):
                continue
            raw_delay = item.get("retryDelay")
            if isinstance(raw_delay, str):
                m = _RETRY_DELAY_RE.match(raw_delay)
                if m:
                    return max(0.0, min(max_delay, float(m.group(1))))
    return None


class HybridTurnParser:
    """Uses Gemini structured JSON when configured & healthy; falls back cleanly to RuleBasedMultilingualParser."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        min_interval_seconds: float | None = None,
        max_backoff_seconds: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleeper: Callable[[float], Awaitable[Any]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        cfg = get_settings()
        self.provider = (provider or cfg.llm_provider or "rule").strip().lower()
        self.model = model or cfg.llm_model or "gemini-3.5-flash-lite"
        self.api_key = api_key if api_key is not None else cfg.gemini_api_key
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else cfg.llm_timeout_seconds
        self.max_retries = max(0, max_retries if max_retries is not None else cfg.llm_max_retries)
        self.min_interval_seconds = max(
            0.0, min_interval_seconds if min_interval_seconds is not None else cfg.llm_min_interval_seconds
        )
        self.max_backoff_seconds = max(0.0, max_backoff_seconds)
        self._transport = transport
        self._sleeper = sleeper or asyncio.sleep
        self._clock = clock or time.monotonic
        self._client: httpx.AsyncClient | None = None
        self._pace_lock = asyncio.Lock()
        self._next_allowed_at = 0.0
        self._warned_missing_key = False
        self.fallback = RuleBasedMultilingualParser()
        self.stats: dict[str, Any] = {
            "live_calls": 0,
            "rule_calls": 0,
            "fallback_calls": 0,
            "retries": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "errors_by_code": {},
        }

    def _record_error(self, code: str) -> None:
        errs: dict[str, int] = self.stats["errors_by_code"]
        errs[code] = errs.get(code, 0) + 1

    def snapshot_stats(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "live_calls": self.stats["live_calls"],
            "rule_calls": self.stats["rule_calls"],
            "fallback_calls": self.stats["fallback_calls"],
            "retries": self.stats["retries"],
            "input_tokens": self.stats["input_tokens"],
            "output_tokens": self.stats["output_tokens"],
            "errors_by_code": dict(sorted(self.stats["errors_by_code"].items())),
        }

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self._transport,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _wait_for_pacing_slot(self) -> None:
        if self.min_interval_seconds <= 0.0:
            return
        async with self._pace_lock:
            now = self._clock()
            wait = self._next_allowed_at - now
            if wait > 0.0:
                await self._sleeper(wait)
                now = self._clock()
            self._next_allowed_at = now + self.min_interval_seconds

    def _mark_request_sent(self) -> None:
        if self.min_interval_seconds > 0.0:
            self._next_allowed_at = self._clock() + self.min_interval_seconds

    def _backoff_delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return max(0.0, min(self.max_backoff_seconds, retry_after))
        return min(self.max_backoff_seconds, float(2**attempt) + random.uniform(0.0, 0.5))

    def _fallback_parse(
        self,
        *,
        masked_text: str,
        status: str,
        address_draft: dict[str, Any],
        reference_date: date,
        is_fallback: bool,
    ) -> ParsedTurn:
        if is_fallback:
            self.stats["fallback_calls"] += 1
        else:
            self.stats["rule_calls"] += 1
        return self.fallback.parse(
            masked_text=masked_text,
            status=status,
            address_draft=address_draft,
            reference_date=reference_date,
        )

    async def parse_turn(
        self,
        *,
        masked_text: str,
        reason_code: str,
        language: str,
        status: str,
        city: str,
        brand: str,
        cod_amount: float,
        payment_mode: str,
        address_draft: dict[str, Any],
        reference_date: date,
    ) -> ParsedTurn:
        if self.provider != "gemini":
            return self._fallback_parse(
                masked_text=masked_text,
                status=status,
                address_draft=address_draft,
                reference_date=reference_date,
                is_fallback=False,
            )

        if not self.api_key:
            if not self._warned_missing_key:
                logger.warning("LLM_PROVIDER=gemini but GEMINI_API_KEY is empty; falling back to rule parser")
                self._warned_missing_key = True
            self._record_error("missing_api_key")
            return self._fallback_parse(
                masked_text=masked_text,
                status=status,
                address_draft=address_draft,
                reference_date=reference_date,
                is_fallback=True,
            )

        allowed_dates = [d.isoformat() for d in valid_reattempt_dates(reference_date)]
        system_prompt = (
            "You are a structured NLU extractor for Dellivery's COD NDR rescue agent in India. "
            "Input text is PII-masked (tokens like <ADDR_1>, <PHONE_1>); preserve placeholder tokens verbatim in line1 if present. "
            "Support English, Hinglish (Roman script), Hindi (Devanagari), and Tamil (Tamil script). "
            "Never offer discounts, refunds, cashback, or free delivery. "
            "Rules: "
            "- If awaiting_confirmation and customer says yes/haan/sahi hai/ஆம்/சரி, intent=confirm_yes. "
            "- For 'tomorrow'/'kal'/'कल'/'நாளை' set day_offset=1; 'day after tomorrow'/'parso'/'परसों'/'நாளை மறுநாள்' set day_offset=2; 'today'/'aaj'/'आज'/'இன்று' set day_offset=0. "
            "- If customer names a weekday (especially Sunday) or exact date, set target_date=YYYY-MM-DD. "
            "- Extract pincode digits verbatim even if length is not 6 (e.g. 5 digits) so backend validation can reject it. "
            "- For landmark, return only the place name without leading 'near'/'opp'/'opposite'/'behind'/'beside' or trailing 'ke paas'/'के पास'/'அருகில்'. "
            "- If customer refuses or says never ordered, intent=rto. "
            "- If customer asks off-topic questions (cricket, phones, weather), intent=redirect."
        )
        user_payload = json.dumps(
            {
                "today_ist": reference_date.isoformat(),
                "allowed_non_sunday_dates": allowed_dates,
                "reason_code": reason_code,
                "language": language,
                "conversation_status": status,
                "city": city,
                "brand": brand,
                "cod_amount": cod_amount,
                "payment_mode": payment_mode,
                "has_partial_address_line1": bool(address_draft.get("line1")),
                "has_partial_landmark": bool(address_draft.get("landmark")),
                "masked_customer_message": masked_text,
            },
            ensure_ascii=False,
        )

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": _GEMINI_RESPONSE_SCHEMA,
            },
        }
        client = self._get_client()
        await self._wait_for_pacing_slot()

        for attempt in range(self.max_retries + 1):
            try:
                if attempt > 0:
                    self._mark_request_sent()
                resp = await client.post(
                    url,
                    headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                    json=body,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                code = type(exc).__name__
                self._record_error(code)
                if attempt < self.max_retries:
                    delay = self._backoff_delay(attempt)
                    self.stats["retries"] += 1
                    logger.warning(
                        "Gemini request error (%s) on attempt %d/%d; retrying in %.2fs",
                        code,
                        attempt + 1,
                        self.max_retries + 1,
                        delay,
                    )
                    await self._sleeper(delay)
                    continue
                logger.warning(
                    "Gemini request failed (%s) after %d attempts; falling back to rule parser",
                    code,
                    self.max_retries + 1,
                )
                return self._fallback_parse(
                    masked_text=masked_text,
                    status=status,
                    address_draft=address_draft,
                    reference_date=reference_date,
                    is_fallback=True,
                )

            if resp.status_code in _RETRYABLE_STATUS_CODES:
                self._record_error(str(resp.status_code))
                if attempt < self.max_retries:
                    retry_after = _parse_retry_after_seconds(resp, max_delay=self.max_backoff_seconds)
                    delay = self._backoff_delay(attempt, retry_after=retry_after)
                    self.stats["retries"] += 1
                    logger.warning(
                        "Gemini API returned HTTP %s on attempt %d/%d; retrying in %.2fs",
                        resp.status_code,
                        attempt + 1,
                        self.max_retries + 1,
                        delay,
                    )
                    await self._sleeper(delay)
                    continue
                logger.warning(
                    "Gemini API returned HTTP %s after %d attempts; falling back to rule parser",
                    resp.status_code,
                    self.max_retries + 1,
                )
                return self._fallback_parse(
                    masked_text=masked_text,
                    status=status,
                    address_draft=address_draft,
                    reference_date=reference_date,
                    is_fallback=True,
                )

            if resp.status_code >= 400:
                self._record_error(str(resp.status_code))
                logger.warning("Gemini API returned non-retryable HTTP %s; falling back to rule parser", resp.status_code)
                return self._fallback_parse(
                    masked_text=masked_text,
                    status=status,
                    address_draft=address_draft,
                    reference_date=reference_date,
                    is_fallback=True,
                )

            try:
                data = resp.json()
                usage = data.get("usageMetadata", {})
                raw_json = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(raw_json)
                in_tokens = int(usage.get("promptTokenCount", 0))
                out_tokens = int(usage.get("candidatesTokenCount", 0))
                self.stats["live_calls"] += 1
                self.stats["input_tokens"] += in_tokens
                self.stats["output_tokens"] += out_tokens
                return ParsedTurn(
                    intent=parsed.get("intent", "clarify"),
                    day_offset=parsed.get("day_offset"),
                    target_date=parsed.get("target_date"),
                    slot=parsed.get("slot"),
                    line1=parsed.get("line1"),
                    landmark=_normalize_landmark(parsed.get("landmark")),
                    pincode=parsed.get("pincode"),
                    rto_reason=parsed.get("rto_reason"),
                    confidence=float(parsed.get("confidence", 0.85)),
                    provider=f"gemini:{self.model}",
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                )
            except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
                code = type(exc).__name__
                self._record_error(code)
                logger.warning("Gemini response parse error (%s); falling back to rule parser", code)
                return self._fallback_parse(
                    masked_text=masked_text,
                    status=status,
                    address_draft=address_draft,
                    reference_date=reference_date,
                    is_fallback=True,
                )

        return self._fallback_parse(
            masked_text=masked_text,
            status=status,
            address_draft=address_draft,
            reference_date=reference_date,
            is_fallback=True,
        )
