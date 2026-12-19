"""CRUD and confirmation routes for papers, tasks, rules and CSV datasets."""
from __future__ import annotations

import csv
import hashlib
import io
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Request, UploadFile, File
from fastapi.responses import JSONResponse

from app.models import Dataset, DatasetColumn, Paper, Rule, RuleStatus, Task, TaskStatus
from app.services.local_repository import LocalRepository
from app.services.run_export import error_envelope

router = APIRouter(tags=["resources"])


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
           dataset_id: str | None = None, fields: list[str] | None = None, details: dict[str, Any] | None = None,
           status: int = 400):
    return JSONResponse(error_envelope(code, message, task_id=task_id, rule_id=rule_id,
                                      dataset_id=dataset_id, fields=fields, details=details), status_code=status)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@router.post("/papers")
def create_paper(request: Request, payload: dict[str, Any] = Body(...)):
    try:
        paper_id = payload.get("paper_id") or _new_id("paper")
        paper = Paper(paper_id=paper_id, title=payload["title"], doi=payload.get("doi"), file_sha256=payload["file_sha256"])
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
        task = Task(task_id=task_id, paper=paper, target=payload["target"], rule_id=payload.get("rule_id"),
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
    allowed = {"target", "rule_id", "data_sources", "record_id", "status", "evidence_id"}
    updates = {k: v for k, v in payload.items() if k in allowed}
    try:
        task_payload = task.model_dump(mode="json")
        task_payload.update({**updates, "updated_at": _now().isoformat()})
        updated = Task.model_validate(task_payload)
    except (ValueError, TypeError) as exc:
        return _error("invalid_request", f"任务修改无效: {exc}", task_id=task_id, status=400)
    return _json(repo.save("tasks", updated))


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
                    formula_text=payload.get("formula_text", payload["formula"]), variables=payload["variables"],
                    conditions=payload.get("conditions", []), tolerance=payload["tolerance"],
                    paper_source=payload["paper_source"], status=RuleStatus.extracted,
                    user_confirmed=False, confirmed_by=None, confirmed_at=None, version=1, revision_history=[])
    except (KeyError, ValueError, TypeError) as exc:
        return _error("invalid_request", f"候选规则字段无效: {exc}", task_id=task_id, fields=["rule"])
    repo.save("rules", rule)
    task_payload = task.model_dump(mode="json")
    task_payload.update({"rule_id": rule_id, "status": TaskStatus.needs_rule.value, "updated_at": _now().isoformat()})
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
    allowed = {"target", "formula", "formula_text", "variables", "conditions", "tolerance", "paper_source", "operation"}
    try:
        update = {k: v for k, v in payload.items() if k in allowed}
        revision = {
            "actor": payload.get("actor", "user"),
            "time": _now(),
            "action": "revise",
            "before": old.model_dump(mode="json"),
            "after": update,
            "reason": payload.get("reason", "rule revised; reconfirmation required")
        }
        rule_payload = old.model_dump(mode="json")
        rule_payload.update({**update, "version": old.version + 1, "status": RuleStatus.extracted.value,
                             "user_confirmed": False, "confirmed_by": None, "confirmed_at": None,
                             "revision_history": [*old.revision_history, revision]})
        updated = Rule.model_validate(rule_payload)
    except (ValueError, TypeError) as exc:
        return _error("invalid_request", f"规则修改无效: {exc}", task_id=task_id, rule_id=rule_id, status=400)
    return _json(repo.save("rules", updated))


@router.post("/tasks/{task_id}/rules/{rule_id}/confirm")
def confirm_rule(task_id: str, rule_id: str, request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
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


@router.post("/datasets/upload")
def upload_dataset(request: Request, file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        return _error("unsupported_file_format", "首版只支持 CSV 文件", fields=["file.filename"])
    raw = file.file.read()
    try:
        text = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = list(reader.fieldnames or [])
        rows = list(reader)
        if not headers or any(v is None for row in rows for v in row.values()):
            raise ValueError("malformed rows")
    except (UnicodeDecodeError, csv.Error, ValueError) as exc:
        return _error("malformed_csv", f"CSV 结构无法解析: {exc}", fields=["file"])
    columns = []
    for name in headers:
        values = [row.get(name, "") for row in rows]
        is_number = True
        for value in values:
            try:
                float(value)
            except (TypeError, ValueError):
                is_number = False
                break
        columns.append(DatasetColumn(name=name, declared_unit=None, data_type="number" if is_number else "string"))
    dataset_id = _new_id("dataset")
    dataset = Dataset(dataset_id=dataset_id, filename=file.filename, sha256=hashlib.sha256(raw).hexdigest(),
                      columns=columns, row_count=len(rows))
    path = _repo(request).store.root / "uploads" / file.filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    payload = dataset.model_dump(mode="json")
    payload["file_path"] = str(path)
    _repo(request).store.put("datasets", dataset_id, payload)
    return _json(dataset, 201)


@router.get("/datasets/{dataset_id}/schema")
def dataset_schema(dataset_id: str, request: Request):
    dataset = _repo(request).get("datasets", dataset_id)
    return _json(dataset) if dataset else _error("dataset_not_found", "数据集不存在", dataset_id=dataset_id, status=404)
