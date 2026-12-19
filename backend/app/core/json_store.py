"""Atomic JSON persistence for local development and single-host deployments."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


class JsonStore:
    """A small thread-safe store with atomic replace-based writes.

    The store protects operations within this Python process. Atomic replace
    prevents readers from observing partially-written JSON on disk.
    """

    def __init__(self, data_dir: str | Path | None = None):
        self.root = Path(data_dir) if data_dir else Path(__file__).resolve().parents[2] / "data"
        self.root.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.root.parent / "evidence"
        self.logs_dir = self.root.parent / "logs"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @staticmethod
    def _safe_id(identifier: str) -> str:
        if not identifier or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-" for ch in identifier):
            raise ValueError("invalid resource identifier")
        return identifier

    def _path(self, collection: str, identifier: str) -> Path:
        if collection not in {"papers", "tasks", "rules", "datasets", "results", "evidence"}:
            raise ValueError(f"unknown collection: {collection}")
        base = self.evidence_dir if collection == "evidence" else self.root / collection
        base.mkdir(parents=True, exist_ok=True)
        return base / f"{self._safe_id(identifier)}.json"

    @staticmethod
    def _jsonable(value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        return value

    def get(self, collection: str, identifier: str, model: type[T] | None = None) -> T | dict[str, Any] | None:
        path = self._path(collection, identifier)
        with self._lock:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return None
        return model.model_validate(payload) if model else payload

    def put(self, collection: str, identifier: str, value: Any) -> dict[str, Any]:
        path = self._path(collection, identifier)
        payload = self._jsonable(value)
        encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        with self._lock:
            fd, temp_name = tempfile.mkstemp(prefix=f".{identifier}.", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_name, path)
            except Exception:
                try:
                    os.unlink(temp_name)
                except FileNotFoundError:
                    pass
                raise
        return payload

    def delete(self, collection: str, identifier: str) -> bool:
        path = self._path(collection, identifier)
        with self._lock:
            try:
                path.unlink()
            except FileNotFoundError:
                return False
        return True

    def list(self, collection: str) -> list[dict[str, Any]]:
        if collection not in {"papers", "tasks", "rules", "datasets", "results", "evidence"}:
            raise ValueError(f"unknown collection: {collection}")
        base = self.evidence_dir if collection == "evidence" else self.root / collection
        if not base.exists():
            return []
        with self._lock:
            records = []
            for path in sorted(base.glob("*.json")):
                try:
                    records.append(json.loads(path.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
        return records

    def append_log(self, record: dict[str, Any], filename: str = "calls.jsonl") -> None:
        """Append a compact JSONL event under the same process lock."""
        if Path(filename).name != filename:
            raise ValueError("filename must be a simple name")
        line = json.dumps(record, ensure_ascii=False, allow_nan=False)
        with self._lock, (self.logs_dir / filename).open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
            stream.flush()
            os.fsync(stream.fileno())
