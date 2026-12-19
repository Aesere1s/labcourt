"""Typed convenience layer over the atomic JSON store for route handlers."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, TypeVar

from pydantic import BaseModel

from app.core.json_store import JsonStore
from app.models import (
    Dataset, ErrorCode, ErrorResponse, Evidence, Paper, PaperRecordDocument,
    Result, Rule, Task,
)

M = TypeVar("M", bound=BaseModel)

COLLECTION_MODELS: dict[str, type[BaseModel]] = {
    "papers": Paper,
    "tasks": Task,
    "rules": Rule,
    "datasets": Dataset,
    "results": Result,
    "evidence": Evidence,
    "paper_records": PaperRecordDocument,
}

KEY_FIELDS = {
    "papers": "paper_id", "tasks": "task_id", "rules": "rule_id", "datasets": "dataset_id",
    "results": "result_id", "evidence": "evidence_id", "paper_records": "record_id",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _as_dict(value: Any) -> dict[str, Any] | None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return dict(value) if isinstance(value, Mapping) else None


class LocalRepository:
    """Typed read/write access; all persisted writes are validated first."""

    def __init__(self, store: JsonStore | None = None):
        self.store = store or JsonStore()

    # ------------------------------------------------------------------ generic
    def get(self, collection: str, identifier: str) -> BaseModel | None:
        model = COLLECTION_MODELS.get(collection)
        if model is None:
            raise ValueError(f"no typed model registered for {collection}")
        raw = self.store.get(collection, identifier)
        if raw is None:
            return None
        if isinstance(raw, dict):
            # ``file_path`` is an internal upload locator for datasets only.
            if collection == "datasets":
                raw = {key: value for key, value in raw.items() if key != "file_path"}
        return model.model_validate(raw)

    def save(self, collection: str, value: M) -> dict[str, Any]:
        model = COLLECTION_MODELS.get(collection)
        if model is None or not isinstance(value, model):
            raise TypeError(f"expected {model} for collection {collection}")
        key_field = KEY_FIELDS[collection]
        return self.store.put(collection, getattr(value, key_field), value)

    # ------------------------------------------------------------------ memory/exchange helpers
    def export_snapshot(self) -> dict[str, Any]:
        """Return an in-memory copy of all collections (useful for tests/backups)."""
        return {name: self.store.list(name) for name in self.store.COLLECTIONS}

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
            "confirmed_at": _now_iso(),
        })
        updated = Rule.model_validate(payload)
        self.save("rules", updated)
        return updated

    # ------------------------------------------------------------------ run-store protocol
    def get_task(self, task_id: str):
        return _as_dict(self.store.get("tasks", task_id))

    def get_rule(self, rule_id: str):
        return _as_dict(self.store.get("rules", rule_id))

    def get_dataset(self, dataset_id: str):
        # Keep the internal upload path for the calculator while public dataset
        # responses continue to expose only the Dataset contract.
        return _as_dict(self.store.get("datasets", dataset_id))

    def save_task(self, task_id: str, payload: Mapping[str, Any]) -> Task:
        task = Task.model_validate(dict(payload))
        if task.task_id != task_id:
            raise ValueError("task_id mismatch")
        self.store.put("tasks", task_id, task)
        return task

    def list_tasks(self) -> list[dict[str, Any]]:
        return self.store.list("tasks")

    def append_log(self, record: dict[str, Any], filename: str = "calls.jsonl"):
        self.store.append_log(record, filename)

    # ------------------------------------------------------------------ results (versioned)
    def list_results(self, task_id: str) -> list[dict[str, Any]]:
        records = [dict(item) for item in self.store.list("results") if item.get("task_id") == task_id]
        records.sort(key=lambda item: (int(item.get("version") or 0), str(item.get("created_at") or ""),
                                       str(item.get("result_id") or "")))
        return records

    def get_result_by_id(self, result_id: str) -> dict[str, Any] | None:
        return _as_dict(self.store.get("results", result_id))

    def get_result(self, task_id: str) -> dict[str, Any] | None:
        """Return only the task's current valid result (never a superseded one)."""
        task = self.get_task(task_id)
        if task is None:
            return None
        current_id = task.get("current_result_id")
        if current_id:
            result = self.get_result_by_id(str(current_id))
            if result is not None and not result.get("superseded"):
                return result
            return None
        # Legacy tasks created before explicit version pointers: pick the latest
        # non-superseded record, if any.
        active = [item for item in self.list_results(task_id) if not item.get("superseded")]
        return active[-1] if active else None

    def save_result(self, task_id: str, result: dict[str, Any]):
        result_id = str(result.get("result_id") or task_id)
        self.store.put("results", result_id, result)

    # ------------------------------------------------------------------ evidence (versioned)
    def list_evidence(self, task_id: str) -> list[dict[str, Any]]:
        records = []
        for item in self.store.list("evidence"):
            if item.get("task_id") != task_id:
                continue
            result_id = item.get("result_id")
            if result_id:
                result = self.get_result_by_id(str(result_id))
                if result is not None:
                    item = {**item, "version": int(item.get("version") or result.get("version") or 1),
                            "created_at": item.get("created_at") or result.get("created_at")}
            records.append(dict(item))
        records.sort(key=lambda item: (int(item.get("version") or 0), str(item.get("created_at") or ""),
                                       str(item.get("evidence_id") or "")))
        return records

    def get_evidence_by_id(self, evidence_id: str) -> dict[str, Any] | None:
        return _as_dict(self.store.get("evidence", evidence_id))

    def get_evidence(self, task_id: str) -> dict[str, Any] | None:
        """Return only the task's current valid evidence (never a superseded one)."""
        task = self.get_task(task_id)
        if task is None:
            return None
        current_id = task.get("evidence_id")
        if current_id:
            evidence = self.get_evidence_by_id(str(current_id))
            if evidence is not None and not evidence.get("superseded"):
                return evidence
            return None
        active = [item for item in self.list_evidence(task_id) if not item.get("superseded")]
        return active[-1] if active else None

    def save_evidence(self, task_id: str, evidence: dict[str, Any]):
        evidence_id = str(evidence.get("evidence_id") or f"evidence_{task_id}")
        self.store.put("evidence", evidence_id, evidence)

    # ------------------------------------------------------------------ task state transitions
    def update_task_status(self, task_id: str, status: str, *, evidence_id: str | None = None):
        task = self.get("tasks", task_id)
        if not isinstance(task, Task):
            return None
        task_payload = task.model_dump(mode="json")
        task_payload.update({"status": status, "evidence_id": evidence_id or task.evidence_id,
                             "updated_at": _now_iso()})
        updated = Task.model_validate(task_payload)
        self.save("tasks", updated)
        return updated

    def update_task_after_run(self, task_id: str, *, result_id: str, evidence_id: str,
                              status: str, result_version: int, actor: str = "system") -> Task | None:
        task = self.get("tasks", task_id)
        if not isinstance(task, Task):
            return None
        payload = task.model_dump(mode="json")
        before = {"status": payload.get("status"), "current_result_id": payload.get("current_result_id"),
                  "evidence_id": payload.get("evidence_id"), "result_version": payload.get("result_version")}
        payload.update({
            "status": status,
            "current_result_id": result_id,
            "evidence_id": evidence_id,
            "result_version": int(result_version),
            "updated_at": _now_iso(),
        })
        history = list(payload.get("history") or [])
        history.append({
            "actor": actor, "time": _now_iso(), "action": "deterministic_run",
            "before": before,
            "after": {"status": status, "current_result_id": result_id, "evidence_id": evidence_id,
                      "result_version": int(result_version)},
            "reason": "确定性计算生成结果与证据",
        })
        payload["history"] = history
        updated = Task.model_validate(payload)
        self.save("tasks", updated)
        return updated

    # ------------------------------------------------------------------ paper records
    def get_paper_record(self, record_id: str) -> dict[str, Any] | None:
        return _as_dict(self.store.get("paper_records", record_id))

    def save_paper_record(self, record_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        validated = PaperRecordDocument.model_validate(dict(payload)).model_dump(mode="json")
        if validated["record_id"] != record_id:
            raise ValueError("record_id mismatch")
        return self.store.put("paper_records", record_id, validated)

    def list_paper_records(self) -> list[dict[str, Any]]:
        return self.store.list("paper_records")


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
