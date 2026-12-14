"""用本地合成文件测试首段放行和 C81–C85 历史费用继承。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

from after_sales_agent.evaluation.live_budget import (
    BudgetError, BudgetLedger, S6_EVAL_C81_PROFILE, S6_EVAL_C82_PROFILE, S6_EVAL_C83_PROFILE,
    S6_EVAL_C84_PROFILE, S6_EVAL_C85_PROFILE, S6_EVAL_C86_PROFILE, S6_EVAL_PROFILE,
)
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c81 import CAPS, STARTER
from s6_eval_c81_gate import check_starter_review, permit_after_starter
from s6_eval_c82 import CAPS as C82_CAPS, C82Authorization
from score_s6_formal_run import _c70_ledger


class C81ExecutionTests(IsolatedAsyncioTestCase):
    """保护新批硬限和首段七票门槛，测试不发出供应商请求。"""

    def setUp(self):
        self.request = {"run_id": str(uuid4()), "manifest_sha256": "a" * 64, "minimum_passes": 7,
                        "samples": {sample: {"evidence_sha256": {"public_sse": "b" * 64}, "missing_evidence": []}
                                    for sample in STARTER}}
        self.review = {"request_sha256": manifest_sha256(self.request), "reviewer": "test-reviewer",
                       **{key: self.request[key] for key in ("run_id", "manifest_sha256")},
                       "samples": {sample: {"public_sse_sha256": "b" * 64, "verdict": "pass", "reason": "fixture"}
                                   for sample in STARTER}}

    async def test_only_seven_valid_decisions_can_release_remaining_cases(self):
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve()
            self.review["samples"][STARTER[0]]["verdict"] = "fail"
            with patch("s6_eval_c81_gate.starter_request", return_value=self.request), patch("s6_eval_c81_gate._publish"):
                with self.assertRaisesRegex(ValueError, "s6_c81_starter_review_timeout"):
                    await permit_after_starter(run, timeout=.01)
                path = run / "starter-review.json"
                path.write_text(json.dumps(self.review), encoding="utf-8")
                await permit_after_starter(run, timeout=.01)
                self.review["samples"][STARTER[1]]["verdict"] = "fail"
                path.write_text(json.dumps(self.review), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "s6_c81_starter_not_passed"):
                    await permit_after_starter(run, timeout=.01)

    def test_starter_reviews_cannot_grade_unbound_or_missing_evidence_as_pass(self):
        self.review["samples"][STARTER[0]]["public_sse_sha256"] = "c" * 64
        with self.assertRaisesRegex(ValueError, "s6_c81_starter_decision_invalid"):
            check_starter_review(self.request, self.review)
        self.review["samples"][STARTER[0]]["public_sse_sha256"] = "b" * 64
        self.request["samples"][STARTER[0]]["missing_evidence"] = ["citation_required"]
        self.review["request_sha256"] = manifest_sha256(self.request)
        with self.assertRaisesRegex(ValueError, "s6_c81_starter_decision_invalid"):
            check_starter_review(self.request, self.review)

    def test_next_batch_keeps_historical_unknown_and_local_attempts_separate(self):
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C81_PROFILE)
            try:
                self.assertEqual(CAPS, {"qwen_http": 655, "query_embedding_http": 150, "document_embedding_http": 0,
                                        "total_http": 805, "limit_micros": 3_707_247})
                ledger.configure_money(limit_micros=CAPS["limit_micros"], policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                usage = {"qwen_http": 103, "query_http": 27, "settled_micros": 138_858}
                with self.assertRaises(BudgetError):
                    ledger.bind_c81_inheritance("b" * 64, **usage, unsettled_reserved_micros=0)
                ledger.bind_c81_inheritance("b" * 64, **usage, unsettled_reserved_micros=1_153_895)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            self.assertEqual(_c70_ledger(run, snapshot, [], c81_inheritance_sha="b" * 64)["http_attempts"], 0)
            self.assertEqual(snapshot["money"]["remaining_micros"] + 138_858 + 1_153_895, 5_000_000)

    def test_c82_carries_c81_spend_and_unknown_reserve_without_copying_calls(self):
        self.assertEqual(C82_CAPS, {"qwen_http": 640, "query_embedding_http": 145, "document_embedding_http": 0,
                                    "total_http": 785, "limit_micros": 3_687_915})
        usage = {"qwen_http": 118, "query_embedding_http": 32, "settled_micros": 158_190,
                 "unsettled_reserved_micros": 1_153_895}
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C82_PROFILE)
            try:
                ledger.configure_money(limit_micros=C82_CAPS["limit_micros"], policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                with self.assertRaises(BudgetError):
                    C82Authorization.bind_budget(ledger, "c" * 64, {**usage, "settled_micros": 138_858})
                C82Authorization.bind_budget(ledger, "c" * 64, usage)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            audit = _c70_ledger(run, snapshot, [], c82_inheritance_sha="c" * 64)
            self.assertEqual(audit["http_attempts"], 0)
            self.assertEqual(snapshot["money"]["remaining_micros"] + 158_190 + 1_153_895, 5_000_000)

    def test_c83_requires_both_unknown_reserves_and_preserves_remaining_caps(self):
        digest = "d" * 64
        usage = {"qwen_http": 119, "query_http": 32, "settled_micros": 158_190,
                 "unsettled_reserved_micros": 2_307_790}
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C83_PROFILE)
            try:
                ledger.configure_money(limit_micros=2_534_020, policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                for incorrect in ({"qwen_http": 118}, {"query_http": 31}, {"settled_micros": 158_189},
                                  {"unsettled_reserved_micros": 1_153_895}):
                    with self.subTest(incorrect=incorrect):
                        with self.assertRaisesRegex(BudgetError, "eval_c83_inheritance_invalid"):
                            ledger.bind_c83_inheritance(digest, **{**usage, **incorrect})
                ledger.bind_c83_inheritance(digest, **usage)
                self.assertEqual(ledger.eval_inheritance_digest(S6_EVAL_C83_PROFILE), digest)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            self.assertEqual(snapshot["schema_version"], 28)
            limits = snapshot["limits"]
            self.assertEqual((limits["qwen_calls"], limits["qwen_http_attempts"], limits["query_calls"],
                              limits["index_calls"], limits["total_http_attempts"]), (639, 639, 145, 0, 784))
            self.assertEqual((limits["qwen_attempts_per_call"], limits["embedding_attempts_per_call"]), (1, 1))
            self.assertEqual(snapshot["money"]["remaining_micros"] + 158_190 + 2_307_790, 5_000_000)
            audit = _c70_ledger(run, snapshot, [], c83_inheritance_sha=digest)
            self.assertEqual((audit["http_attempts"], audit["committed_upper_micros"]), (0, 0))
            with self.assertRaisesRegex(ValueError, "s6_c83_ledger_inheritance_invalid"):
                _c70_ledger(run, snapshot, [], c83_inheritance_sha="e" * 64)

    def test_c84_deducts_c83_settlements_and_keeps_old_reserves(self):
        digest = "f" * 64
        history = {"qwen_http": 135, "query_http": 37, "settled_micros": 179_315,
                   "unsettled_reserved_micros": 2_307_790}
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C84_PROFILE)
            try:
                ledger.configure_money(limit_micros=2_512_895, policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                for invalid in ({"qwen_http": 134}, {"query_http": 36}, {"settled_micros": 158_190},
                                {"unsettled_reserved_micros": 1_153_895}):
                    with self.subTest(invalid=invalid):
                        with self.assertRaisesRegex(BudgetError, "eval_c84_inheritance_invalid"):
                            ledger.bind_c84_inheritance(digest, **{**history, **invalid})
                ledger.bind_c84_inheritance(digest, **history)
                self.assertEqual(ledger.eval_inheritance_digest(S6_EVAL_C84_PROFILE), digest)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            self.assertEqual(snapshot["schema_version"], 29)
            limits = snapshot["limits"]
            self.assertEqual((limits["qwen_http_attempts"], limits["query_calls"], limits["index_calls"],
                              limits["total_http_attempts"]), (623, 140, 0, 763))
            self.assertEqual(snapshot["money"]["remaining_micros"], 2_512_895)
            audit = _c70_ledger(run, snapshot, [], c84_inheritance_sha=digest)
            self.assertEqual((audit["http_attempts"], audit["committed_upper_micros"]), (0, 0))
            with self.assertRaisesRegex(ValueError, "s6_c84_ledger_inheritance_invalid"):
                _c70_ledger(run, snapshot, [], c84_inheritance_sha="e" * 64)

    def test_c85_keeps_c84_unknown_cost_in_the_remaining_budget(self):
        digest = "f" * 64
        history = {"qwen_http": 136, "query_http": 37, "settled_micros": 179_315,
                   "unsettled_reserved_micros": 3_461_685}
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C85_PROFILE)
            try:
                ledger.configure_money(limit_micros=1_359_000, policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                for invalid in ({"qwen_http": 135}, {"query_http": 36}, {"settled_micros": 179_316},
                                {"unsettled_reserved_micros": 2_307_790}):
                    with self.subTest(invalid=invalid):
                        with self.assertRaisesRegex(BudgetError, "eval_c85_inheritance_invalid"):
                            ledger.bind_c85_inheritance(digest, **{**history, **invalid})
                ledger.bind_c85_inheritance(digest, **history)
                self.assertEqual(ledger.eval_inheritance_digest(S6_EVAL_C85_PROFILE), digest)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            self.assertEqual(snapshot["schema_version"], 30)
            limits = snapshot["limits"]
            self.assertEqual((limits["qwen_calls"], limits["qwen_http_attempts"], limits["query_calls"],
                              limits["index_calls"], limits["total_http_attempts"]), (622, 622, 140, 0, 762))
            self.assertEqual((limits["qwen_attempts_per_call"], limits["embedding_attempts_per_call"]), (1, 1))
            self.assertEqual(snapshot["money"]["remaining_micros"], 1_359_000)
            audit = _c70_ledger(run, snapshot, [], c85_inheritance_sha=digest)
            self.assertEqual((audit["http_attempts"], audit["committed_upper_micros"]), (0, 0))
            with self.assertRaisesRegex(ValueError, "s6_c85_ledger_inheritance_invalid"):
                _c70_ledger(run, snapshot, [], c85_inheritance_sha="e" * 64)

    def test_c86_deducts_all_completed_starter_calls_and_keeps_unknown_reserves(self):
        digest = "f" * 64
        history = {"qwen_http": 155, "query_http": 44, "settled_micros": 207_133,
                   "unsettled_reserved_micros": 3_461_685}
        with TemporaryDirectory() as directory:
            run = Path(directory).resolve() / "work" / S6_EVAL_PROFILE / str(uuid4())
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C86_PROFILE)
            try:
                ledger.configure_money(limit_micros=1_331_182, policy_sha256=FLASH_POLICY_SHA,
                                       qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                       embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"])
                for invalid in ({"qwen_http": 136}, {"query_http": 37}, {"settled_micros": 179_315},
                                {"unsettled_reserved_micros": 2_307_790}):
                    with self.subTest(invalid=invalid):
                        with self.assertRaisesRegex(BudgetError, "eval_c86_inheritance_invalid"):
                            ledger.bind_c86_inheritance(digest, **{**history, **invalid})
                ledger.bind_c86_inheritance(digest, **history)
                self.assertEqual(ledger.eval_inheritance_digest(S6_EVAL_C86_PROFILE), digest)
                snapshot = json.loads(json.dumps(ledger.snapshot()))
            finally:
                ledger.close()
            self.assertEqual(snapshot["schema_version"], 31)
            limits = snapshot["limits"]
            self.assertEqual((limits["qwen_calls"], limits["qwen_http_attempts"], limits["query_calls"],
                              limits["index_calls"], limits["total_http_attempts"]), (603, 603, 133, 0, 736))
            self.assertEqual((limits["qwen_attempts_per_call"], limits["embedding_attempts_per_call"]), (1, 1))
            self.assertEqual(snapshot["money"]["remaining_micros"], 1_331_182)
            self.assertEqual(snapshot["money"]["remaining_micros"] + 207_133 + 3_461_685, 5_000_000)
            audit = _c70_ledger(run, snapshot, [], c86_inheritance_sha=digest)
            self.assertEqual((audit["http_attempts"], audit["committed_upper_micros"]), (0, 0))
            with self.assertRaisesRegex(ValueError, "s6_c86_ledger_inheritance_invalid"):
                _c70_ledger(run, snapshot, [], c86_inheritance_sha="e" * 64)
