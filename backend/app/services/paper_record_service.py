"""Backend-side paper record storage, field state machine and audit history.

This service never performs OCR and never paints bounding boxes.  It stores
records produced by the LabCourt paper module (or a documented backend sample),
keeps ``candidate -> modified -> confirmed`` / ``suspended`` states separate,
and only a user-confirmed field can enter deterministic calculation.
"""
from __future__ import annotations

import uuid
from typing import Any, Mapping

from app.models import PaperRecordDocument, PaperRecordField
from app.services.paper_record_logic import (
    now_iso,
    now_utc,
    parse_numeric,
    paper_record_snapshot,
    select_confirmed_field,
    validate_bbox,
    validate_confidence,
    validate_scalar,
    validate_sha256,
)
from app.services.task_lifecycle import invalidate_task_results

ALLOWED_VALUE_TYPES = {"number", "text", "unknown"}


class PaperRecordError(Exception):
    def __init__(self, code: str, message: str, *, status_code: int = 400,
                 details: Mapping[str, Any] | None = None, fields: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = dict(details or {})
        self.fields = list(fields or [])


def _model_payload(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _saved(store: Any, record: Mapping[str, Any]) -> dict[str, Any]:
    """Round-trip through the typed model so API responses always match the schema."""
    return PaperRecordDocument.model_validate(record).model_dump(mode="json")


def _get_record(store: Any, record_id: str) -> dict[str, Any]:
    record = store.get_paper_record(record_id)
    if record is None:
        raise PaperRecordError("paper_record_not_found", f"纸面记录不存在: {record_id}", status_code=404,
                               details={"record_id": record_id}, fields=["record_id"])
    return dict(record)


def _save_record(store: Any, record: Mapping[str, Any]) -> dict[str, Any]:
    validated = PaperRecordDocument.model_validate(record).model_dump(mode="json")
    store.save_paper_record(str(validated["record_id"]), validated)
    return validated


def _linked_task_ids(store: Any, record_id: str) -> list[str]:
    lister = getattr(store, "list_tasks", None)
    tasks = lister() if callable(lister) else store.store.list("tasks")
    linked = []
    for task in tasks:
        if isinstance(task, Mapping) and task.get("record_id") == record_id:
            linked.append(str(task.get("task_id")))
    return linked


def _invalidate_linked(store: Any, record_id: str, *, reason: str, actor: str) -> list[str]:
    invalidated: list[str] = []
    for task_id in _linked_task_ids(store, record_id):
        invalidate_task_results(store, task_id, reason=reason, actor=actor,
                                action="paper_record_changed")
        invalidated.append(task_id)
    return invalidated


def _normalize_imported_field(raw: Mapping[str, Any], index: int, now: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise PaperRecordError("invalid_request", f"fields[{index}] must be an object", fields=[f"fields[{index}]"])
    field_id = raw.get("field_id")
    if not isinstance(field_id, str) or not field_id.strip():
        raise PaperRecordError("invalid_request", f"fields[{index}].field_id is required",
                               fields=[f"fields[{index}].field_id"])
    field_id = field_id.strip()
    if "raw_value" not in raw:
        raise PaperRecordError("invalid_request", f"fields[{index}].raw_value is required",
                               fields=[f"fields[{index}].raw_value"])
    try:
        raw_value = validate_scalar(raw.get("raw_value"), f"fields[{index}].raw_value")
        current_input = raw.get("current_value", raw_value)
        current_value = validate_scalar(current_input, f"fields[{index}].current_value")
        confidence = validate_confidence(raw.get("confidence"), f"fields[{index}].confidence")
        bbox = validate_bbox(raw.get("bbox"), f"fields[{index}].bbox")
    except ValueError as exc:
        raise PaperRecordError("invalid_request", str(exc), fields=[f"fields[{index}]"])
    value_type = raw.get("value_type")
    if value_type is None:
        if current_value is None:
            value_type = "unknown"
        else:
            try:
                parse_numeric(current_value)
                value_type = "number"
            except ValueError:
                value_type = "text"
    if value_type not in ALLOWED_VALUE_TYPES:
        raise PaperRecordError("invalid_request", f"fields[{index}].value_type is invalid",
                               fields=[f"fields[{index}].value_type"])
    unit = raw.get("unit")
    if unit is not None and (not isinstance(unit, str) or not unit.strip()):
        raise PaperRecordError("invalid_request", f"fields[{index}].unit must be a non-empty string or null",
                               fields=[f"fields[{index}].unit"])
    label = raw.get("label")
    if label is not None and not isinstance(label, str):
        raise PaperRecordError("invalid_request", f"fields[{index}].label must be a string or null",
                               fields=[f"fields[{index}].label"])
    source = raw.get("source")
    if source is not None and not isinstance(source, str):
        raise PaperRecordError("invalid_request", f"fields[{index}].source must be a string or null",
                               fields=[f"fields[{index}].source"])
    return {
        "field_id": field_id,
        # Imported candidates always start as candidate; OCR output can never
        # enter formal calculation without an explicit user confirmation call.
        "label": label,
        "raw_value": raw_value,
        "current_value": current_value,
        "unit": unit.strip() if isinstance(unit, str) else None,
        "value_type": value_type,
        "status": "candidate",
        "confidence": confidence,
        "bbox": bbox,
        "source": source,
        "updated_at": now,
        "confirmed_by": None,
        "confirmed_at": None,
    }


def create_record(store: Any, payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise PaperRecordError("invalid_request", "paper record payload must be an object")
    raw_fields = payload.get("fields")
    if not isinstance(raw_fields, list) or not raw_fields:
        raise PaperRecordError("invalid_request", "paper record requires a non-empty fields list", fields=["fields"])
    now = now_iso()
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_fields):
        field = _normalize_imported_field(raw, index, now)
        if field["field_id"] in seen:
            raise PaperRecordError("invalid_request", f"duplicate field_id: {field['field_id']}",
                                   fields=["fields"])
        seen.add(field["field_id"])
        fields.append(field)
    try:
        image_sha256 = validate_sha256(payload.get("image_sha256"), "image_sha256")
    except ValueError as exc:
        raise PaperRecordError("invalid_request", str(exc), fields=["image_sha256"])
    image_filename = payload.get("image_filename")
    if image_filename is not None and (not isinstance(image_filename, str) or not image_filename.strip()):
        raise PaperRecordError("invalid_request", "image_filename must be a non-empty string or null",
                               fields=["image_filename"])
    source = payload.get("source")
    if source is not None and not isinstance(source, str):
        raise PaperRecordError("invalid_request", "source must be a string or null", fields=["source"])
    record_id = payload.get("record_id") or f"paper_record_{uuid.uuid4().hex[:12]}"
    if store.get_paper_record(str(record_id)) is not None:
        raise PaperRecordError("invalid_request", f"纸面记录已存在: {record_id}", status_code=409,
                               details={"record_id": record_id}, fields=["record_id"])
    actor = str(payload.get("actor") or "paper-module")
    reason = str(payload.get("reason") or "导入纸面模块记录，字段保持候选状态")
    record = {
        "record_id": str(record_id),
        "task_id": None,
        "source": source,
        "image_sha256": image_sha256,
        "image_filename": image_filename,
        "created_at": now,
        "updated_at": now,
        "fields": fields,
        "history": [{
            "actor": actor,
            "time": now,
            "action": "paper_record_imported",
            "before": None,
            "after": {"record_id": str(record_id), "field_ids": [f["field_id"] for f in fields]},
            "reason": reason,
            "field_id": None,
        }],
    }
    try:
        return _save_record(store, record)
    except ValueError as exc:
        raise PaperRecordError("invalid_request", f"纸面记录字段无效: {exc}")


def get_record(store: Any, record_id: str) -> dict[str, Any]:
    record = _get_record(store, record_id)
    return _saved(store, record)


def list_records(store: Any) -> list[dict[str, Any]]:
    lister = getattr(store, "list_paper_records", None)
    records = lister() if callable(lister) else store.store.list("paper_records")
    return [_saved(store, item) for item in records if isinstance(item, Mapping)]


def _field_index(record: Mapping[str, Any], field_id: str) -> int:
    fields = list(record.get("fields") or [])
    for index, field in enumerate(fields):
        if isinstance(field, Mapping) and field.get("field_id") == field_id:
            return index
    raise PaperRecordError("paper_field_not_found", f"纸面字段不存在: {field_id}", status_code=404,
                           details={"record_id": record.get("record_id"), "field_id": field_id},
                           fields=["field_id"])


def _require_actor(payload: Mapping[str, Any], *, default: str | None = None) -> str:
    actor = payload.get("actor")
    if actor is None:
        actor = default
    if not isinstance(actor, str) or not actor.strip():
        raise PaperRecordError("invalid_request", "actor is required", fields=["actor"])
    return actor.strip()


def modify_field(store: Any, record_id: str, field_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    record = _get_record(store, record_id)
    index = _field_index(record, field_id)
    actor = _require_actor(payload)
    reason = payload.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise PaperRecordError("invalid_request", "reason is required for field modification", fields=["reason"])
    if "current_value" not in payload:
        raise PaperRecordError("invalid_request", "current_value is required", fields=["current_value"])
    try:
        new_value = validate_scalar(payload.get("current_value"), "current_value")
    except ValueError as exc:
        raise PaperRecordError("invalid_request", str(exc), fields=["current_value"])
    if new_value is None:
        raise PaperRecordError("invalid_request", "current_value must not be null", fields=["current_value"])
    field = dict(record["fields"][index])
    if field.get("value_type") == "number":
        try:
            parse_numeric(new_value)
        except ValueError:
            raise PaperRecordError("paper_field_invalid", "数值型纸面字段的修改值必须是有限数值",
                                   status_code=400, details={"record_id": record_id, "field_id": field_id},
                                   fields=["current_value"])
    now = now_iso()
    before = {"raw_value": field.get("raw_value"), "current_value": field.get("current_value"),
              "status": field.get("status"), "confirmed_by": field.get("confirmed_by"),
              "confirmed_at": field.get("confirmed_at")}
    field.update({"current_value": new_value, "status": "modified", "updated_at": now,
                  "confirmed_by": None, "confirmed_at": None})
    record["fields"][index] = field
    record["updated_at"] = now
    record.setdefault("history", []).append({
        "actor": actor, "time": now, "action": "field_modified",
        "before": before, "after": {"current_value": new_value, "status": "modified"},
        "reason": reason.strip(), "field_id": field_id,
    })
    saved = _save_record(store, record)
    _invalidate_linked(store, record_id, reason=f"纸面字段 {field_id} 已修改", actor=actor)
    return saved


def confirm_field(store: Any, record_id: str, field_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    record = _get_record(store, record_id)
    index = _field_index(record, field_id)
    actor = _require_actor(payload, default="user")
    reason_raw = payload.get("reason")
    reason = str(reason_raw).strip() if isinstance(reason_raw, str) and reason_raw.strip() else "用户确认纸面字段"
    field = dict(record["fields"][index])
    if field.get("current_value") is None:
        raise PaperRecordError("paper_field_invalid", "纸面字段当前值为空，不能确认",
                               details={"record_id": record_id, "field_id": field_id}, fields=["current_value"])
    if field.get("value_type") == "number":
        try:
            parse_numeric(field.get("current_value"))
        except ValueError:
            raise PaperRecordError("paper_field_invalid", "数值型纸面字段的当前值不是有限数值",
                                   details={"record_id": record_id, "field_id": field_id},
                                   fields=["current_value"])
    now = now_iso()
    before = {"status": field.get("status"), "current_value": field.get("current_value"),
              "confirmed_by": field.get("confirmed_by"), "confirmed_at": field.get("confirmed_at")}
    field.update({"status": "confirmed", "confirmed_by": actor, "confirmed_at": now, "updated_at": now})
    record["fields"][index] = field
    record["updated_at"] = now
    record.setdefault("history", []).append({
        "actor": actor, "time": now, "action": "field_confirmed",
        "before": before,
        "after": {"status": "confirmed", "current_value": field.get("current_value"),
                  "confirmed_by": actor, "confirmed_at": now},
        "reason": reason, "field_id": field_id,
    })
    saved = _save_record(store, record)
    _invalidate_linked(store, record_id, reason=f"纸面字段 {field_id} 已确认", actor=actor)
    return saved


def suspend_field(store: Any, record_id: str, field_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    record = _get_record(store, record_id)
    index = _field_index(record, field_id)
    actor = _require_actor(payload, default="user")
    reason_raw = payload.get("reason")
    reason = str(reason_raw).strip() if isinstance(reason_raw, str) and reason_raw.strip() else "用户挂起纸面字段"
    field = dict(record["fields"][index])
    now = now_iso()
    before = {"status": field.get("status"), "current_value": field.get("current_value"),
              "confirmed_by": field.get("confirmed_by"), "confirmed_at": field.get("confirmed_at")}
    field.update({"status": "suspended", "confirmed_by": None, "confirmed_at": None, "updated_at": now})
    record["fields"][index] = field
    record["updated_at"] = now
    record.setdefault("history", []).append({
        "actor": actor, "time": now, "action": "field_suspended",
        "before": before, "after": {"status": "suspended"},
        "reason": reason, "field_id": field_id,
    })
    saved = _save_record(store, record)
    _invalidate_linked(store, record_id, reason=f"纸面字段 {field_id} 已挂起", actor=actor)
    return saved


def bind_to_task(store: Any, task_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    task = store.get_task(task_id)
    if task is None:
        raise PaperRecordError("resource_not_found", f"任务不存在: {task_id}", status_code=404,
                               details={"task_id": task_id})
    record_id = payload.get("record_id")
    if not isinstance(record_id, str) or not record_id.strip():
        raise PaperRecordError("invalid_request", "record_id is required", fields=["record_id"])
    record_id = record_id.strip()
    record = _get_record(store, record_id)
    actor = _require_actor(payload, default="user")
    if task.get("record_id") == record_id:
        record["task_id"] = task_id
        _save_record(store, record)
        return task
    previous_task_id = record.get("task_id")
    record["task_id"] = task_id
    record["updated_at"] = now_iso()
    record.setdefault("history", []).append({
        "actor": actor, "time": now_iso(), "action": "record_bound_to_task",
        "before": {"task_id": previous_task_id}, "after": {"task_id": task_id},
        "reason": "绑定纸面记录到核验任务", "field_id": None,
    })
    _save_record(store, record)
    task_payload = dict(task)
    before_record = task_payload.get("record_id")
    task_payload["record_id"] = record_id
    task_payload["updated_at"] = now_iso()
    store.save_task(task_id, task_payload)
    invalidate_task_results(store, task_id, reason="已绑定或更换纸面记录", actor=actor,
                            action="paper_record_bound")
    if before_record != record_id:
        refreshed = store.get_task(task_id) or task_payload
    else:
        refreshed = store.get_task(task_id) or task_payload
    return refreshed


def paper_value_for_run(store: Any, task_id: str, task: Mapping[str, Any],
                        payload: Mapping[str, Any]) -> tuple[float | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Resolve the confirmed paper-record value used for a deterministic run."""
    record_id = task.get("record_id")
    if not record_id:
        return None, None, None
    record = store.get_paper_record(str(record_id))
    if record is None:
        return None, None, {"error": {
            "code": "paper_record_not_found", "message": f"任务引用的纸面记录不存在: {record_id}",
            "details": {"record_id": record_id}, "blocking": True, "retryable": True,
            "task_id": task_id, "rule_id": task.get("rule_id"), "dataset_id": None,
            "fields": ["task.record_id"],
        }}
    field_id = payload.get("paper_record_field_id")
    field, error = select_confirmed_field(record, field_id)
    if error:
        error["error"]["task_id"] = task_id
        error["error"]["rule_id"] = task.get("rule_id")
        return None, None, error
    assert field is not None
    try:
        value = parse_numeric(field.get("current_value"))
    except ValueError:
        return None, None, {"error": {
            "code": "paper_field_invalid", "message": "已确认的纸面字段值不是有限数值",
            "details": {"record_id": record_id, "field_id": field.get("field_id"),
                        "current_value": field.get("current_value")},
            "blocking": True, "retryable": True, "task_id": task_id,
            "rule_id": task.get("rule_id"), "dataset_id": None,
            "fields": ["paper_record_field_id"],
        }}
    snapshot = paper_record_snapshot(record, field, value)
    return value, snapshot, None
