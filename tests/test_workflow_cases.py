"""End-to-end LangGraph tests for all 8 mandatory assignment test cases + double-booking."""

from __future__ import annotations

from datetime import date

import pytest

from shramii.db.memory import (
    InMemoryLogStore,
    InMemoryScheduleStore,
    SlotAlreadyBookedError,
)
from shramii.graph.workflow import build_workflow
from shramii.rag.faq_rag import FAQRetriever
from shramii.test_scenarios import (
    FALLBACK_MOCK_FAQ,
    HAPPY_PATH_INPUTS,
    TEST_CASE_INPUTS,
    build_mock_seed,
)

TOMORROW = date(2026, 12, 28)


def _setup_env():
    seed = build_mock_seed(TOMORROW)
    pg = InMemoryScheduleStore(
        technicians=seed["technicians"],
        visits=seed["visits"],
        waiting_list=seed["waiting_list"],
    )
    mg = InMemoryLogStore()
    rag = FAQRetriever.from_markdown(FALLBACK_MOCK_FAQ, min_similarity=0.35)
    graph = build_workflow(
        schedule_store=pg,
        log_store=mg,
        rag_retriever=rag,
        llm=None,
        max_dtmf_retries=2,
        max_no_answer_retries=2,
    )
    return pg, mg, graph


def _run_case(graph, pg, case_id: str, spec: dict, run_id: str = "pytest-run"):
    visit = pg.fetch_visit_by_id(spec["visit_id"])
    assert visit is not None
    state = {
        "run_id": run_id,
        "session_id": f"SES-{run_id}-{visit['visit_id']}",
        "test_case_id": case_id,
        "visit_id": visit["visit_id"],
        "customer_id": visit["customer_id"],
        "customer_name": visit["customer_name"],
        "preferred_language": visit["preferred_language"],
        "visit_date": str(visit["visit_date"]),
        "original_slot_code": visit["original_slot_code"],
        "assigned_technician_id": visit["assigned_technician_id"],
        "appliance_type": visit["appliance_type"],
        "reported_issue": visit["reported_issue"],
        "address_landmark": visit["address_landmark"],
        "do_not_call_existing": bool(visit.get("do_not_call", False)),
        "dtmf_inputs": list(spec["dtmf_inputs"]),
        "free_text_reply": spec["free_text_reply"],
        "transcript": [],
        "call_records": [],
        "decision_logs": [],
        "rag_lookups": [],
    }
    return graph.invoke(state)


