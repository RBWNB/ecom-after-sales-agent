"""Application-service integration against a real, isolated SQLite checkpoint file."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from after_sales_agent.memory.conversations import Conversations
from after_sales_agent.graph import AgentState, build_graph
from after_sales_agent.graph.events import stream_graph
from after_sales_agent.models import MockModelAdapter
from after_sales_agent.tools.planning import PlanStep, TaskPlan
from after_sales_agent.memory.retention import RetentionWorker
from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.memory.state_contracts import OwnershipDenied, SessionBusy, SessionNotFound, VersionConflict


OWNER = "demo-user"
ORDER = "OD20261015001"


class EmptyRetriever:
    """测试专用空检索器，避免会话流程测试访问知识库或供应商。"""
    async def search(self, query, top_k=3):
        return []


class Response:
    """测试专用HTTP响应替身，返回隔离的合成Java结果。"""
    def __init__(self, result):
        self.result = result

    def raise_for_status(self):
        return None

    def json(self):
        return deepcopy(self.result)


class FakeJava:
    """Records only test payloads; a lost response can follow a simulated commit."""

    def __init__(self):
        self.requests: list[tuple[str, dict]] = []
        self.refunds: list[dict] = []
        self.refund_receipt_id: str | None = None
        self.tokens: set[str] = set()
        self.preview_reads: list[dict] = []
        self.submit_timeout = False
        self.preview_eligible = True
        self.preview_valid = True
        self.cancel_timeout = False
        self.matters: dict[str, dict] = {}

    def client(self, *args, **kwargs):
        fake = self

        class Client:
            """测试专用异步客户端，将请求交给本地FakeJava而不访问网络。"""
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, path, json):
                return await fake.post(path, json)

        return Client()

    async def post(self, path, payload):
        self.requests.append((path, deepcopy(payload)))
        if path == "/internal/tools/orders/query":
            return Response({"ok": True, "order_id": ORDER, "status": "待收货", "item": "无线耳机",
                             "paid_amount": 199, "paid_at": "2026-10-10T10:20:00+08:00"})
        if path == "/internal/tools/logistics/query":
            return Response({"ok": True, "order_id": ORDER, "status": "STALLED", "stalled_days": 5, "summary": "物流连续5天未更新"})
        if path == "/internal/tools/refunds/preview":
            if not self.preview_eligible:
                return Response({"ok": True, "eligible": False, "reason": "模拟预检不合格"})
            token = f"private-preview-{len(self.tokens) + 1}"
            self.tokens.add(token)
            return Response({"ok": True, "eligible": True, "reason": "符合模拟退款条件", "draft": {
                "order_id": ORDER, "item": "无线耳机", "reason": "物流长时间未更新", "notes": "",
                "amount": 199, "amount_read_only": True, "preview_token": token,
            }})
        if path == "/internal/tools/refunds/submit":
            self.refunds.append(deepcopy(payload))
            if self.submit_timeout:
                raise httpx.ReadTimeout("simulated response lost", request=httpx.Request("POST", "http://fake/refunds"))
            return Response({"ok": True, "simulated": True, "refund_id": self.refund_receipt_id or f"RF-{len(self.refunds)}",
                             "amount": 199, "status": "待处理"})
        if path == "/internal/tools/refunds/cancel":
            if self.cancel_timeout:
                raise httpx.ReadTimeout("simulated cancellation response lost", request=httpx.Request("POST", "http://fake/refunds/cancel"))
            return Response({"ok": True, "preview_id": "preview-fixture", "cancelled": self.preview_valid,
                             "preview_status": "CANCELLED" if self.preview_valid else "EXPIRED"})
        if path == "/internal/tools/tickets/context":
            return Response({"ok": True, "matters": [item for item in self.matters.values()
                             if item["thread_id"] == payload["agent_thread_id"]]})
        if path == "/internal/tools/tickets":
            matter_id = payload["matter_id"]
            previous = self.matters.get(matter_id)
            kind = "created" if previous is None else "follow_up" if previous["status"] == "已处理" else "reused"
            ticket_id = previous["ticket_id"] if kind == "reused" else f"TK-{self.count('/tickets')}"
            self.matters[matter_id] = {"matter_id": matter_id, "ticket_id": ticket_id, "status": "待处理",
                                       "order_id": payload.get("order_id"), "thread_id": payload["agent_thread_id"]}
            result = {"ok": True, "ticket_id": ticket_id, "status": "待处理", "type": payload["issue_type"],
                      "result_kind": kind, "matter_id": matter_id}
            if kind == "follow_up":
                result["previous_ticket_id"] = previous["ticket_id"]
            return Response(result)
        raise AssertionError(f"Unexpected fake Java path: {path}")

    async def preview_status(self, payload):
        self.preview_reads.append(deepcopy(payload))
        if payload["preview_token"] not in self.tokens:
            raise AssertionError("A private preview token was not preserved")
        return {"valid": self.preview_valid, "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()}

    def count(self, suffix):
        return sum(path.endswith(suffix) for path, _ in self.requests)


class ConversationsIntegrationTest(unittest.IsolatedAsyncioTestCase):
    """用独立临时SQLite验证公开历史、审批与恢复；模型和Java均为测试替身。"""
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "checkpoint.sqlite"
        self.now = datetime(2026, 10, 29, 12, tzinfo=timezone.utc)
        self.java = FakeJava()
        self.patch = patch("after_sales_agent.graph.workflow.java_client", new=self.java.client)
        self.patch.start()
        self.store = None
        self.saver_context = None
        self.service = None
        # 原有会话夹具覆盖旧版规划及历史 checkpoint 回退，默认入口另行验证。
        legacy = patch.dict("os.environ", UNIFIED_INTENT_ENABLED="false", RECEPTION_INTENT_ENABLED="false",
                            ACTION_INTENT_ENABLED="false", SEMANTIC_AUTHORIZATION_ENABLED="false")
        legacy.start()
        self.addCleanup(legacy.stop)
        await self.open()

    async def asyncTearDown(self):
        await self.close()
        self.patch.stop()
        self.directory.cleanup()

    async def open(self):
        self.store = SessionStore(self.path, clock=lambda: self.now)
        await self.store.initialize()
        self.saver_context = AsyncSqliteSaver.from_conn_string(str(self.path))
        self.saver = await self.saver_context.__aenter__()
        self.graph = build_graph(MockModelAdapter(), self.saver, faq_retriever=EmptyRetriever(), session_store=self.store)
        self.service = Conversations(self.store, self.graph, preview_status=self.java.preview_status)
        # A real saver holds its lock while alist yields: initialization must
        # release that generator before asking graph.aget_state for each thread.
        await asyncio.wait_for(self.service.initialize(self.saver), timeout=3)

    async def close(self):
        if self.service is not None:
            await self.service.close()
            self.service = None
        if self.saver_context is not None:
            await self.saver_context.__aexit__(None, None, None)
            self.saver_context = None
        if self.store is not None:
            await self.store.close()
            self.store = None

    async def drain(self, stream):
        async def collect():
            events = [event async for event in stream]
            # Wait for the producer's final cleanup, in addition to its final
            # queued event, before making the next simulated user request.
            jobs = list(self.service.jobs.values())
            if jobs:
                await asyncio.gather(*jobs)
            return events

        return await asyncio.wait_for(collect(), timeout=5)

    async def create(self):
        return (await self.service.create(OWNER, ORDER))["thread_id"]

    async def chat(self, thread, message="我要申请退款", **kwargs):
        return await self.drain(await self.service.chat(message=message, thread_id=thread, owner=OWNER, order=ORDER, **kwargs))

    async def detail(self, thread):
        return await self.service.detail(thread, OWNER, ORDER)

    def assert_public(self, value):
        encoded = json.dumps(value, ensure_ascii=False)
        self.assertNotIn("preview_token", encoded)
        self.assertNotIn("idempotency_key", encoded)
        self.assertNotIn("private-preview-", encoded)

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_order_followup_after_restart(self):
        from after_sales_agent.tools.execution import storefront_chat
        self.addCleanup(storefront_chat.reset, storefront_chat.set(True))
        original = await self.create()
        await self.chat(original, "我的耳机左耳没有声音，我已经重新配对了")
        await self.close()
        await self.open()
        fresh = await self.create()
        self.assertNotEqual(original, fresh)
        with patch.object(self.java, "post", AsyncMock(return_value=Response(
                dict(ok=True, refunds=[], tickets=[])))) as read:
            events = await self.chat(fresh, "还是不行")
            read.assert_awaited_once_with("/internal/tools/read/query_order_followup",
                dict(user_id=OWNER, order_id=ORDER, agent_thread_id=fresh))
        reply, = [e["content"] for e in events if e["type"] == "assistant_message"]
        self.assertIn("左耳没有声音", reply)
        self.assertIn("重新配对", reply)
        self.assert_public(await self.detail(fresh))
        self.assertEqual(await self.store.list_operations(fresh), [])

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", SERVICE_CHAT_ENABLED="true")
    async def test_service_chat_reentry_and_busy_sessions(self):
        from after_sales_agent.graph.service_chat import REPLIES
        thread = await self.create()
        with patch.object(self.service, "handoffs", AsyncMock()) as human:
            human.request.return_value = {"status": "ACTIVE"}
            with self.assertRaises(SessionBusy):
                await self.chat(thread, "你好")
        first = await self.chat(thread, "你好")
        replies = [event["content"] for event in first if event["type"] == "assistant_message"]
        self.assertEqual(len(replies), 1)
        self.assertIn(replies[0], REPLIES["greet"])
        self.assertFalse(self.java.requests)
        await self.chat(thread, "查询物流")
        self.assertEqual(self.java.count("/logistics/query"), 1)
        last = await self.chat(thread, "谢谢")
        self.assertEqual(len(self.java.requests), 2)
        self.assertIn(next(e["content"] for e in last if e["type"] == "assistant_message"), REPLIES["thanks"])
        await self.chat(thread, "我要申请退款")
        self.assertTrue((await self.detail(thread))["approval"])
        with self.assertRaises(SessionBusy):
            await self.chat(thread, "你好")
        self.assertFalse(self.java.refunds)

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", SERVICE_CHAT_ENABLED="true", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_chat_interjection_preserves_bound_question_across_restart(self):
        from test_actions import goal
        thread = await self.create()
        config = self.service.config(thread)
        proposal = dict(relation="new", goals=[goal("COMPLAINT_RECEPTION_UNCLEAR", evidence="我要投诉")])
        with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=proposal):
            await self.chat(thread, "我要投诉")
        original = await self.detail(thread)
        question = original["question"]["question_id"]
        binding = dict(question_id=question, version=original["session"]["state_version"])
        await self.close()
        await self.open()
        with patch.dict("os.environ", SERVICE_CHAT_ENABLED="false"):
            await self.chat(thread, "谢谢", **binding)
            current = await self.detail(thread)
            self.assertEqual(current["question"]["question_id"], question)
            state = (await self.graph.aget_state(config)).values
            self.assertEqual(state["turn_intent"]["chat_kind"], "thanks")
            self.assertFalse(self.java.requests or state["semantic_grants"])
            with self.assertRaises(VersionConflict):
                await self.chat(thread, "只登记", **binding)
            binding["version"] = current["session"]["state_version"]
            only = dict(relation="continue", goals=[goal("COMPLAINT_ONLY", source="bound_reply", evidence="只登记")])
            with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=only):
                await self.chat(thread, "只登记", **binding)
            self.assertEqual(self.java.count("/tickets"), 1)
            await self.chat(thread, "谢谢")
            self.assertNotIn("chat_kind", (await self.graph.aget_state(config)).values["turn_intent"])

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", SERVICE_CHAT_ENABLED="true")
    async def test_declined_application_cannot_leave_a_confirmable_draft(self):
        from test_actions import goal
        thread = await self.create()
        text = "帮我问问能退吗，先不要申请"
        proposal = dict(relation="new", goals=[goal(action, evidence=text)
                                              for action in ("REFUND_ELIGIBILITY", "REFUND_DECLINE")])
        with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=proposal):
            await self.chat(thread, text)
        current = await self.detail(thread)
        self.assertFalse(current["approval"])
        self.assert_public(current)
        self.assertEqual(self.java.count("/refunds/preview"), 1)
        self.assertFalse(self.java.count("/refunds/cancel") or self.java.refunds)
        await self.chat(thread, "谢谢")
        self.assertIsNone((await self.detail(thread))["approval"])
        await self.chat(thread, "我要申请退款")
        self.assertTrue((await self.detail(thread))["approval"])
        self.assertEqual(self.java.count("/refunds/preview"), 2)
        self.assertFalse(self.java.refunds)

    async def test_default_routes_ticket_and_refund_to_distinct_steps(self):
        import os
        with patch.dict(os.environ):
            os.environ.pop("UNIFIED_INTENT_ENABLED", None)
            os.environ.pop("DOMAIN_SUBGRAPHS_ENABLED", None)
            os.environ.pop("RECEPTION_INTENT_ENABLED", None)
            for text, last in (("请给我创建工单", "create_ticket"), ("帮我申请退款", "refund_preview")):
                thread = await self.create()
                await self.chat(thread, text)
                state = (await self.graph.aget_state(self.service.config(thread))).values
                self.assertEqual((state["intent_version"], state["graph_version"]), (2, 2))
                self.assertEqual(state["semantic_version"], 5)
                self.assertEqual(state["task_plan"]["steps"][-1]["tool"], last)
                self.assertTrue(state["semantic_grants"])
            self.assertEqual(len(self.java.matters), 1)
            self.assertTrue(state["pending_approval"])
            self.assertFalse(self.java.refunds)

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                SEMANTIC_AUTHORIZATION_ENABLED="true")
    async def test_semantic_duplicate_confirmation(self):
        await self.test_create_refund_history_stable_approval_confirm_once_and_duplicate_rejected()

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                SEMANTIC_AUTHORIZATION_ENABLED="true")
    async def test_semantic_expired_preview(self):
        await self.test_expired_preview_can_be_cancelled_without_submit()

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                SEMANTIC_AUTHORIZATION_ENABLED="true")
    async def test_semantic_unknown(self):
        await self.test_unknown_write_survives_restart_and_new_turn_cannot_reissue_preview_or_key()

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                ACTION_INTENT_ENABLED="true", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_action_reply_once_across_restart(self):
        from unittest.mock import AsyncMock
        from after_sales_agent.tools.actions import ActionIntent
        from test_actions import goal
        thread = await self.create()
        question = ActionIntent(relation="new", goals=[goal("HANDOFF_UNCLEAR", evidence="有人吗")])
        answer = ActionIntent(relation="continue", goals=[goal("HANDOFF_NOW", evidence="好", source="bound_reply")])
        with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=question):
            await self.chat(thread, "有人吗")
        before = await self.detail(thread)
        binding = dict(question_id=before["question"]["question_id"], version=before["session"]["state_version"])
        self.assertFalse(self.java.matters)
        await self.close()
        await self.open()
        with patch.dict("os.environ", RECEPTION_INTENT_ENABLED="true", ACTION_INTENT_ENABLED="false"), \
             patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=answer), \
             patch("after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock, return_value={}):
            with self.assertRaises(VersionConflict):
                await self.chat(thread, "好", **dict(binding, question_id="stale"))
            await self.chat(thread, "好", **binding)
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual(state["semantic_version"], 4)
            self.assertEqual(len(self.java.matters), 1)
            with self.assertRaises(VersionConflict):
                await self.chat(thread, "好", **binding)
            self.assertEqual(self.java.count("/tickets"), 1)
            self.assertNotIn("semantic_grants", str(await self.detail(thread)))

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_reception_reply_once_after_restart(self):
        from unittest.mock import AsyncMock
        from after_sales_agent.tools.reception import ReceptionIntent
        from test_actions import goal
        thread = await self.create()
        text = "我要投诉，接不接人我没决定"
        unsure = ReceptionIntent(relation="new", goals=[goal("COMPLAINT_RECEPTION_UNCLEAR", evidence=text)])
        only = ReceptionIntent(relation="continue", goals=[
            goal("COMPLAINT_ONLY", source="bound_reply", evidence="只登记")])
        with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=unsure):
            await self.chat(thread, text)
        before = await self.detail(thread)
        binding = dict(question_id=before["question"]["question_id"], version=before["session"]["state_version"])
        self.assertFalse(self.java.matters)
        await self.close()
        await self.open()
        with patch.dict("os.environ", RECEPTION_INTENT_ENABLED="false"), \
             patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=only):
            with self.assertRaises(VersionConflict):
                await self.chat(thread, "只登记", **dict(binding, question_id="stale"))
            await self.chat(thread, "只登记", **binding)
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual(state["semantic_version"], 5)
            requests = [body for path, body in self.java.requests if path.endswith("/tickets")]
            self.assertEqual([r["reception"] for r in requests], ["REGISTER_ONLY"])
            self.assertEqual(requests[0]["customer_goal"], text)
            with self.assertRaises(VersionConflict):
                await self.chat(thread, "只登记", **binding)
            self.assertEqual(self.java.count("/tickets"), 1)

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_ticket_read_requires_scoped_choice(self):
        from unittest.mock import AsyncMock
        from after_sales_agent.tools.reception import ReceptionIntent
        from test_actions import goal
        original = self.java.post

        async def post(path, payload):
            if path.endswith("query_ticket_status"):
                return Response(dict(ok=True, summary="工单处理中"))
            return await original(path, payload)

        self.java.post = post
        for mode in ("decline", "new", "same"):
            thread = await self.create()
            check = "原单进度"
            text = "别再开一张了" if mode == "decline" else "开个单，顺便查物流"
            query = ReceptionIntent(relation="new", goals=[goal("TICKET_STATUS", evidence=check)])
            # 故意注入错误正向预测，验证真实组图在许可签发前就停止。
            goals = [goal("TICKET_CREATE", evidence=text)]
            if mode != "decline":
                goals.append(goal("LOGISTICS", evidence=text))
            proposal = ReceptionIntent(relation="new", goals=goals)
            with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, side_effect=[query, proposal]):
                await self.chat(thread, check)
                await self.chat(thread, text)
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertFalse(state["semantic_grants"])
            self.assertEqual(state["pending_question"]["kind"], "ticket_matter")
            self.assertEqual(state["required_business_tools"], [] if mode == "decline" else ["query_order", "query_logistics"])
            detail = await self.detail(thread)
            binding = dict(question_id=detail["question"]["question_id"], version=detail["session"]["state_version"])
            before = self.java.count("/tickets")
            reply = {"decline": "不办理", "new": "另开一张", "same": "继续原单"}[mode]
            choice = (goal("TICKET_DECLINE", evidence=reply) if mode == "decline" else
                      goal("TICKET_CREATE", source="bound_reply", matter_relation=mode, evidence=reply))
            with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock,
                              return_value=ReceptionIntent(relation="continue", goals=[choice])), patch(
                    "after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock, return_value={}):
                with self.assertRaises(VersionConflict):
                    await self.chat(thread, reply, **dict(binding, question_id="stale"))
                await self.chat(thread, reply, **binding)
                with self.assertRaises(VersionConflict):
                    await self.chat(thread, reply, **binding)
            # same 没有本会话 Java 候选时只能再询问，不能创建。
            self.assertEqual(self.java.count("/tickets"), before + int(mode == "new"))

    @patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                RECEPTION_INTENT_ENABLED="true", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_direct_order_and_handoff_coverage(self):
        from unittest.mock import AsyncMock
        from after_sales_agent.tools.reception import ReceptionIntent
        from test_actions import goal
        for target in ("current_order", "other"):
            thread = await self.create()
            text = "先不投诉，看看我付了多少，再接真人"
            intent = ReceptionIntent(relation="change", goals=[
                goal("COMPLAINT_DECLINE", evidence=text), goal("ORDER", evidence=text, target=target),
                goal("HANDOFF_NOW", evidence=text)])
            with patch.object(MockModelAdapter, "plan", new_callable=AsyncMock, return_value=intent), patch(
                    "after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock,
                    return_value={"status": "WAITING"}):
                await self.chat(thread, text)
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual([s["tool"] for s in state["task_plan"]["steps"]], ["query_order", "create_ticket"])
            direct = target == "current_order"
            self.assertEqual("实付金额 ¥199.00" in state["final_answer"], direct)
            self.assertIn("正在排队", state["final_answer"])
            self.assertEqual(bool(state["pending_question"]), not direct)
            order, ticket = state["goal_outcomes"][1:]
            self.assertEqual(order["route"], "query_order" if direct else "clarify")
            self.assertEqual(order["receipt"], "verified" if direct else None)
            self.assertTrue(order["answered"] and ticket["answered"])
            if not direct:
                self.assertIn("订单信息", state["final_answer"])
            self.assertNotIn("goal_outcomes", str(await self.detail(thread)))
        self.assertEqual(self.java.count("/orders/query"), 2)
        self.assertEqual(self.java.count("/tickets"), 2)

    @patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
    async def test_default_reception_mock_routes(self):
        import os
        with patch.dict(os.environ), patch("after_sales_agent.services.handoffs.HandoffClient.request",
                                           new_callable=AsyncMock, return_value={"status": "WAITING"}):
            for key in ("UNIFIED_INTENT_ENABLED", "DOMAIN_SUBGRAPHS_ENABLED", "RECEPTION_INTENT_ENABLED"):
                os.environ.pop(key, None)
            for text, expected in (("怎么转人工", None), ("不要转人工", None),
                                   ("我想要转人工", ("人工协助", "QUEUE")),
                                   ("我要投诉", ("投诉", "QUEUE")),
                                   ("不要转人工，我要投诉", ("投诉", "REGISTER_ONLY"))):
                thread = await self.create()
                await self.chat(thread, text)
                state = (await self.graph.aget_state(self.service.config(thread))).values
                self.assertEqual(state["semantic_version"], 5)
                writes = [(body["issue_type"], body["reception"]) for path, body in self.java.requests
                          if path.endswith("/tickets") and body["agent_thread_id"] == thread]
                self.assertEqual(writes, [expected] if expected else [])

    async def test_default_upgrade_keeps_pending_v2_and_allows_rollback(self):
        import os
        thread = await self.create()
        with patch.dict(os.environ, UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true"):
            await self.chat(thread, "请帮忙")
            detail = await self.detail(thread)
            await self.close()
            await self.open()
            os.environ.pop("RECEPTION_INTENT_ENABLED")
            await self.chat(thread, "查询订单", question_id=detail["question"]["question_id"],
                            version=detail["session"]["state_version"])
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual(state["semantic_version"], 2)
            for options, expected in (({}, 5), ({"RECEPTION_INTENT_ENABLED": "false"}, 2),
                                      ({"DOMAIN_SUBGRAPHS_ENABLED": "false"}, 2),
                                      ({"ACTION_INTENT_ENABLED": "true"}, 5)):
                with patch.dict(os.environ, options):
                    await self.chat(thread, "查询订单")
                    state = (await self.graph.aget_state(self.service.config(thread))).values
                    self.assertEqual(state["semantic_version"], expected)
                    self.assertEqual(state["required_business_tools"], ["query_order"])

    async def test_semantic_checkpoint_scope_and_rollback(self):
        thread = await self.create()
        with patch.dict("os.environ", UNIFIED_INTENT_ENABLED="true", DOMAIN_SUBGRAPHS_ENABLED="true",
                        SEMANTIC_AUTHORIZATION_ENABLED="true"):
            await self.chat(thread, "我要投诉")
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual(state["semantic_version"], 3)
            self.assertTrue(state["semantic_grants"])
            self.assertEqual(len(self.java.matters), 1)
            self.assertNotIn("semantic_grants", str(await self.detail(thread)))
            await self.chat(thread, "我要申请退款")
            self.assertFalse(self.java.refunds)
            self.assertTrue((await self.detail(thread))["approval"])
        await self.close()
        await self.open()
        with patch.dict("os.environ", SEMANTIC_AUTHORIZATION_ENABLED="false", UNIFIED_INTENT_ENABLED="true"):
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual(state["semantic_version"], 3)
            other = await self.create()
            await self.chat(other, "查询订单")
            state = (await self.graph.aget_state(self.service.config(other))).values
            self.assertEqual(state["semantic_version"], 2)
            self.assertFalse(state["semantic_grants"])

    async def test_unified_task_version_survives_restart_and_rollback(self):
        thread = await self.create()
        with patch.dict("os.environ"):
            import os
            os.environ.pop("UNIFIED_INTENT_ENABLED", None)
            await self.chat(thread, "请帮忙")
        before = await self.detail(thread)
        question = before["question"]["question_id"]
        await self.close()
        await self.open()
        with patch.dict("os.environ", UNIFIED_INTENT_ENABLED="false"):
            with self.assertRaises(VersionConflict):
                await self.chat(thread, "查询订单", question_id=question)
            await self.chat(thread, "查询订单", question_id=question, version=before["session"]["state_version"])
            state = (await self.graph.aget_state(self.service.config(thread))).values
            self.assertEqual(state["intent_version"], 2)
            self.assertEqual(state["planning_query"], "查询订单")
            self.assertEqual(state["required_business_tools"], ["query_order"])
            await self.chat(thread, "你好")
            self.assertEqual((await self.graph.aget_state(self.service.config(thread))).values["intent_version"], 1)

    async def test_progress_dedup_preserves_distinct_attempts_and_legacy_calls(self):
        from types import SimpleNamespace

        async def updates(*args, **kwargs):
            """仅测试重复投递及快照回放，模拟同一进度经两个通道到达。"""
            start = {"type": "tool_start", "tool": "query_order", "call_id": "one"}
            retry = {**start, "type": "tool_retry", "attempt": 2}
            result = {**start, "type": "tool_result", "ok": True}
            legacy = {"type": "tool_result", "tool": "query_order", "ok": True}
            yield "custom", start
            yield "custom", retry
            yield "updates", {"tools": {"events": [start, retry, result, result, legacy, legacy]}}
            yield "updates", {"approval": {"__interrupt__": [approval]}}

        approval = SimpleNamespace(value={"approval_id": "pending"})
        snapshot = SimpleNamespace(tasks=[SimpleNamespace(interrupts=[approval])])
        graph = SimpleNamespace(astream=updates, aget_state=AsyncMock(return_value=snapshot))
        frames = [e async for e in stream_graph(graph, {}, self.service.config("test"))]
        self.assertEqual([e["type"] for e in frames], [
            "agent_started", "tool_start", "tool_retry", "tool_result", "tool_result", "tool_result",
            "approval_required", "done",
        ])

    async def test_tool_start_precedes_response_and_matches_history(self):
        gate = asyncio.Event()
        post = self.java.post

        async def blocked(path, payload):
            await asyncio.wait_for(gate.wait(), timeout=2)
            return await post(path, payload)

        self.java.post = blocked
        thread = await self.create()
        stream = await self.service.chat(message="请查订单状态", thread_id=thread, owner=OWNER, order=ORDER)
        frames = []
        async for event in stream:
            frames.append(event)
            if event["type"] == "tool_start":
                gate.set()
        start, result = [e for e in frames if e["type"] in ("tool_start", "tool_result")]
        self.assertTrue(result["ok"])
        self.assertEqual(start["call_id"], result["call_id"])
        self.assertGreaterEqual(result["duration_ms"], 0)
        history = (await self.detail(thread))["events"]
        self.assertEqual([e["type"] for e in history if e.get("call_id") == start["call_id"]],
                         ["tool_start", "tool_result"])
        self.assert_public(history)

    async def test_retry_has_one_public_call_and_two_attempts(self):
        post = self.java.post
        attempts = 0

        async def transient(path, payload):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ReadTimeout("test timeout")
            return await post(path, payload)

        self.java.post = transient
        frames = await self.chat(await self.create(), "请查订单状态")
        calls = [e for e in frames if e["type"].startswith("tool_")]
        self.assertEqual([e["type"] for e in calls], ["tool_start", "tool_retry", "tool_result"])
        self.assertEqual([e["attempt"] for e in calls], [1, 2, 2])
        self.assertEqual(len({e["call_id"] for e in calls}), 1)
        self.assertTrue(calls[-1]["ok"])

    async def test_store_preview_reaches_sse_only(self):
        from after_sales_agent.tools.execution import model_progress, storefront_chat
        from after_sales_agent.models import ModelResult
        adapter = MockModelAdapter()
        adapter.provider = "failover"

        async def stream_greeting(messages, tools):
            model_progress.get()("您好，")
            return ModelResult(AIMessage(content="您好，想问什么？"), "offline", "test",
                               adapter.capabilities, {}, "stop")

        adapter.invoke = stream_greeting
        self.service.graph = build_graph(adapter, self.saver, faq_retriever=EmptyRetriever(), session_store=self.store)
        thread = await self.create()
        token = storefront_chat.set(True)
        try:
            events = await self.chat(thread, "你好")
        finally:
            storefront_chat.reset(token)
        self.assertEqual([e["content"] for e in events if e["type"] == "assistant_preview"], ["您好，"])
        detail = await self.detail(thread)
        self.assertNotIn("assistant_preview", [e["type"] for e in detail["events"]])
        self.assertEqual(detail["messages"][-1]["text"], "您好，想问什么？")

    async def test_direct_lookup_uses_current_java_facts_without_model_calls(self):
        adapter = MockModelAdapter()
        adapter.plan = AsyncMock(wraps=adapter.plan)
        adapter.invoke = AsyncMock(wraps=adapter.invoke)
        self.service.graph = build_graph(adapter, self.saver, faq_retriever=EmptyRetriever(), session_store=self.store)
        thread = await self.create()
        events = await self.chat(thread, "请查订单状态")
        answer = next(event["content"] for event in events if event["type"] == "assistant_message")
        self.assertIn("待收货", answer)
        self.assertIn("实付金额 ¥199.00，付款时间：2026-10-10T10:20:00+08:00", answer)
        self.assertEqual([path for path, _ in self.java.requests], ["/internal/tools/orders/query"])
        self.assertEqual((await self.detail(thread))["messages"][-1]["text"], answer)
        self.assertEqual(events[-1]["type"], "done")
        adapter.plan.assert_not_awaited()
        adapter.invoke.assert_not_awaited()

    async def test_disconnected_stream_finishes_while_run_log_delivery_is_blocked(self):
        delivery_allowed = asyncio.Event()
        reports = []

        async def reporter(run_id, metadata):
            """测试替身只接收脱敏元数据，模拟 Java 日志接收延迟。"""
            reports.append((run_id, metadata))
            await delivery_allowed.wait()

        self.service.run_reporter, self.service.provider = reporter, "mock"
        thread = await self.create()
        message = "请查订单状态"
        stream = await self.service.chat(message=message, thread_id=thread, owner=OWNER,
                                         order=ORDER, run_id="fixture-run")
        try:
            first_event = await asyncio.wait_for(anext(stream), timeout=3)
            await stream.aclose()
            await asyncio.wait_for(asyncio.gather(*self.service.jobs.values()), timeout=3)
            history = await self.detail(thread)
            self.assertEqual(history["events"][-1]["type"], "done")
            self.assertEqual(history["task_status"], "IDLE")
            self.assertEqual(len(reports), 1)
        finally:
            delivery_allowed.set()
        await asyncio.wait_for(asyncio.gather(*self.service.log_jobs), timeout=3)
        run_id, result = reports[-1]
        self.assertEqual(run_id, "fixture-run")
        self.assertEqual(result["turn_id"], first_event["turn_id"])
        self.assertEqual(result["thread_id"], thread)
        self.assertEqual(result["expected_calls"], 0)
        self.assertEqual(result["status"], "IDLE")
        self.assertNotIn(message, json.dumps(result, ensure_ascii=False))

    async def test_create_refund_history_stable_approval_confirm_once_and_duplicate_rejected(self):
        thread = await self.create()
        stream = await self.chat(thread)
        before = await self.detail(thread)
        again = await self.detail(thread)
        self.assertEqual(before["task_status"], "WAITING_APPROVAL")
        self.assertEqual(before["messages"][0]["text"], "我要申请退款")
        self.assertEqual(before["approval"]["approval_id"], again["approval"]["approval_id"])
        approval_events = [event for event in stream if event["type"] == "approval_required"]
        self.assertEqual(len(approval_events), 1)
        self.assertEqual(approval_events[-1]["approval_id"], before["approval"]["approval_id"])
        self.assertEqual(before["approval"]["validity"], "valid")
        self.assert_public({"stream": stream, "detail": before})
        result = await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="confirm", reason="用户编辑后的原因", notes="用户补充说明",
            version=before["session"]["state_version"], approval_id=before["approval"]["approval_id"]))
        after = await self.detail(thread)
        submission = [e for e in result if e.get("tool") == "submit_refund" and e["type"].startswith("tool_")]
        self.assertEqual([e["type"] for e in submission], ["tool_start", "tool_result"])
        self.assertEqual(submission[0]["call_id"], submission[1]["call_id"])
        self.assertNotEqual(submission[0]["turn_id"], approval_events[-1]["turn_id"])
        self.assertEqual(self.java.count("/submit"), 1)
        self.assertEqual(self.java.refunds[0]["reason"], "用户编辑后的原因")
        self.assertEqual(self.java.refunds[0]["notes"], "用户补充说明")
        self.assertIsNone(after["approval"])
        self.assertTrue(any("RF-1" in message["text"] for message in after["messages"] if message["role"] == "assistant"))
        self.assertNotIn("申请尚未提交", after["messages"][-1]["text"])
        self.assertEqual(after["messages"][0]["text"], "我要申请退款")
        self.assert_public({"events": result, "detail": after})
        with self.assertRaises((SessionBusy, VersionConflict)):
            await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
                action="confirm", approval_id=before["approval"]["approval_id"])
        self.assertEqual(self.java.count("/submit"), 1)

    async def test_get_and_list_do_not_execute_business_tools_or_renew_activity(self):
        thread = await self.create()
        await self.chat(thread)
        requests = len(self.java.requests)
        before = await self.store.get_session(thread)
        self.now += timedelta(days=1)
        for _ in range(2):
            self.assertEqual((await self.detail(thread))["approval"]["validity"], "valid")
            self.assertEqual(len((await self.service.listing(OWNER, ORDER))["items"]), 1)
        self.assertEqual(len(self.java.requests), requests)
        after = await self.store.get_session(thread)
        self.assertEqual(after["last_activity_at"], before["last_activity_at"])
        self.assertEqual(after["version"], before["version"])

    async def test_clarification_reply_continues_original_task_and_wrong_question_is_rejected(self):
        thread = await self.create()
        await self.chat(thread, "帮我处理一下")
        before = await self.detail(thread)
        first_state = (await self.graph.aget_state(self.service.config(thread))).values
        self.assertEqual(before["task_status"], "WAITING_USER")
        self.assertTrue(before["question"]["question_id"])
        with self.assertRaises(VersionConflict):
            await self.service.chat(message="帮我查物流", thread_id=thread, owner=OWNER, order=ORDER, question_id="stale-question")
        self.assertEqual(self.java.requests, [])
        await self.chat(thread, "帮我查物流", question_id=before["question"]["question_id"])
        after = await self.detail(thread)
        second_state = (await self.graph.aget_state(self.service.config(thread))).values
        self.assertEqual(second_state["task_id"], first_state["task_id"])
        self.assertNotEqual(second_state["turn_id"], first_state["turn_id"])
        self.assertEqual(second_state["task_goal"], first_state["task_goal"])
        self.assertEqual(second_state["execution_budget"]["tool_calls"], 2)
        self.assertIsNone(after["question"])
        self.assertEqual([message["text"] for message in after["messages"] if message["role"] == "user"], ["帮我处理一下", "帮我查物流"])
        self.assertEqual(self.java.count("/preview"), 0)

    async def test_unknown_write_survives_restart_and_new_turn_cannot_reissue_preview_or_key(self):
        thread = await self.create()
        await self.chat(thread)
        approval = (await self.detail(thread))["approval"]
        self.java.submit_timeout = True
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="confirm", approval_id=approval["approval_id"]))
        before = await self.detail(thread)
        original = (await self.store.get_unresolved(thread, group="refund"))[0]
        self.assertEqual(before["task_status"], "UNKNOWN")
        self.assertEqual(original["status"], "UNKNOWN")
        self.assertEqual(self.java.count("/submit"), 1)
        self.assertTrue(any("未确认" in message["text"] for message in before["messages"] if message["role"] == "assistant"))
        previews = self.java.count("/preview")
        calls = len(self.java.requests)
        await self.close()
        await self.open()
        self.assertEqual(len(self.java.requests), calls)
        restored = await self.detail(thread)
        self.assertEqual(restored["unresolved_operation"]["status"], "UNKNOWN")
        await self.chat(thread, "我要再次申请退款")
        self.assertEqual(self.java.count("/preview"), previews)
        self.assertEqual(self.java.count("/submit"), 1)
        kept = (await self.store.get_unresolved(thread, group="refund"))[0]
        self.assertEqual(kept["idempotency_key"], original["idempotency_key"])
        self.assertEqual(kept["payload"], original["payload"])
        self.assert_public(await self.detail(thread))

    async def test_unknown_thread_and_wrong_owner_or_order_are_rejected_without_graph_execution(self):
        thread = await self.create()
        with self.assertRaises(SessionNotFound):
            await self.detail("unknown-thread")
        with self.assertRaises(SessionNotFound):
            await self.chat("unknown-thread")
        with self.assertRaises(OwnershipDenied):
            await self.service.detail(thread, "other-user", ORDER)
        with self.assertRaises(OwnershipDenied):
            await self.service.detail(thread, OWNER, "other-order")
        self.assertEqual((await self.service.listing("other-user", ORDER))["items"], [])
        self.assertEqual(self.java.requests, [])
        self.assertFalse((await self.graph.aget_state(self.service.config(thread))).values)

    async def test_explicit_precheck_survives_a_deferred_choice_and_can_be_cancelled(self):
        thread = await self.create()
        events = await self.chat(thread,
            "这件货是给展台准备的，活动已经结束了。请先为本次订单做退款预检，我准备核对草稿金额，再决定是提交还是取消。")
        approval = (await self.detail(thread))["approval"]
        self.assertTrue(any(event["type"] == "approval_required" for event in events))
        self.assertEqual(self.java.count("/preview"), 1)
        self.assertEqual(self.java.count("/submit"), 0)

        events = await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="cancel", approval_id=approval["approval_id"]))
        self.assertTrue(any(event["type"] == "refund_cancelled" for event in events))
        self.assertEqual(self.java.count("/cancel"), 1)
        self.assertEqual(self.java.count("/submit"), 0)
        await self.chat(thread, "请重新查询这笔订单的物流状态，直接告诉我这次查到的结果。")
        self.assertEqual(self.java.count("/logistics/query"), 2)
        self.assertEqual(self.java.count("/preview"), 1)
        self.assertEqual(self.java.count("/submit"), 0)

        self.assertEqual(self.java.count("/tickets"), 0)

    async def test_reviewing_a_draft_later_does_not_grant_or_revoke_a_current_precheck(self):
        request = "请先给这笔订单做退款预检，我看过表单再决定提交还是取消。"
        for text in ("客服说，" + request, request + "现在取消。"):
            thread = await self.create()
            events = await self.chat(thread, text)
            self.assertFalse(any(e["type"] == "approval_required" for e in events))
            self.assertEqual(self.java.count("/preview"), 0)
        thread = await self.create()
        events = await self.chat(thread, request)
        self.assertTrue(any(e["type"] == "approval_required" for e in events))
        approval = (await self.detail(thread))["approval"]
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
                                                   action="cancel", approval_id=approval["approval_id"]))
        self.assertEqual((self.java.count("/preview"), self.java.count("/cancel"),
                          self.java.count("/submit"), self.java.count("/tickets")), (1, 1, 0, 0))

    async def test_expired_preview_can_be_cancelled_without_submit(self):
        thread = await self.create()
        await self.chat(thread)
        self.java.preview_valid = False
        before = await self.detail(thread)
        self.assertEqual(before["approval"]["validity"], "expired")
        with self.assertRaises(SessionBusy):
            await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
                action="confirm", approval_id=before["approval"]["approval_id"])
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="cancel", approval_id=before["approval"]["approval_id"]))
        self.assertEqual(self.java.count("/submit"), 0)
        self.assertIsNone((await self.detail(thread))["approval"])

    async def test_cancelled_combination_dispatches_complaint_after_approval(self):
        thread = await self.create()
        waiting = await self.chat(thread, "快递没收到，帮我退款并投诉")
        self.assertTrue(next(event for event in waiting if event["type"] == "approval_required")["complaint_pending"])
        self.assertEqual(self.java.count("/tickets"), 0)
        approval = (await self.detail(thread))["approval"]
        self.assertTrue(approval["complaint_pending"])
        events = await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="cancel", approval_id=approval["approval_id"]))
        paths = [path for path, _ in self.java.requests]
        self.assertLess(paths.index("/internal/tools/refunds/cancel"), paths.index("/internal/tools/tickets"))
        ticket = next(payload for path, payload in self.java.requests if path.endswith("/tickets"))
        self.assertEqual(ticket["issue_type"], "投诉")
        self.assertEqual(ticket["context_snapshot"]["schema_version"], 2)
        self.assertTrue(ticket["context_snapshot"]["facts"])
        self.assertEqual(self.java.count("/submit"), 0)
        self.assertTrue(any(event["type"] == "refund_cancelled" for event in events))

    async def test_confirmed_combination_keeps_two_readable_receipts_in_history(self):
        thread = await self.create()
        await self.chat(thread, "快递没收到，帮我退款并投诉")
        approval = (await self.detail(thread))["approval"]
        events = await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="confirm", approval_id=approval["approval_id"]))
        answer = next(event["content"] for event in reversed(events) if event["type"] == "assistant_message")
        refund, ticket = answer.splitlines()[-2:]
        self.assertIn("模拟退款申请 RF-1 已创建，金额 ¥199.00", refund)
        self.assertIn("已按你的要求创建演示人工工单 TK-1", ticket)
        history = await self.detail(thread)
        self.assertEqual(history["messages"][-1]["text"], answer)

    async def test_original_refund_receipt_uses_only_confirmed_owned_session_results(self):
        self.java.refund_receipt_id = "6f0d7354-81ce-4bb9-b29c-d4950f3fd8ee"
        thread = await self.create()
        await self.chat(thread, "我要退款，请先帮我做退款预检。")
        approval = (await self.detail(thread))["approval"]
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="confirm", approval_id=approval["approval_id"]))
        before = deepcopy(self.java.requests)
        query = "只查刚提交的模拟申请回执，我要复制原编号和状态。界面上的「确认并提交模拟申请」是我抄的文案。"
        with patch.object(MockModelAdapter, "plan", side_effect=AssertionError("回查回执不能请求模型规划")) as planner:
            events = await self.chat(thread, query)
            answer = next(event["content"] for event in events if event["type"] == "assistant_message")
            self.assertIn(self.java.refund_receipt_id, answer)
            self.assertIn("待处理", answer)
            unrelated = await self.chat(await self.create(), query)
            self.assertNotIn(self.java.refund_receipt_id, json.dumps(unrelated, ensure_ascii=False))
            planner.assert_not_awaited()
        self.assertEqual(self.java.requests, before)
        self.assertEqual(len(self.java.refunds), 1)

    async def test_unknown_refund_receipt_stays_unknown_with_no_new_case_operations(self):
        thread = await self.create()
        await self.chat(thread, "我要退款，请先帮我做退款预检。")
        approval = (await self.detail(thread))["approval"]
        self.java.submit_timeout = True
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="confirm", approval_id=approval["approval_id"]))
        before = deepcopy(self.java.requests)
        events = await self.chat(thread, "请查原退款回执的编号和状态。")
        answer = next(event["content"] for event in events if event["type"] == "assistant_message")
        self.assertIn("尚未确认", answer)
        self.assertNotIn("RF-", answer)
        self.assertEqual(events[-1]["status"], "UNKNOWN")
        self.assertEqual(self.java.requests, before)

    async def test_unselected_same_session_ticket_candidates_clarify_before_model_planning(self):
        thread = await self.create()
        await self.chat(thread, "我要投诉配送拖延，请建工单。")
        await self.chat(thread, "这是新事项，我要投诉通知错误，请新建一张投诉工单。")
        before = deepcopy(self.java.requests)
        query = "请帮我继续跟进其中一张工单，我还没选定具体是哪张。"
        with patch.object(MockModelAdapter, "plan", side_effect=AssertionError("候选未选时应直接澄清")) as planner:
            events = await self.chat(thread, query)
            question = next(event for event in events if event["type"] == "clarification_required")
            snapshot = await self.graph.aget_state(self.service.config(thread))
            self.assertEqual(snapshot.values["pending_question"]["kind"], "ticket_matter")
            self.assertIn("TK-1", question["prompt"])
            self.assertIn("TK-2", question["prompt"])
            planner.assert_not_awaited()
        self.assertEqual(events[-1]["status"], "WAITING_USER")
        self.assertEqual(self.java.requests, before)
        self.assertEqual(self.java.count("/tickets"), 2)

    async def test_reversed_combination_proposal_waits_for_refund_decision_before_ticket(self):
        query = "帮我投诉配送记录长时间没动静。对这笔未收到的订单，我也要求帮我退款，先出表单。"
        reversed_steps = ["query_order", "query_logistics", "create_ticket", "refund_preview"]
        proposal = TaskPlan(goal=query, intent="refund", steps=[PlanStep(tool=name) for name in reversed_steps])
        with patch.object(MockModelAdapter, "plan", return_value=proposal):
            for action in ("confirm", "cancel", None):
                with self.subTest(action=action):
                    self.java.preview_eligible = action is not None
                    thread = await self.create()
                    start = len(self.java.requests)
                    events = await self.chat(thread, query)
                    proposed = next(event for event in events if event["type"] == "plan_proposed")
                    self.assertEqual([step["tool"] for step in proposed["plan"]["steps"]], reversed_steps)
                    validated = next(event for event in events if event["type"] == "plan_validated")
                    self.assertIn("ordered:refund_preview_before_create_ticket", validated["corrections"])
                    before = (await self.detail(thread))["approval"]
                    expected_paths = ["/internal/tools/orders/query", "/internal/tools/logistics/query",
                                      "/internal/tools/refunds/preview"]
                    if action is None:
                        self.assertIsNone(before)
                    else:
                        self.assertEqual([path for path, _ in self.java.requests[start:]], expected_paths)
                        self.assertTrue(before["complaint_pending"])
                        self.assertEqual(events[-1]["status"], "WAITING_APPROVAL")
                        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
                            action=action, approval_id=before["approval_id"]))
                        expected_paths.append("/internal/tools/refunds/submit" if action == "confirm"
                                              else "/internal/tools/refunds/cancel")
                    expected_paths.append("/internal/tools/tickets")
                    self.assertEqual([path for path, _ in self.java.requests[start:]], expected_paths)
                    self.assertEqual(self.java.requests[-1][1]["issue_type"], "投诉")

    async def test_cancel_timeout_preserves_original_operation_without_complaint_dispatch(self):
        thread = await self.create()
        await self.chat(thread, "快递没收到，帮我退款并投诉")
        approval = (await self.detail(thread))["approval"]
        self.java.cancel_timeout = True
        events = await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="cancel", approval_id=approval["approval_id"]))
        unresolved = await self.store.get_unresolved(thread, group="refund")
        self.assertEqual([record["tool"] for record in unresolved], ["cancel_refund"])
        self.assertIn("preview_token", unresolved[0]["payload"])
        self.assertFalse(any(event["type"] == "refund_cancelled" for event in events))
        self.assertEqual(self.java.count("/tickets"), 0)
        await self.close()
        await self.open()
        self.assertEqual((await self.detail(thread))["task_status"], "UNKNOWN")
        self.assertEqual(self.java.count("/cancel"), 1)

    async def test_explicit_same_matter_reuses_then_follows_resolved_ticket(self):
        thread = await self.create()
        await self.chat(thread, "我要投诉")
        matter = next(iter(self.java.matters.values()))
        await self.chat(thread, "同一问题，再帮我投诉")
        history = await self.detail(thread)
        self.assertIn("已关联原演示人工工单 TK-1", history["messages"][-1]["text"])
        matter = self.java.matters[matter["matter_id"]]
        matter["status"] = "已处理"
        await self.chat(thread, "请继续跟进这件事")
        history = await self.detail(thread)
        receipt = [event["result"] for event in history["events"] if event.get("tool") == "create_ticket"
                   and event.get("type") == "tool_result"][-1]
        self.assertEqual(receipt["result_kind"], "follow_up")
        self.assertEqual(receipt["previous_ticket_id"], "TK-1")
        writes = [body for path, body in self.java.requests if path.endswith("/tickets")]
        self.assertEqual([body["matter_action"] for body in writes], ["create", "continue", "continue"])
        self.assertEqual(len({body["matter_id"] for body in writes}), 1)
        self.assertEqual(len({body["idempotency_key"] for body in writes}), 3)

    async def test_ambiguous_same_session_request_clarifies_without_creating(self):
        thread = await self.create()
        await self.chat(thread, "我要投诉")
        await self.chat(thread, "请转人工")
        detail = await self.detail(thread)
        self.assertEqual(detail["task_status"], "WAITING_USER")
        self.assertEqual(self.java.count("/tickets"), 1)
        await self.chat(thread, "新事项", question_id=detail["question"]["question_id"])
        self.assertEqual(self.java.count("/tickets"), 2)
        self.assertEqual(len(self.java.matters), 2)

    async def test_status_question_cannot_inherit_matter_write_authorization(self):
        thread = await self.create()
        await self.chat(thread, "我要投诉")
        await self.chat(thread, "请转人工")
        self.assertEqual((await self.detail(thread))["task_status"], "WAITING_USER")
        await self.chat(thread, "这件事处理到哪了？")
        self.assertEqual(self.java.count("/tickets"), 1)

    async def test_matter_selection_does_not_restart_cancelled_refund(self):
        thread = await self.create()
        await self.chat(thread, "我要投诉")
        await self.chat(thread, "快递没收到，帮我退款并投诉")
        approval = (await self.detail(thread))["approval"]
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="cancel", approval_id=approval["approval_id"]))
        detail = await self.detail(thread)
        self.assertEqual(detail["task_status"], "WAITING_USER")
        await self.chat(thread, "原工单", question_id=detail["question"]["question_id"])
        self.assertEqual(self.java.count("/preview"), 1)
        self.assertEqual(self.java.count("/cancel"), 1)
        self.assertEqual(self.java.count("/tickets"), 2)
        self.assertIsNone((await self.detail(thread))["approval"])

    async def test_checkpoint_interrupt_repairs_missing_directory_form_before_cleanup(self):
        thread = await self.create()
        await self.chat(thread)
        original = await self.detail(thread)
        # Simulate both crash windows: checkpoint exists but the directory form
        # was never saved, or resume cleared it before Command was accepted.
        await self.store.update_session(thread, status="RUNNING", pending_approval=None)
        calls = len(self.java.requests)
        self.now += timedelta(days=31)
        await self.close()
        await self.open()
        restored = await self.detail(thread)
        self.assertEqual(restored["approval"]["approval_id"], original["approval"]["approval_id"])
        self.assertEqual(restored["task_status"], "WAITING_APPROVAL")
        self.assertEqual(len(self.java.requests), calls)
        worker = RetentionWorker(self.store, self.saver)
        self.assertEqual((await worker.sweep())["deleted"], 0)
        await self.service.initialize(self.saver)
        self.assertEqual((await self.detail(thread))["approval"]["approval_id"], original["approval"]["approval_id"])
        await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
            action="cancel", approval_id=restored["approval"]["approval_id"]))
        self.assertEqual(self.java.count("/submit"), 0)

    async def test_adapter_semantic_plan_drives_tools_and_guard_adds_refund_dependencies(self):
        class SemanticAdapter(MockModelAdapter):
            """Test-only semantic planner; original user permission is still required."""
            calls = 0

            async def plan(adapter, messages, feedback=None):
                adapter.calls += 1
                return TaskPlan(goal="模拟语义识别结果", intent="refund",
                                steps=[PlanStep(tool="refund_preview")])

        adapter = SemanticAdapter()
        self.graph = build_graph(adapter, self.saver, faq_retriever=EmptyRetriever(), session_store=self.store)
        self.service.graph = self.graph
        thread = await self.create()
        events = await self.chat(thread, "我要申请退款")
        self.assertEqual(adapter.calls, 1)
        self.assertEqual([path for path, _ in self.java.requests], [
            "/internal/tools/orders/query", "/internal/tools/logistics/query", "/internal/tools/refunds/preview"])
        self.assertTrue((await self.detail(thread))["approval"])
        self.assertTrue(any(event["type"] == "plan_validated" for event in events))
        self.assertEqual(self.java.count("/submit"), 0)

    async def test_policy_refund_misclassification_finishes_with_citations_and_no_java_calls(self):
        from test_refund_authorization import PolicyAdapter, PolicyRetriever
        for intent, steps in (("refund", []), ("refund", ["refund_preview"]),
                              ("refund", ["query_order", "query_logistics", "refund_preview"]),
                              ("policy", ["refund_preview"]), ("general", ["refund_preview"])):
            with self.subTest(intent=intent, steps=steps):
                adapter = PolicyAdapter(intent, steps)
                self.service.graph = build_graph(adapter, self.saver, faq_retriever=PolicyRetriever(),
                                                 session_store=self.store)
                thread = await self.create()
                events = await self.chat(thread, "确认模拟退款后会真实转账吗？")
                detail = await self.detail(thread)
                self.assertEqual(self.java.requests, [])
                self.assertFalse(any(e["type"] == "tool_start" for e in events))
                self.assertEqual(sum(e["type"] == "search_faq_started" for e in events), 1)
                self.assertIsNone(detail["approval"])
                self.assertEqual(detail["task_status"], "IDLE")
                answer = next(e for e in events if e["type"] == "assistant_message")
                self.assertTrue(answer["citations"])
                self.assertIn("不会", answer["content"])
                proposal = next(e for e in events if e["type"] == "plan_proposed")
                self.assertEqual(proposal["plan"]["intent"], intent)
                validated = next(e for e in events if e["type"] == "plan_created")
                self.assertEqual(validated["intent"], "policy")
                self.assertEqual(validated["steps"], [])

    async def test_pure_policy_publication_persists_only_citations_not_unobserved_preview(self):
        from test_refund_authorization import POLICY_QUOTE, PolicyAdapter, PolicyRetriever
        invented = "当前操作仅为生成退款预览草稿。"

        class UnobservedPreviewAdapter(PolicyAdapter):
            """仅测试用：在有效政策引文后伪造未发生动作，并记录后续模型输入。"""

            def __init__(self):
                super().__init__("policy", [])
                self.contexts = []
                self.final_calls = 0

            async def plan(adapter, messages, feedback=None):
                adapter.contexts.append(messages)
                return await super().plan(messages, feedback)

            async def invoke(adapter, messages, tools):
                adapter.final_calls += 1
                result = await super().invoke(messages, tools)
                return type(result)(message=AIMessage(content=POLICY_QUOTE + invented),
                    provider=result.provider, model=result.model, capabilities=result.capabilities,
                    usage={}, finish_reason="stop")

        adapter = UnobservedPreviewAdapter()
        self.graph = build_graph(adapter, self.saver, faq_retriever=PolicyRetriever(), session_store=self.store)
        self.service.graph = self.graph
        thread = await self.create()
        events = await self.chat(thread, "确认模拟退款后会真实转账吗？")
        detail = await self.detail(thread)
        state = (await self.graph.aget_state(self.service.config(thread))).values
        answer = next(event for event in events if event["type"] == "assistant_message")
        expected = f"【演示政策】依据本轮已核验来源：\n《模拟退款说明》：“{POLICY_QUOTE}”"
        self.assertEqual(answer["content"], expected)
        self.assertEqual(answer["citations"][0]["quote"], POLICY_QUOTE)
        self.assertEqual(detail["messages"][-1]["text"], expected)
        self.assertEqual(detail["messages"][-1]["citations"], answer["citations"])
        self.assertEqual(state["messages"][-1].content, expected)
        self.assertEqual(state["final_answer"], expected)
        self.assertNotIn(invented, json.dumps({"events": events, "detail": detail}, ensure_ascii=False))
        self.assertNotIn(invented, str(state))
        self.assertIsNone(detail["approval"])
        self.assertEqual(detail["task_status"], "IDLE")
        # The next graph turn reads the actual SQLite checkpoint, not a hand-built
        # message list; the old policy remains history and never imports the lie.
        await self.chat(thread, "确认模拟退款后会真实转账吗？")
        self.assertEqual(self.java.requests, [])
        self.assertEqual(adapter.final_calls, 0)
        self.assertNotIn(invented, str(adapter.contexts[-1]))
        self.assertTrue(any("历史曾答复演示政策" in str(message.content)
                            for message in adapter.contexts[-1]))

    async def test_ticket_fixed_receipt_survives_sqlite_restart_without_recreating_ticket(self):
        from test_ticket_publication import UNOBSERVED, UnsafeTicketAdapter
        adapter = UnsafeTicketAdapter()
        self.graph = build_graph(adapter, self.saver, faq_retriever=EmptyRetriever(), session_store=self.store)
        self.service.graph = self.graph
        thread = await self.create()
        events = await self.chat(thread, "请转人工并创建工单")
        before = await self.detail(thread)
        state = (await self.graph.aget_state(self.service.config(thread))).values
        answer = next(event for event in events if event["type"] == "assistant_message")
        self.assertEqual(adapter.answer_calls, 0)
        self.assertEqual(self.java.count("/tickets"), 1)
        self.assertEqual(answer["content"], before["messages"][-1]["text"])
        self.assertEqual(state["final_answer"], answer["content"])
        self.assertEqual(state["messages"][-1].content, answer["content"])
        self.assertIn("TK-1", answer["content"])
        self.assertIn("坐席待受理", answer["content"])
        self.assertNotIn(UNOBSERVED, str({"events": events, "detail": before, "state": state}))
        self.assertFalse(any(event["type"] == "model_step" for event in events))
        requests = len(self.java.requests)
        await self.close()
        await self.open()
        after = await self.detail(thread)
        self.assertEqual(after["messages"], before["messages"])
        self.assertEqual(len(self.java.requests), requests)
        self.assertEqual(self.java.count("/tickets"), 1)

    async def test_unauthorized_model_write_plan_is_rejected_with_bounded_correction(self):
        for tool in ("create_ticket", "submit_refund"):
            class UnsafeAdapter(MockModelAdapter):
                """测试专用模型替身，故意追加未观察动作以验证公开答复守卫。"""
                calls = 0

                async def plan(adapter, messages, feedback=None):
                    adapter.calls += 1
                    return TaskPlan(goal="不可信模型提案", intent="general", steps=[PlanStep(tool=tool)])

            adapter = UnsafeAdapter()
            self.graph = build_graph(adapter, self.saver, faq_retriever=EmptyRetriever(), session_store=self.store)
            self.service.graph = self.graph
            thread = await self.create()
            await self.chat(thread, "测试语义意图乙")
            self.assertEqual(adapter.calls, 2)
            self.assertEqual(self.java.requests, [])
            self.assertEqual((await self.detail(thread))["task_status"], "WAITING_USER")

    async def make_legacy_pending(self, thread, turn_id):
        builder = StateGraph(AgentState)

        async def old_approval(state):
            decision = interrupt({"kind": "refund_confirmation", "refund_draft": {"amount": 199}})
            return {"approval_decision": decision}

        builder.add_node("approval", old_approval)
        builder.add_node("submit_refund", lambda state: {})
        builder.add_edge(START, "approval")
        builder.add_edge("approval", "submit_refund")
        builder.add_edge("submit_refund", END)
        legacy = builder.compile(checkpointer=self.saver)
        token = f"legacy-private-preview-{thread}"
        self.java.tokens.add(token)
        facts = {
            "query_order": {"ok": True, "order_id": ORDER, "paid_amount": 199, "status": "待收货"},
            "query_logistics": {"ok": True, "order_id": ORDER, "status": "STALLED", "summary": "停滞5天"},
            "refund_preview": {"ok": True, "eligible": True, "draft": {"amount": 199}},
        }
        messages = [HumanMessage(content="我要申请退款")]
        for tool, result in facts.items():
            messages.extend([AIMessage(content="", tool_calls=[{"name": tool, "args": {}, "id": "old-" + tool, "type": "tool_call"}]), ToolMessage(content=json.dumps(result), name=tool, tool_call_id="old-" + tool)])
        values = {"messages": messages, "events": [], "user_id": OWNER, "order_id": ORDER,
            "thread_id": thread, "pending_approval": True, "refund_draft": {"amount": 199,
                "reason": "旧原因", "notes": "", "preview_token": token}, "tool_call_queue": [],
            "required_business_tools": list(facts), "business_check_status": "completed", "business_facts": facts,
            "faq_support_status": "not_checked", "final_answer": "", "turn_count": 0}
        if turn_id is not None:
            values["turn_id"] = turn_id
        await legacy.ainvoke(values, config=self.service.config(thread))

    async def test_successful_query_does_not_trigger_failure_only_handoff(self):
        thread = await self.create()
        events = await self.chat(thread, "请帮我查物流，查不到就转人工")
        self.assertEqual(self.java.count("/tickets"), 0)
        self.assertTrue(any(event.get("reason_code") == "human_condition_not_triggered" for event in events))

    async def test_confirmed_write_projection_gap_is_repaired_once_without_replay(self):
        session = await self.service.create(OWNER, ORDER)
        thread = session["thread_id"]
        stream = await self.service.chat(message="你好", thread_id=thread, owner=OWNER, order=ORDER)
        await self.drain(stream)
        await self.store.begin_operation(thread, operation_id="committed-before-crash", task_id="known-task",
            tool="submit_refund", group="refund", payload={"idempotency_key": "known-key", "preview_token": "private"},
            idempotency_key="known-key")
        await self.store.finish_operation(thread, "committed-before-crash", status="SUCCEEDED",
            result={"ok": True, "refund_id": "RF-KNOWN", "amount": 199, "simulated": True})
        before_calls = len(self.java.requests)
        await self.service.initialize(self.saver)
        first = await self.detail(thread)
        await self.service.initialize(self.saver)
        second = await self.detail(thread)
        recovered = [event for event in second["events"] if event.get("result", {}).get("refund_id") == "RF-KNOWN"]
        self.assertEqual(len(recovered), 1)
        self.assertEqual(first["next_sequence"], second["next_sequence"])
        self.assertEqual(len(self.java.requests), before_calls)
        self.assert_public(second)

    async def test_actual_legacy_checkpoints_keep_approval_and_original_operation_keys(self):
        for thread, old_turn in (("legacy-with-turn", "original-turn"), ("legacy-no-turn", None)):
            with self.subTest(thread=thread):
                await self.make_legacy_pending(thread, old_turn)
                await asyncio.wait_for(self.service.initialize(self.saver), timeout=3)
                before = await self.detail(thread)
                self.assertEqual(before["session"]["schema_version"], 1)
                self.assertTrue(before["approval"]["approval_id"])
                self.assertEqual(before["approval"]["validity"], "valid")
                await asyncio.wait_for(self.service.initialize(self.saver), timeout=3)
                self.assertEqual((await self.detail(thread))["approval"]["approval_id"], before["approval"]["approval_id"])
                await self.drain(await self.service.resume(thread_id=thread, owner=OWNER, order=ORDER,
                    action="confirm", approval_id=before["approval"]["approval_id"]))
                expected = f"{thread}:{old_turn}:refund" if old_turn else f"{thread}:refund"
                self.assertEqual(self.java.refunds[-1]["idempotency_key"], expected)
                self.assertEqual(self.java.count("/preview"), 0)
                self.assert_public(await self.detail(thread))


if __name__ == "__main__":
    unittest.main()
