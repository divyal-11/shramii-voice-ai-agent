# Shramii Agent Flow Diagram

Derived directly from the compiled LangGraph `StateGraph` (`shramii mermaid`).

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
