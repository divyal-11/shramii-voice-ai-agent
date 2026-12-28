import pytest

from shramii.cli import run_interactive_session
from shramii.db.memory import SlotAlreadyBookedError
from tests.test_audit_regressions import _make_graph, _run


def interactive(keys, initial, *answers):
    from pathlib import Path
    from shramii.rag.faq_rag import FAQRetriever

    pg, mg, _ = _make_graph()
    replies = iter(answers)
    out = run_interactive_session(
        visit=pg.fetch_visit_by_id("VISIT-009"), dtmf_inputs=keys,
        chosen_dtmf=keys[-1] if keys[-1] in {"1", "3"} else None,
        initial_free_text=initial, prompt_fn=lambda _: next(replies, ""),
        schedule_store=pg, log_store=mg, llm=None, run_id="follow-up",
        retriever=FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.45),
        max_dtmf_retries=2, max_no_answer_retries=2,
    )
    saved = mg.find_session("SES-follow-up-VISIT-009")
    assert len(pg.call_responses) == len(keys)
    assert [t["message"] for t in saved["transcript"]] == [t["message"] for t in out["transcript"]]
    return pg, out


@pytest.mark.parametrize("extra,action,tag", [
    ("", "human_handoff", "unknown_pricing"),
    ("There is a burning smell.", "human_handoff", "safety_hazard"),
    ("Do not call me again.", "dnd_close", None),
    ("Please cancel the visit.", "cancel", "unknown_pricing"),
])
def test_follow_up_question_preserves_actions(extra, action, tag):
    reply = f"{extra} How much will the repair cost?".strip()
    pg, out = interactive(["1"], "AC not cooling", reply)
    assert out["decision"]["action"] == action
    assert out["human_queue_tag"] == tag
    assert out["requires_human"] == (tag is not None)
    assert pg.customers["CUST-009"]["do_not_call"] == (action == "dnd_close")
    assert sum(t["message"] == reply for t in out["transcript"]) == 1


@pytest.mark.parametrize("message,urgent", [
    ("No smoke but sparks.", True),
    ("No smoke but a burning smell.", True),
    ("No smoke or sparks.", False),
    ("No smoke and no burning smell.", False),
    ("No smoke lekin jalne ki smell hai", True),
])
def test_hazard_negation_scope(message, urgent):
    pg, _, graph = _make_graph()
    out = _run(graph, pg, "VISIT-009", ["1"], message)
    assert (out["human_queue_tag"] == "safety_hazard") == urgent


def test_keypad_opt_out_preserves_emergency():
    msg = "Do not call me again. There is a burning smell."
    pg, out = interactive([msg], None)
    assert pg.customers["CUST-009"]["do_not_call"]
    assert out["decision"]["urgency"] == "urgent"
    assert sum(t["message"] == msg for t in out["transcript"]) == 1


def test_last_clarification_keeps_opt_out_and_keypad_retries():
    q = "How much is an AC inspection?"
    pg, out = interactive(["7", "1"], "AC not cooling", q, q, "Do not call me again")
    customer = [t["message"] for t in out["transcript"] if t["role"] == "customer"]
    assert customer == ["7", "1", "AC not cooling", q, q, "Do not call me again"]
    assert pg.customers["CUST-009"]["do_not_call"]


def test_later_exact_time_resolves_uncertainty():
    _, out = interactive(["3"], "AC leaking, maybe after lunch", "4 PM to 6 PM")
    assert out["decision"]["slot_code"] == "EVENING"
    assert not out["requires_human"]


@pytest.mark.parametrize("message,slot", [
    ("Change from 9 AM to 4 PM", "EVENING"),
    ("9 AM is not possible, come at 4 PM", "EVENING"),
    ("घर पर नहीं रहूंगा, शाम 4 बजे आना", "EVENING"),
    ("कल दोपहर 2 से 4 बजे आना", "AFTERNOON"),
    ("2 PM to 4 PM", "AFTERNOON"),
    ("Do not call me tomorrow, come at 4 PM", "EVENING"),
])
def test_slot_corrections(message, slot):
    pg, _, graph = _make_graph()
    out = _run(graph, pg, "VISIT-009", ["1"], message)
    assert out["extracted_details"]["preferred_slot_code"] == slot
    assert out["decision"]["slot_code"] == slot
    assert not pg.customers["CUST-009"]["do_not_call"]


def test_latest_explicit_instruction_wins():
    pg, _, graph = _make_graph()
    out = _run(graph, pg, "VISIT-004", ["1"], "Please reschedule. Actually cancel the visit.")
    assert out["decision"]["action"] == "cancel"


def test_confirmation_keeps_committed_move():
    pg, _, graph = _make_graph()
    moved = _run(graph, pg, "VISIT-004", ["3"], "Fridge leaking. Evening 4 PM to 6 PM.")
    assert moved["decision"]["action"] == "reschedule"
    again = _run(graph, pg, "VISIT-004", ["1"], "Yes, confirmed.")
    assert again["decision"]["slot_code"] == "EVENING"
    assert again["decision"]["technician_id"] == moved["decision"]["technician_id"]
    assert again["waitlist_promotion"] is None


@pytest.mark.parametrize("atomic", [True, False])
def test_booking_conflict_corrects_transcript_and_history(monkeypatch, atomic):
    pg, mg, graph = _make_graph()
    original = pg.insert_final_schedule_entry

    def write(entry):
        if entry["schedule_status"] == "rescheduled":
            raise SlotAlreadyBookedError("simulated race")
        return original(entry)

    if atomic:
        def transaction(**kwargs):
            write({**kwargs["decision"], "visit_date": kwargs["visit_date"]})
        monkeypatch.setattr(pg, "apply_workflow_outcome_atomic", transaction, raising=False)
    else:
        monkeypatch.setattr(pg, "insert_final_schedule_entry", write)
    out = _run(graph, pg, "VISIT-004", ["3"], "Fridge leaking. Evening 4 PM to 6 PM.")
    assert out["requires_human"] and out["waitlist_promotion"] is None
    assert out["decision"]["schedule_status"] == "human_handoff"
    saved = mg.find_session("SES-audit-VISIT-004")
    assert "human coordinator" in saved["transcript"][-1]["message"]
    events = {e["event_type"] for e in out["decision_logs"]}
    assert "decision_human_handoff" in events
    assert not events.intersection({"decision_reschedule", "waitlist_promoted"})


def test_in_memory_waitlist_conflict_preserves_cancellation(monkeypatch):
    pg, mg, graph = _make_graph()
    original = pg.insert_final_schedule_entry

    def write(entry):
        if entry["waitlist_id"]:
            raise SlotAlreadyBookedError("simulated collision")
        return original(entry)

    monkeypatch.setattr(pg, "insert_final_schedule_entry", write)
    out = _run(graph, pg, "VISIT-003", ["2"], None)
    assert out["decision"]["action"] == "cancel"
    assert out["waitlist_promotion"] is None
    assert "Waitlist customer" not in mg.find_session("SES-audit-VISIT-003")["transcript"][-1]["message"]
    assert not any(log["event_type"] == "waitlist_promoted" for log in out["decision_logs"])
