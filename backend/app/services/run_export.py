"""Deterministic task execution and evidence/report export service.

The service deliberately talks to a small store interface so the persistence
implementation can be supplied by the CRUD module through ``app.state.store``.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol

from .deterministic_calculator import CalculationFailure, DeterministicCalculator

CONTRACT_VERSION = "paperprobe-contract-0.1"
EVIDENCE_SCHEMA_VERSION = "paperprobe-evidence-0.1"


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
    def get_result(self, task_id: str): return self.results.get(task_id)
    def save_result(self, task_id: str, result: Mapping[str, Any]): self.results[task_id] = dict(result)
    def get_evidence(self, task_id: str): return self.evidence.get(task_id)
    def save_evidence(self, task_id: str, evidence: Mapping[str, Any]): self.evidence[task_id] = dict(evidence)
    def append_log(self, record: Mapping[str, Any], filename: str = "calls.jsonl"): self.logs.append(dict(record))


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
                                                rule_id=str(rule_id), dataset_id=str(dataset_id) if dataset_id else None)
    return task, rule, dataset, None


def build_evidence(task: Mapping[str, Any], rule: Mapping[str, Any], dataset: Mapping[str, Any],
                   result: Mapping[str, Any]) -> dict[str, Any]:
    source = result.get("source") or {}
    difference = result.get("difference")
    status = str(result.get("status") or "not_evaluable")
    blocking_errors = [e for e in result.get("errors", []) if isinstance(e, Mapping) and e.get("blocking", True)]
    export_allowed = bool(status in {"computed", "passed", "different"} and source and not blocking_errors
                         and rule.get("status") == "confirmed" and rule.get("user_confirmed") is True)
    reason = "" if export_allowed else (
        "结果含阻塞错误" if blocking_errors else "结果不可导出：尚未形成可复核证据")
    data_source = {"dataset_id": dataset.get("dataset_id"), "filename": dataset.get("filename") or "data.csv",
                   "sha256": dataset.get("sha256") or source.get("sha256"), "rows": source.get("rows") or [],
                   "row_range": source.get("row_range") or [], "point_count": source.get("point_count", 0)}

    paper = task.get("paper") or {}
    paper_source = rule.get("paper_source") or {}
    paper_out = {"title": paper.get("title") or paper_source.get("document") or "未命名论文",
                 "doi": paper.get("doi"), "file_sha256": paper.get("file_sha256") or hashlib.sha256(b"").hexdigest(),
                 "source": paper_source}
    paper_record_value = result.get("paper_record_value")
    paper_record = None if paper_record_value is None and not task.get("record_id") else {
        "record_id": str(task.get("record_id") or "paper_record"),
        **({"source": "task.record_id"} if task.get("record_id") else {})}
    return {"evidence_id": task.get("evidence_id") or f"evidence_{result.get('result_id')}",
            "task_id": task.get("task_id"), "rule_id": rule.get("rule_id"),
            "dataset_id": dataset.get("dataset_id"), "paper": paper_out,
            "rule": {"formula": rule.get("formula") or "", "variables": rule.get("variables") or [],
                     "conditions": rule.get("conditions") or [], "confirmed_by_user": True,
                     "confirmed_by": rule.get("confirmed_by") or "user", "confirmed_at": rule.get("confirmed_at") or _now(),
                     "version": int(rule.get("version") or 1)}, "data_source": data_source,
            "values": {"reported": result.get("reported_value"), "paper_record": paper_record_value,
                       "recomputed": (result.get("result") or {}).get("peak_y") if result.get("result") else None,
                       "difference": ({k: difference.get(k) for k in ("absolute", "relative_pct", "relative_difference_undefined")}
                                     if difference else None), "tolerance": (difference or {}).get("tolerance") if difference else rule.get("tolerance")},

            "paper_record": paper_record, "history": [*task.get("history", []), {
                "actor": "system",
                "time": _now(),
                "action": "deterministic_run",
                "before": None,
                "after": {"status": status, "result_id": result.get("result_id")},
                "reason": "确定性计算生成证据"
            }], "status": status,
            "reason": reason or "确定性计算完成", "export_allowed": export_allowed,
            "export_block_reason": None if export_allowed else reason,
            "versions": {"schema_version": EVIDENCE_SCHEMA_VERSION, "contract_version": CONTRACT_VERSION,
                         "rule_version": str(rule.get("version") or 1), "calculator_version": DeterministicCalculator.calculator_version}}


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
    if task.get("status") not in {"ready_to_run", "rule_confirmed", "computed", "passed", "different", "not_evaluable"}:
        err = error_envelope("task_not_ready", "任务尚未准备好运行", task_id=task_id,
                             rule_id=str(rule.get("rule_id")), details={"status": task.get("status")})
        _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                        evidence_id=None, payload=payload, status="blocked", error=err.get("error"))
        return err
    try:
        result = DeterministicCalculator().calculate(rule=rule, dataset=dataset, task_id=task_id,
            x_min=payload.get("x_min"), x_max=payload.get("x_max"), reported_value=payload.get("reported_value"),
            paper_record_value=payload.get("paper_record_value"), range_unit=payload.get("range_unit"),
            result_id=payload.get("result_id"))
    except CalculationFailure as exc:
        err = exc.as_dict()
        _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                        evidence_id=None, payload=payload, status="failed", error=err.get("error"))
        return err
    _save(store, "save_result", task_id, result)
    evidence = build_evidence(task, rule, dataset, result)
    _save(store, "save_evidence", task_id, evidence)
    update_status = getattr(store, "update_task_status", None)
    if callable(update_status):
        update_status(task_id, str(result.get("status") or "not_evaluable"), evidence_id=evidence.get("evidence_id"))
    _append_run_log(store, task_id=task_id, task=task, rule=rule, dataset=dataset,
                    evidence_id=evidence.get("evidence_id"), payload=payload,
                    status=str(result.get("status") or "not_evaluable"), result=result)
    return result


def report_markdown(evidence: Mapping[str, Any], result: Mapping[str, Any] | None = None) -> str:
    values = evidence.get("values") or {}
    source = evidence.get("data_source") or {}
    rule = evidence.get("rule") or {}
    paper = evidence.get("paper") or {}
    paper_source = paper.get("source") or {}
    difference = values.get("difference")
    lines = [
        "# PaperProbe-LabTrace 核验报告", "",
        "## 任务与来源", "",
        f"- 任务：{evidence.get('task_id')}",
        f"- 状态：{evidence.get('status')}",
        f"- 规则：{evidence.get('rule_id')}",
        f"- 论文：{paper.get('title')}（DOI：{paper.get('doi') or '未提供'}）",
        f"- 论文出处：第 {paper_source.get('page', '未提供')} 页 / {paper_source.get('section', '未提供')} / {paper_source.get('figure', '未提供')}",
        f"- 原文摘录：{paper_source.get('quote', '未提供')}", "",
        "## 规则与数据", "",
        f"- 公式：{rule.get('formula')}",
        f"- 变量：{rule.get('variables')}",
        f"- 适用条件：{rule.get('conditions')}",
        f"- 规则版本：{rule.get('version')}",
        f"- 数据：{source.get('filename')}（{source.get('dataset_id')}）",
        f"- 数据 SHA-256：{source.get('sha256')}",
        f"- 使用行：{source.get('rows')}；行范围：{source.get('row_range')}；样本数：{source.get('point_count')}", "",
        "## 结果", "",
        f"- 论文报告值：{values.get('reported')}",
        f"- 纸面记录值：{values.get('paper_record')}",
        f"- 程序复算值：{values.get('recomputed')}",
        f"- 差异：{difference}",
        f"- 容差：{values.get('tolerance')}",
        f"- 处理原因：{evidence.get('reason')}", "",
        "## 证据与导出", "",
        f"- evidence_id：{evidence.get('evidence_id')}",
        f"- 允许导出：{evidence.get('export_allowed')}",
        f"- 阻塞原因：{evidence.get('export_block_reason') or '无'}",
        f"- 版本：{evidence.get('versions')}",
        f"- 历史：{evidence.get('history')}", "",
    ]
    return "\n".join(lines)
