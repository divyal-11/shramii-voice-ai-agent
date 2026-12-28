# Test Case Results Summary

Generated directly from [test_case_results.json](test_case_results.json) (verified live against **PostgreSQL 16** on port `5434` / `Asia/Kolkata`, **MongoDB 8.3**, **Groq** `openai/gpt-oss-120b`, and `data/faq_and_prices.md`).

| Case | Scenario | Call Outcome | Schedule Status | Tech / Slot | Human? | Queue Tag | Confidence | One-Line Reason |
|---|---|---|---|---|---|---|---|---|
| **TC-01** | Presses 7 (invalid key) | `invalid_key` | `human_handoff` | `- / -` | YES | `max_retries` | — | Invalid DTMF key persisted across 2 attempt(s); escalated to human agent to confirm booking. |
| **TC-02** | Does not answer | `no_answer` | `human_handoff` | `- / -` | YES | `no_answer` | — | No answer after retry attempts; sent follow-up SMS note and queued human callback to avoid wasted dispatch. |
| **TC-03** | Presses 1, then 'Actually, I will not be home' | `confirmed` | `cancelled` | `- / -` | no | `-` | `0.95` | Overrode DTMF confirm to CANCEL after customer stated unavailability; freed MORNING_1 for waitlist. |
| **TC-03+WL** | *(Waitlist backfill)* | — | `waitlist_assigned` | `TECH-03 / MORNING_1` | no | `-` | — | Promoted priority-1 waitlist customer WL-001 (RO Purifier) to fill freed slot MORNING_1 with TECH-03. |
| **TC-04** | Says 'Come sometime after lunch, maybe' | `reschedule_requested` | `human_handoff` | `- / -` | YES | `ambiguous_time` | `0.85` | Preferred time 'sometime after lunch, maybe' is ambiguous/uncertain; routed to human agent to confirm exact slot. |
| **TC-05** | Asks for a slot that is already full (MORNING_1) | `reschedule_requested` | `human_handoff` | `- / -` | YES | `slot_full` | `0.96` | Requested slot MORNING_1 is full across all technicians; offered alternatives (MORNING_2 (11:00 AM - 1:00 PM), AFTERNOON (2:00 PM - 4:00 PM), EVENING (4:00 PM - 6:00 PM)) and routed to human without double-booking. |
| **TC-06** | Reports a burning smell from the appliance | `confirmed` | `human_handoff` | `- / -` | YES | `safety_hazard` | `0.96` | Escalated immediately to human support due to urgent safety hazard (burning smell); routine visit halted. |
| **TC-07** | Asks 'How much will the repair cost?' (unknown) | `confirmed` | `human_handoff` | `- / -` | YES | `unknown_pricing` | `0.95` | Exact repair cost is not available in FAQ/price list; escalated customer question to human specialist. |
| **TC-08** | Says 'Do not call me again' | `dnd_opted_out` | `dnd_opted_out` | `- / -` | no | `-` | — | Customer opted out (DND); suppressed all future outreach and closed booking slot without calling again. |
| **HP-EN** | English confirm with full details | `confirmed` | `confirmed` | `TECH-01 / EVENING` | no | `-` | `0.97` | Confirmed AC visit in EVENING (4:00 PM - 6:00 PM) with TECH-01. |
| **HP-HI** | Hindi confirm with full details | `confirmed` | `confirmed` | `TECH-03 / EVENING` | no | `-` | `0.96` | Confirmed Refrigerator visit in EVENING (4:00 PM - 6:00 PM) with TECH-03. |

> Note on **TC-03**: Auto-cancelling on "Actually, I will not be home" is an intentional policy choice to avoid wasted truck rolls; explicit "please reschedule" statements route to reschedule/slot clarification instead.

## Additional Regression Coverage (`tests/test_audit_regressions.py`, `tests/test_followups.py`)
- All 63 automated tests cover multi-turn FAQ separation, interactive clarification & retry flows, clause-scoped hazard negation, combined DND + safety hazards, intent/slot corrections, confirmation of committed moves, atomic Postgres & in-memory booking/waitlist conflicts, offline RAG abstention, LLM/FAQ timeout recovery, JSONL schema validation, and JSON/Markdown result sync.
