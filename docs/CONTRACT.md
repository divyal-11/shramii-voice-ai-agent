# Shramii AI Repair Visit Coordinator — Shared Contract (`v1.0`)

This document is the **single source of truth** shared between **Antigravity** and **Codex** working simultaneously in `C:\Users\divya\Projects\sharmii`.

> Note on naming: the folder is `sharmii`, while the product/project spelling in code, databases, and docs is **Shramii** (from the assignment PDF). All data is **mock data only**.

---

## 1. File Ownership Split

| Owner | Files / Directories | Do NOT touch |
|---|---|---|
| **Antigravity** | `src/`, `tests/`, `pyproject.toml`, `requirements.txt`, `.gitignore`, `.env.example`, `docs/CONTRACT.md` | `docker-compose.yml`, `db/`, `data/`, `docs/integration_design.md`, `docs/flow_diagram.md`, `README.md` |
| **Codex** | `docker-compose.yml`, `db/postgres/`, `db/mongo/`, `data/faq_and_prices.md`, `data/finetuning_samples.jsonl`, `docs/integration_design.md`, `docs/flow_diagram.md`, `README.md` | `src/`, `tests/`, `pyproject.toml`, `requirements.txt`, `.gitignore`, `.env.example`, `docs/CONTRACT.md` |

If either agent needs a contract change, update this file explicitly via user coordination before diverging.

---

## 2. Local Runtime Notes

- **Docker Desktop** hosts PostgreSQL 16 on `localhost:5434` (avoids common local `5432` conflicts; configurable via `POSTGRES_PORT`).
- **MongoDB 8.3** is already running natively on Windows at `localhost:27017`.
  - In `docker-compose.yml`, keep the `mongo` service behind `profiles: ["with-mongo"]` (and/or map it to host port `27018:27017`) so `docker compose up -d` does not collide with local port `27017`.
- **Database seed date**: `db/postgres/seed.sql` MUST use `CURRENT_DATE + 1` for tomorrow's visits and waiting list so the demo works on any day without manual date edits.

---

## 3. Canonical Environment Variables

Exact variable names shared across `docker-compose.yml`, `.env.example`, and `src/shramii/config.py`:

