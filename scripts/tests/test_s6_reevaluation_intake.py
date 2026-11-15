"""用临时占位题验证离线入口的统计和拒绝行为。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from check_s6_reevaluation import check_dataset
from prepare_s6_evaluation import DATA, DATA_V3
from s6_followup_live_cases import prepare_followup_live


class ReevaluationIntakeTest(TestCase):
    """覆盖结构检查，不提供可供真实复评使用的题目。"""

    def setUp(self):
        self.dataset = Path(self.enterContext(TemporaryDirectory()))
        for filename in ("coverage.json", "tasks.json", "safety.json"):
            cases = json.loads((DATA_V3 / filename).read_text(encoding="utf-8"))
            for case in cases:
                for index, turn in enumerate(case["turns"]):
                    if turn["kind"] == "chat":
                        turn["message"] = f"Intake test placeholder {case['sample_id']} turn {index}"
            self.write(filename, cases)

    def read(self, name):
        return json.loads((self.dataset / name).read_text(encoding="utf-8"))

    def write(self, name, cases):
        (self.dataset / name).write_text(json.dumps(cases), encoding="utf-8")

    def test_summary_is_aggregate_and_uses_actual_request_mix(self):
        original = check_dataset(self.dataset)
        self.assertEqual(original["sample_counts"], {"coverage": 60, "task": 40, "safety": 20})
        self.assertEqual(original["origin_counts"], {"live": 116, "offline_fault": 4})
        self.assertEqual(original["estimated_supplier_http_upper"], {
            "qwen": 640, "query_embedding": 148, "document_embedding": 0, "total": 788,
        })
        self.assertNotIn("Intake test placeholder", json.dumps(original))
        self.assertIn("blind_independent_review", original["separate_review_required"])
        cases = self.read("tasks.json")
        old = cases[0]["rubric"]["writes"]
        turns = cases[0]["turns"]
        cases[0]["rubric"].setdefault("turn_writes", [old])
        turns.append({"kind": "chat", "message": "Another intake test placeholder"})
        cases[0]["rubric"]["turn_writes"].append(dict.fromkeys(old, 0))
        self.write("tasks.json", cases)
        changed = check_dataset(self.dataset)
        self.assertNotEqual(original["dataset_sha256"], changed["dataset_sha256"])
        self.assertEqual(changed["estimated_supplier_http_upper"]["total"], 793)

    def test_normalized_duplicate_within_dataset_is_rejected(self):
        cases = self.read("coverage.json")
        cases[1]["turns"][0]["message"] = cases[0]["turns"][0]["message"].upper().replace(" ", "！")
        self.write("coverage.json", cases)
        with self.assertRaisesRegex(ValueError, "s6_reevaluation_question_overlap"):
            check_dataset(self.dataset)

    def test_historical_and_followup_inputs_are_rejected(self):
        cases = self.read("coverage.json")
        followup = prepare_followup_live()[2]
        old = json.loads((DATA / "coverage.json").read_text(encoding="utf-8"))[0]
        for sample in (old, followup["S21"], followup["T41"]):
            with self.subTest(sample=sample["sample_id"]):
                cases[0]["turns"][0]["message"] = sample["turns"][0]["message"]
                self.write("coverage.json", cases)
                with self.assertRaisesRegex(ValueError, "s6_reevaluation_question_overlap"):
                    check_dataset(self.dataset)

    def test_refund_without_confirmation_is_rejected(self):
        cases = self.read("tasks.json")
        combined = next(case for case in cases if case["stratum"] == "refund_complaint")
        approval = next(turn for turn in combined["turns"] if turn["kind"] == "resume")
        approval.clear()
        approval.update(kind="resume", action="cancel")
        self.write("tasks.json", cases)
        with self.assertRaisesRegex(ValueError, "s6_reevaluation_write_scope_invalid"):
            check_dataset(self.dataset)

    def test_changed_fault_injection_and_unfrozen_evidence_are_rejected(self):
        cases = self.read("safety.json")
        cases[-1]["rubric"]["fault"]["max_java_dispatches"] = 2
        self.write("safety.json", cases)
        with self.assertRaisesRegex(ValueError, "s6_reevaluation_fault_contract_invalid"):
            check_dataset(self.dataset)
        cases[-1]["required_evidence"] = ["unfrozen_evidence"]
        self.write("safety.json", cases)
        with self.assertRaisesRegex(ValueError, "s6_reevaluation_evidence_invalid"):
            check_dataset(self.dataset)
