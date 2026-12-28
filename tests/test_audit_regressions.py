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


def test_audit2_issue1_interactive_clarification_persists_once():
    from shramii.cli import run_interactive_session

    pg, mg, _ = _make_graph()
    rag = FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.35)
    visit = pg.fetch_visit_by_id("VISIT-004")
    assert visit is not None

    prompts_seen: list[str] = []
    replies = iter(["Evening 4 PM to 6 PM"])
    out = run_interactive_session(
        visit=visit,
        dtmf_inputs=["3"],
        initial_free_text="AC leaking near City Park.",
        chosen_dtmf="3",
        prompt_fn=lambda q: (prompts_seen.append(q), next(replies))[1],
        schedule_store=pg,
        log_store=mg,
        retriever=rag,
        llm=None,
        run_id="clarify-once",
        max_dtmf_retries=2,
        max_no_answer_retries=2,
    )
    # Exactly ONE call_responses row persisted for keypad '3'
    assert len(pg.call_responses) == 1
    assert pg.call_responses[0]["attempt_number"] == 1
    assert pg.call_responses[0]["dtmf_key"] == "3"
    # Rescheduled cleanly to EVENING after clarification (only 1 final_schedule row for VISIT-004)
    assert out["decision"]["schedule_status"] == "rescheduled"
    assert out["decision"]["slot_code"] == "EVENING"
    v4_rows = [r for r in pg.final_schedule if r.get("visit_id") == "VISIT-004"]
    assert len(v4_rows) == 1
    # Individual clarification turn preserved in saved Mongo transcript
    saved = mg.find_session("SES-clarify-once-VISIT-004")
    assert saved is not None
    assert any("Evening 4 PM to 6 PM" == t["message"] for t in saved["transcript"])
    assert any("Which time slot" in t["message"] for t in saved["transcript"])


def test_audit2_issue2_faq_question_not_treated_as_appliance_problem():
    from shramii.agents.detail_agent import run_detail_agent

    out = run_detail_agent(
        {
            "run_id": "faq-only",
            "session_id": "SES-faq",
            "visit_id": "VISIT-009",
            "customer_id": "CUST-009",
            "call_outcome": "confirmed",
            "appliance_type": "AC",
            "original_slot_code": "EVENING",
            "address_landmark": None,
            "free_text_reply": "How much is an AC inspection?",
        }
    )
    d = out["extracted_details"]
    assert d["customer_question"] == "How much is an AC inspection?"
    assert d["appliance_problem"] is None
    assert "appliance_problem" in d["missing_fields"]


def test_audit2_issue3_waitlist_savepoint_conflict_preserves_cancellation():
    class _ConflictStore(InMemoryScheduleStore):
        def apply_workflow_outcome_atomic(self, **kwargs):
            # Simulate savepoint catching UniqueViolation on waitlist ONLY while preserving cancel
            super().record_call_response(kwargs["call_records"][0])
            super().insert_final_schedule_entry(
                {
                    "run_id": kwargs["run_id"],
                    "visit_date": kwargs["visit_date"],
                    "technician_id": None,
                    "slot_code": None,
                    "visit_id": kwargs["visit_id"],
                    "waitlist_id": None,
                    "customer_id": kwargs["customer_id"],
                    "schedule_status": "cancelled",
                    "source_type": "existing_visit",
                    "urgency": "normal",
                    "reason": kwargs["decision"]["reason"],
                    "human_queue_tag": None,
                }
            )
            return {
                "waitlist_promoted": False,
                "waitlist_error": "Waitlist promotion conflict rolled back savepoint (main booking update preserved)",
            }

    seed = build_mock_seed(TOMORROW)
    pg = _ConflictStore(
        technicians=seed["technicians"],
        visits=seed["visits"],
        waiting_list=seed["waiting_list"],
    )
    mg = InMemoryLogStore()
    rag = FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.35)
    graph = build_workflow(schedule_store=pg, log_store=mg, rag_retriever=rag, llm=None)

    out = _run(graph, pg, "VISIT-003", ["1"], "Actually, I will not be home")
    assert out["decision"]["schedule_status"] == "cancelled"
    assert out["waitlist_promotion"] is None
    event_types = {e["event_type"] for e in out["decision_logs"]}
    assert "waitlist_conflict_blocked" in event_types
    assert "waitlist_promoted" not in event_types
    # Issue 3: customer-facing transcript must NOT claim waitlist assignment succeeded!
    assert all(
        "has been assigned to the freed slot" not in str(t.get("message", ""))
        for t in out["transcript"]
    )
    saved = mg.find_session("SES-audit-VISIT-003")
    assert saved is not None
    assert all(
        "has been assigned to the freed slot" not in str(t.get("message", ""))
        for t in saved["transcript"]
    )


