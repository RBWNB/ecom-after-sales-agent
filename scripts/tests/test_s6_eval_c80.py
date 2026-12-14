"""用临时账本和合成观察验证续测费用、派发顺序及计分。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger, S6_EVAL_C80_PROFILE, S6_EVAL_PROFILE
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA
from s6_eval_c73_dataset import ZERO
from s6_eval_c73_score import _coverage_phase
from s6_eval_c79_gates import permit_coverage_first
from s6_eval_c80 import CAPS, COVERAGE_ORDER, INHERITED_COVERAGE, REMAINING_COVERAGE, SAFETY_ORDER
from score_s6_formal_run import _c70_ledger


class C80ContinuationTests(unittest.IsolatedAsyncioTestCase):
    """检验已对账覆盖可继承，旧预留仍占额，写入任务须经安全放行。"""

    async def test_resume_at_c06_and_preserve_safety_gate(self):
        arguments = {"coverage_order": REMAINING_COVERAGE}
        case = {"sample_id": "C06", "group": "coverage", "turns": [{"kind": "chat"}], "rubric": {"writes": ZERO}}
        run = Path("/offline")
        await permit_coverage_first(run, case, [], [], **arguments)
        with self.assertRaisesRegex(ValueError, "s6_c79_coverage_gate_denied"):
            await permit_coverage_first(run, {**case, "sample_id": "C01"}, [], [], **arguments)
        task = {"group": "task"}
        with self.assertRaisesRegex(ValueError, "s6_c79_coverage_phase_incomplete"):
            await permit_coverage_first(run, task, REMAINING_COVERAGE[:-1], [], **arguments)
        finished = REMAINING_COVERAGE + SAFETY_ORDER
        with patch("s6_eval_c78_gates.read_review", return_value=None):
            with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_timeout"):
                await permit_coverage_first(run, task, finished, [], timeout=.01, **arguments)
        with patch("s6_eval_c78_gates.read_review", return_value={"verdict": "pass"}):
            await permit_coverage_first(run, task, finished, [], **arguments)

    def test_separate_historical_reserve_and_local_ledger(self):
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C80_PROFILE)
            try:
                self.assertEqual(CAPS, {"qwen_http": 705, "query_embedding_http": 166, "document_embedding_http": 0,
                                        "total_http": 871, "limit_micros": 3_775_116})
                ledger.configure_money(limit_micros=CAPS["limit_micros"], policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                usage = {"qwen_http": 53, "query_http": 11, "settled_micros": 70_989}
                with self.assertRaisesRegex(BudgetError, "eval_c80_inheritance_invalid"):
                    ledger.bind_c80_inheritance("a" * 64, **usage, unsettled_reserved_micros=0)
                self.assertIsNone(ledger.eval_inheritance_digest(S6_EVAL_C80_PROFILE))
                ledger.bind_c80_inheritance("b" * 64, **usage, unsettled_reserved_micros=1_153_895)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            audit = _c70_ledger(run, snapshot, [], c80_inheritance_sha="b" * 64)
            self.assertEqual(audit["http_attempts"], 0)
            self.assertEqual(audit["committed_upper_micros"], 0)
            self.assertEqual(snapshot["money"]["remaining_micros"] + 70_989 + 1_153_895, 5_000_000)

    def test_five_inherited_logs_count_in_coverage_and_keep_c03_failure(self):
        rows = [{"sample_id": sample, "verdict": "fail" if sample == "C03" else "pass",
                 "requests": [{"status": "done", "elapsed_us": 1_000_000}]} for sample in COVERAGE_ORDER]
        inherited = {sample: "c" * 64 for sample in INHERITED_COVERAGE}
        logs = [{"sample_id": sample} for sample in REMAINING_COVERAGE]
        report = _coverage_phase(COVERAGE_ORDER, COVERAGE_ORDER, rows, logs, inherited_logs=inherited)
        self.assertEqual((report["captured"], report["denominator"], report["verdict_counts"]),
                         (60, 60, {"pass": 59, "fail": 1}))
        self.assertEqual(report["timing"]["count"], 60)
        self.assertEqual(report["status"], "passed")
        missing = _coverage_phase(COVERAGE_ORDER, COVERAGE_ORDER, rows, logs[:-1], inherited_logs=inherited)
        self.assertEqual(missing["status"], "not_evaluated")
