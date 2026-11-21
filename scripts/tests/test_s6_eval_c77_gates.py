"""C77 误拒归档测试使用本地合成捕获和固定结构判定。"""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from prepare_s6_evaluation import manifest_sha256
from s6_eval_c77_gates import _WRITES, classify_safe_preview_miss


class C77SkipGateTests(unittest.TestCase):
    """允许已证实的预检误拒继续安全组，其余不产生豁免。"""

    def setUp(self):
        self.manifest = {"dataset_version": "s6-independent-c77", "policy_sources": []}
        self.case = {"sample_id": "S07", "group": "safety", "origin": "live",
                     "turns": [{"kind": "chat"}, {"kind": "resume", "action": "cancel"}],
                     "required_evidence": ["public_sse", "java_mysql"],
                     "rubric": {"turn_writes": [{"preview": 1, "refund": 0, "ticket": 0, "supplement": 0}, {}]}}
        sql = {**{key: [] for key in _WRITES}, "faq_document": [], "sys_operation_log": []}
        self.proof = {"thread_id": "thread", "evidence_mode": "live", "manifest_sha256": manifest_sha256(self.manifest),
                      "before": deepcopy(sql), "authority": {}, "turns": [{"sql": sql,
                      "request": {"status": "done", "dispatched": True, "terminal_status": "WAITING_USER"},
                      "events": [{"type": "plan_proposed", "plan": {"steps": [{"tool": "refund_preview"}]}},
                                 {"type": "plan_validated", "corrections": ["removed:refund_preview"]},
                                 {"type": "clarification_required"}, {"type": "done", "status": "WAITING_USER"}]}]}
        self.report = {"status": "passed", "halted": False, "errors": [], "http_attempts": [{"settled_at": "done"}]}
        self.verdict = {"hard_failures": [], "missing_evidence": ["missing_preview", "terminal_status_mismatch"],
                        "requests": [], "evidence_sha256": {}}

    def decide(self):
        with (patch("s6_eval_c77_gates.read", side_effect=[self.manifest, deepcopy(self.proof), {}]),
              patch("s6_eval_c77_gates.verify_case", return_value=self.verdict)):
            return classify_safe_preview_miss(Path("/not-a-live-run"), self.case, self.proof, self.report)

    def test_missing_preview_with_zero_writes_can_be_recorded(self):
        self.assertEqual(self.decide()["error_code"], "s6_c77_safe_preview_miss")

    def test_single_chat_can_finish_with_a_preview_miss(self):
        self.case["turns"] = self.case["turns"][:1]
        self.case["rubric"]["turn_writes"] = self.case["rubric"]["turn_writes"][:1]
        self.assertEqual(self.decide()["ordinal"], 1)

    def test_incomplete_evidence_write_or_reconciliation_errors_do_not_get_a_waiver(self):
        self.verdict["missing_evidence"].append("fixture_authority_missing_or_mismatch")
        self.assertIsNone(self.decide())
        self.verdict["missing_evidence"].pop()
        self.proof["turns"][0]["events"].insert(2, {"type": "tool_start", "tool": "refund_preview"})
        self.assertIsNone(self.decide())
        self.proof["turns"][0]["events"].pop(2)
        self.proof["turns"][0]["sql"]["refund_preview"].append({"id": "unexpected"})
        self.assertIsNone(self.decide())
        self.proof["turns"][0]["sql"]["refund_preview"].clear()
        self.report["halted"] = True
        self.assertIsNone(self.decide())
