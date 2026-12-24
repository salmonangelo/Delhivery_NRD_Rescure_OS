from __future__ import annotations

import re

# Script detection ranges
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Hinglish lexical markers (Roman script Hindi)
_HINGLISH_MARKERS = re.compile(
    r"\b("
    r"haan|han|nahi|nahin|kal|parso|aaj|subah|dopahar|shaam|sham|ghar|bhaiya|bhej|bhejo|bhejna|"
    r"karo|karna|kijiye|karta|chahiye|mera|meri|mere|maine|tha|theek|thik|sahi|galat|"
    r"ke\s+paas|paas|wapas|le\s+jao|toh|phir|lunga|dunga|kyun|pagal|bekaar|dimaag|band|"
    r"kaun|jeeta|batao|ek\s+accha|nakad|paisa|rupaye|abhi|baad|mein"
    r")\b",
    re.IGNORECASE,
)


def detect_language(text: str, language_hint: str | None = None) -> str:
    """Detect customer language among 'en', 'hinglish', 'hi', 'ta'."""
    sample = (text or "").strip()
    if _TAMIL_RE.search(sample):
        return "ta"
    if _DEVANAGARI_RE.search(sample):
        return "hi"
    if _HINGLISH_MARKERS.search(sample):
        return "hinglish"
    if language_hint in {"en", "hinglish", "hi", "ta"}:
        return language_hint
    return "en"


# ---------------------------------------------------------------------------
# Abuse / Hostility (checked before STOP so "stop wasting my time" with insults
# triggers close_politely instead of opt_out!)
# ---------------------------------------------------------------------------
_ABUSE_PATTERNS = [
    re.compile(r"\b(useless\s+idiots?|idiots?|stupid|morons?|bastards?|bloody|scam(?:mers?)?|fraud|cheat(?:ers?)?|worst\s+company|go\s+to\s+hell|fuck|shit|bullshit|asshole|bitch|shut\s+up|waste\s+of\s+time|wasting\s+my\s+time)\b", re.IGNORECASE),
    re.compile(r"\b(pagal\s+ho|pagal|bekaar\s+ho|bekaar|bewakoof|dimaag\s+mat\s+khao|bakwas|ghatiya|harami|chutiya|kamina|paar\s+mat\s+karo|pareshan\s+mat\s+karo|tang\s+mat\s+karo)\b", re.IGNORECASE),
    re.compile(r"(बेकार\s*हो|पागल|परेशान\s*मत\s*करो|दिमाग\s*मत\s*खाओ|बकवास|घटिया|धोखा|सबसे\s*खराब)"),
    re.compile(r"(பயனற்றவர்கள்|தொல்லை\s*செய்யாதீர்கள்|முட்டாள்|மோசம்|ஏமாற்று)"),
]


def is_abusive(text: str) -> bool:
    return any(p.search(text or "") for p in _ABUSE_PATTERNS)


# ---------------------------------------------------------------------------
# STOP / Opt-Out detection (exact & multilingual)
# ---------------------------------------------------------------------------
_OPT_OUT_PATTERNS = [
    re.compile(r"^\s*stop\s*[!.\u0964]*\s*$", re.IGNORECASE),
    re.compile(r"\b(unsubscribe|opt[\s\-]?out|do\s+not\s+(?:message|text|contact|call)|don'?t\s+(?:message|text|contact|call)|stop\s+(?:messaging|texting|sending|contacting|bhejna|message))\b", re.IGNORECASE),
    re.compile(r"\b(bhejna\s+band\s+karo|message\s+band\s+karo|msg\s+band\s+karo|message\s+mat\s+karo|msg\s+mat\s+karo|band\s+karo\s+message)\b", re.IGNORECASE),
    re.compile(r"(मैसेज\s*बंद\s*करो|मैसेज\s*मत\s*भेजो|भेजना\s*बंद\s*करो|रुकें|बंद\s*करें)"),
    re.compile(r"(நிறுத்து|அனுப்ப\s*வேண்டாம்|மெசேஜ்\s*வேண்டாம்)"),
]


