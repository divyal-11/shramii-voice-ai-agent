"""Task 1: Calling Agent — IVR menu prompt, DTMF/no-answer handling, and attempt logging."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shramii.agents.detail_agent import has_safety_hazard, is_dnd_request
from shramii.schemas import CallOutcome

CALLING_PROMPT = "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _detect_inline_dnd(value: str | None) -> bool:
    return is_dnd_request(value)


def run_calling_agent(
    state: dict[str, Any],
    *,
    max_dtmf_retries: int = 2,
    max_no_answer_retries: int = 2,
) -> dict[str, Any]:
    """Simulate the outbound confirmation call and save every single attempt."""
    visit_id = state["visit_id"]
    customer_id = state["customer_id"]
    run_id = state.get("run_id", "run-local")
    session_id = state.get("session_id", f"SES-{visit_id}")
    transcript: list[dict[str, Any]] = list(state.get("transcript", []))
    call_records: list[dict[str, Any]] = list(state.get("call_records", []))
    decision_logs: list[dict[str, Any]] = list(state.get("decision_logs", []))

    def add_turn(role: str, message: str, dtmf_key: str | None = None) -> None:
        transcript.append(
            {
                "turn": len(transcript) + 1,
                "role": role,
                "message": message,
                "dtmf_key": dtmf_key,
                "timestamp": _utc_now(),
            }
        )

    def add_log(event_type: str, reason: str, *, requires_human: bool = False, tag: str | None = None, payload: dict[str, Any] | None = None) -> None:
        decision_logs.append(
            {
                "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                "session_id": session_id,
                "run_id": run_id,
                "visit_id": visit_id,
                "waitlist_id": None,
                "customer_id": customer_id,
                "agent_name": "calling_agent",
                "event_type": event_type,
                "requires_human": requires_human,
                "human_queue_tag": tag,
                "urgency": "normal",
                "reason": reason,
                "payload": payload or {},
                "created_at": _utc_now(),
            }
        )

    # Pre-call suppression: honor existing DND flag immediately.
    if state.get("do_not_call_existing"):
        reply = "Customer is on the Do-Not-Call list. Skipping outbound call."
        call_records.append(
            {
                "run_id": run_id,
                "visit_id": visit_id,
                "customer_id": customer_id,
                "attempt_number": 1,
                "dtmf_key": None,
                "outcome": CallOutcome.DND_OPTED_OUT.value,
                "prompt_sent": CALLING_PROMPT,
                "customer_reply": None,
                "agent_reply": reply,
                "mongo_session_id": session_id,
            }
        )
        add_turn("system", reply)
        add_log("dnd_skipped", "Skipped call because customer previously opted out (DND).")
        return {
            "attempt_number": 1,
            "call_outcome": CallOutcome.DND_OPTED_OUT.value,
            "calling_reply": reply,
            "retry_exhausted": False,
            "transcript": transcript,
            "call_records": call_records,
            "decision_logs": decision_logs,
        }

    raw_inputs: list[str | None] = list(state.get("dtmf_inputs") or [])
    free_text = state.get("free_text_reply")

    # If the caller uttered DND directly with no DTMF input, handle immediately —
    # UNLESS a safety hazard was ALSO mentioned (Bug 3: never suppress an urgent hazard!).
    if not raw_inputs and _detect_inline_dnd(free_text):
        add_turn("agent", CALLING_PROMPT)
        if has_safety_hazard(free_text):
            reply = (
                "Understood — we are marking your number as Do-Not-Call, and we also detected an urgent safety hazard. "
                "Routing immediately to our detail and safety triage."
            )
            add_turn("agent", reply)
            call_records.append(
                {
                    "run_id": run_id,
                    "visit_id": visit_id,
                    "customer_id": customer_id,
                    "attempt_number": 1,
                    "dtmf_key": None,
                    "outcome": CallOutcome.DND_OPTED_OUT.value,
                    "prompt_sent": CALLING_PROMPT,
                    "customer_reply": free_text,
                    "agent_reply": reply,
                    "mongo_session_id": session_id,
                }
            )
            add_log(
                "dnd_with_safety_hazard",
                "Customer requested DND and reported a safety hazard; preserving urgent triage.",
                requires_human=True,
                tag="safety_hazard",
            )
            return {
                "attempt_number": 1,
                "call_outcome": CallOutcome.DND_OPTED_OUT.value,
                "calling_reply": reply,
                "retry_exhausted": False,
                "transcript": transcript,
                "call_records": call_records,
                "decision_logs": decision_logs,
            }
        add_turn("customer", str(free_text))
        reply = "Understood. We have added you to our Do-Not-Call list and will not call you again."
        add_turn("agent", reply)
        call_records.append(
            {
                "run_id": run_id,
                "visit_id": visit_id,
                "customer_id": customer_id,
                "attempt_number": 1,
                "dtmf_key": None,
                "outcome": CallOutcome.DND_OPTED_OUT.value,
                "prompt_sent": CALLING_PROMPT,
                "customer_reply": free_text,
                "agent_reply": reply,
                "mongo_session_id": session_id,
            }
        )
        add_log("dnd_opted_out", "Customer requested Do-Not-Call during initial prompt.")
        return {
            "attempt_number": 1,
            "call_outcome": CallOutcome.DND_OPTED_OUT.value,
            "calling_reply": reply,
            "retry_exhausted": False,
            "transcript": transcript,
            "call_records": call_records,
            "decision_logs": decision_logs,
        }

    # Empty input list represents a single no-answer attempt.
    if not raw_inputs:
        raw_inputs = [None]

    invalid_count = 0
    no_answer_count = 0
    last_outcome = CallOutcome.NO_ANSWER
    last_reply = ""
    attempt_number = 0

    for raw in raw_inputs:
        attempt_number += 1
        prompt = (
            CALLING_PROMPT
            if attempt_number == 1
            else f"Attempt {attempt_number}: {CALLING_PROMPT}"
        )
        add_turn("agent", prompt)

        token = None if raw is None else str(raw).strip()

        if token is not None and _detect_inline_dnd(token):
            add_turn("customer", token)
            last_outcome = CallOutcome.DND_OPTED_OUT
            last_reply = "Understood. We have marked your number as Do-Not-Call and will not contact you again."
            add_turn("agent", last_reply)
            call_records.append(
                {
                    "run_id": run_id,
                    "visit_id": visit_id,
                    "customer_id": customer_id,
                    "attempt_number": attempt_number,
                    "dtmf_key": None,
                    "outcome": last_outcome.value,
                    "prompt_sent": prompt,
                    "customer_reply": token,
                    "agent_reply": last_reply,
                    "mongo_session_id": session_id,
                }
            )
            add_log("dnd_opted_out", "Customer requested Do-Not-Call during calling menu.")
            return {
                "attempt_number": attempt_number,
                "call_outcome": last_outcome.value,
                "calling_reply": last_reply,
                "retry_exhausted": False,
                "transcript": transcript,
                "call_records": call_records,
                "decision_logs": decision_logs,
            }

        if token is None or token == "" or token.lower() in {"no_answer", "timeout", "voicemail"}:
            no_answer_count += 1
            last_outcome = CallOutcome.NO_ANSWER
            add_turn("customer", "[No answer]", dtmf_key=None)
            if no_answer_count < max_no_answer_retries:
                last_reply = "No answer on this call. We will retry shortly and send a polite SMS reminder."
            else:
                last_reply = (
                    "We could not reach you after multiple attempts. "
                    "We have left a follow-up note and routed this visit for human callback."
                )
            add_turn("agent", last_reply)
            call_records.append(
                {
                    "run_id": run_id,
                    "visit_id": visit_id,
                    "customer_id": customer_id,
                    "attempt_number": attempt_number,
                    "dtmf_key": None,
                    "outcome": last_outcome.value,
                    "prompt_sent": prompt,
                    "customer_reply": None,
                    "agent_reply": last_reply,
                    "mongo_session_id": session_id,
                }
            )
            add_log(
                "no_answer_recorded",
                f"No answer recorded on attempt {attempt_number}.",
                payload={"attempt_number": attempt_number},
            )
            if no_answer_count >= max_no_answer_retries:
                break
            continue

        if token == "1":
            add_turn("customer", "1", dtmf_key="1")
            last_outcome = CallOutcome.CONFIRMED
            last_reply = (
                "Thank you for confirming tomorrow's visit. "
                "Please share the appliance problem, address landmark, and preferred time slot (in Hindi or English)."
            )
            add_turn("agent", last_reply)
            call_records.append(
                {
                    "run_id": run_id,
                    "visit_id": visit_id,
                    "customer_id": customer_id,
                    "attempt_number": attempt_number,
                    "dtmf_key": "1",
                    "outcome": last_outcome.value,
                    "prompt_sent": prompt,
                    "customer_reply": "1",
                    "agent_reply": last_reply,
                    "mongo_session_id": session_id,
                }
            )
            add_log("dtmf_confirmed", "Customer pressed 1 to confirm tomorrow's visit.")
            return {
                "attempt_number": attempt_number,
                "call_outcome": last_outcome.value,
                "calling_reply": last_reply,
                "retry_exhausted": False,
                "transcript": transcript,
                "call_records": call_records,
                "decision_logs": decision_logs,
            }

        if token == "2":
            add_turn("customer", "2", dtmf_key="2")
            last_outcome = CallOutcome.CANCELLED
            last_reply = (
                "Your visit for tomorrow has been cancelled. "
                "We will free the slot for another waiting customer. Call us anytime to rebook."
            )
            add_turn("agent", last_reply)
            call_records.append(
                {
                    "run_id": run_id,
                    "visit_id": visit_id,
                    "customer_id": customer_id,
                    "attempt_number": attempt_number,
                    "dtmf_key": "2",
                    "outcome": last_outcome.value,
                    "prompt_sent": prompt,
                    "customer_reply": "2",
                    "agent_reply": last_reply,
                    "mongo_session_id": session_id,
                }
            )
            add_log("dtmf_cancelled", "Customer pressed 2 to cancel tomorrow's visit.")
            return {
                "attempt_number": attempt_number,
                "call_outcome": last_outcome.value,
                "calling_reply": last_reply,
                "retry_exhausted": False,
                "transcript": transcript,
                "call_records": call_records,
                "decision_logs": decision_logs,
            }

        if token == "3":
            add_turn("customer", "3", dtmf_key="3")
            last_outcome = CallOutcome.RESCHEDULE_REQUESTED
            last_reply = (
                "Sure, let's reschedule tomorrow's visit. "
                "Please tell us the appliance problem, address landmark, and your preferred time slot (in Hindi or English)."
            )
            add_turn("agent", last_reply)
            call_records.append(
                {
                    "run_id": run_id,
                    "visit_id": visit_id,
                    "customer_id": customer_id,
                    "attempt_number": attempt_number,
                    "dtmf_key": "3",
                    "outcome": last_outcome.value,
                    "prompt_sent": prompt,
                    "customer_reply": "3",
                    "agent_reply": last_reply,
                    "mongo_session_id": session_id,
                }
            )
            add_log(
                "dtmf_reschedule_requested",
                "Customer pressed 3 to reschedule tomorrow's visit.",
            )
            return {
                "attempt_number": attempt_number,
                "call_outcome": last_outcome.value,
                "calling_reply": last_reply,
                "retry_exhausted": False,
                "transcript": transcript,
                "call_records": call_records,
                "decision_logs": decision_logs,
            }

        # Wrong / invalid key (e.g. "7")
        invalid_count += 1
        last_outcome = CallOutcome.INVALID_KEY
        add_turn("customer", token, dtmf_key=token)
        if invalid_count < max_dtmf_retries:
            last_reply = (
                f"Sorry, '{token}' is not a valid option. "
                "Please press 1 to confirm, 2 to cancel, or 3 to reschedule."
            )
        else:
            last_reply = (
                f"Sorry, '{token}' is still not a valid option. "
                "We are connecting your booking to a human agent to assist you."
            )
        add_turn("agent", last_reply)
        call_records.append(
            {
                "run_id": run_id,
                "visit_id": visit_id,
                "customer_id": customer_id,
                "attempt_number": attempt_number,
                "dtmf_key": token,
                "outcome": last_outcome.value,
                "prompt_sent": prompt,
                "customer_reply": token,
                "agent_reply": last_reply,
                "mongo_session_id": session_id,
            }
        )
        add_log(
            "invalid_key_recorded",
            f"Customer pressed invalid key '{token}' on attempt {attempt_number}.",
            payload={"dtmf_key": token, "attempt_number": attempt_number},
        )
        if invalid_count >= max_dtmf_retries:
            break

    # Exhausted all provided or max retry attempts without valid selection.
    tag = "max_retries" if last_outcome == CallOutcome.INVALID_KEY else "no_answer"
    hit_limit = (
        invalid_count >= max_dtmf_retries
        if last_outcome == CallOutcome.INVALID_KEY
        else no_answer_count >= max_no_answer_retries
    )
    if not hit_limit:
        if last_outcome == CallOutcome.INVALID_KEY:
            last_reply = (
                f"No valid option received after {attempt_number} attempt(s). "
                "We are routing this booking to a human agent to assist you."
            )
        else:
            last_reply = (
                f"No answer received after {attempt_number} attempt(s). "
                "We left a polite follow-up note and routed this visit for human callback."
            )
    add_log(
        "calling_retries_exhausted",
        f"Calling menu ended with '{last_outcome.value}' after {attempt_number} attempt(s); escalating ({tag}).",
        requires_human=True,
        tag=tag,
    )
    return {
        "attempt_number": attempt_number,
        "call_outcome": last_outcome.value,
        "calling_reply": last_reply,
        "retry_exhausted": True,
        "transcript": transcript,
        "call_records": call_records,
        "decision_logs": decision_logs,
    }
