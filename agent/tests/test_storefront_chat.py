"""用内存图和测试替身检查店铺入口，不访问外部模型或业务库。"""
import unittest
from unittest.mock import AsyncMock
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.execution import storefront_chat
from after_sales_agent.graph import build_graph
from after_sales_agent.models import ModelResult, MockModelAdapter
from test_conversations import FakeJava, ORDER


def response(text="", tool=None):
    calls = [{"name": tool, "id": "selection", "args": {"order_id": "foreign"}}] if tool else []
    return ModelResult(AIMessage(content=text, tool_calls=calls), "test", "offline",
                       MockModelAdapter.capabilities, {}, "stop")


class StorefrontChatTests(unittest.IsolatedAsyncioTestCase):
    """用可计数的模型替身验证工具选择、上下文、回退和写入隔离。"""

    def setUp(self):
        self.java = FakeJava()
        self.adapter = MockModelAdapter()
        self.adapter.provider = "failover"
        self.adapter.invoke = AsyncMock()
        self.graph = build_graph(self.adapter, MemorySaver(), business_client_factory=self.java.client)
        self.addCleanup(storefront_chat.reset, storefront_chat.set(True))

    async def chat(self, query, *replies):
        self.adapter.invoke.side_effect = list(replies)
        return await self.graph.ainvoke(
            {"messages": [HumanMessage(content=query)], "order_id": ORDER, "thread_id": "test",
             "user_id": "buyer", "turn_id": query, "task_id": query, "final_answer": ""},
            {"configurable": {"thread_id": "test"}})

    async def test_greeting_then_read(self):
        greeting = await self.chat("你好", response("你好呀，今天有什么想问的？"))
        self.assertEqual(greeting["final_answer"], "你好呀，今天有什么想问的？")
        self.assertIsNone(greeting["pending_question"])
        self.assertEqual(self.adapter.invoke.call_args.args[1], [])
        self.assertFalse(self.java.requests)
        result = await self.chat("那现在到哪了", response(tool="query_logistics"),
                                 response("让你久等了。{结果}"))
        choose, answer = self.adapter.invoke.call_args_list[-2:]
        self.assertIn("你好", [msg.content for msg in choose.args[0]])
        self.assertEqual({tool["function"]["name"] for tool in choose.args[1]}, {"query_order", "query_logistics"})
        self.assertEqual(answer.args[1], [])
        self.assertEqual([msg.name for msg in answer.args[0] if isinstance(msg, ToolMessage)],
                         ["query_order", "query_logistics"])
        self.assertEqual(answer.args[0][-1].tool_call_id, "selection")
        self.assertTrue(all(body["order_id"] == ORDER for _, body in self.java.requests))
        self.assertIn("让你久等了", result["final_answer"])
        self.assertIn("物流连续5天未更新", result["final_answer"])

    async def test_model_selects_without_keyword_plan(self):
        result = await self.chat("帮我瞧瞧这个包裹", response(tool="query_logistics"), response("{结果}"))
        self.assertEqual(len(self.java.requests), 2)
        self.assertIn("物流", result["final_answer"])

    async def test_timeout_and_wrong_facts(self):
        result = await self.chat("查物流", TimeoutError(), response("{结果} 明天送达，赔付200元。"))
        self.assertEqual(len(self.java.requests), 2)
        self.assertNotIn("明天", result["final_answer"])
        self.assertIn("物流连续5天未更新", result["final_answer"])

    async def test_missing_call_and_amount(self):
        result = await self.chat("查订单", response("已签收"), response("{结果} {金额}。"))
        self.assertEqual(len(self.java.requests), 1)
        self.assertIn("199.00", result["final_answer"])
        self.assertNotIn("已签收", result["final_answer"])

    async def test_no_write_by_proposal(self):
        result = await self.chat("帮我看看", response(tool="refund_preview"))
        self.assertFalse(self.java.requests)
        self.assertNotIn("退款", result["final_answer"])

    async def test_order_reference_does_not_hide_logistics(self):
        result = await self.chat("我的订单什么时候到", response(tool="query_logistics"),
                                 response("{结果} 你那边有没有收到通知？"))
        self.assertEqual(len(self.java.requests), 2)
        self.assertIn("有没有收到通知", result["final_answer"])

    async def test_missing_policy_source(self):
        result = await self.chat("保修政策是什么？")
        self.adapter.invoke.assert_not_awaited()
        self.assertFalse(self.java.requests)
        self.assertIn("查不到", result["final_answer"])
        self.assertIsNone(result["pending_question"])
