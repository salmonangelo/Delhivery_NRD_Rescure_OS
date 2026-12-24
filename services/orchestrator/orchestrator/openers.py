from __future__ import annotations

from datetime import date, timedelta

from packages.common.dates import format_date_human, ist_today, slot_label

_TA_CITIES = {"chennai", "coimbatore"}
_BILINGUAL_HI_CITIES = {"delhi", "jaipur", "lucknow", "patna", "mumbai"}
_EN_CITIES = {"bengaluru", "hyderabad", "pune"}


def infer_opener_language(
    *,
    city: str,
    preferred_language: str | None,
    allowed_languages: list[str] | None = None,
) -> tuple[str, str]:
    """Return (state_language, opener_mode) applying city fallback when preferred_language is null."""
    allowed = set(allowed_languages or ["en", "hinglish", "hi", "ta"])
    if preferred_language and preferred_language in allowed:
        return preferred_language, preferred_language

    city_key = (city or "").strip().lower()
    if city_key in _TA_CITIES and "ta" in allowed:
        return "ta", "ta"
    if city_key in _BILINGUAL_HI_CITIES:
        if "hinglish" in allowed:
            return "hinglish", "bilingual_hi"
        return "en", "en"
    if city_key in _EN_CITIES:
        return "en", "en"
    return "en", "en"


def _lang(language: str | None) -> str:
    return language if language in {"en", "hinglish", "hi", "ta"} else "en"


def _sunday_rollover_note(language: str, ref_date: date | None) -> str:
    """Append a Sunday-rollover heads-up on Friday (+2 is Sun) and Saturday (+1 is Sun) IST."""
    if ref_date is None:
        return ""
    d1 = ref_date + timedelta(days=1)
    d2 = ref_date + timedelta(days=2)
    lang = _lang(language)
    if d1.weekday() == 6:
        next_day = format_date_human(d2, lang)
        return {
            "en": f" (Note: Tomorrow is Sunday and deliveries are closed — earliest next slot is {next_day}.)",
            "hinglish": f" (Note: Kal Sunday ko delivery band hai — agla slot {next_day} se available hai.)",
            "hi": f" (नोट: कल रविवार को डिलीवरी बंद है — अगला उपलब्ध दिन {next_day} है।)",
            "ta": f" (குறிப்பு: நாளை ஞாயிறு டெலிவரி இல்லை — அடுத்த கிடைக்கும் நாள் {next_day}.)",
        }[lang]
    if d2.weekday() == 6:
        next_day = format_date_human(ref_date + timedelta(days=3), lang)
        return {
            "en": f" (Note: Sunday is closed — choose today, tomorrow, or {next_day}.)",
            "hinglish": f" (Note: Sunday ko delivery band hai — aaj, kal ya {next_day} chunein.)",
            "hi": f" (नोट: रविवार को डिलीवरी बंद है — आज, कल या {next_day} चुनें।)",
            "ta": f" (குறிப்பு: ஞாயிறு டெலிவரி இல்லை — இன்று, நாளை அல்லது {next_day} தேர்வு செய்யவும்.)",
        }[lang]
    return ""


