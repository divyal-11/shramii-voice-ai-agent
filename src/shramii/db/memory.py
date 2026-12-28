"""In-memory mock repositories matching Postgres/Mongo interfaces for unit tests and dry runs."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
from typing import Any

from shramii.schemas import (
    ACTIVE_SCHEDULE_STATUSES,
    SLOT_LABELS,
    CallSessionDocument,
    DecisionLogDocument,
    ScheduleStatus,
    SlotCode,
)


class SlotAlreadyBookedError(RuntimeError):
    """Raised when attempting to double-book a (technician_id, visit_date, slot_code)."""


class InMemoryScheduleStore:
    """Drop-in dry-run/test store mirroring the PostgreSQL schema contract."""

    def __init__(
        self,
        *,
        technicians: list[dict[str, Any]],
        visits: list[dict[str, Any]],
        waiting_list: list[dict[str, Any]],
        customers: list[dict[str, Any]] | None = None,
    ) -> None:
        self.technicians = deepcopy(technicians)
        self.visits = {v["visit_id"]: deepcopy(v) for v in visits}
        self.waiting_list = {w["waitlist_id"]: deepcopy(w) for w in waiting_list}
        self.customers: dict[str, dict[str, Any]] = {}
        if customers:
            self.customers = {c["customer_id"]: deepcopy(c) for c in customers}
        else:
            for item in [*visits, *waiting_list]:
                cid = item["customer_id"]
                self.customers.setdefault(
                    cid,
                    {
                        "customer_id": cid,
                        "full_name": item.get("customer_name", cid),
                        "preferred_language": item.get("preferred_language", "en"),
                        "do_not_call": bool(item.get("do_not_call", False)),
                        "do_not_call_reason": None,
                    },
                )
        self.call_responses: list[dict[str, Any]] = []
        self.final_schedule: list[dict[str, Any]] = []

    def fetch_technicians(self, active_only: bool = True) -> list[dict[str, Any]]:
        if not active_only:
            return deepcopy(self.technicians)
        return [deepcopy(t) for t in self.technicians if t.get("is_active", True)]

    def fetch_visits_for_date(self, visit_date: date) -> list[dict[str, Any]]:
        target = visit_date.isoformat()
        rows = []
        for visit in self.visits.values():
            if str(visit["visit_date"]) == target:
                row = self.fetch_visit_by_id(visit["visit_id"])
                if row:
                    rows.append(row)
        return sorted(rows, key=lambda r: r["visit_id"])

    def fetch_visit_by_id(self, visit_id: str) -> dict[str, Any] | None:
        visit = self.visits.get(visit_id)
        if not visit:
            return None
        row = deepcopy(visit)
        # For a follow-up, the starting reservation is the last committed move.
        for entry in reversed(self.final_schedule):
            if (entry.get("visit_id") == visit_id and entry.get("is_current", True)
                    and entry["schedule_status"] in {"confirmed", "rescheduled"}
                    and str(entry["visit_date"]) == str(row["visit_date"])):
                row["original_slot_code"] = entry["slot_code"]
                row["assigned_technician_id"] = entry["technician_id"]
                break
        cust = self.customers.get(row["customer_id"], {})
        row.setdefault("customer_name", cust.get("full_name", row["customer_id"]))
        row.setdefault("preferred_language", cust.get("preferred_language", "en"))
        row["do_not_call"] = bool(cust.get("do_not_call", False))
        return row

    def fetch_waiting_list(
        self, requested_date: date, status: str = "waiting"
    ) -> list[dict[str, Any]]:
        target = requested_date.isoformat()
        rows = [
            deepcopy(w)
            for w in self.waiting_list.values()
            if str(w["requested_date"]) == target and w.get("waitlist_status") == status
        ]
        for row in rows:
            cust = self.customers.get(row["customer_id"], {})
            row.setdefault("customer_name", cust.get("full_name", row["customer_id"]))
            row["do_not_call"] = bool(cust.get("do_not_call", False))
        return sorted(rows, key=lambda r: (r.get("priority", 3), r["waitlist_id"]))

    def fetch_active_assignments(
        self,
        visit_date: date,
        *,
        exclude_visit_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return currently occupied (technician_id, slot_code) pairs for visit_date.

        Un-finalized 'booked'/'confirmed' visits occupy their original slot unless
        they already have a current disposition row in final_schedule.
        """
        target = visit_date.isoformat()
        active_status_values = {s.value for s in ACTIVE_SCHEDULE_STATUSES}
        occupied: list[dict[str, Any]] = []
        decided_visit_ids: set[str] = set()

        for row in self.final_schedule:
            if not row.get("is_current", True) or str(row["visit_date"]) != target:
                continue
            if row.get("visit_id"):
                decided_visit_ids.add(row["visit_id"])
            if row.get("schedule_status") in active_status_values:
                if exclude_visit_id and row.get("visit_id") == exclude_visit_id:
                    continue
                occupied.append(
                    {
                        "technician_id": row["technician_id"],
                        "slot_code": row["slot_code"],
                        "visit_id": row.get("visit_id"),
                        "waitlist_id": row.get("waitlist_id"),
                        "appliance_type": row.get("appliance_type"),
                    }
                )

        for visit in self.visits.values():
            if str(visit["visit_date"]) != target:
                continue
            if visit["visit_id"] in decided_visit_ids:
                continue
            if exclude_visit_id and visit["visit_id"] == exclude_visit_id:
                continue
            if visit.get("visit_status") in {"booked", "confirmed"} and visit.get(
                "assigned_technician_id"
            ):
                occupied.append(
                    {
                        "technician_id": visit["assigned_technician_id"],
                        "slot_code": visit["original_slot_code"],
                        "visit_id": visit["visit_id"],
                        "waitlist_id": None,
                        "appliance_type": visit.get("appliance_type"),
                    }
                )
        return occupied

    def record_call_response(self, record: dict[str, Any]) -> None:
        entry = deepcopy(record)
        entry["response_id"] = len(self.call_responses) + 1
        entry.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        self.call_responses.append(entry)

    def update_visit_status(
        self,
        visit_id: str,
        status: str,
        *,
        priority: str | None = None,
        reported_issue: str | None = None,
        address_landmark: str | None = None,
    ) -> None:
        visit = self.visits[visit_id]
        visit["visit_status"] = status
        if priority:
            visit["priority"] = priority
        if reported_issue:
            visit["reported_issue"] = reported_issue
        if address_landmark:
            visit["address_landmark"] = address_landmark

    def mark_customer_dnd(self, customer_id: str, reason: str) -> None:
        cust = self.customers[customer_id]
        cust["do_not_call"] = True
        cust["do_not_call_reason"] = reason
        cust["do_not_call_at"] = datetime.now(timezone.utc).isoformat()

    def update_waitlist_status(self, waitlist_id: str, status: str) -> None:
        self.waiting_list[waitlist_id]["waitlist_status"] = status

    def insert_final_schedule_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        active_status_values = {s.value for s in ACTIVE_SCHEDULE_STATUSES}
        status = entry["schedule_status"]
        tech_id = entry.get("technician_id")
        slot_code = entry.get("slot_code")
        vdate = str(entry["visit_date"])

        if status in active_status_values:
            if not tech_id or not slot_code:
                raise ValueError("Active schedule rows require technician_id and slot_code.")
            for existing in self.final_schedule:
                if entry.get("visit_id") and existing.get("visit_id") == entry["visit_id"]:
                    continue  # Reconfirming this visit replaces its own reservation.
                if (
                    existing.get("is_current", True)
                    and existing.get("schedule_status") in active_status_values
                    and str(existing["visit_date"]) == vdate
                    and existing.get("technician_id") == tech_id
                    and existing.get("slot_code") == slot_code
                ):
                    raise SlotAlreadyBookedError(
                        f"Double-booking blocked: {tech_id} is already booked on {vdate} in {slot_code}."
                    )

        # Replace previous current row for same visit_id cleanly (mirroring audit swap)
        if entry.get("visit_id"):
            for existing in self.final_schedule:
                if existing.get("is_current", True) and existing.get("visit_id") == entry["visit_id"]:
                    existing["is_current"] = False

        saved = deepcopy(entry)
        saved["schedule_id"] = len(self.final_schedule) + 1
        saved.setdefault("is_current", True)
        saved.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        self.final_schedule.append(saved)
        return saved

    def query_tomorrow_schedule_by_technician(
        self, visit_date: date
    ) -> list[dict[str, Any]]:
        target = visit_date.isoformat()
        slot_order = {code.value: idx for idx, code in enumerate(SlotCode)}
        rows: list[dict[str, Any]] = []
        for entry in self.final_schedule:
            if not entry.get("is_current", True) or str(entry["visit_date"]) != target:
                continue
            slot = entry.get("slot_code")
            slot_label = SLOT_LABELS[SlotCode(slot)] if slot else "Unassigned"
            cust = self.customers.get(entry["customer_id"], {})
            rows.append(
                {
                    "technician_id": entry.get("technician_id") or "UNASSIGNED",
                    "slot_code": slot or "-",
                    "slot_window": slot_label,
                    "customer_name": cust.get("full_name", entry["customer_id"]),
                    "visit_id": entry.get("visit_id"),
                    "waitlist_id": entry.get("waitlist_id"),
                    "schedule_status": entry["schedule_status"],
                    "source_type": entry["source_type"],
                    "urgency": entry["urgency"],
                    "reason": entry["reason"],
                }
            )
        return sorted(
            rows,
            key=lambda r: (
                r["technician_id"] == "UNASSIGNED",
                r["technician_id"],
                slot_order.get(r["slot_code"], 99),
            ),
        )


