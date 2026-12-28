# Shramii AI Repair Visit Coordinator

Multi-agent voice/text confirmation system for a home appliance repair service (**10 booked visits tomorrow, 3 technicians, 4 waitlisted customers** — all mock data).

Built with **LangGraph**, **LangChain + Groq (`openai/gpt-oss-120b`)**, **Pydantic v2**, **Hybrid Bilingual RAG**, **PostgreSQL 16**, **MongoDB 8**, **LangSmith**, **Docker**, and **Pytest**.

---

## Agent Flow Diagram

Derived directly from the compiled LangGraph `StateGraph` (`shramii mermaid`). See also [docs/flow_diagram.md](docs/flow_diagram.md) and the 1-page [Integration Design PDF](docs/integration_design.pdf).

```mermaid
flowchart TD
    START([Start: Booked Visit for Tomorrow]) --> CALL["Calling Agent<br/>Menu: Press 1 confirm, 2 cancel, 3 reschedule<br/>(Checks DND flag; saves every attempt incl. wrong key & no answer)"]

    CALL -->|"1 (confirmed) or 3 (reschedule)"| DETAIL["Detail Agent<br/>LangChain + Groq (openai/gpt-oss-120b) + Pydantic<br/>Hindi / English / Hinglish → ExtractedVisitDetails JSON<br/>+ Deterministic safety, DND, ambiguity & contradiction guardrails"]
    CALL -->|"2 (cancel), DND, or retries exhausted"| DEC

    DETAIL -->|"safety_hazard or do_not_call<br/>(short-circuit: never delay!)"| DEC
    DETAIL -->|"customer_question present"| RAG["RAG Agent<br/>H2-chunked FAQ & inspection fee list<br/>(Abstains on unknown repair quotes → escalates)"]
    DETAIL -->|"no question"| DEC

    RAG --> DEC["Decision Agent<br/>Deterministic scheduler & priority rules:<br/>1. Safety hazard → urgent handoff and save any opt-out<br/>2. DND → close & persist opt-out<br/>3. Retries exhausted → human handoff<br/>4. Unknown FAQ → human review, honor explicit cancellation<br/>5. Cancel / contradiction → cancel + promote waitlist<br/>6. Ambiguous time → human handoff (never guess)<br/>7. Slot full → alternatives + human handoff<br/>8. Available → confirm / reschedule"]

    DEC -->|"requires_human = true"| HANDOFF["Human Handoff Node<br/>Tag queue (safety_hazard, ambiguous_time,<br/>unknown_pricing, slot_full, max_retries, no_answer)"]
    DEC -->|"requires_human = false"| PERSIST

    HANDOFF --> PERSIST["Persist Outcome<br/>PostgreSQL: call_responses, visits, customers (DND),<br/>waiting_list, final_schedule (UNIQUE slot guard)<br/>MongoDB: call_sessions, decision_logs"]

    PERSIST --> END_NODE([End])
```

---

## Quick Start

### 1. Python Environment
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install --no-deps -e .
```
*(Default retrieval uses bilingual BM25 + synonym expansion with zero heavy ML downloads. Optional dense multilingual embeddings: `pip install -e ".[dense]"`.)*

### 2. Environment Variables
```powershell
Copy-Item .env.example .env
```
Fill in `GROQ_API_KEY` and `LANGSMITH_API_KEY` inside `.env` (never commit `.env`).

### 3. Databases
```powershell
# Start PostgreSQL 16 on port 5434 (auto-loads db/postgres/schema.sql & seed.sql)
docker compose up -d

# MongoDB: uses local Windows MongoDB service on localhost:27017.
# If you do NOT have local MongoDB installed, start optional Docker Mongo on port 27018:
#   docker compose --profile with-mongo up -d
#   and set MONGO_URI=mongodb://localhost:27018 in .env
```

### 4. Run Tests & Demos
```powershell
# Automated tests (all 8 cases, schemas, agents, RAG, FAQ/JSONL artifacts — 63 tests)
.\.venv\Scripts\python.exe -m pytest -v

# Dry-run all 8 mandatory cases + EN/HI happy paths
.\.venv\Scripts\shramii.exe run-cases --include-happy

# Live run against PostgreSQL + MongoDB + Groq (--reset-db makes repeated demos deterministic)
.\.venv\Scripts\shramii.exe run-cases --live --reset-db --use-llm --include-happy --json-out docs/test_case_results.json

# Interactive single-visit text simulation
.\.venv\Scripts\shramii.exe simulate --visit-id VISIT-009 --use-llm

# Emit 1 successful + 1 failed trace to LangSmith (requires active LANGSMITH_API_KEY)
.\.venv\Scripts\shramii.exe demo-traces