| Variable | Default / Example | Purpose |
|---|---|---|
| `GROQ_API_KEY` | *(secret)* | Groq API authentication |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Default Groq chat model (`llama-3.3-70b-versatile` unavailable on account) |
| `GROQ_TIMEOUT_SECONDS` | `30` | Timeout for LLM calls |
| `LANGSMITH_TRACING` | `true` | Enable LangSmith tracing |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API endpoint |
| `LANGSMITH_API_KEY` | *(secret)* | LangSmith API key |
| `LANGSMITH_PROJECT` | `shramii-voice-agent` | LangSmith project name |
| `POSTGRES_HOST` | `localhost` | Postgres host |
| `POSTGRES_PORT` | `5434` | Postgres host port (container internal `5432`) |
| `POSTGRES_DB` | `shramii` | Postgres database name |
| `POSTGRES_USER` | `shramii` | Postgres username |
| `POSTGRES_PASSWORD` | `shramii_dev_pass` | Local dev password (match `docker-compose.yml`) |
| `POSTGRES_DSN` | `postgresql://shramii:shramii_dev_pass@localhost:5434/shramii` | Full psycopg connection DSN |
| `MONGO_URI` | `mongodb://localhost:27017` | MongoDB connection string |
| `MONGO_DB_NAME` | `shramii_agent` | MongoDB database name |
| `SCHEDULE_DATE` | *(blank → tomorrow in `Asia/Kolkata`)* | Optional `YYYY-MM-DD` override |
| `TIMEZONE` | `Asia/Kolkata` | Local service timezone |
| `MAX_DTMF_RETRIES` | `2` | Invalid-key reprompt limit before human handoff |
| `MAX_NO_ANSWER_RETRIES` | `2` | No-answer retry limit before human handoff |
| `EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Local multilingual embedding model (Groq has no embeddings API) |
| `RAG_FAQ_PATH` | `data/faq_and_prices.md` | Path to FAQ & price list markdown |
| `RAG_MIN_SIMILARITY` | `0.45` | Minimum retrieval similarity before escalating unknown questions |
| `LOG_LEVEL` | `INFO` | Logging level |

---

## 4. Canonical Time Slot Codes

Four 2-hour windows per day across **3 technicians** (`12` total technician-slot capacities/day):

| `slot_code` | `start_time` | `end_time` | `display_label` | `sort_order` |
|---|---|---|---|---|
| `MORNING_1` | `09:00:00` | `11:00:00` | `9:00 AM - 11:00 AM` | `1` |
| `MORNING_2` | `11:00:00` | `13:00:00` | `11:00 AM - 1:00 PM` | `2` |
| `AFTERNOON` | `14:00:00` | `16:00:00` | `2:00 PM - 4:00 PM` | `3` |
| `EVENING` | `16:00:00` | `18:00:00` | `4:00 PM - 6:00 PM` | `4` |

### Required Initial Seed Distribution (10 visits, 3 techs, 4 waitlisted)

Use readable string IDs:
- Technicians: `TECH-01`, `TECH-02`, `TECH-03`
- Customers: `CUST-001`..`CUST-010` (booked visits), `CUST-011`..`CUST-014` (waiting list)
- Visits: `VISIT-001`..`VISIT-010` (all `visit_date = CURRENT_DATE + 1`, `visit_status = 'booked'`)
- Waiting list: `WL-001`..`WL-004` (all `requested_date = CURRENT_DATE + 1`, `waitlist_status = 'waiting'`, `priority` 1..4)

**Slot fill distribution for tomorrow (total = 10 visits, 2 open slots):**
- `MORNING_1`: **3 / 3 FULL** (`TECH-01`, `TECH-02`, `TECH-03`) — guarantees Test Case 5 ("slot already full") triggers realistically.
- `MORNING_2`: **3 / 3 FULL** (`TECH-01`, `TECH-02`, `TECH-03`) — second full slot.
- `AFTERNOON`: **2 / 3 OPEN** (`TECH-01`, `TECH-02` booked; `TECH-03` free).
- `EVENING`: **2 / 3 OPEN** (`TECH-01`, `TECH-03` booked; `TECH-02` free).

Technician skills (`specializations TEXT[]`) should collectively cover every appliance type used in `visits` and `waiting_list` (`AC`, `Refrigerator`, `Washing Machine`, `Microwave`, `RO Purifier`, `Geyser`), with overlapping coverage so rescheduling and waitlist promotion succeed cleanly.

Suggested seed mapping for clarity in demos:
- Keep realistic Indian names, mock `+91-90000-000XX` phone numbers, realistic city landmarks (e.g., Indiranagar / Koramangala / HSR Layout), and mix of `preferred_language` values (`en`, `hi`, `hinglish`).
- Note: Do NOT use real phone numbers.

---

## 5. Canonical Enums / Allowed Values

### `preferred_language` / `language_detected`
`en` | `hi` | `hinglish`

### `visit_status` (`visits` table)
`booked` | `confirmed` | `cancelled` | `rescheduled` | `human_handoff` | `no_answer` | `dnd_opted_out`

### `waitlist_status` (`waiting_list` table)
`waiting` | `assigned` | `expired` | `cancelled` | `human_handoff`

### `call_responses.outcome`
`confirmed` | `cancelled` | `reschedule_requested` | `invalid_key` | `no_answer` | `dnd_opted_out`

### `schedule_status` (`final_schedule` table)
`confirmed` | `rescheduled` | `waitlist_assigned` | `cancelled` | `human_handoff` | `no_answer` | `dnd_opted_out`

Active (slot-occupying) `schedule_status` values: `confirmed`, `rescheduled`, `waitlist_assigned`.

### `intent_override` (`ExtractedVisitDetails`)
`none` | `cancel` | `reschedule` | `dnd`

### `urgency_level` / `urgency`
`normal` | `high` | `urgent`

### `action` (`AgentDecision`)
`confirm` | `reschedule` | `cancel` | `assign_waitlist` | `human_handoff` | `no_answer_followup` | `dnd_close`

### `human_queue_tag` (nullable)
`safety_hazard` | `ambiguous_time` | `unknown_pricing` | `slot_full` | `max_retries` | `no_answer` | `contradiction_check` | `rag_unavailable` | `dnd_review`

---

## 6. PostgreSQL Schema (`db/postgres/schema.sql`)

All timestamps use `TIMESTAMPTZ NOT NULL DEFAULT NOW()`. Use `TEXT` primary keys for business entities (`customers`, `technicians`, `time_slots`, `visits`, `waiting_list`) and `BIGSERIAL` for append-only event tables (`call_responses`, `final_schedule`).

### 6.1 `time_slots`
| Column | Type | Constraints |
|---|---|---|
| `slot_code` | `TEXT` | `PRIMARY KEY`, `CHECK (slot_code IN ('MORNING_1','MORNING_2','AFTERNOON','EVENING'))` |
| `start_time` | `TIME` | `NOT NULL` |
| `end_time` | `TIME` | `NOT NULL`, `CHECK (end_time > start_time)` |
| `display_label` | `TEXT` | `NOT NULL` |
| `sort_order` | `INT` | `NOT NULL UNIQUE` |

### 6.2 `customers`
| Column | Type | Constraints |
|---|---|---|
| `customer_id` | `TEXT` | `PRIMARY KEY` (e.g., `CUST-001`) |
| `full_name` | `TEXT` | `NOT NULL` |
| `phone` | `TEXT` | `NOT NULL UNIQUE` |
| `preferred_language` | `TEXT` | `NOT NULL DEFAULT 'en'`, `CHECK (preferred_language IN ('en','hi','hinglish'))` |
| `address_line` | `TEXT` | `NOT NULL` |
| `address_landmark` | `TEXT` | nullable |
| `city` | `TEXT` | `NOT NULL DEFAULT 'Bengaluru'` |
| `do_not_call` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` |
| `do_not_call_reason` | `TEXT` | nullable |
| `do_not_call_at` | `TIMESTAMPTZ` | nullable |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 6.3 `technicians`
| Column | Type | Constraints |
|---|---|---|
| `technician_id` | `TEXT` | `PRIMARY KEY` (e.g., `TECH-01`) |
| `full_name` | `TEXT` | `NOT NULL` |
| `phone` | `TEXT` | `NOT NULL UNIQUE` |
| `specializations` | `TEXT[]` | `NOT NULL DEFAULT '{}'` |
| `service_zone` | `TEXT` | `NOT NULL` |
| `max_daily_visits` | `INT` | `NOT NULL DEFAULT 4 CHECK (max_daily_visits BETWEEN 1 AND 8)` |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 6.4 `visits`
| Column | Type | Constraints |
|---|---|---|
| `visit_id` | `TEXT` | `PRIMARY KEY` (e.g., `VISIT-001`) |
| `customer_id` | `TEXT` | `NOT NULL REFERENCES customers(customer_id)` |
| `assigned_technician_id` | `TEXT` | `NULL REFERENCES technicians(technician_id)` |
| `visit_date` | `DATE` | `NOT NULL` |
| `original_slot_code` | `TEXT` | `NOT NULL REFERENCES time_slots(slot_code)` |
| `appliance_type` | `TEXT` | `NOT NULL` |
| `reported_issue` | `TEXT` | nullable |
| `address_landmark` | `TEXT` | nullable |
| `visit_status` | `TEXT` | `NOT NULL DEFAULT 'booked'`, `CHECK` against enum in §5 |
| `priority` | `TEXT` | `NOT NULL DEFAULT 'normal'`, `CHECK (priority IN ('normal','high','urgent'))` |
| `source_ref` | `TEXT` | nullable (external booking platform ID) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

