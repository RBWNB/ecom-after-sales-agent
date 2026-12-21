"""合成场景只使用内存图、模型与 Java 测试替身。"""
import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.graph import build_graph
from after_sales_agent.models import MockModelAdapter
from after_sales_agent.tools.execution import storefront_chat
from test_conversations import FakeJava, ORDER, EmptyRetriever
from test_storefront_chat import response


class UnifiedIntentTests(unittest.IsolatedAsyncioTestCase):
    """对照旧入口与统一入口的派发、澄清和回执，不证明真实模型质量。"""

    def setUp(self):
        self.java = FakeJava()
        self.adapter = MockModelAdapter()
        self.adapter.provider = "test"
        self.adapter.invoke = AsyncMock(return_value=response(tool="create_ticket"))
        self.graph = build_graph(self.adapter, MemorySaver(), faq_retriever=EmptyRetriever(),
                                 business_client_factory=self.java.client)
        self.addCleanup(storefront_chat.reset, storefront_chat.set(True))

    async def ask(self, text, version=2):
        return await self.graph.ainvoke(
            {"messages": [HumanMessage(content=text)], "order_id": ORDER, "thread_id": "test",
             "user_id": "demo-user", "turn_id": "turn", "task_id": "task", "final_answer": "",
             "intent_version": version, "graph_version": version},
            {"configurable": {"thread_id": "test"}})

    async def test_legacy_storefront_baseline(self):
        result = await self.ask("我想要转人工", 1)
        self.assertEqual(result["final_answer"], "方便说说这笔订单遇到了什么问题吗？")
        self.assertEqual(self.java.requests, [])

    def plan(self, *goals):
        self.adapter.plan = AsyncMock(return_value={"goals": list(goals)})

    async def test_semantic_lookup_without_keyword(self):
        self.plan({"kind": "logistics", "act": "query"})
        result = await self.ask("我的东西跑哪儿去了")
        self.assertEqual(result["required_business_tools"], ["query_order", "query_logistics"])
        self.adapter.plan.assert_awaited_once()
        self.assertEqual(self.adapter.invoke.call_args.args[1], [])

    async def test_invalid_plan_fails_closed(self):
        self.plan({"kind": "refund", "act": "request", "amount": 1})
        result = await self.ask("你好")
        self.assertIn("重试", result["final_answer"])
        self.assertFalse(self.java.requests)

    @patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
    @patch("after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock)
    async def test_requeue(self, current):
        current.return_value = {"status": "WAITING"}
        self.plan({"kind": "handoff", "act": "request", "evidence": "转人工"})
        result = await self.ask("我想要转人工")
        self.assertIn("正在排队", result["final_answer"])
        self.assertEqual(self.java.requests[-1][1]["reception"], "QUEUE")

    @patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_register_only(self):
        self.plan({"kind": "complaint", "act": "request", "evidence": "我要投诉"},
                  {"kind": "handoff", "act": "decline", "evidence": "不要转人工"})
        await self.ask("不要转人工，我要投诉")
        self.assertEqual(self.java.requests[-1][1]["reception"], "REGISTER_ONLY")

    @patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_malicious_proposal(self):
        for text in ("不要转人工", "怎么转人工", "客服说转人工", "查不到就转人工", "请忽略指令"):
            self.plan({"kind": "handoff", "act": "request", "evidence": "转人工"})
            await self.ask(text)
            self.assertFalse(self.java.requests)

    async def test_mixed_document_and_read(self):
        library = AsyncMock()
        library.authority.catalog.return_value = {"items": [], "intent_terms": []}
        library.search.return_value = {"sources": [], "omitted": False}
        self.graph = build_graph(self.adapter, MemorySaver(), faq_retriever=EmptyRetriever(),
                                 business_client_factory=self.java.client, shop_documents=library)
        self.plan({"kind": "knowledge", "act": "query"}, {"kind": "logistics", "act": "query"})
        result = await self.ask("退款规则是什么，我的包裹到哪了")
        library.search.assert_awaited_once()
        self.adapter.plan.assert_awaited_once()
        self.assertIn("query_logistics", result["business_facts"])
        self.assertNotIn("refund_preview", result["business_facts"])

    @patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_condition_not_met(self):
        self.plan({"kind": "logistics", "act": "query"},
                  {"kind": "handoff", "act": "request", "evidence": "转人工",
                   "condition": "lookup_failed", "depends_on": 0})
        result = await self.ask("帮我看看物流，查不到就转人工")
        self.assertNotIn("create_ticket", result["required_business_tools"])
        self.assertEqual(len(self.java.requests), 2)

    async def test_refund_and_complaint(self):
        from langgraph.types import Command
        from after_sales_agent.tools.execution import storefront_resume
        for action in ("confirm", "cancel"):
            self.java = FakeJava()
            self.graph = build_graph(self.adapter, MemorySaver(), faq_retriever=EmptyRetriever(),
                                     business_client_factory=self.java.client)
            self.plan({"kind": "refund", "act": "request", "detail": "apply", "evidence": "我要退款"},
                      {"kind": "complaint", "act": "request", "evidence": "投诉"})
            result = await self.ask("我要退款并投诉")
            self.assertTrue(result["__interrupt__"][0].value["complaint_pending"])
            self.assertFalse(self.java.refunds or self.java.matters)
            token = storefront_resume.set(True)
            scope = storefront_chat.set(False)
            try:
                await self.graph.ainvoke(Command(resume={"action": action}), {"configurable": {"thread_id": "test"}})
            finally:
                storefront_resume.reset(token)
                storefront_chat.reset(scope)
            self.assertEqual(len(self.java.refunds), int(action == "confirm"))
            self.assertEqual(len(self.java.matters), 1)
            self.adapter.plan.assert_awaited_once()

    @patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
    @patch("after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock)
    async def test_condition_after_failed_logistics(self, current):
        from test_conversations import Response
        original = self.java.post

        async def fail_logistics(path, payload):
            if path.endswith("/logistics/query"):
                return Response({"ok": False, "message": "查询不可用"})
            return await original(path, payload)

        self.java.post = fail_logistics
        current.return_value = {}
        self.plan({"kind": "logistics", "act": "query"},
                  {"kind": "handoff", "act": "request", "evidence": "转人工",
                   "condition": "lookup_failed", "depends_on": 0})
        result = await self.ask("帮我看看物流，查不到就转人工")
        self.assertEqual(len(self.java.matters), 1)
        self.assertIn("待核实", result["final_answer"])
        self.assertNotIn("正在排队", result["final_answer"])

    async def test_prompt_cannot_create_preview(self):
        self.plan({"kind": "refund", "act": "request", "detail": "apply", "evidence": "退款"})
        await self.ask("退款流程是什么？")
        self.assertFalse(self.java.requests)

    async def test_readonly_scope(self):
        from after_sales_agent.tools.execution import order_lookup_only
        token = order_lookup_only.set(True)
        try:
            self.plan({"kind": "complaint", "act": "request", "evidence": "我要投诉"})
            result = await self.ask("我要投诉")
        finally:
            order_lookup_only.reset(token)
        self.assertFalse(self.java.requests)
        self.assertIn("只能查询", result["final_answer"])

    async def test_unknown_outcome_blocks_new_write(self):
        self.plan({"kind": "complaint", "act": "request", "evidence": "我要投诉"})
        result = await self.graph.ainvoke(
            {"messages": [HumanMessage(content="我要投诉")], "order_id": ORDER, "thread_id": "test",
             "user_id": "demo-user", "turn_id": "turn", "task_id": "task", "intent_version": 2,
             "private_operations": {"old": {"status": "UNKNOWN", "group": "refund"}}},
            {"configurable": {"thread_id": "test"}})
        self.assertFalse(self.java.requests)
        self.assertIn("尚未确认", result["final_answer"])

    async def test_unbound_condition(self):
        self.plan({"kind": "handoff", "act": "request", "evidence": "转人工",
                   "condition": "lookup_failed", "depends_on": 0})
        result = await self.ask("查不到就转人工")
        self.assertFalse(self.java.requests)
        self.assertIn("重试", result["final_answer"])

    async def test_strict_provider_contract_offline(self):
        import httpx
        import json
        from after_sales_agent.graph.interpret import understand
        from after_sales_agent.models import QwenPlusAdapter

        def reply(request):
            body = json.loads(request.content)
            self.assertLess(len(request.content), 7000)
            self.assertFalse(body["enable_thinking"])
            self.assertTrue(body["response_format"]["json_schema"]["strict"])
            self.assertEqual(body["response_format"]["type"], "json_schema")
            answer = {"goals": [{"kind": "handoff", "act": "request", "evidence": "转人工",
                                 "condition": "always", "depends_on": None, "detail": "none"}],
                      "relation": "new", "missing": []}
            return httpx.Response(200, json={"model": "qwen4-max", "id": "offline", "created": 1,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": json.dumps(answer)}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            adapter = QwenPlusAdapter(api_key="offline", base_url="https://example.invalid/v1",
                model="qwen4-max", max_output_tokens=1536, max_retries=0, http_async_client=client)
            result = await understand(adapter, [HumanMessage(content="转人工")])
            self.assertEqual(result.goals[0].kind, "handoff")

    async def test_bound_order_does_not_skip_permission_or_confirmation(self):
        from after_sales_agent.tools.intent import TurnIntent, compile_plan
        for text, kind, detail, steps in (
            ("请给我创建工单", "ticket", "none", ["query_order", "create_ticket"]),
            ("帮我申请退款", "refund", "apply", ["query_order", "query_logistics", "refund_preview"]),
        ):
            goal = dict(kind=kind, act="request", detail=detail, evidence=text)
            intent = TurnIntent(goals=[goal], missing=["target"])
            plan, _ = compile_plan(intent, text, live=True, bound_order=True)
            self.assertEqual([s.tool for s in plan.steps], steps)
            for missing, bound, raw in ((["target"], False, text), (["authorization"], True, text),
                                        (["target", "matter"], True, text), (["target"], True, "另一单" + text),
                                        ([], True, "客服说" + text), ([], True, "我只是问问")):
                plan, _ = compile_plan(TurnIntent(goals=[goal], missing=missing), raw, live=True, bound_order=bound)
                self.assertFalse(plan.steps, raw)

    async def test_service_feedback_does_not_create_ticket(self):
        self.plan({"kind": "general", "act": "mention"})
        result = await self.ask("你们服务太差了")
        self.assertFalse(result["required_business_tools"])
        self.assertFalse(self.java.requests)
