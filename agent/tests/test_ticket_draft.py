"""离线验证工单辅助，不连接实际供应商。"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage
from pydantic import ValidationError

from after_sales_agent.services.ticket_draft import TicketContext, suggest


class TicketDraftTest(unittest.IsolatedAsyncioTestCase):
    """测试替身只验证传参、解析和拒绝非法操作，不评估真实模型能力。"""

    async def test_prompt_and_projection(self):
        invoke = AsyncMock(return_value=SimpleNamespace(provider="test", message=AIMessage(
            content='{"conclusion":"核对包裹","note":"待核实"}')))
        result = await suggest(SimpleNamespace(provider="test", invoke=invoke),
                               TicketContext(customer_goal="物流 13800138000", supplement="包裹问题"))
        messages, tools = invoke.await_args.args
        self.assertEqual([], tools)
        self.assertNotIn("13800138000", messages[1].content)
        self.assertIn("包裹问题", messages[1].content)
        self.assertEqual("待核实", result["note"])

    async def test_mock(self):
        result = await suggest(SimpleNamespace(provider="mock"), TicketContext(customer_goal="咨询"))
        self.assertEqual("mock", result["provider"])

    async def test_rejects_extra_fields(self):
        with self.assertRaises(ValidationError):
            TicketContext(customer_goal="咨询", internal_note="内部")
        invoke = AsyncMock(return_value=SimpleNamespace(provider="test", message=AIMessage(
            content='{"conclusion":"回复","note":"备注","status":"已处理"}')))
        with self.assertRaises(ValidationError):
            await suggest(SimpleNamespace(provider="test", invoke=invoke), TicketContext(customer_goal="咨询"))

    async def test_endpoint_requires_internal_auth(self):
        import os
        from unittest.mock import patch
        import httpx
        from after_sales_agent.api import app
        from after_sales_agent.service_auth import INTERNAL_HEADER

        token = "x" * 32
        with patch.dict(os.environ, {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": token}), \
                patch.object(app.state, "ticket_adapter", SimpleNamespace(provider="mock"), create=True):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
                path = "/internal/tickets/draft"
                data = {"customer_goal": "物流"}
                self.assertEqual((await client.post(path, json=data)).status_code, 403)
                response = await client.post(path, headers={INTERNAL_HEADER: token}, json=data)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["provider"], "mock")