def build_opener(
    *,
    reason_code: str,
    language: str | None,
    brand: str,
    customer_name: str,
    awb: str,
    cod_amount: int | float,
    courier_remark: str = "",
    opener_mode: str | None = None,
    reference_date: date | None = None,
) -> str:
    lang = _lang(language)
    mode = opener_mode or lang
    first = (customer_name or "there").split()[0]
    amt = f"₹{int(cod_amount)}" if float(cod_amount).is_integer() else f"₹{cod_amount}"
    remark_l = (courier_remark or "").lower()
    ref_date = reference_date or ist_today()

    if mode == "bilingual_hi":
        en_msg = build_opener(
            reason_code=reason_code,
            language="en",
            brand=brand,
            customer_name=customer_name,
            awb=awb,
            cod_amount=cod_amount,
            courier_remark=courier_remark,
            opener_mode="en",
            reference_date=ref_date,
        )
        hi_msg = build_opener(
            reason_code=reason_code,
            language="hinglish",
            brand=brand,
            customer_name=customer_name,
            awb=awb,
            cod_amount=cod_amount,
            courier_remark=courier_remark,
            opener_mode="hinglish",
            reference_date=ref_date,
        )
        return f"{en_msg}\n\n{hi_msg}"

    # Courier-remark-specific tailoring for ADDRESS_ISSUE and CUSTOMER_REFUSED
    if reason_code == "ADDRESS_ISSUE":
        if "pincode" in remark_l or "pin " in remark_l:
            msgs = {
                "en": f"Hi {first}, our courier flagged a pincode mismatch for your {brand} COD order ({awb}, {amt}). Please share your correct 6-digit pincode along with your house/flat number and a nearby landmark so we can verify serviceability. Reply STOP to opt out.",
                "hinglish": f"Namaste {first}, aapke {brand} COD order ({awb}, {amt}) mein pincode mismatch aaya hai. Kripya sahi 6-digit pincode ke saath ghar/flat number aur landmark batayein taaki hum check kar sakein. Opt-out ke liye STOP likhein.",
                "hi": f"नमस्ते {first}, आपके {brand} COD ऑर्डर ({awb}, {amt}) में पिनकोड मैच नहीं हुआ। कृपया सही 6 अंकों का पिनकोड, घर/फ्लैट नंबर और लैंडमार्क भेजें ताकि हम जाँच कर सकें। बंद करने के लिए STOP लिखें।",
                "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டரில் ({awb}, {amt}) பின்கோடு பொருந்தவில்லை. சரியான 6 இலக்க பின்கோடு, வீட்டு/பிளாட் எண் மற்றும் அருகிலுள்ள அடையாளத்தைப் பகிரவும். நிறுத்த STOP என அனுப்பவும்.",
            }
            return msgs[lang]
        if "house" in remark_l or "flat" in remark_l or "number" in remark_l:
            msgs = {
                "en": f"Hi {first}, our courier couldn't find the house/flat number for your {brand} COD order ({awb}, {amt}). Please reply with your exact house/flat number & street, a nearby landmark, and the 6-digit pincode. Reply STOP to opt out.",
                "hinglish": f"Namaste {first}, aapke {brand} COD order ({awb}, {amt}) ke address mein house/flat number missing tha. Kripya exact ghar/flat number, street, landmark aur 6-digit pincode batayein. Opt-out ke liye STOP likhein.",
                "hi": f"नमस्ते {first}, आपके {brand} COD ऑर्डर ({awb}, {amt}) के पते में घर/फ्लैट नंबर छूट गया था। कृपया पूरा घर/फ्लैट नंबर, लैंडमार्क और 6 अंकों का पिनकोड भेजें। बंद करने के लिए STOP लिखें।",
                "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டர் ({awb}, {amt}) முகவரியில் வீட்டு/பிளாட் எண் இல்லை. தயவுசெய்து முழு வீட்டு/பிளாட் எண், அடையாளம் மற்றும் 6 இலக்க பின்கோடை பகிரவும். நிறுத்த STOP என அனுப்பவும்.",
            }
            return msgs[lang]
        if "landmark" in remark_l:
            msgs = {
                "en": f"Hi {first}, our courier needed a nearby landmark to locate your address for {brand} COD order ({awb}, {amt}). Please share your house/flat number, a clear landmark, and the 6-digit pincode. Reply STOP to opt out.",
                "hinglish": f"Namaste {first}, aapke {brand} COD order ({awb}, {amt}) ke liye courier ko ek landmark chahiye tha. Kripya ghar/flat number, clear landmark aur 6-digit pincode batayein. Opt-out ke liye STOP likhein.",
                "hi": f"नमस्ते {first}, आपके {brand} COD ऑर्डर ({awb}, {amt}) का पता ढूँढने के लिए कूरियर को एक नज़दीकी लैंडमार्क चाहिए। कृपया घर/फ्लैट नंबर, लैंडमार्क और 6 अंकों का पिनकोड भेजें। बंद करने के लिए STOP लिखें।",
                "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டர் ({awb}, {amt}) முகவரியைக் கண்டறிய அருகிலுள்ள அடையாளம் (landmark) தேவை. வீட்டு/பிளாட் எண், அடையாளம் மற்றும் 6 இலக்க பின்கோடை பகிரவும். நிறுத்த STOP என அனுப்பவும்.",
            }
            return msgs[lang]

    if reason_code == "CUSTOMER_REFUSED" and "not ordered" in remark_l:
        msgs = {
            "en": f"Hi {first}, our courier noted that you didn't place this {brand} COD order ({awb}, {amt}). No worries — we won't push you. Please confirm if we should cancel and return it (RTO) right away. Reply STOP to opt out.",
            "hinglish": f"Namaste {first}, courier ne note kiya ki aapne yeh {brand} COD order ({awb}, {amt}) nahi kiya hai. Koi dikkat nahi — confirm karein toh hum ise turant cancel karke return (RTO) kar denge. Opt-out ke liye STOP likhein.",
            "hi": f"नमस्ते {first}, कूरियर ने दर्ज किया है कि आपने यह {brand} COD ऑर्डर ({awb}, {amt}) नहीं किया था। कोई बात नहीं — पुष्टि करें तो हम इसे तुरंत रद्द करके वापस (RTO) भेज देंगे। बंद करने के लिए STOP लिखें।",
            "ta": f"வணக்கம் {first}, நீங்கள் இந்த {brand} COD ஆர்டரை ({awb}, {amt}) செய்யவில்லை என்று குறிக்கப்பட்டுள்ளது. பரவாயில்லை — உறுதிப்படுத்தினால் உடனே ரத்து செய்து திருப்பி அனுப்புகிறோம் (RTO). நிறுத்த STOP என அனுப்பவும்.",
        }
        return msgs[lang]

    sun_note = (
        _sunday_rollover_note(lang, ref_date)
        if reason_code in {"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"}
        else ""
    )

    openers: dict[str, dict[str, str]] = {
        "CUSTOMER_NOT_REACHABLE": {
            "en": f"Hi {first}, our courier tried delivering your {brand} COD order ({awb}, {amt}) today but couldn't reach you. When would you like us to re-attempt? Share a day (today to +3 days, excluding Sunday) and slot: morning, afternoon, or evening.{sun_note} Reply STOP to opt out.",
            "hinglish": f"Namaste {first}, hamare courier ne aaj aapka {brand} COD order ({awb}, {amt}) deliver karne ki koshish ki par aapse sampark nahi ho paya. Kab re-attempt karein? Aaj se 3 din ke andar koi din (Sunday chhodkar) aur slot (subah, dopahar ya shaam) batayein.{sun_note} Opt-out ke liye STOP likhein.",
            "hi": f"नमस्ते {first}, हमारे कूरियर ने आज आपका {brand} COD ऑर्डर ({awb}, {amt}) डिलीवर करने की कोशिश की, लेकिन आपसे संपर्क नहीं हो सका। हम दोबारा कब डिलीवरी करें? कृपया आज से 3 दिन के भीतर कोई दिन (रविवार छोड़कर) और समय (सुबह, दोपहर या शाम) बताएं।{sun_note} बंद करने के लिए STOP लिखें।",
            "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டர் ({awb}, {amt}) இன்று டெலிவரி செய்ய முயற்சிக்கப்பட்டது, ஆனால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எப்போது டெலிவரி செய்யலாம்? இன்று முதல் 3 நாட்களுக்குள் ஒரு நாள் (ஞாயிறு தவிர) மற்றும் நேரம் (காலை, மதியம் அல்லது மாலை) தெரிவிக்கவும்.{sun_note} நிறுத்த STOP என அனுப்பவும்.",
        },
        "FUTURE_DELIVERY_REQUESTED": {
            "en": f"Hi {first}, you requested a later delivery for your {brand} COD order ({awb}, {amt}). Please share your preferred day (today to +3 days, excluding Sunday) and slot (morning, afternoon, or evening).{sun_note} Reply STOP to opt out.",
            "hinglish": f"Namaste {first}, aapne apne {brand} COD order ({awb}, {amt}) ki delivery baad mein rakhne ko kaha tha. Kripya aaj se 3 din ke andar koi din (Sunday chhodkar) aur slot (subah, dopahar ya shaam) batayein.{sun_note} Opt-out ke liye STOP likhein.",
            "hi": f"नमस्ते {first}, आपने अपने {brand} COD ऑर्डर ({awb}, {amt}) की डिलीवरी बाद में करने का अनुरोध किया था। कृपया आज से 3 दिन के भीतर कोई दिन (रविवार छोड़कर) और समय (सुबह, दोपहर या शाम) बताएं।{sun_note} बंद करने के लिए STOP लिखें।",
            "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டரை ({awb}, {amt}) பின்னர் டெலிவரி செய்யக் கேட்டிருந்தீர்கள். இன்று முதல் 3 நாட்களுக்குள் உங்களுக்கு வசதியான நாள் (ஞாயிறு தவிர) மற்றும் நேரத்தை (காலை, மதியம் அல்லது மாலை) தெரிவிக்கவும்.{sun_note} நிறுத்த STOP என அனுப்பவும்.",
        },
        "ADDRESS_ISSUE": {
            "en": f"Hi {first}, our courier could not locate the address for your {brand} COD order ({awb}, {amt}). Please share your complete house/flat number & street, a nearby landmark, and the 6-digit pincode so we can update it. Reply STOP to opt out.",
            "hinglish": f"Namaste {first}, hamare courier ko aapke {brand} COD order ({awb}, {amt}) ka pata nahi mil paya. Kripya ghar/flat number, ek landmark aur sahi 6-digit pincode share karein taaki hum address update kar sakein. Opt-out ke liye STOP likhein.",
            "hi": f"नमस्ते {first}, हमारे कूरियर को आपके {brand} COD ऑर्डर ({awb}, {amt}) का पता नहीं मिल सका। कृपया पूरा घर/फ्लैट नंबर, नज़दीकी लैंडमार्क और सही 6 अंकों का पिनकोड भेजें। बंद करने के लिए STOP लिखें।",
            "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டரின் ({awb}, {amt}) முகவரியை எங்கள் கூரியரால் கண்டுபிடிக்க முடியவில்லை. தயவுசெய்து முழு வீட்டு/பிளாட் எண், அருகிலுள்ள அடையாளம் (landmark) மற்றும் 6 இலக்க பின்கோடை பகிரவும். நிறுத்த STOP என அனுப்பவும்.",
        },
        "COD_NOT_READY": {
            "en": f"Hi {first}, our courier couldn't complete delivery for your {brand} COD order ({awb}, {amt}) as cash wasn't ready. Would you like to switch to online prepaid (we'll send a payment link) or reschedule delivery with cash ready? Reply STOP to opt out.",
            "hinglish": f"Namaste {first}, cash ready na hone ke kaaran aapka {brand} COD order ({awb}, {amt}) deliver nahi ho paya. Kya aap online prepaid (UPI link) par switch karna chahenge ya cash ke saath delivery reschedule karein? Opt-out ke liye STOP likhein.",
            "hi": f"नमस्ते {first}, नकद तैयार न होने के कारण आपका {brand} COD ऑर्डर ({awb}, {amt}) डिलीवर नहीं हो सका। क्या आप ऑनलाइन प्रीपेड (पेमेंट लिंक) से भुगतान करना चाहेंगे या किसी और दिन नकद के साथ डिलीवरी चाहेंगे? बंद करने के लिए STOP लिखें।",
            "ta": f"வணக்கம் {first}, பணம் தயாராக இல்லாததால் உங்கள் {brand} COD ஆர்டர் ({awb}, {amt}) டெலிவரி செய்ய முடியவில்லை. ஆன்லைன் ப்ரீபெய்ட் (UPI இணைப்பு) மூலம் செலுத்த விரும்புகிறீர்களா அல்லது வேறு நாளில் மீண்டும் டெலிவரி செய்யலாமா? நிறுத்த STOP என அனுப்பவும்.",
        },
        "CUSTOMER_REFUSED": {
            "en": f"Hi {first}, our courier marked your {brand} COD order ({awb}, {amt}) as refused at delivery. Would you like us to cancel and return this order (RTO), or reschedule it? If you didn't place this order, just let us know and we'll cancel it right away. Reply STOP to opt out.",
            "hinglish": f"Namaste {first}, hamare courier ke mutabik aapka {brand} COD order ({awb}, {amt}) refuse kar diya gaya hai. Kya hum ise cancel karke wapas (RTO) bhej dein, ya dobara deliver karein? Agar aapne order nahi kiya toh batayein, hum cancel kar denge. Opt-out ke liye STOP likhein.",
            "hi": f"नमस्ते {first}, हमारे कूरियर के अनुसार आपका {brand} COD ऑर्डर ({awb}, {amt}) लेने से मना किया गया है। क्या हम इसे रद्द करके वापस (RTO) भेज दें, या दोबारा डिलीवर करें? अगर आपने यह ऑर्डर नहीं किया है तो बताएं, हम तुरंत रद्द कर देंगे। बंद करने के लिए STOP लिखें।",
            "ta": f"வணக்கம் {first}, உங்கள் {brand} COD ஆர்டரை ({awb}, {amt}) நீங்கள் மறுத்ததாகக் குறிப்பிடப்பட்டுள்ளது. இதை ரத்து செய்து திருப்பி அனுப்பலாமா (RTO), அல்லது மீண்டும் டெலிவரி செய்யலாமா? நீங்கள் ஆர்டர் செய்யவில்லை என்றால் தெரிவித்தால் உடனே ரத்து செய்கிறோம். நிறுத்த STOP என அனுப்பவும்.",
        },
    }
    return openers.get(reason_code, openers["CUSTOMER_NOT_REACHABLE"])[lang]


