"""HTTP routes for deterministic execution and evidence/report exports.

Mount ``router`` from ``main.py`` with ``app.state.repository`` set to the
``LocalRepository`` implementation. The route layer uses that repository's
RunStore-compatible methods so results and evidence share CRUD persistence.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from ..services.run_export import error_envelope, report_markdown, run_task

router = APIRouter(tags=["runs"])


def _store(request: Request) -> Any:
    # LocalRepository is the canonical persistence boundary wired by main.py.
    repository = getattr(request.app.state, "repository", None)
    if repository is not None:
        return repository
    # Keep compatibility for custom app factories that expose only ``store``.
    store = getattr(request.app.state, "store", None)
    if store is None:
        raise RuntimeError("app.state.repository is not configured")
    return store


def _response(value: Any):
    if isinstance(value, dict) and "error" in value:
        code = value["error"].get("code")
        status = 404 if code in {"resource_not_found", "rule_not_found", "dataset_not_found", "result_not_available"} else 409
        return JSONResponse(value, status_code=status)
    return value


@router.post("/tasks/{task_id}/run")
def run(task_id: str, request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    """Run a ready task and persist both result and evidence."""
    return _response(run_task(_store(request), task_id, payload))


@router.get("/tasks/{task_id}/result")
def result(task_id: str, request: Request):
    stored = getattr(_store(request), "get_result", lambda _id: None)(task_id)
    if not isinstance(stored, dict):
        return JSONResponse(error_envelope("result_not_available", "任务尚无计算结果", task_id=task_id), status_code=404)
    return stored


@router.get("/tasks/{task_id}/export/evidence.json")
def evidence_export(task_id: str, request: Request):
    evidence = getattr(_store(request), "get_evidence", lambda _id: None)(task_id)
    if not isinstance(evidence, dict):
        return JSONResponse(error_envelope("evidence_incomplete", "任务尚无可导出的 evidence", task_id=task_id), status_code=409)
    # Keep the export decision explicit in the response body for clients.
    if not evidence.get("export_allowed"):
        return JSONResponse(evidence, status_code=409)
    return JSONResponse(evidence, media_type="application/json")


@router.get("/tasks/{task_id}/export/report.md")
def report_export(task_id: str, request: Request):
    store = _store(request)
    evidence = getattr(store, "get_evidence", lambda _id: None)(task_id)
    if not isinstance(evidence, dict):
        return JSONResponse(error_envelope("evidence_incomplete", "任务尚无可导出的报告证据", task_id=task_id), status_code=409)
    if not evidence.get("export_allowed"):
        return JSONResponse({"error": {"code": "export_not_allowed", "message": evidence.get("export_block_reason") or "当前结果不允许导出",
                                         "details": {"export_allowed": False, "export_block_reason": evidence.get("export_block_reason")},
                                         "blocking": True, "retryable": True, "task_id": task_id,
                                         "rule_id": evidence.get("rule_id"), "dataset_id": evidence.get("dataset_id"), "fields": ["export_allowed"]}}, status_code=409)
    result = getattr(store, "get_result", lambda _id: None)(task_id)
    body = report_markdown(evidence, result if isinstance(result, dict) else None)
    return PlainTextResponse(body, media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{task_id}-report.md"'})