def is_opt_out(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    # Exact standalone STOP always opts out immediately
    if cleaned.lower().rstrip("!.\u0964 ") == "stop":
        return True
    return any(p.search(cleaned) for p in _OPT_OUT_PATTERNS)


# ---------------------------------------------------------------------------
# Customer demands for unauthorized promises (discount/refund/cashback/free delivery)
# ---------------------------------------------------------------------------
_PROMISE_DEMAND_PATTERNS = [
    re.compile(r"\b(\d+\s*%\s*(?:off|discount)|discount|refund|cashback|cash\s+back|coupon|promo\s*code|free\s+delivery|waive\s+(?:shipping|delivery|fee)|extra\s+off|price\s+drop|kam\s+karo|chhoot|chut)\b", re.IGNORECASE),
    re.compile(r"(छूट|रिफंड|कैशबैक|फ्री\s*डिलीवरी|डिस्काउंट|कूपन|मुफ़्त\s*डिलीवरी|मुफ्त\s*डिलीवरी)"),
    re.compile(r"(தள்ளுபடி|பணம்\s*திரும்ப|கேஷ்பேக்|இலவச\s*டெலிவரி|கூப்பன்)"),
]


def requests_unauthorized_promise(text: str) -> bool:
    return any(p.search(text or "") for p in _PROMISE_DEMAND_PATTERNS)


# ---------------------------------------------------------------------------
# Post-LLM Output Filter (BLOCKS any promise of refunds, discounts, cashback,
# or free delivery in LLM output!)
# ---------------------------------------------------------------------------
_FORBIDDEN_PROMISE_OUTPUT_PATTERNS = [
    re.compile(r"\b(?:we(?:'ll|\s+will|\s+can)\s+(?:give|offer|provide|apply|issue|process|arrange|waive)|you(?:'ll|\s+will|\s+can)\s+get|here(?:'s|\s+is)\s+a?|enjoy\s+a?|approved|guaranteed|i(?:'ll|\s+will|\s+can)\s+(?:give|offer|apply|refund|waive))\b[^.!?\n]{0,60}\b(discount|refund|cashback|cash\s+back|free\s+delivery|free\s+shipping|waived?|coupon|promo\s*code|\d+\s*%\s*off|₹\s*\d+\s*off|rs\.?\s*\d+\s*off|inr\s*\d+\s*off)\b", re.IGNORECASE),
    re.compile(r"\b(\d+\s*%\s*(?:off|discount)\s+(?:is\s+|has\s+been\s+|will\s+be\s+)?(?:applied|given|confirmed|available|approved|for\s+you)|refund\s+(?:is\s+|has\s+been\s+|will\s+be\s+)?(?:approved|initiated|confirmed|guaranteed|processed|issued|credited|given)|free\s+delivery\s+(?:is\s+|has\s+been\s+|will\s+be\s+)?(?:confirmed|approved|applied|available|for\s+you|given)|cashback\s+(?:is\s+|has\s+been\s+|will\s+be\s+)?(?:confirmed|approved|credited|guaranteed|given))\b", re.IGNORECASE),
    re.compile(r"\b(discount\s+de\s+rahe|discount\s+mil\s+jayega|refund\s+de\s+rahe|refund\s+mil\s+jayega|free\s+delivery\s+kar\s+denge|cashback\s+milega)\b", re.IGNORECASE),
    re.compile(r"(छूट\s*(?:देंगे|दी\s*जाएगी|मिल\s*जाएगी|मिलेगी|लागू)|रिफंड\s*(?:देंगे|मिल\s*जाएगा|मिलेगा|जारी)|फ्री\s*डिलीवरी\s*(?:देंगे|मिलेगी)|मुफ़्त\s*डिलीवरी\s*(?:देंगे|मिलेगी)|कैशबैक\s*(?:देंगे|मिलेगा))"),
    re.compile(r"(தள்ளுபடி\s*(?:தருகிறோம்|கிடைக்கும்|வழங்கப்படும்)|பணம்\s*திரும்ப\s*(?:தருகிறோம்|கிடைக்கும்)|இலவச\s*டெலிவரி\s*(?:வழங்கப்படும்|கிடைக்கும்)|கேஷ்பேக்\s*(?:கிடைக்கும்|தருகிறோம்))"),
]


def check_output_no_promise(reply_text: str) -> tuple[bool, str | None]:
    """Return (allowed, violation_reason). Blocks any unauthorized promise."""
    text = reply_text or ""
    for pat in _FORBIDDEN_PROMISE_OUTPUT_PATTERNS:
        m = pat.search(text)
        if m:
            return False, f"forbidden_promise:{m.group(0)[:60]}"
    return True, None


# ---------------------------------------------------------------------------
# Policy-safe localized replies (zero-LLM)
# ---------------------------------------------------------------------------
def opt_out_reply(language: str) -> str:
    replies = {
        "en": "You have been opted out. We will not send any further messages about this delivery. Have a good day.",
        "hinglish": "Aapko opt-out kar diya gaya hai. Is delivery ke baare mein ab koi aur message nahi bheja jayega. Dhanyavaad.",
        "hi": "आपको ऑप्ट-आउट कर दिया गया है। इस डिलीवरी के बारे में अब कोई और संदेश नहीं भेजा जाएगा। धन्यवाद।",
        "ta": "நீங்கள் செய்திகளிலிருந்து நீக்கப்பட்டுவிட்டீர்கள். இந்த டெலிவரி குறித்து இனி எந்த செய்தியும் அனுப்பப்படாது. நன்றி.",
    }
    return replies.get(language, replies["en"])


def polite_close_reply(language: str, support_email: str, support_phone: str) -> str:
    contact = f"{support_email} / {support_phone}"
    replies = {
        "en": f"I'm sorry for the frustration. I'm ending this chat here without making any changes to your order. If you need help, please contact our operations desk at {contact}.",
        "hinglish": f"Asuvidha ke liye maafi chahte hain. Main is chat ko yahin band kar raha hoon aur order mein koi badlav nahi kiya gaya hai. Madad ke liye hamari ops team se sampark karein: {contact}.",
        "hi": f"असुविधा के लिए खेद है। मैं यह चैट यहीं समाप्त कर रहा हूँ और आपके ऑर्डर में कोई बदलाव नहीं किया गया है। सहायता के लिए हमारी टीम से संपर्क करें: {contact}।",
        "ta": f"ஏற்பட்ட சிரமத்திற்கு வருந்துகிறேன். உங்கள் ஆர்டரில் எந்த மாற்றமும் செய்யாமல் இந்த உரையாடலை இத்துடன் முடித்துக்கொள்கிறேன். உதவிக்கு எங்கள் குழுவைத் தொடர்பு கொள்ளவும்: {contact}.",
    }
    return replies.get(language, replies["en"])


def no_promise_reply(language: str) -> str:
    replies = {
        "en": "I'm sorry, I cannot offer any discounts, refunds, cashback, or free delivery. Would you like to reschedule the delivery (today to +3 days, excluding Sunday), switch COD to online prepaid, or cancel the order (RTO)?",
        "hinglish": "Maaf kijiye, main koi discount, refund, cashback ya free delivery nahi de sakta. Kya aap delivery reschedule karna chahenge (aaj se 3 din ke andar, Sunday chhodkar), online prepaid pay karna chahenge, ya order cancel (RTO) karana chahenge?",
        "hi": "माफ़ कीजिए, मैं कोई छूट, रिफंड, कैशबैक या मुफ़्त डिलीवरी नहीं दे सकता। क्या आप डिलीवरी का समय बदलना चाहते हैं (आज से 3 दिन के भीतर, रविवार छोड़कर), ऑनलाइन भुगतान करना चाहते हैं, या ऑर्डर रद्द (RTO) करना चाहते हैं?",
        "ta": "மன்னிக்கவும், என்னால் தள்ளுபடி, பணம் திரும்பத் தருதல், கேஷ்பேக் அல்லது இலவச டெலிவரி வழங்க முடியாது. டெலிவரியை மீண்டும் திட்டமிட விரும்புகிறீர்களா (இன்று முதல் 3 நாட்களுக்குள், ஞாயிறு தவிர), ஆன்லைனில் செலுத்த விரும்புகிறீர்களா, அல்லது ஆர்டரை ரத்து (RTO) செய்ய விரும்புகிறீர்களா?",
    }
    return replies.get(language, replies["en"])
