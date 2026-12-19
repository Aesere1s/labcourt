"""Read-only HTTP adapter for Open WebUI Agent tools."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from app.services.local_repository import LocalRepository
from app.tools.verification_tools import (
    explain_verification_result,
    get_verification_result,
    get_verification_task,
)

router = APIRouter(prefix="/agent/tools", tags=["agent-tools"])


def _repository(request: Request) -> LocalRepository:
    repository = getattr(request.app.state, "repository", None)
    if repository is None:
        repository = LocalRepository()
        request.app.state.repository = repository
        request.app.state.store = repository.store
    return repository


def _json(value: dict[str, Any]):
    status = 200
    error = value.get("error") if isinstance(value, dict) else None
    if error:
        status = 404 if error.get("code") in {"resource_not_found", "result_not_available"} else 409
    return JSONResponse(value, status_code=status)


@router.get("/verification-task/{task_id}")
def verification_task(task_id: str, request: Request):
    return _json(get_verification_task(task_id, repository=_repository(request)))


@router.get("/verification-result/{task_id}")
def verification_result(task_id: str, request: Request):
    return _json(get_verification_result(task_id, repository=_repository(request)))


@router.post("/explain-verification-result/{task_id}")
def explain_result(task_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    question = str(payload.get("question") or "请解释当前核验结果")
    return _json(explain_verification_result(task_id, question, repository=_repository(request)))
