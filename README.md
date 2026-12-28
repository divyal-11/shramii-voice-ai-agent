# Voice AI Agent: Repair Visit Coordinator

A multi-agent AI repair visit coordinator built for the **Shramii AI/ML Intern Assignment**. It automates confirmation calls for tomorrow's home appliance repair visits (**10 booked visits, 3 technicians, 4 waiting-list customers** — mock data only), collects repair details in Hindi, English, or Hinglish, builds a conflict-free technician schedule, answers basic FAQs via RAG, and escalates urgent, unclear, or unsupported cases to human operators.

**Problem:** Technicians lose time traveling to locked or unready homes when appointments are not confirmed the day before.  
**Solution:** A stateful LangGraph workflow combines deterministic telephony/scheduling rules with LangChain + Groq (`openai/gpt-oss-120b`) structured extraction, bilingual FAQ retrieval, atomic PostgreSQL scheduling locks, MongoDB conversation logs, and LangSmith tracing.

---

## 1. Demo and Important Links

| Resource | Link |
|---|---|
| 3-minute demo video | *Add YouTube / Google Drive link before submission* ([recording script](docs/demo_guide.md)) |
| Successful LangSmith trace | [View trace](https://aws.smith.langchain.com/public/1233a4f6-eda9-46ca-b1b8-362a170d7aac/r) (`status=success`, Hindi confirmation `HP-HI`) |
| Failed LangSmith trace | [View trace](https://aws.smith.langchain.com/public/6331023a-d892-43b2-a3f8-3ac37b00ce9d/r) (`status=error`, controlled `model_not_found`) |
| Integration design (1 page) | [docs/integration_design.pdf](docs/integration_design.pdf) ([Markdown source](docs/integration_design.md)) |
| Agent flow diagram | [docs/flow_diagram.md](docs/flow_diagram.md) |
| Test case results | [docs/test_case_results.md](docs/test_case_results.md) ([raw JSON](docs/test_case_results.json)) |
| Fine-tuning dataset (10 JSONL) | [data/finetuning_samples.jsonl](data/finetuning_samples.jsonl) |

---

## 2. Key Features

- Multi-agent orchestration using **LangGraph** with typed state and conditional routing
- **Hindi, English, and Hinglish** free-text detail extraction
- IVR-based text simulation (`1` confirm, `2` cancel, `3` reschedule, invalid key, no answer, DND)
- Strict **Pydantic v2** structured JSON validation plus post-LLM safety/policy guardrails
- FAQ and inspection-fee retrieval using **RAG** with unknown-answer escalation
- Automatic technician assignment, **waiting-list promotion**, and one-line decision reasons
- Database-enforced **double-booking prevention** inside atomic PostgreSQL transactions
- Prioritized human handoff queue (`safety_hazard`, `ambiguous_time`, `unknown_pricing`, `slot_full`, `max_retries`, `no_answer`, `llm_failure`)
- Persistent **Do-Not-Call (DND)** suppression checked before dialing
- Full **LangSmith** tracing and offline/live execution modes

---

## 3. System Architecture

Derived from the compiled LangGraph `StateGraph` (`shramii mermaid`).

```mermaid
flowchart TD
    START([Start: Booked Visit for Tomorrow]) --> CALL["Calling Agent<br/>Menu: Press 1 confirm, 2 cancel, 3 reschedule<br/>(Checks DND flag; saves every attempt incl. wrong key & no answer)"]

    CALL -->|"1 (confirmed) or 3 (reschedule)"| DETAIL["Detail Agent<br/>LangChain + Groq (openai/gpt-oss-120b) + Pydantic<br/>Hindi / English / Hinglish → ExtractedVisitDetails JSON<br/>+ Deterministic safety, DND, ambiguity & contradiction guardrails"]
    CALL -->|"2 (cancel), DND, or retries exhausted"| DEC

    DETAIL -->|"safety_hazard or do_not_call<br/>(short-circuit: never delay!)"| DEC
    DETAIL -->|"customer_question present"| RAG["RAG Agent<br/>H2-chunked FAQ & inspection fee list<br/>(Abstains on unknown repair quotes → escalates)"]
    DETAIL -->|"no question"| DEC

    RAG --> DEC["Decision Agent<br/>Deterministic scheduler & priority rules:<br/>1. Safety hazard → urgent handoff and save any opt-out<br/>2. DND → close & persist opt-out<br/>3. Retries exhausted → human handoff<br/>4. Unknown FAQ → human review, honor explicit cancellation<br/>5. Cancel / contradiction → cancel + promote waitlist<br/>6. Ambiguous time → human handoff (never guess)<br/>7. Slot full → alternatives + human handoff<br/>8. Available → confirm / reschedule"]

    DEC -->|"requires_human = true"| HANDOFF["Human Handoff Node<br/>Tag queue (safety_hazard, ambiguous_time,<br/>unknown_pricing, slot_full, max_retries, no_answer, llm_failure)"]
    DEC -->|"requires_human = false"| PERSIST

    HANDOFF --> PERSIST["Persist Outcome<br/>PostgreSQL: atomic tx + UNIQUE slot guard + waitlist savepoint<br/>MongoDB: call_sessions, decision_logs"]

    PERSIST --> END_NODE([End])
```

---

## 4. Technology Stack

| Technology | Purpose and Why Chosen |
|---|---|
| **Python 3.11+** | Core application and ecosystem compatibility (verified on Python 3.12.6) |
| **LangGraph** | Stateful workflow orchestration with conditional routing, human handoff, and Mermaid export |
| **LangChain** | Prompt templates (`ChatPromptTemplate`) and `with_structured_output()` integration |
| **Groq (`openai/gpt-oss-120b`)** | Fast LLM inference with accurate Hindi Devanagari, Hinglish, and English structured extraction |
| **Pydantic v2** | Enforces exact JSON schema contracts and cross-field invariants |
| **BM25 (`rank-bm25`)** | Lightweight keyword-based bilingual FAQ retrieval (zero heavy ML downloads) |
| **Sentence Transformers** | Optional dense multilingual embeddings (`pip install -e ".[dense]"`) |
| **PostgreSQL 16** | ACID transactional scheduling, foreign keys, `CHECK` constraints, and partial `UNIQUE` slot locks |
| **MongoDB 8** | Flexible document storage for variable-length transcripts, extracted JSON, and decision logs |
| **LangSmith** | Node-level execution traces, latency monitoring, and error debugging |
| **Docker Compose** | Reproducible PostgreSQL setup (plus optional MongoDB profile) |
| **Pytest** | Automated unit, workflow, artifact, and regression testing (63 tests) |

---

## 5. Agent Responsibilities

| Agent | File | Responsibilities |
|---|---|---|
| **Calling Agent** | [calling_agent.py](src/shramii/agents/calling_agent.py) | Checks pre-existing DND flag, plays `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`, handles retries for invalid keys / no answer, catches inline DND + safety hazards, and records every attempt. |
| **Detail Agent** | [detail_agent.py](src/shramii/agents/detail_agent.py) | Extracts Hindi/English/Hinglish text into `ExtractedVisitDetails` JSON, detects questions, flags safety hazards/DND/ambiguity/contradictions with clause-scoped negation safety, tracks missing fields, and recovers gracefully from LLM timeouts (`llm_failure`). |
| **RAG Agent** | [workflow.py](src/shramii/graph/workflow.py), [faq_rag.py](src/shramii/rag/faq_rag.py) | Splits `data/faq_and_prices.md` on H2 headings, answers grounded FAQ/inspection-fee queries, and abstains on unknown repair quotes or unsupported topics so they escalate to a human. |
| **Decision Agent** | [decision_agent.py](src/shramii/agents/decision_agent.py) | Applies deterministic priority rules for safety, DND, retries, RAG escalation, cancellations, ambiguous times, slot collisions, and waitlist backfill; emits a one-line `reason` for every decision. |

**Graph wiring:** All nodes share a typed `CallGraphState` (`TypedDict`) in [schemas.py](src/shramii/schemas.py). Conditional edges skip detail extraction for cancels/retries, skip RAG for safety hazards/DND (and already-answered interactive turns), and route `requires_human = True` cases through `human_handoff` before persistence.

---

## 6. Project Folder Structure

```text
sharmii/
├── src/shramii/
│   ├── agents/           # calling_agent.py, detail_agent.py, decision_agent.py
│   ├── graph/            # workflow.py (LangGraph StateGraph + persistence node)
│   ├── rag/              # faq_rag.py (bilingual BM25 + optional dense retriever)
│   ├── db/               # postgres.py (atomic tx), mongo.py, memory.py (test mirror)
│   ├── cli.py            # run-cases, simulate, reset-db, demo-traces, mermaid
│   ├── config.py         # pydantic-settings loader for .env
│   ├── llm.py            # Groq ChatGroq factory + LangSmith setup
│   ├── schemas.py        # Pydantic v2 models, enums, and CallGraphState
│   └── test_scenarios.py # Mock 10-visit seed & TC-01..TC-08 inputs
├── data/                 # faq_and_prices.md, finetuning_samples.jsonl
├── db/
│   ├── postgres/         # schema.sql, seed.sql, queries.sql
│   └── mongo/            # queries.js, seed_sample.json
├── docs/                 # integration_design.pdf/.md, flow_diagram.md, test results, demo_guide.md, CONTRACT.md
├── tests/                # 63 pytest tests (unit, workflow, artifacts, regressions)
├── docker-compose.yml    # PostgreSQL 16 (5434) + optional MongoDB profile (27018)
├── pyproject.toml        # Package metadata, optional [dense] extra, pytest config
├── requirements.txt      # Core dependencies
├── .env.example          # Environment variable template (no real keys)
└── README.md
```

---

## 7. Installation and Setup

**Prerequisites:** Python 3.11+ (tested on 3.12.6), Docker Desktop, Git, and MongoDB 8 (local service on port `27017`, or use the Docker profile below).

1. **Clone the repository**
   ```powershell
   git clone https://github.com/divyal-11/shramii-voice-ai-agent.git
   cd shramii-voice-ai-agent
   ```

2. **Create a virtual environment and install dependencies**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m pip install --no-deps -e .
   ```
   Optional dense multilingual embeddings:
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -e ".[dense]"
   ```

3. **Configure environment variables**
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in your own keys inside `.env` (gitignored — never commit real keys):
   - `GROQ_API_KEY` — create a free key at https://console.groq.com
   - `LANGSMITH_API_KEY` — create a key at https://smith.langchain.com (**Settings → API Keys**; if your browser URL starts with `eu.`, set `LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com`)

4. **Start databases and load mock seed data**
   ```powershell
   # PostgreSQL 16 on localhost:5434 (TZ=Asia/Kolkata; auto-loads schema.sql & seed.sql)
   docker compose up -d --wait

   # MongoDB: connects to local MongoDB service on mongodb://localhost:27017 by default.
   # If you do NOT have local MongoDB installed:
   #   docker compose --profile with-mongo up -d
   #   and update MONGO_URI=mongodb://localhost:27018 in .env
   ```

5. **Verify installation**
   ```powershell
   .\.venv\Scripts\python.exe -m pip check
   .\.venv\Scripts\shramii.exe --check-contract
   .\.venv\Scripts\python.exe -m pytest -v
   ```

---

## 8. How to Run the Application

| Command | Databases | API Keys | Resets Data? | Purpose |
|---|---|---|---|---|
| `.\.venv\Scripts\python.exe -m pytest -v` | None | None | No | Run all 63 automated tests |
| `.\.venv\Scripts\shramii.exe run-cases --include-happy` | None (in-memory) | None | No | Offline dry-run of TC-01..TC-08 + EN/HI happy paths |
| `.\.venv\Scripts\shramii.exe run-cases --live --reset-db --use-llm --include-happy --json-out docs/test_case_results.json` | Postgres + Mongo | Groq | **Yes (Postgres)** | Full live end-to-end verification and JSON export |
| `.\.venv\Scripts\shramii.exe simulate --visit-id VISIT-009` | None (in-memory) | None | No | Offline interactive call with multi-turn clarification |
| `.\.venv\Scripts\shramii.exe simulate --visit-id VISIT-009 --live --use-llm` | Postgres + Mongo | Groq | No | Live interactive call persisted to both databases |
| `.\.venv\Scripts\shramii.exe reset-db` | Postgres | None | **Yes (Postgres)** | Truncate and re-seed fresh mock tables |
| `.\.venv\Scripts\shramii.exe demo-traces` | None (in-memory) | Groq + LangSmith | No | Publish 1 successful + 1 failed trace to LangSmith |
| `.\.venv\Scripts\shramii.exe mermaid` | None | None | No | Print raw Mermaid graph from compiled LangGraph |

*(Note: `--reset-db` resets PostgreSQL demo tables only; MongoDB preserves conversation history across runs for auditing. Filter MongoDB queries by `run_id` when inspecting a single batch.)*

---

## 9. Database Design

| Database | Tables / Collections | Why It Belongs Here |
|---|---|---|
| **PostgreSQL** (`shramii`) | `time_slots`, `customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule` | Structured, relational scheduling entities requiring **ACID transactions, foreign keys, `CHECK` constraints, and hard double-booking locks**. |
| **MongoDB** (`shramii_agent`) | `call_sessions` (transcript, extracted JSON, RAG lookups, decision, `langsmith_run_id`), `decision_logs` (node audit trail) | Conversations have **variable turn counts and deeply nested JSON** payloads that map naturally to documents without wide join tables. |

**Key integrity & concurrency guarantees:**
- **Primary/foreign keys:** Readable string IDs (`CUST-001`..`014`, `TECH-01`..`03`, `VISIT-001`..`010`, `WL-001`..`004`) link visits, waitlist, call responses, and schedules; `call_responses.mongo_session_id` cross-references `call_sessions.session_id`.
- **Double-booking prevention:** Partial unique index `ux_final_schedule_tech_slot_active` on `(technician_id, visit_date, slot_code) WHERE is_current = TRUE AND schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')` (plus matching index on `visits`). Even concurrent writers cannot double-book a technician slot.
- **Atomic transactions + savepoint:** `apply_workflow_outcome_atomic()` in [postgres.py](src/shramii/db/postgres.py) commits `call_responses`, DND, `final_schedule`, `visits`, and waitlist backfill together. A nested `SAVEPOINT` catches waitlist `UniqueViolation` locally so a concurrent waitlist collision never rolls back the customer's cancellation or reschedule.

**Demo queries:**
```powershell
# PostgreSQL: tomorrow's schedule by technician, human-handoff queue, call responses
# (db/postgres/queries.sql also includes a commented-out duplicate-booking INSERT test)
Get-Content db\postgres\queries.sql -Raw | docker exec -i shramii-postgres psql -U shramii -d shramii

# MongoDB: indexes, one saved call_sessions document, and { requires_human: true } queries
mongosh --quiet mongodb://localhost:27017/shramii_agent db\mongo\queries.js
```

---

## 10. RAG Implementation

- **Knowledge base:** [data/faq_and_prices.md](data/faq_and_prices.md) covers service hours/slots, inspection fees only, cancellation/rescheduling, warranty, supported appliances, safety guidance, and DND policy. Exact repair quotes (compressor, PCB, motor, magnetron) are intentionally omitted.
- **Chunking & retrieval:** Splits cleanly on Markdown `##` H2 headings and scores with bilingual **BM25** (`rank-bm25`) plus Hindi/Hinglish/English synonym expansion (`RAG_MIN_SIMILARITY=0.45`). Optional dense multilingual embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) blend automatically when `sentence-transformers` is installed.
- **Abstention & hallucination prevention:**
  - Repair-quote patterns (`repair cost`, `compressor price`, `PCB rate`, `कितना खर्च`) always abstain on fee-only FAQs.
  - Offline mode enforces a lexical content-term grounding ratio (`>= 0.70`) and unsupported-appliance checks so unrelated questions (e.g., Bitcoin payments, senior-citizen discounts, TV repairs) escalate rather than returning irrelevant chunks.
  - Live LLM mode verifies answers through a strict Pydantic `GroundedFAQAnswer` schema (`answered`, `exact_info_missing`).

| Query Type | Example Question | Outcome |
|---|---|---|
| **Known inspection fee** | `"What is the AC inspection fee?"` | `matched=true`, `escalated=false` — quotes **INR 399** (waived if repair is approved) from *Inspection and Visit Charges*. |
| **Unknown repair cost (TC-07)** | `"How much will the repair cost?"` | `matched=false`, `escalated=true` — explicitly states exact repair cost requires on-site diagnosis (notes INR 299 standard inspection fee) and passes to a human (`unknown_pricing`). |

---

## 11. Example Conversation and Structured Output

Real captured output from the live Groq run (`HP-HI` in [docs/test_case_results.json](docs/test_case_results.json)):

```text
Agent:    Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.
Customer: 1
Agent:    Thank you for confirming tomorrow's visit. Please share the appliance problem,
          address landmark, and preferred time slot (in Hindi or English).
Customer: हाँ, मेरा फ्रिज का दरवाज़ा ठीक से बंद नहीं होता, एचएसआर सेक्टर 2 पार्क के पास घर है, शाम 4 बजे से 6 बजे ठीक है।
Agent:    Your visit is confirmed for EVENING (4:00 PM - 6:00 PM) with technician TECH-03.
```

<details>
<summary>Expand extracted JSON &amp; decision (live Groq <code>openai/gpt-oss-120b</code>)</summary>

```json
{
  "extracted_details": {
    "language_detected": "hi",
    "intent_override": "none",
    "appliance_type": "Refrigerator",
    "appliance_problem": "फ्रिज का दरवाज़ा ठीक से बंद नहीं होता",
    "address_landmark": "Near HSR Sector 2 Park",
    "preferred_slot_raw": "शाम 4 बजे से 6 बजे",
    "preferred_slot_code": "EVENING",
    "slot_is_ambiguous": false,
    "urgency_level": "normal",
    "safety_hazard": false,
    "safety_keywords_detected": [],
    "customer_question": null,
    "do_not_call": false,
    "needs_clarification": false,
    "missing_fields": [],
    "confidence": 0.96,
    "notes": null
  },
  "decision": {
    "visit_id": "VISIT-010",
    "waitlist_id": null,
    "customer_id": "CUST-010",
    "action": "confirm",
    "schedule_status": "confirmed",
    "technician_id": "TECH-03",
    "slot_code": "EVENING",
    "urgency": "normal",
    "requires_human": false,
    "human_queue_tag": null,
    "reason": "Confirmed Refrigerator visit in EVENING (4:00 PM - 6:00 PM) with TECH-03.",
    "alternative_slots": []
  }
}
```
</details>

---

## 12. Business Rules and Design Decisions

- **Why scheduling is deterministic Python (not LLM):** Technician assignment, capacity, DND, and safety escalation must be 100% predictable and auditable. LLMs handle noisy language; deterministic rules and Postgres constraints guarantee correctness.
- **Time slots & seed capacity:** 3 technicians × 4 two-hour windows (`MORNING_1`, `MORNING_2`, `AFTERNOON`, `EVENING`) = 12 slots/day; `max_daily_visits = 4`. Initial seed fills 10/12 slots so `MORNING_1` and `MORNING_2` start 3/3 full (exercising TC-05 naturally).
- **Waitlist prioritization:** Ordered by `priority ASC, created_at ASC, waitlist_id ASC`; matches `preferred_slot_code` (`NULL` = any slot), skips DND customers, prefers specialization match.
- **Retry limits:** `MAX_DTMF_RETRIES = 2`, `MAX_NO_ANSWER_RETRIES = 2`. Every attempt is saved in `call_responses`.
- **Intent contradiction (TC-03):** Pressing `1` then stating unavailability (`"Actually, I will not be home"`) cancels the visit and promotes `WL-001` to avoid wasted dispatch. Explicit `"please reschedule"` overrides unavailability-as-cancel and requests a slot instead.
- **Combined safety + DND:** Safety hazards always win — the system persists `do_not_call = TRUE` to suppress automated calls *and* escalates urgently as `safety_hazard`.
- **Unavailable / ambiguous slots:** Never silently guessed or double-booked; missing slot after pressing `3` asks for a slot instead of confirming the old one.
- **LLM / FAQ failure recovery:** Non-strict runs perform a bounded retry, preserve transcripts and `call_responses`, run deterministic safety/DND checks, and escalate (`llm_failure` / `rag_unavailable`).

---

## 13. Testing and Results

| Case | Scenario | Verified Behaviour |
|---|---|---|
| **TC-01** | Presses `7` | Saves both invalid attempts in `call_responses`; escalates (`max_retries`). |
| **TC-02** | Does not answer | Saves `no_answer` attempts, records SMS note, queues human callback (`no_answer`). |
| **TC-03** | Presses `1`, then `"Actually, I will not be home"` | Overrides confirm → `cancelled`, frees `MORNING_1`, promotes `WL-001` (`TECH-03 / MORNING_1`). |
| **TC-04** | `"Come sometime after lunch, maybe"` | Sets `slot_is_ambiguous=true`, `preferred_slot_code=null`; escalates (`ambiguous_time`). |
| **TC-05** | Requests full slot (`MORNING_1`) | Blocks double-booking, offers open alternatives (`MORNING_2`, `AFTERNOON`, `EVENING`), escalates (`slot_full`). |
| **TC-06** | Reports burning smell from microwave | Urgent safety alert; skips RAG; halts routine visit (`safety_hazard`). |
| **TC-07** | `"How much will the repair cost?"` | RAG abstains on exact repair quote (notes INR 299 inspection fee) and escalates (`unknown_pricing`). |
| **TC-08** | `"Do not call me again"` | Persists `customers.do_not_call = TRUE` in Postgres and suppresses future outreach (`dnd_opted_out`). |

Full live results table: [docs/test_case_results.md](docs/test_case_results.md).

```text
pytest -v  ->  63 passed, 0 failed, 0 skipped
```

Additional regression suites (`tests/test_audit_regressions.py`, `tests/test_followups.py`) verify multi-turn FAQ separation, interactive clarification persistence, clause-scoped hazard negation (`"no smoke but sparks"`), combined DND + hazard, latest-intent priority, committed-move confirmation, LLM/FAQ timeout recovery, atomic booking/waitlist conflict rollback, offline RAG abstention, JSONL schema validation, and JSON/Markdown result sync.

---

## 14. LangSmith Tracing

Project: `shramii-voice-agent` — captures every LangGraph node transition, prompt, Groq call, token latency, and exception, linked by `langsmith_run_id` inside each MongoDB `call_sessions` document.

| Trace | Status | Run ID | What Happened |
|---|---|---|---|
| [Successful trace](https://aws.smith.langchain.com/public/1233a4f6-eda9-46ca-b1b8-362a170d7aac/r) | `success` | `9458cf47-c7bd-4195-b4ee-f7dbaf6c01c1` | Hindi confirmation (`HP-HI`) extracted cleanly by Groq and confirmed in `EVENING` (`TECH-03`). |
| [Failed trace](https://aws.smith.langchain.com/public/6331023a-d892-43b2-a3f8-3ac37b00ce9d/r) | `error` | `f5e3f5c3-1461-4011-881a-8e42fd0a3e61` | Deliberate `strict_llm=True` run with an invalid Groq model ID (`model_not_found`) demonstrating error capture and traceback inspection. |

Reproduce both traces with valid `GROQ_API_KEY` and `LANGSMITH_API_KEY`:
```powershell
.\.venv\Scripts\shramii.exe demo-traces
```

---

## 15. Fine-Tuning Dataset

[data/finetuning_samples.jsonl](data/finetuning_samples.jsonl) contains **10 schema-validated JSONL examples** (`4` English, `3` Hindi Devanagari, `3` Hinglish) in standard `messages` (`system`, `user`, `assistant`) chat-completion format. Each `assistant.content` string parses directly into `ExtractedVisitDetails`, covering normal confirmations, reschedules, contradictions, vague times, safety hazards, unknown cost questions, and DND opt-outs. *(Model training is not required by the assignment; included to demonstrate fine-tuning data readiness.)*

---

## 16. Integration Design

See the **1-page PDF**: [docs/integration_design.pdf](docs/integration_design.pdf) ([Markdown source](docs/integration_design.md)).

- **REST APIs:** Token-authenticated, idempotent campaign triggers (`POST /api/v1/campaigns/confirm`), booking outcomes, waitlist promotions, support tickets, and schedule reads.
- **Webhooks:** HMAC-SHA256 signed telephony events (`call.answered`, `call.no_answer`, `call.dtmf`, `call.recording_transcript`) and outbound platform updates (`schedule.updated`, `customer.dnd_opted_out`), deduplicated by `provider_event_id`.
- **Database boundary:** PostgreSQL owns bookings, DND compliance, and slot locks; MongoDB owns transcripts and audit logs.
- **Failure handling:** Backoff retries, LLM timeout escalation, atomic transactions with waitlist savepoint, DLQ for database outages, and compliance-first fail-closed DND checks.

---

## 17. Limitations and Future Improvements

- Text-based telephony simulation (no live PSTN dialing)
- Mock customer, visit, and technician data only
- Compact FAQ knowledge base; offline extraction relies on deterministic regex/BM25 rules (richer phrasing requires live LLM or optional dense embeddings)
- Human handoff is modeled as tagged queue records rather than connected to a live ticketing UI
- **Future work:** Twilio/Exotel webhook adapter, speech-to-text (e.g., Whisper) and text-to-speech pipeline, PostgreSQL connection pooling (`psycopg_pool`), and a web ops dashboard for escalated cases

---

## 18. Author

- **Divyal Surse** — [GitHub (@divyal-11)](https://github.com/divyal-11)
