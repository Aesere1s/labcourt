"""CRUD and confirmation routes for papers, tasks, rules and CSV/Excel datasets."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from app.models import (
    XLSX_MEDIA_TYPE, Dataset, DatasetColumn, Paper, Rule, RuleStatus, Task,
    TaskStatus,
)
from app.services.calculation_errors import CalculationFailure
from app.services.dataset_adapter import detect_columns, read_csv_dataset, read_excel_dataset
from app.services.local_repository import LocalRepository
from app.services.run_export import error_envelope
from app.services.task_lifecycle import invalidate_task_results

router = APIRouter(tags=["resources"])

FORBIDDEN_TASK_PATCH_FIELDS = {"status", "evidence_id", "current_result_id", "result_version", "history"}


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


def _error(code: str, message: str, *, task_id: str | None = None, rule_id: str | None = None,
           dataset_id: str | None = None, fields: list[str] | None = None,
           details: dict[str, Any] | None = None, status: int = 400):
    return JSONResponse(error_envelope(code, message, task_id=task_id, rule_id=rule_id,
                                       dataset_id=dataset_id, fields=fields, details=details),
                        status_code=status)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@router.post("/papers")
def create_paper(request: Request, payload: dict[str, Any] = Body(...)):
    try:
        paper_id = payload.get("paper_id") or _new_id("paper")
        paper = Paper(paper_id=paper_id, title=payload["title"], doi=payload.get("doi"),
                      file_sha256=payload["file_sha256"])
    except (KeyError, ValueError, TypeError) as exc:
        return _error("invalid_request", f"论文字段无效: {exc}", fields=["paper"])
    return _json(_repo(request).save("papers", paper), 201)


@router.get("/papers/{paper_id}")
def get_paper(paper_id: str, request: Request):
    value = _repo(request).get("papers", paper_id)
    return _json(value) if value else _error("resource_not_found", "论文不存在", status=404)


@router.post("/tasks")
def create_task(request: Request, payload: dict[str, Any] = Body(...)):
    repo = _repo(request)
    try:
        task_id = payload.get("task_id") or _new_id("task")
        paper = payload.get("paper")
        if isinstance(paper, str):
            stored_paper = repo.get("papers", paper)
            if not stored_paper:
                return _error("resource_not_found", "论文不存在", status=404)
            paper = stored_paper.model_dump(mode="json")
        task = Task(task_id=task_id, paper=paper, target=payload["target"],
                    rule_id=payload.get("rule_id"),
                    data_sources=payload.get("data_sources", []), record_id=payload.get("record_id"),
                    status=payload.get("status", TaskStatus.created), evidence_id=payload.get("evidence_id"),
                    created_at=payload.get("created_at", _now()), updated_at=_now())
    except (KeyError, ValueError, TypeError) as exc:
        return _error("invalid_request", f"任务字段无效: {exc}", fields=["task"])
    return _json(repo.save("tasks", task), 201)


@router.get("/tasks/{task_id}")
def get_task(task_id: str, request: Request):
    value = _repo(request).get("tasks", task_id)
    return _json(value) if value else _error("resource_not_found", "任务不存在", task_id=task_id, status=404)


@router.patch("/tasks/{task_id}")
def patch_task(task_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    repo = _repo(request)
    task = repo.get("tasks", task_id)
    if not task:
        return _error("resource_not_found", "任务不存在", task_id=task_id, status=404)
    forbidden = sorted(FORBIDDEN_TASK_PATCH_FIELDS.intersection(payload.keys()))
    if forbidden:
        return _error(
            "invalid_request",
            "任务状态、结果指针和证据指针只能由后端动作维护，不能通过 PATCH 直接修改",
            task_id=task_id, fields=forbidden, status=400)
    allowed = {"target", "rule_id", "data_sources", "record_id"}
    updates = {k: v for k, v in payload.items() if k in allowed}
    try:
        task_payload = task.model_dump(mode="json")
        task_payload.update({**updates, "updated_at": _now().isoformat()})
        updated = Task.model_validate(task_payload)
    except (ValueError, TypeError) as exc:
        return _error("invalid_request", f"任务修改无效: {exc}", task_id=task_id, status=400)
    repo.save("tasks", updated)
    lifecycle_fields = {"rule_id", "data_sources", "record_id"}.intersection(updates.keys())
    if lifecycle_fields:
        actor = str(payload.get("actor") or "user")
        reason_parts = []
        if "rule_id" in lifecycle_fields:
            reason_parts.append("任务规则绑定已变更")
        if "data_sources" in lifecycle_fields:
            reason_parts.append("任务数据源/映射已变更")
        if "record_id" in lifecycle_fields:
            reason_parts.append("任务纸面记录已变更")
        invalidate_task_results(repo, task_id, reason="；".join(reason_parts), actor=actor,
                                action="task_binding_changed")
    refreshed = repo.get_task(task_id)
    return _json(refreshed)


@router.post("/tasks/{task_id}/extract-rule")
def extract_rule(task_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    repo = _repo(request)
    task = repo.get("tasks", task_id)
    if not task:
        return _error("resource_not_found", "任务不存在", task_id=task_id, status=404)
    try:
        rule_id = payload.get("rule_id") or _new_id("rule")
        rule = Rule(rule_id=rule_id, task_id=task_id, target=payload.get("target", task.target.description),
                    operation=payload.get("operation", "peak"), formula=payload["formula"],
                    formula_text=payload.get("formula_text", payload["formula"]),
                    variables=payload["variables"], conditions=payload.get("conditions", []),
                    tolerance=payload["tolerance"], paper_source=payload["paper_source"],
                    status=RuleStatus.extracted, user_confirmed=False, confirmed_by=None,
                    confirmed_at=None, version=1, revision_history=[])
    except (KeyError, ValueError, TypeError) as exc:
        return _error("invalid_request", f"候选规则字段无效: {exc}", task_id=task_id, fields=["rule"])
    repo.save("rules", rule)
    task_payload = task.model_dump(mode="json")
    task_payload.update({"rule_id": rule_id, "status": TaskStatus.needs_rule.value,
                         "updated_at": _now().isoformat()})
    updated_task = Task.model_validate(task_payload)
    repo.save("tasks", updated_task)
    return _json(rule.model_dump(mode="json"), 201)


@router.get("/tasks/{task_id}/rules")
def list_rules(task_id: str, request: Request):
    repo = _repo(request)
    task = repo.get("tasks", task_id)
    if not task:
        return _error("resource_not_found", "任务不存在", task_id=task_id, status=404)
    items = [item for item in repo.store.list("rules") if item.get("task_id") == task_id]
    return {"items": items}


@router.post("/tasks/{task_id}/rules")
def create_rule(task_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    return extract_rule(task_id, request, payload)


@router.get("/tasks/{task_id}/rules/{rule_id}")
def get_rule(task_id: str, rule_id: str, request: Request):
    rule = _repo(request).get("rules", rule_id)
    if not rule or rule.task_id != task_id:
        return _error("resource_not_found", "规则不存在", task_id=task_id, rule_id=rule_id, status=404)
    return _json(rule)


@router.patch("/tasks/{task_id}/rules/{rule_id}")
def patch_rule(task_id: str, rule_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    repo = _repo(request)
    old = repo.get("rules", rule_id)
    if not old or old.task_id != task_id:
        return _error("resource_not_found", "规则不存在", task_id=task_id, rule_id=rule_id, status=404)
    allowed = {"target", "formula", "formula_text", "variables", "conditions", "tolerance",
               "paper_source", "operation"}
    actor = str(payload.get("actor") or "user")
    try:
        update = {k: v for k, v in payload.items() if k in allowed}
        revision = {
            "actor": actor,
            "time": _now(),
            "action": "revise",
            "before": old.model_dump(mode="json"),
            "after": update,
            "reason": payload.get("reason", "rule revised; reconfirmation required"),
        }
        rule_payload = old.model_dump(mode="json")
        rule_payload.update({**update, "version": old.version + 1, "status": RuleStatus.extracted.value,
                             "user_confirmed": False, "confirmed_by": None, "confirmed_at": None,
                             "revision_history": [*old.revision_history, revision]})
        updated = Rule.model_validate(rule_payload)
    except (ValueError, TypeError) as exc:
        return _error("invalid_request", f"规则修改无效: {exc}", task_id=task_id, rule_id=rule_id, status=400)
    saved = repo.save("rules", updated)
    # B4: modifying a rule invalidates existing results; the user must reconfirm.
    invalidate_task_results(repo, task_id,
                            reason=f"规则 {rule_id} 已修订为 v{updated.version}，旧结果失效，需重新确认并运行",
                            actor=actor, action="rule_revised")
    return _json(saved)


@router.post("/tasks/{task_id}/rules/{rule_id}/confirm")
def confirm_rule(task_id: str, rule_id: str, request: Request,
                 payload: dict[str, Any] = Body(default_factory=dict)):
    repo = _repo(request)
    rule = repo.get("rules", rule_id)
    if not rule or rule.task_id != task_id:
        return _error("resource_not_found", "规则不存在", task_id=task_id, rule_id=rule_id, status=404)
    if rule.status == RuleStatus.invalid:
        return _error("invalid_rule", "无效规则不能确认", task_id=task_id, rule_id=rule_id, status=409)
    try:
        updated = repo.confirm_rule(rule_id, confirmed_by=payload.get("confirmed_by", "user"))
    except ValueError as exc:
        return _error("invalid_rule", str(exc), task_id=task_id, rule_id=rule_id, status=409)
    task = repo.get("tasks", task_id)
    if task:
        task_payload = task.model_dump(mode="json")
        task_payload.update({"status": TaskStatus.rule_confirmed.value, "updated_at": _now().isoformat()})
        repo.save("tasks", Task.model_validate(task_payload))
    return _json(updated)


@router.post("/datasets")
def create_dataset(request: Request, payload: dict[str, Any] = Body(...)):
    repo = _repo(request)
    try:
        payload = {**payload, "dataset_id": payload.get("dataset_id") or _new_id("dataset")}
        dataset = Dataset.model_validate(payload)
    except (ValueError, TypeError) as exc:
        return _error("invalid_request", f"数据集字段无效: {exc}", fields=["dataset"])
    return _json(repo.save("datasets", dataset), 201)


def _adapter_failure(exc: CalculationFailure) -> JSONResponse:
    status = 404 if exc.code == "file_not_found" else 400
    return _error(exc.code, exc.message, dataset_id=exc.dataset_id, fields=exc.fields,
                  details=exc.details, status=status)


@router.post("/datasets/upload")
def upload_dataset(request: Request, file: UploadFile = File(...),
                   sheet_name: str | None = Form(None),
                   header_row: int | None = Form(None)):
    if not file.filename:
        return _error("unsupported_file_format", "缺少文件名", fields=["file.filename"])
    safe_name = Path(file.filename).name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        return _error("unsupported_file_format", "仅支持 .csv 和 .xlsx 文件", fields=["file.filename"])
    if suffix == ".csv" and sheet_name is not None:
        return _error("invalid_request", "CSV 数据集不支持 sheet_name", fields=["sheet_name"])
    if suffix == ".csv" and header_row is not None and header_row != 1:
        return _error("invalid_request", "CSV 数据集表头固定为第 1 行", fields=["header_row"])
    raw = file.file.read()
    repo = _repo(request)
    dataset_id = _new_id("dataset")
    if suffix == ".csv":
        meta = {"dataset_id": dataset_id, "filename": safe_name, "source_kind": "csv", "content_csv": raw}
        try:
            data = read_csv_dataset(meta)
        except CalculationFailure as exc:
            return _adapter_failure(exc)
        columns = detect_columns(data.headers, data.rows)
        dataset = Dataset(dataset_id=dataset_id, filename=safe_name,
                          sha256=hashlib.sha256(raw).hexdigest(),
                          media_type="text/csv", columns=[DatasetColumn(**c) for c in columns],
                          row_count=len(data.rows), source_kind="csv")
    else:
        resolved_header = header_row if header_row is not None else 1
        meta = {"dataset_id": dataset_id, "filename": safe_name, "source_kind": "excel",
                "media_type": XLSX_MEDIA_TYPE, "content_xlsx": raw,
                "sheet_name": sheet_name, "header_row": resolved_header}
        try:
            data = read_excel_dataset(meta)
        except CalculationFailure as exc:
            return _adapter_failure(exc)
        columns = detect_columns(data.headers, data.rows)
        dataset = Dataset(dataset_id=dataset_id, filename=safe_name,
                          sha256=hashlib.sha256(raw).hexdigest(),
                          media_type=XLSX_MEDIA_TYPE, columns=[DatasetColumn(**c) for c in columns],
                          row_count=len(data.rows), source_kind="excel",
                          sheet_name=data.worksheet, header_row=data.header_row)
    path = repo.store.root / "uploads" / f"{dataset_id}_{safe_name}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    payload = dataset.model_dump(mode="json")
    payload["file_path"] = str(path)
    if suffix == ".xlsx":
        payload["source_kind"] = "excel"
    repo.store.put("datasets", dataset_id, payload)
    return _json(dataset, 201)


@router.get("/datasets/{dataset_id}/schema")
def dataset_schema(dataset_id: str, request: Request):
    dataset = _repo(request).get("datasets", dataset_id)
    return _json(dataset) if dataset else _error("dataset_not_found", "数据集不存在",
                                                 dataset_id=dataset_id, status=404)
