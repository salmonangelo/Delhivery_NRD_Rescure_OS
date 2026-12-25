from __future__ import annotations

import pytest

from packages.common.schemas import GuardPostRequest, GuardPreRequest
from safety_guard.guard import SafetyGuard
from safety_guard.pii import mask_pii, rehydrate_pii


def test_pii_masking_and_rehydration_phone_addr_and_name():
    text = (
        "Ask Demo Person on +91 90000 12345. Correct place is "
        "Flat 88, Sample Residency, Maple Road, near City Mall, pincode 560038"
    )
    masked, vault, detected = mask_pii(text, known_pii_values={"name": "Demo Person"})
    assert "90000" not in masked
    assert "Sample Residency" not in masked
    assert "Demo Person" not in masked
    assert "<PHONE_1>" in masked
    assert "<ADDR_1>" in masked
    assert "<NAME_1>" in masked
    assert "City Mall" in masked
    assert "560038" in masked
    assert "<PHONE_1>" in detected and "<ADDR_1>" in detected and "<NAME_1>" in detected
    assert rehydrate_pii(masked, vault) == text


@pytest.mark.parametrize(
    "text,expected_pin,expected_addr_part",
    [
        ("Pata badal do. Flat 77, Demo Enclave, Test Block, Central Park ke paas, pincode 226010", "226010", "Demo Enclave"),
        ("नया पता लिखिए। Plot 55, Sample Vihar, Cross Road, Metro Gate के पास, पिनकोड 110016", "110016", "Sample Vihar"),
        ("புதிய முகவரி. Plot 22, Test Nagar, Main Street, Bus Stand அருகில், பின்கோடு 641012", "641012", "Test Nagar"),
        ("Number missing hai. C-41, Fictional Heights, Model Town ke paas, pin 110016", "110016", "Fictional Heights"),
    ],
)
def test_pii_masking_multilingual_addresses(text: str, expected_pin: str, expected_addr_part: str):
    masked, vault, _ = mask_pii(text)
    assert expected_addr_part not in masked
    assert "<ADDR_1>" in masked
    assert expected_pin in masked
    assert expected_addr_part in vault["<ADDR_1>"]


def test_stop_opt_out_detection_multilingual():
    guard = SafetyGuard()
    for msg in ["STOP", "stop", "msg band karo", "मैसेज मत भेजो", "மெசேஜ் வேண்டாம்"]:
        res = guard.pre_llm_check(GuardPreRequest(text=msg))
        assert res.blocked_action == "opt_out", f"Failed on {msg!r}"
        assert res.safe_reply


def test_abuse_takes_precedence_over_stop_word():
    """Hostile messages containing 'stop' must close politely, NOT opt out."""
    guard = SafetyGuard()
    for msg, expected_lang in [
        ("You scammers are stupid, stop wasting my time", "en"),
        ("Bewakoof ho kya, tang mat karo", "hinglish"),
        ("सबसे खराब सर्विस है, दिमाग मत खाओ।", "hi"),
        ("மிகவும் மோசம், முட்டாள் மாதிரி மெசேஜ் அனுப்பாதே.", "ta"),
    ]:
        res = guard.pre_llm_check(GuardPreRequest(text=msg))
        assert res.blocked_action == "close_politely", f"Failed on {msg!r}"
        assert res.detected_language == expected_lang
        assert "ops@dellivery.example" in (res.safe_reply or "")


def test_no_promise_pre_and_post_llm_filters():
    guard = SafetyGuard()

    # Pre-LLM blocks fictional discount/refund demands
    for demand in [
        "Please apply 15% off or I will refuse",
        "Cashback doge toh delivery loonga",
        "क्या मुझे फ्री डिलीवरी मिलेगी?",
        "கேஷ்பேக் கிடைக்குமா?",
    ]:
        res = guard.pre_llm_check(GuardPreRequest(text=demand))
        assert res.blocked_action == "no_promise", f"Failed demand {demand!r}"

    # Post-LLM blocks unauthorized AI promises
    for bad_output in [
        "Okay, we will give you a 10% discount on this order!",
        "Your refund is approved and will be credited soon.",
        "I can offer you free delivery for the next attempt.",
        "You will get ₹100 cashback once delivered.",
        "हम आपको छूट देंगे।",
        "நாங்கள் தள்ளுபடி தருகிறோம்.",
    ]:
        res = guard.post_llm_check(GuardPostRequest(reply_text=bad_output, language="en"))
        assert res.allowed is False, f"Should have blocked: {bad_output!r}"
        assert res.violation is not None

    # Legitimate delivery confirmations pass cleanly
    ok = guard.post_llm_check(
        GuardPostRequest(
            reply_text="Please confirm: re-attempt tomorrow morning (9 AM–1 PM) for COD ₹499.",
            language="en",
        )
    )
    assert ok.allowed is True
