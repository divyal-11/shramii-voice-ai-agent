# Shramii Voice AI Agent — Integration Design (1-Page, No Code)

> Shows how the 3-agent confirmation workflow plugs into an existing home-appliance booking platform.

```mermaid
flowchart LR
    BP["Existing Booking Platform<br/>(CRM / Admin / Scheduler)"]
    TEL["Telephony Provider<br/>(Twilio / Exotel)"]
    ORCH["Shramii AI Orchestrator<br/>(LangGraph + Groq + RAG)"]
    PG[("PostgreSQL<br/>Bookings, Schedule, DND")]
    MG[("MongoDB<br/>Transcripts, JSON, Logs")]
    HQ["Human Support Queue<br/>(Zendesk / Ops Dashboard)"]
    LS["LangSmith<br/>Traces & Alerts"]

    BP -->|"1. POST /campaigns/confirm"| ORCH
    ORCH -->|"2. Place call / DTMF"| TEL
    TEL -->|"3. Signed Webhooks<br/>(answered, dtmf, transcript, no_answer)"| ORCH
    ORCH <-->|"4. Transactional reads/writes<br/>+ unique slot lock"| PG
    ORCH -->|"5. Save transcript & logs"| MG
    ORCH -->|"6. Webhook: schedule.updated / waitlist.promoted"| BP
    ORCH -->|"7. POST /tickets (urgent/unclear/pricing)"| HQ
    ORCH -.->|"Traces & failure alerts"| LS
```

## 1. APIs (REST, Authenticated via Service Token + Idempotency Key)

| Direction | Endpoint | Purpose |
|---|---|---|
| Platform → Agent | `POST /api/v1/campaigns/confirm` | Triggers tomorrow's confirmation batch (`visit_date`, list of `visit_id`s, `idempotency_key`). |
| Agent → Platform | `POST /api/v1/bookings/{visit_id}/outcome` | Pushes final status (`confirmed`, `cancelled`, `rescheduled`, `human_handoff`, `dnd_opted_out`) + 1-line `reason`. |
| Agent → Platform | `POST /api/v1/waitlist/{waitlist_id}/promote` | Books a promoted waitlist customer into a freed slot atomically. |
| Agent → Support | `POST /api/v1/tickets` | Opens prioritized ticket (`urgent` for safety hazards; `normal` for ambiguous time, unknown price, retries, full slot). |
| Ops UI → Agent | `GET /api/v1/schedule?date=YYYY-MM-DD` | Returns tomorrow's technician schedule + human-handoff queue. |

## 2. Webhooks (HMAC-SHA256 Signed, At-Least-Once Delivery)

| Source → Target | Event | Key Payload Fields |
|---|---|---|
| Twilio/Exotel → Agent | `call.answered` / `call.no_answer` | `call_sid`, `visit_id`, `attempt_number`, `timestamp` |
| Twilio/Exotel → Agent | `call.dtmf` | `call_sid`, `digit` (`1`, `2`, `3`, or invalid key like `7`) |
| Twilio/Exotel → Agent | `call.recording_transcript` | `call_sid`, `language` (`en`/`hi`/`hinglish`), `transcript_text` |
| Agent → Platform | `schedule.updated` | `visit_id`, `schedule_status`, `technician_id`, `slot_code`, `reason`, `mongo_session_id` |
| Agent → Platform | `customer.dnd_opted_out` | `customer_id`, `phone`, `opted_out_at`, `reason` |

Every webhook handler deduplicates by `(provider_event_id)` / `idempotency_key` so retries never create duplicate calls or bookings.

## 3. Database Tables & Ownership Boundary

- **PostgreSQL (Source of Truth for Scheduling & Compliance):**
  - `customers` (includes `do_not_call`, `do_not_call_reason`, `do_not_call_at` — checked *before* dialing).
  - `technicians`, `time_slots` (capacity & skills reference).
  - `visits`, `waiting_list` (booking lifecycle synced with platform `source_ref`).
  - `call_responses` (append-only log of *every* attempt, wrong key, no answer, and DND).
  - `final_schedule` (authoritative tomorrow schedule with partial unique index `ux_final_schedule_tech_slot_active` on `(technician_id, visit_date, slot_code)` so double-booking is impossible even under concurrent workers).
- **MongoDB (Conversation & Audit Store):**
  - `call_sessions` (full variable-length transcript, extracted JSON, RAG lookups, decision, `langsmith_run_id`).
  - `decision_logs` (append-only agent-by-agent audit events, indexed on `{ requires_human: 1, created_at: -1 }`).

## 4. Failure Handling & Operational Safeguards

| Failure Mode | Handling Strategy |
|---|---|
| **Telephony timeout / busy / no answer** | Save `no_answer` in `call_responses`; retry with backoff up to `MAX_NO_ANSWER_RETRIES`; send SMS reminder and queue human callback (`no_answer`). |
| **LLM timeout, 5xx, or invalid JSON** | Timeout (`GROQ_TIMEOUT_SECONDS=30`) + bounded retry; Pydantic validation; deterministic safety/DND/ambiguity guardrails run *after* LLM; on persistent failure, fail safe to `human_handoff` and emit failed LangSmith trace. |
| **Concurrent double-booking race** | DB partial unique index rejects the second insert (`UniqueViolation`); orchestrator rolls back cleanly, offers open `alternative_slots`, and queues `human_handoff` (`slot_full`). |
| **Duplicate webhook delivery** | Store `provider_event_id` with unique constraint; return `200 OK` without re-running side effects. |
| **RAG unavailable or low confidence** | Never fabricate prices/policies; respond that exact info is unavailable and route to `human_handoff` (`unknown_pricing` / `rag_unavailable`). |
| **Database outage** | Queue outbound events on a dead-letter queue (DLQ) with exponential backoff; suppress automated dialing if `customers.do_not_call` cannot be verified (fail closed for compliance). |
| **Safety hazard (smoke/burning smell)** | Bypass RAG & routine scheduling immediately; play safety instruction and fire high-priority alert to human safety queue. |
