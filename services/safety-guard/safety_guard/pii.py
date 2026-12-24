from __future__ import annotations

import re

# Indian phone numbers: +91 / 0 prefix optional, 10 digits starting 6-9, flexible separators.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?91[\s\-]?|0)?([6-9]\d{4}[\s\-]?\d{5}|[6-9]\d{2}[\s\-]?\d{3}[\s\-]?\d{4}|[6-9]\d{9})(?!\d)"
)

# Structured address capture stopping before landmark/pincode markers.
_ADDR_AFTER_LABEL_RE = re.compile(
    r"(?i)(?:full\s+address\s*[:\-]\s*|address\s*(?:is|hai|galat\s+hai\.?)?\s*[:\.]?\s*|पता\s*(?:गलत\s*है|यह\s*है|है)?\s*[।:\.]?\s*|முகவரி\s*(?:தவறு|இதுதான்)?\s*[:\.]?\s*)"
    r"((?:flat|house|plot|door|shop|villa|room|h\.?\s*no\.?|b\-\d+|a\-\d+|c\-\d+|d\-\d+|[a-z0-9]+/\d+|\d+[a-z]?[,\s])"
    r"[^।\n]{4,140}?)"
    r"(?=\s*(?:,\s*(?:near|landmark|opp\.?|opposite|behind|beside|next\s+to|pin(?:code)?|पिनकोड|பின்கோடு)\b|"
    r",\s*[^,]{2,45}?(?:\s+ke\s+paas|\s+के\s+पास|\s+அருகில்)|"
    r",\s*\d{5,6}\b|$))",
    re.UNICODE,
)

# Direct street address phrases even without an "address:" label prefix.
_STOP_SEGMENT = r"(?:near|landmark|opp\.?|opposite|behind|beside|next\s+to|pin(?:code)?|पिनकोड|பின்கோடு)\b|[^,\n।]{1,45}?(?:\s+ke\s+paas|\s+के\s+पास|\s+அருகில்)|\d{5,6}\b"
_NEXT_ADDR_SEG = rf",\s*(?!\s*(?:{_STOP_SEGMENT}))(?=\S)[^,\n।]{{2,45}}"
_ADDR_DIRECT_RE = re.compile(
    rf"(?i)\b((?:flat|house|plot|door|h\.?\s*no\.?)\s*(?:no\.?\s*)?[a-z0-9\-/]+"
    rf"(?:{_NEXT_ADDR_SEG}){{1,3}}"
    rf"|[A-Z]\-\d{{1,4}}(?:{_NEXT_ADDR_SEG}){{1,3}})"
    rf"(?=\s*(?:,\s*(?:{_STOP_SEGMENT})|[।\n]|$))",
    re.UNICODE,
)


def _get_or_create_token(
    value: str,
    prefix: str,
    vault: dict[str, str],
    detected: list[str],
) -> str:
    clean = value.strip().strip(",").strip()
    if not clean:
        return value
    # Reuse token if exact same value already stored
    for tok, existing_val in vault.items():
        if tok.startswith(f"<{prefix}_") and existing_val.strip().lower() == clean.lower():
            if tok not in detected:
                detected.append(tok)
            return tok

    idx = 1
    while f"<{prefix}_{idx}>" in vault:
        idx += 1
    token = f"<{prefix}_{idx}>"
    vault[token] = clean
    detected.append(token)
    return token


def mask_pii(
    text: str,
    existing_vault: dict[str, str] | None = None,
    known_pii_values: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], list[str]]:
    """Mask phone numbers (<PHONE_1>) and street addresses (<ADDR_1>) deterministically.

    Returns:
        (masked_text, updated_vault, list_of_tokens_detected_in_this_text)
    """
    vault: dict[str, str] = dict(existing_vault or {})
    detected: list[str] = []
    masked = text or ""

    # 1. Mask known PII strings from TMS record (phone, street line1, customer name)
    if known_pii_values:
        for kind, raw_val in known_pii_values.items():
            if not raw_val or len(raw_val.strip()) < 3:
                continue
            kind_l = kind.lower()
            if "phone" in kind_l:
                prefix = "PHONE"
            elif "name" in kind_l:
                prefix = "NAME"
            else:
                prefix = "ADDR"
            pattern = re.compile(re.escape(raw_val.strip()), re.IGNORECASE)
            if pattern.search(masked):
                tok = _get_or_create_token(raw_val, prefix, vault, detected)
                masked = pattern.sub(tok, masked)

    # 2. Mask phone numbers first (avoids 10-digit numbers being swallowed into addresses)
    def _replace_phone(match: re.Match[str]) -> str:
        raw_phone = match.group(0)
        digits = re.sub(r"\D", "", raw_phone)
        if len(digits) < 10:
            return raw_phone
        return _get_or_create_token(raw_phone, "PHONE", vault, detected)

    masked = _PHONE_RE.sub(_replace_phone, masked)

    # 3. Mask street addresses (labeled first, then direct)
    def _replace_addr(match: re.Match[str]) -> str:
        addr_span = match.group(1).strip().strip(",")
        # Avoid re-masking an already placed placeholder token
        if addr_span.startswith("<ADDR_") and addr_span.endswith(">"):
            return match.group(0)
        tok = _get_or_create_token(addr_span, "ADDR", vault, detected)
        full = match.group(0)
        return full.replace(match.group(1), tok, 1)

    masked = _ADDR_AFTER_LABEL_RE.sub(_replace_addr, masked)
    masked = _ADDR_DIRECT_RE.sub(_replace_addr, masked)

    return masked, vault, detected


def rehydrate_pii(text: str, vault: dict[str, str] | None) -> str:
    """Re-hydrate <PHONE_n> / <ADDR_n> tokens strictly for TMS write-back or customer reply."""
    if not text or not vault:
        return text
    out = text
    for token, value in vault.items():
        if token in out:
            out = out.replace(token, value)
    return out
