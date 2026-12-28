"""Smoke tests ensuring Pydantic schemas enforce docs/CONTRACT.md invariants."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from shramii.schemas import (
    AgentDecision,
    DecisionAction,
    ExtractedVisitDetails,
    HumanQueueTag,
    IntentOverride,
    LanguageCode,
    ScheduleStatus,
    SlotCode,
    UrgencyLevel,
)


def test_extracted_details_rejects_ambiguous_with_slot() -> None:
    with pytest.raises(ValidationError):
        ExtractedVisitDetails(
            language_detected=LanguageCode.EN,
            preferred_slot_raw="sometime after lunch, maybe",
            preferred_slot_code=SlotCode.AFTERNOON,
            slot_is_ambiguous=True,
        )


def test_extracted_details_rejects_dnd_without_override() -> None:
    with pytest.raises(ValidationError):
        ExtractedVisitDetails(
            do_not_call=True,
            intent_override=IntentOverride.NONE,
        )


def test_extracted_details_rejects_safety_hazard_not_urgent() -> None:
    with pytest.raises(ValidationError):
        ExtractedVisitDetails(
            safety_hazard=True,
            urgency_level=UrgencyLevel.HIGH,
        )


def test_agent_decision_requires_xor_source_and_active_assignment() -> None:
    with pytest.raises(ValidationError):
        AgentDecision(
            visit_id="VISIT-001",
            waitlist_id="WL-001",
            customer_id="CUST-001",
            action=DecisionAction.CONFIRM,
            schedule_status=ScheduleStatus.CONFIRMED,
            technician_id="TECH-01",
            slot_code=SlotCode.MORNING_1,
            reason="Invalid dual source test.",
        )

    with pytest.raises(ValidationError):
        AgentDecision(
            visit_id="VISIT-001",
            customer_id="CUST-001",
            action=DecisionAction.CONFIRM,
            schedule_status=ScheduleStatus.CONFIRMED,
            technician_id=None,
            slot_code=SlotCode.MORNING_1,
            reason="Missing technician test.",
        )


def test_agent_decision_valid_human_handoff() -> None:
    decision = AgentDecision(
        visit_id="VISIT-006",
        customer_id="CUST-006",
        action=DecisionAction.HUMAN_HANDOFF,
        schedule_status=ScheduleStatus.HUMAN_HANDOFF,
        urgency=UrgencyLevel.URGENT,
        requires_human=True,
        human_queue_tag=HumanQueueTag.SAFETY_HAZARD,
        reason="Escalated due to reported burning smell.",
    )
    assert decision.requires_human is True
    assert decision.technician_id is None
