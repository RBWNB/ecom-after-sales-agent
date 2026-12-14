from __future__ import annotations

import unittest
import uuid
from unittest.mock import patch

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from after_sales_agent.graph import build_graph, has_pending_interrupt
from after_sales_agent.models import MockModelAdapter


class FakeResponse:
    def __init__(self, data: dict):
        self.data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.data


class FakeJavaClient:
    ticket_requests: list[dict] = []
    refund_requests: list[dict] = []
    logistics_ok = False

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, path: str, json: dict) -> FakeResponse:
        if path == "/internal/tools/orders/query":
            return FakeResponse({"ok": True, "order_id": "OD20261015001",
                                 "status": "待收货", "item": "无线耳机", "paid_amount": 199})
        if path == "/internal/tools/logistics/query":
            if self.logistics_ok:
                return FakeResponse({"ok": True, "order_id": "OD20261015001",
                                     "status": "运输中断", "stalled_days": 5,
                                     "summary": "物流连续 5 天未更新"})
            return FakeResponse({"ok": False, "message": "暂无物流快照"})
        if path == "/internal/tools/refunds/preview":
            return FakeResponse({"ok": True, "eligible": True,
                                 "reason": "符合模拟退款申请条件",
                                 "draft": {"order_id": "OD20261015001", "item": "无线耳机",
                                           "reason": "物流停滞", "notes": "", "amount": 199,
                                           "amount_read_only": True,
                                           "preview_token": f"preview-{len(self.refund_requests) + 1}"}})
        if path == "/internal/tools/refunds/submit":
            self.refund_requests.append(json)
            return FakeResponse({"ok": True, "simulated": True,
                                 "refund_id": f"RF-TEST-{len(self.refund_requests)}",
                                 "amount": 199, "status": "待处理"})
        if path == "/internal/tools/tickets":
            self.ticket_requests.append(json)
            return FakeResponse({"ok": True, "ticket_id": f"TK-TEST-{len(self.ticket_requests)}",
                                 "status": "待处理", "type": "人工协助"})
        raise AssertionError(f"Unexpected tool path: {path}")


class EmptyRetriever:
    async def search(self, query: str, top_k: int = 3) -> list:
        return []


class HumanHandoffAfterFailedLookupTest(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_handoff_survives_failed_logistics_and_new_turn_gets_new_key(self):
        FakeJavaClient.ticket_requests = []
        graph = build_graph(MockModelAdapter(), MemorySaver(), faq_retriever=EmptyRetriever())
        config = {"configurable": {"thread_id": "same-thread"}, "recursion_limit": 30}

        def graph_input(message: str) -> dict:
            return {"messages": [HumanMessage(content=message)], "events": [],
                    "user_id": "demo-user", "order_id": "OD20261015001",
                    "thread_id": "same-thread", "turn_id": str(uuid.uuid4()),
                    "tool_call_queue": [], "faq_query_required": False, "faq_query": "",
                    "faq_candidates": [], "faq_retrieval_error": "",
                    "faq_support_status": "not_checked", "faq_evidence": [],
                    "unsupported_aspects": [], "business_check_required": False,
                    "required_business_tools": [], "business_check_reason_codes": [],
                    "business_check_status": "not_required", "business_facts": {},
                    "user_requested_human": False, "pending_approval": False,
                    "refund_draft": {}, "approval_decision": {},
                    "final_answer": "", "turn_count": 0}

        with patch("after_sales_agent.graph.workflow.java_client", FakeJavaClient):
            first = await graph.ainvoke(graph_input("请帮我查物流，查不到就转人工"), config=config)
            second = await graph.ainvoke(graph_input("另一个事项，请再次转人工处理"), config=config)

        self.assertEqual(len(FakeJavaClient.ticket_requests), 2)
        self.assertIn("物流查询未完成", FakeJavaClient.ticket_requests[0]["unresolved_issues"])
        self.assertIn("TK-TEST-1", first["final_answer"])
        self.assertIn("核验未能完成", first["final_answer"])
        self.assertNotEqual(FakeJavaClient.ticket_requests[0]["idempotency_key"],
                            FakeJavaClient.ticket_requests[1]["idempotency_key"])
        self.assertIn("TK-TEST-2", second["final_answer"])

    async def test_two_refund_approvals_in_one_thread_use_distinct_keys(self):
        FakeJavaClient.logistics_ok = True
        FakeJavaClient.refund_requests = []
        try:
            graph = build_graph(MockModelAdapter(), MemorySaver(), faq_retriever=EmptyRetriever())
            config = {"configurable": {"thread_id": "refund-thread"}, "recursion_limit": 30}

            def graph_input() -> dict:
                return {"messages": [HumanMessage(content="我要申请退款")], "events": [],
                        "user_id": "demo-user", "order_id": "OD20261015001",
                        "thread_id": "refund-thread", "turn_id": str(uuid.uuid4()),
                        "tool_call_queue": [], "faq_query_required": False, "faq_query": "",
                        "faq_candidates": [], "faq_retrieval_error": "",
                        "faq_support_status": "not_checked", "faq_evidence": [],
                        "unsupported_aspects": [], "business_check_required": False,
                        "required_business_tools": [], "business_check_reason_codes": [],
                        "business_check_status": "not_required", "business_facts": {},
                        "user_requested_human": False, "pending_approval": False,
                        "refund_draft": {}, "approval_decision": {},
                        "final_answer": "", "turn_count": 0}

            with patch("after_sales_agent.graph.workflow.java_client", FakeJavaClient):
                for _ in range(2):
                    await graph.ainvoke(graph_input(), config=config)
                    self.assertTrue(has_pending_interrupt(await graph.aget_state(config)))
                    await graph.ainvoke(Command(resume={"action": "confirm",
                                                       "reason": "物流停滞", "notes": ""}), config=config)

            self.assertEqual(len(FakeJavaClient.refund_requests), 2)
            self.assertNotEqual(FakeJavaClient.refund_requests[0]["idempotency_key"],
                                FakeJavaClient.refund_requests[1]["idempotency_key"])
        finally:
            FakeJavaClient.logistics_ok = False


if __name__ == "__main__":
    unittest.main()