# Print compiled LangGraph Mermaid diagram
.\.venv\Scripts\shramii.exe mermaid
```

---

## Why Two Databases? (Design Rationale)

| Database | Data Stored | Why It Belongs Here |
|---|---|---|
| **PostgreSQL** (`shramii`) | `customers`, `technicians`, `time_slots`, `visits`, `waiting_list`, `call_responses`, `final_schedule` | Highly relational entities that require **ACID transactions, foreign keys, CHECK constraints, and hard double-booking prevention**. |
| **MongoDB** (`shramii_agent`) | `call_sessions` (transcripts, extracted JSON, RAG lookups, decision), `decision_logs` (agent audit trail) | Conversations have **variable turn counts and nested JSON** payloads that evolve per channel/language. Document storage avoids awkward EAV/join tables and supports fast `{ requires_human: true }` queries. |

### How Double-Booking Is Prevented (Defense in Depth)
1. **Application check:** `DecisionAgent` queries live occupied `(technician_id, slot_code)` pairs before picking a technician.
2. **PostgreSQL hard constraint:** Partial unique index `ux_final_schedule_tech_slot_active` on `final_schedule (technician_id, visit_date, slot_code) WHERE is_current = TRUE AND schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')` (plus matching index on `visits`). Even concurrent workers cannot double-book the same technician slot.
3. **Graceful conflict handling:** `PostgresRepository` catches `UniqueViolation` and raises `SlotAlreadyBookedError`, which routes the booking to `human_handoff` (`slot_full`) with open alternatives instead of corrupting the schedule.

---

## Demo Database Queries

- **PostgreSQL** ([db/postgres/queries.sql](db/postgres/queries.sql)):
  - Query 1 lists tomorrow's schedule ordered by technician and slot window (`MORNING_1`..`EVENING`).
  - Query 2 lists cases sent to a human coordinator (urgent first).
  - Query 4 (commented out) demonstrates PostgreSQL rejecting a duplicate `(technician_id, visit_date, slot_code)` insert.
- **MongoDB** ([db/mongo/queries.js](db/mongo/queries.js)):
  - Indexes + `findOne` showing a complete saved `call_sessions` document.
  - `db.call_sessions.find({ requires_human: true })` and `db.decision_logs.find({ requires_human: true })`.

---

## The 8 Mandatory Test Cases

| Case | Scenario | Result |
|---|---|---|
| **TC-01** | Presses `7` (invalid key) | Every attempt saved in `call_responses`; escalated after `MAX_DTMF_RETRIES` (`max_retries`). |
| **TC-02** | Does not answer | Saved as `no_answer`; SMS note logged; queued for human callback (`no_answer`). |
| **TC-03** | Presses `1`, then `"Actually, I will not be home"` | Overrides confirm → `cancelled`, frees `MORNING_1`, promotes waitlist `WL-001` automatically. |
| **TC-04** | `"Come sometime after lunch, maybe"` | Sets `slot_is_ambiguous=true`, `preferred_slot_code=null`; never guesses; routes to `human_handoff` (`ambiguous_time`). |
| **TC-05** | Requests full slot (`MORNING_1`, 3/3 booked) | Blocks double-booking, lists open `alternative_slots`, routes to `human_handoff` (`slot_full`). |
| **TC-06** | Reports burning smell from microwave | Urgent safety alert; skips RAG; halts routine visit; immediate `human_handoff` (`safety_hazard`). |
| **TC-07** | Asks `"How much will the repair cost?"` | FAQ lists inspection fee only; RAG explicitly abstains and passes to `human_handoff` (`unknown_pricing`). |
| **TC-08** | Says `"Do not call me again"` | Persists `customers.do_not_call = TRUE` in Postgres; stops future outreach (`dnd_opted_out`). |

Live outputs are exported to [docs/test_case_results.json](docs/test_case_results.json) (readable summary: [docs/test_case_results.md](docs/test_case_results.md)).

---

## LangSmith Traces (Public Share Links)

Project: `shramii-voice-agent`

| Trace | Status | Run ID | Public Share URL |
|---|---|---|---|
| **Successful trace** (Hindi confirm `HP-HI` through Groq + LangGraph) | `success` | `9458cf47-c7bd-4195-b4ee-f7dbaf6c01c1` | https://aws.smith.langchain.com/public/1233a4f6-eda9-46ca-b1b8-362a170d7aac/r |
| **Failed trace** (controlled Groq `model_not_found` error) | `error` | `f5e3f5c3-1461-4011-881a-8e42fd0a3e61` | https://aws.smith.langchain.com/public/6331023a-d892-43b2-a3f8-3ac37b00ce9d/r |

---

## Project Structure & Documentation

- [docs/CONTRACT.md](docs/CONTRACT.md) — shared DB, enum, slot-code, env-var, JSON, and FAQ contract
- [docs/integration_design.md](docs/integration_design.md) & [docs/integration_design.pdf](docs/integration_design.pdf) — **1-page Integration Design** (APIs, webhooks, tables, failure handling)
- [docs/flow_diagram.md](docs/flow_diagram.md) — LangGraph Mermaid flow diagram
- [docs/demo_guide.md](docs/demo_guide.md) — **3-minute demo video script** + **20-minute review cheat sheet**
- [data/faq_and_prices.md](data/faq_and_prices.md) — mock FAQ & inspection fee list (no exact repair quotes)
- [data/finetuning_samples.jsonl](data/finetuning_samples.jsonl) — 10 Hindi/English/Hinglish → `ExtractedVisitDetails` JSONL training examples
- [db/postgres/](db/postgres/) — `schema.sql`, `seed.sql`, `queries.sql`
- [db/mongo/](db/mongo/) — `queries.js`, `seed_sample.json`
- [src/shramii/](src/shramii/) — agents, hybrid RAG, LangGraph workflow, Postgres/Mongo adapters, CLI
- [tests/](tests/) — unit & end-to-end LangGraph tests