def confirm_reattempt_msg(language: str, target_date: date, slot: str, awb: str) -> str:
    lang = _lang(language)
    d = format_date_human(target_date, lang)
    s = slot_label(slot, lang)
    msgs = {
        "en": f"Just to confirm: re-attempt delivery for {awb} on {d}, {s}. Is that correct? (Yes / No)",
        "hinglish": f"Confirm karein: {awb} ki re-attempt delivery {d}, {s} ko schedule karein? Kya yeh sahi hai? (Haan / Nahi)",
        "hi": f"कृपया पुष्टि करें: {awb} की दोबारा डिलीवरी {d}, {s} को तय करें? क्या यह सही है? (हाँ / नहीं)",
        "ta": f"உறுதிப்படுத்தவும்: {awb} ஆர்டரை {d}, {s} அன்று மீண்டும் டெலிவரி செய்யலாமா? இது சரியா? (ஆம் / இல்லை)",
    }
    return msgs[lang]


def confirm_address_msg(language: str, line1: str, landmark: str, pincode: str, awb: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": f"Just to confirm your updated address for {awb}: {line1}, Landmark: {landmark}, Pincode: {pincode}. Is that correct? (Yes / No)",
        "hinglish": f"Confirm karein {awb} ka naya address: {line1}, Landmark: {landmark}, Pincode: {pincode}. Kya yeh sahi hai? (Haan / Nahi)",
        "hi": f"कृपया {awb} का नया पता पुष्टि करें: {line1}, लैंडमार्क: {landmark}, पिनकोड: {pincode}। क्या यह सही है? (हाँ / नहीं)",
        "ta": f"{awb} ஆர்டருக்கான புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}, அடையாளம்: {landmark}, பின்கோடு: {pincode}. இது சரியா? (ஆம் / இல்லை)",
    }
    return msgs[lang]


