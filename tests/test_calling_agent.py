"""Unit tests for Task 1: Calling Agent."""

from __future__ import annotations

from shramii.agents.calling_agent import CALLING_PROMPT, run_calling_agent


def _base_state(**overrides):
    state = {
        "run_id": "test-run",
        "session_id": "SES-TEST",
        "visit_id": "VISIT-001",
        "customer_id": "CUST-001",
        "do_not_call_existing": False,
        "dtmf_inputs": [],
        "free_text_reply": None,
    }
    state.update(overrides)
    return state


def test_calling_agent_valid_choices():
    for key, expected in [("1", "confirmed"), ("2", "cancelled"), ("3", "reschedule_requested")]:
        out = run_calling_agent(_base_state(dtmf_inputs=[key]))
        assert out["call_outcome"] == expected
        assert out["retry_exhausted"] is False
        assert len(out["call_records"]) == 1
        assert out["call_records"][0]["dtmf_key"] == key
        assert CALLING_PROMPT in out["call_records"][0]["prompt_sent"]


def test_calling_agent_invalid_key_saves_every_attempt_and_recovers():
    out = run_calling_agent(_base_state(dtmf_inputs=["7", "1"]), max_dtmf_retries=2)
    assert out["call_outcome"] == "confirmed"
    assert out["retry_exhausted"] is False
    assert [r["dtmf_key"] for r in out["call_records"]] == ["7", "1"]
    assert [r["outcome"] for r in out["call_records"]] == ["invalid_key", "confirmed"]


def test_calling_agent_invalid_key_exhausts_retries():
    out = run_calling_agent(_base_state(dtmf_inputs=["7", "7"]), max_dtmf_retries=2)
    assert out["call_outcome"] == "invalid_key"
    assert out["retry_exhausted"] is True
    assert len(out["call_records"]) == 2
    assert all(r["dtmf_key"] == "7" for r in out["call_records"])


def test_calling_agent_no_answer_exhausts_retries():
    out = run_calling_agent(_base_state(dtmf_inputs=[None, None]), max_no_answer_retries=2)
    assert out["call_outcome"] == "no_answer"
    assert out["retry_exhausted"] is True
    assert len(out["call_records"]) == 2
    assert all(r["outcome"] == "no_answer" and r["dtmf_key"] is None for r in out["call_records"])


def test_calling_agent_skips_existing_dnd():
    out = run_calling_agent(_base_state(do_not_call_existing=True, dtmf_inputs=["1"]))
    assert out["call_outcome"] == "dnd_opted_out"
    assert out["call_records"][0]["outcome"] == "dnd_opted_out"


def test_calling_agent_single_invalid_key_message_matches_attempts():
    out = run_calling_agent(_base_state(dtmf_inputs=["7"]), max_dtmf_retries=2)
    assert out["attempt_number"] == 1
    assert out["retry_exhausted"] is True
    assert "1 attempt" in out["calling_reply"]
    assert "Please press 1" not in out["calling_reply"]

