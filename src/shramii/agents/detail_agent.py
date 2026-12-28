"""Task 2: Bilingual (Hindi / English / Hinglish) Detail Extraction Agent with safety/policy guardrails."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.prompts import ChatPromptTemplate

from shramii.schemas import (
    ExtractedVisitDetails,
    IntentOverride,
    LanguageCode,
    SlotCode,
    UrgencyLevel,
)

DETAIL_SYSTEM_PROMPT = """You are the Detail Extraction Agent for Shramii Home Appliance Repair.
Extract structured details from a customer's reply (English, Hindi in Devanagari, or Hinglish) into the ExtractedVisitDetails JSON schema.

Canonical time slot codes:
- MORNING_1: 09:00-11:00 (9 AM to 11 AM)
- MORNING_2: 11:00-13:00 (11 AM to 1 PM)
- AFTERNOON: 14:00-16:00 (2 PM to 4 PM)
- EVENING: 16:00-18:00 (4 PM to 6 PM)

Strict rules:
1. If the time preference is vague or uncertain (e.g. "sometime after lunch, maybe", "shayad shaam ko", "दोपहर के बाद कभी"), set slot_is_ambiguous=true, preferred_slot_code=null, and needs_clarification=true. NEVER guess a slot code.
2. If the customer reports burning smell, smoke, sparks, shock, short circuit, fire, flame, melted wire, or gas leak (in Hindi, Hinglish, or English), set safety_hazard=true, urgency_level="urgent", and list matched terms in safety_keywords_detected.
3. If the customer asks not to be called again (DND/opt-out), set do_not_call=true and intent_override="dnd".
4. If the initial DTMF choice was 1 (confirm) but the customer now says they will not be home or want to cancel, set intent_override="cancel".
5. If the customer asks a question (e.g. "How much will the repair cost?"), copy it verbatim into customer_question.
6. Set missing_fields to any of ["appliance_type", "appliance_problem", "address_landmark", "preferred_slot_code"] that remain unknown after reading both the message and known visit context.
7. Detect language_detected accurately: "hi" for Devanagari Hindi, "hinglish" for Romanized Hindi mixed with English, or "en" for English.
8. Always set confidence to a realistic float in [0.0, 1.0] (e.g., 0.92 for clear replies, 0.70 for partial/ambiguous replies); never leave it at 0.0.
9. If the message is only a question (e.g., "How much is an AC inspection?"), copy it into customer_question and leave appliance_problem as null — NEVER put a question into appliance_problem.
"""

DETAIL_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", DETAIL_SYSTEM_PROMPT),
        (
            "human",
            "Known visit context:\n"
            "- Call outcome: {call_outcome}\n"
            "- Appliance on booking: {appliance_type}\n"
            "- Original slot: {original_slot_code}\n"
            "- Known landmark: {address_landmark}\n\n"
            "Customer message:\n{customer_message}",
        ),
    ]
)

# --- Deterministic safety, DND, ambiguity, contradiction, and language guardrails ---
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_HINGLISH_MARKERS = re.compile(
    r"\b(mera|meri|mere|nahi|nhi|kal|subah|dopahar|dopaher|shaam|sham|ghar|baje|ke|ka|ki|hai|hain|hoon|raha|rahi|karo|mat|dobara|kitna|kitne|kharcha|paise|paisa|jal|jalne|dhua|chingari|shayad|kabhi|aao|aana|bhej|bhejo|paas|mandir|chowk|gali|wala|wali)\b",
    re.IGNORECASE,
)

_SAFETY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("burning smell", r"burning\s+smell|smell\s+of\s+burning|burn(?:ing)?\s+odou?r"),
    ("smoke", r"\bsmoke\b|\bsmoking\b|\bdhua\b|धुआं|धुआँ"),
    ("spark", r"\bspark(?:s|ing)?\b|\bchingari\b|चिंगारी"),
    ("short circuit", r"short\s*-?\s*circuit|शॉर्ट\s*सर्किट"),
    ("electric shock", r"electric\s+shock|\bshock\b|current\s+lag|करंट"),
    ("fire", r"\bfire\b|\bflames?\b|aag\s+lag|आग"),
    ("gas leak", r"gas\s+leak|गैस\s+लीक"),
    ("melted wire", r"melt(?:ed|ing)\s+wire|wire\s+burn"),
    ("jalne ki smell", r"jalne\s+ki\s+(smell|badboo|gandh)|jal\s+raha|जलने\s+की\s+गंध|जल\s+रहा"),
)

_DND_PATTERNS = re.compile(
    r"("
    r"do\s+not\s+call(?:\s+me)?\s+again"
    r"|don'?t\s+call(?:\s+me)?\s+again"
    r"|stop\s+calling|never\s+call|remove\s+my\s+number|unsubscribe|opt\s*out"
    r"|\b(?:do\s+not|don'?t)\s+call\b(?!\s+(?:me\s+)?(?:before|after|until|till|between|at|in|during|today|tomorrow|tonight|right\s+now|on|this|next|for)\b)"
    r"|call\s+mat\s+(?:karo|karna|kariye|kijiye)|dobara\s+call\s+mat|phone\s+mat\s+(?:karo|karna|kariye|kijiye)"
    r"|कॉल\s+मत\s+(?:कर|कीज)|दोबारा\s+कॉल\s+(?:न|मत)|मुझे\s+कॉल\s+मत\s+(?:कर|कीज)|फ़ोन\s+मत\s+(?:कर|कीज)"
    r")",
    re.IGNORECASE,
)

_NEGATION_PREFIX = re.compile(
    r"(?:\b(?:no|not|without|zero|don'?t|do\s+not|never|nahi|nhi|mat|koi)\b|नहीं|मत)\s*(?:\w+\s+){0,2}$",
    re.IGNORECASE,
)

_RESCHEDULE_EXPLICIT_PATTERNS = re.compile(
    r"("
    r"\breschedule\b|\bmove\s+(?:it|the\s+visit|my\s+visit|appointment)\b"
    r"|\bshift\s+(?:it|the\s+visit|my\s+visit|appointment)\b"
    r"|\bchange\s+(?:the\s+)?(?:time|slot|date|appointment|visit)\b"
    r"|\banother\s+(?:day|time|slot)\b"
    r"|reschedule\s+kar|slot\s+badal|time\s+badal|baad\s+mein\s+aao"
    r"|समय\s+बदल|बाद\s+में\s+आना"
    r")",
    re.IGNORECASE,
)

_CONTRADICTION_CANCEL_PATTERNS = re.compile(
    r"("
    r"actually,?\s*i\s*(?:will|won'?t|'ll)?\s*(?:not|n't)\s+be\s+(?:home|at\s+home|available)"
    r"|i\s+(?:will\s+not|won'?t|am\s+not)\s+(?:be\s+)?(?:home|at\s+home|available)"
    r"|cancel\s+(?:it|this|the|my)?\s*(?:visit|appointment|booking|slot|tomorrow)?"
    r"|not\s+at\s+home"
    r"|ghar\s+pe\s+nahi|ghar\s+par\s+nahi|nahi\s+rahunga|nahi\s+rahungi|cancel\s+kar"
    r"|घर\s+पर\s+नहीं|रद्द\s+कर"
    r")",
    re.IGNORECASE,
)

_AMBIGUOUS_TIME_PATTERNS = re.compile(
    r"("
    r"\bmaybe\b|\bsometime\b|\bperhaps\b|\bprobably\b|\banytime\b"
    r"|after\s+lunch\b|post\s+lunch\b|around\s+afternoon\b|later\s+tomorrow\b"
    r"|\bshayad\b|kabhi\s+bhi|dekh\s+lenge|dopahar\s+ke\s+baad\s+kabhi"
    r"|शायद|दोपहर\s+के\s+बाद\s+कभी|कभी\s+भी"
    r")",
    re.IGNORECASE,
)

_SLOT_EXACT_PATTERNS: tuple[tuple[SlotCode, str], ...] = (
    (
        SlotCode.MORNING_1,
        r"\bmorning_1\b|\b9(?::\d{2})?\s*(?:am)?\s*(?:-|to|se)\s*11(?::\d{2})?\s*(?:am)?\b|\b(?:9|10)(?::\d{2})?\s*am\b|\b(?:9|10)\s*baje\b|सुबह\s*(?:9|10)\s*बजे",
    ),
    (
        SlotCode.MORNING_2,
        r"\bmorning_2\b|\b11(?::\d{2})?\s*(?:am)?\s*(?:-|to|se)\s*(?:1|13)(?::\d{2})?\s*(?:pm)?\b|\b11(?::\d{2})?\s*am\b|\b12(?::\d{2})?\s*pm\b|\b(?:11|12)\s*baje\b|सुबह\s*11\s*बजे",
    ),
    (
        SlotCode.AFTERNOON,
        r"\bafternoon\b|\b(?:2|14)(?::\d{2})?\s*(?:pm)?\s*(?:-|to|se)\s*(?:4|16)(?::\d{2})?\s*(?:pm)?\b|\b(?:2|3)(?::\d{2})?\s*pm\b|\b(?:2|3)\s*baje\b|दोपहर\s*(?:2|3)\s*बजे",
    ),
    (
        SlotCode.EVENING,
        r"\bevening\b|\b(?:4|16)(?::\d{2})?\s*(?:pm)?\s*(?:-|to|se)\s*(?:6|18)(?::\d{2})?\s*(?:pm)?\b|\b(?:4|5)(?::\d{2})?\s*pm\b|\b(?:4|5)\s*baje\b|\bshaam\b|शाम\s*(?:4|5)\s*बजे",
    ),
)

_QUESTION_PATTERNS = re.compile(
    r"(\?|how\s+much|what\s+is\s+the\s+(?:cost|price|charge|fee|warranty|rate)|repair\s+(?:cost|price|rate|estimate|quote)|kitna|kitne|kharcha|rate\s+kya|कितना|कितने)",
    re.IGNORECASE,
)

_APPLIANCE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("AC", r"\bac\b|air\s*conditioner|एसी"),
    ("Refrigerator", r"\bfridge\b|refrigerator|फ्रिज"),
    ("Washing Machine", r"washing\s*machine|washer|वॉशिंग\s*मशीन"),
    ("Microwave", r"microwave|oven|माइक्रोवेव"),
    ("RO Purifier", r"\bro\b|water\s*purifier|आरओ"),
    ("Geyser", r"geyser|water\s*heater|गीज़र|गीजर"),
)


def detect_language(text: str) -> LanguageCode:
    if _DEVANAGARI_RE.search(text):
        return LanguageCode.HI
    if _HINGLISH_MARKERS.search(text):
        return LanguageCode.HINGLISH
    return LanguageCode.EN


def _negated(text: str, start: int) -> bool:
    # Negation stops at a contrast or clause boundary ("no smoke but sparks").
    clause = re.split(r"[,.;!?।\n]|\b(?:but|however|yet|lekin|magar)\b|लेकिन|परंतु|मगर",
                      text[:start], flags=re.IGNORECASE)[-1]
    return bool(_NEGATION_PREFIX.search(clause))


def _has_unnegated_match(pattern: re.Pattern[str] | str, text: str) -> bool:
    compiled = re.compile(pattern, re.IGNORECASE) if isinstance(pattern, str) else pattern
    for m in compiled.finditer(text):
        if not _negated(text, m.start()):
            return True
    return False


def is_dnd_request(text: str | None) -> bool:
    if not text:
        return False
    return bool(_DND_PATTERNS.search(text))


def has_safety_hazard(text: str | None) -> bool:
    """Public helper for checking unnegated safety hazards across agents."""
    if not text:
        return False
    return bool(_detect_safety_keywords(text))


def _detect_safety_keywords(text: str) -> list[str]:
    hits: list[str] = []
    for label, pattern in _SAFETY_KEYWORDS:
        if _has_unnegated_match(pattern, text):
            hits.append(label)
    return hits


def _slot_request(text: str) -> tuple[SlotCode | None, bool]:
    # Scan left to right. Consume a full range so its end isn't a second request.
    normalized = re.sub(r"(?<=\d)\s*से\s*(?=\d)", " to ", text)
    for clause in reversed(re.split(r"[.!?।\n]+", normalized)):
        if _AMBIGUOUS_TIME_PATTERNS.search(clause):
            return None, True
        matches = sorted(
            (m.start(), -m.end(), code)
            for code, pattern in _SLOT_EXACT_PATTERNS
            for m in re.finditer(pattern, clause, re.IGNORECASE)
        )
        chosen = None
        end = 0
        for start, neg_end, code in matches:
            if start < end:
                continue
            end = -neg_end
            if _negated(clause, start) or re.match(
                r"\s+(?:is\s+)?(?:not possible|unavailable|doesn't work)", clause[end:], re.I
            ):
                continue
            chosen = code
        if chosen or matches:
            return chosen, chosen is None
    return None, False


def _latest_intent(text: str, slot: SlotCode | None) -> IntentOverride:
    explicit = [
        (m.start(), intent)
        for pattern, intent in (
            (_RESCHEDULE_EXPLICIT_PATTERNS, IntentOverride.RESCHEDULE),
            (re.compile(r"\bcancel\b|रद्द\s+कर", re.I), IntentOverride.CANCEL),
        )
        for m in pattern.finditer(text)
        if not _negated(text, m.start())
    ]
    if explicit:
        return max(explicit, key=lambda pair: pair[0])[1]
    if _has_unnegated_match(_CONTRADICTION_CANCEL_PATTERNS, text):
        return IntentOverride.RESCHEDULE if slot else IntentOverride.CANCEL
    return IntentOverride.NONE


_PROBLEM_HINT_PATTERNS = re.compile(
    r"\b(not\s+cooling|not\s+working|not\s+heating|not\s+spinning|leak(?:ing|s)?|drip(?:ping)?|"
    r"noise|noisy|broken|smell|smoke|spark(?:s|ing)?|shock|block(?:ed)?|clog(?:ged)?|trip(?:ping)?|"
    r"frost|seal|flow|drain|service|issue|problem|fault|error|power|heat(?:ing)?|kharab|kharaab|"
    r"jal(?:ne)?|dhua|chingari)\b|लीक|खराब|आवाज़|गंध|धुआं|चिंगारी|बंद|जाम",
    re.IGNORECASE,
)


def _heuristic_extract(
    text: str,
    *,
    fallback_appliance: str | None,
    fallback_landmark: str | None,
) -> ExtractedVisitDetails:
    """Offline fallback extraction used in unit tests when no LLM is passed."""
    language = detect_language(text)
    safety_hits = _detect_safety_keywords(text)
    is_dnd = is_dnd_request(text)
    exact_slot, is_ambiguous = _slot_request(text)
    intent = _latest_intent(text, exact_slot)

    appliance = fallback_appliance
    for label, pattern in _APPLIANCE_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            appliance = label
            break

    if is_dnd:
        intent = IntentOverride.DND
    elif intent == IntentOverride.NONE and (exact_slot or is_ambiguous):
        intent = IntentOverride.RESCHEDULE

    question = text.strip() if _QUESTION_PATTERNS.search(text) else None
    is_question_only = bool(question) and not _PROBLEM_HINT_PATTERNS.search(text)

    landmark = fallback_landmark
    lm_match = re.search(r"\b(?:near|opposite|opp\.?|behind|paas)\s+([A-Za-z0-9\s,'-]{3,45})", text, re.IGNORECASE)
    if lm_match:
        landmark = lm_match.group(0).strip(" .,")

    problem_text = None if (not text.strip() or is_question_only or is_dnd) else text.strip()

    missing: list[str] = []
    if not appliance:
        missing.append("appliance_type")
    if not problem_text:
        missing.append("appliance_problem")
    if not landmark:
        missing.append("address_landmark")
    if exact_slot is None:
        missing.append("preferred_slot_code")

    return ExtractedVisitDetails(
        language_detected=language,
        intent_override=intent,
        appliance_type=appliance,
        appliance_problem=problem_text,
        address_landmark=landmark,
        preferred_slot_raw=text.strip() if (is_ambiguous or exact_slot) else None,
        preferred_slot_code=exact_slot,
        slot_is_ambiguous=is_ambiguous,
        urgency_level=UrgencyLevel.URGENT if safety_hits else UrgencyLevel.NORMAL,
        safety_hazard=bool(safety_hits),
        safety_keywords_detected=safety_hits,
        customer_question=question,
        do_not_call=is_dnd,
        needs_clarification=is_ambiguous,
        missing_fields=missing,  # type: ignore[arg-type]
        confidence=0.82 if text.strip() else 0.5,
        notes="Extracted via deterministic heuristic fallback.",
    )


def apply_policy_guardrails(
    details: ExtractedVisitDetails,
    raw_text: str,
    *,
    call_outcome: str,
    known_appliance: str | None = None,
    known_landmark: str | None = None,
) -> ExtractedVisitDetails:
    """Enforce deterministic safety, DND, ambiguity, contradiction, and schema invariants."""
    data = details.model_dump()

    if _DEVANAGARI_RE.search(raw_text):
        data["language_detected"] = LanguageCode.HI
    elif data["language_detected"] == LanguageCode.EN and _HINGLISH_MARKERS.search(raw_text):
        data["language_detected"] = LanguageCode.HINGLISH

    # Fill known context when customer omitted repeated info.
    if not data.get("appliance_type") and known_appliance:
        data["appliance_type"] = known_appliance
    if not data.get("address_landmark") and known_landmark:
        data["address_landmark"] = known_landmark

    # Safety hazard override (TC-06)
    safety_hits = sorted(
        set(data.get("safety_keywords_detected") or []).union(_detect_safety_keywords(raw_text))
    )
    if safety_hits or data.get("safety_hazard"):
        data["safety_hazard"] = True
        data["safety_keywords_detected"] = safety_hits or ["safety hazard"]
        data["urgency_level"] = UrgencyLevel.URGENT

    # DND opt-out override (TC-08)
    temporary = re.search(
        r"\b(?:do\s+not|don'?t)\s+call(?:\s+me)?\s+(?:before|after|until|till|between|at|in|during|today|tomorrow|tonight|right\s+now|on|this|next|for)\b",
        raw_text, re.I,
    )
    if temporary and not is_dnd_request(raw_text):
        data["do_not_call"] = False
        if data["intent_override"] == IntentOverride.DND:
            data["intent_override"] = IntentOverride.NONE
    if data.get("do_not_call") or is_dnd_request(raw_text):
        data["do_not_call"] = True
        data["intent_override"] = IntentOverride.DND

    slot, ambiguous = _slot_request(raw_text)
    intent = _latest_intent(raw_text, slot)
    if not data["do_not_call"] and intent != IntentOverride.NONE:
        data["intent_override"] = intent
    if ambiguous:
        data["slot_is_ambiguous"] = True
        data["preferred_slot_raw"] = data.get("preferred_slot_raw") or raw_text.strip()
    elif slot and ("\n" in raw_text or not data.get("preferred_slot_code")
                   or re.search(r"\bfrom\b.*\bto\b|not possible|से\s*\d+\s*बजे", raw_text, re.I)):
        data["preferred_slot_code"] = slot
        data["slot_is_ambiguous"] = False
        data["needs_clarification"] = False

    # Keep consistency invariant if LLM returned slot_is_ambiguous=True + a guessed slot
    if data.get("slot_is_ambiguous"):
        data["preferred_slot_code"] = None
        data["needs_clarification"] = True

    # Ensure explicit questions are never dropped before RAG runs (TC-07)
    if not data.get("customer_question") and _QUESTION_PATTERNS.search(raw_text):
        data["customer_question"] = raw_text.strip()

    # Normalize missing_fields strictly
    missing: list[str] = []
    if not data.get("appliance_type"):
        missing.append("appliance_type")
    if not data.get("appliance_problem"):
        missing.append("appliance_problem")
    if not data.get("address_landmark"):
        missing.append("address_landmark")
    if not data.get("preferred_slot_code"):
        missing.append("preferred_slot_code")
    data["missing_fields"] = missing

    return ExtractedVisitDetails.model_validate(data)


def run_detail_agent(
    state: dict[str, Any],
    *,
    llm: Any | None = None,
    strict_llm: bool = False,
    max_llm_retries: int = 1,
) -> dict[str, Any]:
    """Extract structured JSON details from Hindi/English/Hinglish free text."""
    visit_id = state["visit_id"]
    customer_id = state["customer_id"]
    run_id = state.get("run_id", "run-local")
    session_id = state.get("session_id", f"SES-{visit_id}")
    call_outcome = state.get("call_outcome", "confirmed")
    raw_text = (state.get("free_text_reply") or "").strip()
    known_appliance = state.get("appliance_type")
    known_landmark = state.get("address_landmark")
    original_slot = state.get("original_slot_code")

    transcript: list[dict[str, Any]] = list(state.get("transcript", []))
    decision_logs: list[dict[str, Any]] = list(state.get("decision_logs", []))

    now_iso = datetime.now(timezone.utc).isoformat()
    if state.get("interactive_turns"):
        for turn in state["interactive_turns"]:
            transcript.append({**turn, "turn": len(transcript) + 1})
    elif raw_text and not any(
        turn["role"] == "customer" and turn["message"] == raw_text for turn in transcript
    ):
        transcript.append(
            {
                "turn": len(transcript) + 1,
                "role": "customer",
                "message": raw_text,
                "dtmf_key": None,
                "timestamp": now_iso,
            }
        )

    llm_error: str | None = None
    if not raw_text:
        is_reschedule_without_slot = call_outcome == "reschedule_requested"
        extracted = ExtractedVisitDetails(
            language_detected=LanguageCode(state.get("preferred_language", "en")),
            intent_override=IntentOverride.NONE,
            appliance_type=known_appliance,
            appliance_problem=state.get("reported_issue"),
            address_landmark=known_landmark,
            preferred_slot_raw="no new slot provided" if is_reschedule_without_slot else None,
            preferred_slot_code=SlotCode(original_slot) if call_outcome == "confirmed" and original_slot else None,
            needs_clarification=is_reschedule_without_slot,
            missing_fields=[
                f
                for f, val in [
                    ("appliance_type", known_appliance),
                    ("appliance_problem", state.get("reported_issue")),
                    ("address_landmark", known_landmark),
                    ("preferred_slot_code", original_slot if call_outcome == "confirmed" else None),
                ]
                if not val
            ],  # type: ignore[arg-type]
            confidence=0.95 if call_outcome == "confirmed" else 0.5,
            notes=(
                "Customer pressed 3 to reschedule but provided no preferred slot."
                if is_reschedule_without_slot
                else "No follow-up free text provided; carried over booking context."
            ),
        )
    elif llm is not None:
        raw_extracted: Any = None
        last_exc: Exception | None = None
        attempts = 1 if strict_llm else max(1, max_llm_retries + 1)
        for _ in range(attempts):
            try:
                structured_llm = llm.with_structured_output(ExtractedVisitDetails)
                chain = DETAIL_PROMPT | structured_llm
                raw_extracted = chain.invoke(
                    {
                        "call_outcome": call_outcome,
                        "appliance_type": known_appliance or "Unknown",
                        "original_slot_code": original_slot or "Unknown",
                        "address_landmark": known_landmark or "Not provided",
                        "customer_message": raw_text,
                    }
                )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if strict_llm:
                    raise
        if last_exc is not None:
            # Graceful LLM outage recovery (Bug 2): preserve transcript, apply deterministic
            # safety/DND guardrails, and escalate to human instead of crashing before persistence.
            llm_error = f"{type(last_exc).__name__}: {last_exc}"
            fallback = _heuristic_extract(
                raw_text,
                fallback_appliance=known_appliance,
                fallback_landmark=known_landmark,
            )
            extracted = apply_policy_guardrails(
                fallback.model_copy(
                    update={
                        "needs_clarification": True,
                        "confidence": 0.0,
                        "notes": f"LLM extraction failed after {attempts} attempt(s): {llm_error}",
                    }
                ),
                raw_text,
                call_outcome=call_outcome,
                known_appliance=known_appliance,
                known_landmark=known_landmark,
            )
        else:
            if isinstance(raw_extracted, ExtractedVisitDetails):
                extracted = raw_extracted
            else:
                extracted = ExtractedVisitDetails.model_validate(raw_extracted)
            extracted = apply_policy_guardrails(
                extracted,
                raw_text,
                call_outcome=call_outcome,
                known_appliance=known_appliance,
                known_landmark=known_landmark,
            )
    elif strict_llm:
        raise RuntimeError("strict_llm=True requires a configured ChatGroq LLM instance.")
    else:
        extracted = apply_policy_guardrails(
            _heuristic_extract(
                raw_text,
                fallback_appliance=known_appliance,
                fallback_landmark=known_landmark,
            ),
            raw_text,
            call_outcome=call_outcome,
            known_appliance=known_appliance,
            known_landmark=known_landmark,
        )

    event = "details_extracted"
    tag = None
    requires_human = False
    if extracted.safety_hazard:
        event = "safety_hazard_detected"
        tag = "safety_hazard"
        requires_human = True
    elif llm_error:
        event = "llm_extraction_failed"
        tag = "llm_failure"
        requires_human = True
    elif extracted.do_not_call:
        event = "dnd_detected"
    elif extracted.slot_is_ambiguous:
        event = "ambiguous_slot_detected"
        tag = "ambiguous_time"
        requires_human = True
    elif call_outcome == "confirmed" and extracted.intent_override == IntentOverride.CANCEL:
        event = "intent_contradiction_detected"

    decision_logs.append(
        {
            "log_id": f"LOG-{session_id}-{len(decision_logs) + 1:03d}",
            "session_id": session_id,
            "run_id": run_id,
            "visit_id": visit_id,
            "waitlist_id": None,
            "customer_id": customer_id,
            "agent_name": "detail_agent",
            "event_type": event,
            "requires_human": requires_human,
            "human_queue_tag": tag,
            "urgency": extracted.urgency_level.value,
            "reason": (
                f"LLM extraction failed ({llm_error}); preserved transcript and routed to human."
                if llm_error
                else f"Extracted structured visit details in '{extracted.language_detected.value}' (confidence={extracted.confidence:.2f})."
            ),
            "payload": extracted.model_dump(mode="json"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    return {
        "extracted_details": extracted.model_dump(mode="json"),
        "urgency": extracted.urgency_level.value,
        "transcript": transcript,
        "decision_logs": decision_logs,
        "error": llm_error,
    }