**Double-booking prevention on `visits`:**
```sql
CREATE UNIQUE INDEX ux_visits_tech_slot_active
ON visits (assigned_technician_id, visit_date, original_slot_code)
WHERE assigned_technician_id IS NOT NULL
  AND visit_status IN ('booked', 'confirmed');
```

### 6.5 `waiting_list`
| Column | Type | Constraints |
|---|---|---|
| `waitlist_id` | `TEXT` | `PRIMARY KEY` (e.g., `WL-001`) |
| `customer_id` | `TEXT` | `NOT NULL REFERENCES customers(customer_id)` |
| `requested_date` | `DATE` | `NOT NULL` |
| `preferred_slot_code` | `TEXT` | `NULL REFERENCES time_slots(slot_code)` (`NULL` = any slot) |
| `appliance_type` | `TEXT` | `NOT NULL` |
| `reported_issue` | `TEXT` | nullable |
| `address_landmark` | `TEXT` | nullable |
| `priority` | `INT` | `NOT NULL DEFAULT 3 CHECK (priority BETWEEN 1 AND 5)` (`1` = highest) |
| `waitlist_status` | `TEXT` | `NOT NULL DEFAULT 'waiting'`, `CHECK` against enum in §5 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 6.6 `call_responses`
Stores **every** call attempt and reply (including wrong keys like `7`, `no_answer`, retries, and DND). Multiple rows per `visit_id` are expected.

