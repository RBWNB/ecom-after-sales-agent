"""有限闲聊离线测试。固定语义和网络替身不衡量真实模型的分类能力。"""
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError

from after_sales_agent.graph import build_graph
from after_sales_agent.graph.events import stream_graph
from after_sales_agent.graph.service_chat import CAPABILITIES, REPLIES, chat_options

from after_sales_agent.graph.interpret import understand
from after_sales_agent.models import MockModelAdapter, QwenPlusAdapter
from after_sales_agent.tools.reception import ReceptionIntent, ServiceChatIntent, use_chat_schema
from test_actions import goal, rows
from test_conversations import EmptyRetriever, FakeJava, ORDER, Response


class ChatSchemaTests(IsolatedAsyncioTestCase):
    """校验独立开关、严格输出和冲突目标，不向供应商发送请求。"""

    def test_conflicts(self):
        for kind, goals in (
            ("thanks", [goal("HANDOFF_DECLINE")]), ("empathy", [goal("GENERAL")]),
            ("bye", [goal("GENERAL"), goal("REFUND_APPLY")]),
            ("thanks", [goal("GENERAL"), goal("HANDOFF_NOW")]),
            ("greet", [goal("GENERAL", source="quoted")]),
            ("redirect", [goal("GENERAL", condition="unsupported")]),
            ("banter", [goal("DISSATISFIED")]), ("submit_refund", [goal("GENERAL")]),
        ):
            with self.subTest(kind=kind, goals=goals), self.assertRaises(ValidationError):
                ServiceChatIntent(relation="new", goals=goals, chat_kind=kind)
        self.assertEqual(ServiceChatIntent(relation="new", goals=[goal("GENERAL")]).chat_kind, "none")

    async def test_strict_contract_and_rollback(self):
        bodies = []

        def reply(request):
            bodies.append(json.loads(request.content))
            answer = dict(relation="new", goals=[goal("GENERAL", evidence="谢谢")])
            if len(bodies) == 1:
                answer["chat_kind"] = "thanks"
            return httpx.Response(200, json={"model": "qwen4-max", "id": "offline", "created": 1,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": json.dumps(answer)}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            adapter = QwenPlusAdapter(api_key="offline", base_url="https://example.invalid/v1",
                model="qwen4-max", max_output_tokens=1536, max_retries=0, http_async_client=client)
            for enabled in (True, False):
                result = await understand(adapter, [HumanMessage(content="谢谢")],
                                          semantic_version=5, service_chat=enabled)
                self.assertIs(type(result), ServiceChatIntent if enabled else ReceptionIntent)
                schema = bodies[-1]["response_format"]["json_schema"]["schema"]
                self.assertNotIn("$ref", str(schema))
                self.assertIn("followup", schema["required"])
                self.assertEqual(schema["properties"]["followup"]["enum"], ["none", "progress", "episode"])
                self.assertIn("followup", bodies[-1]["messages"][0]["content"])
                self.assertEqual(result.followup, "none")
                self.assertEqual("chat_kind" in schema["required"], enabled)
                self.assertEqual("chat_kind" in bodies[-1]["messages"][0]["content"], enabled)
                self.assertFalse(use_chat_schema.get())
        self.assertEqual(len(bodies), 2)


@patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token", SERVICE_CHAT_ENABLED="true")
class ChatGraphTests(IsolatedAsyncioTestCase):
    """在实际编译图中注入人工语义，检查分支、调用、绑定和公开回答。"""

    def setUp(self):
        self.java = FakeJava()
        self.adapter = MockModelAdapter()
        self.retriever = EmptyRetriever()
        self.retriever.search = AsyncMock(return_value=[])
        self.adapter.invoke = AsyncMock(side_effect=AssertionError("unexpected generation"))
        self.project = self.enterContext(patch("after_sales_agent.graph.service_chat.chat_options",
                                               wraps=chat_options))
        self.graph = build_graph(self.adapter, MemorySaver(), faq_retriever=self.retriever,
                                 business_client_factory=self.java.client)
        self.enterContext(patch("after_sales_agent.services.handoffs.HandoffClient.request",
                                new_callable=AsyncMock, return_value={}))

    async def run_turn(self, key, text, **changes):
        cfg = {"configurable": {"thread_id": key}}
        state = dict(messages=[HumanMessage(content=text)], planning_query=text,
                     graph_version=2, intent_version=2, semantic_version=5, user_id="demo-user",
                     thread_id=key, turn_id=key, task_id=key, order_id=ORDER)
        events = [event async for event in stream_graph(self.graph, {**state, **changes}, cfg)]
        self.assertEqual(events[-1]["type"], "done", events)
        self.assertFalse(events[-1]["interrupted"], events)
        snapshot = (await self.graph.aget_state(cfg)).values
        public = [e["content"] for e in events if e["type"] == "assistant_message"]
        self.assertEqual(public, [snapshot["final_answer"]])
        self.assertTrue(public[0])
        return snapshot

    async def test_customer_logistics_fallback_and_decline(self):
        from after_sales_agent.tools.execution import storefront_chat
        self.addCleanup(storefront_chat.reset, storefront_chat.set(True))
        original = self.java.post

        async def in_transit(path, payload):
            result = await original(path, payload)
            if path == "/internal/tools/logistics/query":
                return Response(dict(ok=True, order_id=ORDER, status="运输中", summary="模拟包裹运输中", stalled_days=0))
            return result

        self.java.post = in_transit
        self.adapter.invoke.side_effect = TimeoutError()
        for key, text, action, answer in (
            ("Q6", "我说的是快递啦，这单现在到哪儿了？", "LOGISTICS", "你的模拟包裹正在运输中。"),
            ("Q7", "谢谢哈，先不用给我找人工了。", "HANDOFF_DECLINE", "好的，这次不为你转接人工。有需要随时告诉我。"),
        ):
            self.adapter.plan = AsyncMock(return_value=dict(relation="new", chat_kind="none",
                goals=[goal(action, evidence=text)]))
            state = await self.run_turn(key, text)
            self.assertEqual(state["final_answer"], answer)
            self.adapter.plan.assert_awaited_once()
            self.adapter.invoke.assert_awaited_once()
            self.assertEqual([path for path, _ in self.java.requests],
                             ["/internal/tools/orders/query", "/internal/tools/logistics/query"])
        self.project.assert_not_called()

    async def test_48_frozen_dialogue_turns(self):
        cases = rows("service_chat_48.tsv")
        self.assertEqual([r["id"] for r in cases], [f"{group}{n:02}" for group in "ABCDEF" for n in range(1, 9)])
        self.assertEqual(len({r["text"] for r in cases}), 48)
        from test_reception import HISTORY
        old = {r["text"] for name in [*HISTORY, "reception_holdout_78.tsv"] for r in rows(name)}
        self.assertTrue(old.isdisjoint(r["text"] for r in cases))
        self.assertIn("service_chat", dict(self.graph.get_subgraphs()))
        for row in cases:
            key, text, route = row["id"], row["text"], row["route"]
            with self.subTest(case=key, route=route):
                self.java.requests.clear()
                self.java.matters.clear()
                self.project.reset_mock()
                self.retriever.search.reset_mock()
                self.adapter.invoke.reset_mock()
                prior = None if row["prior"] == "-" else dict(kind=row["prior"], question_id=key,
                                                              goal="先前的问题", prompt="请作出选择。")
                goals = [goal(action, evidence=text, source="bound_reply" if action == "COMPLAINT_ONLY"
                              and prior else "self") for action in row["actions"].split()]
                prediction = dict(relation="continue" if prior else "new", goals=goals, chat_kind=row["chat_kind"])
                self.adapter.plan = AsyncMock(return_value=prediction)
                result = await self.run_turn(key, text, prior_question=prior)
                self.adapter.plan.assert_awaited_once()
                self.assertEqual(self.project.call_count, int(route == "chat"))
                expected = [] if row["steps"] == "-" else row["steps"].split()
                self.assertEqual([s["tool"] for s in result["task_plan"]["steps"]], expected)
                self.assertEqual(bool(self.java.requests), bool(expected))
                self.assertEqual(self.java.count("/tickets"), int("create_ticket" in expected))
                self.assertEqual(self.retriever.search.await_count, int(route == "faq"))
                self.assertEqual(bool(result["pending_question"]), row["next"] != "done")
                self.assertFalse(self.java.refunds or result.get("pending_approval"))
                if row["next"] == "same":
                    self.assertEqual(result["pending_question"], prior)
                elif row["next"] != "done":
                    self.assertEqual(result["pending_question"]["kind"], row["next"])
                if route == "chat":
                    self.adapter.invoke.assert_not_awaited()
                    self.assertEqual(self.project.call_args.args[0], {"chat_kind": row["chat_kind"], "chat_scope": "order"})
                    self.assertIn(result["final_answer"], chat_options(self.project.call_args.args[0])["options"])
                    self.assertFalse(result["semantic_grants"] or result["tool_call_queue"])
                    self.assertTrue(result["goal_outcomes"][0]["answered"])
                    self.assertEqual(len(result["messages"]), 2)
                    self.assertFalse(any(e["type"].startswith("tool_") for e in result["events"]))
                elif route == "guide":
                    self.assertIn("转人工", result["final_answer"])
                elif route == "decline":
                    self.assertIn("这次不为你转接人工", result["final_answer"])
                    self.adapter.invoke.assert_not_awaited()
                elif route == "business":
                    self.assertEqual([e["tool"] for e in result["events"]
                                      if e["type"] == "tool_result" and e["tool"] != "ticket_context"], expected)
                    if "refund_preview" in expected:
                        self.assertIn("符合模拟退款条件", result["final_answer"])
                        self.assertFalse(result.get("refund_draft"))
                        self.assertNotIn("draft", str(result["events"]))
                    if "create_ticket" in expected:
                        mode = "QUEUE" if "HANDOFF_NOW" in row["actions"] else "REGISTER_ONLY"
                        self.assertEqual(result["intent_flags"]["reception"], mode)
                elif route == "clarify" and prior:
                    self.assertIn("订单", result["final_answer"])

    def test_reply_library(self):
        for options in [*CAPABILITIES.values(), *REPLIES.values()]:
            self.assertGreaterEqual(len(set(options)), 2)
            for answer in options:
                self.assertLessEqual(answer.count("？"), 1)
                self.assertLessEqual(sum(answer.count(end) for end in "。！？"), 2)
                self.assertNotRegex(answer, r"已经|已为|已提交|已取消|保证|承诺|赔偿|验证码|密码|https?://")
        self.assertNotIn("售后", str(chat_options({"chat_kind": "capability", "chat_scope": "lookup"})))
        with self.assertRaises(ValueError):
            chat_options({"chat_kind": "create_ticket", "chat_scope": "order"})

    async def test_unavailable_conflicts_and_undecided_operations(self):
        cases = [
            (TimeoutError(), {}, "稍后重试"),
            (dict(relation="new", goals=[goal("GENERAL"), goal("TICKET_CREATE")], chat_kind="greet"),
             {}, "不能确定"),
            (dict(relation="new", goals=[goal("GENERAL", evidence="谢谢")], chat_kind="thanks"),
             {}, "具体事项"),
        ]
        for status in ("IN_FLIGHT", "UNKNOWN"):
            cases.append((dict(relation="new", goals=[goal("GENERAL", evidence="谢谢啦")], chat_kind="thanks"),
                          dict(private_operations={"previous": {"status": status}}), "待确认"))
        for index, (result, extra, phrase) in enumerate(cases):
            self.adapter.plan = AsyncMock(side_effect=[result])
            state = await self.run_turn(str(index), "谢谢啦", **extra)
            self.assertIn(phrase, state["final_answer"])
            self.assertFalse(state["semantic_grants"])
            self.assertFalse(use_chat_schema.get())
            self.adapter.plan.assert_awaited_once()
        self.assertFalse(self.java.requests)
        self.project.assert_not_called()
        self.retriever.search.assert_not_awaited()

    async def test_mock_rollback_and_legacy_checkpoints(self):
        with patch.dict("os.environ", SERVICE_CHAT_ENABLED="false"):
            result = await self.run_turn("disabled", "谢谢")
            self.assertNotIn("chat_kind", result["turn_intent"])
            self.assertIn("我在，可以帮你", result["final_answer"])
        for version in (2, 3, 4):
            old = await self.run_turn(str(version), "你好", semantic_version=version)
            self.assertNotIn("chat_kind", old["turn_intent"])
        self.project.assert_not_called()
        active = await self.run_turn("enabled", "你好")
        self.assertIn(active["final_answer"], REPLIES["greet"])
        self.project.assert_called_once()
        self.assertEqual(active["chat_kind"], "none")
        self.assertNotIn("options", active)

    async def test_historical_mixed_label_and_ambiguous_reference(self):
        # 重现 E69 的冗余问候标签，D70 则注入人工澄清标注，不能推断模型已经改判。
        for name, number, labels, snippet in (
            ("reception_holdout_78.tsv", 69, ("GENERAL", "HANDOFF_DECLINE"), "这次不为你转接人工"),
            ("action_holdout_78.tsv", 70, ("CLARIFY",), "具体事情"),
        ):
            text = rows(name)[number-1]["text"]
            self.adapter.plan = AsyncMock(return_value=dict(relation="new", chat_kind="none",
                goals=[goal(label, evidence=text) for label in labels]))
            state = await self.run_turn(name, text)
            self.assertIn(snippet, state["final_answer"])
        self.project.assert_not_called()
        self.assertFalse(self.java.requests)
