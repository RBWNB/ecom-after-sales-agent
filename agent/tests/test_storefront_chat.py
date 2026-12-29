"""用内存图和测试替身检查店铺入口，不访问外部模型或业务库。"""
import unittest
from unittest.mock import AsyncMock
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.tools.execution import storefront_chat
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

    async def test_shop_document_scope_and_chat_fallback(self):
        from after_sales_agent.rag.documents.retrieval import shop_order
        library = AsyncMock()

        async def catalog():
            self.assertEqual(shop_order.get(), ("buyer", ORDER))
            return {"items": [], "intent_terms": ["保养"]}

        library.authority.catalog.side_effect = catalog
        library.search.return_value = {"sources": [], "omitted": False}
        self.graph = build_graph(self.adapter, MemorySaver(), business_client_factory=self.java.client,
                                 shop_documents=library)
        await self.chat("你好", response("你好呀！"))
        library.authority.catalog.assert_not_awaited()
        result = await self.chat("耳机怎么保养？")
        self.assertTrue(result["knowledge_handled"])
        self.assertFalse(result["events"][-1]["citations"])
        library.search.assert_awaited_once()
        self.assertIsNone(shop_order.get())
        await self.chat("帮我瞧瞧这个包裹", response(tool="query_logistics"), response("{结果}"))
        self.assertEqual(len(self.java.requests), 2)
        library.search.assert_awaited_once()

    async def test_live_document_generation_rechecks_quote_and_blocks_unverified_output(self):
        library = AsyncMock()
        library.target.development = True
        library.authority.catalog.return_value = {"items": [{"metadata": {"product_refs": [], "material_refs": [], "aliases": []}}],
                                                  "intent_terms": ["保养"], "capabilities": {"answer": True}}
        card = {"title": "说明书", "quote": "使用干布擦拭。"}
        library.search.side_effect = lambda *a, **kw: {"sources": [card], "omitted": False,
            "contexts": [{"card": card, "context": {"text": card["quote"]}}]}
        library.revalidate.return_value = True
        self.graph = build_graph(self.adapter, MemorySaver(), business_client_factory=self.java.client,
                                 shop_documents=library)
        good = response('{"status":"supported","missing":[],"claims":[{"aspect":"清洁保养","index":0,"quote":"干布擦拭"}]}')
        answer = await self.chat("耳机怎么保养？", good)
        self.assertEqual(answer["final_answer"], "使用干布擦拭。")
        self.assertEqual(answer["events"][-1]["citations"][0]["quote"], "使用干布擦拭。")
        library.revalidate.assert_awaited_once()
        self.assertEqual(self.adapter.invoke.call_args.args[1], [])
        bad = response('{"answer":"泡水清洗","evidence":[{"index":0,"quote":"泡水"}]}')
        self.assertNotIn("泡水", (await self.chat("保养方式", bad))["final_answer"])
        library.revalidate.return_value = False
        self.assertNotIn("干布", (await self.chat("再问保养", good))["final_answer"])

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

    async def test_verified_card_survives_failed_generation(self):
        result = await self.chat("查订单", response(tool="query_order"), TimeoutError())
        answer = next(e for e in result["events"] if e["type"] == "assistant_message")
        self.assertEqual(answer["order_receipt"]["order_id"], ORDER)
        self.assertEqual(answer["order_receipt"]["amount"], "199.00")
        self.assertNotIn("付款时间", answer["content"])

    def test_logistics_summary_keeps_event_details(self):
        from after_sales_agent.graph.storefront_chat import format_receipt
        from after_sales_agent.graph.turn import _direct_fact_answer
        order = dict(ok=True, order_id=ORDER, item="耳机", status="待收货", paid_amount=199, paid_at="2026-10-10")
        for status, summary, expected in (
            ("IN_TRANSIT", "模拟包裹运输中。", "你的模拟包裹正在运输中。"),
            ("运输中", "模拟包裹运输中，已到达杭州", "你的模拟包裹正在运输中，已到达杭州。"),
            ("运输中", "模拟包裹已到达配送站，正在派送", "你的模拟包裹已到达配送站，正在派送。"),
            ("运输中", "模拟包裹已送达，请确认收货", "你的模拟包裹已送达，请确认收货。"),
            ("运输中断", "包裹运输中断，物流轨迹已连续 5 天未更新", "包裹运输中断，物流轨迹已连续 5 天未更新。"),
            ("STALLED", "物流连续5天未更新", "包裹运输中断，物流连续5天未更新。"),
            ("DELIVERED", "模拟包裹已签收", "你的模拟包裹已签收。"),
            ("已签收", "包裹已签收，前台代收", "包裹已签收，前台代收。"),
        ):
            with self.subTest(status=status, summary=summary):
                facts = dict(query_order=order, query_logistics=dict(ok=True, order_id=ORDER,
                                                                    status=status, summary=summary))
                self.assertEqual(format_receipt("查到了。{结果}。", facts, ""), "查到了。" + expected)
                self.assertTrue(_direct_fact_answer(ORDER, facts).endswith(expected))

    async def test_receipt_progress_uses_verified_status(self):
        from after_sales_agent.tools.execution import model_progress, reply_preview
        output = []
        token = reply_preview.set(output.append)
        self.addCleanup(reply_preview.reset, token)

        async def generate(messages, tools):
            if tools:
                return response(tool="query_logistics")
            for part in ["{结", "{结果}", "{结果}明天送达。"]:
                model_progress.get()(part)
            return response("{结果}明天送达。")

        self.adapter.invoke.side_effect = generate
        state = await self.graph.ainvoke(
            {"messages": [HumanMessage(content="查物流")], "order_id": ORDER, "thread_id": "test",
             "user_id": "buyer", "turn_id": "delivery", "task_id": "delivery", "final_answer": ""},
            {"configurable": {"thread_id": "test"}})
        self.assertEqual(output, [state["final_answer"]])
        self.assertNotIn("明天", output[0])

    async def test_adapter_streams_text_before_completion(self):
        from unittest.mock import MagicMock
        from langchain_core.messages import AIMessageChunk
        from after_sales_agent.models.providers import _ChatCompletionsAdapter
        from after_sales_agent.tools.execution import reply_preview
        from after_sales_agent.graph import storefront_chat
        parts = []
        token = reply_preview.set(parts.append)
        self.addCleanup(reply_preview.reset, token)

        async def chunks(*args, **kwargs):
            yield AIMessageChunk(content="你好，")
            self.assertEqual(parts[-1], "你好，")
            yield AIMessageChunk(content="有什么想问的？")

        client = MagicMock()
        client.astream = chunks
        adapter = _ChatCompletionsAdapter(client)
        adapter.provider = adapter.model = "offline"
        result = await storefront_chat.invoke_chat(adapter, {"messages": [HumanMessage(content="你好")]},
                                                   storefront_chat.SELECT, [])
        self.assertEqual(result.message.content, "你好，有什么想问的？")
        self.assertEqual(parts[-1], result.message.content)

    async def test_primary_timeout_is_not_external_cancellation(self):
        import asyncio
        from unittest.mock import MagicMock, patch
        from after_sales_agent.models.providers import _ChatCompletionsAdapter, FailoverModelAdapter

        async def delayed(messages):
            await asyncio.sleep(5)

        client = MagicMock()
        client.ainvoke = delayed
        primary = _ChatCompletionsAdapter(client)
        primary.provider = primary.model = "offline"
        self.adapter.model = "backup"
        self.adapter.invoke.return_value = response("你好")
        adapter = FailoverModelAdapter(primary, self.adapter, primary_timeout=0.01)
        from after_sales_agent.telemetry.run_metadata import fallback_codes
        reasons = set()
        self.addCleanup(fallback_codes.reset, fallback_codes.set(reasons))
        with patch("after_sales_agent.models.providers.CallTimer") as timer:
            result = await adapter.invoke([], [])
            self.assertIsInstance(timer.return_value.finish.call_args.kwargs["error"], TimeoutError)
        self.assertEqual(result.message.content, "你好")
        self.assertEqual(reasons, {"primary_timeout"})
