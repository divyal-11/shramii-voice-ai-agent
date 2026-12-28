"""MongoDB repository adapter (pymongo) matching docs/CONTRACT.md §7."""

from __future__ import annotations

from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient

from shramii.config import Settings, get_settings
from shramii.schemas import CallSessionDocument, DecisionLogDocument


class MongoRepository:
    """Document persistence for call_sessions and decision_logs."""

    def __init__(
        self,
        uri: str | None = None,
        db_name: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.uri = uri or cfg.MONGO_URI
        self.db_name = db_name or cfg.MONGO_DB_NAME
        self._client: MongoClient[dict[str, Any]] = MongoClient(
            self.uri, serverSelectionTimeoutMS=4000
        )
        self._db = self._client[self.db_name]
        self.call_sessions = self._db["call_sessions"]
        self.decision_logs = self._db["decision_logs"]

    def ping(self) -> bool:
        result = self._client.admin.command("ping")
        return bool(result.get("ok") == 1)

    def ensure_indexes(self) -> None:
        self.call_sessions.create_index([("session_id", ASCENDING)], unique=True)
        self.call_sessions.create_index(
            [("run_id", ASCENDING), ("visit_id", ASCENDING)]
        )
        self.call_sessions.create_index(
            [
                ("requires_human", ASCENDING),
                ("urgency", ASCENDING),
                ("created_at", DESCENDING),
            ]
        )
        self.call_sessions.create_index([("human_queue_tag", ASCENDING)])

        self.decision_logs.create_index([("log_id", ASCENDING)], unique=True)
        self.decision_logs.create_index(
            [("session_id", ASCENDING), ("created_at", ASCENDING)]
        )
        self.decision_logs.create_index(
            [("requires_human", ASCENDING), ("created_at", DESCENDING)]
        )

    def save_call_session(self, doc: CallSessionDocument | dict[str, Any]) -> None:
        payload = (
            doc.model_dump(mode="json")
            if isinstance(doc, CallSessionDocument)
            else dict(doc)
        )
        self.call_sessions.replace_one(
            {"session_id": payload["session_id"]}, payload, upsert=True
        )

    def append_decision_log(self, doc: DecisionLogDocument | dict[str, Any]) -> None:
        payload = (
            doc.model_dump(mode="json")
            if isinstance(doc, DecisionLogDocument)
            else dict(doc)
        )
        self.decision_logs.replace_one(
            {"log_id": payload["log_id"]}, payload, upsert=True
        )

    def find_session(self, session_id: str) -> dict[str, Any] | None:
        return self.call_sessions.find_one({"session_id": session_id}, {"_id": 0})

    def find_human_handoff_sessions(
        self, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"requires_human": True}
        if run_id:
            query["run_id"] = run_id
        cursor = self.call_sessions.find(
            query,
            {
                "_id": 0,
                "session_id": 1,
                "run_id": 1,
                "visit_id": 1,
                "customer_id": 1,
                "test_case_id": 1,
                "urgency": 1,
                "human_queue_tag": 1,
                "decision.reason": 1,
                "created_at": 1,
            },
        ).sort("created_at", DESCENDING)
        return list(cursor)

    def find_human_handoff_logs(
        self, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"requires_human": True}
        if run_id:
            query["run_id"] = run_id
        cursor = self.decision_logs.find(query, {"_id": 0}).sort(
            "created_at", DESCENDING
        )
        return list(cursor)

    def close(self) -> None:
        self._client.close()
