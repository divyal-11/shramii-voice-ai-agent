"""Unit tests for Task 2: Bilingual Detail Extraction Agent & policy guardrails."""

from __future__ import annotations

from shramii.agents.detail_agent import apply_policy_guardrails, run_detail_agent
from shramii.schemas import (
    ExtractedVisitDetails,
    IntentOverride,
    LanguageCode,
    SlotCode,
    UrgencyLevel,
)


def _state(reply: str, *, call_outcome: str = "confirmed", appliance: str = "AC") -> dict:
    return {
        "run_id": "test-run",
        "session_id": "SES-D1",
        "visit_id": "VISIT-001",
        "customer_id": "CUST-001",
        "call_outcome": call_outcome,
        "appliance_type": appliance,
        "original_slot_code": "MORNING_1",
        "address_landmark": None,
        "free_text_reply": reply,
    }


def test_hindi_devanagari_extraction():
    out = run_detail_agent(
        _state("मेरा फ्रिज का दरवाज़ा खराब है, एचएसआर पार्क के पास, शाम 4 बजे आ जाना")
    )
    d = out["extracted_details"]
    assert d["language_detected"] == "hi"
    assert d["appliance_type"] == "Refrigerator"
    assert d["preferred_slot_code"] == "EVENING"
    assert d["slot_is_ambiguous"] is False


def test_hinglish_safety_hazard_forced_urgent():
    out = run_detail_agent(
        _state("Microwave se jalne ki smell aa rahi hai aur dhua nikal raha hai", appliance="Microwave")
    )
    d = out["extracted_details"]
    assert d["language_detected"] == "hinglish"
    assert d["safety_hazard"] is True
    assert d["urgency_level"] == "urgent"
    assert len(d["safety_keywords_detected"]) >= 1


def test_guardrail_overrides_careless_llm_ambiguous_slot():
    # Even if an LLM guessed AFTERNOON for "after lunch, maybe", guardrail must clear it!
    naive_llm_output = ExtractedVisitDetails(
        language_detected=LanguageCode.EN,
        preferred_slot_raw="after lunch, maybe",
        preferred_slot_code=SlotCode.AFTERNOON,
        slot_is_ambiguous=False,
    )
    hardened = apply_policy_guardrails(
        naive_llm_output,
        "Come sometime after lunch, maybe",
        call_outcome="reschedule_requested",
        known_appliance="AC",
    )
    assert hardened.slot_is_ambiguous is True
    assert hardened.preferred_slot_code is None
    assert hardened.needs_clarification is True


def test_guardrail_enforces_contradiction_and_dnd():
    c = apply_policy_guardrails(
        ExtractedVisitDetails(language_detected=LanguageCode.EN, intent_override=IntentOverride.NONE),
        "Actually, I will not be home",
        call_outcome="confirmed",
    )
    assert c.intent_override == IntentOverride.CANCEL

    dnd = apply_policy_guardrails(
        ExtractedVisitDetails(language_detected=LanguageCode.EN),
        "Do not call me again",
        call_outcome="confirmed",
    )
    assert dnd.do_not_call is True
    assert dnd.intent_override == IntentOverride.DND


def test_guardrail_forces_burning_smell_urgent():
    s = apply_policy_guardrails(
        ExtractedVisitDetails(urgency_level=UrgencyLevel.NORMAL, safety_hazard=False),
        "There is a burning smell from the appliance",
        call_outcome="confirmed",
    )
    assert s.safety_hazard is True
    assert s.urgency_level == UrgencyLevel.URGENT


def test_guardrail_respects_negations_and_time_scoped_dnd():
    # Must NOT cancel when customer explicitly says do not cancel
    keep = run_detail_agent(_state("Please do not cancel my visit, I will be home"))
    assert keep["extracted_details"]["intent_override"] == "none"

    keep2 = run_detail_agent(_state("Don't cancel the visit tomorrow"))
    assert keep2["extracted_details"]["intent_override"] == "none"

    # Must NOT trigger permanent DND for time-scoped "don't call before 9 AM"
    scoped = run_detail_agent(_state("Please don't call before 9 AM, call me at 10 AM"))
    assert scoped["extracted_details"]["do_not_call"] is False

    # Must NOT trigger urgent hazard for negated "no burning smell"
    safe = run_detail_agent(_state("There is no burning smell, just AC not cooling"))
    assert safe["extracted_details"]["safety_hazard"] is False

    # Must catch Hindi Devanagari DND "मुझे दोबारा कॉल मत कीजिए"
    hi_dnd = run_detail_agent(_state("मुझे दोबारा कॉल मत कीजिए"))
    assert hi_dnd["extracted_details"]["do_not_call"] is True
    assert hi_dnd["extracted_details"]["intent_override"] == "dnd"

    # Must keep "Maybe 4 PM to 6 PM" ambiguous rather than locking EVENING
    maybe_slot = run_detail_agent(_state("Maybe 4 PM to 6 PM", call_outcome="reschedule_requested"))
    assert maybe_slot["extracted_details"]["slot_is_ambiguous"] is True
    assert maybe_slot["extracted_details"]["preferred_slot_code"] is None

    # Pressing 3 (reschedule) with empty text must request clarification instead of confirming old slot
    empty_resched = run_detail_agent(_state("", call_outcome="reschedule_requested"))
    assert empty_resched["extracted_details"]["needs_clarification"] is True
    assert empty_resched["extracted_details"]["preferred_slot_code"] is None

    # Half-hour slot "12:30 PM" resolves to MORNING_2
    half_hr = run_detail_agent(_state("Come at 12:30 PM tomorrow", call_outcome="reschedule_requested"))
    assert half_hr["extracted_details"]["preferred_slot_code"] == "MORNING_2"