| Column | Type | Constraints |
|---|---|---|
| `response_id` | `BIGSERIAL` | `PRIMARY KEY` |
| `run_id` | `TEXT` | `NOT NULL` |
| `visit_id` | `TEXT` | `NULL REFERENCES visits(visit_id)` |
| `customer_id` | `TEXT` | `NOT NULL REFERENCES customers(customer_id)` |
| `attempt_number` | `INT` | `NOT NULL DEFAULT 1 CHECK (attempt_number >= 1)` |
| `dtmf_key` | `TEXT` | nullable (e.g., `'1'`, `'2'`, `'3'`, `'7'`, `NULL` for no answer) |
| `outcome` | `TEXT` | `NOT NULL`, `CHECK` against enum in §5 |
| `prompt_sent` | `TEXT` | `NOT NULL` |
| `customer_reply` | `TEXT` | nullable |
| `agent_reply` | `TEXT` | `NOT NULL` |
| `mongo_session_id` | `TEXT` | nullable (links to MongoDB `call_sessions.session_id`) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

### 6.7 `final_schedule`
Authoritative scheduling output for tomorrow, keeping full audit history via `is_current` while strictly preventing double-booking across all current assignments.

| Column | Type | Constraints |
|---|---|---|
| `schedule_id` | `BIGSERIAL` | `PRIMARY KEY` |
| `run_id` | `TEXT` | `NOT NULL` |
| `is_current` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` |
| `visit_date` | `DATE` | `NOT NULL` |
| `technician_id` | `TEXT` | `NULL REFERENCES technicians(technician_id)` |
| `slot_code` | `TEXT` | `NULL REFERENCES time_slots(slot_code)` |
| `visit_id` | `TEXT` | `NULL REFERENCES visits(visit_id)` |
| `waitlist_id` | `TEXT` | `NULL REFERENCES waiting_list(waitlist_id)` |
| `customer_id` | `TEXT` | `NOT NULL REFERENCES customers(customer_id)` |
| `schedule_status` | `TEXT` | `NOT NULL`, `CHECK` against enum in §5 |
| `source_type` | `TEXT` | `NOT NULL CHECK (source_type IN ('existing_visit','waitlist'))` |
| `urgency` | `TEXT` | `NOT NULL DEFAULT 'normal' CHECK (urgency IN ('normal','high','urgent'))` |
| `reason` | `TEXT` | `NOT NULL` (one-line explanation for every choice) |
| `human_queue_tag` | `TEXT` | nullable, `CHECK` against enum in §5 when not null |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` |

**Required constraints & partial unique indexes on `final_schedule`:**
```sql
-- Exactly one source (either an existing visit or a waiting list row)
CONSTRAINT chk_final_schedule_source_xor
  CHECK (num_nonnulls(visit_id, waitlist_id) = 1),

-- Active scheduled statuses must specify both technician and slot
CONSTRAINT chk_final_schedule_assignment_required
  CHECK (
    (schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')
      AND technician_id IS NOT NULL AND slot_code IS NOT NULL)
    OR
    (schedule_status IN ('cancelled', 'human_handoff', 'no_answer', 'dnd_opted_out'))
  ),

-- source_type matches populated FK
CONSTRAINT chk_final_schedule_source_type
  CHECK (
    (source_type = 'existing_visit' AND visit_id IS NOT NULL)
    OR (source_type = 'waitlist' AND waitlist_id IS NOT NULL)
  )
```
```sql
-- HARD DOUBLE-BOOKING PREVENTION: same technician cannot be booked twice in same date+slot
CREATE UNIQUE INDEX ux_final_schedule_tech_slot_active
ON final_schedule (technician_id, visit_date, slot_code)
WHERE is_current = TRUE
  AND schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned');

-- One current schedule record per existing visit
CREATE UNIQUE INDEX ux_final_schedule_visit_current
ON final_schedule (visit_id)
WHERE is_current = TRUE AND visit_id IS NOT NULL;

-- Waitlist customer cannot be assigned twice concurrently
CREATE UNIQUE INDEX ux_final_schedule_waitlist_active
ON final_schedule (waitlist_id)
WHERE is_current = TRUE
  AND waitlist_id IS NOT NULL
  AND schedule_status = 'waitlist_assigned';
```

