"""Pure helpers for paper-record fields and deterministic paper-value selection."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping

_IDENTIFIER_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-")
_SHA_CHARS = set("0123456789abcdefABCDEF")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().isoformat().replace("+00:00", "Z")


def validate_scalar(value: Any, field: str) -> str | int | float | None:
    """Accept only JSON scalars; reject bool, containers and non-finite numbers."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a string, number or null")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{field} must be finite")
        return value
    if isinstance(value, str):
        return value
    raise ValueError(f"{field} must be a string, number or null")


def validate_sha256(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) != 64 or any(ch not in _SHA_CHARS for ch in value):
        raise ValueError(f"{field} must be a 64-character hex sha256")
    return value


def validate_bbox(value: Any, field: str) -> list[float] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"{field} must contain exactly 4 coordinates")
    result: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError(f"{field} coordinates must be numbers")
        number = float(item)
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"{field} coordinates must be finite and non-negative")
        result.append(number)
    return result


def validate_confidence(value: Any, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number between 0 and 1")
    number = float(value)
    if not math.isfinite(number) or number < 0 or number > 1:
        raise ValueError(f"{field} must be between 0 and 1")
    return number


def parse_numeric(value: Any) -> float:
    """Parse a confirmed field value as a finite float or raise ValueError."""
    if value is None or isinstance(value, bool):
        raise ValueError("value is not numeric")
    if isinstance(value, str) and not value.strip():
        raise ValueError("value is empty")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("value is not numeric") from None
    if not math.isfinite(number):
        raise ValueError("value is not finite")
    return number


def select_confirmed_field(record: Mapping[str, Any], field_id: str | None = None) -> tuple[Mapping[str, Any] | None, dict[str, Any] | None]:
    """Select one user-confirmed paper-record field for deterministic comparison.

    Returns ``(field, error_envelope)``.  If ``field_id`` is omitted, exactly one
    confirmed field must exist; multiple confirmed fields without a selector are
    reported as ``paper_field_ambiguous`` instead of guessing.
    """
    record_id = record.get("record_id")
    fields = [item for item in (record.get("fields") or []) if isinstance(item, Mapping)]
    if field_id is not None:
        field = next((item for item in fields if item.get("field_id") == field_id), None)
        if field is None:
            return None, _envelope("paper_field_not_found", f"纸面字段不存在: {field_id}",
                                   details={"record_id": record_id, "field_id": field_id},
                                   fields=["paper_record_field_id"])
        if field.get("status") != "confirmed":
            return None, _envelope("paper_field_not_confirmed",
                                   f"纸面字段 {field_id} 尚未由用户确认，不能进入正式计算",
                                   details={"record_id": record_id, "field_id": field_id,
                                            "status": field.get("status")},
                                   fields=["paper_record_field_id"])
        return field, None

    confirmed = [item for item in fields if item.get("status") == "confirmed"]
    if not confirmed:
        return None, _envelope("paper_field_not_confirmed",
                               "纸面记录没有已确认字段，不能进入正式计算",
                               details={"record_id": record_id,
                                        "fields": [{"field_id": f.get("field_id"), "status": f.get("status")}
                                                   for f in fields]},
                               fields=["paper_record_field_id"])
    if len(confirmed) > 1:
        return None, _envelope("paper_field_ambiguous",
                               "纸面记录存在多个已确认字段，请指定 paper_record_field_id",
                               details={"record_id": record_id,
                                        "confirmed_field_ids": [f.get("field_id") for f in confirmed]},
                               fields=["paper_record_field_id"])
    return confirmed[0], None


def _envelope(code: str, message: str, *, details: Mapping[str, Any] | None = None,
              fields: list[str] | None = None, task_id: str | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": dict(details or {}),
                      "blocking": True, "retryable": True, "task_id": task_id,
                      "rule_id": None, "dataset_id": None, "fields": fields or []}}


def paper_record_snapshot(record: Mapping[str, Any], field: Mapping[str, Any] | None,
                          confirmed_value: float | None) -> dict[str, Any]:
    """Build the Evidence/Result ``paper_record`` projection from a saved record."""
    selected = field or {}
    return {
        "record_id": str(record.get("record_id")),
        "source": record.get("source"),
        "field_id": selected.get("field_id"),
        "raw_value": selected.get("raw_value"),
        "confirmed_value": confirmed_value,
        "unit": selected.get("unit"),
        "confidence": selected.get("confidence"),
        "field_status": selected.get("status"),
        "bbox": selected.get("bbox"),
        "image_sha256": record.get("image_sha256"),
        "image_filename": record.get("image_filename"),
        "fields": [dict(item) for item in (record.get("fields") or []) if isinstance(item, Mapping)],
        "history": [dict(item) for item in (record.get("history") or []) if isinstance(item, Mapping)],
    }
