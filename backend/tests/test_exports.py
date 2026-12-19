"""B5: formal structured (JSON/CSV) result export controlled by backend state."""
from __future__ import annotations

import csv
import io
import json
import unittest

from tests.helpers import (
    XLSX_MEDIA_TYPE, make_xlsx_bytes, new_env, prepare_ready_task,
    run_verification, upload_file, validate_schema,
)

PEAK = 1.0169659688461157


class FormalExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client
        self.flow = prepare_ready_task(self.client)
        self.task_id = self.flow["task"]["task_id"]
        self.rule_id = self.flow["rule"]["rule_id"]

    def get_json(self, path: str):
        return self.client.get(f"/tasks/{self.task_id}{path}")

    def parse_csv(self, response) -> dict[str, str]:
        text = response.content.decode("utf-8")
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_passed_formal_json_and_csv_export(self) -> None:
        result = run_verification(self.client, self.task_id).json()
        self.assertEqual(result["status"], "passed")

        response = self.get_json("/export/results.json")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("attachment", response.headers.get("content-disposition", ""))
        payload = response.json()
        validate_schema(payload, "formal-export.schema.json")
        self.assertEqual(payload["export_type"], "formal_result")
        self.assertEqual(payload["task"]["task_id"], self.task_id)
        self.assertEqual(payload["rule"]["rule_id"], self.rule_id)
        self.assertEqual(payload["dataset"]["dataset_id"], self.flow["dataset"]["dataset_id"])
        self.assertNotIn("file_path", payload["dataset"])
        self.assertEqual(payload["result"]["result_id"], result["result_id"])
        self.assertEqual(payload["evidence"]["evidence_id"], f"evidence_{result['result_id']}")
        self.assertEqual(payload["source"]["rows"], list(range(10, 21)))
        self.assertEqual(payload["source"]["csv_lines"], list(range(11, 22)))
        self.assertEqual(payload["versions"]["rule_version"], "1")
        self.assertEqual(payload["versions"]["result_version"], 1)
        self.assertEqual(payload["versions"]["contract_version"], "paperprobe-contract-0.1")
        self.assertIn("calculator_version", payload["versions"])

        csv_response = self.get_json("/export/results.csv")
        self.assertEqual(csv_response.status_code, 200, csv_response.text)
        self.assertTrue(csv_response.headers["content-type"].startswith("text/csv"))
        row = self.parse_csv(csv_response)
        self.assertEqual(row["task_id"], self.task_id)
        self.assertEqual(row["rule_id"], self.rule_id)
        self.assertEqual(row["rule_version"], "1")
        self.assertEqual(row["result_id"], result["result_id"])
        self.assertEqual(row["result_version"], "1")
        self.assertEqual(row["evidence_id"], f"evidence_{result['result_id']}")
        self.assertEqual(row["status"], "passed")
        self.assertEqual(row["operation"], "peak")
        self.assertEqual(row["formula"], "peak = max(counts)")
        self.assertEqual(row["x_column"], "dt")
        self.assertEqual(row["y_column"], "counts")
        self.assertEqual(float(row["range_x_min"]), 0.0)
        self.assertEqual(float(row["range_x_max"]), 10.0)
        self.assertEqual(row["range_unit"], "ns")
        self.assertEqual(float(row["peak_x"]), 4.0)
        self.assertEqual(float(row["peak_y"]), PEAK)
        self.assertEqual(row["peak_data_row"], "14")
        self.assertEqual(row["peak_csv_line"], "15")
        self.assertEqual(json.loads(row["source_rows"]), list(range(10, 21)))
        self.assertEqual(json.loads(row["csv_lines"]), list(range(11, 22)))
        self.assertEqual(row["worksheet"], "")
        self.assertEqual(row["peak_cell"], "")
        self.assertEqual(row["reported_value"], str(PEAK))
        self.assertEqual(row["recomputed_value"], str(PEAK))
        self.assertEqual(row["sample_count"], "11")
        self.assertEqual(row["data_file"], "waveform_495.csv")
        self.assertEqual(row["source_kind"], "csv")
        self.assertTrue(row["exported_at"])

    def test_rerun_updates_formal_export_to_current_version(self) -> None:
        first = run_verification(self.client, self.task_id).json()
        second = run_verification(self.client, self.task_id).json()
        self.assertEqual(second["version"], 2)
        payload = self.get_json("/export/results.json").json()
        self.assertEqual(payload["result"]["result_id"], second["result_id"])
        self.assertEqual(payload["result"]["version"], 2)
        self.assertEqual(payload["evidence"]["version"], 2)
        self.assertEqual(payload["versions"]["result_version"], 2)
        self.assertNotEqual(payload["result"]["result_id"], first["result_id"])
        row = self.parse_csv(self.get_json("/export/results.csv"))
        self.assertEqual(row["result_id"], second["result_id"])
        self.assertEqual(row["result_version"], "2")

    def test_different_only_allows_evidence_and_report(self) -> None:
        result = run_verification(self.client, self.task_id, reported_value=0.8).json()
        self.assertEqual(result["status"], "different")
        formal = self.get_json("/export/results.json")
        self.assertEqual(formal.status_code, 409)
        error = formal.json()["error"]
        self.assertEqual(error["code"], "export_not_allowed")
        self.assertIn("different", error["message"])
        self.assertEqual(error["details"]["status"], "different")
        self.assertFalse(error["details"]["formal_result_export_allowed"])
        self.assertEqual(self.get_json("/export/results.csv").status_code, 409)

        evidence = self.get_json("/export/evidence.json")
        self.assertEqual(evidence.status_code, 200, evidence.text)
        self.assertTrue(evidence.json()["export_allowed"])
        self.assertFalse(evidence.json()["formal_result_export_allowed"])
        report = self.get_json("/export/report.md")
        self.assertEqual(report.status_code, 200)
        self.assertIn("结果状态：different", report.text)

    def test_not_evaluable_allows_evidence_and_report_only(self) -> None:
        result = run_verification(self.client, self.task_id, x_min=300, x_max=310).json()
        self.assertEqual(result["status"], "not_evaluable")
        self.assertEqual(result["errors"][0]["code"], "empty_range")
        formal = self.get_json("/export/results.json")
        self.assertEqual(formal.status_code, 409)
        self.assertEqual(formal.json()["error"]["code"], "export_not_allowed")
        self.assertIn("not_evaluable", formal.json()["error"]["message"])
        self.assertEqual(self.get_json("/export/results.csv").status_code, 409)

        evidence_response = self.get_json("/export/evidence.json")
        self.assertEqual(evidence_response.status_code, 200, evidence_response.text)
        evidence = evidence_response.json()
        validate_schema(evidence, "evidence.schema.json")
        self.assertTrue(evidence["export_allowed"])
        self.assertFalse(evidence["formal_result_export_allowed"])
        self.assertEqual(evidence["status"], "not_evaluable")
        self.assertEqual(evidence["data_source"]["rows"], [])
        self.assertEqual(evidence["data_source"]["row_range"], [])
        report = self.get_json("/export/report.md")
        self.assertEqual(report.status_code, 200)
        self.assertIn("结果状态：not_evaluable", report.text)
        self.assertIn("empty_range", report.text)

    def test_computed_without_reported_value_only_allows_evidence_and_report(self) -> None:
        result = run_verification(self.client, self.task_id, reported_value=None).json()
        self.assertEqual(result["status"], "computed")
        formal = self.get_json("/export/results.json")
        self.assertEqual(formal.status_code, 409)
        self.assertEqual(formal.json()["error"]["code"], "export_not_allowed")
        self.assertIn("computed", formal.json()["error"]["message"])
        self.assertEqual(self.get_json("/export/evidence.json").status_code, 200)
        self.assertEqual(self.get_json("/export/report.md").status_code, 200)

    def test_suspended_passed_blocks_formal_export_until_resume(self) -> None:
        run_verification(self.client, self.task_id)
        suspended = self.client.post(f"/tasks/{self.task_id}/suspend", json={
            "actor": "alice", "reason": "挂起复核", "retained_field": "reported_value"})
        self.assertEqual(suspended.status_code, 200, suspended.text)
        blocked = self.get_json("/export/results.json")
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "export_not_allowed")
        self.assertIn("挂起", blocked.json()["error"]["message"])
        self.assertTrue(blocked.json()["error"]["details"]["suspended"])
        self.assertEqual(self.get_json("/export/results.csv").status_code, 409)
        self.assertEqual(self.get_json("/export/evidence.json").status_code, 200)
        self.assertEqual(self.get_json("/export/report.md").status_code, 200)
        resumed = self.client.post(f"/tasks/{self.task_id}/resume", json={"actor": "bob"})
        self.assertEqual(resumed.status_code, 200, resumed.text)
        self.assertEqual(self.get_json("/export/results.json").status_code, 200)
        self.assertEqual(self.get_json("/export/results.csv").status_code, 200)

    def test_invalidated_result_cannot_be_exported(self) -> None:
        run_verification(self.client, self.task_id)
        revised = self.client.patch(f"/tasks/{self.task_id}/rules/{self.rule_id}", json={
            "formula_text": "说明文字调整", "actor": "alice", "reason": "修订规则"})
        self.assertEqual(revised.status_code, 200, revised.text)
        formal = self.get_json("/export/results.json")
        self.assertEqual(formal.status_code, 409)
        self.assertEqual(formal.json()["error"]["code"], "result_not_current")
        self.assertEqual(self.get_json("/export/results.csv").status_code, 409)
        evidence = self.get_json("/export/evidence.json")
        self.assertEqual(evidence.status_code, 409)
        self.assertEqual(evidence.json()["error"]["code"], "export_not_allowed")
        report = self.get_json("/export/report.md")
        self.assertEqual(report.status_code, 409)
        self.assertEqual(report.json()["error"]["code"], "export_not_allowed")

    def test_excel_formal_export_contains_worksheet_locations(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0], [12, 4.0], [15, 2.0], [20, 3.0], [25, 9.0]])
        upload = upload_file(self.client, "export.xlsx", raw, content_type=XLSX_MEDIA_TYPE)
        self.assertEqual(upload.status_code, 201, upload.text)
        flow = prepare_ready_task(self.client, dataset=upload.json())
        task_id = flow["task"]["task_id"]
        result = run_verification(self.client, task_id, reported_value=4.0, x_min=10, x_max=20).json()
        self.assertEqual(result["status"], "passed")

        payload = self.client.get(f"/tasks/{task_id}/export/results.json").json()
        validate_schema(payload, "formal-export.schema.json")
        self.assertEqual(payload["result"]["source"]["worksheet"], "Data")
        self.assertEqual(payload["result"]["source"]["worksheet_rows"], [2, 3, 4, 5])
        self.assertEqual(payload["result"]["result"]["peak_cell"], "B3")
        self.assertEqual(payload["result"]["source"]["cell_range"], "A2:B5")
        self.assertEqual(payload["dataset"]["source_kind"], "excel")

        csv_response = self.client.get(f"/tasks/{task_id}/export/results.csv")
        self.assertEqual(csv_response.status_code, 200, csv_response.text)
        rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8"))))
        row = rows[0]
        self.assertEqual(row["source_kind"], "excel")
        self.assertEqual(row["worksheet"], "Data")
        self.assertEqual(row["header_row"], "1")
        self.assertEqual(row["peak_worksheet_row"], "3")
        self.assertEqual(row["peak_cell"], "B3")
        self.assertEqual(json.loads(row["worksheet_rows"]), [2, 3, 4, 5])
        self.assertEqual(row["csv_lines"], "")
        self.assertEqual(row["peak_csv_line"], "")
        self.assertEqual(row["cell_range"], "A2:B5")

    def test_formal_export_missing_task_is_404(self) -> None:
        missing = self.client.get("/tasks/task_missing/export/results.json")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "resource_not_found")


if __name__ == "__main__":
    unittest.main()