class InMemoryLogStore:
    """In-memory mirror of MongoDB `call_sessions` and `decision_logs`."""

    def __init__(self) -> None:
        self.call_sessions: dict[str, dict[str, Any]] = {}
        self.decision_logs: list[dict[str, Any]] = []

    def ensure_indexes(self) -> None:
        return None

    def save_call_session(self, doc: CallSessionDocument | dict[str, Any]) -> None:
        data = doc.model_dump(mode="json") if isinstance(doc, CallSessionDocument) else deepcopy(doc)
        self.call_sessions[data["session_id"]] = data

    def append_decision_log(self, doc: DecisionLogDocument | dict[str, Any]) -> None:
        data = doc.model_dump(mode="json") if isinstance(doc, DecisionLogDocument) else deepcopy(doc)
        self.decision_logs.append(data)

    def find_session(self, session_id: str) -> dict[str, Any] | None:
        doc = self.call_sessions.get(session_id)
        return deepcopy(doc) if doc else None

    def find_human_handoff_sessions(
        self, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        results = [
            deepcopy(doc)
            for doc in self.call_sessions.values()
            if doc.get("requires_human") is True
            and (run_id is None or doc.get("run_id") == run_id)
        ]
        return sorted(results, key=lambda d: d.get("created_at", ""), reverse=True)

    def find_human_handoff_logs(
        self, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        results = [
            deepcopy(doc)
            for doc in self.decision_logs
            if doc.get("requires_human") is True
            and (run_id is None or doc.get("run_id") == run_id)
        ]
        return sorted(results, key=lambda d: d.get("created_at", ""), reverse=True)


def make_schedule_status_active_values() -> set[str]:
    return {s.value for s in ACTIVE_SCHEDULE_STATUSES}


def is_active_schedule_status(status: str) -> bool:
    return status in {s.value for s in (ScheduleStatus.CONFIRMED, ScheduleStatus.RESCHEDULED, ScheduleStatus.WAITLIST_ASSIGNED)}
