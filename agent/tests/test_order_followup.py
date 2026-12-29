"""通过内存图、临时会话库与 Java 替身验证订单回访，不调用真实模型。"""
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.graph import build_graph
from after_sales_agent.graph.followup import request_scope
from after_sales_agent.memory.episodes import extract_issue
from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.models import MockModelAdapter
from after_sales_agent.tools.execution import storefront_chat
from test_conversations import FakeJava, Response


class OrderFollowupTest(unittest.IsolatedAsyncioTestCase):
    """仅用合成状态检查跨会话只读范围与原授权隔离。"""

    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, AFTER_SALES_AUTH_MODE="sa-token"))
        self.addCleanup(storefront_chat.reset, storefront_chat.set(True))
        self.now = datetime.now(timezone.utc)
        self.store = SessionStore(":memory:", clock=lambda: self.now)
        await self.store.initialize()
        self.addAsyncCleanup(self.store.close)
        self.java = FakeJava()
        self.data = dict(ok=True, tickets=[], refunds=[])
        self.java.post = AsyncMock(return_value=Response(self.data))
        self.model = MockModelAdapter()
        self.model.plan = AsyncMock()
        self.graph = build_graph(self.model, MemorySaver(), session_store=self.store,
                                 business_client_factory=self.java.client)
        self.state = dict(user_id="u", order_id="o", thread_id="new",
                          graph_version=2, intent_version=2, semantic_version=5)

    async def ask(self, query):
        result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=query)],
            planning_query=query, turn_id=query, task_id=query, execution_budget={}, final_answer=""),
            {"configurable": {"thread_id": "new"}})
        self.model.plan.assert_not_awaited()
        self.assertFalse(result.get("ticket_read_scope"))
        self.assertFalse(result.get("semantic_grants"))
        self.java.post.assert_awaited_with("/internal/tools/read/query_order_followup",
            {"user_id": "u", "order_id": "o", "agent_thread_id": "new"})
        return result["final_answer"]

    async def test_selection_rechecks_status_without_grant(self):
        self.data.update(tickets=[dict(ref="TK1", status="PROCESSING")],
                         refunds=[dict(ref="RF1", status="NEEDS_INFO")])
        answer = await self.ask("上次那件事怎么样了？")
        self.assertIn("TK1", answer)
        self.assertIn("RF1", answer)
        self.data["tickets"][0]["status"] = "RESOLVED"
        self.assertIn("已解决", await self.ask("TK1"))
        self.assertIn("待补充资料", await self.ask("之前的退款怎么样了"))
        self.assertEqual(self.java.post.await_count, 3)

    async def test_empty_failure_and_invalid_receipt(self):
        self.assertIn("没有匹配", await self.ask("上次工单呢"))
        self.data.clear()
        self.data.update(ok=False)
        self.assertIn("无法核实", await self.ask("上次退款呢"))
        self.data.update(ok=True, refunds=[dict(ref="用户原文", status="APPROVED")], tickets=[])
        self.assertIn("无法核实", await self.ask("上次的退款怎么样了"))

    async def test_episode_is_scoped_and_expires(self):
        for thread, owner, order, issue in (("old", "u", "o", "我的蓝牙耳机左耳没有声音"),
                ("other", "v", "o", "右耳无声"), ("another", "u", "p", "开不了机")):
            await self.store.create_session(thread_id=thread, owner_id=owner, order_id=order)
            await self.store.append_events(thread, [
                dict(event_id="a", type="user_message", content=issue),
                dict(event_id="b", type="assistant_message", content="恢复出厂设置了"),
                dict(event_id="c", type="user_message", content="我已经重新配对了，还是不行")])
        answer = await self.ask("我的耳机还是不行，怎么办？")
        self.assertIn("左耳没有声音", answer)
        self.assertIn("重新配对", answer)
        self.assertNotIn("恢复出厂", answer)
        self.now += timedelta(days=30)
        self.assertIsNone(await self.store.previous_issue(user_id="u", order_id="o", agent_thread_id="new"))

    def test_no_inferred_attempt_or_grant(self):
        for text in ("我没试过重启", "如果重启了呢？", "已经好了", "右耳无声"):
            self.assertIsNone(extract_issue(["左耳无声", text]))
        for text in ("上次退款怎么样了，帮我投诉", "不要查之前的退款", "我要退款", "确认", "还是不行，帮我申请退款"):
            self.assertIsNone(request_scope(dict(self.state, messages=[HumanMessage(content=text)]), text))
        text = "之前退款呢"
        for extra in (dict(prior_question={"kind": "ticket_matter"}), dict(order_id=None),
                      dict(private_operations={"op": {"status": "UNKNOWN"}})):
            self.assertIsNone(request_scope(dict(self.state, messages=[HumanMessage(content=text)], **extra), text))
