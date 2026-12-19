"""Backend routes for paper records (no OCR, no bbox drawing, no image upload UI)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from app.models import PaperRecordDocument
from app.services import paper_record_service as service
from app.services.local_repository import LocalRepository
from app.services.paper_record_service import PaperRecordError
from app.services.run_export import error_envelope

router = APIRouter(tags=["paper-records"])


def _repo(request: Request) -> LocalRepository:
    repository = getattr(request.app.state, "repository", None)
    if repository is None:
        repository = LocalRepository()
        request.app.state.repository = repository
        request.app.state.store = repository.store
    return repository


def _json(value: Any, status: int = 200):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return JSONResponse(value, status_code=status)


def _error(exc: PaperRecordError):
    return JSONResponse(
        error_envelope(exc.code, exc.message, details=exc.details, fields=exc.fields,
                       blocking=True, retryable=True),
        status_code=exc.status_code,
    )


@router.post("/paper-records")
def create_paper_record(request: Request, payload: dict[str, Any] = Body(...)):
    try:
        return _json(service.create_record(_repo(request), payload), 201)
    except PaperRecordError as exc:
        return _error(exc)
    except (ValueError, TypeError) as exc:
        return _json(error_envelope("invalid_request", f"纸面记录字段无效: {exc}", fields=["paper_record"]), 400)


@router.get("/paper-records")
def list_paper_records(request: Request):
    return {"items": service.list_records(_repo(request))}


@router.get("/paper-records/{record_id}")
def get_paper_record(record_id: str, request: Request):
    try:
        return _json(service.get_record(_repo(request), record_id))
    except PaperRecordError as exc:
        return _error(exc)


@router.get("/paper-records/{record_id}/history")
def paper_record_history(record_id: str, request: Request):
    try:
        record = service.get_record(_repo(request), record_id)
    except PaperRecordError as exc:
        return _error(exc)
    return {
        "record_id": record_id,
        "history": record.get("history", []),
        "fields": record.get("fields", []),
    }


@router.patch("/paper-records/{record_id}/fields/{field_id}")
def modify_paper_record_field(record_id: str, field_id: str, request: Request,
                              payload: dict[str, Any] = Body(...)):
    try:
        return _json(service.modify_field(_repo(request), record_id, field_id, payload))
    except PaperRecordError as exc:
        return _error(exc)


@router.post("/paper-records/{record_id}/fields/{field_id}/confirm")
def confirm_paper_record_field(record_id: str, field_id: str, request: Request,
                               payload: dict[str, Any] = Body(default_factory=dict)):
    try:
        return _json(service.confirm_field(_repo(request), record_id, field_id, payload))
    except PaperRecordError as exc:
        return _error(exc)


@router.post("/paper-records/{record_id}/fields/{field_id}/suspend")
def suspend_paper_record_field(record_id: str, field_id: str, request: Request,
                               payload: dict[str, Any] = Body(default_factory=dict)):
    try:
        return _json(service.suspend_field(_repo(request), record_id, field_id, payload))
    except PaperRecordError as exc:
        return _error(exc)


@router.post("/tasks/{task_id}/paper-record")
def bind_paper_record(task_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    try:
        task = service.bind_to_task(_repo(request), task_id, payload)
        return _json(task)
    except PaperRecordError as exc:
        response = error_envelope(exc.code, exc.message, task_id=task_id, details=exc.details,
                                  fields=exc.fields, blocking=True, retryable=True)
        return JSONResponse(response, status_code=exc.status_code)


__all__ = ["router", "PaperRecordDocument"]
