"""使用隔离的模型、Java 替身验证子图调度和消息归并。"""
from unittest.mock import AsyncMock, patch
from unittest import IsolatedAsyncioTestCase
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from after_sales_agent.graph import build_graph
from after_sales_agent.tools.tool_registry import READ_GOALS
from after_sales_agent.models import MockModelAdapter
from test_conversations import FakeJava, ORDER, Response, EmptyRetriever


@patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
class DomainTests(IsolatedAsyncioTestCase):
    """验证实际编译图经过授权查询，测试替身不代表真实识别能力。"""

    async def test_reads(self):
        java = FakeJava()
        original = java.post
        adapter = MockModelAdapter()
        graph = build_graph(adapter, MemorySaver(), faq_retriever=EmptyRetriever(), business_client_factory=java.client)
        for (kind, detail), (name, label) in READ_GOALS.items():
            async def post(path, payload):
                if path.endswith("/query"):
                    return await original(path, payload)
                self.assertEqual(path, "/internal/tools/read/" + name)
                return Response({"ok": True, "summary": label})
            java.post = post
            adapter.plan = AsyncMock(return_value={"goals": [{"kind": kind, "detail": detail, "act": "query"}]})
            result = await graph.ainvoke(dict(messages=[HumanMessage(content=label)], intent_version=2,
                graph_version=2, user_id="demo-user", thread_id=name, turn_id=name, task_id=name, order_id=ORDER),
                {"recursion_limit": 14, "configurable": {"thread_id": name}})
            self.assertIn(label, result["final_answer"])
            self.assertEqual([e["tool"] for e in result["events"] if e["type"] == "tool_result"], ["query_order", name])
            adapter.plan.assert_awaited_once()

    async def test_knowledge_and_version_pin(self):
        from after_sales_agent.tools.intent import graph_version
        from unittest.mock import patch
        with patch.dict("os.environ", DOMAIN_SUBGRAPHS_ENABLED="false"):
            self.assertEqual(graph_version({}, False, 2), 1)
            self.assertEqual(graph_version({"graph_version": 2}, True, 2), 2)
        self.assertEqual(graph_version({}, True, 2), 1)
        with self.assertRaises(ValueError):
            graph_version({"graph_version": 3}, True, 2)
        adapter = MockModelAdapter()
        adapter.plan = AsyncMock(return_value={"goals": [{"kind": "knowledge", "act": "query"}]})
        graph = build_graph(adapter, MemorySaver(), faq_retriever=EmptyRetriever())
        self.assertTrue({"refund_domain", "ticket_domain", "order_domain", "address_domain",
                         "knowledge_domain"} <= set(dict(graph.get_subgraphs())))
        result = await graph.ainvoke(dict(messages=[HumanMessage(content="退款政策")], intent_version=2,
            graph_version=2, user_id="demo-user", thread_id="faq", turn_id="faq", task_id="faq", order_id=ORDER),
            {"recursion_limit": 15, "configurable": {"thread_id": "faq"}})
        self.assertTrue(result["final_answer"])
        adapter.plan.assert_awaited_once()

    async def test_restart_approval_without_replanning(self):
        from tempfile import TemporaryDirectory
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        from langgraph.types import Command
        from unittest.mock import patch
        handoff = patch("after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock)
        handoff.start().return_value = {}
        self.addCleanup(handoff.stop)
        java = FakeJava()
        adapter = MockModelAdapter()
        adapter.plan = AsyncMock(return_value={"goals": [
            {"kind": "refund", "act": "request", "detail": "apply", "evidence": "我要退款"},
            {"kind": "complaint", "act": "request", "evidence": "投诉"}]})
        cfg = {"configurable": {"thread_id": "restart"}}
        with TemporaryDirectory() as root:
            path = root + "/graph.sqlite"
            async with AsyncSqliteSaver.from_conn_string(path) as saver:
                graph = build_graph(adapter, saver, faq_retriever=EmptyRetriever(), business_client_factory=java.client)
                result = await graph.ainvoke(dict(messages=[HumanMessage(content="我要退款并投诉")],
                    graph_version=2, intent_version=2, user_id="demo-user", thread_id="restart",
                    turn_id="first", task_id="first", order_id=ORDER), cfg)
                self.assertTrue(result["__interrupt__"])
                self.assertFalse(java.refunds or java.matters)
            with patch.dict("os.environ", UNIFIED_INTENT_ENABLED="false", DOMAIN_SUBGRAPHS_ENABLED="false"):
                async with AsyncSqliteSaver.from_conn_string(path) as saver:
                    graph = build_graph(adapter, saver, faq_retriever=EmptyRetriever(), business_client_factory=java.client)
                    result = await graph.ainvoke(Command(resume={"action": "confirm"}), cfg)
                    self.assertEqual(result["graph_version"], 2)
                    self.assertEqual((len(java.refunds), len(java.matters)), (1, 1))
                    adapter.plan.assert_awaited_once()

    async def test_mixed_read_partial_failure_and_duplicate_goal(self):
        java = FakeJava()
        original = java.post
        async def post(path, payload):
            if path.endswith("query_ticket_status"):
                return Response({"ok": False, "message": "工单查询暂不可用"})
            if path.endswith("query_refund_status"):
                return Response({"ok": True, "summary": "模拟退款待审核"})
            return await original(path, payload)
        java.post = post
        adapter = MockModelAdapter()
        adapter.plan = AsyncMock(return_value={"goals": [
            {"kind": k, "act": "query", "detail": "status"} for k in ("ticket", "refund", "ticket")]})
        graph = build_graph(adapter, MemorySaver(), faq_retriever=EmptyRetriever(), business_client_factory=java.client)
        result = await graph.ainvoke(dict(messages=[HumanMessage(content="查看工单和退款")], intent_version=2,
            graph_version=2, user_id="demo-user", thread_id="multi", turn_id="multi", task_id="multi", order_id=ORDER),
            {"configurable": {"thread_id": "multi"}})
        self.assertEqual(len(result["task_plan"]["steps"]), 3)
        self.assertIn("模拟退款待审核", result["final_answer"])
        self.assertIn("工单查询暂不可用", result["final_answer"])