### 6.8 Required SQL Demo Query (`db/postgres/queries.sql`)
Include at minimum:
1. Tomorrow's schedule ordered by technician and slot start time (joining `final_schedule`, `technicians`, `time_slots`, `customers`, `visits`/`waiting_list`, returning technician, slot window, customer, appliance, status, urgency, source_type, and one-line `reason`).
2. Unassigned / human-handoff cases query (`schedule_status = 'human_handoff'`).
3. Demonstration INSERT query showing PostgreSQL rejecting a duplicate `(technician_id, visit_date, slot_code)` assignment (commented out so the script runs cleanly end-to-end).

---

## 7. MongoDB Schema (`MONGO_DB_NAME=shramii_agent`)

Exactly **two** core collections:

### 7.1 `call_sessions`
Stores the full conversation transcript, extracted JSON, RAG lookups, decision output, and LangSmith linkage.

```json
{
  "session_id": "SES-20261228-VISIT-006",
  "run_id": "run-demo-001",
  "visit_id": "VISIT-006",
  "customer_id": "CUST-006",
  "test_case_id": "TC-06",
  "channel": "text_sim",
  "language_detected": "en",
  "transcript": [
    {
      "turn": 1,
      "role": "agent",
      "message": "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.",
      "dtmf_key": null,
      "timestamp": "2026-12-27T11:30:00Z"
    },
    {
      "turn": 2,
      "role": "customer",
      "message": "1 - also there is a burning smell from the microwave",
      "dtmf_key": "1",
      "timestamp": "2026-12-27T11:30:05Z"
    }
  ],
  "extracted_details": {
    "language_detected": "en",
    "intent_override": "none",
    "appliance_type": "Microwave",
    "appliance_problem": "burning smell coming from appliance",
    "address_landmark": null,
    "preferred_slot_raw": null,
    "preferred_slot_code": null,
    "slot_is_ambiguous": false,
    "urgency_level": "urgent",
    "safety_hazard": true,
    "safety_keywords_detected": ["burning smell"],
    "customer_question": null,
    "do_not_call": false,
    "needs_clarification": false,
    "missing_fields": ["address_landmark", "preferred_slot_code"],
    "confidence": 0.96,
    "notes": "Urgent electrical safety hazard detected."
  },
  "rag_lookups": [],
  "decision": {
    "visit_id": "VISIT-006",
    "waitlist_id": null,
    "customer_id": "CUST-006",
    "action": "human_handoff",
    "schedule_status": "human_handoff",
    "technician_id": null,
    "slot_code": null,
    "urgency": "urgent",
    "requires_human": true,
    "human_queue_tag": "safety_hazard",
    "reason": "Escalated immediately to human support due to reported burning smell safety hazard.",
    "alternative_slots": []
  },
  "requires_human": true,
  "human_queue_tag": "safety_hazard",
  "urgency": "urgent",
  "langsmith_run_id": "01940abc-0000-7000-8000-000000000000",
  "status": "escalated",
  "created_at": "2026-12-27T11:30:00Z",
  "updated_at": "2026-12-27T11:30:06Z"
}
```
Recommended indexes (`db/mongo/queries.js`):
- `{ session_id: 1 }` unique
- `{ run_id: 1, visit_id: 1 }`
- `{ requires_human: 1, urgency: 1, created_at: -1 }`
- `{ human_queue_tag: 1 }`

