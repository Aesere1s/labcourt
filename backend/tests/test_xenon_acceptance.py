"""Acceptance tests driven by the preserved xenon case fixture."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from app.models import Evidence, Result
from app.services.deterministic_calculator import CalculationFailure, DeterministicCalculator
from app.services.run_export import build_evidence, report_markdown
from app.tools.verification_tools import get_verification_result


ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = ROOT / "PaperProbe-case-xenon-v2.0"


class XenonAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.case_set = json.loads((CASE_DIR / "evidence/acceptance-cases-v1.json").read_text(encoding="utf-8"))
        cls.rule_template = json.loads((CASE_DIR / "evidence/rule-xenon-waveform-495-peak-v1.json").read_text(encoding="utf-8"))
        cls.calculator = DeterministicCalculator()

    def run_case(self, case: dict, *, confirmed: bool = True) -> dict:
        rule = dict(self.rule_template)
        rule.update({
            "operation": "peak",
            "status": "confirmed" if confirmed else "extracted",
            "user_confirmed": confirmed,
            "task_id": "acceptance-task",
            "tolerance": {"type": "relative", "value": case.get("tolerance", {}).get("value", 0.02), "unit": "%"},
            "paper_source": {
                "document": "First time-resolved measurement of infrared scintillation light in gaseous xenon",
                "page": 1,
                "section": "acceptance fixture",
                "figure": "waveform_495.csv",
                "quote": "peak = max(counts)",
            },
        })
        dataset_path = CASE_DIR / case["source_file"]
        dataset = {
            "dataset_id": f"dataset-{case['case_id']}",
            "filename": dataset_path.name,
            "file_path": str(dataset_path),
            "media_type": "text/csv",
            "source_kind": "csv",
            "sha256": "0" * 64,
        }
        return self.calculator.calculate(
            rule=rule,
            dataset=dataset,
            x_min=case["x_min"],
            x_max=case["x_max"],
            range_unit="ns",
            reported_value=case.get("reported_value"),
        )

    def test_normal_case(self) -> None:
        case = next(c for c in self.case_set["cases"] if c["case_id"] == "normal-01")
        result = self.run_case(case)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["result"]["peak_dt"], 4)
        self.assertEqual(result["result"]["peak_y"], 1.0169659688461157)
        self.assertEqual(result["source"]["rows"], list(range(10, 21)))
        self.assertEqual(result["source"]["row_range"], [10, 20])
        self.assertEqual(result["source"]["csv_lines"], list(range(11, 22)))
        self.assertEqual(result["result"]["peak_data_row"], 14)
        self.assertEqual(result["result"]["peak_csv_line"], 15)
        self.assertEqual(result["source"]["row_number_basis"], "one_based_data_row_excluding_header")
        self.assertEqual(result["source"]["csv_line_number_basis"], "one_based_csv_line_including_header")
        self.assertEqual(result["source"]["point_count"], 11)
        self.assertEqual(result["calculation"]["formula"], "peak = max(counts)")

    def test_different_case(self) -> None:
        case = next(c for c in self.case_set["cases"] if c["case_id"] == "different-01")
        result = self.run_case(case)
        self.assertEqual(result["status"], "different")
        self.assertEqual(result["result"]["peak_dt"], 4)
        self.assertEqual(result["result"]["peak_y"], 1.0169659688461157)

    def test_empty_range_is_not_evaluable_with_reason(self) -> None:
        case = next(c for c in self.case_set["cases"] if c["case_id"] == "empty-range-01")
        result = self.run_case(case)
        self.assertEqual(result["status"], "not_evaluable")
        self.assertTrue(any(error["code"] == "empty_range" and "没有数据点" in error["message"] for error in result["errors"]))

    def test_missing_counts_is_not_evaluable_with_reason(self) -> None:
        case = next(c for c in self.case_set["cases"] if c["case_id"] == "missing-column-01")
        result = self.run_case(case)
        self.assertEqual(result["status"], "not_evaluable")
        self.assertTrue(any(error["code"] == "missing_column" and "counts" in error["message"] for error in result["errors"]))

    def test_unconfirmed_rule_is_blocked_before_reading_data(self) -> None:
        case = next(c for c in self.case_set["cases"] if c["case_id"] == "normal-01")
        with self.assertRaises(CalculationFailure) as raised:
            self.run_case(case, confirmed=False)
        self.assertEqual(raised.exception.code, "rule_not_confirmed")


if __name__ == "__main__":
    unittest.main()
