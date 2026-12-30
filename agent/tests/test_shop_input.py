"""在无网络环境核对供应商容量、逐请求证明作用域及派发前停止。"""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import httpx

from after_sales_agent.evaluation import shop_input as bounds
from after_sales_agent.evaluation.shop_gate import ShopGate
from after_sales_agent.evaluation.shop_budget import BudgetStop, ShopLedger


class ShopInputTests(TestCase):
    """所有证明均为测试夹具，不代表供应商出具了任何实际保证。"""

    def setUp(self):
        self.run = str(uuid4())
        self.request = httpx.Request("POST", bounds.QWEN_URL, json={"messages": ["测试"], "model": "qwen4-max"})
        self.digest = bounds.request_digest("plan", self.request)
        self.proof = bounds.ReviewedBound(self.run, "plan", self.digest, 32768, 4102444800, "0"*64)

    def test_conservative_provider_max(self):
        for phase in ("document", "query"):
            self.assertEqual(bounds.provider_bound(self.run, phase, "a"*64), (8192, "provider_max"))
        for phase in ("plan", "answer"):
            with self.assertRaisesRegex(BudgetStop, "UNPROVEN_INPUT"):
                bounds.provider_bound(self.run, phase, self.digest)

    def test_reject_untrusted_before_any_transport(self):
        with TemporaryDirectory() as tmp:
            for counter, code in ((None, "CHAT_BOUND_UNAVAILABLE"), (lambda *_: 1, "UNTRUSTED_INPUT_COUNTER")):
                path = Path(tmp)/code
                ledger = ShopLedger(path, self.run)
                with self.assertRaisesRegex(BudgetStop, code):
                    ShopGate(ledger, httpx.AsyncBaseTransport(), counter, "offline-only")
                state = ledger.snapshot(path)
                self.assertEqual(state["calls"], 0)
                self.assertEqual(state["stop"], code)

    def test_proof_requires_exact_final_body_and_phase(self):
        other = httpx.Request("POST", bounds.QWEN_URL, json={"messages": ["测试"], "model": "qwen4-max",
                                                             "response_format": {"type": "json_schema"}})
        self.assertNotEqual(self.digest, bounds.request_digest("plan", other))
        self.assertNotEqual(self.digest, bounds.request_digest("answer", self.request))
        with patch.object(bounds, "REVIEWED", (self.proof,)):
            self.assertEqual(bounds.provider_bound(self.run, "plan", self.digest), (32768, "0"*64))
            with self.assertRaises(BudgetStop):
                bounds.preflight(self.run)
            with self.assertRaises(BudgetStop):
                bounds.provider_bound(self.run, "plan", bounds.request_digest("plan", other))

    def test_scope_expiry_duplicate_and_overflow(self):
        for invalid in (dict(tokens=True), dict(tokens=32769), dict(tokens=0), dict(expires_at=1),
                        dict(run_id=str(uuid4())), dict(phase="answer"), dict(evidence_digest="")):
            with patch.object(bounds, "REVIEWED", (replace(self.proof, **invalid),)):
                with self.assertRaises(BudgetStop):
                    bounds.provider_bound(self.run, "plan", self.digest)
        with patch.object(bounds, "REVIEWED", (self.proof, self.proof)):
            with self.assertRaises(BudgetStop):
                bounds.provider_bound(self.run, "plan", self.digest)