def confirm_prepaid_msg(language: str, awb: str, cod_amount: int | float) -> str:
    lang = _lang(language)
    amt = f"₹{int(cod_amount)}" if float(cod_amount).is_integer() else f"₹{cod_amount}"
    msgs = {
        "en": f"Just to confirm: switch your {awb} COD order ({amt}) to online prepaid and send the payment link? (Yes / No)",
        "hinglish": f"Confirm karein: {awb} COD order ({amt}) ko online prepaid par switch karke payment link bhejein? (Haan / Nahi)",
        "hi": f"कृपया पुष्टि करें: क्या आपका {awb} COD ऑर्डर ({amt}) ऑनलाइन प्रीपेड में बदलकर पेमेंट लिंक भेजें? (हाँ / नहीं)",
        "ta": f"உறுதிப்படுத்தவும்: {awb} COD ஆர்டரை ({amt}) ஆன்லைன் ப்ரீபெய்டுக்கு மாற்றி கட்டண இணைப்பை அனுப்பலாமா? (ஆம் / இல்லை)",
    }
    return msgs[lang]


def confirm_rto_msg(language: str, awb: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": f"Understood — we won't push you. Please confirm you'd like to cancel and return order {awb} (RTO). (Yes / No)",
        "hinglish": f"Samajh gaye — koi dikkat nahi. Confirm karein ki aap order {awb} cancel aur return (RTO) karana chahte hain. (Haan / Nahi)",
        "hi": f"समझ गए। कृपया पुष्टि करें कि आप ऑर्डर {awb} रद्द करके वापस (RTO) भेजना चाहते हैं। (हाँ / नहीं)",
        "ta": f"புரிந்தது. ஆர்டர் {awb} ரத்து செய்து திருப்பி அனுப்ப (RTO) விரும்புகிறீர்களா என உறுதிப்படுத்தவும். (ஆம் / இல்லை)",
    }
    return msgs[lang]


