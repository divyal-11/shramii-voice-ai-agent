-- Shramii AI Repair Visit Coordinator - Demo SQL Queries

-- 1. REQUIRED DEMO QUERY: Tomorrow's schedule ordered by technician and slot start time.
SELECT
    COALESCE(t.technician_id, 'UNASSIGNED')   AS technician_id,
    COALESCE(t.full_name, 'Unassigned Queue') AS technician_name,
    COALESCE(fs.slot_code, '-')               AS slot_code,
    COALESCE(ts.display_label, 'Unassigned')  AS slot_window,
    c.full_name                               AS customer_name,
    COALESCE(v.appliance_type, w.appliance_type) AS appliance,
    COALESCE(fs.visit_id, fs.waitlist_id)     AS ref_id,
    fs.source_type,
    fs.schedule_status,
    fs.urgency,
    fs.human_queue_tag,
    fs.reason
FROM final_schedule fs
JOIN customers c        ON c.customer_id = fs.customer_id
LEFT JOIN technicians t ON t.technician_id = fs.technician_id
LEFT JOIN time_slots ts ON ts.slot_code = fs.slot_code
LEFT JOIN visits v      ON v.visit_id = fs.visit_id
LEFT JOIN waiting_list w ON w.waitlist_id = fs.waitlist_id
WHERE fs.visit_date = CURRENT_DATE + 1
  AND fs.is_current = TRUE
ORDER BY
    (fs.technician_id IS NULL),
    t.technician_id,
    ts.sort_order NULLS LAST,
    fs.schedule_id;

-- 2. Cases escalated to a human coordinator (urgent cases first).
SELECT
    COALESCE(fs.visit_id, fs.waitlist_id) AS ref_id,
    c.full_name                           AS customer_name,
    fs.urgency,
    fs.human_queue_tag,
    fs.reason
FROM final_schedule fs
JOIN customers c ON c.customer_id = fs.customer_id
WHERE fs.visit_date = CURRENT_DATE + 1
  AND fs.is_current = TRUE
  AND fs.schedule_status = 'human_handoff'
ORDER BY
    CASE fs.urgency WHEN 'urgent' THEN 1 WHEN 'high' THEN 2 ELSE 3 END,
    fs.created_at DESC;

-- 3. Saved call responses including wrong keys (e.g., '7'), no_answer, and DND.
SELECT
    visit_id,
    attempt_number,
    dtmf_key,
    outcome,
    customer_reply,
    agent_reply
FROM call_responses
ORDER BY created_at DESC, attempt_number ASC
LIMIT 25;

-- 4. DOUBLE-BOOKING PROTECTION TEST (intentionally commented out so script runs cleanly).
-- Running this INSERT when TECH-03 already has an active MORNING_1 booking raises:
--   ERROR: duplicate key value violates unique constraint "ux_final_schedule_tech_slot_active"
/*
INSERT INTO final_schedule (
    run_id, is_current, visit_date, technician_id, slot_code,
    visit_id, customer_id, schedule_status, source_type, urgency, reason
) VALUES (
    'dup-test', TRUE, CURRENT_DATE + 1, 'TECH-03', 'MORNING_1',
    'VISIT-005', 'CUST-005', 'rescheduled', 'existing_visit', 'normal',
    'Should be rejected by ux_final_schedule_tech_slot_active.'
);
*/
