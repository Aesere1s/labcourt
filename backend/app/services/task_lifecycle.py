"""Task/result lifecycle helpers: invalidation and superseding old versions.

This module only talks to the store protocol so it stays independent from
FastAPI routes and can be shared by the rule, dataset, paper-record and run
services.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _get(store: Any, method: str, key: str) -> dict[str, Any] | None:
    fn = getattr(store, method, None)
    if fn is None:
        return None
    value = fn(key)
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return dict(value) if isinstance(value, Mapping) else None


def _save_task(store: Any, task_id: str, payload: Mapping[str, Any]) -> dict[str, Any] | None:
    saver = getattr(store, "save_task", None)
    if callable(saver):
        saved = saver(task_id, dict(payload))
        return saved.model_dump(mode="json") if hasattr(saved, "model_dump") else saved
    underlying = getattr(store, "store", None)
    if underlying is not None and hasattr(underlying, "put"):
        return underlying.put("tasks", task_id, dict(payload))
    return None


def _list_results(store: Any, task_id: str) -> list[dict[str, Any]]:
    lister = getattr(store, "list_results", None)
    if callable(lister):
        return [dict(item) for item in lister(task_id) if isinstance(item, Mapping)]
    current = _get(store, "get_result", task_id)
    return [current] if current else []


def _list_evidence(store: Any, task_id: str) -> list[dict[str, Any]]:
    lister = getattr(store, "list_evidence", None)
    if callable(lister):
        return [dict(item) for item in lister(task_id) if isinstance(item, Mapping)]
    current = _get(store, "get_evidence", task_id)
    return [current] if current else []


def invalidate_task_results(store: Any, task_id: str, *, reason: str, actor: str = "system",
                            action: str = "invalidate_results") -> list[str]:
    """Mark current results/evidence as superseded and clear current pointers.

    Old objects stay on disk for audit; they are never returned as current by
    result/evidence/export/Agent reads.  Returns the list of superseded result ids.
    """
    task = _get(store, "get_task", task_id)
    if task is None:
        return []
    superseded_ids: list[str] = []
    for result in _list_results(store, task_id):
        if result.get("superseded"):
            continue
        result["superseded"] = True
        result["superseded_reason"] = reason
        result["superseded_by"] = None
        _save_result(store, task_id, result)
        superseded_ids.append(str(result.get("result_id")))
    for evidence in _list_evidence(store, task_id):
        if evidence.get("superseded"):
            continue
        evidence["superseded"] = True
        evidence["superseded_reason"] = reason
        evidence["superseded_by"] = None
        evidence["export_allowed"] = False
        evidence["formal_result_export_allowed"] = False
        block = f"当前结果已失效：{reason}"
        evidence["export_block_reason"] = block
        evidence["formal_result_export_block_reason"] = block
        _save_evidence(store, task_id, evidence)

    rule = _get(store, "get_rule", str(task.get("rule_id"))) if task.get("rule_id") else None
    if rule is not None and rule.get("status") == "confirmed" and rule.get("user_confirmed") is True:
        new_status = "rule_confirmed"
    elif task.get("rule_id"):
        new_status = "needs_rule"
    else:
        new_status = "created"

    before = {"status": task.get("status"), "current_result_id": task.get("current_result_id"),
              "evidence_id": task.get("evidence_id")}
    task["status"] = new_status
    task["current_result_id"] = None
    task["evidence_id"] = None
    task["updated_at"] = _now_iso()
    history = list(task.get("history") or [])
    history.append({
        "actor": actor, "time": _now_iso(), "action": action,
        "before": before,
        "after": {"status": new_status, "current_result_id": None, "evidence_id": None,
                  "superseded_result_ids": superseded_ids, "superseded_reason": reason},
        "reason": reason,
    })
    task["history"] = history
    _save_task(store, task_id, task)
    return superseded_ids


def _save_result(store: Any, task_id: str, result: Mapping[str, Any]) -> None:
    saver = getattr(store, "save_result", None)
    if callable(saver):
        saver(task_id, dict(result))


def _save_evidence(store: Any, task_id: str, evidence: Mapping[str, Any]) -> None:
    saver = getattr(store, "save_evidence", None)
    if callable(saver):
        saver(task_id, dict(evidence))