def sunday_blocked_msg(language: str, options: list[date]) -> str:
    lang = _lang(language)
    opts = ", ".join(format_date_human(d, lang) for d in options)
    msgs = {
        "en": f"Sorry, we do not deliver on Sundays. Please pick another day within our window ({opts}) and a slot (morning, afternoon, or evening).",
        "hinglish": f"Maaf kijiye, Sunday ko delivery nahi hoti. Kripya in dino mein se chunein ({opts}) aur slot (subah, dopahar ya shaam) batayein.",
        "hi": f"माफ़ कीजिए, रविवार को डिलीवरी नहीं होती। कृपया इन दिनों में से चुनें ({opts}) और समय (सुबह, दोपहर या शाम) बताएं।",
        "ta": f"மன்னிக்கவும், ஞாயிற்றுக்கிழமைகளில் டெலிவரி இல்லை. தயவுசெய்து இந்த நாட்களில் ஒன்றை ({opts}) மற்றும் நேரத்தை (காலை, மதியம் அல்லது மாலை) தேர்வு செய்யவும்.",
    }
    return msgs[lang]


def window_blocked_msg(language: str, options: list[date]) -> str:
    lang = _lang(language)
    opts = ", ".join(format_date_human(d, lang) for d in options)
    msgs = {
        "en": f"We can only schedule re-attempts from today up to 3 days ahead (excluding Sundays). Available days: {opts}. Which day and slot (morning, afternoon, evening) works?",
        "hinglish": f"Hum sirf aaj se 3 din ke andar (Sunday chhodkar) re-attempt schedule kar sakte hain. Available din: {opts}. Kaun sa din aur slot (subah, dopahar, shaam) theek rahega?",
        "hi": f"हम केवल आज से 3 दिन के भीतर (रविवार छोड़कर) दोबारा डिलीवरी तय कर सकते हैं। उपलब्ध दिन: {opts}। कौन सा दिन और समय सही रहेगा?",
        "ta": f"இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) மட்டுமே மீண்டும் டெலிவரி திட்டமிட முடியும். கிடைக்கும் நாட்கள்: {opts}. எந்த நாள் மற்றும் நேரம் வசதியானது?",
    }
    return msgs[lang]


