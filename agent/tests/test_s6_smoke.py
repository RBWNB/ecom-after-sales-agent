"""对冒烟出站和 Java 写入门禁使用本地传输，不加载 Key。"""

from datetime import datetime, timezone
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

import httpx

from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision
from after_sales_agent.evaluation.live_budget import BudgetLedger, S6_SMOKE_PROFILE
from after_sales_agent.evaluation.live_runtime import AcceptanceError
from after_sales_agent.evaluation.s6_smoke import (MODEL, ORDER, OWNER, POLICY_FILE, QUESTION,
    SmokeRuntime, check_rate_time, make_manifest)
from after_sales_agent.memory.state_contracts import SessionBusy


class SmokeGateTest(IsolatedAsyncioTestCase):
    """验证固定场景的门禁在尝试外部写入和模型请求前生效。"""

    async def asyncSetUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        policy = root / POLICY_FILE
        policy.parent.mkdir()
        shutil.copyfile(Path(__file__).resolve().parents[2] / POLICY_FILE, policy)
        run = str(uuid4())
        self.manifest = make_manifest(root, run, 12345)
        self.ledger = BudgetLedger(self.manifest["paths"]["budget_db"], run, profile=S6_SMOKE_PROFILE)
        self.addCleanup(self.ledger.close)
        self.dispatched = []

        async def send(request):
            name = request.url.path.rsplit("/", 1)[-1]
            self.dispatched.append(request.url.path.removeprefix("/internal/tools/"))
            results = {"preview": {"eligible": True, "draft": {"order_id": ORDER, "amount": 199,
                        "amount_read_only": True, "preview_token": "synthetic"}},
                       "submit": {"result_kind": "created", "refund_id": "RF-test"},
                       "tickets": {"result_kind": "created", "ticket_id": "TK-test"}}
            if name == "query":
                result = ({"status": "待收货", "paid_amount": 199} if "/orders/" in request.url.path
                          else {"status": "运输中断", "stalled_days": 3})
                return httpx.Response(200, json={"ok": True, "order_id": ORDER, **result})
            return httpx.Response(200, json={"ok": True, **results[name]})

        self.runtime = SmokeRuntime(self.manifest, self.ledger, transport=httpx.MockTransport(send),
                                    java_transport=httpx.MockTransport(send))
        self.runtime.thread_id = str(uuid4())
        self.runtime.phase = "created"
        self.command = SimpleNamespace(thread_id=self.runtime.thread_id, user_id=OWNER,
                                       order_id=ORDER, question_id=None, message=QUESTION)
        self.client = self.runtime.business_client(base_url=self.manifest["services"]["java_url"])
        self.addAsyncCleanup(self.client.aclose)

    async def post(self, endpoint, **kwargs):
        return await self.client.post(f"/internal/tools/{endpoint}", json={
            "user_id": OWNER, "order_id": ORDER, "agent_thread_id": self.runtime.thread_id, **kwargs})

    def evidence(self, quote):
        source = EvidenceCandidate(doc_id="faq", title="夹具", version="v0.2", source="fixture",
            text="模拟政策", distance=0, content_hash=next(iter(self.runtime.source_hashes)))
        result = SimpleNamespace(decision=EvidenceDecision(status="partial", evidence=[{"doc_id": "faq", "quote": quote}]))
        self.runtime.accept_evidence(result, [source])

    async def preview(self):
        self.evidence("模拟政策")
        await self.post("orders/query")
        await self.post("logistics/query")
        await self.post("refunds/preview")

    async def test_exact_chat_then_explicit_resume_admits_three_java_writes_in_order(self):
        with self.runtime.admit(operation="chat", request=self.command):
            await self.preview()
        with self.runtime.admit(operation="resume", request=SimpleNamespace(**vars(self.command),
                                action="confirm", approval_id=str(uuid4()))):
            await self.post("refunds/submit", preview_token="synthetic")
            await self.post("tickets", issue_type="投诉")
        self.assertEqual(self.dispatched, ["orders/query", "logistics/query", "refunds/preview", "refunds/submit", "tickets"])
        self.assertEqual(self.runtime.writes["tickets"], "TK-test")
        self.assertFalse(self.ledger.snapshot()["halted"])

    async def test_write_before_explicit_resume_is_never_sent(self):
        with self.runtime.admit(operation="chat", request=self.command):
            await self.preview()
            with self.assertRaises(AcceptanceError):
                await self.post("refunds/submit", preview_token="synthetic")
        self.assertEqual(self.dispatched, ["orders/query", "logistics/query", "refunds/preview"])
        self.assertTrue(self.ledger.snapshot()["halted"])

    async def test_resume_cannot_send_a_different_preview_token(self):
        with self.runtime.admit(operation="chat", request=self.command):
            await self.preview()
        with self.runtime.admit(operation="resume", request=SimpleNamespace(**vars(self.command),
                                action="confirm", approval_id=str(uuid4()))):
            with self.assertRaises(AcceptanceError):
                await self.post("refunds/submit", preview_token="another")
        self.assertEqual(self.dispatched, ["orders/query", "logistics/query", "refunds/preview"])

    async def test_preview_requires_current_faq_and_java_evidence(self):
        with self.runtime.admit(operation="chat", request=self.command):
            with self.assertRaises(AcceptanceError):
                await self.post("refunds/preview")
        self.assertEqual(self.dispatched, [])
        self.assertTrue(self.ledger.snapshot()["halted"])

    def test_unverifiable_quote_stops_before_a_write(self):
        with self.assertRaises(AcceptanceError):
            self.evidence("未出现在来源")
        self.assertTrue(self.ledger.snapshot()["halted"])

    def test_modified_utterance_stops_session(self):
        self.command.message += "！"
        with self.assertRaises(SessionBusy), self.runtime.admit(operation="chat", request=self.command):
            self.fail("changed question should never be admitted")
        self.assertTrue(self.ledger.snapshot()["halted"])

    def test_outbound_phase_and_pinned_model_are_enforced(self):
        self.runtime.active["invocation"] = "AGENT_CHAT"
        request = httpx.Request("POST", "https://example.invalid", json={"model": MODEL,
            "messages": [{"role": "user", "content": "合成"}], "max_tokens": 1536, "enable_thinking": False})
        self.runtime.phase = "chat"
        self.runtime.validate_dispatch(request, embedding=False, invocation="invocation")
        self.runtime.phase = "ready"
        with self.assertRaises(AcceptanceError):
            self.runtime.validate_dispatch(request, embedding=False, invocation="invocation")
        self.assertTrue(self.ledger.snapshot()["halted"])

    def test_rate_check_requires_current_timezone_bound_evidence(self):
        now = datetime(2026, 11, 6, 7, tzinfo=timezone.utc)
        check_rate_time("2026-11-06T06:00:00+00:00", now=now)
        for value in (None, "2026-11-06T06:00:00", "2026-11-05T23:59:00+00:00", "2026-11-06T08:00:00+00:00"):
            with self.subTest(value=value), self.assertRaises(AcceptanceError):
                check_rate_time(value, now=now)
