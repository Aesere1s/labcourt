"""End-to-end API workflow: rule confirmation gate -> CSV -> peak -> evidence -> agent."""
from __future__ import annotations

import json
import unittest

from tests.helpers import (
    XENON_CSV, bind_dataset, confirm_rule, create_task, extract_rule,
    new_env, prepare_ready_task, run_verification, upload_file, upload_xenon_csv,
    validate_schema,
)


class ApiWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client

    def test_health_and_version(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertEqual(health.json()["service_version"], "paperprobe-backend-0.2.0")
        version = self.client.get("/version")
        self.assertEqual(version.status_code, 200)
        self.assertEqual(version.json()["contract_version"], "paperprobe-contract-0.1")
        openapi = self.client.get("/openapi.json")
        self.assertEqual(openapi.status_code, 200)
        paths = openapi.json()["paths"]
        actual = {(method.upper(), path) for path, ops in paths.items() for method in ops}
        expected = {
            ("GET", "/health"), ("GET", "/version"), ("POST", "/papers"),
            ("GET", "/papers/{paper_id}"), ("POST", "/tasks"), ("GET", "/tasks/{task_id}"),
            ("PATCH", "/tasks/{task_id}"), ("POST", "/tasks/{task_id}/extract-rule"),
            ("GET", "/tasks/{task_id}/rules"), ("POST", "/tasks/{task_id}/rules"),
            ("GET", "/tasks/{task_id}/rules/{rule_id}"), ("PATCH", "/tasks/{task_id}/rules/{rule_id}"),
            ("POST", "/tasks/{task_id}/rules/{rule_id}/confirm"),
            ("POST", "/tasks/{task_id}/paper-record"), ("POST", "/paper-records"),
            ("GET", "/paper-records"), ("GET", "/paper-records/{record_id}"),
            ("GET", "/paper-records/{record_id}/history"),
            ("PATCH", "/paper-records/{record_id}/fields/{field_id}"),
            ("POST", "/paper-records/{record_id}/fields/{field_id}/confirm"),
            ("POST", "/paper-records/{record_id}/fields/{field_id}/suspend"),
            ("POST", "/datasets"), ("POST", "/datasets/upload"),
            ("GET", "/datasets/{dataset_id}/schema"), ("POST", "/tasks/{task_id}/run"),
            ("GET", "/tasks/{task_id}/result"), ("GET", "/tasks/{task_id}/results"),
            ("POST", "/tasks/{task_id}/suspend"), ("POST", "/tasks/{task_id}/resume"),
            ("GET", "/tasks/{task_id}/export/evidence.json"),
            ("GET", "/tasks/{task_id}/export/report.md"),
            ("GET", "/tasks/{task_id}/export/results.json"),
            ("GET", "/tasks/{task_id}/export/results.csv"),
            ("GET", "/agent/tools/verification-task/{task_id}"),
            ("GET", "/agent/tools/verification-result/{task_id}"),
            ("POST", "/agent/tools/explain-verification-result/{task_id}"),
        }
        self.assertEqual(actual, expected)

    def test_unconfirmed_rule_is_rejected_then_full_loop_passes(self) -> None:
        task = create_task(self.client)
        rule = extract_rule(self.client, task["task_id"])
        dataset = upload_xenon_csv(self.client)
        bind_dataset(self.client, task["task_id"], dataset)

        blocked = run_verification(self.client, task["task_id"])
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "rule_not_confirmed")
        self.assertEqual(self.client.get(f"/tasks/{task['task_id']}/result").status_code, 404)

        rule = confirm_rule(self.client, task["task_id"], rule["rule_id"])
        self.assertEqual(rule["status"], "confirmed")
        response = run_verification(self.client, task["task_id"])
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["result"]["peak_dt"], 4.0)
        self.assertAlmostEqual(result["result"]["peak_y"], 1.0169659688461157)
        self.assertEqual(result["result"]["peak_data_row"], 14)
        self.assertEqual(result["result"]["peak_csv_line"], 15)
        self.assertEqual(result["source"]["rows"], list(range(10, 21)))
        self.assertEqual(result["source"]["row_range"], [10, 20])
        self.assertEqual(result["source"]["csv_lines"], list(range(11, 22)))
        self.assertEqual(result["source"]["point_count"], 11)
        self.assertEqual(result["source"]["row_number_basis"], "one_based_data_row_excluding_header")
        self.assertEqual(result["source"]["csv_line_number_basis"], "one_based_csv_line_including_header")
        self.assertEqual(result["source"]["file"], XENON_CSV.name)
        self.assertEqual(result["source"]["x_column"], "dt")
        self.assertEqual(result["source"]["y_column"], "counts")
        self.assertEqual(result["calculation"]["formula"], "peak = max(counts)")
        self.assertIn("counts", result["calculation"]["steps"][0])
        validate_schema(result, "result.schema.json")

        task_after = self.client.get(f"/tasks/{task['task_id']}").json()
        self.assertEqual(task_after["status"], "passed")
        self.assertEqual(task_after["current_result_id"], result["result_id"])
        self.assertEqual(task_after["result_version"], 1)

        stored_result = self.client.get(f"/tasks/{task['task_id']}/result")
        self.assertEqual(stored_result.status_code, 200)
        self.assertEqual(stored_result.json()["result_id"], result["result_id"])

        evidence_response = self.client.get(f"/tasks/{task['task_id']}/export/evidence.json")
        self.assertEqual(evidence_response.status_code, 200)
        evidence = evidence_response.json()
        validate_schema(evidence, "evidence.schema.json")
        self.assertEqual(evidence["data_source"]["rows"], list(range(10, 21)))
        self.assertEqual(evidence["data_source"]["csv_lines"], list(range(11, 22)))
        self.assertTrue(evidence["export_allowed"])
        self.assertTrue(evidence["formal_result_export_allowed"])
        self.assertEqual(evidence["values"]["recomputed"], result["result"]["peak_y"])

        report = self.client.get(f"/tasks/{task['task_id']}/export/report.md")
        self.assertEqual(report.status_code, 200)
        self.assertIn("PaperProbe-LabTrace 核验报告", report.text)
        self.assertIn("数据记录序号（不含表头）", report.text)
        self.assertIn("CSV 物理行号（含表头）", report.text)

        agent_task = self.client.get(f"/agent/tools/verification-task/{task['task_id']}")
        self.assertEqual(agent_task.status_code, 200)
        self.assertEqual(agent_task.json()["answer_basis"], "deterministic_tool_result")
        agent_result = self.client.get(f"/agent/tools/verification-result/{task['task_id']}")
        self.assertEqual(agent_result.status_code, 200)
        self.assertAlmostEqual(agent_result.json()["recomputed_value"], 1.0169659688461157)
        explain = self.client.post(f"/agent/tools/explain-verification-result/{task['task_id']}",
                                   json={"question": "为什么复算值和论文报告值相同？"})
        self.assertEqual(explain.status_code, 200)
        self.assertEqual(explain.json()["answer_basis"], "deterministic_tool_result")
        self.assertEqual(explain.json()["summary"]["result_version"], 1)

        runs = self.env.read_jsonl("runs.jsonl")
        self.assertGreaterEqual(len(runs), 2)
        self.assertEqual(runs[0]["status"], "failed")
        self.assertIn("确认", runs[0]["error_reason"])
        self.assertIsNotNone(runs[-1]["result_summary"]["result_id"])
        calls = self.env.read_jsonl("calls.jsonl")
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(item["read_only"] is True for item in calls))

    def test_dataset_schema_endpoint_hides_internal_path(self) -> None:
        dataset = upload_xenon_csv(self.client)
        validate_schema(dataset, "dataset.schema.json")
        self.assertEqual(dataset["source_kind"], "csv")
        self.assertEqual(dataset["row_count"], 279)
        self.assertEqual([c["name"] for c in dataset["columns"]], ["dt", "counts"])
        self.assertTrue(all(c["data_type"] == "number" for c in dataset["columns"]))
        schema = self.client.get(f"/datasets/{dataset['dataset_id']}/schema")
        self.assertEqual(schema.status_code, 200)
        self.assertNotIn("file_path", schema.json())
        self.assertEqual(schema.json()["sha256"], dataset["sha256"])

    def test_malformed_csv_upload_is_rejected(self) -> None:
        response = upload_file(self.client, "bad.csv", b"x,y\n1,2,3\n", content_type="text/csv")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "malformed_csv")

    def test_prepare_ready_task_helper(self) -> None:
        prepared = prepare_ready_task(self.client)
        self.assertEqual(prepared["task"]["status"], "rule_confirmed")
        response = run_verification(self.client, prepared["task"]["task_id"], reported_value=0.8)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "different")
        self.assertAlmostEqual(response.json()["difference"]["absolute"],
                               1.0169659688461157 - 0.8)


if __name__ == "__main__":
    unittest.main()
