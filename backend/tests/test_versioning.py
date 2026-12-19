"""B4: result/evidence versions, invalidation, suspension and resume."""
from __future__ import annotations

import unittest

from tests.helpers import (
    confirm_rule, new_env, prepare_ready_task, run_verification, validate_schema,
)

PEAK = 1.0169659688461157


class VersioningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client
        self.flow = prepare_ready_task(self.client)
        self.task_id = self.flow["task"]["task_id"]
        self.rule_id = self.flow["rule"]["rule_id"]

    def test_rerun_creates_new_version_and_supersedes_old(self) -> None:
        first = run_verification(self.client, self.task_id)
        self.assertEqual(first.status_code, 200, first.text)
        r1 = first.json()
        self.assertEqual(r1["version"], 1)
        evidence1 = self.client.get(f"/tasks/{self.task_id}/export/evidence.json").json()
        self.assertEqual(evidence1["result_id"], r1["result_id"])
        self.assertEqual(evidence1["version"], 1)

        second = run_verification(self.client, self.task_id)
        self.assertEqual(second.status_code, 200, second.text)
        r2 = second.json()
        self.assertEqual(r2["version"], 2)
        self.assertNotEqual(r2["result_id"], r1["result_id"])
        self.assertTrue(r2["result_id"].startswith(r1["result_id"]))
        validate_schema(r2, "result.schema.json")

        current = self.client.get(f"/tasks/{self.task_id}/result").json()
        self.assertEqual(current["result_id"], r2["result_id"])
        self.assertEqual(current["version"], 2)

        history = self.client.get(f"/tasks/{self.task_id}/results").json()
        self.assertEqual(history["current_result_id"], r2["result_id"])
        self.assertEqual(history["result_version"], 2)
        self.assertEqual(len(history["items"]), 2)
        old, new = history["items"]
        self.assertEqual(old["result_id"], r1["result_id"])
        self.assertTrue(old["superseded"])
        self.assertEqual(old["superseded_reason"], "rerun")
        self.assertEqual(old["superseded_by"], r2["result_id"])
        self.assertFalse(new["superseded"])
        self.assertIsNone(new["superseded_by"])

        evidence2 = self.client.get(f"/tasks/{self.task_id}/export/evidence.json").json()
        self.assertEqual(evidence2["result_id"], r2["result_id"])
        self.assertEqual(evidence2["version"], 2)
        validate_schema(evidence2, "evidence.schema.json")
        all_evidence = [e for e in self.env.repo.store.list("evidence") if e.get("task_id") == self.task_id]
        self.assertEqual(len(all_evidence), 2)
        old_evidence = next(e for e in all_evidence if e["version"] == 1)
        self.assertTrue(old_evidence["superseded"])
        self.assertFalse(old_evidence["export_allowed"])
        self.assertFalse(old_evidence["formal_result_export_allowed"])
        self.assertEqual(old_evidence["superseded_by"], evidence2["evidence_id"])

        task = self.client.get(f"/tasks/{self.task_id}").json()
        self.assertEqual(task["status"], "passed")
        self.assertEqual(task["result_version"], 2)
        self.assertEqual(task["current_result_id"], r2["result_id"])
        run_events = [event for event in task["history"] if event["action"] == "deterministic_run"]
        self.assertEqual(len(run_events), 2)
        runs = self.env.read_jsonl("runs.jsonl")
        self.assertEqual([entry["result_version"] for entry in runs], ["1", "2"])
        self.assertEqual(runs[-1]["result_summary"]["result_version"], 2)

    def test_rule_revision_invalidates_old_results_and_requires_reconfirmation(self) -> None:
        r1 = run_verification(self.client, self.task_id).json()
        revised = self.client.patch(f"/tasks/{self.task_id}/rules/{self.rule_id}", json={
            "tolerance": {"type": "relative", "value": 100, "unit": "%"},
            "actor": "alice", "reason": "放宽容差后重新确认",
        })
        self.assertEqual(revised.status_code, 200, revised.text)
        rule = revised.json()
        self.assertEqual(rule["version"], 2)
        self.assertEqual(rule["status"], "extracted")
        self.assertFalse(rule["user_confirmed"])
        self.assertEqual(len(rule["revision_history"]), 1)
        self.assertEqual(rule["revision_history"][0]["before"]["version"], 1)
        self.assertEqual(rule["revision_history"][0]["actor"], "alice")

        task = self.client.get(f"/tasks/{self.task_id}").json()
        self.assertEqual(task["status"], "needs_rule")
        self.assertIsNone(task["current_result_id"])
        self.assertIsNone(task["evidence_id"])
        self.assertEqual(task["history"][-1]["action"], "rule_revised")
        self.assertIn("规则", task["history"][-1]["reason"])

        stale = self.client.get(f"/tasks/{self.task_id}/result")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "result_not_current")
        self.assertEqual(stale.json()["error"]["details"]["latest_superseded_version"], 1)
        history = self.client.get(f"/tasks/{self.task_id}/results").json()["items"]
        self.assertTrue(history[0]["superseded"])
        self.assertIn("规则", history[0]["superseded_reason"])

        evidence_blocked = self.client.get(f"/tasks/{self.task_id}/export/evidence.json")
        self.assertEqual(evidence_blocked.status_code, 409)
        self.assertEqual(evidence_blocked.json()["error"]["code"], "export_not_allowed")
        formal_blocked = self.client.get(f"/tasks/{self.task_id}/export/results.json")
        self.assertEqual(formal_blocked.status_code, 409)
        self.assertEqual(formal_blocked.json()["error"]["code"], "result_not_current")

        agent_result = self.client.get(f"/agent/tools/verification-result/{self.task_id}")
        self.assertEqual(agent_result.status_code, 409)
        self.assertEqual(agent_result.json()["error"]["code"], "result_not_current")
        self.assertEqual(agent_result.json()["error"]["details"]["latest_superseded_version"], 1)
        explained = self.client.post(f"/agent/tools/explain-verification-result/{self.task_id}",
                                     json={"question": "还能引用旧结果吗？"})
        self.assertEqual(explained.status_code, 409)
        self.assertEqual(explained.json()["error"]["code"], "result_not_current")
        agent_task = self.client.get(f"/agent/tools/verification-task/{self.task_id}").json()
        self.assertFalse(agent_task["current_result_available"])
        self.assertIn("失效", agent_task["message"])

        blocked_run = run_verification(self.client, self.task_id, reported_value=0.8)
        self.assertEqual(blocked_run.status_code, 409)
        self.assertEqual(blocked_run.json()["error"]["code"], "rule_not_confirmed")

        rule = confirm_rule(self.client, self.task_id, self.rule_id, confirmed_by="alice")
        self.assertEqual(rule["version"], 2)
        self.assertEqual(rule["status"], "confirmed")
        r2 = run_verification(self.client, self.task_id, reported_value=0.8)
        self.assertEqual(r2.status_code, 200, r2.text)
        result = r2.json()
        self.assertEqual(result["status"], "passed")  # 100% relative tolerance now passes 0.8
        self.assertEqual(result["version"], 2)
        self.assertNotEqual(result["result_id"], r1["result_id"])
        evidence = self.client.get(f"/tasks/{self.task_id}/export/evidence.json").json()
        self.assertEqual(evidence["rule"]["version"], 2)
        self.assertEqual(evidence["version"], 2)
        self.assertEqual(evidence["versions"]["rule_version"], "2")
        self.assertEqual(evidence["values"]["reported"], 0.8)

    def test_task_binding_patch_invalidates_but_target_patch_does_not(self) -> None:
        r1 = run_verification(self.client, self.task_id).json()

        forbidden = self.client.patch(f"/tasks/{self.task_id}", json={"status": "passed"})
        self.assertEqual(forbidden.status_code, 400)
        self.assertEqual(forbidden.json()["error"]["code"], "invalid_request")
        self.assertIn("status", forbidden.json()["error"]["fields"])
        forbidden_evidence = self.client.patch(f"/tasks/{self.task_id}", json={"evidence_id": "evidence_x"})
        self.assertEqual(forbidden_evidence.status_code, 400)

        target_only = self.client.patch(f"/tasks/{self.task_id}", json={
            "target": {"type": "figure", "label": "Fig. 2", "description": "说明文字变化"},
        })
        self.assertEqual(target_only.status_code, 200, target_only.text)
        self.assertEqual(self.client.get(f"/tasks/{self.task_id}/result").json()["result_id"], r1["result_id"])

        dataset = self.flow["dataset"]
        changed = self.client.patch(f"/tasks/{self.task_id}", json={
            "data_sources": [{"dataset_id": dataset["dataset_id"], "filename": dataset["filename"],
                              "sha256": dataset["sha256"]}],
            "actor": "alice",
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        task = changed.json()
        self.assertEqual(task["status"], "rule_confirmed")
        self.assertIsNone(task["current_result_id"])
        self.assertEqual(task["history"][-1]["action"], "task_binding_changed")
        self.assertIn("数据源", task["history"][-1]["reason"])
        old = self.client.get(f"/tasks/{self.task_id}/results").json()["items"][0]
        self.assertTrue(old["superseded"])
        self.assertIn("数据源", old["superseded_reason"])
        stale = self.client.get(f"/tasks/{self.task_id}/result")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "result_not_current")

    def test_suspend_preserves_original_value_and_blocks_formal_export_until_resume(self) -> None:
        r1 = run_verification(self.client, self.task_id)
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.json()["status"], "passed")

        conflict = self.client.post(f"/tasks/{self.task_id}/resume", json={"actor": "bob"})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["error"]["code"], "task_state_conflict")

        suspended = self.client.post(f"/tasks/{self.task_id}/suspend", json={
            "actor": "alice", "reason": "保留论文原报告值等待人工复核",
            "retained_field": "reported_value",
        })
        self.assertEqual(suspended.status_code, 200, suspended.text)
        payload = suspended.json()
        self.assertEqual(payload["task"]["status"], "suspended")
        self.assertEqual(payload["task"]["history"][-1]["action"], "task_suspended")
        evidence = payload["evidence"]
        self.assertTrue(evidence["suspended"])
        self.assertEqual(evidence["suspension"]["actor"], "alice")
        self.assertEqual(evidence["suspension"]["retained_field"], "reported_value")
        self.assertEqual(evidence["suspension"]["retained_value"], PEAK)
        self.assertIn("人工复核", evidence["suspension"]["reason"])
        self.assertTrue(evidence["export_allowed"])
        self.assertFalse(evidence["formal_result_export_allowed"])
        self.assertIn("挂起", evidence["formal_result_export_block_reason"])
        validate_schema(evidence, "evidence.schema.json")

        # Current result/evidence remain readable; formal export is blocked; evidence/report allowed.
        self.assertEqual(self.client.get(f"/tasks/{self.task_id}/result").status_code, 200)
        evidence_export = self.client.get(f"/tasks/{self.task_id}/export/evidence.json")
        self.assertEqual(evidence_export.status_code, 200, evidence_export.text)
        self.assertTrue(evidence_export.json()["suspended"])
        report = self.client.get(f"/tasks/{self.task_id}/export/report.md")
        self.assertEqual(report.status_code, 200)
        self.assertIn("挂起复核：True", report.text)
        formal = self.client.get(f"/tasks/{self.task_id}/export/results.json")
        self.assertEqual(formal.status_code, 409)
        self.assertEqual(formal.json()["error"]["code"], "export_not_allowed")
        self.assertTrue(formal.json()["error"]["details"]["suspended"])
        self.assertEqual(formal.json()["error"]["details"]["status"], "passed")
        formal_csv = self.client.get(f"/tasks/{self.task_id}/export/results.csv")
        self.assertEqual(formal_csv.status_code, 409)

        agent = self.client.get(f"/agent/tools/verification-result/{self.task_id}")
        self.assertEqual(agent.status_code, 200, agent.text)
        self.assertEqual(agent.json()["task_status"], "suspended")
        self.assertTrue(agent.json()["suspended"])
        self.assertFalse(agent.json()["export_eligibility"]["formal_result_export_allowed"])
        self.assertIn("挂起", agent.json()["next_action"])

        cannot_run = run_verification(self.client, self.task_id)
        self.assertEqual(cannot_run.status_code, 409)
        self.assertEqual(cannot_run.json()["error"]["code"], "task_not_ready")

        double_suspend = self.client.post(f"/tasks/{self.task_id}/suspend", json={"actor": "alice"})
        self.assertEqual(double_suspend.status_code, 409)
        self.assertEqual(double_suspend.json()["error"]["code"], "task_state_conflict")

        resumed = self.client.post(f"/tasks/{self.task_id}/resume", json={
            "actor": "bob", "reason": "复核完成，恢复任务",
        })
        self.assertEqual(resumed.status_code, 200, resumed.text)
        resumed_payload = resumed.json()
        self.assertEqual(resumed_payload["task"]["status"], "passed")
        self.assertEqual(resumed_payload["task"]["history"][-1]["action"], "task_resumed")
        resumed_evidence = resumed_payload["evidence"]
        self.assertFalse(resumed_evidence["suspended"])
        self.assertIsNone(resumed_evidence["suspension"])
        self.assertTrue(resumed_evidence["formal_result_export_allowed"])
        self.assertIsNone(resumed_evidence["formal_result_export_block_reason"])
        actions = [ev["action"] for ev in resumed_evidence["history"]]
        self.assertIn("task_suspended", actions)
        self.assertIn("task_resumed", actions)
        self.assertEqual(self.client.get(f"/tasks/{self.task_id}/export/results.json").status_code, 200)
        self.assertEqual(self.client.get(f"/tasks/{self.task_id}/export/evidence.json").status_code, 200)

    def test_suspend_paper_record_value_and_validation(self) -> None:
        no_result = self.client.post(f"/tasks/{self.task_id}/suspend", json={"actor": "alice"})
        self.assertEqual(no_result.status_code, 404)
        self.assertEqual(no_result.json()["error"]["code"], "result_not_available")

        record = self.client.post("/paper-records", json={
            "record_id": "paper_record_suspend_demo", "source": "backend-sample",
            "image_sha256": "c" * 64, "fields": [{
                "field_id": "reported_peak", "raw_value": str(PEAK), "unit": "counts",
                "bbox": [1, 2, 3, 4], "confidence": 0.9,
            }],
        }).json()
        self.client.post(f"/paper-records/{record['record_id']}/fields/reported_peak/confirm",
                         json={"actor": "alice"})
        self.client.post(f"/tasks/{self.task_id}/paper-record",
                         json={"record_id": record["record_id"], "actor": "alice"})
        run_verification(self.client, self.task_id)

        invalid = self.client.post(f"/tasks/{self.task_id}/suspend", json={
            "actor": "alice", "retained_field": "bogus"})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["error"]["code"], "invalid_request")

        suspended = self.client.post(f"/tasks/{self.task_id}/suspend", json={
            "actor": "alice", "reason": "保留纸面值并挂起", "keep_original": "paper_record",
        })
        self.assertEqual(suspended.status_code, 200, suspended.text)
        suspension = suspended.json()["evidence"]["suspension"]
        self.assertEqual(suspension["retained_field"], "paper_record_value")
        self.assertEqual(suspension["retained_value"], PEAK)

    def test_suspend_rejects_unavailable_retained_field(self) -> None:
        run_verification(self.client, self.task_id)  # no paper record value present
        response = self.client.post(f"/tasks/{self.task_id}/suspend", json={
            "actor": "alice", "retained_field": "paper_record_value"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
