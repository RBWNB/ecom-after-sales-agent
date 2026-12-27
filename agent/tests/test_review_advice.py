"""审核建议离线契约，测试适配器不调用外部服务。"""
import asyncio
import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from after_sales_agent.services.review_advice import ReviewAdvisor


class FakeAdapter:
    """仅测试调用次数、输入最小化及拒绝工具输出。"""
    provider = "test"

    def __init__(self):
        self.calls = []
        self.tools = []

    async def invoke(self, messages, tools):
        self.calls.append((messages[-1].content, tools))
        await asyncio.sleep(0)
        message = SimpleNamespace(content='{"summary":"待核对","risk":"配送中","reply":"您好"}',
                                  tool_calls=self.tools, invalid_tool_calls=[])
        return SimpleNamespace(message=message, provider=self.provider)


class AdviceTests(IsolatedAsyncioTestCase):
    """检查申请与事实版本隔离，付费关闭和无工具边界。"""

    def setUp(self):
        self.advisor = ReviewAdvisor()
        self.adapter = FakeAdapter()
        self.request = SimpleNamespace(kind="address", refund_id="17", version=2, revision=2,
                                       checks={"eligible": True, "fingerprint": "first",
                                               "street": "不得传给模型", "phone": "不得传给模型"}, refresh=False)

    @patch.dict(os.environ, REVIEW_ASSIST_ALLOW_REAL="false")
    async def test_default_no_calls(self):
        result = await self.advisor.suggest(self.adapter, self.request)
        self.assertEqual(result["provider"], "rules")
        self.assertFalse(self.adapter.calls)

    @patch.dict(os.environ, REVIEW_ASSIST_ALLOW_REAL="true")
    async def test_coalescing(self):
        async def run():
            return await self.advisor.suggest(self.adapter, self.request)
        results = await asyncio.gather(run(), run())
        self.assertEqual(results[0]["provider"], "test")
        self.assertEqual(await run(), results[0])
        self.assertEqual(len(self.adapter.calls), 1)
        data, tools = self.adapter.calls[0]
        self.assertNotIn("不得传给模型", data)
        self.assertEqual(tools, [])
        self.request.checks["fingerprint"] = "changed"
        await run()
        self.request.revision += 1
        await run()
        self.request.refresh = True
        await run()
        self.assertEqual(len(self.adapter.calls), 4)
        self.adapter.tools = [{"name": "forbidden"}]
        self.assertEqual((await run())["provider"], "rules")
