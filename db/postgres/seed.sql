-- Shramii AI Repair Visit Coordinator - Mock Seed Data
-- All names, phones, and addresses are MOCK DATA ONLY.
-- Uses CURRENT_DATE + 1 so tomorrow's schedule is always fresh.

BEGIN;

INSERT INTO time_slots (slot_code, start_time, end_time, display_label, sort_order) VALUES
    ('MORNING_1', '09:00:00', '11:00:00', '9:00 AM - 11:00 AM', 1),
    ('MORNING_2', '11:00:00', '13:00:00', '11:00 AM - 1:00 PM', 2),
    ('AFTERNOON', '14:00:00', '16:00:00', '2:00 PM - 4:00 PM',  3),
    ('EVENING',   '16:00:00', '18:00:00', '4:00 PM - 6:00 PM',  4)
ON CONFLICT (slot_code) DO NOTHING;

INSERT INTO technicians (technician_id, full_name, phone, specializations, service_zone, max_daily_visits, is_active) VALUES
    ('TECH-01', 'Rajesh Kumar', '+91-90000-00101', ARRAY['AC', 'Refrigerator', 'Microwave', 'Geyser'],                         'Indiranagar', 4, TRUE),
    ('TECH-02', 'Suresh Nair',  '+91-90000-00102', ARRAY['Washing Machine', 'Refrigerator', 'RO Purifier', 'AC'],             'Koramangala', 4, TRUE),
    ('TECH-03', 'Imran Sheikh', '+91-90000-00103', ARRAY['Microwave', 'RO Purifier', 'Geyser', 'Washing Machine', 'AC', 'Refrigerator'], 'HSR Layout', 4, TRUE)
ON CONFLICT (technician_id) DO NOTHING;

INSERT INTO customers (customer_id, full_name, phone, preferred_language, address_line, address_landmark, city, do_not_call) VALUES
    ('CUST-001', 'Amit Sharma',     '+91-90000-00001', 'en',       '14, 1st Cross Indiranagar',     'Near CMH Metro Station',      'Bengaluru', FALSE),
    ('CUST-002', 'Priya Verma',     '+91-90000-00002', 'hi',       '88, 6th Block Koramangala',     'Opposite Sony World Signal',  'Bengaluru', FALSE),
    ('CUST-003', 'Rohan Mehta',     '+91-90000-00003', 'en',       '21, Sector 3 HSR Layout',       'Behind BDA Complex HSR',      'Bengaluru', FALSE),
    ('CUST-004', 'Sneha Iyer',      '+91-90000-00004', 'en',       '52, 12th Main Indiranagar',     'Near 12th Main Indiranagar',  'Bengaluru', FALSE),
    ('CUST-005', 'Vikram Singh',    '+91-90000-00005', 'hinglish', '303, 7th Block Koramangala',    'Near Forum Mall Koramangala', 'Bengaluru', FALSE),
    ('CUST-006', 'Kavita Joshi',    '+91-90000-00006', 'en',       '9, Agara Main Road HSR',        'Near Agara Lake Gate',        'Bengaluru', FALSE),
    ('CUST-007', 'Deepak Gupta',    '+91-90000-00007', 'en',       '112, 4th Main Indiranagar',     'Opposite Indiranagar Club',   'Bengaluru', FALSE),
    ('CUST-008', 'Meera Nair',      '+91-90000-00008', 'en',       '45, 5th Block Koramangala',     'Near Jyoti Nivas College',    'Bengaluru', FALSE),
    ('CUST-009', 'Arjun Reddy',     '+91-90000-00009', 'en',       '7, Defence Colony Indiranagar', 'Near Defense Colony Park',    'Bengaluru', FALSE),
    ('CUST-010', 'Sunita Devi',     '+91-90000-00010', 'hi',       '64, Sector 2 HSR Layout',       'Near HSR Sector 2 Park',      'Bengaluru', FALSE),
    ('CUST-011', 'Neha Kapoor',     '+91-90000-00011', 'en',       '19, 27th Main HSR Layout',      'Near 27th Main HSR',          'Bengaluru', FALSE),
    ('CUST-012', 'Siddharth Rao',   '+91-90000-00012', 'hinglish', '205, 100 Feet Road Indiranagar','Near 100 Feet Road',          'Bengaluru', FALSE),
    ('CUST-013', 'Pooja Mishra',    '+91-90000-00013', 'hi',       '31, 4th Block Koramangala',     'Near Koramangala 4th Block',  'Bengaluru', FALSE),
    ('CUST-014', 'Karan Malhotra',  '+91-90000-00014', 'en',       '77, Ulsoor Road',               'Near Ulsoor Lake',            'Bengaluru', FALSE)