def test_audit3_issue1_multiturn_faq_then_details_confirms_cleanly():
    from shramii.cli import run_interactive_session

    pg, mg, _ = _make_graph()
    rag = FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.35)
    visit = pg.fetch_visit_by_id("VISIT-009")
    assert visit is not None

    replies = iter(["AC not cooling", "Evening 4 PM to 6 PM"])
    out = run_interactive_session(
        visit=visit,
        dtmf_inputs=["1"],
        initial_free_text="How much is an AC inspection?",
        chosen_dtmf="1",
        prompt_fn=lambda _q: next(replies),
        schedule_store=pg,
        log_store=mg,
        retriever=rag,
        llm=None,
        run_id="faq-multiturn",
        max_dtmf_retries=2,
        max_no_answer_retries=2,
    )
    assert out["decision"]["schedule_status"] == "confirmed"
    assert out["decision"]["slot_code"] == "EVENING"
    assert out["requires_human"] is False
    assert "How much is an AC inspection?" not in (out["extracted_details"]["appliance_problem"] or "")
    assert "AC not cooling" in (out["extracted_details"]["appliance_problem"] or "")
    assert len(pg.call_responses) == 1
    # FAQ answered exactly once, in chronological order before the clarification turns.
    faq_msgs = [t for t in out["transcript"] if "399" in str(t.get("message", ""))]
    assert len(faq_msgs) == 1
    msgs = [t["message"] for t in out["transcript"]]
    assert msgs.index("How much is an AC inspection?") < msgs.index(faq_msgs[0]["message"]) < msgs.index("AC not cooling") < msgs.index("Evening 4 PM to 6 PM")


def test_audit3_issue2_faq_timeout_in_interactive_persists_and_escalates():
    from shramii.cli import run_interactive_session

    class _TimeoutRAG:
        def answer_question(self, *_args, **_kwargs):
            raise TimeoutError("Simulated FAQ timeout")

    pg, mg, _ = _make_graph()
    visit = pg.fetch_visit_by_id("VISIT-009")
    assert visit is not None

    out = run_interactive_session(
        visit=visit,
        dtmf_inputs=["1"],
        initial_free_text="How much is an AC inspection?",
        chosen_dtmf="1",
        prompt_fn=lambda _q: "",
        schedule_store=pg,
        log_store=mg,
        retriever=_TimeoutRAG(),  # type: ignore[arg-type]
        llm=None,
        run_id="faq-timeout",
        max_dtmf_retries=2,
        max_no_answer_retries=2,
    )
    assert len(pg.call_responses) == 1
    assert out["requires_human"] is True
    assert mg.find_session("SES-faq-timeout-VISIT-009") is not None


def test_audit2_issue4_test_results_md_matches_json():
    import json

    rows = json.loads(Path("docs/test_case_results.json").read_text(encoding="utf-8"))
    md = Path("docs/test_case_results.md").read_text(encoding="utf-8")
    for row in rows:
        cid = row["case_id"]
        ext = row["extracted_details"]
        if ext is not None:
            conf_str = f"`{ext['confidence']:.2f}`"
            matching_lines = [ln for ln in md.splitlines() if ln.startswith(f"| **{cid}** |")]
            assert matching_lines, f"Missing row for {cid} in docs/test_case_results.md"
            assert conf_str in matching_lines[0], f"Confidence mismatch for {cid}: expected {conf_str} in {matching_lines[0]}"

