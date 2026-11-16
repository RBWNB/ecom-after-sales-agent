"""用合成封存账本验证正式复评评分的证据约束。"""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from after_sales_agent.live_budget import (
    BudgetLedger, S6_EVAL_SCENE, S6_EVAL_V4_LIMIT_MICROS, S6_EVAL_V4_PROFILE,
)
from after_sales_agent.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA
from score_s6_formal_run import _c70_latency_path, _c70_ledger, _check_c70_capture_log


class ReevaluationScoringTest(TestCase):
    """验证真实计数来源、缺失对账及分路径记录，均不启动服务。"""

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.run = root / "work" / "s6-eval" / str(uuid4())
        self.path = self.run / "budget.sqlite"

    def ledger(self, *, stopped=False):
        with closing(BudgetLedger(self.path, self.run.name, profile=S6_EVAL_V4_PROFILE)) as ledger:
            ledger.configure_money(limit_micros=S6_EVAL_V4_LIMIT_MICROS,
                                   qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                                   embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"],
                                   policy_sha256=FLASH_POLICY_SHA)
            segment = ledger.new_segment()
            ledger.begin_scene(S6_EVAL_SCENE, segment)
            inv = ledger.reserve_adapter("AGENT_CHAT", segment=segment, turn_id=str(uuid4()), node="route_plan")
            ledger.enter_adapter(inv["invocation_id"])
            attempt = ledger.reserve_http(inv["invocation_id"])
            if stopped:
                ledger.finish_adapter(inv["invocation_id"], error_code="metering_unknown")
                ledger.halt("supplier_http_cost_unknown")
            else:
                ledger.settle_http(attempt["attempt_id"], 10, input_tokens=7, output_tokens=1)
                ledger.finish_adapter(inv["invocation_id"])
                ledger.seal_segment(segment)
                ledger.complete_scene(S6_EVAL_SCENE)
            return ({"segment": segment, "http_attempts": ledger.http_records(segment)},
                    json.loads(json.dumps(ledger.snapshot())))

    def test_closed_ledger_matches_exact_dispatch_report_and_cost(self):
        log, budget = self.ledger()
        original = self.path.read_bytes()
        proof = _c70_ledger(self.run, budget, [log])
        self.assertEqual(proof["reconciled_http_attempts"], 1)
        self.assertEqual(proof["unreconciled_http_attempts"], 0)
        self.assertEqual(proof["committed_upper_micros"], 10)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(budget["limits"]["total_http_attempts"], 935)
        false_cap = {**budget, "limits": {**budget["limits"], "total_http_attempts": 936}}
        with self.assertRaisesRegex(ValueError, "s6_formal_c70_ledger_binding_invalid"):
            _c70_ledger(self.run, false_cap, [log])
        with self.assertRaisesRegex(ValueError, "s6_formal_c70_dispatch_reconciliation_incomplete"):
            _c70_ledger(self.run, budget, [])
        altered = {**log, "http_attempts": [{**log["http_attempts"][0], "cost_micros": 0}]}
        with self.assertRaisesRegex(ValueError, "s6_formal_c70_dispatch_reconciliation_invalid"):
            _c70_ledger(self.run, budget, [altered])

    def test_unknown_attempt_remains_reserved_when_stopped(self):
        _, budget = self.ledger(stopped=True)
        proof = _c70_ledger(self.run, budget, [])
        self.assertEqual(proof["unreconciled_http_attempts"], 1)
        self.assertEqual(proof["committed_upper_micros"], FLASH_COST_POLICY["qwen_attempt_micros"])

    def test_zero_call_turn_is_reconciled_with_browser_and_sql(self):
        request = {"kind": "chat", "turn_id": str(uuid4())}
        thread = str(uuid4())
        proof = {"thread_id": thread, "turns": [{"request": request, "sql": {"ai_llm_call_log": []}}]}
        report = {
            "requests": [{**request, "ordinal": 0}], "http_attempts": [],
            "collector": {
                "records": [], "status": "passed",
                "snapshot": {"reconciled": True, **dict.fromkeys(
                    ("expected", "delivered", "accepted", "pending", "undelivered", "dropped", "duplicates", "failed"), 0)},
                "turns": [{"turn_id": request["turn_id"], "reconciled": True, **dict.fromkeys(
                    ("expected", "delivered", "database_count", "dropped", "undelivered"), 0)}],
            },
        }
        _check_c70_capture_log(report, proof)
        proof["turns"][0]["sql"]["ai_llm_call_log"].append({"call_id": str(uuid4())})
        with self.assertRaisesRegex(ValueError, "s6_formal_c70_capture_log_invalid"):
            _check_c70_capture_log(report, proof)

    def test_observed_paths_keep_both_mixed_and_approval_segments(self):
        for key, action, tools, faq in (
            ("read_only", None, ["query_order"], False),
            ("policy", None, [], True),
            ("mixed_read_policy", None, ["query_order"], True),
            ("business_operation", None, ["query_order", "refund_preview"], True),
            ("confirmation", "confirm", [], False),
            ("cancellation", "cancel", [], False),
            ("clarification_or_other", None, [], False),
        ):
            with self.subTest(path=key):
                turn = {"request": {"kind": "resume" if action else "chat", "input": {"action": action}},
                        "events": [{"type": "route_plan", "required_business_tools": tools, "faq_query_required": faq}]}
                self.assertEqual(_c70_latency_path(turn), key)
