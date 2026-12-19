"""HTTP routes for deterministic execution, version history, suspension and exports."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from ..services.run_export import (
    build_formal_export,
    error_envelope,
    formal_export_csv_text,
    report_markdown,
    resume_task,
    run_task,
    suspend_task,
)

router = APIRouter(tags=["runs"])

ERROR_STATUS = {
    "resource_not_found": 404,
    "rule_not_found": 404,
    "dataset_not_found": 404,
    "result_not_available": 404,
    "paper_record_not_found": 404,
    "paper_field_not_found": 404,
    "evidence_incomplete": 409,
    "result_not_current": 409,
    "export_not_allowed": 409,
    "task_state_conflict": 409,
    "task_not_ready": 409,
    "rule_not_confirmed": 409,
    "paper_field_not_confirmed": 409,
    "paper_field_ambiguous": 409,
    "paper_field_invalid": 409,
    "invalid_request": 400,
}


def _store(request: Request) -> Any:
    repository = getattr(request.app.state, "repository", None)
    if repository is not None:
        return repository
    store = getattr(request.app.state, "store", None)
    if store is None:
        raise RuntimeError("app.state.repository is not configured")
    return store


def _status_for_code(code: str | None) -> int:
    return ERROR_STATUS.get(str(code), 409)


def _response(value: Any):
    if isinstance(value, dict) and "error" in value:
        code = value["error"].get("code")
        return JSONResponse(value, status_code=_status_for_code(str(code)))
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return JSONResponse(value)


def _export_error(code: str, message: str, *, task_id: str, evidence: dict[str, Any] | None = None,
                  details: dict[str, Any] | None = None) -> JSONResponse:
    payload_details = dict(details or {})
    if evidence:
        payload_details.setdefault("export_allowed", evidence.get("export_allowed"))
        payload_details.setdefault("export_block_reason", evidence.get("export_block_reason"))
        payload_details.setdefault("formal_result_export_allowed", evidence.get("formal_result_export_allowed"))
        payload_details.setdefault("formal_result_export_block_reason", evidence.get("formal_result_export_block_reason"))
        payload_details.setdefault("status", evidence.get("status"))
        payload_details.setdefault("suspended", evidence.get("suspended"))
    envelope = error_envelope(code, message, task_id=task_id,
                              rule_id=(evidence or {}).get("rule_id"),
                              dataset_id=(evidence or {}).get("dataset_id"),
                              details=payload_details, fields=["export_allowed"])
    return JSONResponse(envelope, status_code=_status_for_code(code))


@router.post("/tasks/{task_id}/run")
def run(task_id: str, request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    """Run a ready task and persist a new Result/Evidence version."""
    return _response(run_task(_store(request), task_id, payload))


@router.get("/tasks/{task_id}/result")
def result(task_id: str, request: Request):
    store = _store(request)
    stored = getattr(store, "get_result", lambda _id: None)(task_id)
    if not isinstance(stored, dict):
        lister = getattr(store, "list_results", lambda _id: []) or (lambda _id: [])
        history = [item for item in lister(task_id) if isinstance(item, dict)]
        if history:
            latest = history[-1]
            return JSONResponse(error_envelope(
                "result_not_current", "当前没有有效计算结果；已有结果均已失效，旧结果不可当作当前结果",
                task_id=task_id,
                details={"latest_superseded_version": int(latest.get("version") or 1),
                         "latest_superseded_result_id": latest.get("result_id"),
                         "superseded_reason": latest.get("superseded_reason")},
                fields=["task.current_result_id"]), status_code=409)
        return JSONResponse(error_envelope("result_not_available", "任务尚无计算结果", task_id=task_id),
                            status_code=404)
    return JSONResponse(stored)


@router.get("/tasks/{task_id}/results")
def result_history(task_id: str, request: Request):
    """Expose result version history; superseded items are clearly flagged and never current."""
    store = _store(request)
    task = getattr(store, "get_task", lambda _id: None)(task_id)
    if task is None:
        return JSONResponse(error_envelope("resource_not_found", "任务不存在", task_id=task_id), status_code=404)
    lister = getattr(store, "list_results", lambda _id: []) or (lambda _id: [])
    items = [item for item in lister(task_id) if isinstance(item, dict)]
    return JSONResponse({
        "task_id": task_id,
        "current_result_id": task.get("current_result_id"),
        "result_version": int(task.get("result_version") or 0),
        "items": items,
    })


@router.post("/tasks/{task_id}/suspend")
def suspend(task_id: str, request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    return _response(suspend_task(_store(request), task_id, payload))


@router.post("/tasks/{task_id}/resume")
def resume(task_id: str, request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    return _response(resume_task(_store(request), task_id, payload))


@router.get("/tasks/{task_id}/export/evidence.json")
def evidence_export(task_id: str, request: Request):
    store = _store(request)
    evidence = getattr(store, "get_evidence", lambda _id: None)(task_id)
    if not isinstance(evidence, dict):
        lister = getattr(store, "list_evidence", lambda _id: []) or (lambda _id: [])
        history = [item for item in lister(task_id) if isinstance(item, dict)]
        if history:
            return JSONResponse(error_envelope(
                "export_not_allowed", "当前没有有效证据；已有证据均已失效，请重新运行",
                task_id=task_id, details={"reason": "only_superseded_evidence"},
                fields=["export_allowed"]), status_code=409)
        return JSONResponse(error_envelope("evidence_incomplete", "任务尚无可导出的 evidence", task_id=task_id),
                            status_code=409)
    if not evidence.get("export_allowed"):
        return _export_error("export_not_allowed",
                             str(evidence.get("export_block_reason") or "当前证据不允许导出"),
                             task_id=task_id, evidence=evidence)
    return JSONResponse(evidence, media_type="application/json")


@router.get("/tasks/{task_id}/export/report.md")
def report_export(task_id: str, request: Request):
    store = _store(request)
    evidence = getattr(store, "get_evidence", lambda _id: None)(task_id)
    if not isinstance(evidence, dict):
        lister = getattr(store, "list_evidence", lambda _id: []) or (lambda _id: [])
        history = [item for item in lister(task_id) if isinstance(item, dict)]
        if history:
            return JSONResponse(error_envelope(
                "export_not_allowed", "当前没有有效证据；已有证据均已失效，请重新运行",
                task_id=task_id, details={"reason": "only_superseded_evidence"},
                fields=["export_allowed"]), status_code=409)
        return JSONResponse(error_envelope("evidence_incomplete", "任务尚无可导出的报告证据", task_id=task_id),
                            status_code=409)
    if not evidence.get("export_allowed"):
        return _export_error("export_not_allowed",
                             str(evidence.get("export_block_reason") or "当前结果不允许导出"),
                             task_id=task_id, evidence=evidence)
    result = getattr(store, "get_result", lambda _id: None)(task_id)
    body = report_markdown(evidence, result if isinstance(result, dict) else None)
    return PlainTextResponse(body, media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{task_id}-report.md"'})


@router.get("/tasks/{task_id}/export/results.json")
def formal_results_json(task_id: str, request: Request):
    payload = build_formal_export(_store(request), task_id)
    if isinstance(payload, dict) and "error" in payload:
        return _response(payload)
    return JSONResponse(payload, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{task_id}-result.json"'})


@router.get("/tasks/{task_id}/export/results.csv")
def formal_results_csv(task_id: str, request: Request):
    payload = build_formal_export(_store(request), task_id)
    if isinstance(payload, dict) and "error" in payload:
        return _response(payload)
    text = formal_export_csv_text(payload)
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{task_id}-result.csv"'})
