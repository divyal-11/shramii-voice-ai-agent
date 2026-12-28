"""PostgreSQL repository adapter (psycopg v3) matching docs/CONTRACT.md §6."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from psycopg import errors
from psycopg.rows import dict_row

from shramii.config import Settings, get_settings
from shramii.db.memory import SlotAlreadyBookedError


class PostgresRepository:
    """Relational persistence for customers, visits, technicians, waitlist, call responses, and final schedule."""

    def __init__(self, dsn: str | None = None, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self.dsn = dsn or cfg.postgres_dsn

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        return psycopg.connect(self.dsn, row_factory=dict_row)

    def ping(self) -> bool:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                row = cur.fetchone()
                return bool(row and row["ok"] == 1)

    def apply_sql_file(self, sql_path: Path) -> None:
        """Execute a SQL file (e.g., schema.sql or seed.sql) atomically."""
        sql_text = sql_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql_text)
            conn.commit()

    def reset_demo_data(self, schema_sql: Path, seed_sql: Path) -> None:
        """Truncate demo tables cleanly and re-seed fresh mock data for repeatable live demos."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "TRUNCATE TABLE final_schedule, call_responses, waiting_list, "
                    "visits, customers, technicians, time_slots RESTART IDENTITY CASCADE"
                )
            conn.commit()
        self.apply_sql_file(schema_sql)
        self.apply_sql_file(seed_sql)

    def fetch_technicians(self, active_only: bool = True) -> list[dict[str, Any]]:
        query = (
            "SELECT technician_id, full_name, phone, specializations, service_zone, "
            "max_daily_visits, is_active FROM technicians"
        )
        if active_only:
            query += " WHERE is_active = TRUE"
        query += " ORDER BY technician_id"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                return list(cur.fetchall())

    def fetch_visits_for_date(self, visit_date: date) -> list[dict[str, Any]]:
        query = """
            SELECT
                v.visit_id,
                v.customer_id,
                c.full_name AS customer_name,
                c.phone,
                c.preferred_language,
                c.do_not_call,
                COALESCE(fs.technician_id, v.assigned_technician_id) AS assigned_technician_id,
                v.visit_date,
                COALESCE(fs.slot_code, v.original_slot_code) AS original_slot_code,
                v.appliance_type,
                v.reported_issue,
                COALESCE(v.address_landmark, c.address_landmark) AS address_landmark,
                v.visit_status,
                v.priority,
                v.source_ref
            FROM visits v
            JOIN customers c ON c.customer_id = v.customer_id
            LEFT JOIN final_schedule fs ON fs.visit_id = v.visit_id
                AND fs.visit_date = v.visit_date AND fs.is_current
                AND fs.schedule_status IN ('confirmed', 'rescheduled')
            WHERE v.visit_date = %s
            ORDER BY v.visit_id
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (visit_date,))
                rows = list(cur.fetchall())
        for row in rows:
            row["visit_date"] = str(row["visit_date"])
        return rows

    def fetch_visit_by_id(self, visit_id: str) -> dict[str, Any] | None:
        query = """
            SELECT
                v.visit_id,
                v.customer_id,
                c.full_name AS customer_name,
                c.phone,
                c.preferred_language,
                c.do_not_call,
                COALESCE(fs.technician_id, v.assigned_technician_id) AS assigned_technician_id,
                v.visit_date,
                COALESCE(fs.slot_code, v.original_slot_code) AS original_slot_code,
                v.appliance_type,
                v.reported_issue,
                COALESCE(v.address_landmark, c.address_landmark) AS address_landmark,
                v.visit_status,
                v.priority,
                v.source_ref
            FROM visits v
            JOIN customers c ON c.customer_id = v.customer_id
            LEFT JOIN final_schedule fs ON fs.visit_id = v.visit_id
                AND fs.visit_date = v.visit_date AND fs.is_current
                AND fs.schedule_status IN ('confirmed', 'rescheduled')
            WHERE v.visit_id = %s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (visit_id,))
                row = cur.fetchone()
        if row:
            row["visit_date"] = str(row["visit_date"])
        return row

    def fetch_waiting_list(
        self, requested_date: date, status: str = "waiting"
    ) -> list[dict[str, Any]]:
        query = """
            SELECT
                w.waitlist_id,
                w.customer_id,
                c.full_name AS customer_name,
                c.preferred_language,
                c.do_not_call,
                w.requested_date,
                w.preferred_slot_code,
                w.appliance_type,
                w.reported_issue,
                COALESCE(w.address_landmark, c.address_landmark) AS address_landmark,
                w.priority,
                w.waitlist_status
            FROM waiting_list w
            JOIN customers c ON c.customer_id = w.customer_id
            WHERE w.requested_date = %s
              AND w.waitlist_status = %s
            ORDER BY w.priority ASC, w.created_at ASC, w.waitlist_id ASC
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (requested_date, status))
                rows = list(cur.fetchall())
        for row in rows:
            row["requested_date"] = str(row["requested_date"])
        return rows

    def fetch_active_assignments(
        self,
        visit_date: date,
        *,
        exclude_visit_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch occupied technician-slot assignments combining current final_schedule and pending visits."""
        query = """
            SELECT
                fs.technician_id,
                fs.slot_code,
                fs.visit_id,
                fs.waitlist_id
            FROM final_schedule fs
            WHERE fs.visit_date = %s
              AND fs.is_current = TRUE
              AND fs.schedule_status IN ('confirmed', 'rescheduled', 'waitlist_assigned')
              AND (%s::text IS NULL OR fs.visit_id IS DISTINCT FROM %s::text)

            UNION ALL

            SELECT
                v.assigned_technician_id AS technician_id,
                v.original_slot_code AS slot_code,
                v.visit_id,
                NULL::text AS waitlist_id
            FROM visits v
            WHERE v.visit_date = %s
              AND v.assigned_technician_id IS NOT NULL
              AND v.visit_status IN ('booked', 'confirmed')
              AND (%s::text IS NULL OR v.visit_id IS DISTINCT FROM %s::text)
              AND NOT EXISTS (
                  SELECT 1
                  FROM final_schedule fs2
                  WHERE fs2.visit_id = v.visit_id
                    AND fs2.is_current = TRUE
              )
        """
        params = (
            visit_date,
            exclude_visit_id,
            exclude_visit_id,
            visit_date,
            exclude_visit_id,
            exclude_visit_id,
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                return list(cur.fetchall())

    def record_call_response(self, record: dict[str, Any]) -> None:
        query = """
            INSERT INTO call_responses (
                run_id, visit_id, customer_id, attempt_number,
                dtmf_key, outcome, prompt_sent, customer_reply,
                agent_reply, mongo_session_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    query,
                    (
                        record["run_id"],
                        record.get("visit_id"),
                        record["customer_id"],
                        record.get("attempt_number", 1),
                        record.get("dtmf_key"),
                        record["outcome"],
                        record["prompt_sent"],
                        record.get("customer_reply"),
                        record["agent_reply"],
                        record.get("mongo_session_id"),
                    ),
                )
            conn.commit()

    def update_visit_status(
        self,
        visit_id: str,
        status: str,
        *,
        priority: str | None = None,
        reported_issue: str | None = None,
        address_landmark: str | None = None,
    ) -> None:
        query = """
            UPDATE visits
            SET visit_status = %s,
                priority = COALESCE(%s, priority),
                reported_issue = COALESCE(%s, reported_issue),
                address_landmark = COALESCE(%s, address_landmark),
                updated_at = NOW()
            WHERE visit_id = %s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    query,
                    (status, priority, reported_issue, address_landmark, visit_id),
                )
            conn.commit()

    def mark_customer_dnd(self, customer_id: str, reason: str) -> None:
        query = """
            UPDATE customers
            SET do_not_call = TRUE,
                do_not_call_reason = %s,
                do_not_call_at = NOW(),
                updated_at = NOW()
            WHERE customer_id = %s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (reason, customer_id))
            conn.commit()

    def update_waitlist_status(self, waitlist_id: str, status: str) -> None:
        query = """
            UPDATE waiting_list
            SET waitlist_status = %s,
                updated_at = NOW()
            WHERE waitlist_id = %s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (status, waitlist_id))
            conn.commit()

    def insert_final_schedule_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Insert authoritative schedule entry; raises SlotAlreadyBookedError on unique index conflict."""
        with self._connect() as conn:
            try:
                with conn.cursor() as cur:
                    if entry.get("visit_id"):
                        cur.execute(
                            """
                            UPDATE final_schedule
                            SET is_current = FALSE, updated_at = NOW()
                            WHERE visit_id = %s AND is_current = TRUE
                            """,
                            (entry["visit_id"],),
                        )
                    cur.execute(
                        """
                        INSERT INTO final_schedule (
                            run_id, is_current, visit_date, technician_id, slot_code,
                            visit_id, waitlist_id, customer_id, schedule_status,
                            source_type, urgency, reason, human_queue_tag
                        )
                        VALUES (%s, TRUE, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING schedule_id, run_id, is_current, visit_date, technician_id,
                                  slot_code, visit_id, waitlist_id, customer_id,
                                  schedule_status, source_type, urgency, reason, human_queue_tag
                        """,
                        (
                            entry["run_id"],
                            entry["visit_date"],
                            entry.get("technician_id"),
                            entry.get("slot_code"),
                            entry.get("visit_id"),
                            entry.get("waitlist_id"),
                            entry["customer_id"],
                            entry["schedule_status"],
                            entry["source_type"],
                            entry.get("urgency", "normal"),
                            entry["reason"],
                            entry.get("human_queue_tag"),
                        ),
                    )
                    saved = cur.fetchone()
                conn.commit()
                if saved:
                    saved["visit_date"] = str(saved["visit_date"])
                return saved or {}
            except errors.UniqueViolation as exc:
                conn.rollback()
                raise SlotAlreadyBookedError(
                    f"PostgreSQL blocked duplicate technician slot assignment: {exc}"
                ) from exc

    def apply_workflow_outcome_atomic(
        self,
        *,
        run_id: str,
        visit_date: str,
        visit_id: str,
        customer_id: str,
        call_records: list[dict[str, Any]],
        dnd_flag: bool,
        dnd_reason: str,
        decision: dict[str, Any] | None,
        extracted: dict[str, Any] | None,
        waitlist_promotion: dict[str, Any] | None,
        schedule_to_visit_status: dict[str, str],
    ) -> dict[str, Any]:
        """Persist all related PostgreSQL workflow updates inside ONE atomic transaction.

        Waitlist conflicts are caught locally at the nested savepoint so the main
        cancellation/reschedule update still commits cleanly.
        """
        waitlist_promoted = False
        waitlist_error: str | None = None
        with self._connect() as conn:
            try:
                with conn.cursor() as cur:
                    for rec in call_records:
                        cur.execute(
                            """
                            INSERT INTO call_responses (
                                run_id, visit_id, customer_id, attempt_number,
                                dtmf_key, outcome, prompt_sent, customer_reply,
                                agent_reply, mongo_session_id
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                rec["run_id"],
                                rec.get("visit_id"),
                                rec["customer_id"],
                                rec.get("attempt_number", 1),
                                rec.get("dtmf_key"),
                                rec["outcome"],
                                rec["prompt_sent"],
                                rec.get("customer_reply"),
                                rec["agent_reply"],
                                rec.get("mongo_session_id"),
                            ),
                        )

                    if dnd_flag:
                        cur.execute(
                            """
                            UPDATE customers
                            SET do_not_call = TRUE,
                                do_not_call_reason = %s,
                                do_not_call_at = NOW(),
                                updated_at = NOW()
                            WHERE customer_id = %s
                            """,
                            (dnd_reason, customer_id),
                        )

                    if decision:
                        if decision.get("visit_id"):
                            cur.execute(
                                """
                                UPDATE final_schedule
                                SET is_current = FALSE, updated_at = NOW()
                                WHERE visit_id = %s AND is_current = TRUE
                                """,
                                (decision["visit_id"],),
                            )
                        cur.execute(
                            """
                            INSERT INTO final_schedule (
                                run_id, is_current, visit_date, technician_id, slot_code,
                                visit_id, waitlist_id, customer_id, schedule_status,
                                source_type, urgency, reason, human_queue_tag
                            )
                            VALUES (%s, TRUE, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                run_id,
                                visit_date,
                                decision.get("technician_id"),
                                decision.get("slot_code"),
                                decision.get("visit_id"),
                                None,
                                decision["customer_id"],
                                decision["schedule_status"],
                                "existing_visit",
                                decision.get("urgency", "normal"),
                                decision["reason"],
                                decision.get("human_queue_tag"),
                            ),
                        )
                        visit_status = schedule_to_visit_status.get(
                            decision["schedule_status"], "human_handoff"
                        )
                        cur.execute(
                            """
                            UPDATE visits
                            SET visit_status = %s,
                                priority = COALESCE(%s, priority),
                                reported_issue = COALESCE(%s, reported_issue),
                                address_landmark = COALESCE(%s, address_landmark),
                                updated_at = NOW()
                            WHERE visit_id = %s
                            """,
                            (
                                visit_status,
                                decision.get("urgency"),
                                (extracted or {}).get("appliance_problem"),
                                (extracted or {}).get("address_landmark"),
                                visit_id,
                            ),
                        )

                    if waitlist_promotion:
                        # Catch UniqueViolation locally inside the savepoint so a concurrent
                        # waitlist conflict never rolls back the main cancellation/reschedule.
                        try:
                            with conn.transaction():
                                cur.execute(
                                    """
                                    INSERT INTO final_schedule (
                                        run_id, is_current, visit_date, technician_id, slot_code,
                                        visit_id, waitlist_id, customer_id, schedule_status,
                                        source_type, urgency, reason, human_queue_tag
                                    )
                                    VALUES (%s, TRUE, %s, %s, %s, NULL, %s, %s, 'waitlist_assigned', 'waitlist', %s, %s, NULL)
                                    """,
                                    (
                                        run_id,
                                        visit_date,
                                        waitlist_promotion.get("technician_id"),
                                        waitlist_promotion.get("slot_code"),
                                        waitlist_promotion.get("waitlist_id"),
                                        waitlist_promotion["customer_id"],
                                        waitlist_promotion.get("urgency", "normal"),
                                        waitlist_promotion["reason"],
                                    ),
                                )
                                cur.execute(
                                    """
                                    UPDATE waiting_list
                                    SET waitlist_status = 'assigned', updated_at = NOW()
                                    WHERE waitlist_id = %s
                                    """,
                                    (waitlist_promotion["waitlist_id"],),
                                )
                            waitlist_promoted = True
                        except errors.UniqueViolation as exc:
                            waitlist_promoted = False
                            waitlist_error = (
                                f"Waitlist promotion conflict rolled back savepoint "
                                f"(main booking update preserved): {exc}"
                            )
                conn.commit()
                return {
                    "waitlist_promoted": waitlist_promoted,
                    "waitlist_error": waitlist_error,
                }
            except errors.UniqueViolation as exc:
                conn.rollback()
                raise SlotAlreadyBookedError(
                    f"PostgreSQL blocked duplicate technician slot assignment: {exc}"
                ) from exc

    def query_tomorrow_schedule_by_technician(
        self, visit_date: date
    ) -> list[dict[str, Any]]:
        query = """
            SELECT
                COALESCE(t.technician_id, 'UNASSIGNED') AS technician_id,
                COALESCE(t.full_name, 'Unassigned / Escalated') AS technician_name,
                COALESCE(fs.slot_code, '-') AS slot_code,
                COALESCE(ts.display_label, 'Unassigned') AS slot_window,
                c.full_name AS customer_name,
                COALESCE(v.appliance_type, w.appliance_type) AS appliance_type,
                fs.visit_id,
                fs.waitlist_id,
                fs.schedule_status,
                fs.source_type,
                fs.urgency,
                fs.human_queue_tag,
                fs.reason
            FROM final_schedule fs
            JOIN customers c ON c.customer_id = fs.customer_id
            LEFT JOIN technicians t ON t.technician_id = fs.technician_id
            LEFT JOIN time_slots ts ON ts.slot_code = fs.slot_code
            LEFT JOIN visits v ON v.visit_id = fs.visit_id
            LEFT JOIN waiting_list w ON w.waitlist_id = fs.waitlist_id
            WHERE fs.visit_date = %s
              AND fs.is_current = TRUE
            ORDER BY
                (fs.technician_id IS NULL),
                t.technician_id,
                ts.sort_order NULLS LAST,
                fs.schedule_id
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (visit_date,))
                return list(cur.fetchall())

    def query_human_handoffs(self, visit_date: date) -> list[dict[str, Any]]:
        query = """
            SELECT
                fs.visit_id,
                fs.waitlist_id,
                fs.customer_id,
                c.full_name AS customer_name,
                fs.urgency,
                fs.human_queue_tag,
                fs.reason
            FROM final_schedule fs
            JOIN customers c ON c.customer_id = fs.customer_id
            WHERE fs.visit_date = %s
              AND fs.is_current = TRUE
              AND fs.schedule_status = 'human_handoff'
            ORDER BY
                CASE fs.urgency WHEN 'urgent' THEN 1 WHEN 'high' THEN 2 ELSE 3 END,
                fs.created_at DESC
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (visit_date,))
                return list(cur.fetchall())
