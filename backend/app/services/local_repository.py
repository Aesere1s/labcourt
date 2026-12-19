"""Typed convenience layer over the atomic JSON store for route handlers."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, TypeVar

from pydantic import BaseModel

from app.core.json_store import JsonStore
from app.models import ErrorCode, ErrorResponse, Paper, Task, Rule, Dataset, Result, Evidence

M = TypeVar("M", bound=BaseModel)

COLLECTION_MODELS: dict[str, type[BaseModel]] = {
    "papers": Paper,
    "tasks": Task,
    "rules": Rule,
    "datasets": Dataset,
    "results": Result,
    "evidence": Evidence,
}


class LocalRepository:
    """Typed read/write access; all persisted writes are validated first."""

    def __init__(self, store: JsonStore | None = None):
        self.store = store or JsonStore()

    def get(self, collection: str, identifier: str) -> BaseModel | None:
        model = COLLECTION_MODELS.get(collection)
        if model is None:
            raise ValueError(f"no typed model registered for {collection}")
        # ``file_path`` is an internal upload locator and is intentionally not
        # part of the public Dataset contract.
        if collection == "datasets":
            raw = self.store.get(collection, identifier)
            if raw is None:
                return None
            if isinstance(raw, dict):
                raw = {key: value for key, value in raw.items() if key != "file_path"}
            return model.model_validate(raw)
        return self.store.get(collection, identifier, model)

    def save(self, collection: str, value: M) -> dict[str, Any]:
        model = COLLECTION_MODELS.get(collection)
        if model is None or not isinstance(value, model):
            raise TypeError(f"expected {model} for collection {collection}")
        key_field = {"papers": "paper_id", "tasks": "task_id", "rules": "rule_id", "datasets": "dataset_id",
                     "results": "result_id", "evidence": "evidence_id"}[collection]
        return self.store.put(collection, getattr(value, key_field), value)

    def confirm_rule(self, rule_id: str, *, confirmed_by: str) -> Rule:
        """Explicitly confirm a candidate rule, preserving the execution gate."""
        rule = self.get("rules", rule_id)
        if not isinstance(rule, Rule):
            raise KeyError(rule_id)
        if rule.status == "invalid":
            raise ValueError("invalid rule cannot be confirmed")
        payload = rule.model_dump(mode="json")
        payload.update({
            "status": "confirmed",
            "user_confirmed": True,
            "confirmed_by": confirmed_by,
            "confirmed_at": datetime.now(timezone.utc).isoformat(),
        })
        updated = Rule.model_validate(payload)
        self.save("rules", updated)
        return updated

    # RunStore-compatible methods keep execution services independent from HTTP.
    def get_task(self, task_id: str):
        value = self.store.get("tasks", task_id)
        return value if isinstance(value, dict) else value.model_dump(mode="json") if value else None

    def get_rule(self, rule_id: str):
        value = self.store.get("rules", rule_id)
        return value if isinstance(value, dict) else value.model_dump(mode="json") if value else None

    def get_dataset(self, dataset_id: str):
        # Keep the internal upload path for the calculator while public dataset
        # responses continue to expose only the Dataset contract.
        value = self.store.get("datasets", dataset_id)
        return value if isinstance(value, dict) else value.model_dump(mode="json") if value else None

    def append_log(self, record: dict[str, Any], filename: str = "calls.jsonl"):
        self.store.append_log(record, filename)

    def get_result(self, task_id: str):
        records = self.store.list("results")
        for record in records:
            if record.get("task_id") == task_id:
                return record
        return None

    def save_result(self, task_id: str, result: dict[str, Any]):
        result_id = str(result.get("result_id") or task_id)
        self.store.put("results", result_id, result)

    def get_evidence(self, task_id: str):
        records = self.store.list("evidence")
        for record in records:
            if record.get("task_id") == task_id:
                return record
        return None

    def save_evidence(self, task_id: str, evidence: dict[str, Any]):
        evidence_id = str(evidence.get("evidence_id") or f"evidence_{task_id}")
        self.store.put("evidence", evidence_id, evidence)

    def update_task_status(self, task_id: str, status: str, *, evidence_id: str | None = None):
        task = self.get("tasks", task_id)
        if not isinstance(task, Task):
            return None
        task_payload = task.model_dump(mode="json")
        task_payload.update({"status": status, "evidence_id": evidence_id or task.evidence_id,
                             "updated_at": datetime.now(timezone.utc).isoformat()})
        updated = Task.model_validate(task_payload)
        self.save("tasks", updated)
        return updated


def make_error(code: ErrorCode, message: str, *, details: dict[str, Any] | None = None,
               blocking: bool = True, retryable: bool = True,
               task_id: str | None = None, rule_id: str | None = None,
               dataset_id: str | None = None, fields: list[str] | None = None) -> ErrorResponse:
    """Construct the uniform error.schema.json envelope."""
    return ErrorResponse(error={
        "code": code, "message": message, "details": details or {},
        "blocking": blocking, "retryable": retryable, "task_id": task_id,
        "rule_id": rule_id, "dataset_id": dataset_id, "fields": fields or [],
    })
