# Shramii | Three-minute demo and technical review

**Recording plan** · Eight scenes · About 330 spoken words · Aim for 115–120 words per minute, with short pauses for screen changes.

## Before recording

1. Use the [README setup](../README.md#run-with-databases-groq-and-langsmith) and a dedicated mock database. Keep credentials and the contents of `.env` off screen.
2. Capture the batch and test commands below in advance. The first command **clears and reseeds PostgreSQL demo tables**. MongoDB keeps previous sessions. Save the terminal output and note the batch `run_id`. Cut the wait for model responses from the video.
3. Open the [flow diagram](flow_diagram.md), [saved results](test_case_results.md), [PostgreSQL schema](../db/postgres/schema.sql) and [README database queries](../README.md#database-evidence). Run both database examples. Keep the SQL result and MongoDB documents open. Use the same batch throughout.
4. Open the [successful trace](https://aws.smith.langchain.com/public/1233a4f6-eda9-46ca-b1b8-362a170d7aac/r), [failed trace](https://aws.smith.langchain.com/public/6331023a-d892-43b2-a3f8-3ac37b00ce9d/r), [integration PDF](integration_design.pdf) and [training data](../data/finetuning_samples.jsonl) in separate tabs. Zoom in on the fields you will point to.

```powershell
.\.venv\Scripts\shramii.exe run-cases --live --reset-db --use-llm --include-happy --json-out demo-results.json
.\.venv\Scripts\python.exe -m pytest -o addopts="" -q
```

The script follows the [recorded batch](test_case_results.json). If a fresh model run differs, use the result visible on your screen. Read only the quoted paragraphs.

## Narration and screen cues

### 0:00–0:17 · The problem

**Show** the README title, then the three agents in the diagram.

> Hi, I’m Divyal. A technician can lose hours travelling to a home where nobody’s available. I built Shramii to confirm tomorrow’s repair visits and fill cancelled appointments. This demo uses ten mock bookings, three technicians and four waiting customers.

### 0:17–0:38 · The call

**Show** the batch command, then its completed table. Point to TC-01, TC-02 and TC-08.

> I’m simulating phone calls with text. Customers press one to confirm, two to cancel or three to reschedule. LangGraph uses that response to choose the next step. Here you can see a wrong key, an unanswered call and a request to stop future calls.

### 0:38–1:03 · Hindi input to JSON

**Show** the MongoDB `HP-HI` session for `VISIT-010`. Expand `transcript`, then `extracted_details` and `decision`.

> Let’s follow one call. This customer says, “मेरा फ्रिज का दरवाज़ा ठीक से बंद नहीं होता.” Their fridge door won’t close properly. They also give a landmark and ask for four to six in the evening. LangChain sends the reply to Groq, and Pydantic validates the extracted fields. The scheduler checks availability and confirms technician three.

### 1:03–1:27 · A customer changes their mind

**Show** TC-03 and TC-03+WL in the results table. Then point to `ux_final_schedule_tech_slot_active` in the SQL schema.

> Here, the customer presses one, then says they won’t be home. For this demo, I treat that as a cancellation. The first eligible waiting customer, W L zero zero one, gets the opening. PostgreSQL enforces a unique combination of technician, date and time slot for active assignments.

### 1:27–1:48 · The resulting schedule

**Show** the SQL query and its output. Point to `TECH-03` in the morning and evening. Then show TC-04 and TC-05.

> This query lists tomorrow’s work in time order for each technician. Technician three now has the waiting customer in the morning and the fridge repair in the evening. A vague time goes to a coordinator, and a full slot produces alternatives for review.

### 1:48–2:13 · When a human takes over

**Show** the [price list](../data/faq_and_prices.md), then the MongoDB `requires_human` query and results. Highlight `unknown_pricing` and `safety_hazard`.

> Suppose a customer asks what the repair will cost. The agent searches the FAQ and price list. We know an AC inspection costs 399 rupees, but the final repair price depends on the diagnosis. The agent passes that question to a person. This MongoDB query also shows a burning smell flagged for urgent review.

### 2:13–2:36 · Debugging with LangSmith

**Show** the Hindi confirmation trace. Switch to the failed trace and highlight the model error.

> In LangSmith, I can follow the successful Hindi call through the graph and inspect what the model returned. For the second trace, I deliberately used an invalid model ID so you can see exactly where the call failed. In normal operation, persistent extraction failures go to human review.

### 2:36–3:00 · Integration and proof

**Show** the PDF diagram, one JSONL example and the passing test summary. Hold the last frame for two seconds.

> This one-page design shows how a booking platform could send visits through an API and receive call events through webhooks. I also prepared ten labelled examples for structured extraction. All sixty-three automated tests passed. The key design choice is that the model interprets customer language, while scheduling rules and database constraints control the booking.

## Technical review notes

| Likely question | Point to explain |
|---|---|
| Why use LangGraph? | One shared state carries the keypad choice, later intent, extracted fields and decision. A cancellation can skip detail collection. A customer question can trigger retrieval. |
| Why two databases? | PostgreSQL updates related booking records in one transaction. MongoDB stores variable-length conversations and nested audit data. The stores share IDs but have separate commits. |
| What happens if two customers want the same slot? | Availability is checked before booking. An active-slot unique index catches a race. A failed waitlist promotion rolls back to a savepoint so the original cancellation can still commit. |
| How does retrieval work? | BM25 ranks sections of the local FAQ. Optional multilingual embeddings add semantic similarity. With Groq enabled, retrieved passages provide the context for the answer. |
| Does valid JSON prove that the answer is correct? | Pydantic checks structure and field consistency. The application also checks ambiguity, opt-outs, hazards and live availability. |
| Why cancel in TC-03? | It is a stated demo policy. A production team could require a clarification before releasing the appointment. An explicit rescheduling request takes a different route. |
| What if an opt-out and a hazard occur together? | Save the opt-out and create an urgent internal handoff. Future automated calls are suppressed. |
| What remains simulated? | Keypad input, speech, SMS and operational handoff. The phone provider and external support integration are proposed in the PDF. |
