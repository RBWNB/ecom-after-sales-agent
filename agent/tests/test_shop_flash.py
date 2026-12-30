"""商店 Flash 离线验收的计费、模型隔离和无网络约束。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

import httpx

from after_sales_agent.evaluation.shop_budget import (
    CHAT, FLASH, PROVIDER, VECTOR, BudgetStop, ShopLedger, charge,
)
from after_sales_agent.evaluation.shop_gate import ShopGate, QWEN_URL, validate_request, parse_receipt
from after_sales_agent.evaluation.shop_input import provider_bound


class FlashBudgetTests(TestCase):
    """仅使用独立临时账本和内存报文，不访问供应商。"""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.ledger = ShopLedger(self.root / "flash.sqlite", str(uuid4()), chat_model=FLASH)

    def index(self):
        for _ in range(2):
            call, turn = str(uuid4()), str(uuid4())
            self.ledger.reserve(call, turn, "document", 8192)
            self.ledger.receipt(call, str(uuid4()), 64, None)
            self.ledger.settle(call, [dict(call_id=call, turn_id=turn, node_name="shop_document",
                provider=PROVIDER, model_name=VECTOR, call_type="INDEX_EMBEDDING",
                input_tokens=64, output_tokens=None, status="SUCCESS")])

    def test_price_and_maximum(self):
        for phase in ("plan", "answer"):
            self.assertEqual(provider_bound(self.ledger.run_id, phase, "digest", FLASH),
                             (991808, "provider_max"))
            self.assertEqual(charge(phase, 991808, 1536, FLASH), 7975936)
            self.assertEqual(charge(phase, 1, 1, FLASH), 35)
            self.assertEqual(charge(phase, 1, 1, CHAT), 400)
            for n, m in ((991809, 0), (1, 1537), (True, 1), (0, 0)):
                with self.assertRaises(BudgetStop):
                    charge(phase, n, m, FLASH)

    def test_reserve_full_then_settle_small(self):
        self.index()
        call, turn = str(uuid4()), str(uuid4())
        self.ledger.reserve(call, turn, "plan", 991808)
        self.ledger.receipt(call, str(uuid4()), 2000, 140)
        before = ShopLedger.snapshot(self.ledger.path)
        self.assertEqual(before["held_units"], 7975936)
        self.assertEqual(before["settled_units"], 640)
        self.ledger.settle(call, [dict(call_id=call, turn_id=turn, node_name="shop_plan",
            provider=PROVIDER, model_name=FLASH, call_type="AGENT_CHAT",
            input_tokens=2000, output_tokens=140, status="SUCCESS")])
        after = ShopLedger.snapshot(self.ledger.path)
        self.assertEqual(after["remaining_units"], 50_000_000 - 640 - 19780)
        self.assertEqual(after["held_units"], 0)

    def test_cannot_lower_reservation(self):
        self.index()
        with self.assertRaisesRegex(BudgetStop, "FULL_CAPACITY_REQUIRED"):
            self.ledger.reserve(str(uuid4()), str(uuid4()), "plan", 32768)

    def test_no_live_transport_or_custom_bound(self):
        for transport, bound in ((httpx.AsyncBaseTransport(), None),
                                 (httpx.MockTransport(lambda _: self.fail()), lambda *_: 1)):
            ledger = ShopLedger(self.root / str(uuid4()), str(uuid4()), chat_model=FLASH)
            with self.assertRaisesRegex(BudgetStop, "FLASH_OFFLINE_ONLY"):
                ShopGate(ledger, transport, bound, "offline-only")
            self.assertEqual(ShopLedger.snapshot(ledger.path)["calls"], 0)

    def test_wire_and_receipt_model_must_match(self):
        payload = dict(model=FLASH, messages=[dict(role="user", content="测试")],
                       enable_thinking=False, max_completion_tokens=1536)
        request = httpx.Request("POST", QWEN_URL, json=payload)
        validate_request(request, "answer", FLASH)
        with self.assertRaises(BudgetStop):
            validate_request(request, "answer", CHAT)
        body = dict(model=CHAT, id="fixture", usage=dict(prompt_tokens=20, completion_tokens=5, total_tokens=25))
        with self.assertRaisesRegex(BudgetStop, "CHAT_RECEIPT"):
            parse_receipt(httpx.Response(200, json=body), "answer", FLASH)

    def test_invalid_model_has_no_ledger(self):
        with self.assertRaisesRegex(BudgetStop, "INVALID_PROFILE"):
            ShopLedger(self.root / "invalid", str(uuid4()), chat_model="other")
        self.assertFalse((self.root / "invalid").exists())

    def test_pilot_hard_cap_and_settlement(self):
        ledger = ShopLedger(self.root / "pilot.sqlite", str(uuid4()), chat_model=FLASH, flash_pilot=True)
        for _ in range(3):
            turn = str(uuid4())
            records = []
            for phase in ("plan", "answer"):
                call = str(uuid4())
                ledger.reserve(call, turn, phase, 991808, basis="provider_max", digest="a"*64)
                ledger.receipt(call, str(uuid4()), 991808, 1536)
                records.append(dict(call_id=call, turn_id=turn, node_name="shop_"+phase,
                    provider=PROVIDER, model_name=FLASH, call_type="AGENT_CHAT",
                    input_tokens=991808, output_tokens=1536, status="SUCCESS"))
                ledger.settle(call, records)
        self.assertEqual(ledger.snapshot(ledger.path)["settled_units"], 47855616)
        with self.assertRaisesRegex(BudgetStop, "CALL_LIMIT"):
            ledger.reserve(str(uuid4()), str(uuid4()), "plan", 991808, basis="provider_max", digest="a"*64)

    def test_pilot_rejects_paid_embedding(self):
        ledger = ShopLedger(self.root / "pilot.sqlite", str(uuid4()), chat_model=FLASH, flash_pilot=True)
        with self.assertRaisesRegex(BudgetStop, "CALL_LIMIT"):
            ledger.reserve(str(uuid4()), str(uuid4()), "document", 8192)

    def test_live_requires_two_documents_and_full_bounds(self):
        ledger = ShopLedger(self.root / "live.sqlite", str(uuid4()), chat_model=FLASH, flash_live=True)
        with self.assertRaisesRegex(BudgetStop, "WRONG_SEQUENCE"):
            ledger.reserve(str(uuid4()), str(uuid4()), "plan", 991808, basis="provider_max", digest="a"*64)
        other = ShopLedger(self.root / "other.sqlite", str(uuid4()), chat_model=FLASH, flash_live=True)
        with self.assertRaisesRegex(BudgetStop, "LIVE_BOUND"):
            other.reserve(str(uuid4()), str(uuid4()), "document", 8192, basis="mock_provider_max", digest="a"*64)

    def test_live_refuses_pilot_and_mock_transport(self):
        with self.assertRaisesRegex(BudgetStop, "INVALID_PROFILE"):
            ShopLedger(self.root / "both.sqlite", str(uuid4()), chat_model=FLASH, flash_live=True, flash_pilot=True)
        ledger = ShopLedger(self.root / "live.sqlite", str(uuid4()), chat_model=FLASH, flash_live=True)
        with self.assertRaisesRegex(BudgetStop, "PILOT_TRANSPORT"):
            ShopGate(ledger, httpx.MockTransport(lambda _: None), None, "offline")
