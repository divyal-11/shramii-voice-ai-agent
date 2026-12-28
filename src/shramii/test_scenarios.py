"""Mock dataset & 8 mandatory assignment test scenarios aligned with docs/CONTRACT.md."""

from __future__ import annotations

from datetime import date
from typing import Any

# Fallback FAQ markdown used only in isolated unit tests when Codex's data/faq_and_prices.md is absent.
FALLBACK_MOCK_FAQ = """# Shramii Home Appliance Repair — FAQ & Service Fee List

> Mock data for demonstration purposes only.

## Service Hours and Time Slots
We operate daily across four 2-hour windows: MORNING_1 (9:00 AM - 11:00 AM), MORNING_2 (11:00 AM - 1:00 PM), AFTERNOON (2:00 PM - 4:00 PM), and EVENING (4:00 PM - 6:00 PM).

## Inspection and Visit Charges
- Standard inspection/visit charge: INR 299 (AC: INR 399), waived if the repair is approved.
- Exact repair and spare-part costs (such as compressor, PCB, motor, or magnetron) are NOT listed here; they require on-site diagnosis and will be quoted by a human specialist or technician.

## Rescheduling and Cancellation Policy
Customers can cancel or reschedule free of charge during the confirmation call. Freed slots are offered to waitlisted customers.

## Warranty and Spare Parts
Repairs carry a 30-day service warranty on labor and manufacturer warranty on genuine spare parts where applicable.

## Safety Guidance (Urgent Hazards)
If you notice a burning smell, smoke, sparks, electric shock, or gas leak, switch off and unplug the appliance immediately if safe, keep away, and wait for our urgent human safety specialist callback.

## Do Not Call / Opt-Out Policy
Tell us "Do not call me again" at any time to be permanently added to our Do-Not-Call list.
"""


def build_mock_seed(visit_date: date) -> dict[str, list[dict[str, Any]]]:
    """Build mock 3 technicians, 10 visits, and 4 waitlisted customers per docs/CONTRACT.md §4."""
    vdate = visit_date.isoformat()

    technicians = [
        {
            "technician_id": "TECH-01",
            "full_name": "Rajesh Kumar",
            "phone": "+91-90000-00101",
            "specializations": ["AC", "Refrigerator", "Microwave", "Geyser"],
            "service_zone": "Indiranagar",
            "max_daily_visits": 4,
            "is_active": True,
        },
        {
            "technician_id": "TECH-02",
            "full_name": "Suresh Nair",
            "phone": "+91-90000-00102",
            "specializations": ["Washing Machine", "Refrigerator", "RO Purifier", "AC"],
            "service_zone": "Koramangala",
            "max_daily_visits": 4,
            "is_active": True,
        },
        {
            "technician_id": "TECH-03",
            "full_name": "Imran Sheikh",
            "phone": "+91-90000-00103",
            "specializations": ["Microwave", "RO Purifier", "Geyser", "Washing Machine", "AC", "Refrigerator"],
            "service_zone": "HSR Layout",
            "max_daily_visits": 4,
            "is_active": True,
        },
    ]

    # Slot distribution: MORNING_1 (3/3 FULL), MORNING_2 (3/3 FULL), AFTERNOON (2/3), EVENING (2/3)
    visits = [
        {
            "visit_id": "VISIT-001",
            "customer_id": "CUST-001",
            "customer_name": "Amit Sharma",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-01",
            "visit_date": vdate,
            "original_slot_code": "MORNING_1",
            "appliance_type": "AC",
            "reported_issue": "Not cooling properly",
            "address_landmark": "Near CMH Metro Station",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-002",
            "customer_id": "CUST-002",
            "customer_name": "Priya Verma",
            "preferred_language": "hi",
            "assigned_technician_id": "TECH-02",
            "visit_date": vdate,
            "original_slot_code": "MORNING_1",
            "appliance_type": "Washing Machine",
            "reported_issue": "Drum making noise",
            "address_landmark": "Opposite Sony World Signal",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-003",
            "customer_id": "CUST-003",
            "customer_name": "Rohan Mehta",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-03",
            "visit_date": vdate,
            "original_slot_code": "MORNING_1",
            "appliance_type": "RO Purifier",
            "reported_issue": "Low water flow",
            "address_landmark": "Behind BDA Complex HSR",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-004",
            "customer_id": "CUST-004",
            "customer_name": "Sneha Iyer",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-01",
            "visit_date": vdate,
            "original_slot_code": "MORNING_2",
            "appliance_type": "Refrigerator",
            "reported_issue": "Freezer frost build-up",
            "address_landmark": "Near 12th Main Indiranagar",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-005",
            "customer_id": "CUST-005",
            "customer_name": "Vikram Singh",
            "preferred_language": "hinglish",
            "assigned_technician_id": "TECH-02",
            "visit_date": vdate,
            "original_slot_code": "MORNING_2",
            "appliance_type": "AC",
            "reported_issue": "Water dripping indoors",
            "address_landmark": "Near Forum Mall Koramangala",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-006",
            "customer_id": "CUST-006",
            "customer_name": "Kavita Joshi",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-03",
            "visit_date": vdate,
            "original_slot_code": "MORNING_2",
            "appliance_type": "Microwave",
            "reported_issue": "Heating issue reported earlier",
            "address_landmark": "Near Agara Lake Gate",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-007",
            "customer_id": "CUST-007",
            "customer_name": "Deepak Gupta",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-01",
            "visit_date": vdate,
            "original_slot_code": "AFTERNOON",
            "appliance_type": "Geyser",
            "reported_issue": "Takes too long to heat",
            "address_landmark": "Opposite Indiranagar Club",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-008",
            "customer_id": "CUST-008",
            "customer_name": "Meera Nair",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-02",
            "visit_date": vdate,
            "original_slot_code": "AFTERNOON",
            "appliance_type": "Washing Machine",
            "reported_issue": "Drain pipe blocked",
            "address_landmark": "Near Jyoti Nivas College",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-009",
            "customer_id": "CUST-009",
            "customer_name": "Arjun Reddy",
            "preferred_language": "en",
            "assigned_technician_id": "TECH-01",
            "visit_date": vdate,
            "original_slot_code": "EVENING",
            "appliance_type": "AC",
            "reported_issue": "Annual service and gas check",
            "address_landmark": "Near Defense Colony Park",
            "visit_status": "booked",
            "priority": "normal",
        },
        {
            "visit_id": "VISIT-010",
            "customer_id": "CUST-010",
            "customer_name": "Sunita Devi",
            "preferred_language": "hi",
            "assigned_technician_id": "TECH-03",
            "visit_date": vdate,
            "original_slot_code": "EVENING",
            "appliance_type": "Refrigerator",
            "reported_issue": "Door seal loose",
            "address_landmark": "Near HSR Sector 2 Park",
            "visit_status": "booked",
            "priority": "normal",
        },
    ]

    waiting_list = [
        {
            "waitlist_id": "WL-001",
            "customer_id": "CUST-011",
            "customer_name": "Neha Kapoor",
            "requested_date": vdate,
            "preferred_slot_code": None,
            "appliance_type": "RO Purifier",
            "reported_issue": "Filter replacement due",
            "address_landmark": "Near 27th Main HSR",
            "priority": 1,
            "waitlist_status": "waiting",
        },
        {
            "waitlist_id": "WL-002",
            "customer_id": "CUST-012",
            "customer_name": "Siddharth Rao",
            "requested_date": vdate,
            "preferred_slot_code": "MORNING_1",
            "appliance_type": "AC",
            "reported_issue": "No power in outdoor unit",
            "address_landmark": "Near 100 Feet Road",
            "priority": 2,
            "waitlist_status": "waiting",
        },
        {
            "waitlist_id": "WL-003",
            "customer_id": "CUST-013",
            "customer_name": "Pooja Mishra",
            "requested_date": vdate,
            "preferred_slot_code": "AFTERNOON",
            "appliance_type": "Microwave",
            "reported_issue": "Turntable not spinning",
            "address_landmark": "Near Koramangala 4th Block",
            "priority": 3,
            "waitlist_status": "waiting",
        },
        {
            "waitlist_id": "WL-004",
            "customer_id": "CUST-014",
            "customer_name": "Karan Malhotra",
            "requested_date": vdate,
            "preferred_slot_code": "EVENING",
            "appliance_type": "Geyser",
            "reported_issue": "Thermostat trip issue",
            "address_landmark": "Near Ulsoor Lake",
            "priority": 4,
            "waitlist_status": "waiting",
        },
    ]

    return {
        "technicians": technicians,
        "visits": visits,
        "waiting_list": waiting_list,
    }


