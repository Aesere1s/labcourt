"""B3: paper record storage, field state machine, confirmation gate and audit."""
from __future__ import annotations

import copy
import unittest

from tests.helpers import (
    bind_dataset, confirm_rule, create_task, extract_rule, new_env,
    run_verification, upload_xenon_csv, validate_schema,
)

PEAK = 1.0169659688461157


def record_payload(value: str = str(PEAK), **overrides) -> dict:
    payload = {
        "record_id": "paper_record_demo_001",
        "source": "labcourt-paper-backend-sample",
        "image_filename": "page_01.png",
        "image_sha256": "b" * 64,
        "actor": "paper-module",
        "reason": "导入后端开发样例纸面记录",
        "fields": [{
            "field_id": "reported_peak",
            "label": "reported peak",
            "raw_value": value,
            "unit": "counts",
            "confidence": 0.93,
            "bbox": [10, 20, 110, 40],
            "source": "ocr",
        }],
    }
    payload.update(overrides)
    return payload


class PaperRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = new_env()
        self.addCleanup(self.env.close)
        self.client = self.env.client

    def create_record(self, payload: dict | None = None):
        return self.client.post("/paper-records", json=payload or record_payload())

    def prepare_bound_task(self, record_id: str) -> dict:
        task = create_task(self.client)
        rule = extract_rule(self.client, task["task_id"])
        confirm_rule(self.client, task["task_id"], rule["rule_id"])
        bound = self.client.post(f"/tasks/{task['task_id']}/paper-record", json={
            "record_id": record_id, "actor": "tester", "reason": "绑定纸面记录",
        })
        self.assertEqual(bound.status_code, 200, bound.text)
        dataset = upload_xenon_csv(self.client)
        bind_dataset(self.client, task["task_id"], dataset)
        return {"task": self.client.get(f"/tasks/{task['task_id']}").json(), "rule": rule, "dataset": dataset}

    def test_binding_history_records_previous_task_id(self) -> None:
        record = self.create_record().json()
        first_task = create_task(self.client)
        first_bind = self.client.post(f"/tasks/{first_task['task_id']}/paper-record", json={
            "record_id": record["record_id"], "actor": "alice"})
        self.assertEqual(first_bind.status_code, 200, first_bind.text)

        second_task = create_task(self.client)
        second_bind = self.client.post(f"/tasks/{second_task['task_id']}/paper-record", json={
            "record_id": record["record_id"], "actor": "bob"})
        self.assertEqual(second_bind.status_code, 200, second_bind.text)

        history = self.client.get(f"/paper-records/{record['record_id']}/history").json()["history"]
        binding = [event for event in history if event["action"] == "record_bound_to_task"][-1]
        self.assertEqual(binding["before"]["task_id"], first_task["task_id"])
        self.assertEqual(binding["after"]["task_id"], second_task["task_id"])

    def test_import_is_candidate_and_cannot_enter_calculation_before_confirm(self) -> None:
        created = self.create_record()
        self.assertEqual(created.status_code, 201, created.text)
        record = created.json()
        validate_schema(record, "paper-record.schema.json")
        self.assertEqual(record["fields"][0]["status"], "candidate")
        self.assertEqual(record["fields"][0]["raw_value"], str(PEAK))
        self.assertEqual(record["fields"][0]["current_value"], str(PEAK))
        self.assertEqual(record["fields"][0]["confidence"], 0.93)
        self.assertEqual(record["fields"][0]["bbox"], [10, 20, 110, 40])
        self.assertEqual(record["image_sha256"], "b" * 64)
        self.assertEqual(record["history"][0]["action"], "paper_record_imported")

        flow = self.prepare_bound_task(record["record_id"])
        task_id = flow["task"]["task_id"]
        self.assertEqual(flow["task"]["record_id"], record["record_id"])
        bound_record = self.client.get(f"/paper-records/{record['record_id']}").json()
        self.assertEqual(bound_record["task_id"], task_id)

        blocked = run_verification(self.client, task_id, reported_value=PEAK)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "paper_field_not_confirmed")
        self.assertEqual(self.client.get(f"/tasks/{task_id}/result").status_code, 404)

        confirmed = self.client.post(
            f"/paper-records/{record['record_id']}/fields/reported_peak/confirm",
            json={"actor": "alice", "reason": "人工核对原图后确认纸面值"})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        field = confirmed.json()["fields"][0]
        self.assertEqual(field["status"], "confirmed")
        self.assertEqual(field["confirmed_by"], "alice")
        self.assertIsNotNone(field["confirmed_at"])
        event = confirmed.json()["history"][-1]
        self.assertEqual(event["action"], "field_confirmed")
        self.assertEqual(event["actor"], "alice")
        self.assertEqual(event["field_id"], "reported_peak")
        self.assertEqual(event["before"]["status"], "candidate")
        self.assertEqual(event["after"]["status"], "confirmed")
        self.assertIn("人工核对", event["reason"])

        response = run_verification(self.client, task_id, reported_value=PEAK)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["paper_record_value"], PEAK)
        snapshot = result["paper_record"]
        self.assertEqual(snapshot["record_id"], record["record_id"])
        self.assertEqual(snapshot["field_id"], "reported_peak")
        self.assertEqual(snapshot["raw_value"], str(PEAK))
        self.assertEqual(snapshot["confirmed_value"], PEAK)
        self.assertEqual(snapshot["confidence"], 0.93)
        self.assertEqual(snapshot["bbox"], [10, 20, 110, 40])
        self.assertEqual(snapshot["image_sha256"], "b" * 64)
        self.assertEqual(snapshot["field_status"], "confirmed")
        self.assertEqual(snapshot["fields"][0]["status"], "confirmed")
        self.assertEqual(snapshot["fields"][0]["raw_value"], str(PEAK))
        self.assertTrue(any(ev["action"] == "field_confirmed" for ev in snapshot["history"]))
        validate_schema(result, "result.schema.json")

        evidence_response = self.client.get(f"/tasks/{task_id}/export/evidence.json")
        self.assertEqual(evidence_response.status_code, 200, evidence_response.text)
        evidence = evidence_response.json()
        validate_schema(evidence, "evidence.schema.json")
        self.assertEqual(evidence["values"]["paper_record"], PEAK)
        self.assertEqual(evidence["paper_record"]["confirmed_value"], PEAK)
        self.assertEqual(evidence["paper_record"]["bbox"], [10, 20, 110, 40])
        self.assertEqual(evidence["paper_record"]["image_sha256"], "b" * 64)
        self.assertEqual(evidence["paper_record"]["fields"][0]["raw_value"], str(PEAK))

        # Agent tools are read-only and do not mutate the paper record.
        before = self.client.get(f"/paper-records/{record['record_id']}").json()
        for path in (f"/agent/tools/verification-task/{task_id}",
                     f"/agent/tools/verification-result/{task_id}"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        explained = self.client.post(f"/agent/tools/explain-verification-result/{task_id}",
                                     json={"question": "纸面记录值是多少？"})
        self.assertEqual(explained.status_code, 200, explained.text)
        self.assertEqual(explained.json()["paper_record"]["confirmed_value"], PEAK)
        after = self.client.get(f"/paper-records/{record['record_id']}").json()
        self.assertEqual(before, after)

    def test_modify_and_confirm_are_separate_and_invalidate_old_result(self) -> None:
        created = self.create_record(record_payload(value="0.8")).json()
        record_id = created["record_id"]
        confirm = self.client.post(f"/paper-records/{record_id}/fields/reported_peak/confirm",
                                   json={"actor": "alice"})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        flow = self.prepare_bound_task(record_id)
        task_id = flow["task"]["task_id"]
        first = run_verification(self.client, task_id, reported_value=0.8)
        self.assertEqual(first.status_code, 200, first.text)
        first_result = first.json()
        self.assertEqual(first_result["status"], "different")
        self.assertEqual(first_result["paper_record_value"], 0.8)

        modified = self.client.patch(f"/paper-records/{record_id}/fields/reported_peak", json={
            "current_value": str(PEAK), "actor": "bob", "reason": "按原图修正纸面值",
        })
        self.assertEqual(modified.status_code, 200, modified.text)
        field = modified.json()["fields"][0]
        self.assertEqual(field["raw_value"], "0.8")
        self.assertEqual(field["current_value"], str(PEAK))
        self.assertEqual(field["status"], "modified")
        self.assertIsNone(field["confirmed_by"])
        self.assertIsNone(field["confirmed_at"])
        event = modified.json()["history"][-1]
        self.assertEqual(event["action"], "field_modified")
        self.assertEqual(event["actor"], "bob")
        self.assertEqual(event["field_id"], "reported_peak")
        self.assertEqual(event["before"]["current_value"], "0.8")
        self.assertEqual(event["after"]["current_value"], str(PEAK))
        self.assertEqual(event["reason"], "按原图修正纸面值")

        task_after_modify = self.client.get(f"/tasks/{task_id}").json()
        self.assertIsNone(task_after_modify["current_result_id"])
        self.assertIsNone(task_after_modify["evidence_id"])
        self.assertEqual(task_after_modify["status"], "rule_confirmed")
        stale = self.client.get(f"/tasks/{task_id}/result")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["error"]["code"], "result_not_current")
        history = self.client.get(f"/tasks/{task_id}/results").json()["items"]
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0]["superseded"])
        self.assertIn("纸面字段", history[0]["superseded_reason"])

        blocked = run_verification(self.client, task_id, reported_value=PEAK)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "paper_field_not_confirmed")

        reconfirm = self.client.post(f"/paper-records/{record_id}/fields/reported_peak/confirm",
                                     json={"actor": "carol", "reason": "复核修正值"})
        self.assertEqual(reconfirm.status_code, 200, reconfirm.text)
        second = run_verification(self.client, task_id, reported_value=PEAK)
        self.assertEqual(second.status_code, 200, second.text)
        second_result = second.json()
        self.assertEqual(second_result["status"], "passed")
        self.assertEqual(second_result["version"], 2)
        self.assertNotEqual(second_result["result_id"], first_result["result_id"])
        self.assertEqual(second_result["paper_record_value"], PEAK)
        self.assertEqual(second_result["paper_record"]["confirmed_value"], PEAK)
        self.assertEqual(second_result["paper_record"]["raw_value"], "0.8")

        current = self.client.get(f"/tasks/{task_id}/result")
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["result_id"], second_result["result_id"])
        all_versions = self.client.get(f"/tasks/{task_id}/results").json()
        self.assertEqual(all_versions["current_result_id"], second_result["result_id"])
        self.assertEqual(len(all_versions["items"]), 2)
        self.assertTrue(all_versions["items"][0]["superseded"])
        self.assertFalse(all_versions["items"][1]["superseded"])
        self.assertEqual(all_versions["items"][1]["version"], 2)

        record_history = self.client.get(f"/paper-records/{record_id}/history").json()["history"]
        actions = [item["action"] for item in record_history]
        self.assertEqual(actions.count("field_confirmed"), 2)
        self.assertEqual(actions.count("field_modified"), 1)
        self.assertEqual(actions.count("paper_record_imported"), 1)

    def test_import_never_accepts_confirmed_status_and_field_validation(self) -> None:
        payload = record_payload()
        payload["fields"][0]["status"] = "confirmed"
        created = self.create_record(payload)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["fields"][0]["status"], "candidate")
        self.assertIsNone(created.json()["fields"][0]["confirmed_by"])

        bad_bbox = record_payload()
        bad_bbox["fields"][0]["bbox"] = [1, 2, 3]
        self.assertEqual(self.create_record(bad_bbox).status_code, 400)
        bad_conf = record_payload()
        bad_conf["fields"][0]["confidence"] = 1.2
        self.assertEqual(self.create_record(bad_conf).status_code, 400)
        bad_sha = record_payload(image_sha256="zz")
        self.assertEqual(self.create_record(bad_sha).status_code, 400)
        duplicate = record_payload()
        duplicate["fields"].append(copy.deepcopy(duplicate["fields"][0]))
        self.assertEqual(self.create_record(duplicate).status_code, 400)
        empty = record_payload(fields=[])
        self.assertEqual(self.create_record(empty).status_code, 400)
        duplicate_id = self.create_record(record_payload(record_id=created.json()["record_id"]))
        self.assertEqual(duplicate_id.status_code, 409)

    def test_suspend_field_and_invalid_numeric_values(self) -> None:
        payload = record_payload(value="not-a-number")
        payload["fields"][0]["value_type"] = "number"
        record = self.create_record(payload).json()
        record_id = record["record_id"]
        field_id = record["fields"][0]["field_id"]
        invalid_confirm = self.client.post(f"/paper-records/{record_id}/fields/{field_id}/confirm",
                                           json={"actor": "alice"})
        self.assertEqual(invalid_confirm.status_code, 400)
        self.assertEqual(invalid_confirm.json()["error"]["code"], "paper_field_invalid")
        invalid_modify = self.client.patch(f"/paper-records/{record_id}/fields/{field_id}", json={
            "current_value": "still-bad", "actor": "alice", "reason": "尝试修正"})
        self.assertEqual(invalid_modify.status_code, 400)
        self.assertEqual(invalid_modify.json()["error"]["code"], "paper_field_invalid")

        fixed = self.client.patch(f"/paper-records/{record_id}/fields/{field_id}", json={
            "current_value": "2.5", "actor": "alice", "reason": "人工修正为数值"})
        self.assertEqual(fixed.status_code, 200, fixed.text)
        confirmed = self.client.post(f"/paper-records/{record_id}/fields/{field_id}/confirm",
                                     json={"actor": "alice"})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        suspended = self.client.post(f"/paper-records/{record_id}/fields/{field_id}/suspend",
                                     json={"actor": "alice", "reason": "原图不清晰，先挂起"})
        self.assertEqual(suspended.status_code, 200, suspended.text)
        field = suspended.json()["fields"][0]
        self.assertEqual(field["status"], "suspended")
        self.assertIsNone(field["confirmed_by"])
        self.assertEqual(suspended.json()["history"][-1]["action"], "field_suspended")

        flow = self.prepare_bound_task(record_id)
        blocked = run_verification(self.client, flow["task"]["task_id"], reported_value=PEAK)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "paper_field_not_confirmed")
        statuses = {item["field_id"]: item["status"] for item in blocked.json()["error"]["details"]["fields"]}
        self.assertEqual(statuses["reported_peak"], "suspended")

    def test_multiple_confirmed_fields_require_explicit_selector(self) -> None:
        payload = record_payload(value=str(PEAK))
        payload["fields"].append({
            "field_id": "secondary_peak", "label": "secondary", "raw_value": "0.5",
            "unit": "counts", "confidence": 0.8, "bbox": [1, 2, 3, 4],
        })
        record = self.create_record(payload).json()
        record_id = record["record_id"]
        for field_id in ("reported_peak", "secondary_peak"):
            response = self.client.post(f"/paper-records/{record_id}/fields/{field_id}/confirm",
                                        json={"actor": "alice"})
            self.assertEqual(response.status_code, 200, response.text)
        flow = self.prepare_bound_task(record_id)
        task_id = flow["task"]["task_id"]
        ambiguous = run_verification(self.client, task_id, reported_value=PEAK)
        self.assertEqual(ambiguous.status_code, 409)
        self.assertEqual(ambiguous.json()["error"]["code"], "paper_field_ambiguous")
        self.assertEqual(ambiguous.json()["error"]["details"]["confirmed_field_ids"],
                         ["reported_peak", "secondary_peak"])

        explicit = run_verification(self.client, task_id, reported_value=PEAK,
                                    paper_record_field_id="reported_peak", paper_record_value=999)
        self.assertEqual(explicit.status_code, 200, explicit.text)
        self.assertEqual(explicit.json()["paper_record_value"], PEAK)
        self.assertEqual(explicit.json()["paper_record"]["field_id"], "reported_peak")

        other = run_verification(self.client, task_id, reported_value=PEAK,
                                 paper_record_field_id="secondary_peak")
        self.assertEqual(other.status_code, 200, other.text)
        self.assertEqual(other.json()["version"], 2)
        self.assertEqual(other.json()["paper_record_value"], 0.5)
        self.assertEqual(other.json()["paper_record"]["field_id"], "secondary_peak")

    def test_missing_resources_and_missing_record_on_run(self) -> None:
        missing = self.client.get("/paper-records/paper_record_missing")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "paper_record_not_found")
        record = self.create_record().json()
        bad_field = self.client.patch(
            f"/paper-records/{record['record_id']}/fields/nope",
            json={"current_value": "1", "actor": "a", "reason": "r"})
        self.assertEqual(bad_field.status_code, 404)
        self.assertEqual(bad_field.json()["error"]["code"], "paper_field_not_found")
        missing_bind = self.client.post("/tasks/task_missing/paper-record",
                                        json={"record_id": record["record_id"]})
        self.assertEqual(missing_bind.status_code, 404)
        self.assertEqual(missing_bind.json()["error"]["code"], "resource_not_found")
        bind_missing_record = self.client.post("/tasks/task_missing/paper-record",
                                               json={"record_id": "paper_record_missing"})
        self.assertEqual(bind_missing_record.status_code, 404)

        confirm = self.client.post(f"/paper-records/{record['record_id']}/fields/reported_peak/confirm",
                                   json={"actor": "alice"})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        flow = self.prepare_bound_task(record["record_id"])
        task_id = flow["task"]["task_id"]
        self.env.repo.store.delete("paper_records", record["record_id"])
        missing_on_run = run_verification(self.client, task_id, reported_value=PEAK)
        self.assertEqual(missing_on_run.status_code, 404)
        self.assertEqual(missing_on_run.json()["error"]["code"], "paper_record_not_found")

        missing_actor = self.client.patch(
            f"/paper-records/{record['record_id']}/fields/reported_peak",
            json={"current_value": "1", "reason": "r"})
        self.assertEqual(missing_actor.status_code, 404)


if __name__ == "__main__":
    unittest.main()
