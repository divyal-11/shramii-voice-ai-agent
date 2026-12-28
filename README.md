# Shramii | Repair Visit Coordinator

**AI/ML internship assignment · [Divyal Surse](https://github.com/divyal-11)**

A repair company has **10 visits booked for tomorrow, 3 technicians and 4 customers on a waiting list**. A missed confirmation can send a technician to an empty home. Shramii simulates the confirmation calls, collects repair details in English, Hindi or Hinglish, and builds a schedule with a reason for each decision.

The prototype runs in a terminal with mock data. Key presses and typed replies simulate a phone call. Human handoffs are saved for review. The application places no calls and sends no SMS messages.

## Review the submission

| Evidence | What to inspect |
|---|---|
| [Three-minute demo video](https://drive.google.com/drive/folders/1hYa4HTzzDdOtPrtncj1gmjtEJA1M1pfk?usp=sharing) · [Script](docs/demo_guide.md) | Live walkthrough of all 8 cases, Postgres, MongoDB, LangSmith, PDF, and tests |
| [Agent flow](docs/flow_diagram.md) · [One-page integration design](docs/integration_design.pdf) | Internal routing and proposed booking platform integration |
| [Successful LangSmith trace](https://aws.smith.langchain.com/public/1233a4f6-eda9-46ca-b1b8-362a170d7aac/r) | Follow a Hindi confirmation through extraction and scheduling |
| [Failed LangSmith trace](https://aws.smith.langchain.com/public/6331023a-d892-43b2-a3f8-3ac37b00ce9d/r) | Inspect the error from an intentionally invalid Groq model ID |
| [Scenario results](docs/test_case_results.md) · [Raw JSON](docs/test_case_results.json) | Eight required cases and two successful confirmations |
| [10 training examples](data/finetuning_samples.jsonl) · [FAQ and prices](data/faq_and_prices.md) | Structured extraction targets and the source of customer-facing answers |

## Run a first simulation

Use Git and Python 3.11 or later. These commands use Windows PowerShell. The default installation supports in-memory simulation without Docker or API keys. Run commands from the repository root so the CLI finds the FAQ.

```powershell
git clone https://github.com/divyal-11/shramii-voice-ai-agent.git
Set-Location shramii-voice-ai-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\shramii.exe --check-contract
.\.venv\Scripts\shramii.exe run-cases --include-happy
```

The table shows each case, booking outcome, assigned technician and slot, review tag and reason. The batch runs the full-slot case first, while all three morning reservations are occupied. It displays results in case order.

To play the customer, run the following command. Press `1` to confirm, `2` to cancel or `3` to reschedule. A blank keypad response simulates no answer.

```powershell
.\.venv\Scripts\shramii.exe simulate --visit-id VISIT-010
```

### Follow one Hindi confirmation

For `VISIT-010`, press `1` and paste the reply from the [scripted scenarios](src/shramii/test_scenarios.py).

> हाँ, मेरा फ्रिज का दरवाज़ा ठीक से बंद नहीं होता, एचएसआर सेक्टर 2 पार्क के पास घर है, शाम 4 बजे से 6 बजे ठीक है।

The customer reports a refrigerator door that will not close and accepts 4–6 PM. These selected fields come from the [saved Groq run](docs/test_case_results.json), case `HP-HI`. Offline extraction uses rules, so wording can differ.

```json
{
  "language_detected": "hi",
  "appliance_type": "Refrigerator",
  "appliance_problem": "फ्रिज का दरवाज़ा ठीक से बंद नहीं होता",
  "address_landmark": "Near HSR Sector 2 Park",
  "preferred_slot_code": "EVENING",
  "safety_hazard": false
}
```

The decision agent checked availability and confirmed `TECH-03` for `EVENING`. The distinction matters in TC-05, where the requested slot is full.

## Run with databases, Groq and LangSmith

Storage, model use and tracing are independent. `--live` writes to PostgreSQL and MongoDB. `--use-llm` enables Groq through LangChain. LangSmith tracing follows the environment settings, including for in-memory runs.

### 1. Configure the environment

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit the local `.env` using the [configuration template](.env.example). Keep credentials out of Git and screen recordings.

| Setting | Purpose |
|---|---|
| `GROQ_API_KEY`, `GROQ_MODEL` | Create a [Groq key](https://console.groq.com/keys) for model calls. The configured model is `openai/gpt-oss-120b`. |
| `LANGSMITH_API_KEY`, `LANGSMITH_TRACING` | Use a [LangSmith key](https://smith.langchain.com/) and set tracing to `true` to capture runs. Set it to `false` to disable trace uploads. |
| `POSTGRES_PORT`, `POSTGRES_DB` | Host port `5434`, database `shramii`. A nonempty `POSTGRES_DSN` overrides the component settings. |
| `MONGO_URI`, `MONGO_DB_NAME` | Use the URI below for your MongoDB option. The database is `shramii_agent`. |
| `TIMEZONE`, `SCHEDULE_DATE` | Leave the date blank for tomorrow in `Asia/Kolkata`. The SQL seed uses `CURRENT_DATE + 1`. |

### 2. Start the databases

Start Docker Desktop with Compose enabled. Choose one setup.

| MongoDB setup | Command | `MONGO_URI` |
|---|---|---|
| Both databases in Docker | `docker compose --profile with-mongo up -d --wait` | `mongodb://localhost:27018` |
| Existing local MongoDB service | `docker compose up -d --wait` | `mongodb://localhost:27017` |

Both options start PostgreSQL 16. The [Compose configuration](docker-compose.yml) loads the [schema](db/postgres/schema.sql) and [seed](db/postgres/seed.sql) on the first start with an empty volume. Restarting a container keeps the previous schedule.

### 3. Run the batch and inspect traces

```powershell
# Persist the ten simulated calls and export a separate results file.
.\.venv\Scripts\shramii.exe run-cases --live --use-llm --include-happy --json-out demo-results.json

# Generate a successful trace and an intentionally failed trace using mock bookings.
.\.venv\Scripts\shramii.exe demo-traces
```

Omit `--use-llm` to exercise the databases without Groq. Omit `--live` for in-memory storage. `demo-traces` requires both API keys and tracing enabled. Its strict failure path exposes the model error in LangSmith. Ordinary calls route persistent extraction failures to a human.

**Reset only a dedicated demo database.** To repeat the original scenarios or refresh stale dates, add `--reset-db` to the live batch. It truncates and reseeds the PostgreSQL demo tables, including call responses and schedule history. MongoDB retains earlier sessions. Use the batch `run_id` to isolate one recording.

## How the application works

```mermaid
flowchart TD
    A[Booked visit] --> B[Calling agent]
    B -->|Confirm or reschedule| C[Detail agent]
    B -->|Cancel, opt out or retries exhausted| E[Decision agent]
    C -->|Customer question| D[FAQ and price lookup]
    C -->|Details or urgent report| E
    D --> E
    E -->|Review required| F[Human handoff]
    E -->|Decision ready| G[Save outcome]
    F --> G
    G --> H[(PostgreSQL)]
    G --> I[(MongoDB)]
```

[LangGraph](src/shramii/graph/workflow.py) passes a typed `CallGraphState` between nodes. Conditional edges select the next step. The [interactive CLI](src/shramii/cli.py) collects clarification turns and FAQ answers before the final graph run, preserving one record per keypad attempt.

| Component | Responsibility |
|---|---|
| [Calling agent](src/shramii/agents/calling_agent.py) | Checks opt-outs, acknowledges each menu choice and records invalid keys and unanswered attempts. Both retry counters default to two attempts. |
| [Detail agent](src/shramii/agents/detail_agent.py) | Uses LangChain prompts and Groq structured output, or offline rules, to extract the fault, landmark, time, intent and urgency. [Pydantic models](src/shramii/schemas.py) validate the fields. |
| [FAQ retrieval](src/shramii/rag/faq_rag.py) | Splits the FAQ by heading, ranks sections with BM25 and bilingual terms, and supplies retrieved text to the model when enabled. Unsupported questions go to a human. |
| [Decision agent](src/shramii/agents/decision_agent.py) | Applies Python scheduling rules to active assignments, technician capacity and waiting customers. Returns the action, reason and any review tag. |

The mock price list specifies **₹399 for an AC inspection** and **₹299 for other listed appliances**. An inspection fee cannot establish the total repair cost. The system escalates that question. Optional multilingual embeddings can supplement BM25 with `.\.venv\Scripts\python.exe -m pip install -e ".[dense]"`. First use may download model weights.

### Scheduling rules

- Each technician can take four visits. The windows are 9–11 AM, 11 AM–1 PM, 2–4 PM and 4–6 PM. The seed occupies 10 of 12 positions.
- A compatible waiting customer can take a released slot. Lower priority numbers come first, with waiting-list ID breaking ties. The agent skips opt-outs and incompatible time preferences.
- For TC-03, the demo treats an unqualified statement of unavailability after confirmation as cancellation. An explicit rescheduling request instead requires a new time. This is a prototype policy that a booking platform could change.
- A safety report triggers urgent review. A simultaneous opt-out is also saved. A full slot produces alternatives for review without displacing the current occupant.

## Database evidence

[PostgreSQL](src/shramii/db/postgres.py) owns customers, technicians, slots, visits, waiting-list entries, call responses and the final schedule. These records share keys and need consistent updates. A partial unique index prevents two active assignments for the same technician, date and slot. A savepoint lets a failed waitlist promotion roll back while preserving the cancellation.

Run this query in the `shramii` database to show tomorrow’s assigned visits by technician. The [full SQL demo](db/postgres/queries.sql) also shows unassigned outcomes, handoffs and call attempts.

```sql
SELECT t.full_name AS technician, ts.display_label AS time_window,
       COALESCE(fs.visit_id, fs.waitlist_id) AS booking,
       fs.schedule_status, fs.reason
FROM final_schedule AS fs
JOIN technicians AS t USING (technician_id)
JOIN time_slots AS ts USING (slot_code)
WHERE fs.visit_date = CURRENT_DATE + 1
  AND fs.is_current
  AND fs.schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')
ORDER BY t.technician_id, ts.sort_order;
```

[MongoDB](src/shramii/db/mongo.py) stores variable-length transcripts, nested extraction results, FAQ lookups and decisions in `call_sessions`, with separate `decision_logs` for individual events. The shared run and visit IDs connect these documents to PostgreSQL. The stores do not share a transaction.

In `mongosh`, select the batch you just ran. The first query shows one complete Hindi session. The second lists cases sent to a human. See the [MongoDB queries](db/mongo/queries.js) and [sample document](db/mongo/seed_sample.json).

```javascript
const sessions = db.getSiblingDB("shramii_agent").call_sessions
const batch = sessions.findOne({test_case_id: "HP-HI"}, {run_id: 1}, {sort: {_id: -1}}).run_id
sessions.findOne({run_id: batch, test_case_id: "HP-HI"}, {_id: 0})
sessions.find(
  {run_id: batch, requires_human: true},
  {_id: 0, visit_id: 1, urgency: 1, human_queue_tag: 1, "decision.reason": 1}
)
```

## Tests and recorded outcomes

The [saved batch](docs/test_case_results.md) includes two confirmed visits, one waitlist assignment, six handoffs, one cancellation and one opt-out. The waitlist assignment is an additional schedule row.

| Case | Customer action | Recorded result |
|---|---|---|
| TC-01 | Presses `7` twice | Both attempts saved. Human review after the retry limit. |
| TC-02 | Does not answer | Both attempts saved and callback requested. |
| TC-03 | Confirms, then says “Actually, I will not be home” | Visit cancelled. `WL-001` takes `TECH-03`’s 9–11 AM slot. |
| TC-04 | Says “Come sometime after lunch, maybe” | No exact time assumed. Routed for clarification. |
| TC-05 | Requests a full morning slot | Alternatives returned for review. Existing reservations remain in place. |
| TC-06 | Reports a burning smell | Urgent safety handoff. |
| TC-07 | Asks for an unknown repair total | No quote invented. Routed to pricing support. |
| TC-08 | Says “Do not call me again” | Opt-out saved and future automated calls suppressed. |

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts="" -q
.\.venv\Scripts\shramii.exe mermaid
```

The [automated suite](tests/) passed **63 tests**, including follow-up conversations, conflict handling and schema validation. These tests run locally. The recorded database and model outputs are separate evidence.

## Training data and integration design

The [JSONL file](data/finetuning_samples.jsonl) pairs 10 English, Hindi and Hinglish customer messages with expected `ExtractedVisitDetails` outputs. Each line contains a `messages` array with system, user and assistant roles. The tests parse the assistant content as JSON and validate the schema. No model training was performed.

The [one-page design](docs/integration_design.pdf) proposes booking APIs, signed telephony webhooks, database ownership, event deduplication and failure recovery. The prototype simulates those interactions locally. A real deployment would need a phone provider and a staffed support queue. Offline extraction depends on recognized phrases, so unfamiliar wording can require manual review.

For implementation details, start with [the CLI](src/shramii/cli.py), [configuration](src/shramii/config.py), [model and tracing setup](src/shramii/llm.py), [mock scenarios](src/shramii/test_scenarios.py) and [the data contract](docs/CONTRACT.md).
