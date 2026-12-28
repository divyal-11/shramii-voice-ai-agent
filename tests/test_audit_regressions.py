"""Regression tests for critical & high-priority issues caught in deep audit."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from shramii.db.memory import InMemoryLogStore, InMemoryScheduleStore
from shramii.graph.workflow import build_workflow
from shramii.rag.faq_rag import FAQRetriever
from shramii.test_scenarios import build_mock_seed

TOMORROW = date(2026, 12, 29)


class _TimeoutLLM:
    def with_structured_output(self, _schema):
        return self

    def __call__(self, _input):
        raise TimeoutError("Simulated Groq timeout")

    def invoke(self, _input):
        raise TimeoutError("Simulated Groq timeout")


def _make_graph(llm=None):
    seed = build_mock_seed(TOMORROW)
    pg = InMemoryScheduleStore(
        technicians=seed["technicians"],
        visits=seed["visits"],
        waiting_list=seed["waiting_list"],
    )
    mg = InMemoryLogStore()
    rag = FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.35)
    graph = build_workflow(
        schedule_store=pg,
        log_store=mg,
        rag_retriever=rag,
        llm=llm,
    )
    return pg, mg, graph


def _run(graph, pg, visit_id: str, dtmf_inputs, free_text_reply):
    visit = pg.fetch_visit_by_id(visit_id)
    assert visit is not None
    return graph.invoke(
        {
            "run_id": "audit-reg",
            "session_id": f"SES-audit-{visit_id}",
            "test_case_id": "REG",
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
            "dtmf_inputs": dtmf_inputs,
            "free_text_reply": free_text_reply,
            "transcript": [],
            "call_records": [],
            "decision_logs": [],
            "rag_lookups": [],
        }
    )


def test_bug1_reschedule_without_new_slot_never_confirms():
    pg, _, graph = _make_graph()
    out = _run(graph, pg, "VISIT-004", ["3"], "AC is leaking, near City Park.")
    assert out["decision"]["action"] == "human_handoff"
    assert out["decision"]["schedule_status"] == "human_handoff"
    assert out["requires_human"] is True
    assert "Which time slot" in out["transcript"][-1]["message"]


def test_bug2_llm_timeout_persists_response_and_escalates():
    pg, mg, graph = _make_graph(llm=_TimeoutLLM())
    out = _run(graph, pg, "VISIT-009", ["1"], "Confirmed, evening slot near park.")
    assert out["decision"]["action"] == "human_handoff"
    assert out["decision"]["human_queue_tag"] == "llm_failure"
    assert out["requires_human"] is True
    assert len(pg.call_responses) == 1
    assert mg.find_session("SES-audit-VISIT-009") is not None


def test_bug3_combined_dnd_and_burning_smell_escalates_and_persists_dnd():
    pg, _, graph = _make_graph()
    out = _run(graph, pg, "VISIT-006", [], "Do not call me again. The AC has a burning smell.")
    assert out["decision"]["action"] == "human_handoff"
    assert out["decision"]["urgency"] == "urgent"
    assert out["decision"]["human_queue_tag"] == "safety_hazard"
    assert out["requires_human"] is True
    assert pg.customers["CUST-006"]["do_not_call"] is True


def test_bug3_combined_dnd_and_burning_smell_after_press_1():
    pg, _, graph = _make_graph()
    out = _run(graph, pg, "VISIT-006", ["1"], "Do not call me again. The AC has a burning smell.")
    assert out["decision"]["urgency"] == "urgent"
    assert out["decision"]["human_queue_tag"] == "safety_hazard"
    assert pg.customers["CUST-006"]["do_not_call"] is True


def test_bug4_intent_priority_reschedule_and_cancel_override():
    pg, _, graph = _make_graph()
    out_r = _run(graph, pg, "VISIT-001", ["1"], "I will not be home tomorrow, please reschedule")
    assert out_r["extracted_details"]["intent_override"] == "reschedule"
    assert out_r["decision"]["schedule_status"] != "cancelled"
    assert out_r["decision"]["action"] == "human_handoff"

    out_c = _run(graph, pg, "VISIT-002", ["3"], "Cancel this appointment")
    assert out_c["extracted_details"]["intent_override"] == "cancel"
    assert out_c["decision"]["schedule_status"] == "cancelled"

    out_k = _run(graph, pg, "VISIT-009", ["1"], "Please do not cancel the visit")
    assert out_k["extracted_details"]["intent_override"] == "none"
    assert out_k["decision"]["schedule_status"] == "confirmed"


def test_bug5_offline_rag_abstains_on_irrelevant_faq_matches():
    rag = FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.35)
    for q in [
        "How much will my repair cost?",
        "Can I pay the inspection fee with Bitcoin?",
        "Is inspection free for senior citizens?",
        "What is your technician's phone number?",
    ]:
        res = rag.answer_question(q, language="en")
        assert res.matched is False, f"Expected abstention for: {q} (got {res})"
        assert res.escalated is True

    # Ensure legitimate questions still answer cleanly
    fee = rag.answer_question("What is the AC inspection fee?", language="en")
    assert fee.matched is True and fee.escalated is False and "399" in fee.answer
