"""Deterministic task execution, versioning, lifecycle and export service.

The service deliberately talks to a small store interface so the persistence
implementation can be supplied by the CRUD module through ``app.state.store``.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol

from app.models import TaskStatus

from .calculation_errors import CalculationFailure
from .deterministic_calculator import DeterministicCalculator
from .paper_record_service import paper_value_for_run

CONTRACT_VERSION = "paperprobe-contract-0.1"
EVIDENCE_SCHEMA_VERSION = "paperprobe-evidence-0.2"
FORMAL_EXPORT_SCHEMA_VERSION = "paperprobe-formal-export-0.1"

RUNNABLE_TASK_STATUSES = {"created", "needs_rule", "ready_to_run", "rule_confirmed", "computed",
                          "passed", "different", "not_evaluable"}
SUPPORTED_RESULT_STATUSES = {"computed", "passed", "different", "not_evaluable", "needs_context"}


class RunStore(Protocol):
    def get_task(self, task_id: str) -> Mapping[str, Any] | None: ...
    def get_rule(self, rule_id: str) -> Mapping[str, Any] | None: ...
    def get_dataset(self, dataset_id: str) -> Mapping[str, Any] | None: ...
    def get_result(self, task_id: str) -> Mapping[str, Any] | None: ...
    def save_result(self, task_id: str, result: Mapping[str, Any]) -> Any: ...
    def get_evidence(self, task_id: str) -> Mapping[str, Any] | None: ...
    def save_evidence(self, task_id: str, evidence: Mapping[str, Any]) -> Any: ...


class InMemoryRunStore:
    """Tiny fallback store, useful for local development and route smoke tests."""

    def __init__(self) -> None:
        self.tasks: dict[str, dict[str, Any]] = {}
        self.rules: dict[str, dict[str, Any]] = {}
        self.datasets: dict[str, dict[str, Any]] = {}
        self.results: dict[str, dict[str, Any]] = {}
        self.evidence: dict[str, dict[str, Any]] = {}
        self.logs: list[dict[str, Any]] = []

    def get_task(self, task_id: str): return self.tasks.get(task_id)
    def get_rule(self, rule_id: str): return self.rules.get(rule_id)
    def get_dataset(self, dataset_id: str): return self.datasets.get(dataset_id)

    def get_result(self, task_id: str):
        task = self.tasks.get(task_id) or {}
        current = task.get("current_result_id")
        result = self.results.get(current) if current else None
        if result and not result.get("superseded"):
            return result
        active = [item for item in self.list_results(task_id) if not item.get("superseded")]
        return active[-1] if active else None

    def list_results(self, task_id: str):
        return sorted((dict(item) for item in self.results.values() if item.get("task_id") == task_id),
                      key=lambda item: int(item.get("version") or 0))

    def get_result_by_id(self, result_id: str):
        return self.results.get(result_id)

    def save_result(self, task_id: str, result: Mapping[str, Any]):
        self.results[str(result.get("result_id") or task_id)] = dict(result)

    def get_evidence(self, task_id: str):
        task = self.tasks.get(task_id) or {}
        current = task.get("evidence_id")
        evidence = self.evidence.get(current) if current else None
        if evidence and not evidence.get("superseded"):
            return evidence
        active = [item for item in self.list_evidence(task_id) if not item.get("superseded")]
        return active[-1] if active else None

    def list_evidence(self, task_id: str):
        return sorted((dict(item) for item in self.evidence.values() if item.get("task_id") == task_id),
                      key=lambda item: int(item.get("version") or 0))

    def get_evidence_by_id(self, evidence_id: str):
        return self.evidence.get(evidence_id)

    def save_evidence(self, task_id: str, evidence: Mapping[str, Any]):
        evidence_id = str(evidence.get("evidence_id") or f"evidence_{task_id}")
        self.evidence[evidence_id] = dict(evidence)

    def save_task(self, task_id: str, payload: Mapping[str, Any]):
        self.tasks[task_id] = dict(payload)
        return dict(payload)

    def update_task_after_run(self, task_id: str, *, result_id: str, evidence_id: str,
                              status: str, result_version: int, actor: str = "system"):
        task = dict(self.tasks.get(task_id) or {})
        task.update({"status": status, "current_result_id": result_id, "evidence_id": evidence_id,
                     "result_version": int(result_version)})
        self.tasks[task_id] = task
        return task

    def append_log(self, record: Mapping[str, Any], filename: str = "calls.jsonl"):
        self.logs.append(dict(record))


def error_envelope(code: str, message: str, *, task_id: str | None = None,
                   rule_id: str | None = None, dataset_id: str | None = None,
                   fields: list[str] | None = None, details: Mapping[str, Any] | None = None,
                   blocking: bool = True, retryable: bool = True) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": dict(details or {}),
                      "blocking": blocking, "retryable": retryable, "task_id": task_id,
                      "rule_id": rule_id, "dataset_id": dataset_id, "fields": fields or []}}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _get(store: Any, method: str, key: str) -> Mapping[str, Any] | None:
    fn = getattr(store, method, None)
    if fn is None:
        return None
    value = fn(key)
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value if isinstance(value, Mapping) else None


def _save(store: Any, method: str, key: str, value: Mapping[str, Any]) -> None:
    fn = getattr(store, method, None)
    if fn is None:
        raise RuntimeError(f"store missing {method}")
    fn(key, value)


def _append_log(store: Any, record: Mapping[str, Any]) -> None:
    """Persist a deterministic run event without making logging a run blocker."""
    logger = getattr(store, "append_log", None)
    if not callable(logger):
        underlying = getattr(store, "store", None)
        logger = getattr(underlying, "append_log", None)
    if callable(logger):
        try:
            logger(dict(record), filename="runs.jsonl")
        except TypeError:
            logger(dict(record))
        except Exception:
            # A logging failure must not change a deterministic calculation result.
            pass


def _task_context(store: Any, task_id: str):
    task = _get(store, "get_task", task_id)
    if task is None:
        return None, None, None, error_envelope("resource_not_found", "任务不存在", task_id=task_id)
    rule_id = task.get("rule_id")
    if not rule_id:
        return task, None, None, error_envelope("task_not_ready", "任务尚未绑定规则", task_id=task_id,
                                                fields=["task.rule_id"])
    rule = _get(store, "get_rule", str(rule_id))
    if rule is None:
        return task, None, None, error_envelope("rule_not_found", "任务规则不存在", task_id=task_id,
                                                rule_id=str(rule_id))
    sources = task.get("data_sources") or []
    ref = sources[0] if isinstance(sources, list) and sources else {}
    dataset_id = ref.get("dataset_id") if isinstance(ref, Mapping) else ref
    dataset = _get(store, "get_dataset", str(dataset_id)) if dataset_id else None
    if dataset is None:
        return task, rule, None, error_envelope("dataset_not_found", "任务数据集不存在", task_id=task_id,
                                                rule_id=str(rule_id),
                                                dataset_id=str(dataset_id) if dataset_id else None)
    return task, rule, dataset, None


def _formal_block_reason(status: str, *, suspended: bool, export_allowed: bool, reason: str) -> str | None:
    if not export_allowed:
        return reason
    if suspended:
        return "任务已挂起复核，仅允许导出证据和报告"
    if status == "passed":
        return None
    if status == "different":
        return "结果状态为 different，仅允许导出证据和报告"
    if status == "not_evaluable":
        return "结果状态为 not_evaluable，仅允许导出证据和报告"
    if status == "computed":
        return "结果状态为 computed：尚未提供论文报告值、未形成 passed 结论，仅允许导出证据和报告"
    return "当前状态不允许导出正式结果"


def build_evidence(task: Mapping[str, Any], rule: Mapping[str, Any], dataset: Mapping[str, Any],
                   result: Mapping[str, Any], *, suspended: bool = False,
                   suspension: Mapping[str, Any] | None = None) -> dict[str, Any]:
    source = result.get("source") or {}
    difference = result.get("difference")
    status = str(result.get("status") or "not_evaluable")
    blocking_errors = [e for e in result.get("errors", []) if isinstance(e, Mapping) and e.get("blocking", True)]
    rule_confirmed = rule.get("status") == "confirmed" and rule.get("user_confirmed") is True
    export_allowed = bool(rule_confirmed and status in SUPPORTED_RESULT_STATUSES)
    if export_allowed:
        reason = ("确定性计算完成" if status in {"computed", "passed", "different"}
                  else "结果含阻塞错误或不足以形成正式结论，仅允许导出证据和报告")
    else:
        reason = "规则未确认或证据不完整，不能导出"
    formal_allowed = bool(export_allowed and status == "passed" and not suspended)
    formal_block = _formal_block_reason(status, suspended=suspended, export_allowed=export_allowed, reason=reason)
    data_source = {
        "dataset_id": dataset.get("dataset_id"),
        "filename": dataset.get("filename") or source.get("file") or "data.csv",
        "sha256": dataset.get("sha256") or source.get("sha256") or hashlib.sha256(b"").hexdigest(),
        "source_kind": source.get("source_kind") or dataset.get("source_kind") or "csv",
        "rows": source.get("rows") or [],
        "row_range": source.get("row_range") or [],
        "point_count": source.get("point_count", 0),
        "row_number_basis": source.get("row_number_basis") or "one_based_data_row_excluding_header",
        "csv_lines": source.get("csv_lines"),
        "csv_line_number_basis": source.get("csv_line_number_basis"),
        "worksheet": source.get("worksheet"),
        "worksheet_rows": source.get("worksheet_rows"),
        "header_row": source.get("header_row"),
        "cell_range": source.get("cell_range"),
    }

    paper = task.get("paper") or {}
    paper_source = rule.get("paper_source") or {}
    paper_out = {"title": paper.get("title") or paper_source.get("document") or "未命名论文",
                 "doi": paper.get("doi"),
                 "file_sha256": paper.get("file_sha256") or hashlib.sha256(b"").hexdigest(),
                 "source": paper_source}
    paper_record_value = result.get("paper_record_value")
    paper_record = result.get("paper_record")
    if not isinstance(paper_record, Mapping) and (paper_record_value is not None or task.get("record_id")):
        paper_record = {"record_id": str(task.get("record_id") or "paper_record"),
                        **({"source": "task.record_id"} if task.get("record_id") else {})}
    run_event = {
        "actor": "system",
        "time": _now(),
        "action": "deterministic_run",
        "before": None,
        "after": {"status": status, "result_id": result.get("result_id"),
                  "result_version": int(result.get("version") or 1)},
        "reason": "确定性计算生成证据",
    }
    history = [*task.get("history", []), run_event]
    if isinstance(suspension, Mapping):
        history.append({
            "actor": str(suspension.get("actor") or "user"),
            "time": str(suspension.get("time") or _now()),
            "action": "task_suspended",
            "before": {"status": status},
            "after": {"status": "suspended", "suspension": dict(suspension)},
            "reason": str(suspension.get("reason") or "用户保留原值并挂起复核"),
        })
    evidence_id = f"evidence_{result.get('result_id')}"
    return {
        "evidence_id": evidence_id,
        "task_id": task.get("task_id"),
        "rule_id": rule.get("rule_id"),
        "dataset_id": dataset.get("dataset_id"),
        "paper": paper_out,
        "rule": {"formula": rule.get("formula") or "", "variables": rule.get("variables") or [],
                 "conditions": rule.get("conditions") or [], "confirmed_by_user": True,
                 "confirmed_by": rule.get("confirmed_by") or "user",
                 "confirmed_at": rule.get("confirmed_at") or _now(),
                 "version": int(rule.get("version") or 1)},
        "data_source": data_source,
        "values": {
            "reported": result.get("reported_value"),
            "paper_record": paper_record_value,
            "recomputed": (result.get("result") or {}).get("peak_y") if result.get("result") else None,
            "difference": ({k: difference.get(k) for k in ("absolute", "relative_pct", "relative_difference_undefined")}
                           if difference else None),
            "tolerance": (difference or {}).get("tolerance") if difference else rule.get("tolerance"),
        },
        "paper_record": paper_record,
        "history": history,
        "status": status,
        "reason": reason,
        "export_allowed": export_allowed,
        "export_block_reason": None if export_allowed else reason,
        "formal_result_export_allowed": formal_allowed,
        "formal_result_export_block_reason": formal_block,
        "suspended": bool(suspended),
        "suspension": dict(suspension) if isinstance(suspension, Mapping) else None,
        "result_id": result.get("result_id"),
        "version": int(result.get("version") or 1),
        "created_at": result.get("created_at") or _now(),
        "superseded": bool(result.get("superseded", False)),
        "superseded_reason": result.get("superseded_reason"),
        "superseded_by": result.get("superseded_by"),
        "versions": {"schema_version": EVIDENCE_SCHEMA_VERSION, "contract_version": CONTRACT_VERSION,
                     "rule_version": str(rule.get("version") or 1),
                     "calculator_version": DeterministicCalculator.calculator_version},
    }


def _append_run_log(store: Any, *, task_id: str, task: Mapping[str, Any] | None,
                    rule: Mapping[str, Any] | None, dataset: Mapping[str, Any] | None,
                    evidence_id: str | None, payload: Mapping[str, Any],
                    status: str, result: Mapping[str, Any] | None = None,
                    error: Mapping[str, Any] | None = None, source: str = "api") -> None:
    """Record one deterministic run with a stable audit shape."""
    summary = None
    if isinstance(result, Mapping):
        computed = result.get("result") if isinstance(result.get("result"), Mapping) else {}
        data_source = result.get("source") if isinstance(result.get("source"), Mapping) else {}
        summary = {
            "result_id": result.get("result_id"),
            "result_version": int(result.get("version") or 1),
            "reported_value": result.get("reported_value"),
            "recomputed_value": computed.get("peak_y"),
            "comparison_status": result.get("comparison_status"),
            "difference": result.get("difference"),
            "point_count": data_source.get("point_count", 0),
        }
    error_reason = None
    if isinstance(error, Mapping):
        error_reason = error.get("message") or error.get("code")
    record = {
        "time": _now(),
        "event": "deterministic_run",
        "caller_source": payload.get("caller_source") or payload.get("source") or source,
        "task_id": task_id,
        "rule_id": rule.get("rule_id") if rule else (task.get("rule_id") if task else None),
        "dataset_id": dataset.get("dataset_id") if dataset else None,
        "evidence_id": evidence_id or (task.get("evidence_id") if task else None),
        "request_params": dict(payload),
        "rule_version": str(rule.get("version")) if rule and rule.get("version") is not None else None,
        "result_version": str(result.get("version")) if isinstance(result, Mapping) and result.get("version") is not None else None,
        "calculator_version": DeterministicCalculator.calculator_version,
        "status": status,
        "result_summary": summary,
        "error_reason": error_reason,
    }
    _append_log(store, record)


def run_task(store: Any, task_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    task, rule, dataset, err = _task_context(store, task_id)
    if err:
        _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                        evidence_id=None, payload=payload, status="blocked",
                        error=(err.get("error") if isinstance(err, Mapping) else None))
        return err
    assert task is not None and rule is not None and dataset is not None
    if task.get("status") not in RUNNABLE_TASK_STATUSES:
        err = error_envelope("task_not_ready", "任务尚未准备好运行", task_id=task_id,
                             rule_id=str(rule.get("rule_id")), details={"status": task.get("status")})
        _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                        evidence_id=None, payload=payload, status="blocked", error=err.get("error"))
        return err

    paper_value, paper_snapshot, paper_err = paper_value_for_run(store, task_id, task, payload)
    if paper_err is not None:
        _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                        evidence_id=None, payload=payload, status="blocked", error=paper_err.get("error"))
        return paper_err

    lister = getattr(store, "list_results", None)
    existing_results = [dict(item) for item in lister(task_id)] if callable(lister) else []
    next_version = max([int(item.get("version") or 1) for item in existing_results], default=0) + 1

    try:
        result = DeterministicCalculator().calculate(
            rule=rule, dataset=dataset, task_id=task_id,
            x_min=payload.get("x_min"), x_max=payload.get("x_max"),
            reported_value=payload.get("reported_value"),
            paper_record_value=paper_value,
            paper_record=paper_snapshot,
            range_unit=payload.get("range_unit"),
            result_id=payload.get("result_id"),
            result_version=next_version,
        )
    except CalculationFailure as exc:
        err = exc.as_dict()
        _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                        evidence_id=None, payload=payload, status="failed", error=err.get("error"))
        return err

    base_id = str(result.get("result_id") or f"result_{task_id}")
    checker = getattr(store, "get_result_by_id", None)
    existing_ids = {str(item.get("result_id")) for item in existing_results}
    new_result_id = base_id
    if base_id in existing_ids or (callable(checker) and checker(base_id) is not None):
        new_result_id = f"{base_id}_v{next_version}"
    result["result_id"] = new_result_id
    result["version"] = next_version
    result["superseded"] = False
    result["superseded_reason"] = None
    result["superseded_by"] = None
    new_evidence_id = f"evidence_{new_result_id}"

    # Old versions stay on disk for audit but are marked superseded.
    for old in existing_results:
        if old.get("superseded"):
            continue
        old["superseded"] = True
        old["superseded_reason"] = "rerun"
        old["superseded_by"] = new_result_id
        _save(store, "save_result", task_id, old)
    evidence_lister = getattr(store, "list_evidence", None)
    old_evidences = [dict(item) for item in evidence_lister(task_id)] if callable(evidence_lister) else []
    for old_e in old_evidences:
        if old_e.get("superseded"):
            continue
        old_e["superseded"] = True
        old_e["superseded_reason"] = "rerun"
        old_e["superseded_by"] = new_evidence_id
        old_e["export_allowed"] = False
        old_e["formal_result_export_allowed"] = False
        block = "当前结果已失效：已重新运行生成新版本"
        old_e["export_block_reason"] = block
        old_e["formal_result_export_block_reason"] = block
        _save(store, "save_evidence", task_id, old_e)

    _save(store, "save_result", task_id, result)
    evidence = build_evidence(task, rule, dataset, result)
    _save(store, "save_evidence", task_id, evidence)
    update_run = getattr(store, "update_task_after_run", None)
    if callable(update_run):
        update_run(task_id, result_id=new_result_id, evidence_id=evidence.get("evidence_id"),
                   status=str(result.get("status") or "not_evaluable"),
                   result_version=next_version)
    else:
        update_status = getattr(store, "update_task_status", None)
        if callable(update_status):
            update_status(task_id, str(result.get("status") or "not_evaluable"),
                          evidence_id=evidence.get("evidence_id"))
    _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                    evidence_id=evidence.get("evidence_id"), payload=payload,
                    status=str(result.get("status") or "not_evaluable"), result=result)
    return result


def _task_or_error(store: Any, task_id: str):
    task = _get(store, "get_task", task_id)
    if task is None:
        return None, error_envelope("resource_not_found", "任务不存在", task_id=task_id)
    return task, None


def _current_result_or_error(store: Any, task_id: str):
    result = _get(store, "get_result", task_id)
    if result is not None:
        return dict(result), None
    lister = getattr(store, "list_results", None)
    history = [dict(item) for item in lister(task_id)] if callable(lister) else []
    if history:
        latest = history[-1]
        return None, error_envelope(
            "result_not_current", "当前没有有效的计算结果；已有结果均已失效，请重新运行",
            task_id=task_id, details={"latest_superseded_version": int(latest.get("version") or 1),
                                      "latest_superseded_result_id": latest.get("result_id"),
                                      "superseded_reason": latest.get("superseded_reason")},
            fields=["task.current_result_id"])
    return None, error_envelope("result_not_available", "任务尚无计算结果", task_id=task_id)


def suspend_task(store: Any, task_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    task, err = _task_or_error(store, task_id)
    if err:
        return err
    assert task is not None
    if task.get("status") == TaskStatus.suspended.value:
        return error_envelope("task_state_conflict", "任务已处于挂起状态", task_id=task_id,
                              details={"status": "suspended"})
    result, err = _current_result_or_error(store, task_id)
    if err:
        return err
    assert result is not None
    evidence = _get(store, "get_evidence", task_id)
    if evidence is None:
        return error_envelope("evidence_incomplete", "任务尚无当前有效证据，不能挂起", task_id=task_id)
    evidence = dict(evidence)

    actor = payload.get("actor") or "user"
    if not isinstance(actor, str) or not actor.strip():
        return error_envelope("invalid_request", "actor 必须是非空字符串", task_id=task_id, fields=["actor"])
    actor = actor.strip()
    reason = payload.get("reason") or "用户保留原值并挂起复核"
    if not isinstance(reason, str) or not reason.strip():
        return error_envelope("invalid_request", "reason 必须是非空字符串", task_id=task_id, fields=["reason"])
    reason = reason.strip()

    alias = {"reported": "reported_value", "paper_record": "paper_record_value"}
    retained_field = payload.get("retained_field", payload.get("keep_original"))
    if retained_field is None or retained_field == "":
        if result.get("reported_value") is not None:
            retained_field = "reported_value"
        elif result.get("paper_record_value") is not None:
            retained_field = "paper_record_value"
        else:
            retained_field = "none"
    if retained_field in alias:
        retained_field = alias[retained_field]
    if retained_field not in {"reported_value", "paper_record_value", "none"}:
        return error_envelope("invalid_request", "retained_field 只能是 reported_value、paper_record_value 或 none",
                              task_id=task_id, fields=["retained_field"])
    retained_value = None
    if retained_field != "none":
        retained_value = result.get(retained_field)
        if retained_value is None:
            return error_envelope("invalid_request", f"当前结果没有可保留的 {retained_field}",
                                  task_id=task_id, fields=["retained_field"])

    now = _now()
    suspension = {"actor": actor, "time": now, "reason": reason,
                  "retained_field": retained_field, "retained_value": retained_value}
    task_payload = dict(task)
    before_task = {"status": task_payload.get("status"), "current_result_id": task_payload.get("current_result_id")}
    task_payload["status"] = TaskStatus.suspended.value
    task_payload["updated_at"] = now
    task_payload["history"] = [*(task_payload.get("history") or []), {
        "actor": actor, "time": now, "action": "task_suspended",
        "before": before_task, "after": {"status": "suspended", "suspension": suspension},
        "reason": reason,
    }]
    saved_task = store.save_task(task_id, task_payload)
    if hasattr(saved_task, "model_dump"):
        saved_task = saved_task.model_dump(mode="json")

    evidence["suspended"] = True
    evidence["suspension"] = suspension
    evidence["formal_result_export_allowed"] = False
    evidence["formal_result_export_block_reason"] = "任务已挂起复核，仅允许导出证据和报告"
    evidence["history"] = [*(evidence.get("history") or []), {
        "actor": actor, "time": now, "action": "task_suspended",
        "before": {"suspended": False, "task_status": before_task["status"]},
        "after": {"suspended": True, "suspension": suspension},
        "reason": reason,
    }]
    _save(store, "save_evidence", task_id, evidence)
    return {"task": saved_task, "evidence": evidence, "result": result}


def resume_task(store: Any, task_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    task, err = _task_or_error(store, task_id)
    if err:
        return err
    assert task is not None
    if task.get("status") != TaskStatus.suspended.value:
        return error_envelope("task_state_conflict", "任务当前不处于挂起状态", task_id=task_id,
                              details={"status": task.get("status")})
    result, err = _current_result_or_error(store, task_id)
    if err:
        return err
    assert result is not None
    evidence = _get(store, "get_evidence", task_id)
    if evidence is None:
        return error_envelope("evidence_incomplete", "任务尚无当前有效证据，不能恢复", task_id=task_id)
    evidence = dict(evidence)
    actor = payload.get("actor") or "user"
    if not isinstance(actor, str) or not actor.strip():
        return error_envelope("invalid_request", "actor 必须是非空字符串", task_id=task_id, fields=["actor"])
    actor = actor.strip()
    reason = payload.get("reason") or "用户恢复挂起任务"
    if not isinstance(reason, str) or not reason.strip():
        return error_envelope("invalid_request", "reason 必须是非空字符串", task_id=task_id, fields=["reason"])
    reason = reason.strip()
    now = _now()

    evidence["suspended"] = False
    evidence["suspension"] = None
    export_allowed = bool(evidence.get("export_allowed"))
    evidence["formal_result_export_allowed"] = bool(export_allowed and evidence.get("status") == "passed")
    evidence["formal_result_export_block_reason"] = _formal_block_reason(
        str(evidence.get("status") or "not_evaluable"), suspended=False,
        export_allowed=export_allowed, reason=str(evidence.get("export_block_reason") or "当前状态不允许导出正式结果"))
    evidence["history"] = [*(evidence.get("history") or []), {
        "actor": actor, "time": now, "action": "task_resumed",
        "before": {"suspended": True, "task_status": "suspended"},
        "after": {"suspended": False, "task_status": result.get("status")},
        "reason": reason,
    }]
    _save(store, "save_evidence", task_id, evidence)

    task_payload = dict(task)
    status = str(result.get("status") or "not_evaluable")
    if status not in {item.value for item in TaskStatus}:
        status = TaskStatus.not_evaluable.value
    task_payload["status"] = status
    task_payload["updated_at"] = now
    task_payload["history"] = [*(task_payload.get("history") or []), {
        "actor": actor, "time": now, "action": "task_resumed",
        "before": {"status": "suspended", "suspension": task.get("suspension")},
        "after": {"status": status},
        "reason": reason,
    }]
    saved_task = store.save_task(task_id, task_payload)
    if hasattr(saved_task, "model_dump"):
        saved_task = saved_task.model_dump(mode="json")
    return {"task": saved_task, "evidence": evidence, "result": result}


def _dataset_public(dataset: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in dataset.items() if key != "file_path"}


def build_formal_export(store: Any, task_id: str) -> dict[str, Any]:
    """Build the formal structured export payload or an error envelope."""
    task, err = _task_or_error(store, task_id)
    if err:
        return err
    assert task is not None
    result, err = _current_result_or_error(store, task_id)
    if err:
        return err
    assert result is not None
    evidence = _get(store, "get_evidence", task_id)
    if evidence is None:
        return error_envelope("evidence_incomplete", "任务尚无当前有效证据，不能导出正式结果", task_id=task_id)
    if not evidence.get("formal_result_export_allowed"):
        return error_envelope(
            "export_not_allowed",
            str(evidence.get("formal_result_export_block_reason") or "当前结果不允许导出正式结果"),
            task_id=task_id, rule_id=str(task.get("rule_id")) if task.get("rule_id") else None,
            dataset_id=str(task.get("dataset_id")) if task.get("dataset_id") else None,
            details={"export_allowed": False,
                     "formal_result_export_allowed": False,
                     "export_block_reason": evidence.get("formal_result_export_block_reason"),
                     "status": evidence.get("status"),
                     "task_status": task.get("status"),
                     "suspended": bool(evidence.get("suspended"))},
            fields=["formal_result_export_allowed"])
    rule = _get(store, "get_rule", str(task.get("rule_id"))) or {}
    sources = task.get("data_sources") or []
    ref = sources[0] if isinstance(sources, list) and sources else {}
    dataset_id = ref.get("dataset_id") if isinstance(ref, Mapping) else ref
    dataset = _get(store, "get_dataset", str(dataset_id)) if dataset_id else {}
    dataset = dict(dataset or {})
    return {
        "export_type": "formal_result",
        "schema_version": FORMAL_EXPORT_SCHEMA_VERSION,
        "exported_at": _now(),
        "task": dict(task),
        "rule": dict(rule),
        "dataset": _dataset_public(dataset),
        "result": dict(result),
        "evidence": dict(evidence),
        "source": result.get("source"),
        "versions": {
            "contract_version": CONTRACT_VERSION,
            "rule_version": str(rule.get("version") or 1),
            "result_version": int(result.get("version") or 1),
            "calculator_version": DeterministicCalculator.calculator_version,
            "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        },
    }


FORMAL_CSV_COLUMNS = [
    "task_id", "rule_id", "rule_version", "dataset_id", "dataset_filename", "dataset_sha256",
    "source_kind", "result_id", "result_version", "evidence_id", "status", "operation", "formula",
    "x_column", "y_column", "range_x_min", "range_x_max", "range_unit",
    "peak_x", "peak_y", "peak_unit", "peak_data_row", "peak_csv_line", "peak_worksheet_row",
    "peak_cell", "worksheet", "header_row", "source_rows", "csv_lines", "worksheet_rows",
    "cell_range", "reported_value", "paper_record_value", "recomputed_value",
    "difference_absolute", "difference_relative_pct", "tolerance_type", "tolerance_value",
    "sample_count", "data_file", "exported_at",
]


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def formal_export_csv_text(payload: Mapping[str, Any]) -> str:
    task = payload.get("task") or {}
    rule = payload.get("rule") or {}
    dataset = payload.get("dataset") or {}
    result = payload.get("result") or {}
    evidence = payload.get("evidence") or {}
    source = result.get("source") or {}
    computed = result.get("result") or {}
    difference = result.get("difference") or {}
    tolerance = difference.get("tolerance") or rule.get("tolerance") or {}
    row = {
        "task_id": task.get("task_id"),
        "rule_id": result.get("rule_id") or task.get("rule_id"),
        "rule_version": (payload.get("versions") or {}).get("rule_version") or rule.get("version"),
        "dataset_id": result.get("dataset_id") or dataset.get("dataset_id"),
        "dataset_filename": dataset.get("filename") or source.get("file"),
        "dataset_sha256": dataset.get("sha256") or source.get("sha256"),
        "source_kind": source.get("source_kind") or dataset.get("source_kind"),
        "result_id": result.get("result_id"),
        "result_version": result.get("version"),
        "evidence_id": evidence.get("evidence_id"),
        "status": result.get("status"),
        "operation": result.get("operation"),
        "formula": (result.get("calculation") or {}).get("formula") or rule.get("formula"),
        "x_column": source.get("x_column"),
        "y_column": source.get("y_column"),
        "range_x_min": (result.get("range") or {}).get("x_min"),
        "range_x_max": (result.get("range") or {}).get("x_max"),
        "range_unit": (result.get("range") or {}).get("unit"),
        "peak_x": computed.get("peak_x"),
        "peak_y": computed.get("peak_y"),
        "peak_unit": computed.get("unit"),
        "peak_data_row": computed.get("peak_data_row"),
        "peak_csv_line": computed.get("peak_csv_line"),
        "peak_worksheet_row": computed.get("peak_worksheet_row"),
        "peak_cell": computed.get("peak_cell"),
        "worksheet": source.get("worksheet"),
        "header_row": source.get("header_row"),
        "source_rows": source.get("rows") or [],
        "csv_lines": source.get("csv_lines"),
        "worksheet_rows": source.get("worksheet_rows"),
        "cell_range": source.get("cell_range"),
        "reported_value": result.get("reported_value"),
        "paper_record_value": result.get("paper_record_value"),
        "recomputed_value": computed.get("peak_y"),
        "difference_absolute": difference.get("absolute"),
        "difference_relative_pct": difference.get("relative_pct"),
        "tolerance_type": tolerance.get("type") if isinstance(tolerance, Mapping) else None,
        "tolerance_value": tolerance.get("value") if isinstance(tolerance, Mapping) else None,
        "sample_count": source.get("point_count"),
        "data_file": source.get("file") or dataset.get("filename"),
        "exported_at": payload.get("exported_at"),
    }
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FORMAL_CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerow({key: _csv_cell(row.get(key)) for key in FORMAL_CSV_COLUMNS})
    return buffer.getvalue()


def report_markdown(evidence: Mapping[str, Any], result: Mapping[str, Any] | None = None) -> str:
    values = evidence.get("values") or {}
    source = evidence.get("data_source") or {}
    rule = evidence.get("rule") or {}
    paper = evidence.get("paper") or {}
    paper_source = paper.get("source") or {}
    difference = values.get("difference")
    computed = (result or {}).get("result") or {}
    result_errors = (result or {}).get("errors") or []
    paper_record = evidence.get("paper_record") or {}
    source_lines = [
        f"- 数据：{source.get('filename')}（{source.get('dataset_id')}）",
        f"- 数据 SHA-256：{source.get('sha256')}",
        f"- 数据来源类型：{source.get('source_kind')}",
        f"- 数据记录序号（不含表头）：{source.get('rows')}；范围：{source.get('row_range')}；样本数：{source.get('point_count')}",
    ]
    if source.get("source_kind") == "excel":
        source_lines.append(
            f"- Excel 工作表：{source.get('worksheet')}；表头行：{source.get('header_row')}；"
            f"工作表行号：{source.get('worksheet_rows')}；单元格范围：{source.get('cell_range')}")
    else:
        source_lines.append(f"- CSV 物理行号（含表头）：{source.get('csv_lines')}")
    lines = [
        "# PaperProbe-LabTrace 核验报告", "",
        "## 任务与来源", "",
        f"- 任务：{evidence.get('task_id')}",
        f"- 结果状态：{evidence.get('status')}",
        f"- 挂起复核：{bool(evidence.get('suspended'))}",
        f"- 规则：{evidence.get('rule_id')}",
        f"- 论文：{paper.get('title')}（DOI：{paper.get('doi') or '未提供'}）",
        f"- 论文出处：第 {paper_source.get('page', '未提供')} 页 / {paper_source.get('section', '未提供')} / {paper_source.get('figure', '未提供')}",
        f"- 原文摘录：{paper_source.get('quote', '未提供')}", "",
        "## 规则与数据", "",
        f"- 公式：{rule.get('formula')}",
        f"- 变量：{rule.get('variables')}",
        f"- 适用条件：{rule.get('conditions')}",
        f"- 规则版本：{rule.get('version')}",
        *source_lines, "",
        "## 结果", "",
        f"- 论文报告值：{values.get('reported')}",
        f"- 纸面记录值：{values.get('paper_record')}",
        f"- 纸面来源：{paper_record}",
        f"- 程序复算值：{values.get('recomputed')}",
        f"- 峰值数据记录序号（不含表头）：{computed.get('peak_data_row')}",
        f"- 峰值 CSV 物理行号（含表头）：{computed.get('peak_csv_line')}",
        f"- 峰值工作表行号：{computed.get('peak_worksheet_row')}",
        f"- 峰值单元格：{computed.get('peak_cell')}",
        f"- 差异：{difference}",
        f"- 容差：{values.get('tolerance')}",
        f"- 错误项：{result_errors}",
        f"- 处理原因：{evidence.get('reason')}", "",
        "## 证据与导出", "",
        f"- evidence_id：{evidence.get('evidence_id')}",
        f"- result_id：{evidence.get('result_id')}",
        f"- 版本：result_version={evidence.get('version')}；{evidence.get('versions')}",
        f"- 允许导出证据/报告：{evidence.get('export_allowed')}",
        f"- 证据/报告阻塞原因：{evidence.get('export_block_reason') or '无'}",
        f"- 允许导出正式结果：{evidence.get('formal_result_export_allowed')}",
        f"- 正式结果阻塞原因：{evidence.get('formal_result_export_block_reason') or '无'}",
        f"- 挂起信息：{evidence.get('suspension')}",
        f"- 历史：{evidence.get('history')}", "",
    ]
    return "\n".join(lines)
