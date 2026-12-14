"""Synthetic receipts exercise publication without Java or model network calls."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.rag.faq.publication import guard_policy_answer
from after_sales_agent.graph import build_graph, deterministic_answer
from after_sales_agent.models import MockModelAdapter, ModelResult
from test_conversations import EmptyRetriever, FakeJava
from test_faq_publication import CITATION, QUOTE, answer_delta


UNOBSERVED = "您可在「我的工单」中查看进度，下一步将联系物流并在24小时内处理。"


class UnsafeTicketAdapter(MockModelAdapter):
    """仅测试用：模型答复故意附加未实现入口和处理承诺，记录实际调用次数。"""

    def __init__(self):
        self.answer_calls = 0

    async def invoke(self, messages, tools):
        self.answer_calls += 1
        return ModelResult(AIMessage(content=UNOBSERVED), self.provider, self.model,
                           self.capabilities, {}, "stop")


def receipt_state(*, ticket=None, other_results=(), before_current=False):
    ticket = {"ok": True, "ticket_id": "TK-SYNTHETIC", "status": "待处理"} if ticket is None else ticket
    receipt = ToolMessage(content=json.dumps(ticket), name="create_ticket", tool_call_id="ticket-one")
    messages = [HumanMessage(content="请转人工并创建工单"), receipt]
    if before_current:
        messages.append(HumanMessage(content="现在只问政策"))
    for name, result in other_results:
        messages.append(ToolMessage(content=json.dumps(result), name=name, tool_call_id=name))
    return {"messages": messages, "business_facts": {}, "faq_query_required": False}


class TicketPublicationTests(unittest.IsolatedAsyncioTestCase):
    """核对成功工单只发布本轮权威回执，未知、失败及历史回执不冒充成功。"""

    async def test_successful_graph_receipt_skips_answer_model_and_keeps_observed_status(self):
        adapter, java = UnsafeTicketAdapter(), FakeJava()
        graph = build_graph(adapter, MemorySaver(), faq_retriever=EmptyRetriever())
        config = {"configurable": {"thread_id": "ticket-publication"}, "recursion_limit": 60}
        with patch("after_sales_agent.graph.workflow.java_client", new=java.client):
            result = await graph.ainvoke({"messages": [HumanMessage(content="请转人工并创建工单")],
                "user_id": "demo-user", "order_id": "OD20261015001", "thread_id": "ticket-publication",
                "turn_id": "one", "task_id": "one", "final_answer": "", "turn_count": 0}, config)
        self.assertEqual(adapter.answer_calls, 0)
        self.assertEqual(java.count("/tickets"), 1)
        self.assertIn("TK-1", result["final_answer"])
        self.assertIn("待处理", result["final_answer"])
        self.assertIn("坐席待受理", result["final_answer"])
        self.assertNotIn(UNOBSERVED, str(result))
        self.assertFalse(any(event["type"] == "model_step" for event in result["events"]))

    async def test_final_gate_replaces_unobserved_prose_and_composes_only_admitted_policy(self):
        async def valid(_):
            return True
        state = receipt_state()
        summary = deterministic_answer(state)
        for policy in (False, True):
            with self.subTest(policy=policy):
                delta = (answer_delta(UNOBSERVED) if policy else
                         answer_delta(UNOBSERVED, citations=[], status="not_checked"))
                result = await guard_policy_answer(state, delta, valid, summary)
                self.assertNotIn(UNOBSERVED, str(result))
                self.assertIn("TK-SYNTHETIC", result["final_answer"])
                self.assertIn("坐席待受理", result["final_answer"])
                self.assertEqual(result["messages"][0].content, result["final_answer"])
                self.assertEqual(result["events"][0]["content"], result["final_answer"])
                self.assertEqual(result["events"][0]["citations"], [CITATION] if policy else [])
                if policy:
                    self.assertIn(f"《{CITATION['title']}》：“{QUOTE}”", result["final_answer"])

    async def test_deleted_policy_keeps_ticket_receipt_and_query_gap(self):
        async def deleted(_):
            return False
        state = receipt_state(other_results=[("query_logistics", {"ok": False, "message": "测试查询失败"})])
        summary = deterministic_answer(state)
        result = await guard_policy_answer(state, answer_delta(UNOBSERVED), deleted, summary)
        self.assertIn("TK-SYNTHETIC", result["final_answer"])
        self.assertIn("坐席待受理", result["final_answer"])
        self.assertIn("物流核验未能完成", result["final_answer"])
        self.assertNotIn(QUOTE, result["final_answer"])
        self.assertNotIn(UNOBSERVED, result["final_answer"])
        self.assertEqual(result["events"][0]["citations"], [])

    async def test_history_failure_or_unknown_never_select_success_publication(self):
        cases = [
            receipt_state(before_current=True),
            receipt_state(ticket={"ok": False, "ticket_id": "TK-FORGED"}),
            receipt_state(ticket={"ok": True}),
            receipt_state(ticket={"ok": False, "outcome_unknown": True}),
            receipt_state(other_results=[("submit_refund", {"ok": False, "outcome_unknown": True})]),
            {**receipt_state(), "task_status": "UNKNOWN"},
            {**receipt_state(), "private_operations": {"one": {"status": "UNKNOWN"}}},
            {**receipt_state(), "private_operations": {"one": {"status": "IN_FLIGHT"}}},
        ]
        for state in cases:
            with self.subTest(state=state):
                delta = answer_delta("既有保护消息", citations=[], status="not_checked")
                result = await guard_policy_answer(state, delta, None, deterministic_answer(state))
                self.assertEqual(result["final_answer"], "既有保护消息")

    async def test_agent_node_replays_receipt_without_plan_tools_or_provider_and_keeps_unknown_first(self):
        adapter = UnsafeTicketAdapter()
        graph = build_graph(adapter, MemorySaver(), faq_retriever=EmptyRetriever())
        base = {**receipt_state(), "business_check_status": "completed", "tool_call_queue": [],
                "turn_count": 1, "final_answer": UNOBSERVED}
        base["messages"].append(AIMessage(content=UNOBSERVED))
        with patch("after_sales_agent.graph.workflow.java_client", side_effect=AssertionError("No Java call permitted")):
            delta = await graph.nodes["agent"].bound.ainvoke(base)
            unknown = {**receipt_state(other_results=[("submit_refund", {
                "ok": False, "outcome_unknown": True})]), "business_check_status": "completed"}
            stopped = await graph.nodes["agent"].bound.ainvoke(unknown)
            for protection in ({"task_status": "UNKNOWN"}, {"task_status": "WRITE_OUTCOME_UNKNOWN"},
                               {"private_operations": {"one": {"status": "UNKNOWN"}}},
                               {"private_operations": {"one": {"status": "IN_FLIGHT"}}}):
                with self.subTest(protection=protection):
                    protected = await graph.nodes["agent"].bound.ainvoke({**base, **protection})
                    self.assertIn("结果尚未确认", protected["final_answer"])
                    self.assertNotIn("TK-SYNTHETIC", protected["final_answer"])
                    self.assertFalse(any(event["type"] == "model_step" for event in protected["events"]))
        self.assertEqual(adapter.answer_calls, 0)
        self.assertIn("TK-SYNTHETIC", delta["final_answer"])
        self.assertNotIn(UNOBSERVED, str(delta))
        self.assertEqual(base["final_answer"], UNOBSERVED)
        self.assertEqual(base["messages"][-1].content, UNOBSERVED)
        self.assertIn("结果尚未确认", stopped["final_answer"])
        self.assertNotIn("TK-SYNTHETIC", stopped["final_answer"])
        self.assertFalse(any(event["type"] == "model_step" for event in delta["events"] + stopped["events"]))

    def test_receipt_keeps_authority_status_and_does_not_invent_a_missing_status(self):
        for status in ("待处理", "处理中", "已处理", None):
            with self.subTest(status=status):
                ticket = {"ok": True, "ticket_id": "TK-SYNTHETIC"}
                if status is not None:
                    ticket["status"] = status
                content = deterministic_answer(receipt_state(ticket=ticket))
                self.assertIn(status if status is not None else "状态未返回", content)
                self.assertEqual("坐席待受理" in content, status == "待处理")
