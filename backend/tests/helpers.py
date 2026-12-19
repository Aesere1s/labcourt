"""Shared helpers for B module backend tests."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from app.core.json_store import JsonStore
from app.main import create_app
from app.services.local_repository import LocalRepository

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
CONTRACTS_DIR = REPO_ROOT / "contracts"
XENON_DIR = REPO_ROOT / "PaperProbe-case-xenon-v2.0"
XENON_CSV = XENON_DIR / "source" / "waveform_495.csv"
XENON_MISSING_CSV = XENON_DIR / "derived" / "waveform_495_missing_counts.csv"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

RULE_PAYLOAD: dict[str, Any] = {
    "formula": "peak = max(counts)",
    "formula_text": "在用户确认的 dt 区间内取 counts 的最大值",
    "variables": [
        {"symbol": "dt", "meaning": "相对 UV 脉冲的时间", "unit": "ns", "source_column": "dt"},
        {"symbol": "counts", "meaning": "归一化计数", "unit": "counts", "source_column": "counts"},
    ],
    "conditions": ["0 <= dt <= 10", "counts 必须为有限数值"],
    "tolerance": {"type": "relative", "value": 0.02, "unit": "%"},
    "paper_source": {
        "document": "Xenon waveform acceptance fixture",
        "page": 1,
        "section": "acceptance fixture",
        "figure": "waveform_495.csv",
        "quote": "peak = max(counts)",
    },
}


class BackendEnv:
    def __init__(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="paperprobe-test-"))
        self.repo = LocalRepository(JsonStore(self.tmp / "data"))
        self.client = TestClient(create_app(self.repo))

    def close(self) -> None:
        try:
            self.client.close()
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

    def logs_path(self, filename: str) -> Path:
        return self.tmp / "logs" / filename

    def read_jsonl(self, filename: str) -> list[dict[str, Any]]:
        path = self.logs_path(filename)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def new_env() -> BackendEnv:
    return BackendEnv()


def create_paper(client: TestClient) -> dict[str, Any]:
    response = client.post("/papers", json={
        "title": "Xenon waveform fixture",
        "doi": "10.1140/epjc/s10052-023-11618-4",
        "file_sha256": "a" * 64,
    })
    assert response.status_code == 201, response.text
    return response.json()


def create_task(client: TestClient, *, record_id: str | None = None) -> dict[str, Any]:
    paper = create_paper(client)
    body: dict[str, Any] = {
        "paper": paper["paper_id"],
        "target": {"type": "figure", "label": "Fig. 1", "description": "指定区间内的峰值"},
        "data_sources": [],
    }
    if record_id is not None:
        body["record_id"] = record_id
    response = client.post("/tasks", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def extract_rule(client: TestClient, task_id: str, **overrides: Any) -> dict[str, Any]:
    payload = {**RULE_PAYLOAD, **overrides}
    response = client.post(f"/tasks/{task_id}/extract-rule", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def confirm_rule(client: TestClient, task_id: str, rule_id: str, *, confirmed_by: str = "tester") -> dict[str, Any]:
    response = client.post(f"/tasks/{task_id}/rules/{rule_id}/confirm", json={"confirmed_by": confirmed_by})
    assert response.status_code == 200, response.text
    return response.json()


def upload_file(client: TestClient, filename: str, raw: bytes, *,
                content_type: str | None = None, data: dict[str, str] | None = None) -> Any:
    return client.post("/datasets/upload", files={"file": (filename, raw, content_type or "application/octet-stream")},
                       data=data or {})


def upload_xenon_csv(client: TestClient, *, missing_counts: bool = False) -> dict[str, Any]:
    path = XENON_MISSING_CSV if missing_counts else XENON_CSV
    response = upload_file(client, path.name, path.read_bytes(), content_type="text/csv")
    assert response.status_code == 201, response.text
    return response.json()


def bind_dataset(client: TestClient, task_id: str, dataset: dict[str, Any]) -> dict[str, Any]:
    response = client.patch(f"/tasks/{task_id}", json={"data_sources": [{
        "dataset_id": dataset["dataset_id"], "filename": dataset["filename"], "sha256": dataset["sha256"],
    }]})
    assert response.status_code == 200, response.text
    return response.json()


def prepare_ready_task(client: TestClient, *, confirmed: bool = True, dataset: dict[str, Any] | None = None,
                       record_id: str | None = None) -> dict[str, Any]:
    task = create_task(client, record_id=record_id)
    rule = extract_rule(client, task["task_id"])
    if confirmed:
        rule = confirm_rule(client, task["task_id"], rule["rule_id"])
    dataset = dataset or upload_xenon_csv(client)
    task = bind_dataset(client, task["task_id"], dataset)
    return {"task": task, "rule": rule, "dataset": dataset}


def run_verification(client: TestClient, task_id: str, *, reported_value: Any = 1.0169659688461157,
                     x_min: float = 0, x_max: float = 10, **extra: Any) -> Any:
    body: dict[str, Any] = {"x_min": x_min, "x_max": x_max, "range_unit": "ns",
                            "reported_value": reported_value, "caller_source": "unit-test"}
    body.update(extra)
    return client.post(f"/tasks/{task_id}/run", json=body)


def _schema_registry() -> Registry:
    resources = []
    for path in sorted(CONTRACTS_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012)))
    return Registry().with_resources(resources)


def validate_schema(instance: Any, schema_name: str) -> None:
    schema = json.loads((CONTRACTS_DIR / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, registry=_schema_registry(), format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(instance), key=lambda error: list(error.path))
    if errors:
        details = "; ".join(f"{list(error.path)}: {error.message}" for error in errors[:8])
        raise AssertionError(f"{schema_name} validation failed: {details}")


def make_xlsx_bytes(rows: list[list[Any]], *, title: str | None = None) -> bytes:
    from openpyxl import Workbook
    import io

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title or "Data"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()
