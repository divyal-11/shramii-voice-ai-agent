-- Shramii AI Repair Visit Coordinator - PostgreSQL Schema
-- Matches docs/CONTRACT.md v1.0. Mock data only.

CREATE TABLE IF NOT EXISTS time_slots (
    slot_code     TEXT PRIMARY KEY CHECK (slot_code IN ('MORNING_1', 'MORNING_2', 'AFTERNOON', 'EVENING')),
    start_time    TIME NOT NULL,
    end_time      TIME NOT NULL CHECK (end_time > start_time),
    display_label TEXT NOT NULL,
    sort_order    INT  NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id        TEXT PRIMARY KEY,
    full_name          TEXT NOT NULL,
    phone              TEXT NOT NULL UNIQUE,
    preferred_language TEXT NOT NULL DEFAULT 'en'
                       CHECK (preferred_language IN ('en', 'hi', 'hinglish')),
    address_line       TEXT NOT NULL,
    address_landmark   TEXT,
    city               TEXT NOT NULL DEFAULT 'Bengaluru',
    do_not_call        BOOLEAN NOT NULL DEFAULT FALSE,
    do_not_call_reason TEXT,
    do_not_call_at     TIMESTAMPTZ,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS technicians (
    technician_id    TEXT PRIMARY KEY,
    full_name        TEXT NOT NULL,
    phone            TEXT NOT NULL UNIQUE,
    specializations  TEXT[] NOT NULL DEFAULT '{}',
    service_zone     TEXT NOT NULL,
    max_daily_visits INT NOT NULL DEFAULT 4 CHECK (max_daily_visits BETWEEN 1 AND 8),
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS visits (
    visit_id               TEXT PRIMARY KEY,
    customer_id            TEXT NOT NULL REFERENCES customers(customer_id),
    assigned_technician_id TEXT NULL REFERENCES technicians(technician_id),
    visit_date             DATE NOT NULL,
    original_slot_code     TEXT NOT NULL REFERENCES time_slots(slot_code),
    appliance_type         TEXT NOT NULL,
    reported_issue         TEXT,
    address_landmark       TEXT,
    visit_status           TEXT NOT NULL DEFAULT 'booked'
                           CHECK (visit_status IN (
                               'booked', 'confirmed', 'cancelled', 'rescheduled',
                               'human_handoff', 'no_answer', 'dnd_opted_out'
                           )),
    priority               TEXT NOT NULL DEFAULT 'normal'
                           CHECK (priority IN ('normal', 'high', 'urgent')),
    source_ref             TEXT,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Prevent double-booking active original visits for the same technician/date/slot.
CREATE UNIQUE INDEX IF NOT EXISTS ux_visits_tech_slot_active
ON visits (assigned_technician_id, visit_date, original_slot_code)
WHERE assigned_technician_id IS NOT NULL
  AND visit_status IN ('booked', 'confirmed');

CREATE TABLE IF NOT EXISTS waiting_list (
    waitlist_id         TEXT PRIMARY KEY,
    customer_id         TEXT NOT NULL REFERENCES customers(customer_id),
    requested_date      DATE NOT NULL,
    preferred_slot_code TEXT NULL REFERENCES time_slots(slot_code),
    appliance_type      TEXT NOT NULL,
    reported_issue      TEXT,
    address_landmark    TEXT,
    priority            INT NOT NULL DEFAULT 3 CHECK (priority BETWEEN 1 AND 5),
    waitlist_status     TEXT NOT NULL DEFAULT 'waiting'
                        CHECK (waitlist_status IN ('waiting', 'assigned', 'expired', 'cancelled', 'human_handoff')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS call_responses (
    response_id      BIGSERIAL PRIMARY KEY,
    run_id           TEXT NOT NULL,
    visit_id         TEXT NULL REFERENCES visits(visit_id),
    customer_id      TEXT NOT NULL REFERENCES customers(customer_id),
    attempt_number   INT NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    dtmf_key         TEXT,
    outcome          TEXT NOT NULL
                     CHECK (outcome IN (
                         'confirmed', 'cancelled', 'reschedule_requested',
                         'invalid_key', 'no_answer', 'dnd_opted_out'
                     )),
    prompt_sent      TEXT NOT NULL,
    customer_reply   TEXT,
    agent_reply      TEXT NOT NULL,
    mongo_session_id TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_call_responses_visit_run
ON call_responses (visit_id, run_id, attempt_number);

CREATE TABLE IF NOT EXISTS final_schedule (
    schedule_id     BIGSERIAL PRIMARY KEY,
    run_id          TEXT NOT NULL,
    is_current      BOOLEAN NOT NULL DEFAULT TRUE,
    visit_date      DATE NOT NULL,
    technician_id   TEXT NULL REFERENCES technicians(technician_id),
    slot_code       TEXT NULL REFERENCES time_slots(slot_code),
    visit_id        TEXT NULL REFERENCES visits(visit_id),
    waitlist_id     TEXT NULL REFERENCES waiting_list(waitlist_id),
    customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
    schedule_status TEXT NOT NULL
                    CHECK (schedule_status IN (
                        'confirmed', 'rescheduled', 'waitlist_assigned',
                        'cancelled', 'human_handoff', 'no_answer', 'dnd_opted_out'
                    )),
    source_type     TEXT NOT NULL CHECK (source_type IN ('existing_visit', 'waitlist')),
    urgency         TEXT NOT NULL DEFAULT 'normal'
                    CHECK (urgency IN ('normal', 'high', 'urgent')),
    reason          TEXT NOT NULL,
    human_queue_tag TEXT NULL
                    CHECK (human_queue_tag IS NULL OR human_queue_tag IN (
                        'safety_hazard', 'ambiguous_time', 'unknown_pricing',
                        'slot_full', 'max_retries', 'no_answer',
                        'contradiction_check', 'rag_unavailable', 'llm_failure', 'dnd_review'
                    )),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_final_schedule_source_xor
        CHECK (num_nonnulls(visit_id, waitlist_id) = 1),

    CONSTRAINT chk_final_schedule_assignment_required
        CHECK (
            (schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')
                AND technician_id IS NOT NULL AND slot_code IS NOT NULL)
            OR
            (schedule_status IN ('cancelled', 'human_handoff', 'no_answer', 'dnd_opted_out'))
        ),

    CONSTRAINT chk_final_schedule_source_type
        CHECK (
            (source_type = 'existing_visit' AND visit_id IS NOT NULL)
            OR (source_type = 'waitlist' AND waitlist_id IS NOT NULL)
        )
);

-- HARD DOUBLE-BOOKING PREVENTION: same technician cannot be booked twice in same date+slot.
CREATE UNIQUE INDEX IF NOT EXISTS ux_final_schedule_tech_slot_active
ON final_schedule (technician_id, visit_date, slot_code)
WHERE is_current = TRUE
  AND schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned');

-- One current schedule record per existing visit.
CREATE UNIQUE INDEX IF NOT EXISTS ux_final_schedule_visit_current
ON final_schedule (visit_id)
WHERE is_current = TRUE AND visit_id IS NOT NULL;

-- Waitlist customer cannot be assigned twice concurrently.
CREATE UNIQUE INDEX IF NOT EXISTS ux_final_schedule_waitlist_active
ON final_schedule (waitlist_id)
WHERE is_current = TRUE
  AND waitlist_id IS NOT NULL
  AND schedule_status = 'waitlist_assigned';
