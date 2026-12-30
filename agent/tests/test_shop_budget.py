"""验收门禁的离线边界测试，全部供应商请求使用内存替身。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from after_sales_agent.evaluation.shop_budget import BudgetStop, ShopLedger, TYPES, CHAT, VECTOR, PROVIDER
from after_sales_agent.evaluation.shop_gate import ShopGate, validate_request, QWEN_URL
from after_sales_agent.telemetry.call_logging import call_context, set_active_call_log_sink, AICallLogSink


def uid():
    return str(uuid4())


class LedgerTests(unittest.TestCase):
    """每个测试新建独立账本，验证停测、持久化和实际结算。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "budget.sqlite"
        self.ledger = ShopLedger(self.path, uid())
        self.logs = {}

    def one(self, phase="document", turn=None, inputs=10, outputs=None, settle=True):
        call, turn = uid(), turn or uid()
        self.ledger.reserve(call, turn, phase, inputs)
        self.ledger.receipt(call, uid(), inputs, outputs)
        rows = self.logs.setdefault(turn, [])
        rows.append(dict(call_id=call, turn_id=turn, node_name="shop_" + phase, provider=PROVIDER,
                         model_name=VECTOR if outputs is None else CHAT, call_type=TYPES[phase],
                         input_tokens=inputs, output_tokens=outputs, status="SUCCESS"))
        if settle:
            self.ledger.settle(call, rows)
        return call, turn

    def test_all_143(self):
        self.one()
        self.one()
        for i in range(47):
            _, turn = self.one("plan", outputs=20)
            self.one("query", turn)
            self.one("answer", turn, outputs=20)
        with self.assertRaisesRegex(BudgetStop, "CALL_LIMIT"):
            self.one("plan", outputs=1)

    def test_exact_limit(self):
        with patch("after_sales_agent.evaluation.shop_budget.LIMIT", 40960 + 50):
            self.one()
            self.one(inputs=8192)
            self.assertEqual(ShopLedger.snapshot(self.path)["remaining_units"], 0)

    def test_extra_or_duplicate_log(self):
        call, turn = self.one(settle=False)
        with self.assertRaisesRegex(BudgetStop, "LOG_COUNT"):
            self.ledger.settle(call, self.logs[turn] * 2)

    def test_nontransferable_limits(self):
        self.one()
        self.one()
        with self.assertRaisesRegex(BudgetStop, "CALL_LIMIT"):
            self.one()

    def test_repeat_in_turn(self):
        self.one()
        self.one()
        _, turn = self.one("plan", outputs=0)
        self.one("query", turn)
        with self.assertRaisesRegex(BudgetStop, "DUPLICATE"):
            self.one("query", turn)

    def test_money_limit_real_units(self):
        self.one()
        self.one()
        for _ in range(13):
            self.one("plan", inputs=32768, outputs=1536)
        with self.assertRaisesRegex(BudgetStop, "MONEY_LIMIT"):
            self.one("plan", inputs=1, outputs=1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*),sum(actual) FROM dispatch").fetchone(), (15, 48588900))

    def test_inflight_and_restart(self):
        def reserve(_):
            try:
                self.ledger.reserve(uid(), uid(), "document", 10)
                return True
            except BudgetStop:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(reserve, range(2))), 1)
        snapshot = ShopLedger.snapshot(self.path)
        self.assertEqual(snapshot["pending"], 1)
        self.assertEqual(snapshot["remaining_units"], 50_000_000 - 40960)
        with self.assertRaises(FileExistsError):
            ShopLedger(self.path, self.ledger.run_id)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT held,actual,settled FROM dispatch").fetchall(), [(40960, None, 0)])
            self.assertEqual(db.execute("SELECT stop FROM batch").fetchone()[0], "PENDING")

    def test_final_pending(self):
        self.one(settle=False)
        with self.assertRaisesRegex(BudgetStop, "PENDING"):
            self.ledger.close(self.logs)

    def test_replayed_receipt(self):
        self.one()
        with closing(sqlite3.connect(self.path)) as db:
            receipt = db.execute("SELECT supplier_id FROM dispatch").fetchone()[0]
        call = uid()
        self.ledger.reserve(call, uid(), "document", 10)
        with self.assertRaisesRegex(BudgetStop, "DUPLICATE_RECEIPT"):
            self.ledger.receipt(call, receipt, 10, None)

    def test_duplicate_settlement(self):
        call, turn = self.one()
        with self.assertRaisesRegex(BudgetStop, "UNEXPECTED_SETTLEMENT"):
            self.ledger.settle(call, self.logs[turn])

    def test_final_rechecks_previous_turn(self):
        _, turn = self.one()
        self.one()
        self.logs[turn][0]["status"] = "FAILED"
        with self.assertRaisesRegex(BudgetStop, "LOG_MISMATCH"):
            self.ledger.close(self.logs)

    def test_frozen_after_mismatch(self):
        call, turn = self.one(settle=False)
        self.logs[turn][0]["input_tokens"] += 1
        with self.assertRaisesRegex(BudgetStop, "LOG_MISMATCH"):
            self.ledger.settle(call, self.logs[turn])
        with self.assertRaisesRegex(BudgetStop, "LOG_MISMATCH"):
            self.one()