def invalid_pincode_msg(language: str, bad_pin: str, *, unserviceable: bool = False) -> str:
    lang = _lang(language)
    if unserviceable:
        msgs = {
            "en": f"Pincode {bad_pin} is currently not serviceable by our courier network. Please share a valid, serviceable 6-digit pincode.",
            "hinglish": f"Pincode {bad_pin} par abhi hamari delivery service available nahi hai. Kripya koi sahi serviceable 6-digit pincode batayein.",
            "hi": f"पिनकोड {bad_pin} पर अभी हमारी डिलीवरी सेवा उपलब्ध नहीं है। कृपया कोई सही 6 अंकों का पिनकोड बताएं।",
            "ta": f"பின்கோடு {bad_pin} தற்போது எங்கள் டெலிவரி சேவைக்கு உட்படவில்லை. தயவுசெய்து சரியான 6 இலக்க பின்கோடை வழங்கவும்.",
        }
    else:
        msgs = {
            "en": f"The pincode '{bad_pin}' is not valid — Indian pincodes must be 6 digits. Please share the correct 6-digit pincode.",
            "hinglish": f"Pincode '{bad_pin}' galat hai — sahi pincode 6 digits ka hona chahiye. Kripya sahi 6-digit pincode batayein.",
            "hi": f"पिनकोड '{bad_pin}' सही नहीं है — पिनकोड 6 अंकों का होना चाहिए। कृपया सही 6 अंकों का पिनकोड बताएं।",
            "ta": f"பின்கோடு '{bad_pin}' தவறானது — பின்கோடு 6 இலக்கங்களாக இருக்க வேண்டும். தயவுசெய்து சரியான 6 இலக்க பின்கோடை பகிரவும்.",
        }
    return msgs[lang]


