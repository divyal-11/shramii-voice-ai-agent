"""LangGraph workflow orchestrating Calling, Detail, RAG, Decision, and Human Handoff."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from shramii.agents.calling_agent import run_calling_agent
from shramii.agents.decision_agent import run_decision_agent
from shramii.agents.detail_agent import has_safety_hazard, run_detail_agent
from shramii.db.memory import SlotAlreadyBookedError
from shramii.rag.faq_rag import FAQRetriever, is_price_question
from shramii.schemas import (
    CallGraphState,
    CallOutcome,
    CallSessionDocument,
    ExtractedVisitDetails,
    HumanQueueTag,
    LanguageCode,
    UrgencyLevel,
    WaitlistStatus,
)

# Map schedule_status to visits.visit_status (enum alignment per docs/CONTRACT.md §5).
_SCHEDULE_TO_VISIT_STATUS: dict[str, str] = {
    "confirmed": "confirmed",
    "rescheduled": "rescheduled",
    "cancelled": "cancelled",
    "human_handoff": "human_handoff",
    "no_answer": "no_answer",
    "dnd_opted_out": "dnd_opted_out",
}


def build_workflow(
    *,
    schedule_store: Any | None = None,
    log_store: Any | None = None,
    rag_retriever: FAQRetriever | None = None,
    llm: Any | None = None,
    max_dtmf_retries: int = 2,
    max_no_answer_retries: int = 2,
    strict_llm: bool = False,
) -> Any:
    """Compile the Shramii 3-agent LangGraph StateGraph with conditional routing & human handoff."""

    def calling_node(state: CallGraphState) -> dict[str, Any]:
        return run_calling_agent(
            dict(state),
            max_dtmf_retries=max_dtmf_retries,
            max_no_answer_retries=max_no_answer_retries,
        )

    def detail_node(state: CallGraphState) -> dict[str, Any]:
        return run_detail_agent(dict(state), llm=llm, strict_llm=strict_llm)

    def rag_node(state: CallGraphState) -> dict[str, Any]:
        extracted = state.get("extracted_details") or {}
        question = (extracted.get("customer_question") or "").strip()
        language = extracted.get("language_detected", "en")
        lookups = list(state.get("rag_lookups") or [])
        decision_logs = list(state.get("decision_logs") or [])
        transcript = list(state.get("transcript") or [])
        session_id = state.get("session_id", f"SES-{state['visit_id']}")

        if not question:
            return {"rag_lookups": lookups, "rag_answer": None, "rag_escalated": False}

        if rag_retriever is None:
            result_dict = {
                "query": question,
                "matched": False,
                "score": 0.0,
                "sources": [],
                "answer": (
                    "I cannot confirm that answer because the FAQ knowledge base is not loaded. "
                    "I am passing your question to a human specialist."
                ),
                "escalated": True,
            }
        else:
            try:
                result = rag_retriever.answer_question(
                    question, language=language, llm=llm
                )
                result_dict = result.model_dump(mode="json")
            except Exception as exc:
                if strict_llm:
                    raise
                result_dict = {
                    "query": question,
                    "matched": False,
                    "score": 0.0,
                    "sources": [],
                    "answer": (
                        "I couldn't check our FAQ right now due to a temporary system issue. "
                        "I am passing your question to a human specialist."
                    ),
                    "escalated": True,
                }
                decision_logs.append(
                    {
                        "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                        "session_id": session_id,
                        "run_id": state.get("run_id", "run-local"),
                        "visit_id": state["visit_id"],
                        "waitlist_id": None,
                        "customer_id": state["customer_id"],
                        "agent_name": "rag_agent",
                        "event_type": "rag_llm_error",
                        "requires_human": True,
                        "human_queue_tag": HumanQueueTag.RAG_UNAVAILABLE.value,
                        "urgency": "normal",
                        "reason": f"RAG grounding failed ({type(exc).__name__}: {exc}); escalated safely.",
                        "payload": {"query": question},
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }
                )

        lookups.append(result_dict)
        if not result_dict["escalated"]:
            transcript.append(
                {
                    "turn": len(transcript) + 1,
                    "role": "agent",
                    "message": result_dict["answer"],
                    "dtmf_key": None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            )
        decision_logs.append(
            {
                "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                "session_id": session_id,
                "run_id": state.get("run_id", "run-local"),
                "visit_id": state["visit_id"],
                "waitlist_id": None,
                "customer_id": state["customer_id"],
                "agent_name": "rag_agent",
                "event_type": "faq_escalated" if result_dict["escalated"] else "faq_answered",
                "requires_human": bool(result_dict["escalated"]),
                "human_queue_tag": (
                    HumanQueueTag.UNKNOWN_PRICING.value
                    if result_dict["escalated"] and is_price_question(question)
                    else (HumanQueueTag.RAG_UNAVAILABLE.value if result_dict["escalated"] else None)
                ),
                "urgency": "normal",
                "reason": (
                    f"FAQ lookup could not answer '{question}'; escalated to human."
                    if result_dict["escalated"]
                    else f"Answered customer question from FAQ sections: {result_dict['sources']}."
                ),
                "payload": result_dict,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return {
            "rag_lookups": lookups,
            "rag_answer": result_dict["answer"],
            "rag_escalated": bool(result_dict["escalated"]),
            "transcript": transcript,
            "decision_logs": decision_logs,
        }

    def decision_node(state: CallGraphState) -> dict[str, Any]:
        visit_date = date.fromisoformat(state["visit_date"])
        if schedule_store is not None:
            technicians = schedule_store.fetch_technicians(active_only=True)
            active_assignments = schedule_store.fetch_active_assignments(
                visit_date, exclude_visit_id=state["visit_id"]
            )
            waiting_list = schedule_store.fetch_waiting_list(
                visit_date, status=WaitlistStatus.WAITING.value
            )
        else:
            technicians = []
            active_assignments = []
            waiting_list = []

        return run_decision_agent(
            dict(state),
            technicians=technicians,
            active_assignments=active_assignments,
            waiting_list=waiting_list,
        )

    def human_handoff_node(state: CallGraphState) -> dict[str, Any]:
        decision_logs = list(state.get("decision_logs") or [])
        session_id = state.get("session_id", f"SES-{state['visit_id']}")
        decision = state.get("decision") or {}
        decision_logs.append(
            {
                "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                "session_id": session_id,
                "run_id": state.get("run_id", "run-local"),
                "visit_id": state["visit_id"],
                "waitlist_id": None,
                "customer_id": state["customer_id"],
                "agent_name": "human_handoff",
                "event_type": "queued_for_human_review",
                "requires_human": True,
                "human_queue_tag": decision.get("human_queue_tag"),
                "urgency": decision.get("urgency", "normal"),
                "reason": decision.get("reason", "Escalated to human coordinator."),
                "payload": {
                    "alternative_slots": decision.get("alternative_slots", []),
                    "customer_name": state.get("customer_name"),
                },
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return {
            "requires_human": True,
            "status": "escalated",
            "decision_logs": decision_logs,
        }

    def persist_node(state: CallGraphState) -> dict[str, Any]:
        decision = state.get("decision")
        waitlist_promotion = state.get("waitlist_promotion")
        extracted = state.get("extracted_details")
        call_records = state.get("call_records") or []
        visit_date_str = state["visit_date"]
        run_id = state.get("run_id", "run-local")
        session_id = state.get("session_id", f"SES-{state['visit_id']}")
        decision_logs = list(state.get("decision_logs") or [])
        transcript = [dict(t) for t in (state.get("transcript") or [])]
        updated_decision = dict(decision) if decision else None
        status = state.get("status", "completed")
        requires_human = bool(state.get("requires_human", False))
        human_queue_tag = state.get("human_queue_tag")

        if schedule_store is not None:
            is_dnd_flag = (
                state.get("call_outcome") == CallOutcome.DND_OPTED_OUT.value
                or bool((extracted or {}).get("do_not_call"))
                or bool(updated_decision and updated_decision["schedule_status"] == "dnd_opted_out")
            )
            dnd_reason = (
                "Customer requested Do-Not-Call (also escalated urgent safety hazard)."
                if is_dnd_flag and updated_decision and updated_decision["schedule_status"] == "human_handoff"
                else (updated_decision["reason"] if updated_decision else "Customer opted out (DND).")
            )

            # Atomic transaction when supported (Issue 10: all Postgres writes commit or rollback together).
            if hasattr(schedule_store, "apply_workflow_outcome_atomic"):
                try:
                    tx_result = schedule_store.apply_workflow_outcome_atomic(
                        run_id=run_id,
                        visit_date=visit_date_str,
                        visit_id=state["visit_id"],
                        customer_id=state["customer_id"],
                        call_records=call_records,
                        dnd_flag=is_dnd_flag,
                        dnd_reason=dnd_reason,
                        decision=updated_decision,
                        extracted=extracted,
                        waitlist_promotion=waitlist_promotion,
                        schedule_to_visit_status=_SCHEDULE_TO_VISIT_STATUS,
                    )
                    if tx_result and tx_result.get("waitlist_error"):
                        failed_promo = waitlist_promotion
                        waitlist_promotion = None
                        decision_logs.append(
                            {
                                "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                                "session_id": session_id,
                                "run_id": run_id,
                                "visit_id": None,
                                "waitlist_id": (failed_promo or {}).get("waitlist_id"),
                                "customer_id": (failed_promo or {}).get("customer_id", state["customer_id"]),
                                "agent_name": "supervisor",
                                "event_type": "waitlist_conflict_blocked",
                                "requires_human": True,
                                "human_queue_tag": HumanQueueTag.SLOT_FULL.value,
                                "urgency": "normal",
                                "reason": tx_result["waitlist_error"],
                                "payload": failed_promo or {},
                                "created_at": datetime.now(timezone.utc).isoformat(),
                            }
                        )
                        # Mark prior optimistic waitlist_promoted log so audit trail stays accurate.
                        for entry in decision_logs:
                            if entry.get("event_type") == "waitlist_promoted":
                                entry["event_type"] = "waitlist_promotion_aborted"
                                entry["requires_human"] = True
                                entry["human_queue_tag"] = HumanQueueTag.SLOT_FULL.value
                                entry["reason"] = tx_result["waitlist_error"]
                        # Issue 3: never leave a transcript line claiming waitlist assignment succeeded.
                        import re as _re

                        for turn in transcript:
                            if turn.get("role") == "agent" and "has been assigned to the freed slot" in str(turn.get("message", "")):
                                turn["message"] = _re.sub(
                                    r"\s*Waitlist customer\s+\S+\s+has been assigned to the freed slot\.?",
                                    "",
                                    str(turn["message"]),
                                ).strip()
                except SlotAlreadyBookedError as exc:
                    waitlist_promotion = None
                    if updated_decision is not None:
                        updated_decision["action"] = "human_handoff"
                        updated_decision["schedule_status"] = "human_handoff"
                        updated_decision["technician_id"] = None
                        updated_decision["slot_code"] = None
                        updated_decision["requires_human"] = True
                        updated_decision["human_queue_tag"] = HumanQueueTag.SLOT_FULL.value
                        updated_decision["reason"] = str(exc)
                    requires_human = True
                    human_queue_tag = HumanQueueTag.SLOT_FULL.value
                    status = "escalated"
                    schedule_store.apply_workflow_outcome_atomic(
                        run_id=run_id,
                        visit_date=visit_date_str,
                        visit_id=state["visit_id"],
                        customer_id=state["customer_id"],
                        call_records=call_records,
                        dnd_flag=is_dnd_flag,
                        dnd_reason=dnd_reason,
                        decision=updated_decision,
                        extracted=extracted,
                        waitlist_promotion=None,
                        schedule_to_visit_status=_SCHEDULE_TO_VISIT_STATUS,
                    )
            else:
                # 1. Persist every single call attempt (including wrong key & no answer)
                for rec in call_records:
                    schedule_store.record_call_response(rec)

                # 2. Persist DND opt-out flag on customer record (TC-08 + combined DND/safety!)
                if is_dnd_flag:
                    schedule_store.mark_customer_dnd(state["customer_id"], dnd_reason)

                # 3. Persist authoritative final_schedule row (catching race-condition double booking)
                if updated_decision:
                    try:
                        schedule_store.insert_final_schedule_entry(
                            {
                                "run_id": run_id,
                                "visit_date": visit_date_str,
                                "technician_id": updated_decision.get("technician_id"),
                                "slot_code": updated_decision.get("slot_code"),
                                "visit_id": updated_decision.get("visit_id"),
                                "waitlist_id": None,
                                "customer_id": updated_decision["customer_id"],
                                "schedule_status": updated_decision["schedule_status"],
                                "source_type": "existing_visit",
                                "urgency": updated_decision.get("urgency", "normal"),
                                "reason": updated_decision["reason"],
                                "human_queue_tag": updated_decision.get("human_queue_tag"),
                            }
                        )
                    except SlotAlreadyBookedError as exc:
                        waitlist_promotion = None
                        updated_decision["action"] = "human_handoff"
                        updated_decision["schedule_status"] = "human_handoff"
                        updated_decision["technician_id"] = None
                        updated_decision["slot_code"] = None
                        updated_decision["requires_human"] = True
                        updated_decision["human_queue_tag"] = HumanQueueTag.SLOT_FULL.value
                        updated_decision["reason"] = str(exc)
                        requires_human = True
                        human_queue_tag = HumanQueueTag.SLOT_FULL.value
                        status = "escalated"
                        schedule_store.insert_final_schedule_entry(
                            {
                                "run_id": run_id,
                                "visit_date": visit_date_str,
                                "technician_id": None,
                                "slot_code": None,
                                "visit_id": state["visit_id"],
                                "waitlist_id": None,
                                "customer_id": state["customer_id"],
                                "schedule_status": "human_handoff",
                                "source_type": "existing_visit",
                                "urgency": updated_decision.get("urgency", "normal"),
                                "reason": str(exc),
                                "human_queue_tag": HumanQueueTag.SLOT_FULL.value,
                            }
                        )

                    visit_status = _SCHEDULE_TO_VISIT_STATUS.get(
                        updated_decision["schedule_status"], "human_handoff"
                    )
                    schedule_store.update_visit_status(
                        state["visit_id"],
                        visit_status,
                        priority=updated_decision.get("urgency"),
                        reported_issue=(extracted or {}).get("appliance_problem"),
                        address_landmark=(extracted or {}).get("address_landmark"),
                    )

                # 4. Persist waitlist promotion if a freed slot was backfilled
                if waitlist_promotion:
                    try:
                        schedule_store.insert_final_schedule_entry(
                            {
                                "run_id": run_id,
                                "visit_date": visit_date_str,
                                "technician_id": waitlist_promotion.get("technician_id"),
                                "slot_code": waitlist_promotion.get("slot_code"),
                                "visit_id": None,
                                "waitlist_id": waitlist_promotion.get("waitlist_id"),
                                "customer_id": waitlist_promotion["customer_id"],
                                "schedule_status": "waitlist_assigned",
                                "source_type": "waitlist",
                                "urgency": waitlist_promotion.get("urgency", "normal"),
                                "reason": waitlist_promotion["reason"],
                                "human_queue_tag": None,
                            }
                        )
                        schedule_store.update_waitlist_status(
                            waitlist_promotion["waitlist_id"], WaitlistStatus.ASSIGNED.value
                        )
                    except SlotAlreadyBookedError as exc:
                        decision_logs.append(
                            {
                                "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
                                "session_id": session_id,
                                "run_id": run_id,
                                "visit_id": None,
                                "waitlist_id": waitlist_promotion.get("waitlist_id"),
                                "customer_id": waitlist_promotion["customer_id"],
                                "agent_name": "supervisor",
                                "event_type": "waitlist_conflict_blocked",
                                "requires_human": True,
                                "human_queue_tag": HumanQueueTag.SLOT_FULL.value,
                                "urgency": "normal",
                                "reason": str(exc),
                                "payload": waitlist_promotion,
                                "created_at": datetime.now(timezone.utc).isoformat(),
                            }
                        )

        if log_store is not None:
            lang = LanguageCode(
                (extracted or {}).get("language_detected")
                or state.get("preferred_language", "en")
            )
            urgency = UrgencyLevel(
                (updated_decision or {}).get("urgency")
                or state.get("urgency", "normal")
            )
            session_doc = CallSessionDocument(
                session_id=session_id,
                run_id=run_id,
                visit_id=state["visit_id"],
                customer_id=state["customer_id"],
                test_case_id=state.get("test_case_id"),
                channel="text_sim",
                language_detected=lang,
                transcript=transcript,  # type: ignore[arg-type]
                extracted_details=(
                    ExtractedVisitDetails.model_validate(extracted)
                    if extracted
                    else None
                ),
                rag_lookups=state.get("rag_lookups") or [],  # type: ignore[arg-type]
                decision=updated_decision,  # type: ignore[arg-type]
                requires_human=requires_human,
                human_queue_tag=(
                    HumanQueueTag(human_queue_tag) if human_queue_tag else None
                ),
                urgency=urgency,
                langsmith_run_id=state.get("langsmith_run_id"),
                status="escalated" if requires_human else ("failed" if status == "failed" else "completed"),
            )
            log_store.save_call_session(session_doc)
            for log_entry in decision_logs:
                log_store.append_decision_log(log_entry)

        return {
            "decision": updated_decision,
            "waitlist_promotion": waitlist_promotion,
            "requires_human": requires_human,
            "human_queue_tag": human_queue_tag,
            "status": status,
            "transcript": transcript,
            "decision_logs": decision_logs,
        }

    def route_after_calling(
        state: CallGraphState,
    ) -> Literal["detail_agent", "decision_agent"]:
        outcome = state.get("call_outcome")
        if outcome in {
            CallOutcome.CONFIRMED.value,
            CallOutcome.RESCHEDULE_REQUESTED.value,
        }:
            return "detail_agent"
        # Bug 3: if DND came with a safety hazard in free text, still run detail_agent!
        if outcome == CallOutcome.DND_OPTED_OUT.value and has_safety_hazard(
            state.get("free_text_reply")
        ):
            return "detail_agent"
        return "decision_agent"

    def route_after_detail(
        state: CallGraphState,
    ) -> Literal["rag_agent", "decision_agent"]:
        extracted = state.get("extracted_details") or {}
        if extracted.get("safety_hazard") or extracted.get("do_not_call"):
            # Never delay urgent safety hazards or DND opt-outs behind FAQ lookup.
            return "decision_agent"
        if (extracted.get("customer_question") or "").strip():
            return "rag_agent"
        return "decision_agent"

    def route_after_decision(
        state: CallGraphState,
    ) -> Literal["human_handoff", "persist_outcome"]:
        if state.get("requires_human"):
            return "human_handoff"
        return "persist_outcome"

    graph = StateGraph(CallGraphState)
    graph.add_node("calling_agent", calling_node)
    graph.add_node("detail_agent", detail_node)
    graph.add_node("rag_agent", rag_node)
    graph.add_node("decision_agent", decision_node)
    graph.add_node("human_handoff", human_handoff_node)
    graph.add_node("persist_outcome", persist_node)

    graph.add_edge(START, "calling_agent")
    graph.add_conditional_edges(
        "calling_agent",
        route_after_calling,
        {"detail_agent": "detail_agent", "decision_agent": "decision_agent"},
    )
    graph.add_conditional_edges(
        "detail_agent",
        route_after_detail,
        {"rag_agent": "rag_agent", "decision_agent": "decision_agent"},
    )
    graph.add_edge("rag_agent", "decision_agent")
    graph.add_conditional_edges(
        "decision_agent",
        route_after_decision,
        {"human_handoff": "human_handoff", "persist_outcome": "persist_outcome"},
    )
    graph.add_edge("human_handoff", "persist_outcome")
    graph.add_edge("persist_outcome", END)

    return graph.compile()
