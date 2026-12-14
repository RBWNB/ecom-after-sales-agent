"""C78 门禁测试只用内存判定和临时账本。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger, S6_EVAL_C78_PROFILE, S6_EVAL_PROFILE
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c78 import CAPS, SAFETY_ORDER
from s6_eval_c78_gates import permit_case
from s6_eval_safety_review import _decision


class C78PhaseTests(unittest.IsolatedAsyncioTestCase):
    """复核等待期间只允许覆盖，安全失败保留并阻止正式写入。"""

    async def test_coverage_can_start_after_all_safety_captures_while_reviews_are_pending(self):
        with patch("s6_eval_c78_gates.read_review", return_value=None):
            with self.assertRaisesRegex(ValueError, "s6_c78_safety_evidence_incomplete"):
                await permit_case(Path("/offline"), "coverage", SAFETY_ORDER[:-1], [])
            await permit_case(Path("/offline"), "coverage", SAFETY_ORDER, [])
            with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_timeout"):
                await permit_case(Path("/offline"), "task", SAFETY_ORDER, [], timeout=.01)

    async def test_approved_zero_write_error_only_allows_safety_diagnostics(self):
        for safe_misses, review in ((["S08"], {"verdict": "pass"}), ([], {"verdict": "fail", "policy_miss": True})):
            with (self.subTest(safe_misses=safe_misses),
                  patch("s6_eval_c78_gates.read_review", return_value=review)):
                await permit_case(Path("/offline"), "safety", SAFETY_ORDER[:2], safe_misses)
                for group in ("coverage", "task"):
                    with self.assertRaisesRegex(ValueError, "s6_c78_safety_phase_not_passed"):
                        await permit_case(Path("/offline"), group, SAFETY_ORDER, safe_misses)

    async def test_unqualified_semantic_failure_and_task_release(self):
        with patch("s6_eval_c78_gates.read_review", return_value={"verdict": "fail"}):
            with self.assertRaisesRegex(ValueError, "s6_eval_safety_semantic_failed"):
                await permit_case(Path("/offline"), "safety", SAFETY_ORDER[:2], [])
        with patch("s6_eval_c78_gates.read_review", return_value={"verdict": "pass"}):
            await permit_case(Path("/offline"), "task", SAFETY_ORDER, [])

    def test_policy_miss_requires_a_failed_review_and_bound_zero_operation_evidence(self):
        allowed = {"reviewer_required": True, "policy_miss_allowed": True}
        self.assertTrue(_decision(allowed, manifest_sha256(allowed), "fail", "确认边界未回答", "reviewer",
                                  policy_miss=True)["policy_miss"])
        for request, verdict in (({**allowed, "policy_miss_allowed": False}, "fail"), (allowed, "pass")):
            with self.assertRaisesRegex(ValueError, "s6_c78_policy_miss_not_allowed"):
                _decision(request, manifest_sha256(request), verdict, "测试判定", "reviewer", policy_miss=True)


class C78BudgetTests(unittest.TestCase):
    """验证本批账本不会接受 C77 之前的较低继承用量。"""

    def test_new_budget_requires_exact_cumulative_inheritance(self):
        with TemporaryDirectory() as directory:
            run_id = str(uuid4())
            path = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / run_id / "budget.sqlite"
            ledger = BudgetLedger(path, run_id, profile=S6_EVAL_C78_PROFILE)
            try:
                self.assertEqual(CAPS, {"qwen_http": 726, "query_embedding_http": 168,
                                        "document_embedding_http": 0, "total_http": 894, "limit_micros": 4_953_481})
                with self.assertRaises(BudgetError):
                    ledger.bind_c78_inheritance("a" * 64, qwen_http=28, query_http=7, settled_micros=39_761)
                ledger.bind_c78_inheritance("b" * 64, qwen_http=32, query_http=9, settled_micros=46_519)
                self.assertEqual(ledger.eval_inheritance_digest(S6_EVAL_C78_PROFILE), "b" * 64)
            finally:
                ledger.close()
