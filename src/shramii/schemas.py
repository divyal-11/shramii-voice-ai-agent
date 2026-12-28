"""Canonical Pydantic v2 schemas and LangGraph state matching docs/CONTRACT.md."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, model_validator


class SlotCode(str, Enum):
    MORNING_1 = "MORNING_1"
    MORNING_2 = "MORNING_2"
    AFTERNOON = "AFTERNOON"
    EVENING = "EVENING"


SLOT_LABELS: dict[SlotCode, str] = {
    SlotCode.MORNING_1: "9:00 AM - 11:00 AM",
    SlotCode.MORNING_2: "11:00 AM - 1:00 PM",
    SlotCode.AFTERNOON: "2:00 PM - 4:00 PM",
    SlotCode.EVENING: "4:00 PM - 6:00 PM",
}


class LanguageCode(str, Enum):
    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"


class VisitStatus(str, Enum):
    BOOKED = "booked"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"
    HUMAN_HANDOFF = "human_handoff"
    NO_ANSWER = "no_answer"
    DND_OPTED_OUT = "dnd_opted_out"


class WaitlistStatus(str, Enum):
    WAITING = "waiting"
    ASSIGNED = "assigned"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    HUMAN_HANDOFF = "human_handoff"


class CallOutcome(str, Enum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    INVALID_KEY = "invalid_key"
    NO_ANSWER = "no_answer"
    DND_OPTED_OUT = "dnd_opted_out"


class ScheduleStatus(str, Enum):
    CONFIRMED = "confirmed"
    RESCHEDULED = "rescheduled"
    WAITLIST_ASSIGNED = "waitlist_assigned"
    CANCELLED = "cancelled"
    HUMAN_HANDOFF = "human_handoff"
    NO_ANSWER = "no_answer"
    DND_OPTED_OUT = "dnd_opted_out"


ACTIVE_SCHEDULE_STATUSES: frozenset[ScheduleStatus] = frozenset(
    {
        ScheduleStatus.CONFIRMED,
        ScheduleStatus.RESCHEDULED,
        ScheduleStatus.WAITLIST_ASSIGNED,
    }
)


class IntentOverride(str, Enum):
    NONE = "none"
    CANCEL = "cancel"
    RESCHEDULE = "reschedule"
    DND = "dnd"


class UrgencyLevel(str, Enum):
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class DecisionAction(str, Enum):
    CONFIRM = "confirm"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"
    ASSIGN_WAITLIST = "assign_waitlist"
    HUMAN_HANDOFF = "human_handoff"
    NO_ANSWER_FOLLOWUP = "no_answer_followup"
    DND_CLOSE = "dnd_close"


class HumanQueueTag(str, Enum):
    SAFETY_HAZARD = "safety_hazard"
    AMBIGUOUS_TIME = "ambiguous_time"
    UNKNOWN_PRICING = "unknown_pricing"
    SLOT_FULL = "slot_full"
    MAX_RETRIES = "max_retries"
    NO_ANSWER = "no_answer"
    CONTRADICTION_CHECK = "contradiction_check"
    RAG_UNAVAILABLE = "rag_unavailable"
    LLM_FAILURE = "llm_failure"
    DND_REVIEW = "dnd_review"


ExtractableField = Literal[
    "appliance_type",
    "appliance_problem",
    "address_landmark",
    "preferred_slot_code",
]


class ExtractedVisitDetails(BaseModel):
    """Structured output produced by the Detail Agent and fine-tuning JSONL target."""

    language_detected: LanguageCode = LanguageCode.EN
    intent_override: IntentOverride = IntentOverride.NONE
    appliance_type: str | None = None
    appliance_problem: str | None = None
    address_landmark: str | None = None
    preferred_slot_raw: str | None = None
    preferred_slot_code: SlotCode | None = None
    slot_is_ambiguous: bool = False
    urgency_level: UrgencyLevel = UrgencyLevel.NORMAL
    safety_hazard: bool = False
    safety_keywords_detected: list[str] = Field(default_factory=list)
    customer_question: str | None = None
    do_not_call: bool = False
    needs_clarification: bool = False
    missing_fields: list[ExtractableField] = Field(default_factory=list)
    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Extraction confidence between 0.0 and 1.0 (e.g. 0.90-0.98 for clear replies, 0.50-0.75 for ambiguous/partial replies).",
    )
    notes: str | None = None

    @model_validator(mode="after")
    def enforce_contract_invariants(self) -> ExtractedVisitDetails:
        if self.slot_is_ambiguous and self.preferred_slot_code is not None:
            raise ValueError(
                "preferred_slot_code must be null when slot_is_ambiguous is true"
            )
        if self.do_not_call and self.intent_override != IntentOverride.DND:
            raise ValueError("intent_override must be 'dnd' when do_not_call is true")
        if self.safety_hazard and self.urgency_level != UrgencyLevel.URGENT:
            raise ValueError("urgency_level must be 'urgent' when safety_hazard is true")
        return self


class AgentDecision(BaseModel):
    """Authoritative output produced by the Decision Agent."""

    visit_id: str | None = None
    waitlist_id: str | None = None
    customer_id: str
    action: DecisionAction
    schedule_status: ScheduleStatus
    technician_id: str | None = None
    slot_code: SlotCode | None = None
    urgency: UrgencyLevel = UrgencyLevel.NORMAL
    requires_human: bool = False
    human_queue_tag: HumanQueueTag | None = None
    reason: str = Field(..., min_length=1)
    alternative_slots: list[SlotCode] = Field(default_factory=list)

    @model_validator(mode="after")
    def enforce_decision_invariants(self) -> AgentDecision:
        if (self.visit_id is None) == (self.waitlist_id is None):
            raise ValueError("Exactly one of visit_id or waitlist_id must be provided")
        if self.schedule_status in ACTIVE_SCHEDULE_STATUSES:
            if not self.technician_id or not self.slot_code:
                raise ValueError(
                    "technician_id and slot_code are required for active schedule statuses"
                )
        return self


class RAGLookupResult(BaseModel):
    """Outcome of a single FAQ/price-list RAG query."""

    query: str
    matched: bool
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)
    answer: str
    escalated: bool = False


class TranscriptTurn(BaseModel):
    """One turn in a saved MongoDB call transcript."""

    turn: int = Field(..., ge=1)
    role: Literal["agent", "customer", "system"]
    message: str
    dtmf_key: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CallSessionDocument(BaseModel):
    """MongoDB document schema for collection `call_sessions`."""

    session_id: str
    run_id: str
    visit_id: str | None = None
    customer_id: str
    test_case_id: str | None = None
    channel: Literal["text_sim", "voice_sim", "telephony"] = "text_sim"
    language_detected: LanguageCode = LanguageCode.EN
    transcript: list[TranscriptTurn] = Field(default_factory=list)
    extracted_details: ExtractedVisitDetails | None = None
    rag_lookups: list[RAGLookupResult] = Field(default_factory=list)
    decision: AgentDecision | None = None
    requires_human: bool = False
    human_queue_tag: HumanQueueTag | None = None
    urgency: UrgencyLevel = UrgencyLevel.NORMAL
    langsmith_run_id: str | None = None
    status: Literal["completed", "failed", "escalated"] = "completed"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


AgentName = Literal[
    "calling_agent",
    "detail_agent",
    "rag_agent",
    "decision_agent",
    "human_handoff",
    "supervisor",
]


class DecisionLogDocument(BaseModel):
    """MongoDB document schema for collection `decision_logs`."""

    log_id: str
    session_id: str
    run_id: str
    visit_id: str | None = None
    waitlist_id: str | None = None
    customer_id: str
    agent_name: AgentName
    event_type: str
    requires_human: bool = False
    human_queue_tag: HumanQueueTag | None = None
    urgency: UrgencyLevel = UrgencyLevel.NORMAL
    reason: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CallGraphState(TypedDict, total=False):
    """Shared state flowing through the LangGraph 3-agent workflow."""

    run_id: str
    session_id: str
    test_case_id: str | None
    visit_id: str
    customer_id: str
    customer_name: str
    preferred_language: str
    visit_date: str
    original_slot_code: str
    assigned_technician_id: str | None
    appliance_type: str
    reported_issue: str | None
    address_landmark: str | None
    do_not_call_existing: bool

    # Simulated inputs
    dtmf_inputs: list[str | None]
    free_text_reply: str | None
    interactive_turns: list[dict[str, Any]]

    # Calling agent state
    attempt_number: int
    call_outcome: str
    calling_reply: str
    retry_exhausted: bool

    # Detail agent state
    extracted_details: dict[str, Any] | None

    # RAG agent state
    rag_lookups: list[dict[str, Any]]
    rag_answer: str | None
    rag_escalated: bool

    # Decision & handoff state
    decision: dict[str, Any] | None
    waitlist_promotion: dict[str, Any] | None
    requires_human: bool
    human_queue_tag: str | None
    urgency: str
    status: str

    # Observability & persistence buffers
    call_records: list[dict[str, Any]]
    transcript: list[dict[str, Any]]
    decision_logs: list[dict[str, Any]]
    langsmith_run_id: str | None
    error: str | None
