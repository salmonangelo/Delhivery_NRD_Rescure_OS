from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import httpx
from pydantic import BaseModel

from packages.common.config import get_settings
from packages.common.dates import valid_reattempt_dates

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 503, 504}
_AUTH_OR_BILLING_STATUS_CODES = {401, 402, 403}
_RETRY_DELAY_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*s?\s*$", re.IGNORECASE)
_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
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


def _inspect_retry_error(resp: httpx.Response) -> tuple[float | None, bool]:
    """Return (raw_retry_delay_seconds, is_daily_quota_exhausted)."""
    raw_delay: float | None = None
    is_daily_quota = False

    header = resp.headers.get("Retry-After")
    if header:
        try:
            raw_delay = max(0.0, float(header.strip()))
        except ValueError:
            pass

    try:
        payload = resp.json()
    except Exception:
        payload = None

    details = payload.get("error", {}).get("details", []) if isinstance(payload, dict) else []
    if isinstance(details, list):
        for item in details:
            if not isinstance(item, dict):
                continue
            if raw_delay is None and isinstance(item.get("retryDelay"), str):
                m = _RETRY_DELAY_RE.match(item["retryDelay"])
                if m:
                    raw_delay = max(0.0, float(m.group(1)))
            violations = item.get("violations", [])
            if isinstance(violations, list):
                for v in violations:
                    if not isinstance(v, dict):
                        continue
                    qid = str(v.get("quotaId", "")).lower()
                    qmetric = str(v.get("quotaMetric", "")).lower()
                    if "perday" in qid or "per_day" in qid or "perday" in qmetric or "per_day" in qmetric:
                        is_daily_quota = True

    if resp.status_code == 429 and raw_delay is not None and raw_delay > 60.0:
        is_daily_quota = True

    return raw_delay, is_daily_quota


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON strictly, tolerating optional markdown code fences from open-weight models."""
    text = (raw_text or "").strip()
    m = _JSON_FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise
        parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("LLM JSON output must be an object")
    return parsed


@dataclass
class _ProviderSpec:
    name: str
    kind: str  # "gemini" | "openai_compat"
    model: str
    api_key: str
    base_url: str = ""


@dataclass
class _ProviderCircuit:
    consecutive_failures: int = 0
    open_until: float = 0.0
    reason: str = ""
    warned_open: bool = False


class HybridTurnParser:
    """Multi-provider LLM parser (Gemini -> Groq -> OpenRouter) with per-provider circuit breakers and rule fallback."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        extra_providers: list[dict[str, str]] | None = None,
        enable_failover: bool | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        min_interval_seconds: float | None = None,
        max_backoff_seconds: float = 20.0,
        circuit_failure_threshold: int = 3,
        circuit_cooldown_seconds: float = 60.0,
        circuit_max_cooldown_seconds: float = 3600.0,
        enable_confirm_fast_path: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        sleeper: Callable[[float], Awaitable[Any]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        cfg = get_settings()
        self.provider = (provider or cfg.llm_provider or "rule").strip().lower()
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else cfg.llm_timeout_seconds
        self.max_retries = max(0, max_retries if max_retries is not None else cfg.llm_max_retries)
        self.min_interval_seconds = max(
            0.0, min_interval_seconds if min_interval_seconds is not None else cfg.llm_min_interval_seconds
        )
        self.max_backoff_seconds = max(0.0, max_backoff_seconds)
        self.circuit_failure_threshold = max(1, circuit_failure_threshold)
        self.circuit_cooldown_seconds = max(1.0, circuit_cooldown_seconds)
        self.circuit_max_cooldown_seconds = max(self.circuit_cooldown_seconds, circuit_max_cooldown_seconds)
        self.enable_confirm_fast_path = enable_confirm_fast_path
        self._transport = transport
        self._sleeper = sleeper or asyncio.sleep
        self._clock = clock or time.monotonic
        self._client: httpx.AsyncClient | None = None
        self._pace_lock = asyncio.Lock()
        self._next_allowed_at = 0.0
        self._warned_missing_key = False
        self.fallback = RuleBasedMultilingualParser()

        # Keep single-provider unit tests isolated from ambient .env backup keys unless failover is requested.
        if enable_failover is None:
            enable_failover = (api_key is None and transport is None) or (extra_providers is not None)

        self.providers: list[_ProviderSpec] = self._build_provider_chain(
            cfg=cfg,
            primary=self.provider,
            model_override=model,
            api_key_override=api_key,
            extra_providers=extra_providers,
            enable_failover=enable_failover,
        )
        self.api_key = self.providers[0].api_key if self.providers else (api_key or "")
        self.model = self.providers[0].model if self.providers else (model or cfg.llm_model or "gemini-3.5-flash-lite")
        self._circuits: dict[str, _ProviderCircuit] = {spec.name: _ProviderCircuit() for spec in self.providers}
        self.stats: dict[str, Any] = {
            "live_calls": 0,
            "live_calls_by_provider": {},
            "failovers": 0,
            "fast_path_calls": 0,
            "rule_calls": 0,
            "fallback_calls": 0,
            "circuit_skips": 0,
            "circuit_opens": 0,
            "retries": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "errors_by_code": {},
        }

    @staticmethod
    def _spec_from_cfg(name: str, cfg: Any, *, model_override: str | None = None, key_override: str | None = None) -> _ProviderSpec | None:
        key_name = name.strip().lower()
        if key_name == "gemini":
            key = key_override if key_override is not None else cfg.gemini_api_key
            return _ProviderSpec(
                name="gemini",
                kind="gemini",
                model=model_override or cfg.llm_model or "gemini-3.5-flash-lite",
                api_key=key,
            )
        if key_name == "groq":
            key = key_override if key_override is not None else cfg.groq_api_key
            return _ProviderSpec(
                name="groq",
                kind="openai_compat",
                model=model_override or cfg.groq_model or "openai/gpt-oss-20b",
                api_key=key,
                base_url=cfg.groq_base_url or "https://api.groq.com/openai/v1",
            )
        if key_name == "openrouter":
            key = key_override if key_override is not None else cfg.openrouter_api_key
            return _ProviderSpec(
                name="openrouter",
                kind="openai_compat",
                model=model_override or cfg.openrouter_model or "openrouter/free",
                api_key=key,
                base_url=cfg.openrouter_base_url or "https://openrouter.ai/api/v1",
            )
        return None

    def _build_provider_chain(
        self,
        *,
        cfg: Any,
        primary: str,
        model_override: str | None,
        api_key_override: str | None,
        extra_providers: list[dict[str, str]] | None,
        enable_failover: bool,
    ) -> list[_ProviderSpec]:
        if primary == "rule":
            return []

        specs: list[_ProviderSpec] = []
        seen: set[str] = set()
        if primary == "auto":
            ordered_names = list(cfg.llm_fallback_order)
        elif enable_failover:
            ordered_names = [primary] + [p for p in cfg.llm_fallback_order if p.strip().lower() != primary]
        else:
            ordered_names = [primary]

        for idx, pname in enumerate(ordered_names):
            norm = pname.strip().lower()
            if not norm or norm == "rule" or norm in seen:
                continue
            spec = self._spec_from_cfg(
                norm,
                cfg,
                model_override=model_override if idx == 0 else None,
                key_override=api_key_override if idx == 0 else None,
            )
            if spec and spec.api_key:
                specs.append(spec)
                seen.add(spec.name)

        for raw in extra_providers or []:
            pname = str(raw.get("name", "")).strip().lower()
            if not pname or pname in seen:
                continue
            key = str(raw.get("api_key", "")).strip()
            if not key:
                continue
            specs.append(
                _ProviderSpec(
                    name=pname,
                    kind=str(raw.get("kind", "openai_compat")),
                    model=str(raw.get("model", "")),
                    api_key=key,
                    base_url=str(raw.get("base_url", "")),
                )
            )
            seen.add(pname)

        return specs

    def _record_error(self, code: str) -> None:
        errs: dict[str, int] = self.stats["errors_by_code"]
        errs[code] = errs.get(code, 0) + 1

    def _open_circuit(self, spec: _ProviderSpec, cooldown_seconds: float, *, reason: str) -> None:
        circ = self._circuits[spec.name]
        clamped = max(1.0, min(self.circuit_max_cooldown_seconds, cooldown_seconds))
        circ.open_until = self._clock() + clamped
        circ.reason = reason
        circ.warned_open = False
        self.stats["circuit_opens"] += 1
        logger.warning(
            "LLM provider '%s' circuit breaker OPEN (%s) for %.0fs",
            spec.name,
            reason,
            clamped,
        )

    def _record_transient_failure(self, spec: _ProviderSpec, code: str) -> None:
        circ = self._circuits[spec.name]
        circ.consecutive_failures += 1
        if circ.consecutive_failures >= self.circuit_failure_threshold:
            self._open_circuit(spec, self.circuit_cooldown_seconds, reason=f"consecutive_{code}")

    def _reset_circuit(self, spec: _ProviderSpec) -> None:
        circ = self._circuits[spec.name]
        circ.consecutive_failures = 0
        circ.open_until = 0.0
        circ.reason = ""
        circ.warned_open = False

    def snapshot_stats(self) -> dict[str, Any]:
        now = self._clock()
        providers_status = [
            {
                "name": spec.name,
                "model": spec.model,
                "circuit_open": now < self._circuits[spec.name].open_until,
                "reason": self._circuits[spec.name].reason,
            }
            for spec in self.providers
        ]
        all_open = bool(self.providers) and all(p["circuit_open"] for p in providers_status)
        return {
            "provider": self.provider,
            "model": self.model,
            "live_calls": self.stats["live_calls"],
            "live_calls_by_provider": dict(sorted(self.stats["live_calls_by_provider"].items())),
            "failovers": self.stats["failovers"],
            "fast_path_calls": self.stats["fast_path_calls"],
            "rule_calls": self.stats["rule_calls"],
            "fallback_calls": self.stats["fallback_calls"],
            "circuit_skips": self.stats["circuit_skips"],
            "circuit_opens": self.stats["circuit_opens"],
            "circuit_open": all_open,
            "providers_status": providers_status,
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

    @staticmethod
    def _build_system_prompt(*, include_json_schema: bool) -> str:
        base = (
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
        if include_json_schema:
            return (
                base
                + " Return ONLY a JSON object with keys: "
                '{"intent": "reattempt|address_update|prepaid|rto|redirect|confirm_yes|confirm_no|clarify", '
                '"day_offset": int|null, "target_date": "YYYY-MM-DD"|null, '
                '"slot": "morning|afternoon|evening"|null, "line1": string|null, '
                '"landmark": string|null, "pincode": string|null, "rto_reason": string|null, '
                '"confidence": number}.'
            )
        return base

    async def _try_provider(
        self,
        spec: _ProviderSpec,
        user_payload: str,
    ) -> ParsedTurn | None:
        circ = self._circuits[spec.name]
        if self._clock() < circ.open_until:
            self.stats["circuit_skips"] += 1
            self._record_error("circuit_open")
            if not circ.warned_open:
                logger.warning("LLM provider '%s' circuit open (%s); skipping", spec.name, circ.reason)
                circ.warned_open = True
            return None

        system_prompt = self._build_system_prompt(include_json_schema=(spec.kind != "gemini"))
        if spec.kind == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{spec.model}:generateContent"
            headers = {"x-goog-api-key": spec.api_key, "Content-Type": "application/json"}
            body: dict[str, Any] = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseSchema": _GEMINI_RESPONSE_SCHEMA,
                },
            }
        else:
            url = f"{spec.base_url.rstrip('/')}/chat/completions"
            headers = {"Authorization": f"Bearer {spec.api_key}", "Content-Type": "application/json"}
            body = {
                "model": spec.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_payload},
                ],
                "response_format": {"type": "json_object"},
            }

        client = self._get_client()
        await self._wait_for_pacing_slot()

        for attempt in range(self.max_retries + 1):
            try:
                if attempt > 0:
                    self._mark_request_sent()
                resp = await client.post(url, headers=headers, json=body)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                code = type(exc).__name__
                self._record_error(code)
                if attempt < self.max_retries:
                    delay = self._backoff_delay(attempt)
                    self.stats["retries"] += 1
                    logger.warning(
                        "LLM '%s' request error (%s) on attempt %d/%d; retrying in %.2fs",
                        spec.name,
                        code,
                        attempt + 1,
                        self.max_retries + 1,
                        delay,
                    )
                    await self._sleeper(delay)
                    continue
                logger.warning("LLM '%s' failed (%s) after %d attempts", spec.name, code, self.max_retries + 1)
                self._record_transient_failure(spec, code)
                return None

            if resp.status_code in _AUTH_OR_BILLING_STATUS_CODES:
                self._record_error(str(resp.status_code))
                self._open_circuit(spec, self.circuit_max_cooldown_seconds, reason=f"http_{resp.status_code}")
                return None

            if resp.status_code in _RETRYABLE_STATUS_CODES:
                self._record_error(str(resp.status_code))
                raw_retry_after, is_daily_quota = _inspect_retry_error(resp)
                if is_daily_quota:
                    self._record_error("daily_quota_exhausted")
                    self._open_circuit(spec, raw_retry_after or 3600.0, reason="daily_quota_exhausted")
                    return None
                if attempt < self.max_retries:
                    delay = self._backoff_delay(attempt, retry_after=raw_retry_after)
                    self.stats["retries"] += 1
                    logger.warning(
                        "LLM '%s' returned HTTP %s on attempt %d/%d; retrying in %.2fs",
                        spec.name,
                        resp.status_code,
                        attempt + 1,
                        self.max_retries + 1,
                        delay,
                    )
                    await self._sleeper(delay)
                    continue
                logger.warning("LLM '%s' returned HTTP %s after %d attempts", spec.name, resp.status_code, self.max_retries + 1)
                self._record_transient_failure(spec, str(resp.status_code))
                return None

            if resp.status_code >= 400:
                self._record_error(str(resp.status_code))
                logger.warning("LLM '%s' returned non-retryable HTTP %s", spec.name, resp.status_code)
                return None

            try:
                data = resp.json()
                if spec.kind == "gemini":
                    usage = data.get("usageMetadata", {})
                    raw_json = data["candidates"][0]["content"]["parts"][0]["text"]
                    in_tokens = int(usage.get("promptTokenCount", 0))
                    out_tokens = int(usage.get("candidatesTokenCount", 0))
                else:
                    usage = data.get("usage") or {}
                    raw_json = data["choices"][0]["message"]["content"]
                    in_tokens = int(usage.get("prompt_tokens", 0))
                    out_tokens = int(usage.get("completion_tokens", 0))

                parsed = _extract_json_object(raw_json)
                provider_label = f"{spec.name}:{spec.model}"
                self._reset_circuit(spec)
                self.stats["live_calls"] += 1
                by_p: dict[str, int] = self.stats["live_calls_by_provider"]
                by_p[provider_label] = by_p.get(provider_label, 0) + 1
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
                    provider=provider_label,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                )
            except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
                code = type(exc).__name__
                self._record_error(code)
                logger.warning("LLM '%s' response parse error (%s)", spec.name, code)
                return None

        return None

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
        if self.provider == "rule":
            return self._fallback_parse(
                masked_text=masked_text,
                status=status,
                address_draft=address_draft,
                reference_date=reference_date,
                is_fallback=False,
            )

        # Hybrid fast-path: skip LLM calls for unambiguous multilingual confirm yes/no replies
        if self.enable_confirm_fast_path and status == "awaiting_confirmation":
            clean = (masked_text or "").strip()
            if _CONFIRM_YES_RE.match(clean):
                self.stats["fast_path_calls"] += 1
                return ParsedTurn(intent="confirm_yes", confidence=0.98, provider="rule:fast_path")
            if _CONFIRM_NO_RE.match(clean):
                self.stats["fast_path_calls"] += 1
                return ParsedTurn(intent="confirm_no", confidence=0.95, provider="rule:fast_path")

        if not self.providers:
            if not self._warned_missing_key:
                logger.warning("No LLM provider API keys configured for mode='%s'; falling back to rule parser", self.provider)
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

        for idx, spec in enumerate(self.providers):
            result = await self._try_provider(spec, user_payload)
            if result is not None:
                if idx > 0:
                    self.stats["failovers"] += 1
                return result

        return self._fallback_parse(
            masked_text=masked_text,
            status=status,
            address_draft=address_draft,
            reference_date=reference_date,
            is_fallback=True,
        )
