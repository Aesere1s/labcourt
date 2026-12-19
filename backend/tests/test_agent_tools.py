"""B6: Agent read-only tools, unified summary, versions, export eligibility and logs."""
from __future__ import annotations

import copy
import unittest

from tests.helpers import (
    XLSX_MEDIA_TYPE, make_xlsx_bytes, new_env, prepare_ready_task,
    run_verification, upload_file,
)

PEAK = 1.0169659688461157


class AgentToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client

    def test_no_result_returns_result_not_available(self) -> None:
        flow = prepare_ready_task(self.client)
        task_id = flow["task"]["task_id"]

        result = self.client.get(f"/agent/tools/verification-result/{task_id}")
        self.assertEqual(result.status_code, 404)
        self.assertEqual(result.json()["error"]["code"], "result_not_available")
        explained = self.client.post(f"/agent/tools/explain-verification-result/{task_id}",
                                     json={"question": "峰值是多少？"})
        self.assertEqual(explained.status_code, 404)
        self.assertEqual(explained.json()["error"]["code"], "result_not_available")
        self.assertEqual(explained.json()["error"]["message"], "当前没有可引用的确定性计算结果")

        task_response = self.client.get(f"/agent/tools/verification-task/{task_id}")
        self.assertEqual(task_response.status_code, 200)
        body = task_response.json()
        self.assertFalse(body["current_result_available"])
        self.assertNotIn("answer_basis", body)
        self.assertEqual(body["versions"], [])
        self.assertTrue(body["read_only"])
        self.assertIn("没有可引用", body["message"])

        calls = self.env.read_jsonl("calls.jsonl")
        self.assertEqual(len(calls), 3)
        self.assertEqual([c["tool"] for c in calls],
                         ["get_verification_result", "explain_verification_result", "get_verification_task"])
        self.assertEqual(calls[0]["error_code"], "result_not_available")
        self.assertEqual(calls[1]["question"], "峰值是多少？")
        self.assertTrue(calls[2]["success"])
        self.assertTrue(all(c["read_only"] is True for c in calls))

    def test_tools_are_grounded_in_current_result_and_read_only(self) -> None:
        flow = prepare_ready_task(self.client)
        task_id = flow["task"]["task_id"]
        v1 = run_verification(self.client, task_id).json()
        v2 = run_verification(self.client, task_id, reported_value=0.8).json()
        self.assertEqual(v2["version"], 2)

        before = copy.deepcopy(self.env.repo.export_snapshot())
        result_response = self.client.get(f"/agent/tools/verification-result/{task_id}")
        self.assertEqual(result_response.status_code, 200, result_response.text)
        body = result_response.json()
        self.assertEqual(body["answer_basis"], "deterministic_tool_result")
        self.assertTrue(body["read_only"])
        self.assertTrue(body["current_result_available"])
        self.assertTrue(body["is_current"])
        self.assertEqual(body["status"], "different")
        self.assertEqual(body["task_status"], "different")
        self.assertEqual(body["result_id"], v2["result_id"])
        self.assertEqual(body["result_version"], 2)
        self.assertEqual(body["reported_value"], 0.8)
        self.assertEqual(body["recomputed_value"], PEAK)
        self.assertEqual(body["peak_data_row"], 14)
        self.assertEqual(body["peak_csv_line"], 15)
        self.assertEqual(body["rows"], list(range(10, 21)))
        self.assertEqual(body["row_range"], [10, 20])
        self.assertEqual(body["csv_lines"], list(range(11, 22)))
        self.assertEqual(body["row_number_basis"], "one_based_data_row_excluding_header")
        self.assertEqual(body["csv_line_number_basis"], "one_based_csv_line_including_header")
        self.assertEqual(body["source_kind"], "csv")
        self.assertEqual(body["sample_count"], 11)
        self.assertEqual(body["columns"], {"x": "dt", "y": "counts"})
        self.assertEqual(body["data_file"], "waveform_495.csv")
        self.assertEqual(body["formula"], "peak = max(counts)")
        self.assertAlmostEqual(body["difference"]["absolute"], abs(PEAK - 0.8))
        self.assertEqual(body["result"]["result_id"], v2["result_id"])
        self.assertEqual(body["evidence_id"], f"evidence_{v2['result_id']}")
        self.assertEqual(len(body["versions"]), 2)
        self.assertEqual(len(body["previous_versions"]), 1)
        prev = body["previous_versions"][0]
        self.assertEqual(prev["result_id"], v1["result_id"])
        self.assertEqual(prev["version"], 1)
        self.assertTrue(prev["superseded"])
        self.assertFalse(prev["is_current"])
        self.assertEqual(prev["superseded_reason"], "rerun")
        self.assertTrue(body["export_eligibility"]["evidence_export_allowed"])
        self.assertFalse(body["export_eligibility"]["formal_result_export_allowed"])
        self.assertIn("different", body["export_eligibility"]["formal_result_export_block_reason"])
        self.assertIn("检查", body["next_action"])

        task_response = self.client.get(f"/agent/tools/verification-task/{task_id}").json()
        self.assertTrue(task_response["current_result_available"])
        self.assertEqual(task_response["status"], "different")
        self.assertEqual(task_response["result_version"], 2)
        self.assertEqual(task_response["recomputed_value"], PEAK)
        self.assertEqual(len(task_response["previous_versions"]), 1)

        explain_response = self.client.post(
            f"/agent/tools/explain-verification-result/{task_id}",
            json={"question": "为什么复算值和论文报告值不同？"})
        self.assertEqual(explain_response.status_code, 200, explain_response.text)
        explained = explain_response.json()
        self.assertEqual(explained["answer_basis"], "deterministic_tool_result")
        self.assertEqual(explained["question"], "为什么复算值和论文报告值不同？")
        self.assertEqual(explained["result_id"], v2["result_id"])
        self.assertEqual(explained["result_version"], 2)
        self.assertEqual(explained["summary"]["recomputed_value"], PEAK)
        self.assertEqual(explained["summary"]["reported_value"], 0.8)
        self.assertEqual(explained["previous_versions"][0]["version"], 1)
        self.assertTrue(explained["read_only"])

        after = self.env.repo.export_snapshot()
        self.assertEqual(before, after)

        calls = self.env.read_jsonl("calls.jsonl")
        self.assertEqual(len(calls), 3)
        explain_log = next(c for c in calls if c["tool"] == "explain_verification_result")
        self.assertEqual(explain_log["task_id"], task_id)
        self.assertEqual(explain_log["question"], "为什么复算值和论文报告值不同？")
        self.assertTrue(explain_log["success"])
        self.assertIsNone(explain_log["error_code"])
        self.assertEqual(explain_log["result_status"], "different")
        self.assertEqual(explain_log["result_version"], 2)
        self.assertEqual(explain_log["result_id"], v2["result_id"])
        self.assertEqual(explain_log["evidence_id"], f"evidence_{v2['result_id']}")
        self.assertEqual(explain_log["task_status"], "different")
        self.assertTrue(explain_log["read_only"])

    def test_excel_and_paper_record_fields_in_agent_summary(self) -> None:
        raw = make_xlsx_bytes([["dt", "counts"], [10, 1.0], [12, 4.0], [15, 2.0], [20, 3.0], [25, 9.0]])
        upload = upload_file(self.client, "agent.xlsx", raw, content_type=XLSX_MEDIA_TYPE)
        self.assertEqual(upload.status_code, 201, upload.text)
        record = self.client.post("/paper-records", json={
            "record_id": "paper_record_agent_demo", "source": "backend-sample",
            "image_sha256": "d" * 64, "image_filename": "page_02.png",
            "fields": [{
                "field_id": "reported_peak", "label": "reported peak", "raw_value": "4.0",
                "unit": "counts", "confidence": 0.88, "bbox": [5, 6, 7, 8],
            }],
        }).json()
        self.client.post(f"/paper-records/{record['record_id']}/fields/reported_peak/confirm",
                         json={"actor": "alice"})
        flow = prepare_ready_task(self.client, dataset=upload.json(),
                                  record_id=record["record_id"])
        task_id = flow["task"]["task_id"]
        run = run_verification(self.client, task_id, reported_value=4.0, x_min=10, x_max=20)
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual(run.json()["status"], "passed")

        body = self.client.get(f"/agent/tools/verification-result/{task_id}").json()
        self.assertEqual(body["source_kind"], "excel")
        self.assertEqual(body["worksheet"], "Data")
        self.assertEqual(body["worksheet_rows"], [2, 3, 4, 5])
        self.assertEqual(body["header_row"], 1)
        self.assertEqual(body["cell_range"], "A2:B5")
        self.assertEqual(body["rows"], [1, 2, 3, 4])
        self.assertEqual(body["peak_data_row"], 2)
        self.assertEqual(body["peak_worksheet_row"], 3)
        self.assertEqual(body["peak_cell"], "B3")
        self.assertIsNone(body["csv_lines"])
        self.assertIsNone(body["peak_csv_line"])
        self.assertEqual(body["sample_count"], 4)
        self.assertEqual(body["paper_record"]["record_id"], "paper_record_agent_demo")
        self.assertEqual(body["paper_record"]["field_id"], "reported_peak")
        self.assertEqual(body["paper_record"]["raw_value"], "4.0")
        self.assertEqual(body["paper_record"]["confirmed_value"], 4.0)
        self.assertEqual(body["paper_record"]["bbox"], [5, 6, 7, 8])
        self.assertEqual(body["paper_record"]["image_sha256"], "d" * 64)
        self.assertEqual(body["paper_record"]["image_filename"], "page_02.png")
        self.assertEqual(body["paper_record"]["field_status"], "confirmed")
        self.assertTrue(body["export_eligibility"]["evidence_export_allowed"])
        self.assertTrue(body["export_eligibility"]["formal_result_export_allowed"])
        self.assertEqual(body["next_action"], "查看证据来源，必要时导出报告或正式结果。")

        explained = self.client.post(f"/agent/tools/explain-verification-result/{task_id}",
                                     json={"question": "数据来源在哪里？"}).json()
        self.assertEqual(explained["summary"]["source_kind"], "excel")
        self.assertEqual(explained["summary"]["peak_cell"], "B3")
        self.assertEqual(explained["paper_record"]["record_id"], "paper_record_agent_demo")

    def test_superseded_only_is_distinct_from_no_result(self) -> None:
        flow = prepare_ready_task(self.client)
        task_id = flow["task"]["task_id"]
        v1 = run_verification(self.client, task_id).json()
        revised = self.client.patch(f"/tasks/{task_id}/rules/{flow['rule']['rule_id']}", json={
            "formula_text": "修订说明", "actor": "alice", "reason": "规则修订"})
        self.assertEqual(revised.status_code, 200, revised.text)

        result_response = self.client.get(f"/agent/tools/verification-result/{task_id}")
        self.assertEqual(result_response.status_code, 409)
        error = result_response.json()["error"]
        self.assertEqual(error["code"], "result_not_current")
        self.assertEqual(error["details"]["latest_superseded_version"], 1)
        self.assertEqual(error["details"]["latest_superseded_result_id"], v1["result_id"])
        self.assertIn("规则", error["details"]["superseded_reason"])
        self.assertEqual(error["details"]["available_versions"][0]["result_id"], v1["result_id"])
        self.assertTrue(error["details"]["available_versions"][0]["superseded"])

        explain_response = self.client.post(f"/agent/tools/explain-verification-result/{task_id}",
                                           json={"question": "解释旧值"})
        self.assertEqual(explain_response.status_code, 409)
        self.assertEqual(explain_response.json()["error"]["code"], "result_not_current")
        self.assertIn("旧版本", explain_response.json()["error"]["message"])
        self.assertIn("available_versions", explain_response.json()["error"]["details"])

        task_body = self.client.get(f"/agent/tools/verification-task/{task_id}").json()
        self.assertFalse(task_body["current_result_available"])
        self.assertEqual(len(task_body["versions"]), 1)
        self.assertTrue(task_body["versions"][0]["superseded"])
        self.assertIn("失效", task_body["message"])

        calls = self.env.read_jsonl("calls.jsonl")
        self.assertEqual(calls[0]["error_code"], "result_not_current")
        self.assertEqual(calls[0]["result_status"], "passed")
        self.assertEqual(calls[0]["result_version"], 1)
        self.assertEqual(calls[0]["result_id"], v1["result_id"])
        self.assertFalse(calls[0]["success"])
        self.assertEqual(calls[1]["error_code"], "result_not_current")
        self.assertEqual(calls[1]["question"], "解释旧值")

    def test_missing_task_returns_resource_not_found(self) -> None:
        for path in ("/agent/tools/verification-task/task_nope", "/agent/tools/verification-result/task_nope"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["code"], "resource_not_found")
        explain = self.client.post("/agent/tools/explain-verification-result/task_nope",
                                   json={"question": "?"})
        self.assertEqual(explain.status_code, 404)
        self.assertEqual(explain.json()["error"]["message"], "任务不存在")
        calls = self.env.read_jsonl("calls.jsonl")
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(c["error_code"] == "resource_not_found" for c in calls))

    def test_suspended_agent_view_reports_task_state(self) -> None:
        flow = prepare_ready_task(self.client)
        task_id = flow["task"]["task_id"]
        run_verification(self.client, task_id)
        self.client.post(f"/tasks/{task_id}/suspend", json={
            "actor": "alice", "reason": "保留原值复核", "retained_field": "reported_value"})
        body = self.client.get(f"/agent/tools/verification-result/{task_id}").json()
        self.assertEqual(body["task_status"], "suspended")
        self.assertEqual(body["status"], "passed")
        self.assertTrue(body["suspended"])
        self.assertEqual(body["suspension"]["retained_field"], "reported_value")
        self.assertEqual(body["suspension"]["retained_value"], PEAK)
        self.assertTrue(body["export_eligibility"]["evidence_export_allowed"])
        self.assertFalse(body["export_eligibility"]["formal_result_export_allowed"])
        self.assertIn("挂起", body["next_action"])
        explained = self.client.post(f"/agent/tools/explain-verification-result/{task_id}",
                                     json={"question": "现在能导出正式结果吗？"}).json()
        self.assertFalse(explained["export_eligibility"]["formal_result_export_allowed"])
        self.assertIn("挂起", explained["next_action"])


if __name__ == "__main__":
    unittest.main()