### 7.2 `decision_logs`
Append-only audit trail per agent step/decision:
```json
{
  "log_id": "LOG-0001",
  "session_id": "SES-20261228-VISIT-006",
  "run_id": "run-demo-001",
  "visit_id": "VISIT-006",
  "waitlist_id": null,
  "customer_id": "CUST-006",
  "agent_name": "decision_agent",
  "event_type": "human_handoff_triggered",
  "requires_human": true,
  "human_queue_tag": "safety_hazard",
  "urgency": "urgent",
  "reason": "Escalated immediately to human support due to reported burning smell safety hazard.",
  "payload": {},
  "created_at": "2026-12-27T11:30:06Z"
}
```
Allowed `agent_name` values: `calling_agent` | `detail_agent` | `rag_agent` | `decision_agent` | `human_handoff` | `supervisor`.

Recommended indexes:
- `{ log_id: 1 }` unique
- `{ session_id: 1, created_at: 1 }`
- `{ requires_human: 1, created_at: -1 }`

### 7.3 Required MongoDB Demo Query (`db/mongo/queries.js`)
Must include:
1. One `findOne` showing a saved `call_sessions` document.
2. One query finding all cases sent to a human:
   ```javascript
   db.call_sessions.find(
     { requires_human: true },
     { session_id: 1, visit_id: 1, customer_id: 1, test_case_id: 1, urgency: 1, human_queue_tag: 1, "decision.reason": 1, created_at: 1 }
   ).sort({ created_at: -1 });
   ```
3. Equivalent query on `decision_logs` filtered by `{ requires_human: true }`.

---

## 8. Canonical JSON Schemas

### 8.1 `ExtractedVisitDetails` (Detail Agent & Fine-Tuning Target)
```json
{
  "language_detected": "en | hi | hinglish",
  "intent_override": "none | cancel | reschedule | dnd",
  "appliance_type": "string | null",
  "appliance_problem": "string | null",
  "address_landmark": "string | null",
  "preferred_slot_raw": "string | null",
  "preferred_slot_code": "MORNING_1 | MORNING_2 | AFTERNOON | EVENING | null",
  "slot_is_ambiguous": false,
  "urgency_level": "normal | high | urgent",
  "safety_hazard": false,
  "safety_keywords_detected": [],
  "customer_question": "string | null",
  "do_not_call": false,
  "needs_clarification": false,
  "missing_fields": [],
  "confidence": 0.92,
  "notes": "string | null"
}
```
Validation rules:
- `confidence` is a float in `[0.0, 1.0]`.
- `missing_fields` contains subset of `["appliance_type", "appliance_problem", "address_landmark", "preferred_slot_code"]`.
- If `slot_is_ambiguous` is `true`, `preferred_slot_code` MUST be `null` (do NOT guess `"after lunch, maybe"`).
- If `do_not_call` is `true`, `intent_override` MUST be `"dnd"`.
- If `safety_hazard` is `true`, `urgency_level` MUST be `"urgent"`.

### 8.2 `AgentDecision` (Decision Agent Output)
```json
{
  "visit_id": "VISIT-001 | null",
  "waitlist_id": "WL-001 | null",
  "customer_id": "CUST-001",
  "action": "confirm | reschedule | cancel | assign_waitlist | human_handoff | no_answer_followup | dnd_close",
  "schedule_status": "confirmed | rescheduled | waitlist_assigned | cancelled | human_handoff | no_answer | dnd_opted_out",
  "technician_id": "TECH-01 | null",
  "slot_code": "MORNING_1 | MORNING_2 | AFTERNOON | EVENING | null",
  "urgency": "normal | high | urgent",
  "requires_human": false,
  "human_queue_tag": "safety_hazard | ambiguous_time | unknown_pricing | slot_full | max_retries | no_answer | contradiction_check | rag_unavailable | dnd_review | null",
  "reason": "One-line reason for this decision.",
  "alternative_slots": ["AFTERNOON", "EVENING"]
}
```

---

## 9. Expected Fine-Tuning JSONL Format (`data/finetuning_samples.jsonl`)