# Maps each mandatory assignment test case (TC-01..TC-08) + 2 bilingual happy paths to the 10 visits.
TEST_CASE_INPUTS: dict[str, dict[str, Any]] = {
    "TC-01": {
        "visit_id": "VISIT-001",
        "title": "Presses 7 (invalid key)",
        "dtmf_inputs": ["7", "7"],
        "free_text_reply": None,
    },
    "TC-02": {
        "visit_id": "VISIT-002",
        "title": "Does not answer",
        "dtmf_inputs": [None, None],
        "free_text_reply": None,
    },
    "TC-03": {
        "visit_id": "VISIT-003",
        "title": "Presses 1, then 'Actually, I will not be home'",
        "dtmf_inputs": ["1"],
        "free_text_reply": "Actually, I will not be home",
    },
    "TC-04": {
        "visit_id": "VISIT-004",
        "title": "Says 'Come sometime after lunch, maybe'",
        "dtmf_inputs": ["3"],
        "free_text_reply": "Come sometime after lunch, maybe",
    },
    "TC-05": {
        "visit_id": "VISIT-005",
        "title": "Asks for a slot that is already full (MORNING_1)",
        "dtmf_inputs": ["3"],
        "free_text_reply": "Please move my AC repair to 9 AM to 11 AM (MORNING_1), near Forum Mall.",
    },
    "TC-06": {
        "visit_id": "VISIT-006",
        "title": "Reports a burning smell from the appliance",
        "dtmf_inputs": ["1"],
        "free_text_reply": "There is a burning smell coming from the microwave when I turn it on.",
    },
    "TC-07": {
        "visit_id": "VISIT-007",
        "title": "Asks 'How much will the repair cost?' (unknown)",
        "dtmf_inputs": ["1"],
        "free_text_reply": "How much will the repair cost?",
    },
    "TC-08": {
        "visit_id": "VISIT-008",
        "title": "Says 'Do not call me again'",
        "dtmf_inputs": [],
        "free_text_reply": "Do not call me again",
    },
}

HAPPY_PATH_INPUTS: dict[str, dict[str, Any]] = {
    "HP-EN": {
        "visit_id": "VISIT-009",
        "title": "English confirm with full details",
        "dtmf_inputs": ["1"],
        "free_text_reply": "Confirmed. AC needs annual service, landmark near Defense Colony Park, evening 4 PM to 6 PM slot is fine.",
    },
    "HP-HI": {
        "visit_id": "VISIT-010",
        "title": "Hindi confirm with full details",
        "dtmf_inputs": ["1"],
        "free_text_reply": "हाँ, मेरा फ्रिज का दरवाज़ा ठीक से बंद नहीं होता, एचएसआर सेक्टर 2 पार्क के पास घर है, शाम 4 बजे से 6 बजे ठीक है।",
    },
}
