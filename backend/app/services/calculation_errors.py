"""Error types shared by the deterministic calculator and dataset adapters."""
from __future__ import annotations

from typing import Any, Mapping


class CalculationFailure(ValueError):
    """A contract-level validation failure represented by an error envelope."""

    def __init__(self, code: str, message: str, *, details: Mapping[str, Any] | None = None,
                 blocking: bool = True, retryable: bool = True,
                 task_id: str | None = None, rule_id: str | None = None,
                 dataset_id: str | None = None, fields: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})
        self.blocking = blocking
        self.retryable = retryable
        self.task_id = task_id
        self.rule_id = rule_id
        self.dataset_id = dataset_id
        self.fields = list(fields or [])

    def as_dict(self) -> dict[str, Any]:
        return {"error": {
            "code": self.code,
            "message": self.message,
            "details": self.details,
            "blocking": self.blocking,
            "retryable": self.retryable,
            "task_id": self.task_id,
            "rule_id": self.rule_id,
            "dataset_id": self.dataset_id,
            "fields": self.fields,
        }}


def error_response(code: str, message: str, **kwargs: Any) -> dict[str, Any]:
    """Build an error.schema.json compatible response without raising."""
    return CalculationFailure(code, message, **kwargs).as_dict()


def error_item(code: str, message: str, *, details: Mapping[str, Any] | None = None,
               blocking: bool = True, retryable: bool = True, task_id: str | None = None,
               rule_id: str | None = None, dataset_id: str | None = None,
               fields: list[str] | None = None) -> dict[str, Any]:
    return CalculationFailure(code, message, details=details, blocking=blocking, retryable=retryable,
                              task_id=task_id, rule_id=rule_id, dataset_id=dataset_id,
                              fields=fields).as_dict()["error"]
