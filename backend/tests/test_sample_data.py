"""B7: regression for documented backend sample data (CSV, XLSX, paper record)."""
from __future__ import annotations

import json
import unittest

from app.services.calculation_errors import CalculationFailure
from app.services.deterministic_calculator import DeterministicCalculator
from tests.helpers import BACKEND_ROOT, new_env, run_verification, upload_file

SAMPLE_DIR = BACKEND_ROOT / "sample-data"
PEAK = 4.80


class SampleDataRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client
        self.calculator = DeterministicCalculator()
        self.rule = json.loads((SAMPLE_DIR / "peak_rule.json").read_text(encoding="utf-8"))

    def run_csv(self, filename: str, *, x_min: float = 10, x_max: float = 20,
                reported_value: float | None = PEAK, confirmed: bool = True) -> dict:
        rule = dict(self.rule)
        if not confirmed:
            rule.update({"status": "extracted", "user_confirmed": False,
                         "confirmed_by": None, "confirmed_at": None})
        path = SAMPLE_DIR / filename
        dataset = {"dataset_id": f"dataset_{path.stem}", "filename": filename, "file_path": str(path),
                   "media_type": "text/csv", "source_kind": "csv", "sha256": "0" * 64}
        return self.calculator.calculate(rule=rule, dataset=dataset, x_min=x_min, x_max=x_max,
                                         range_unit="ns", reported_value=reported_value)

    def test_normal_csv(self) -> None:
        result = self.run_csv("peak_normal.csv")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["result"]["peak_x"], 16.0)
        self.assertEqual(result["result"]["peak_y"], 4.80)
        self.assertEqual(result["result"]["peak_data_row"], 4)
        self.assertEqual(result["result"]["peak_csv_line"], 5)
        self.assertEqual(result["source"]["rows"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(result["source"]["csv_lines"], [2, 3, 4, 5, 6, 7])

    def test_normal_xlsx_matches_csv(self) -> None:
        csv_result = self.run_csv("peak_normal.csv")
        path = SAMPLE_DIR / "peak_xlsx_normal.xlsx"
        dataset = {"dataset_id": "dataset_peak_xlsx", "filename": path.name, "file_path": str(path),
                   "media_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   "source_kind": "excel", "sha256": "0" * 64, "sheet_name": "peak_normal", "header_row": 1}
        xlsx_result = self.calculator.calculate(rule=self.rule, dataset=dataset, x_min=10, x_max=20,
                                                range_unit="ns", reported_value=PEAK)
        self.assertEqual(xlsx_result["status"], "passed")
        self.assertEqual(xlsx_result["result"]["peak_x"], csv_result["result"]["peak_x"])
        self.assertEqual(xlsx_result["result"]["peak_y"], csv_result["result"]["peak_y"])
        self.assertEqual(xlsx_result["source"]["rows"], csv_result["source"]["rows"])
        self.assertEqual(xlsx_result["source"]["worksheet"], "peak_normal")
        self.assertEqual(xlsx_result["source"]["worksheet_rows"], [2, 3, 4, 5, 6, 7])
        self.assertEqual(xlsx_result["source"]["cell_range"], "A2:B7")
        self.assertEqual(xlsx_result["result"]["peak_worksheet_row"], 5)
        self.assertEqual(xlsx_result["result"]["peak_cell"], "B5")

    def test_different_empty_missing_invalid_and_unconfirmed(self) -> None:
        different = self.run_csv("peak_different.csv")
        self.assertEqual(different["status"], "different")
        self.assertEqual(different["result"]["peak_y"], 4.20)
        empty = self.run_csv("peak_empty_range.csv", x_min=30, x_max=40)
        self.assertEqual(empty["status"], "not_evaluable")
        self.assertEqual(empty["errors"][0]["code"], "empty_range")
        missing = self.run_csv("peak_missing_column.csv")
        self.assertEqual(missing["status"], "not_evaluable")
        self.assertEqual(missing["errors"][0]["code"], "missing_column")
        invalid = self.run_csv("peak_invalid_value.csv")
        self.assertEqual(invalid["status"], "not_evaluable")
        self.assertEqual(invalid["errors"][0]["code"], "non_numeric_value")
        self.assertEqual(invalid["errors"][0]["details"]["rows"], [3])
        self.assertEqual(invalid["errors"][0]["details"]["csv_lines"], [4])
        with self.assertRaises(CalculationFailure) as raised:
            self.run_csv("peak_normal.csv", confirmed=False)
        self.assertEqual(raised.exception.code, "rule_not_confirmed")

    def test_sample_api_flow_with_xlsx_and_paper_record_sample(self) -> None:
        # Excel upload + paper-record sample import/confirm/bind/run through HTTP.
        xlsx = upload_file(self.client, "peak_xlsx_normal.xlsx", (SAMPLE_DIR / "peak_xlsx_normal.xlsx").read_bytes(),
                           content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertEqual(xlsx.status_code, 201, xlsx.text)
        record_payload = json.loads((SAMPLE_DIR / "paper_record_sample.json").read_text(encoding="utf-8"))
        record = self.client.post("/paper-records", json=record_payload)
        self.assertEqual(record.status_code, 201, record.text)
        record_id = record.json()["record_id"]
        confirm = self.client.post(f"/paper-records/{record_id}/fields/reported_peak/confirm",
                                   json={"actor": "tester"})
        self.assertEqual(confirm.status_code, 200, confirm.text)

        paper = self.client.post("/papers", json={"title": "Backend sample paper", "doi": None,
                                                  "file_sha256": "a" * 64}).json()
        task = self.client.post("/tasks", json={
            "paper": paper["paper_id"],
            "target": {"type": "figure", "label": "Sample", "description": "sample peak"},
            "data_sources": [],
            "record_id": record_id,
        }).json()
        task_id = task["task_id"]
        rule_payload = {k: self.rule[k] for k in ("formula", "formula_text", "variables", "conditions",
                                                   "tolerance", "paper_source")}
        rule = self.client.post(f"/tasks/{task_id}/extract-rule", json=rule_payload)
        self.assertEqual(rule.status_code, 201, rule.text)
        self.client.post(f"/tasks/{task_id}/rules/{rule.json()['rule_id']}/confirm",
                         json={"confirmed_by": "tester"})
        self.client.patch(f"/tasks/{task_id}", json={"data_sources": [{
            "dataset_id": xlsx.json()["dataset_id"], "filename": xlsx.json()["filename"],
            "sha256": xlsx.json()["sha256"]}]})
        result = run_verification(self.client, task_id, reported_value=PEAK, x_min=10, x_max=20)
        self.assertEqual(result.status_code, 200, result.text)
        body = result.json()
        self.assertEqual(body["status"], "passed")
        self.assertEqual(body["paper_record_value"], PEAK)
        self.assertEqual(body["paper_record"]["field_id"], "reported_peak")
        self.assertEqual(body["source"]["worksheet"], "peak_normal")
        self.assertEqual(body["result"]["peak_cell"], "B5")


if __name__ == "__main__":
    unittest.main()
