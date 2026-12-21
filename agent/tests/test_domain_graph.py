"""使用隔离的模型、Java 替身验证子图调度和消息归并。"""
from unittest.mock import AsyncMock
from unittest import IsolatedAsyncioTestCase
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from after_sales_agent.graph import build_graph
from after_sales_agent.tools.tool_registry import READ_GOALS
from after_sales_agent.models import MockModelAdapter
from test_conversations import FakeJava, ORDER, Response, EmptyRetriever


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
