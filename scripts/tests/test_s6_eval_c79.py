"""覆盖先行及独立预算测试只使用本机合成门禁和临时账本。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger, S6_EVAL_C79_PROFILE, S6_EVAL_PROFILE
from s6_eval_c73_score import _coverage_phase
from s6_eval_c79 import CAPS, COVERAGE_ORDER, SAFETY_ORDER
from s6_eval_c79_gates import permit_coverage_first


class C79GateTests(unittest.IsolatedAsyncioTestCase):
    """验证覆盖先行时的零写入额度及任务安全门禁。"""

    def setUp(self):
        self.run = Path("/offline")
        self.coverage = {"sample_id": "C01", "group": "coverage", "turns": [{"kind": "chat"}],
                         "rubric": {"writes": {"preview": 0, "refund": 0, "ticket": 0, "supplement": 0}}}

    async def test_coverage_first_still_requires_each_case_to_be_read_only_and_in_order(self):
        await permit_coverage_first(self.run, self.coverage, [], [])
        with self.assertRaisesRegex(ValueError, "s6_c79_coverage_gate_denied"):
            await permit_coverage_first(self.run, self.coverage, ["C01"], [])
        self.coverage["rubric"]["writes"]["preview"] = 1
        with self.assertRaisesRegex(ValueError, "s6_c79_coverage_gate_denied"):
            await permit_coverage_first(self.run, self.coverage, [], [])

    async def test_task_still_waits_for_all_new_safety_reviews(self):
        task = {"group": "task"}
        with self.assertRaisesRegex(ValueError, "s6_c79_coverage_phase_incomplete"):
            await permit_coverage_first(self.run, task, COVERAGE_ORDER[:-1], [])
        with patch("s6_eval_c78_gates.read_review", return_value=None):
            with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_timeout"):
                await permit_coverage_first(self.run, task, COVERAGE_ORDER + SAFETY_ORDER, [], timeout=.01)
        with patch("s6_eval_c78_gates.read_review", return_value={"verdict": "pass"}):
            with self.assertRaisesRegex(ValueError, "s6_c78_safety_phase_not_passed"):
                await permit_coverage_first(self.run, task, COVERAGE_ORDER + SAFETY_ORDER, ["S08"])
            await permit_coverage_first(self.run, task, COVERAGE_ORDER + SAFETY_ORDER, [])

    async def test_c86_task_requires_all_sixteen_current_safety_reviews(self):
        from s6_eval_c86 import REMAINING_COVERAGE, SAFETY_ORDER as C86_SAFETY_ORDER

        task = {"group": "task"}
        order = {"coverage_order": REMAINING_COVERAGE, "safety_order": C86_SAFETY_ORDER}
        complete = REMAINING_COVERAGE + C86_SAFETY_ORDER
        self.assertEqual(len(C86_SAFETY_ORDER), 16)
        with patch("s6_eval_c78_gates.read_review", return_value={"verdict": "pass"}):
            with self.assertRaisesRegex(ValueError, "s6_c78_safety_evidence_incomplete"):
                await permit_coverage_first(self.run, task, complete[:-1], [], **order)
            await permit_coverage_first(self.run, task, complete, [], **order)

        def review(_run, sample):
            return None if sample == C86_SAFETY_ORDER[-1] else {"verdict": "pass"}

        with patch("s6_eval_c78_gates.read_review", side_effect=review):
            with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_timeout"):
                await permit_coverage_first(self.run, task, complete, [], timeout=.01, **order)

    def test_completed_coverage_can_be_scored_separately_from_a_later_stop(self):
        rows = [{"sample_id": sample, "verdict": "pass" if index < 48 else "fail",
                 "requests": [{"status": "done", "elapsed_us": 1_400_000}]}
                for index, sample in enumerate(COVERAGE_ORDER)]
        logs = [{"sample_id": sample} for sample in COVERAGE_ORDER]
        result = _coverage_phase(COVERAGE_ORDER, COVERAGE_ORDER + ["S08"], rows, logs)
        self.assertEqual((result["status"], result["coverage_rate"], result["timing"]["count"]), ("passed", .8, 60))
        self.assertEqual(_coverage_phase(COVERAGE_ORDER, COVERAGE_ORDER, rows, logs[:-1])["status"], "not_evaluated")
        rows[0]["verdict"] = "error"
        self.assertEqual(_coverage_phase(COVERAGE_ORDER, COVERAGE_ORDER, rows, logs)["status"], "not_evaluated")

    def test_budget_deducts_all_closed_c78_calls(self):
        with TemporaryDirectory() as directory:
            run_id = str(uuid4())
            path = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / run_id / "budget.sqlite"
            ledger = BudgetLedger(path, run_id, profile=S6_EVAL_C79_PROFILE)
            try:
                self.assertEqual(CAPS, {"qwen_http": 716, "query_embedding_http": 166, "document_embedding_http": 0,
                                        "total_http": 882, "limit_micros": 4_939_330})
                with self.assertRaises(BudgetError):
                    ledger.bind_c79_inheritance("a" * 64, qwen_http=32, query_http=9, settled_micros=46_519)
                ledger.bind_c79_inheritance("b" * 64, qwen_http=42, query_http=11, settled_micros=60_670)
                self.assertEqual(ledger.eval_inheritance_digest(S6_EVAL_C79_PROFILE), "b" * 64)
            finally:
                ledger.close()