def test_all_8_mandatory_test_cases():
    pg, mg, graph = _setup_env()

    # TC-01: Presses 7
    out1 = _run_case(graph, pg, "TC-01", TEST_CASE_INPUTS["TC-01"])
    assert out1["decision"]["action"] == "human_handoff"
    assert out1["decision"]["human_queue_tag"] == "max_retries"
    assert out1["requires_human"] is True
    assert len([r for r in pg.call_responses if r["visit_id"] == "VISIT-001"]) == 2

    # TC-02: Does not answer
    out2 = _run_case(graph, pg, "TC-02", TEST_CASE_INPUTS["TC-02"])
    assert out2["decision"]["action"] == "human_handoff"
    assert out2["decision"]["human_queue_tag"] == "no_answer"
    assert all(r["outcome"] == "no_answer" for r in pg.call_responses if r["visit_id"] == "VISIT-002")

    # TC-03: Presses 1, then "Actually, I will not be home" -> cancel + promote waitlist!
    out3 = _run_case(graph, pg, "TC-03", TEST_CASE_INPUTS["TC-03"])
    assert out3["call_outcome"] == "confirmed"
    assert out3["extracted_details"]["intent_override"] == "cancel"
    assert out3["decision"]["schedule_status"] == "cancelled"
    assert out3["waitlist_promotion"] is not None
    assert out3["waitlist_promotion"]["waitlist_id"] == "WL-001"
    assert out3["waitlist_promotion"]["slot_code"] == "MORNING_1"
    assert pg.waiting_list["WL-001"]["waitlist_status"] == "assigned"

    # TC-04: "Come sometime after lunch, maybe" -> ambiguous time, NEVER guess!
    out4 = _run_case(graph, pg, "TC-04", TEST_CASE_INPUTS["TC-04"])
    assert out4["extracted_details"]["slot_is_ambiguous"] is True
    assert out4["extracted_details"]["preferred_slot_code"] is None
    assert out4["decision"]["human_queue_tag"] == "ambiguous_time"
    assert out4["requires_human"] is True

    # TC-05: Asks for a slot that is already full (all 3 MORNING_1 slots occupied!)
    # Re-run on a fresh store so TC-01/TC-02 hadn't vacated MORNING_1!
    pg5, _, graph5 = _setup_env()
    out5 = _run_case(graph5, pg5, "TC-05", TEST_CASE_INPUTS["TC-05"])
    assert out5["decision"]["human_queue_tag"] == "slot_full"
    assert out5["requires_human"] is True
    assert "AFTERNOON" in out5["decision"]["alternative_slots"]
    assert "EVENING" in out5["decision"]["alternative_slots"]

    # TC-06: Reports a burning smell -> urgent safety escalation
    out6 = _run_case(graph, pg, "TC-06", TEST_CASE_INPUTS["TC-06"])
    assert out6["extracted_details"]["safety_hazard"] is True
    assert out6["decision"]["urgency"] == "urgent"
    assert out6["decision"]["human_queue_tag"] == "safety_hazard"
    assert out6["requires_human"] is True
    assert "SAFETY ALERT" in out6["transcript"][-1]["message"]

    # TC-07: Asks "How much will the repair cost?" -> RAG escalates unknown pricing
    out7 = _run_case(graph, pg, "TC-07", TEST_CASE_INPUTS["TC-07"])
    assert out7["rag_escalated"] is True
    assert out7["decision"]["human_queue_tag"] == "unknown_pricing"
    assert out7["requires_human"] is True

    # TC-08: Says "Do not call me again" -> persists DND flag & stops calling
    out8 = _run_case(graph, pg, "TC-08", TEST_CASE_INPUTS["TC-08"])
    assert out8["decision"]["schedule_status"] == "dnd_opted_out"
    assert pg.customers["CUST-008"]["do_not_call"] is True

    # Verify Mongo human-handoff query finds all escalated cases
    handoffs = mg.find_human_handoff_sessions(run_id="pytest-run")
    tags = {h["human_queue_tag"] for h in handoffs}
    assert {"max_retries", "no_answer", "ambiguous_time", "safety_hazard", "unknown_pricing"}.issubset(tags)


def test_english_and_hindi_happy_paths_confirm():
    pg, mg, graph = _setup_env()
    out_en = _run_case(graph, pg, "HP-EN", HAPPY_PATH_INPUTS["HP-EN"])
    out_hi = _run_case(graph, pg, "HP-HI", HAPPY_PATH_INPUTS["HP-HI"])
    assert out_en["decision"]["schedule_status"] == "confirmed"
    assert out_hi["decision"]["schedule_status"] == "confirmed"
    assert out_hi["extracted_details"]["language_detected"] == "hi"
    assert out_en["decision"]["technician_id"] == "TECH-01"
    assert out_hi["decision"]["technician_id"] == "TECH-03"
    assert mg.find_human_handoff_sessions(run_id="pytest-run") == []


def test_double_booking_prevented_by_store():
    pg, _, _ = _setup_env()
    pg.insert_final_schedule_entry(
        {
            "run_id": "r1",
            "visit_date": TOMORROW.isoformat(),
            "technician_id": "TECH-01",
            "slot_code": "MORNING_1",
            "visit_id": "VISIT-001",
            "waitlist_id": None,
            "customer_id": "CUST-001",
            "schedule_status": "confirmed",
            "source_type": "existing_visit",
            "urgency": "normal",
            "reason": "Initial booking.",
        }
    )
    with pytest.raises(SlotAlreadyBookedError):
        pg.insert_final_schedule_entry(
            {
                "run_id": "r1",
                "visit_date": TOMORROW.isoformat(),
                "technician_id": "TECH-01",
                "slot_code": "MORNING_1",
                "visit_id": "VISIT-002",
                "waitlist_id": None,
                "customer_id": "CUST-002",
                "schedule_status": "confirmed",
                "source_type": "existing_visit",
                "urgency": "normal",
                "reason": "Conflicting booking attempt.",
            }
        )
