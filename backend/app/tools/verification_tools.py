"""Read-only Agent tools backed by persisted deterministic results.

The functions in this module deliberately expose persisted task/result data only.
They never confirm rules, run calculations, mutate task data, or export files.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Protocol

from app.services.local_repository import LocalRepository
from app.services.run_export import error_envelope


class VerificationStore(Protocol):
    """Minimal read/log protocol accepted by the Agent tools.

    ``LocalRepository`` implements the reads; its ``JsonStore`` is used for
    logging through the adapter below.  Test stores may implement ``append_log``
    directly.
    """

    def get_task(self, task_id: str) -> Mapping[str, Any] | None: ...
    def get_result(self, task_id: str) -> Mapping[str, Any] | None: ...
    def get_evidence(self, task_id: str) -> Mapping[str, Any] | None: ...

    def append_log(self, record: dict[str, Any], filename: str = "calls.jsonl") -> None: ...


def _store(repository: VerificationStore | None = None) -> VerificationStore:
    return repository or LocalRepository()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _mapping(value: Any) -> Mapping[str, Any] | None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return value if isinstance(value, Mapping) else None


def _append_log(store: VerificationStore, record: dict[str, Any]) -> None:
    """Write the call log through either repository or its JsonStore.

    LocalRepository intentionally keeps JsonStore as its persistence detail, so
    support both that shape and the tiny direct protocol used by integrations.
    """
    logger = getattr(store, "append_log", None)
    if callable(logger):
        logger(record)
        return
    underlying = getattr(store, "store", None)
    logger = getattr(underlying, "append_log", None)
    if callable(logger):
        logger(record)


def _log(store: VerificationStore, *, tool: str, task_id: str,
         question: str | None, success: bool, error_code: str | None = None) -> None:
    _append_log(store, {
        "time": _now(),
        "tool": tool,
        "task_id": task_id,
        "question": question,
        "success": success,
        "error_code": error_code,
        "read_only": True,
    })


def _error(code: str, message: str, *, task_id: str) -> dict[str, Any]:
    return error_envelope(code, message, task_id=task_id, blocking=True, retryable=True)


def _stored_summary(calculation: Mapping[str, Any]) -> dict[str, Any]:
    """Project result fields without deriving or recomputing any number."""
    computed = _mapping(calculation.get("result")) or {}
    difference = calculation.get("difference")
    source = _mapping(calculation.get("source")) or {}
    calculation_info = _mapping(calculation.get("calculation")) or {}
    return {
        "reported_value": calculation.get("reported_value"),
        "paper_record_value": calculation.get("paper_record_value"),
        "recomputed_value": computed.get("peak_y"),
        "peak_x": computed.get("peak_x"),
        "difference": difference,
        "tolerance": _mapping(difference).get("tolerance") if _mapping(difference) else None,
        "formula": calculation_info.get("formula"),
        "paper_source": calculation.get("rule_source"),
        "data_file": source.get("file"),
        "dataset_id": source.get("dataset_id"),
        "columns": {
            "x": source.get("x_column"),
            "y": source.get("y_column"),
        },
        "rows": source.get("rows", []),
        "row_range": source.get("row_range", []),
        "sample_count": source.get("point_count", 0),
    }


def _next_action(status: str, calculation: Mapping[str, Any]) -> str:
    if status == "different":
        return "检查数据筛选条件、单位、论文舍入规则和原始记录；保留原值并人工复核。"
    if status == "passed":
        return "查看证据来源，必要时导出报告。"
    if status == "computed":
        return "补充论文报告值后再进行差异比较。"
    if status == "not_evaluable":
        errors = calculation.get("errors") or []
        if errors and isinstance(errors[0], Mapping):
            return f"先处理计算阻塞原因：{errors[0].get('message')}"
        return "补充规则或数据后重新运行。"
    return "查看任务规则和数据映射，确认后再运行。"


def get_verification_task(task_id: str, *, repository: VerificationStore | None = None) -> dict[str, Any]:
    """Return persisted task context without changing any persisted object."""
    store = _store(repository)
    task = _mapping(store.get_task(task_id))
    if task is None:
        result = _error("resource_not_found", "任务不存在", task_id=task_id)
        _log(store, tool="get_verification_task", task_id=task_id, question=None,
             success=False, error_code="resource_not_found")
        return result

    calculation = _mapping(store.get_result(task_id))
    response: dict[str, Any] = {
        "task_id": task_id,
        "status": (calculation or {}).get("status", task.get("status")),
        "paper": task.get("paper"),
        "target": task.get("target"),
        "rule_id": task.get("rule_id"),
        "data_sources": task.get("data_sources", []),
        "record_id": task.get("record_id"),
        "evidence_id": task.get("evidence_id"),
        "read_only": True,
    }
    if calculation is not None:
        response["answer_basis"] = "deterministic_tool_result"
        response.update(_stored_summary(calculation))
        response["next_action"] = _next_action(str(calculation.get("status")), calculation)
    _log(store, tool="get_verification_task", task_id=task_id, question=None, success=True)
    return response


def get_verification_result(task_id: str, *, repository: VerificationStore | None = None) -> dict[str, Any]:
    """Return the persisted deterministic result and grounded summary."""
    store = _store(repository)
    task = _mapping(store.get_task(task_id))
    if task is None:
        result = _error("resource_not_found", "任务不存在", task_id=task_id)
        _log(store, tool="get_verification_result", task_id=task_id, question=None,
             success=False, error_code="resource_not_found")
        return result
    calculation = _mapping(store.get_result(task_id))
    if calculation is None:
        result = _error("result_not_available", "任务尚无确定性计算结果", task_id=task_id)
        _log(store, tool="get_verification_result", task_id=task_id, question=None,
             success=False, error_code="result_not_available")
        return result
    evidence = _mapping(store.get_evidence(task_id))
    response = {
        "task_id": task_id,
        "status": calculation.get("status", task.get("status")),
        "answer_basis": "deterministic_tool_result",
        "result": calculation,
        **_stored_summary(calculation),
        "next_action": _next_action(str(calculation.get("status")), calculation),
        "evidence_id": evidence.get("evidence_id") if evidence else task.get("evidence_id"),
        "evidence": evidence,
        "read_only": True,
    }
    _log(store, tool="get_verification_result", task_id=task_id, question=None, success=True)
    return response


def explain_verification_result(task_id: str, question: str, *,
                               repository: VerificationStore | None = None) -> dict[str, Any]:
    """Explain a result using only values persisted by deterministic execution."""
    store = _store(repository)
    task = _mapping(store.get_task(task_id))
    if task is None:
        result = _error("resource_not_found", "任务不存在", task_id=task_id)
        _log(store, tool="explain_verification_result", task_id=task_id, question=question,
             success=False, error_code="resource_not_found")
        return result
    calculation = _mapping(store.get_result(task_id))
    if calculation is None:
        result = _error("result_not_available", "当前没有可引用的确定性计算结果", task_id=task_id)
        _log(store, tool="explain_verification_result", task_id=task_id, question=question,
             success=False, error_code="result_not_available")
        return result
    evidence = _mapping(store.get_evidence(task_id))
    summary = _stored_summary(calculation)
    response = {
        "task_id": task_id,
        "question": question,
        "status": calculation.get("status", task.get("status")),
        "answer_basis": "deterministic_tool_result",
        "summary": summary,
        "next_action": _next_action(str(calculation.get("status")), calculation),
        "evidence_id": evidence.get("evidence_id") if evidence else task.get("evidence_id"),
        "read_only": True,
    }
    _log(store, tool="explain_verification_result", task_id=task_id, question=question, success=True)
    return response


__all__ = ["VerificationStore", "get_verification_task", "get_verification_result", "explain_verification_result"]
