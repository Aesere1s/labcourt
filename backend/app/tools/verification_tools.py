"""Read-only Agent tools backed by persisted deterministic results.

The functions in this module deliberately expose persisted task/result data only.
They never confirm rules, run calculations, mutate task data, paper records or
export files.  Every numeric value is copied from the saved current Result.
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
    """Write the call log through either repository or its JsonStore."""
    logger = getattr(store, "append_log", None)
    if callable(logger):
        try:
            logger(record, filename="calls.jsonl")
            return
        except TypeError:
            logger(record)
            return
    underlying = getattr(store, "store", None)
    logger = getattr(underlying, "append_log", None)
    if callable(logger):
        logger(record, filename="calls.jsonl")


def _log(store: VerificationStore, *, tool: str, task_id: str,
         question: str | None, success: bool, error_code: str | None = None,
         result_status: str | None = None, result_version: int | None = None,
         result_id: str | None = None, evidence_id: str | None = None,
         task_status: str | None = None) -> None:
    record = {
        "time": _now(),
        "tool": tool,
        "task_id": task_id,
        "question": question,
        "success": success,
        "error_code": error_code,
        "task_status": task_status,
        "result_status": result_status,
        "result_version": result_version,
        "result_id": result_id,
        "evidence_id": evidence_id,
        "read_only": True,
    }
    try:
        _append_log(store, record)
    except Exception:
        # Agent logging must never break a read-only query.
        pass


def _error(code: str, message: str, *, task_id: str, details: Mapping[str, Any] | None = None,
           fields: list[str] | None = None) -> dict[str, Any]:
    value = error_envelope(code, message, task_id=task_id, details=details, fields=fields,
                           blocking=True, retryable=True)
    if fields:
        value["error"]["fields"] = list(fields)
    return value


def _stored_summary(calculation: Mapping[str, Any]) -> dict[str, Any]:
    """Project result fields without deriving or recomputing any number."""
    computed = _mapping(calculation.get("result")) or {}
    difference = calculation.get("difference")
    source = _mapping(calculation.get("source")) or {}
    calculation_info = _mapping(calculation.get("calculation")) or {}
    return {
        "result_id": calculation.get("result_id"),
        "result_version": int(calculation.get("version") or 1),
        "is_current": not bool(calculation.get("superseded", False)),
        "reported_value": calculation.get("reported_value"),
        "paper_record_value": calculation.get("paper_record_value"),
        "recomputed_value": computed.get("peak_y"),
        "peak_x": computed.get("peak_x"),
        "peak_data_row": computed.get("peak_data_row"),
        "peak_csv_line": computed.get("peak_csv_line"),
        "peak_worksheet_row": computed.get("peak_worksheet_row"),
        "peak_cell": computed.get("peak_cell"),
        "difference": difference,
        "tolerance": _mapping(difference).get("tolerance") if _mapping(difference) else None,
        "formula": calculation_info.get("formula"),
        "calculation_steps": calculation_info.get("steps"),
        "paper_source": calculation.get("rule_source"),
        "paper_record": calculation.get("paper_record"),
        "data_file": source.get("file"),
        "dataset_id": source.get("dataset_id"),
        "source_kind": source.get("source_kind"),
        "columns": {
            "x": source.get("x_column"),
            "y": source.get("y_column"),
        },
        "rows": source.get("rows", []),
        "row_range": source.get("row_range", []),
        "row_number_basis": source.get("row_number_basis"),
        "csv_lines": source.get("csv_lines"),
        "csv_line_number_basis": source.get("csv_line_number_basis"),
        "worksheet": source.get("worksheet"),
        "worksheet_rows": source.get("worksheet_rows"),
        "header_row": source.get("header_row"),
        "cell_range": source.get("cell_range"),
        "sample_count": source.get("point_count", 0),
        "errors": calculation.get("errors") or [],
    }


def _export_eligibility(evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    evidence = evidence or {}
    return {
        "evidence_export_allowed": bool(evidence.get("export_allowed", False)),
        "evidence_export_block_reason": evidence.get("export_block_reason"),
        "formal_result_export_allowed": bool(evidence.get("formal_result_export_allowed", False)),
        "formal_result_export_block_reason": evidence.get("formal_result_export_block_reason"),
        "suspended": bool(evidence.get("suspended", False)),
    }


def _versions(store: VerificationStore, task_id: str, current_result_id: str | None) -> list[dict[str, Any]]:
    lister = getattr(store, "list_results", None)
    if not callable(lister):
        return []
    items = []
    for item in lister(task_id):
        if not isinstance(item, Mapping):
            continue
        items.append({
            "result_id": item.get("result_id"),
            "version": int(item.get("version") or 1),
            "status": item.get("status"),
            "superseded": bool(item.get("superseded", False)),
            "superseded_reason": item.get("superseded_reason"),
            "created_at": item.get("created_at"),
            "is_current": bool(current_result_id and item.get("result_id") == current_result_id),
        })
    return items


def _previous_versions(versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in versions if not item.get("is_current")]


def _next_action(status: str, calculation: Mapping[str, Any], *, task_status: str | None = None,
                 suspended: bool = False) -> str:
    if suspended or task_status == "suspended":
        return "任务已挂起复核：保留原值，待人工复核后再恢复任务或修改后重新运行。"
    if status == "different":
        return "检查数据筛选条件、单位、论文舍入规则和原始记录；保留原值并人工复核。"
    if status == "passed":
        return "查看证据来源，必要时导出报告或正式结果。"
    if status == "computed":
        return "补充论文报告值后再进行差异比较。"
    if status == "not_evaluable":
        errors = calculation.get("errors") or []
        if errors and isinstance(errors[0], Mapping):
            return f"先处理计算阻塞原因：{errors[0].get('message')}"
        return "补充规则或数据后重新运行。"
    return "查看任务规则和数据映射，确认后再运行。"


def _superseded_error(store: VerificationStore, task_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    lister = getattr(store, "list_results", None)
    history = [dict(item) for item in lister(task_id)] if callable(lister) else []
    versions = _versions(store, task_id, None)
    latest = history[-1] if history else {}
    error = _error(
        "result_not_current", "当前没有有效计算结果；已有结果均已失效，旧版本数字不可引用",
        task_id=task_id,
        details={"latest_superseded_version": int(latest.get("version") or 1),
                 "latest_superseded_result_id": latest.get("result_id"),
                 "superseded_reason": latest.get("superseded_reason"),
                 "available_versions": versions},
        fields=["task.current_result_id"],
    )
    return error, versions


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
    evidence = _mapping(store.get_evidence(task_id))
    response: dict[str, Any] = {
        "task_id": task_id,
        "status": (calculation or {}).get("status", task.get("status")),
        "task_status": task.get("status"),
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
        response["current_result_available"] = True
        response.update(_stored_summary(calculation))
        response["export_eligibility"] = _export_eligibility(evidence)
        response["suspended"] = bool((evidence or {}).get("suspended", False))
        response["suspension"] = (evidence or {}).get("suspension")
        versions = _versions(store, task_id, str(calculation.get("result_id") or ""))
        response["versions"] = versions
        response["previous_versions"] = _previous_versions(versions)
        response["next_action"] = _next_action(
            str(calculation.get("status")), calculation,
            task_status=task.get("status"), suspended=bool((evidence or {}).get("suspended", False)))
        _log(store, tool="get_verification_task", task_id=task_id, question=None, success=True,
             result_status=str(calculation.get("status")), result_version=int(calculation.get("version") or 1),
             result_id=str(calculation.get("result_id")), evidence_id=task.get("evidence_id"),
             task_status=task.get("status"))
    else:
        versions = _versions(store, task_id, None)
        response["current_result_available"] = False
        response["versions"] = versions
        response["message"] = ("当前没有有效计算结果；已有结果均已失效" if versions
                               else "当前没有可引用的确定性计算结果")
        _log(store, tool="get_verification_task", task_id=task_id, question=None, success=True,
             task_status=task.get("status"))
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
        versions = _versions(store, task_id, None)
        if versions:
            result, _ = _superseded_error(store, task_id)
            latest = versions[-1] if versions else {}
            _log(store, tool="get_verification_result", task_id=task_id, question=None, success=False,
                 error_code="result_not_current", result_status=latest.get("status"),
                 result_version=latest.get("version"), result_id=latest.get("result_id"),
                 task_status=task.get("status"))
            return result
        result = _error("result_not_available", "任务尚无确定性计算结果", task_id=task_id)
        _log(store, tool="get_verification_result", task_id=task_id, question=None,
             success=False, error_code="result_not_available", task_status=task.get("status"))
        return result
    evidence = _mapping(store.get_evidence(task_id))
    versions = _versions(store, task_id, str(calculation.get("result_id") or ""))
    response = {
        "task_id": task_id,
        "status": calculation.get("status", task.get("status")),
        "task_status": task.get("status"),
        "answer_basis": "deterministic_tool_result",
        "current_result_available": True,
        "is_current": True,
        "result": calculation,
        **_stored_summary(calculation),
        "export_eligibility": _export_eligibility(evidence),
        "suspended": bool((evidence or {}).get("suspended", False)),
        "suspension": (evidence or {}).get("suspension"),
        "versions": versions,
        "previous_versions": _previous_versions(versions),
        "next_action": _next_action(
            str(calculation.get("status")), calculation,
            task_status=task.get("status"), suspended=bool((evidence or {}).get("suspended", False))),
        "evidence_id": evidence.get("evidence_id") if evidence else task.get("evidence_id"),
        "evidence": evidence,
        "read_only": True,
    }
    _log(store, tool="get_verification_result", task_id=task_id, question=None, success=True,
         result_status=str(calculation.get("status")), result_version=int(calculation.get("version") or 1),
         result_id=str(calculation.get("result_id")), evidence_id=response["evidence_id"],
         task_status=task.get("status"))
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
        versions = _versions(store, task_id, None)
        if versions:
            result, _ = _superseded_error(store, task_id)
            result["error"]["message"] = "当前没有可引用的有效计算结果；旧版本已失效，不能引用旧版本数字"
            latest = versions[-1] if versions else {}
            _log(store, tool="explain_verification_result", task_id=task_id, question=question,
                 success=False, error_code="result_not_current", result_status=latest.get("status"),
                 result_version=latest.get("version"), result_id=latest.get("result_id"),
                 task_status=task.get("status"))
            return result
        result = _error("result_not_available", "当前没有可引用的确定性计算结果", task_id=task_id)
        _log(store, tool="explain_verification_result", task_id=task_id, question=question,
             success=False, error_code="result_not_available", task_status=task.get("status"))
        return result
    evidence = _mapping(store.get_evidence(task_id))
    summary = _stored_summary(calculation)
    versions = _versions(store, task_id, str(calculation.get("result_id") or ""))
    response = {
        "task_id": task_id,
        "question": question,
        "status": calculation.get("status", task.get("status")),
        "task_status": task.get("status"),
        "answer_basis": "deterministic_tool_result",
        "current_result_available": True,
        "is_current": True,
        "result_id": calculation.get("result_id"),
        "result_version": int(calculation.get("version") or 1),
        "summary": summary,
        "paper_record": calculation.get("paper_record"),
        "export_eligibility": _export_eligibility(evidence),
        "suspended": bool((evidence or {}).get("suspended", False)),
        "suspension": (evidence or {}).get("suspension"),
        "versions": versions,
        "previous_versions": _previous_versions(versions),
        "next_action": _next_action(
            str(calculation.get("status")), calculation,
            task_status=task.get("status"), suspended=bool((evidence or {}).get("suspended", False))),
        "evidence_id": evidence.get("evidence_id") if evidence else task.get("evidence_id"),
        "read_only": True,
    }
    _log(store, tool="explain_verification_result", task_id=task_id, question=question, success=True,
         result_status=str(calculation.get("status")), result_version=int(calculation.get("version") or 1),
         result_id=str(calculation.get("result_id")), evidence_id=response["evidence_id"],
         task_status=task.get("status"))
    return response


__all__ = ["VerificationStore", "get_verification_task", "get_verification_result", "explain_verification_result"]