ON CONFLICT (customer_id) DO NOTHING;

-- 10 booked visits for tomorrow (CURRENT_DATE + 1):
--   MORNING_1: 3/3 FULL (TECH-01, TECH-02, TECH-03) -> supports TC-05 full-slot test
--   MORNING_2: 3/3 FULL (TECH-01, TECH-02, TECH-03)
--   AFTERNOON: 2/3 OPEN (TECH-01, TECH-02 booked; TECH-03 free)
--   EVENING:   2/3 OPEN (TECH-01, TECH-03 booked; TECH-02 free)
INSERT INTO visits (
    visit_id, customer_id, assigned_technician_id, visit_date, original_slot_code,
    appliance_type, reported_issue, address_landmark, visit_status, priority, source_ref
) VALUES
    ('VISIT-001', 'CUST-001', 'TECH-01', CURRENT_DATE + 1, 'MORNING_1', 'AC',              'Not cooling properly',           'Near CMH Metro Station',      'booked', 'normal', 'EXT-1001'),
    ('VISIT-002', 'CUST-002', 'TECH-02', CURRENT_DATE + 1, 'MORNING_1', 'Washing Machine', 'Drum making noise',              'Opposite Sony World Signal',  'booked', 'normal', 'EXT-1002'),
    ('VISIT-003', 'CUST-003', 'TECH-03', CURRENT_DATE + 1, 'MORNING_1', 'RO Purifier',     'Low water flow',                 'Behind BDA Complex HSR',      'booked', 'normal', 'EXT-1003'),
    ('VISIT-004', 'CUST-004', 'TECH-01', CURRENT_DATE + 1, 'MORNING_2', 'Refrigerator',    'Freezer frost build-up',         'Near 12th Main Indiranagar',  'booked', 'normal', 'EXT-1004'),
    ('VISIT-005', 'CUST-005', 'TECH-02', CURRENT_DATE + 1, 'MORNING_2', 'AC',              'Water dripping indoors',         'Near Forum Mall Koramangala', 'booked', 'normal', 'EXT-1005'),
    ('VISIT-006', 'CUST-006', 'TECH-03', CURRENT_DATE + 1, 'MORNING_2', 'Microwave',       'Heating issue reported earlier', 'Near Agara Lake Gate',        'booked', 'normal', 'EXT-1006'),
    ('VISIT-007', 'CUST-007', 'TECH-01', CURRENT_DATE + 1, 'AFTERNOON', 'Geyser',          'Takes too long to heat',         'Opposite Indiranagar Club',   'booked', 'normal', 'EXT-1007'),
    ('VISIT-008', 'CUST-008', 'TECH-02', CURRENT_DATE + 1, 'AFTERNOON', 'Washing Machine', 'Drain pipe blocked',             'Near Jyoti Nivas College',    'booked', 'normal', 'EXT-1008'),
    ('VISIT-009', 'CUST-009', 'TECH-01', CURRENT_DATE + 1, 'EVENING',   'AC',              'Annual service and gas check',   'Near Defense Colony Park',    'booked', 'normal', 'EXT-1009'),
    ('VISIT-010', 'CUST-010', 'TECH-03', CURRENT_DATE + 1, 'EVENING',   'Refrigerator',    'Door seal loose',                'Near HSR Sector 2 Park',      'booked', 'normal', 'EXT-1010')
ON CONFLICT (visit_id) DO NOTHING;

-- 4 waiting list customers for tomorrow (priority 1 = highest).
INSERT INTO waiting_list (
    waitlist_id, customer_id, requested_date, preferred_slot_code,
    appliance_type, reported_issue, address_landmark, priority, waitlist_status
) VALUES
    ('WL-001', 'CUST-011', CURRENT_DATE + 1, NULL,        'RO Purifier', 'Filter replacement due',     'Near 27th Main HSR',         1, 'waiting'),
    ('WL-002', 'CUST-012', CURRENT_DATE + 1, 'MORNING_1', 'AC',          'No power in outdoor unit',   'Near 100 Feet Road',         2, 'waiting'),
    ('WL-003', 'CUST-013', CURRENT_DATE + 1, 'AFTERNOON', 'Microwave',   'Turntable not spinning',     'Near Koramangala 4th Block', 3, 'waiting'),
    ('WL-004', 'CUST-014', CURRENT_DATE + 1, 'EVENING',   'Geyser',      'Thermostat trip issue',      'Near Ulsoor Lake',           4, 'waiting')
ON CONFLICT (waitlist_id) DO NOTHING;

COMMIT;