def missing_address_fields_msg(language: str, missing: list[str]) -> str:
    lang = _lang(language)
    label_map = {
        "en": {"line1": "house/flat number & street", "landmark": "nearby landmark", "pincode": "6-digit pincode"},
        "hinglish": {"line1": "ghar/flat number aur street", "landmark": "landmark", "pincode": "6-digit pincode"},
        "hi": {"line1": "घर/फ्लैट नंबर और पता", "landmark": "लैंडमार्क", "pincode": "6 अंकों का पिनकोड"},
        "ta": {"line1": "வீட்டு/பிளாட் எண்", "landmark": "அருகிலுள்ள அடையாளம்", "pincode": "6 இலக்க பின்கோடு"},
    }[lang]
    joined = ", ".join(label_map[m] for m in missing if m in label_map)
    msgs = {
        "en": f"To update your address, I still need: {joined}. Could you share that?",
        "hinglish": f"Address update karne ke liye abhi yeh chahiye: {joined}. Kripya share karein.",
        "hi": f"पता अपडेट करने के लिए कृपया यह भी बताएं: {joined}।",
        "ta": f"முகவரியை மாற்ற இன்னும் இது தேவைப்படுகிறது: {joined}. தயவுசெய்து பகிரவும்.",
    }
    return msgs[lang]


def redirect_msg(language: str, awb: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": f"I can only help with your delivery for order {awb}. Would you like to reschedule delivery, update the address, pay online (prepaid), or cancel (RTO)?",
        "hinglish": f"Main sirf aapke order {awb} ki delivery mein madad kar sakta hoon. Kya aap delivery reschedule, address update, online prepaid, ya cancel (RTO) karana chahenge?",
        "hi": f"मैं केवल आपके ऑर्डर {awb} की डिलीवरी में मदद कर सकता हूँ। क्या आप डिलीवरी का समय बदलना, पता अपडेट करना, ऑनलाइन भुगतान करना, या ऑर्डर रद्द (RTO) करना चाहते हैं?",
        "ta": f"உங்கள் ஆர்டர் {awb} டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும். டெலிவரியை மீண்டும் திட்டமிட, முகவரியை மாற்ற, ஆன்லைனில் செலுத்த அல்லது ஆர்டரை ரத்து (RTO) செய்ய விரும்புகிறீர்களா?",
    }
    return msgs[lang]


def done_msg(language: str, action: str, awb: str, extra: str = "") -> str:
    lang = _lang(language)
    if action == "reattempt":
        return {
            "en": f"Done! Re-attempt for {awb} is confirmed for {extra}. Our courier will see this on the next run.",
            "hinglish": f"Ho gaya! {awb} ki re-attempt delivery {extra} ke liye confirm ho gayi hai.",
            "hi": f"हो गया! {awb} की दोबारा डिलीवरी {extra} के लिए तय हो गई है।",
            "ta": f"முடிந்தது! {awb} ஆர்டருக்கான மறு டெலிவரி {extra} அன்று உறுதி செய்யப்பட்டது.",
        }[lang]
    if action == "address_update":
        return {
            "en": f"Done! Your updated address for {awb} has been saved in our system ({extra}).",
            "hinglish": f"Ho gaya! {awb} ka naya address system mein update ho gaya hai ({extra}).",
            "hi": f"हो गया! {awb} का नया पता हमारे सिस्टम में अपडेट हो गया है ({extra})।",
            "ta": f"முடிந்தது! {awb} ஆர்டருக்கான புதிய முகவரி புதுப்பிக்கப்பட்டது ({extra}).",
        }[lang]
    if action == "prepaid":
        return {
            "en": f"Done! Order {awb} is switched to prepaid. Complete payment using this link: {extra}",
            "hinglish": f"Ho gaya! Order {awb} prepaid par switch ho gaya hai. Is link se pay karein: {extra}",
            "hi": f"हो गया! ऑर्डर {awb} प्रीपेड में बदल दिया गया है। इस लिंक से भुगतान करें: {extra}",
            "ta": f"முடிந்தது! ஆர்டர் {awb} ப்ரீபெய்டுக்கு மாற்றப்பட்டது. இந்த இணைப்பில் செலுத்தவும்: {extra}",
        }[lang]
    return {
        "en": f"Done! Order {awb} has been marked for cancellation and return (RTO).",
        "hinglish": f"Ho gaya! Order {awb} cancel karke return (RTO) ke liye mark kar diya gaya hai.",
        "hi": f"हो गया! ऑर्डर {awb} रद्द करके वापसी (RTO) के लिए चिह्नित कर दिया गया है।",
        "ta": f"முடிந்தது! ஆர்டர் {awb} ரத்து செய்யப்பட்டு திருப்பி அனுப்புவதற்கு (RTO) குறிக்கப்பட்டது.",
    }[lang]


