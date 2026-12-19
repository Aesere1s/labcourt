"""B2: Excel (.xlsx) dataset adapter, upload and CSV/Excel equivalence."""
from __future__ import annotations

import copy
import io
import json
import unittest

from app.services.calculation_errors import CalculationFailure
from app.services.dataset_adapter import read_csv_dataset
from app.services.deterministic_calculator import DeterministicCalculator
from tests.helpers import (
    RULE_PAYLOAD, XLSX_MEDIA_TYPE, extract_rule, make_xlsx_bytes, new_env,
    prepare_ready_task, run_verification, upload_file, validate_schema,
)


def calculator_rule(*, confirmed: bool = True) -> dict:
    return {
        **copy.deepcopy(RULE_PAYLOAD),
        "rule_id": "rule_xlsx_001",
        "task_id": "task_xlsx_001",
        "operation": "peak",
        "status": "confirmed" if confirmed else "extracted",
        "user_confirmed": confirmed,
        "confirmed_by": "tester" if confirmed else None,
        "confirmed_at": "2026-12-20T00:00:00Z" if confirmed else None,
        "version": 1,
        "revision_history": [],
    }


CSV_BYTES = b"dt,counts\n10,1.0\n12,4.0\n15,2.0\n20,3.0\n25,9.0\n"


class CsvPhysicalLineTests(unittest.TestCase):
    def test_multiline_quoted_field_tracks_record_start_physical_lines(self) -> None:
        data = read_csv_dataset({
            "filename": "multiline.csv",
            "content_csv": b'x,y\n1,2\n3,"4\n5"\n6,7\n',
        })

        self.assertEqual(len(data.rows), 3)
        self.assertEqual(data.csv_lines, [2, 3, 5])
        self.assertEqual(data.rows[1]["y"], "4\n5")


class ExcelAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.calculator = DeterministicCalculator()
        self.rule = calculator_rule()

    def write_file(self, name: str, raw: bytes) -> str:
        path = self.env.tmp / name
        path.write_bytes(raw)
        return str(path)

    def run_excel(self, raw: bytes, *, name: str = "sample.xlsx", sheet_name: str | None = None,
                  header_row: int | None = 1, x_min: float = 10, x_max: float = 20,
                  reported_value: float = 4.0, rule: dict | None = None) -> dict:
        path = self.write_file(name, raw)
        dataset = {
            "dataset_id": "dataset_xlsx_001", "filename": name, "file_path": path,
            "media_type": XLSX_MEDIA_TYPE, "source_kind": "excel", "sha256": "0" * 64,
            "sheet_name": sheet_name, "header_row": header_row,
        }
        return self.calculator.calculate(
            rule=rule or self.rule, dataset=dataset, x_min=x_min, x_max=x_max,
            range_unit="ns", reported_value=reported_value,
        )

    def test_csv_and_excel_produce_identical_peak_and_locations(self) -> None:
        csv_path = self.write_file("sample.csv", CSV_BYTES)
        csv_result = self.calculator.calculate(
            rule=self.rule,
            dataset={"dataset_id": "dataset_csv_001", "filename": "sample.csv", "file_path": csv_path,
                     "media_type": "text/csv", "source_kind": "csv", "sha256": "0" * 64},
            x_min=10, x_max=20, range_unit="ns", reported_value=4.0,
        )
        xlsx_raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0], [12, 4.0], [15, 2.0], [20, 3.0], [25, 9.0]])
        xlsx_result = self.run_excel(xlsx_raw)

        self.assertEqual(csv_result["status"], "passed")
        self.assertEqual(xlsx_result["status"], "passed")
        self.assertEqual(csv_result["comparison_status"], xlsx_result["comparison_status"])
        for key in ("peak_x", "peak_y", "peak_data_row", "unit"):
            self.assertEqual(csv_result["result"][key], xlsx_result["result"][key], key)
        self.assertEqual(csv_result["result"]["peak_y"], 4.0)
        self.assertEqual(csv_result["result"]["peak_x"], 12.0)
        self.assertEqual(csv_result["result"]["peak_data_row"], 2)
        self.assertEqual(csv_result["source"]["rows"], [1, 2, 3, 4])
        self.assertEqual(xlsx_result["source"]["rows"], [1, 2, 3, 4])
        self.assertEqual(csv_result["source"]["point_count"], xlsx_result["source"]["point_count"])
        self.assertEqual(csv_result["source"]["row_range"], xlsx_result["source"]["row_range"])

        # CSV physical lines: header is line 1, first data record is line 2.
        self.assertEqual(csv_result["source"]["source_kind"], "csv")
        self.assertEqual(csv_result["source"]["csv_lines"], [2, 3, 4, 5])
        self.assertEqual(csv_result["source"]["csv_line_number_basis"], "one_based_csv_line_including_header")
        self.assertEqual(csv_result["source"]["row_number_basis"], "one_based_data_row_excluding_header")
        self.assertEqual(csv_result["result"]["peak_csv_line"], 3)
        self.assertIsNone(csv_result["source"]["worksheet"])
        self.assertIsNone(csv_result["source"]["worksheet_rows"])
        self.assertIsNone(csv_result["source"]["cell_range"])
        self.assertNotIn("peak_worksheet_row", csv_result["result"])
        self.assertNotIn("peak_cell", csv_result["result"])

        # Excel keeps data rows + worksheet coordinates + cells.
        self.assertEqual(xlsx_result["source"]["source_kind"], "excel")
        self.assertEqual(xlsx_result["source"]["worksheet"], "Data")
        self.assertEqual(xlsx_result["source"]["header_row"], 1)
        self.assertEqual(xlsx_result["source"]["worksheet_rows"], [2, 3, 4, 5])
        self.assertEqual(xlsx_result["source"]["cell_range"], "A2:B5")
        self.assertEqual(xlsx_result["result"]["peak_worksheet_row"], 3)
        self.assertEqual(xlsx_result["result"]["peak_cell"], "B3")
        self.assertNotIn("peak_csv_line", xlsx_result["result"])
        self.assertIsNone(xlsx_result["source"]["csv_lines"])
        validate_schema(xlsx_result, "result.schema.json")
        validate_schema(csv_result, "result.schema.json")

    def test_worksheet_selection_and_header_row_detection(self) -> None:
        from openpyxl import Workbook

        wb = Workbook()
        meta = wb.active
        meta.title = "Meta"
        meta.append(["this sheet is not the data"])
        sheet = wb.create_sheet("Data")
        sheet.append(["Experiment title"])
        sheet.append(["unit: ns / counts"])
        sheet.append(["dt", "counts"])
        for row in ((10, 1.0), (12, 4.0), (15, 2.0), (20, 3.0), (25, 9.0)):
            sheet.append(list(row))
        buffer = io.BytesIO()
        wb.save(buffer)
        wb.close()

        result = self.run_excel(buffer.getvalue(), sheet_name="Data", header_row=3)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["source"]["worksheet"], "Data")
        self.assertEqual(result["source"]["header_row"], 3)
        self.assertEqual(result["source"]["worksheet_rows"], [4, 5, 6, 7])
        self.assertEqual(result["result"]["peak_worksheet_row"], 5)
        self.assertEqual(result["result"]["peak_cell"], "B5")
        self.assertEqual(result["source"]["cell_range"], "A4:B7")
        self.assertEqual(result["source"]["rows"], [1, 2, 3, 4])
        self.assertEqual(result["source"]["point_count"], 4)
        self.assertEqual(result["value_quality"]["out_of_range_invalid_values_ignored"], 0)

    def test_non_numeric_excel_value_reports_data_and_worksheet_rows(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, "oops"], [12, 4.0]])
        result = self.run_excel(raw)
        self.assertEqual(result["status"], "not_evaluable")
        self.assertEqual(result["errors"][0]["code"], "non_numeric_value")
        self.assertEqual(result["errors"][0]["details"]["rows"], [1])
        self.assertEqual(result["errors"][0]["details"]["worksheet_rows"], [2])
        self.assertEqual(result["value_quality"]["non_numeric_rows"], [1])
        self.assertEqual(result["value_quality"]["non_numeric_worksheet_rows"], [2])
        self.assertIsNone(result["source"])

    def test_missing_column_and_empty_range_on_excel(self) -> None:
        missing = self.run_excel(make_xlsx_bytes([["dt", "other"], [10, 1.0]]))
        self.assertEqual(missing["status"], "not_evaluable")
        self.assertEqual(missing["errors"][0]["code"], "missing_column")
        self.assertIn("counts", missing["errors"][0]["message"])
        empty = self.run_excel(make_xlsx_bytes([["dt", "counts"], [10, 1.0]]), x_min=100, x_max=110)
        self.assertEqual(empty["status"], "not_evaluable")
        self.assertEqual(empty["errors"][0]["code"], "empty_range")

    def test_unconfirmed_rule_is_blocked_before_reading_excel(self) -> None:
        dataset = {"dataset_id": "dataset_missing", "filename": "nope.xlsx",
                   "file_path": str(self.env.tmp / "nope.xlsx"), "source_kind": "excel",
                   "media_type": XLSX_MEDIA_TYPE, "sha256": "0" * 64, "header_row": 1}
        with self.assertRaises(CalculationFailure) as raised:
            self.calculator.calculate(rule=calculator_rule(confirmed=False), dataset=dataset,
                                      x_min=0, x_max=1, range_unit="ns")
        self.assertEqual(raised.exception.code, "rule_not_confirmed")

    def test_excel_error_paths(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0]])
        with self.assertRaises(CalculationFailure) as raised:
            self.run_excel(raw, sheet_name="NotThere")
        self.assertEqual(raised.exception.code, "worksheet_not_found")
        self.assertEqual(raised.exception.details["worksheet"], "NotThere")
        self.assertIn("Data", raised.exception.details["available"])
        with self.assertRaises(CalculationFailure) as raised:
            self.run_excel(raw, header_row=99)
        self.assertEqual(raised.exception.code, "header_row_invalid")
        with self.assertRaises(CalculationFailure) as raised:
            self.run_excel(b"not a zip file")
        self.assertEqual(raised.exception.code, "malformed_excel")
        with self.assertRaises(CalculationFailure) as raised:
            self.run_excel(raw, name="legacy.xls")
        self.assertEqual(raised.exception.code, "unsupported_file_format")

    def test_header_row_zero_is_rejected(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0]])
        with self.assertRaises(CalculationFailure) as raised:
            self.run_excel(raw, header_row=0)
        self.assertEqual(raised.exception.code, "header_row_invalid")


class ExcelApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client

    def test_upload_schema_and_run_xlsx_through_api(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0], [12, 4.0], [15, 2.0], [20, 3.0], [25, 9.0]])
        upload = upload_file(self.client, "sample.xlsx", raw, content_type=XLSX_MEDIA_TYPE)
        self.assertEqual(upload.status_code, 201, upload.text)
        dataset = upload.json()
        validate_schema(dataset, "dataset.schema.json")
        self.assertEqual(dataset["source_kind"], "excel")
        self.assertEqual(dataset["media_type"], XLSX_MEDIA_TYPE)
        self.assertEqual(dataset["sheet_name"], "Data")
        self.assertEqual(dataset["header_row"], 1)
        self.assertEqual(dataset["row_count"], 5)
        self.assertEqual([c["name"] for c in dataset["columns"]], ["dt", "counts"])
        self.assertTrue(all(c["data_type"] == "number" for c in dataset["columns"]))

        schema = self.client.get(f"/datasets/{dataset['dataset_id']}/schema")
        self.assertEqual(schema.status_code, 200)
        self.assertNotIn("file_path", schema.json())

        prepared = prepare_ready_task(self.client, dataset=dataset)
        response = run_verification(self.client, prepared["task"]["task_id"], reported_value=4.0,
                                    x_min=10, x_max=20)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["source"]["source_kind"], "excel")
        self.assertEqual(result["source"]["worksheet"], "Data")
        self.assertEqual(result["source"]["worksheet_rows"], [2, 3, 4, 5])
        self.assertEqual(result["result"]["peak_cell"], "B3")
        self.assertEqual(result["result"]["peak_data_row"], 2)
        validate_schema(result, "result.schema.json")

        evidence = self.client.get(f"/tasks/{prepared['task']['task_id']}/export/evidence.json")
        self.assertEqual(evidence.status_code, 200, evidence.text)
        self.assertEqual(evidence.json()["data_source"]["source_kind"], "excel")
        self.assertEqual(evidence.json()["data_source"]["cell_range"], "A2:B5")
        validate_schema(evidence.json(), "evidence.schema.json")

    def test_upload_xlsx_with_sheet_and_header_row_form_fields(self) -> None:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "Data"
        ws.append(["Title"])
        ws.append(["dt", "counts"])
        ws.append([10, 1.0])
        ws.append([12, 4.0])
        buffer = io.BytesIO()
        wb.save(buffer)
        wb.close()
        upload = upload_file(self.client, "select.xlsx", buffer.getvalue(), content_type=XLSX_MEDIA_TYPE,
                             data={"sheet_name": "Data", "header_row": "2"})
        self.assertEqual(upload.status_code, 201, upload.text)
        dataset = upload.json()
        self.assertEqual(dataset["header_row"], 2)
        self.assertEqual(dataset["row_count"], 2)
        self.assertEqual(dataset["sheet_name"], "Data")

    def test_upload_rejects_missing_sheet_bad_excel_and_unsupported_ext(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0]])
        missing_sheet = upload_file(self.client, "x.xlsx", raw, content_type=XLSX_MEDIA_TYPE,
                                    data={"sheet_name": "Nope"})
        self.assertEqual(missing_sheet.status_code, 400)
        self.assertEqual(missing_sheet.json()["error"]["code"], "worksheet_not_found")
        bad = upload_file(self.client, "bad.xlsx", b"broken", content_type=XLSX_MEDIA_TYPE)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["error"]["code"], "malformed_excel")
        legacy = upload_file(self.client, "legacy.xls", b"anything", content_type="application/vnd.ms-excel")
        self.assertEqual(legacy.status_code, 400)
        self.assertEqual(legacy.json()["error"]["code"], "unsupported_file_format")
        bad_header = upload_file(self.client, "h.xlsx", raw, content_type=XLSX_MEDIA_TYPE,
                                 data={"header_row": "0"})
        self.assertEqual(bad_header.status_code, 400)
        self.assertEqual(bad_header.json()["error"]["code"], "header_row_invalid")

    def test_csv_upload_with_sheet_name_is_rejected(self) -> None:
        response = upload_file(self.client, "a.csv", CSV_BYTES, content_type="text/csv",
                               data={"sheet_name": "Data"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