class TransportTests(unittest.IsolatedAsyncioTestCase):
    """用离线 HTTP 和内存日志验证派发前后边界，禁止联网。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logs = []
        sink = AICallLogSink(enabled=True, java_api="offline")
        sink.publish = self.logs.append
        set_active_call_log_sink(sink)
        self.addCleanup(set_active_call_log_sink, None)
        self.payload = dict(model=VECTOR, input={"texts": ["示例"]},
                            parameters=dict(dimension=1024, text_type="document"))
        self.body = dict(request_id=uid(), usage=dict(total_tokens=10),
                         output=dict(embeddings=[dict(embedding=[0.0] * 1024)]))

    def gate(self, bound=10):
        self.sent = []

        def supplier(request):
            self.sent.append(request)
            if self.body is None:
                raise httpx.ReadTimeout("offline")
            return httpx.Response(200, json=self.body)

        gate = ShopGate(ShopLedger(self.root / uid(), uid()), httpx.MockTransport(supplier),
                        lambda phase, body: bound, "offline")
        gate.drained = AsyncMock(return_value=0)
        gate.records = AsyncMock(return_value=[])
        self.addAsyncCleanup(gate.client.aclose)
        return gate

    async def blocked(self, gate, count):
        with call_context(turn_id=uid()):
            for _ in range(2):
                with self.assertRaises(BudgetStop):
                    await gate.embed("document", self.payload)
        self.assertEqual(len(self.sent), count)
        with closing(sqlite3.connect(gate.ledger.path)) as db:
            self.assertEqual(db.execute("SELECT held FROM dispatch WHERE settled=0").fetchall(), [(40960,)] * count)

    async def test_logging_disabled(self):
        gate = self.gate()
        del gate.drained
        set_active_call_log_sink(None)
        await self.blocked(gate, 0)

    async def test_no_bound_no_logs(self):
        for bound in (None, True, -1, 8193):
            await self.blocked(self.gate(bound), 0)
        self.assertFalse(self.logs)

    async def test_wrong_model(self):
        self.payload["model"] = "other"
        await self.blocked(self.gate(), 0)
        self.assertFalse(self.logs)

    async def test_unknown_usage(self):
        self.body["usage"] = {}
        await self.blocked(self.gate(), 1)
        self.assertEqual(self.logs[0]["status"], "FAILED")

    async def test_timeout(self):
        self.body = None
        await self.blocked(self.gate(), 1)

    async def test_missing_log(self):
        await self.blocked(self.gate(), 1)

    async def test_usage_above_proof(self):
        await self.blocked(self.gate(9), 1)

    async def test_model_drift(self):
        self.body["model"] = "other"
        await self.blocked(self.gate(), 1)

    def test_qwen_surface(self):
        good = dict(model=CHAT, max_completion_tokens=1536, enable_thinking=False,
                    messages=[dict(role="user", content="离线")])
        for change in (dict(model="other"), dict(stream=True), dict(enable_thinking=True),
                       dict(max_completion_tokens=1537), dict(n=2), dict(enable_search=True)):
            with self.assertRaises((BudgetStop, ValueError, RuntimeError)):
                validate_request(httpx.Request("POST", QWEN_URL, json=good | change), "answer")
        with self.assertRaises(BudgetStop):
            validate_request(httpx.Request("POST", QWEN_URL + "?x=1", json=good), "answer")


class StartupTests(unittest.IsolatedAsyncioTestCase):
    """验证服务入口缺少验收实例时拒绝启动，正常注入时两条向量路径共用门禁。"""

    async def test_environment_alone_cannot_enable(self):
        from types import SimpleNamespace
        from after_sales_agent.api import lifespan
        with patch.dict(os.environ, {"SHOP_ACCEPTANCE_RUN_ID": uid()}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "SHOP_BUDGET_NOT_INSTALLED"):
                async with lifespan(SimpleNamespace(state=SimpleNamespace())):
                    self.fail("缺少统一门禁")

    async def test_lifecycle(self):
        from types import SimpleNamespace
        from after_sales_agent.api import lifespan
        app = SimpleNamespace(state=SimpleNamespace())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = ShopLedger(root / "budget.sqlite", uid())
            gate = ShopGate(ledger, httpx.MockTransport(lambda _: self.fail("意外派发")),
                            lambda phase, body: 512, "offline-only")
            app.state.shop_budget = gate
            self.addAsyncCleanup(gate.client.aclose)
            env = {"SHOP_ACCEPTANCE_RUN_ID": ledger.run_id, "STOREFRONT_DOCUMENT_RAG": "true",
                   "STOREFRONT_CHAT_MODE": "true", "KNOWLEDGE_INDEX_MODE": "store-live",
                   "KNOWLEDGE_QUERY_MODE": "store-live", "KNOWLEDGE_ENABLED": "true",
                   "KNOWLEDGE_SEARCH_ENABLED": "true", "AFTER_SALES_AUTH_MODE": "sa-token",
                   "AFTER_SALES_INTERNAL_TOKEN": "a" * 48, "AFTER_SALES_CUSTOMER_ORDERS_ENABLED": "true",
                   "AI_CALL_LOG_ENABLED": "true", "AGENT_MODEL_PROVIDER": "qwen",
                   "AGENT_CHECKPOINT_DB": str(root / "checkpoints.sqlite"),
                   "FAQ_CHROMA_PATH": str(root / "faq"), "KNOWLEDGE_INDEX_PATH": str(root / "index"),
                   "KNOWLEDGE_TOKENIZER_PATH": str(Path(__file__).resolve().parents[1] /
                                                  "runtime/dev/tokenizers/cl100k_base.tiktoken")}
            with patch.dict(os.environ, env, clear=True):
                async with lifespan(app):
                    self.assertIs(app.state.knowledge.target.gate, gate)
                    self.assertIs(app.state.shop_index_builder.embedder, app.state.knowledge.target)
                    self.assertIsNone(app.state.ticket_adapter)
            self.assertEqual(app.state.shop_budget_summary["calls"], 0)
            self.assertTrue(gate.client.is_closed)