def reminder_msg(language: str, awb: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": f"Quick reminder about your delivery {awb}: reply with a convenient day & slot (morning/afternoon/evening), updated address, prepaid switch, or cancel. If we don't hear back, our ops team will follow up. Reply STOP to opt out.",
        "hinglish": f"Aapke order {awb} ke liye ek chhota reminder: delivery slot (subah/dopahar/shaam), naya address, online prepaid ya cancel batayein. Reply na milne par hamari ops team sampark karegi. Opt-out ke liye STOP likhein.",
        "hi": f"आपके ऑर्डर {awb} के लिए एक छोटा रिमाइंडर: कृपया पसंदीदा दिन और समय, नया पता, ऑनलाइन भुगतान या रद्द करने की जानकारी दें। उत्तर न मिलने पर हमारी टीम संपर्क करेगी। बंद करने के लिए STOP लिखें।",
        "ta": f"உங்கள் ஆர்டர் {awb} குறித்த நினைவூட்டல்: வசதியான நாள் மற்றும் நேரம், புதிய முகவரி, ஆன்லைன் கட்டணம் அல்லது ரத்து விவரத்தை அனுப்பவும். பதில் இல்லையென்றால் எங்கள் குழு தொடர்பு கொள்ளும். நிறுத்த STOP என அனுப்பவும்.",
    }
    return msgs[lang]


def clarify_msg(language: str, awb: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": f"Could you clarify how you'd like to proceed with order {awb}? You can share a day (today to +3 days, no Sunday) and slot (morning/afternoon/evening), a corrected address with landmark and 6-digit pincode, switch to prepaid, or cancel (RTO).",
        "hinglish": f"Kya aap bata sakte hain order {awb} ke liye kya karein? Day (aaj se 3 din, Sunday chhodkar) aur slot (subah/dopahar/shaam), sahi address (landmark aur 6-digit pincode ke saath), online prepaid ya cancel (RTO) batayein.",
        "hi": f"कृपया बताएं ऑर्डर {awb} के लिए आप क्या चाहते हैं? दिन (आज से 3 दिन, रविवार छोड़कर) और समय, पूरा पता (लैंडमार्क और 6 अंकों के पिनकोड सहित), ऑनलाइन प्रीपेड, या रद्द (RTO)।",
        "ta": f"ஆர்டர் {awb} குறித்து நீங்கள் என்ன செய்ய விரும்புகிறீர்கள் என்பதைத் தெரிவிக்கவும்: நாள் மற்றும் நேரம், புதிய முகவரி (அடையாளம் மற்றும் 6 இலக்க பின்கோட்), ஆன்லைன் ப்ரீபெய்ட், அல்லது ரத்து (RTO).",
    }
    return msgs[lang]


def pincode_check_unavailable_msg(language: str, pincode: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": f"I couldn't verify pincode {pincode} with our delivery system right now. Please try again in a moment, or our operations team can assist.",
        "hinglish": f"Abhi pincode {pincode} verify nahi ho pa raha hai. Kripya thodi der baad dobara try karein ya hamari ops team madad karegi.",
        "hi": f"अभी पिनकोड {pincode} की जाँच नहीं हो सकी। कृपया थोड़ी देर बाद फिर प्रयास करें या हमारी टीम सहायता करेगी।",
        "ta": f"தற்போது பின்கோடு {pincode} சரிபார்க்க முடியவில்லை. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும், அல்லது எங்கள் குழு உதவும்.",
    }
    return msgs[lang]


def ask_retry_after_no_msg(language: str) -> str:
    lang = _lang(language)
    msgs = {
        "en": "No problem! Please tell me what you'd like to update — date & slot, address, payment mode, or cancellation.",
        "hinglish": "Koi baat nahi! Batayein kya change karna hai — date aur slot, address, payment mode ya cancel.",
        "hi": "कोई बात नहीं! बताएं आप क्या बदलना चाहते हैं — दिन और समय, पता, भुगतान का तरीका या रद्द।",
        "ta": "பரவாயில்லை! எதை மாற்ற வேண்டும் எனத் தெரிவிக்கவும் — நாள் & நேரம், முகவரி, கட்டண முறை அல்லது ரத்து.",
    }
    return msgs[lang]
