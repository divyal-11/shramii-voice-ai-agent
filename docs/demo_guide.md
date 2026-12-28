# Demo Video Script (3 min) & 20-Minute Review Cheat Sheet

## 3-Minute Demo Video Script

| Time | What to Show | What to Say |
|---|---|---|
| **0:00 – 0:25** | Open [docs/flow_diagram.md](flow_diagram.md) | Problem: 10 visits tomorrow, 3 techs, 4 waitlisted. Show the 3-agent LangGraph flow (`Calling → Detail → RAG → Decision → Human Handoff / DB`). |
| **0:25 – 1:15** | Run `.\.venv\Scripts\shramii.exe run-cases --live --reset-db --use-llm --include-happy` | Walk through TC-01 (`7`), TC-02 (no answer), TC-03 (contradiction → cancels & promotes `WL-001`; note this is an intentional business rule — production could also clarify first), TC-04 (`after lunch, maybe` → ambiguous), TC-05 (`MORNING_1` full → alternatives), TC-06 (burning smell → urgent safety alert), TC-07 (unknown repair cost → RAG abstains), TC-08 (DND persisted), plus Hindi confirm (`HP-HI`). |
| **1:15 – 1:55** | Run Postgres `queries.sql` query 1 + uncomment duplicate-insert error; run Mongo `queries.js` (filter by latest `run_id` if multiple runs exist) | Show tomorrow's schedule ordered by technician + Postgres rejecting double-booking (`UniqueViolation`). Note `--reset-db` resets Postgres only; MongoDB preserves full audit history across runs. Show one MongoDB `call_sessions` document + `{ requires_human: true }` query. |
| **1:55 – 2:25** | Open LangSmith UI (`shramii-voice-agent`) | Show **1 successful trace** (Hindi happy path through Groq) and **1 failed trace** (controlled error captured cleanly with traceback). |
| **2:25 – 2:45** | Open [docs/integration_design.pdf](integration_design.pdf) & [data/finetuning_samples.jsonl](../data/finetuning_samples.jsonl) | Highlight APIs, signed webhooks, atomic DB transactions, DLQ/retry failure handling, and the 10 Hindi/English/Hinglish fine-tuning samples. |
| **2:45 – 3:00** | Close on `pytest -v` output (**`63 passed`**) | Summarize reliability: LLM for language understanding, deterministic guardrails + atomic Postgres unique constraints (with waitlist savepoint) for safety & correctness. |

---

## 20-Minute Technical Review Cheat Sheet

1. **Why not use an LLM for everything?**
   - Calling menu (`1/2/3`) and scheduling rules (slot capacity, priority waitlist, DND, safety escalation) must be **100% predictable and auditable**. We use Groq (`openai/gpt-oss-120b`) only where language flexibility matters: extracting Hindi/English/Hinglish text into strict Pydantic JSON and grounding FAQ answers.
2. **How do you stop hallucinations (safety, vague time, pricing)?**
   - **Three layers:** (a) Pydantic schema validators (`slot_is_ambiguous=true` forbids setting `preferred_slot_code`), (b) deterministic regex/policy guardrails layered *after* the LLM in `detail_agent.py`, and (c) RAG abstention guardrail in `faq_rag.py` for exact repair quotes (since FAQ only has inspection fees).
3. **Why PostgreSQL AND MongoDB?**
   - Relational scheduling state needs **atomic transactions** (`apply_workflow_outcome_atomic` with savepoint for waitlist backfill), FKs, and a **partial unique index** on `(technician_id, visit_date, slot_code)` so double-booking is physically impossible. Transcripts & nested agent decision logs vary per conversation and query naturally as MongoDB documents (`{ requires_human: true }`).
4. **How do you handle LLM failures or simultaneous DND + emergency?**
   - In normal runs (`strict_llm=False`), `detail_agent` performs a bounded retry, then **fails safe** to `human_handoff (llm_failure)` while preserving the transcript and `call_responses` row (and still running deterministic safety/DND checks). If a customer says *"Do not call me again. Burning smell!"*, **both** happen: DND is persisted to suppress automated calls AND the case escalates urgently as `safety_hazard`.
5. **What about TC-03 (pressing 1 then saying "Actually, I will not be home")?**
   - Our rule overrides confirmation → `cancelled` to avoid sending a technician to an empty home, and promotes the highest-priority eligible waitlist customer (`WL-001`). In a stricter business policy, ambiguous unavailability phrasing can instead trigger a confirmation question or human check; explicit `"please reschedule"` is already routed to reschedule/slot clarification.
4. **Why LangGraph instead of a plain Python function?**
   - Typed shared state (`CallGraphState`), explicit conditional routing (safety hazards skip RAG, retries skip detail extraction, escalations route through `human_handoff`), native LangSmith node-level tracing, and Mermaid graph export.
5. **Why `openai/gpt-oss-120b` instead of Llama 3.3?**
   - Live API check showed `llama-3.3-70b-versatile` was unavailable on this Groq account; `openai/gpt-oss-120b` handled Hindi Devanagari extraction including landmarks accurately.
6. **What is `is_current` on `final_schedule`?**
   - Lets us keep historical schedule runs for auditing while still enforcing the global unique active slot constraint (`WHERE is_current = TRUE AND schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')`).
7. **How would real telephony plug in?**
   - Replace `dtmf_inputs`/`free_text_reply` with Twilio/Exotel signed webhooks (`call.dtmf`, `call.recording_transcript`, `call.no_answer`) and push final outcomes via idempotent REST callbacks — zero changes to the agent brain!
