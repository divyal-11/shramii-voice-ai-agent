"""Task 3: Decision Agent — deterministic technician scheduling, waitlist backfill, and human handoff."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shramii.schemas import (
    SLOT_LABELS,
    AgentDecision,
    CallOutcome,
    DecisionAction,
    ExtractedVisitDetails,
    HumanQueueTag,
    IntentOverride,
    ScheduleStatus,
    SlotCode,
    UrgencyLevel,
)


def _find_available_technician(
    *,
    slot_code: SlotCode,
    appliance_type: str,
    technicians: list[dict[str, Any]],
    occupied_pairs: set[tuple[str, str]],
    tech_load: dict[str, int],
    preferred_technician_id: str | None = None,
) -> str | None:
    """Select an available technician respecting capacity, no double-booking, and skill match."""
    eligible: list[dict[str, Any]] = []
    for tech in technicians:
        if not tech.get("is_active", True):
            continue
        tid = tech["technician_id"]
        if (tid, slot_code.value) in occupied_pairs:
            continue
        max_visits = int(tech.get("max_daily_visits", 4))
        if tech_load.get(tid, 0) >= max_visits:
            continue
        eligible.append(tech)

    if not eligible:
        return None

    def rank_key(tech: dict[str, Any]) -> tuple[int, int, int, str]:
        tid = tech["technician_id"]
        specs = {s.lower() for s in (tech.get("specializations") or [])}
        skill_match = 0 if appliance_type.lower() in specs else 1
        keep_pref = 0 if preferred_technician_id and tid == preferred_technician_id else 1
        return (skill_match, keep_pref, tech_load.get(tid, 0), tid)

    best = sorted(eligible, key=rank_key)[0]
    return best["technician_id"]


def _compute_alternative_slots(
    *,
    exclude_slot: SlotCode,
    appliance_type: str,
    technicians: list[dict[str, Any]],
    occupied_pairs: set[tuple[str, str]],
    tech_load: dict[str, int],
) -> list[SlotCode]:
    alternatives: list[SlotCode] = []
    for code in SlotCode:
        if code == exclude_slot:
            continue
        if _find_available_technician(
            slot_code=code,
            appliance_type=appliance_type,
            technicians=technicians,
            occupied_pairs=occupied_pairs,
            tech_load=tech_load,
        ):
            alternatives.append(code)
    return alternatives


def _promote_from_waitlist(
    *,
    freed_slot: SlotCode,
    freed_technician_id: str | None,
    technicians: list[dict[str, Any]],
    waiting_list: list[dict[str, Any]],
    occupied_pairs: set[tuple[str, str]],
    tech_load: dict[str, int],
) -> AgentDecision | None:
    """Assign highest-priority eligible waitlisted customer to a newly freed slot."""
    ordered = sorted(
        [w for w in waiting_list if w.get("waitlist_status") == "waiting" and not w.get("do_not_call", False)],
        key=lambda w: (int(w.get("priority", 3)), w["waitlist_id"]),
    )
    for candidate in ordered:
        pref = candidate.get("preferred_slot_code")
        if pref and pref != freed_slot.value:
            continue
        appliance = candidate.get("appliance_type", "Appliance")
        tech_id = _find_available_technician(
            slot_code=freed_slot,
            appliance_type=appliance,
            technicians=technicians,
            occupied_pairs=occupied_pairs,
            tech_load=tech_load,
            preferred_technician_id=freed_technician_id,
        )
        if not tech_id:
            return None
        return AgentDecision(
            visit_id=None,
            waitlist_id=candidate["waitlist_id"],
            customer_id=candidate["customer_id"],
            action=DecisionAction.ASSIGN_WAITLIST,
            schedule_status=ScheduleStatus.WAITLIST_ASSIGNED,
            technician_id=tech_id,
            slot_code=freed_slot,
            urgency=UrgencyLevel.NORMAL,
            requires_human=False,
            human_queue_tag=None,
            reason=(
                f"Promoted priority-{candidate.get('priority', 3)} waitlist customer {candidate['waitlist_id']} "
                f"({appliance}) to fill freed slot {freed_slot.value} with {tech_id}."
            ),
        )
    return None


def _build_occupancy(
    active_assignments: list[dict[str, Any]]
) -> tuple[set[tuple[str, str]], dict[str, int]]:
    occupied_pairs: set[tuple[str, str]] = set()
    tech_load: dict[str, int] = {}
    for row in active_assignments:
        tid = row.get("technician_id")
        slot = row.get("slot_code")
        if tid and slot:
            occupied_pairs.add((tid, slot))
            tech_load[tid] = tech_load.get(tid, 0) + 1
    return occupied_pairs, tech_load


def run_decision_agent(
    state: dict[str, Any],
    *,
    technicians: list[dict[str, Any]],
    active_assignments: list[dict[str, Any]],
    waiting_list: list[dict[str, Any]],
) -> dict[str, Any]:
    """Produce an auditable AgentDecision (+ optional waitlist promotion) with one-line reasons."""
    visit_id = state["visit_id"]
    customer_id = state["customer_id"]
    run_id = state.get("run_id", "run-local")
    session_id = state.get("session_id", f"SES-{visit_id}")
    appliance = state.get("appliance_type", "Appliance")
    original_slot = SlotCode(state["original_slot_code"])
    original_tech = state.get("assigned_technician_id")
    call_outcome = state.get("call_outcome", CallOutcome.NO_ANSWER.value)
    retry_exhausted = bool(state.get("retry_exhausted", False))
    rag_escalated = bool(state.get("rag_escalated", False))
    rag_answer = state.get("rag_answer")
    extracted_raw = state.get("extracted_details")
    extracted = (
        ExtractedVisitDetails.model_validate(extracted_raw) if extracted_raw else None
    )

    occupied_pairs, tech_load = _build_occupancy(active_assignments)
    decision_logs: list[dict[str, Any]] = list(state.get("decision_logs", []))
    transcript: list[dict[str, Any]] = list(state.get("transcript", []))

    waitlist_promotion: AgentDecision | None = None
    final_customer_message: str | None = None

    # 1. Do-Not-Call / Opt-Out (TC-08) — highest compliance priority
    if call_outcome == CallOutcome.DND_OPTED_OUT.value or (
        extracted and (extracted.do_not_call or extracted.intent_override == IntentOverride.DND)
    ):
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.DND_CLOSE,
            schedule_status=ScheduleStatus.DND_OPTED_OUT,
            technician_id=None,
            slot_code=None,
            urgency=UrgencyLevel.NORMAL,
            requires_human=False,
            human_queue_tag=None,
            reason="Customer opted out (DND); suppressed all future outreach and closed booking slot without calling again.",
        )
        final_customer_message = (
            "Understood. We have marked your number as Do-Not-Call and will not contact you again."
        )

    # 2. Urgent safety hazard (TC-06) — never schedule routinely
    elif extracted and extracted.safety_hazard:
        kw = ", ".join(extracted.safety_keywords_detected) or "safety hazard"
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.HUMAN_HANDOFF,
            schedule_status=ScheduleStatus.HUMAN_HANDOFF,
            technician_id=None,
            slot_code=None,
            urgency=UrgencyLevel.URGENT,
            requires_human=True,
            human_queue_tag=HumanQueueTag.SAFETY_HAZARD,
            reason=f"Escalated immediately to human support due to urgent safety hazard ({kw}); routine visit halted.",
        )
        final_customer_message = (
            "SAFETY ALERT: Please switch off and unplug the appliance immediately if safe to do so, keep away from it, "
            "and do not use it. I am escalating this urgently to a human safety specialist right now."
        )

    # 3. Calling menu retries exhausted (TC-01 wrong key / TC-02 no answer)
    elif retry_exhausted and call_outcome == CallOutcome.INVALID_KEY.value:
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.HUMAN_HANDOFF,
            schedule_status=ScheduleStatus.HUMAN_HANDOFF,
            technician_id=None,
            slot_code=None,
            urgency=UrgencyLevel.NORMAL,
            requires_human=True,
            human_queue_tag=HumanQueueTag.MAX_RETRIES,
            reason="Invalid DTMF key persisted past max retries; escalated to human agent to confirm booking.",
        )
        final_customer_message = (
            "We could not capture a valid keypad option. A human agent will reach out to confirm your booking."
        )

    elif retry_exhausted and call_outcome == CallOutcome.NO_ANSWER.value:
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.HUMAN_HANDOFF,
            schedule_status=ScheduleStatus.HUMAN_HANDOFF,
            technician_id=None,
            slot_code=None,
            urgency=UrgencyLevel.NORMAL,
            requires_human=True,
            human_queue_tag=HumanQueueTag.NO_ANSWER,
            reason="No answer after retry attempts; sent follow-up SMS note and queued human callback to avoid wasted dispatch.",
        )
        final_customer_message = (
            "We missed you on the phone. We have noted a follow-up callback request with our support team."
        )

    # 4. RAG unknown answer / pricing escalation (TC-07)
    elif rag_escalated:
        is_price_question = bool(
            extracted
            and extracted.customer_question
            and any(
                w in extracted.customer_question.lower()
                for w in ("cost", "price", "charge", "fee", "kharcha", "kitna", "खर्च", "कीमत")
            )
        )
        tag = HumanQueueTag.UNKNOWN_PRICING if is_price_question else HumanQueueTag.RAG_UNAVAILABLE
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.HUMAN_HANDOFF,
            schedule_status=ScheduleStatus.HUMAN_HANDOFF,
            technician_id=None,
            slot_code=None,
            urgency=UrgencyLevel.NORMAL,
            requires_human=True,
            human_queue_tag=tag,
            reason=(
                "Exact repair cost is not available in FAQ/price list; escalated customer question to human specialist."
                if tag == HumanQueueTag.UNKNOWN_PRICING
                else "FAQ knowledge base could not answer the customer's question; escalated to human specialist."
            ),
        )
        final_customer_message = rag_answer or (
            "I don't know the exact answer from our FAQ and am passing this to a human specialist."
        )

    # 5. Cancellation or contradiction override (TC-03: Pressed 1 then "not home")
    elif call_outcome == CallOutcome.CANCELLED.value or (
        extracted and extracted.intent_override == IntentOverride.CANCEL
    ):
        contradiction = call_outcome == CallOutcome.CONFIRMED.value
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.CANCEL,
            schedule_status=ScheduleStatus.CANCELLED,
            technician_id=None,
            slot_code=None,
            urgency=UrgencyLevel.NORMAL,
            requires_human=False,
            human_queue_tag=None,
            reason=(
                f"Overrode DTMF confirm to CANCEL after customer stated unavailability; freed {original_slot.value} for waitlist."
                if contradiction
                else f"Customer cancelled visit via menu; freed {original_slot.value} for waiting list backfill."
            ),
        )
        waitlist_promotion = _promote_from_waitlist(
            freed_slot=original_slot,
            freed_technician_id=original_tech,
            technicians=technicians,
            waiting_list=waiting_list,
            occupied_pairs=occupied_pairs,
            tech_load=tech_load,
        )
        promo_note = (
            f" Waitlist customer {waitlist_promotion.waitlist_id} has been assigned to the freed slot."
            if waitlist_promotion
            else ""
        )
        final_customer_message = (
            f"Got it — we have cancelled tomorrow's visit instead of keeping it confirmed.{promo_note}"
            if contradiction
            else f"Your visit for tomorrow has been cancelled.{promo_note}"
        )

    # 6. Ambiguous/uncertain time preference (TC-04) — never guess
    elif extracted and (extracted.slot_is_ambiguous or extracted.needs_clarification):
        raw_pref = extracted.preferred_slot_raw or "unspecified time"
        decision = AgentDecision(
            visit_id=visit_id,
            customer_id=customer_id,
            action=DecisionAction.HUMAN_HANDOFF,
            schedule_status=ScheduleStatus.HUMAN_HANDOFF,
            technician_id=None,
            slot_code=None,
            urgency=extracted.urgency_level,
            requires_human=True,
            human_queue_tag=HumanQueueTag.AMBIGUOUS_TIME,
            reason=f"Preferred time '{raw_pref}' is ambiguous/uncertain; routed to human agent to confirm exact slot.",
        )
        final_customer_message = (
            f"Since '{raw_pref}' is flexible, I won't guess a slot. A human coordinator will confirm your exact timing."
        )

    # 7. Confirm or Reschedule with capacity & collision check (TC-05 + happy paths)
    else:
        requested_slot = (
            extracted.preferred_slot_code
            if extracted and extracted.preferred_slot_code
            else original_slot
        )
        is_reschedule = (
            call_outcome == CallOutcome.RESCHEDULE_REQUESTED.value
            or requested_slot != original_slot
            or (extracted is not None and extracted.intent_override == IntentOverride.RESCHEDULE)
        )
        chosen_tech = _find_available_technician(
            slot_code=requested_slot,
            appliance_type=appliance,
            technicians=technicians,
            occupied_pairs=occupied_pairs,
            tech_load=tech_load,
            preferred_technician_id=original_tech if requested_slot == original_slot else None,
        )

        if chosen_tech is None:
            # TC-05: Requested slot is completely full across all technicians
            alternatives = _compute_alternative_slots(
                exclude_slot=requested_slot,
                appliance_type=appliance,
                technicians=technicians,
                occupied_pairs=occupied_pairs,
                tech_load=tech_load,
            )
            alt_text = (
                ", ".join(f"{s.value} ({SLOT_LABELS[s]})" for s in alternatives)
                if alternatives
                else "none available tomorrow"
            )
            decision = AgentDecision(
                visit_id=visit_id,
                customer_id=customer_id,
                action=DecisionAction.HUMAN_HANDOFF,
                schedule_status=ScheduleStatus.HUMAN_HANDOFF,
                technician_id=None,
                slot_code=None,
                urgency=extracted.urgency_level if extracted else UrgencyLevel.NORMAL,
                requires_human=True,
                human_queue_tag=HumanQueueTag.SLOT_FULL,
                reason=(
                    f"Requested slot {requested_slot.value} is full across all technicians; "
                    f"offered alternatives ({alt_text}) and routed to human without double-booking."
                ),
                alternative_slots=alternatives,
            )
            final_customer_message = (
                f"Sorry, {requested_slot.value} ({SLOT_LABELS[requested_slot]}) is fully booked. "
                f"Open alternatives tomorrow: {alt_text}. A human coordinator will confirm your preferred option."
            )
        elif is_reschedule and requested_slot != original_slot:
            decision = AgentDecision(
                visit_id=visit_id,
                customer_id=customer_id,
                action=DecisionAction.RESCHEDULE,
                schedule_status=ScheduleStatus.RESCHEDULED,
                technician_id=chosen_tech,
                slot_code=requested_slot,
                urgency=extracted.urgency_level if extracted else UrgencyLevel.NORMAL,
                requires_human=False,
                human_queue_tag=None,
                reason=(
                    f"Rescheduled {appliance} visit from {original_slot.value} to "
                    f"{requested_slot.value} with {chosen_tech}; original slot freed for waitlist."
                ),
            )
            occupied_pairs.add((chosen_tech, requested_slot.value))
            tech_load[chosen_tech] = tech_load.get(chosen_tech, 0) + 1
            waitlist_promotion = _promote_from_waitlist(
                freed_slot=original_slot,
                freed_technician_id=original_tech,
                technicians=technicians,
                waiting_list=waiting_list,
                occupied_pairs=occupied_pairs,
                tech_load=tech_load,
            )
            final_customer_message = (
                f"Your visit has been rescheduled to {requested_slot.value} ({SLOT_LABELS[requested_slot]}) "
                f"with technician {chosen_tech}."
            )
        else:
            decision = AgentDecision(
                visit_id=visit_id,
                customer_id=customer_id,
                action=DecisionAction.CONFIRM,
                schedule_status=ScheduleStatus.CONFIRMED,
                technician_id=chosen_tech,
                slot_code=requested_slot,
                urgency=extracted.urgency_level if extracted else UrgencyLevel.NORMAL,
                requires_human=False,
                human_queue_tag=None,
                reason=(
                    f"Confirmed {appliance} visit in {requested_slot.value} "
                    f"({SLOT_LABELS[requested_slot]}) with {chosen_tech}."
                ),
            )
            final_customer_message = (
                f"Your visit is confirmed for {requested_slot.value} ({SLOT_LABELS[requested_slot]}) "
                f"with technician {chosen_tech}."
            )

    if final_customer_message:
        transcript.append(
            {
                "turn": len(transcript) + 1,
                "role": "agent",
                "message": final_customer_message,
                "dtmf_key": None,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    decision_logs.append(
        {
            "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
            "session_id": session_id,
            "run_id": run_id,
            "visit_id": visit_id,
            "waitlist_id": None,
            "customer_id": customer_id,
            "agent_name": "decision_agent",
            "event_type": f"decision_{decision.action.value}",
            "requires_human": decision.requires_human,
            "human_queue_tag": decision.human_queue_tag.value if decision.human_queue_tag else None,
            "urgency": decision.urgency.value,
            "reason": decision.reason,
            "payload": decision.model_dump(mode="json"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    if waitlist_promotion is not None:
        decision_logs.append(
            {
                "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                "session_id": session_id,
                "run_id": run_id,
                "visit_id": None,
                "waitlist_id": waitlist_promotion.waitlist_id,
                "customer_id": waitlist_promotion.customer_id,
                "agent_name": "decision_agent",
                "event_type": "waitlist_promoted",
                "requires_human": False,
                "human_queue_tag": None,
                "urgency": waitlist_promotion.urgency.value,
                "reason": waitlist_promotion.reason,
                "payload": waitlist_promotion.model_dump(mode="json"),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    return {
        "decision": decision.model_dump(mode="json"),
        "waitlist_promotion": waitlist_promotion.model_dump(mode="json") if waitlist_promotion else None,
        "requires_human": decision.requires_human,
        "human_queue_tag": decision.human_queue_tag.value if decision.human_queue_tag else None,
        "urgency": decision.urgency.value,
        "status": "escalated" if decision.requires_human else "completed",
        "transcript": transcript,
        "decision_logs": decision_logs,
    }