- **Exactly 10 lines**, one valid JSON object per line (UTF-8, no trailing commas, no markdown fences).
- Pure chat-completion fine-tuning format so it works directly with standard trainers:
```json
{"messages":[{"role":"system","content":"Extract Shramii repair visit details from the customer's Hindi, English, or Hinglish message into the ExtractedVisitDetails JSON schema. Never guess ambiguous time slots. Flag safety hazards as urgent and opt-outs as dnd."},{"role":"user","content":"..."},{"role":"assistant","content":"{\"language_detected\":\"en\",...}"}]}
```
- The `assistant.content` string MUST parse cleanly with `json.loads()` and validate against `ExtractedVisitDetails` (§8.1).
- Recommended coverage across the 10 examples:
  - Mix of **English** (4), **Hindi Devanagari** (3), and **Hinglish** (3).
  - Include normal confirm with full details, reschedule with specific slot, contradiction (`"Pressed 1, actually I will not be home"`), ambiguous slot (`"after lunch, maybe"`), burning smell safety hazard, unknown repair cost question, `"Do not call me again"` / Hindi DND equivalent, missing landmark/slot case, and urgent water leakage / sparking examples.

---

## 10. Expected FAQ & Price List Format (`data/faq_and_prices.md`)

`src/shramii/rag/` will split `data/faq_and_prices.md` by `##` H2 section headings into retrieval chunks. Follow this structure:

```markdown
# Shramii Home Appliance Repair — FAQ & Service Fee List

> Mock data for demonstration purposes only.

## Service Hours and Time Slots
...clear prose or bullet facts including slot codes/timings...

## Inspection and Visit Charges
- Standard inspection/visit charge: INR 299 (AC: INR 399), waived if repair is approved.
- Exact repair and spare-part costs are NOT listed here; they require on-site diagnosis.

## Rescheduling and Cancellation Policy
...

## Warranty and Spare Parts
...

## Supported Appliances
...

## Safety Guidance (Urgent Hazards)
...burning smell, smoke, sparks, electric shock, gas leak -> switch off power/unplug if safe, keep away, human specialist will call immediately...

## Do Not Call / Opt-Out Policy
...

## Booking Confirmation FAQ
...
```

**Critical rule for Test Case 7 (`"How much will the repair cost?"`):**
- Include **visit/inspection charges only** (and clearly state that repair quotes/component prices like compressor, PCB, motor, magnetron replacement are **not** available in the FAQ and must be escalated to a human specialist).
- Do **NOT** invent fixed repair cost tables for specific faults.

---

## 11. The 8 Mandatory Test Cases Reference

| ID | Behaviour | Expected Handling |
|---|---|---|
| `TC-01` | Presses `7` | Save `invalid_key` (`dtmf_key="7"`); polite reprompt; escalate to human (`max_retries`) after `MAX_DTMF_RETRIES`. |
| `TC-02` | Does not answer | Save `no_answer` (`dtmf_key=null`); polite SMS/callback note; escalate (`no_answer`) after `MAX_NO_ANSWER_RETRIES`. |
| `TC-03` | Presses `1`, then `"Actually, I will not be home"` | Save initial confirm then detect `intent_override="cancel"`; override to `cancelled`, free slot, promote highest-priority eligible waitlist customer. |
| `TC-04` | `"Come sometime after lunch, maybe"` | Set `preferred_slot_code=null`, `slot_is_ambiguous=true`, `needs_clarification=true`; do NOT guess slot; route to `human_handoff` (`ambiguous_time`). |
| `TC-05` | Asks for a slot that is already full (`MORNING_1` or `MORNING_2`) | Detect no available technician via live availability check + DB unique constraint protection; offer open `alternative_slots` (`AFTERNOON`, `EVENING`) or route to `human_handoff` (`slot_full`) without double-booking. |
| `TC-06` | Reports a burning smell from the appliance | Set `safety_hazard=true`, `urgency_level="urgent"`; emit immediate safety instruction; route straight to `human_handoff` (`safety_hazard`); never schedule as routine. |
| `TC-07` | Asks `"How much will the repair cost?"` (unknown) | RAG lookup returns no exact repair cost quote; explicitly say the agent cannot confirm exact repair cost; pass to `human_handoff` (`unknown_pricing`). |
| `TC-08` | Says `"Do not call me again"` | Set `do_not_call=true`, `intent_override="dnd"`; persist `customers.do_not_call=TRUE` in Postgres; stop further outreach immediately; reply politely; log `dnd_opted_out`. |
