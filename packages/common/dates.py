from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")
VALID_SLOTS = ("morning", "afternoon", "evening")
MAX_DAY_OFFSET = 3


def ist_today(reference_dt: datetime | None = None) -> date:
    """Return today's calendar date in IST (Asia/Kolkata, UTC+05:30)."""
    dt = reference_dt.astimezone(IST) if reference_dt else datetime.now(IST)
    return dt.date()


def is_sunday(d: date) -> bool:
    return d.weekday() == 6


def valid_reattempt_dates(reference_date: date | None = None) -> list[date]:
    """Return non-Sunday dates strictly in [today, today + 3 days] (IST)."""
    base = reference_date or ist_today()
    out: list[date] = []
    for offset in range(0, MAX_DAY_OFFSET + 1):
        candidate = base + timedelta(days=offset)
        if not is_sunday(candidate):
            out.append(candidate)
    return out


def validate_reattempt_date(
    target_date: date,
    reference_date: date | None = None,
) -> tuple[bool, str | None]:
    """Validate that target_date is within [today, today+3] IST and not Sunday."""
    base = reference_date or ist_today()
    if target_date < base:
        return False, "past_date"
    if (target_date - base).days > MAX_DAY_OFFSET:
        return False, "beyond_window"
    if is_sunday(target_date):
        return False, "sunday"
    return True, None


def format_date_human(d: date, language: str = "en") -> str:
    """Human-readable date string with weekday."""
    weekday_en = d.strftime("%a")
    month_en = d.strftime("%b")
    if language == "hi":
        wd_hi = {
            0: "सोमवार",
            1: "मंगलवार",
            2: "बुधवार",
            3: "गुरुवार",
            4: "शुक्रवार",
            5: "शनिवार",
            6: "रविवार",
        }[d.weekday()]
        return f"{wd_hi}, {d.strftime('%d/%m/%Y')}"
    if language == "ta":
        wd_ta = {
            0: "திங்கள்",
            1: "செவ்வாய்",
            2: "புதன்",
            3: "வியாழன்",
            4: "வெள்ளி",
            5: "சனி",
            6: "ஞாயிறு",
        }[d.weekday()]
        return f"{wd_ta}, {d.strftime('%d/%m/%Y')}"
    return f"{weekday_en}, {d.day} {month_en} ({d.isoformat()})"


def slot_label(slot: str, language: str = "en") -> str:
    labels = {
        "morning": {"en": "morning (9 AM–1 PM)", "hinglish": "subah (9 AM–1 PM)", "hi": "सुबह (9–1 बजे)", "ta": "காலை (9–1 மணி)"},
        "afternoon": {"en": "afternoon (1 PM–5 PM)", "hinglish": "dopahar (1 PM–5 PM)", "hi": "दोपहर (1–5 बजे)", "ta": "மதியம் (1–5 மணி)"},
        "evening": {"en": "evening (5 PM–9 PM)", "hinglish": "shaam (5 PM–9 PM)", "hi": "शाम (5–9 बजे)", "ta": "மாலை (5–9 மணி)"},
    }
    return labels.get(slot, {}).get(language, slot)
