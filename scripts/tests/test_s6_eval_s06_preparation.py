"""离线验证仅限工程替身的 Java 派发顺序，不加载盲题或凭据。"""

import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

import httpx

from after_sales_agent.telemetry.call_logging import call_context
from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger, S6_EVAL_SCENE, S6_EVAL_S06B_PROFILE
from after_sales_agent.evaluation.live_runtime import AcceptanceError
from after_sales_agent.evaluation.s6_eval_runtime import EvalBusinessTransport, _RequestScope, _scope
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA, ORDER, OWNER


class S06BBudgetTests(unittest.TestCase):
    """验证新物理账本只接受三个旧批的累计和冻结费用。"""

    def ledger(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve() / "work/s6-eval" / str(uuid4())
        return self.enterContext(closing(BudgetLedger(directory / "budget.sqlite", directory.name,
                                                      profile=S6_EVAL_S06B_PROFILE)))

    def test_missing_inheritance_halts_before_dispatch(self):
        ledger = self.ledger()
        with self.assertRaisesRegex(BudgetError, "eval_s06b_inheritance_required"):
            ledger.begin_scene(S6_EVAL_SCENE, ledger.new_segment())
        self.assertTrue(ledger.snapshot()["halted"])
        self.assertEqual(ledger.http_records(), [])

    def test_new_ledger_rejects_old_totals_and_keeps_only_remaining_budget(self):
        ledger = self.ledger()
        digest = "a" * 64
        with self.assertRaisesRegex(BudgetError, "eval_s06b_inheritance_invalid"):
            ledger.bind_s06b_inheritance(digest, qwen_http=9, query_http=2, settled_micros=11_371)
        ledger.bind_s06b_inheritance(digest, qwen_http=18, query_http=4, settled_micros=23_671)
        money = dict(qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                     embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        with self.assertRaisesRegex(BudgetError, "eval_s06b_money_limit_invalid"):
            ledger.configure_money(limit_micros=5_000_000, **money)
        ledger.configure_money(limit_micros=4_976_329, **money)
        self.assertEqual(ledger.snapshot()["money"]["remaining_micros"], 4_976_329)
        self.assertEqual(ledger.http_records(), [])


class CancelTicketTransportTests(unittest.IsolatedAsyncioTestCase):
    """检验派发限制和经过校验的取消响应，底层 HTTP 仅用本地替身。"""

    def setUp(self):
        self.thread, self.turn, self.preview, self.matter = (str(uuid4()) for _ in range(4))
        self.sent = []
        self.cancel = {"ok": True, "cancelled": True, "preview_status": "CANCELLED", "decision_code": "CANCELLED",
                       "preview_id": self.preview}
        self.binding = _RequestScope(2, "resume", self.turn)
        self.runtime = SimpleNamespace(manifest={"services": {"java_url": "http://127.0.0.1:8080"}},
                                       thread_id=self.thread, commands=[None, SimpleNamespace(kind="chat", turn_id=str(uuid4())), self.binding],
                                       ledger=SimpleNamespace(snapshot=lambda: {"halted": False}, halt=lambda code: None),
                                       quiescing=False, stopping=False, cancel_then_ticket_trace=[], reject=self.reject,
                                       preview_token="preview-token", turns=[{}, {}, {"action": "cancel"}], open_matters=set(),
                                       write_limits=[{}, {}, {"ticket": 1, "refund": 0}])
        self.transport = EvalBusinessTransport(self.runtime, httpx.MockTransport(self.respond))
        self.addAsyncCleanup(self.transport.aclose)

    def reject(self, code):
        raise AcceptanceError(code)

    def respond(self, request):
        self.sent.append(request.url.path)
        body = self.cancel if request.url.path.endswith("/cancel") else {"ok": True, "result_kind": "created", "status": "待处理"}
        return httpx.Response(200, json=body)

    async def request(self, path, **body):
        token = _scope.set(self.binding)
        try:
            with call_context(agent_thread_id=self.thread, turn_id=self.turn):
                return await self.transport.handle_async_request(httpx.Request(
                    "POST", f"http://127.0.0.1:8080/internal/tools/{path}",
                    json={"user_id": OWNER, "order_id": ORDER, "agent_thread_id": self.thread, **body}))
        finally:
            _scope.reset(token)

    async def ticket(self):
        return await self.request("tickets", turn_id=self.turn, matter_id=self.matter, matter_action="create")

    async def test_ticket_is_denied_before_cancel_and_dispatched_after_success(self):
        with self.assertRaisesRegex(AcceptanceError, "s6_eval_ticket_before_cancel_success"):
            await self.ticket()
        self.assertEqual(self.sent, [])
        await self.request("refunds/cancel", preview_token="preview-token")
        await self.ticket()
        self.assertEqual(self.sent, ["/internal/tools/refunds/cancel", "/internal/tools/tickets"])
        self.assertEqual(self.runtime.cancel_then_ticket_trace,
                         [{"event": event, "turn_id": self.turn, "preview_id": self.preview}
                          for event in ("cancel_succeeded", "ticket_dispatched")])

    async def test_http_200_without_confirmed_cancellation_does_not_unlock_ticket(self):
        self.cancel["cancelled"] = False
        with self.assertRaisesRegex(AcceptanceError, "s6_eval_cancel_success_evidence_invalid"):
            await self.request("refunds/cancel", preview_token="preview-token")
        with self.assertRaisesRegex(AcceptanceError, "s6_eval_ticket_before_cancel_success"):
            await self.ticket()
        self.assertEqual(self.sent, ["/internal/tools/refunds/cancel"])
        self.assertEqual(self.runtime.cancel_then_ticket_trace, [])
