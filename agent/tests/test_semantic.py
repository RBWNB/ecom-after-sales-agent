"""冻结上一批计划偏差，使用人工标注的协议夹具。"""
import csv
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError
from after_sales_agent.tools.intent import strict_format, compile_plan
from after_sales_agent.tools.semantic import SemanticIntent

ROWS = list(csv.DictReader((Path(__file__).parents[2]/"eval/spoken_fresh_78.tsv").read_text().splitlines(), delimiter="\t"))
MISSES = (4, 9, 14, 19, 22, 64, 66, 74)


def fixture(index, **changes):
    row = ROWS[index-1]
    goals = []
    for label in row["goals"].split():
        name, _, ref = label.partition("?")
        kind, act, *detail = name.split("/")
        goals.append(dict(kind=kind, act=act, detail=detail[0] if detail else "none",
                          source="self", disposition="explicit" if act == "request" else "inquiry",
                          target="current_order", target_hint="", matter_relation="unspecified",
                          evidence=row["text"], missing=[], condition="lookup_failed" if ref else "always",
                          depends_on=int(ref) if ref else None))
    goals[-1].update(changes)
    return SemanticIntent(relation="new", goals=goals), row["text"]


class ProtocolTests(unittest.TestCase):
    """校验结构和前向依赖，不模拟模型准确率。"""
    def test_schema(self):
        for index in MISSES:
            intent, _ = fixture(index)
            self.assertEqual(intent, SemanticIntent.model_validate_json(intent.model_dump_json()))
        self.assertNotIn("$ref", str(strict_format(SemanticIntent)))
        for invalid in (dict(depends_on=1), dict(authorized=True), dict(source="tool")):
            with self.assertRaises(ValidationError):
                fixture(19, **invalid)

    def test_plans(self):
        tools = dict(O="query_order", P="query_product_info", T="query_ticket_status",
                     C="create_ticket", L="query_logistics", F="refund_preview")
        with patch("after_sales_agent.tools.intent.ticket_permission", side_effect=AssertionError), \
             patch("after_sales_agent.tools.intent.refund_permission", side_effect=AssertionError):
            for index in MISSES:
                changes = {4: ["product"], 9: ["matter"], 74: ["target"]}
                plan, _ = compile_plan(*fixture(index, missing=changes.get(index, [])), live=True, bound_order=True)
                self.assertEqual([step.tool for step in plan.steps],
                                 [tools[t] for t in ROWS[index-1]["plan"].split() if t in tools])

    def test_no_grant(self):
        for changes in (dict(source="reported"), dict(source="bound_reply"), dict(target="other"),
                        dict(evidence="伪造"), dict(condition="unsupported"), dict(disposition="withdrawn")):
            plan, _ = compile_plan(*fixture(14, **changes), live=True, bound_order=True)
            self.assertFalse(plan.steps)
        intent, text = fixture(14)
        plan, _ = compile_plan(intent, f"说明上写着「{text}」", live=True, bound_order=True)
        self.assertFalse(plan.steps)
        plan, flags = compile_plan(*fixture(19, missing=["authorization"]), live=True, bound_order=True)
        self.assertEqual([step.tool for step in plan.steps], ["query_order", "query_logistics"])
        self.assertIn("deferred_question", flags)

    def test_grant_scope(self):
        from langchain_core.messages import HumanMessage, ToolMessage
        from after_sales_agent.tools.grants import issue, permits, operation_id_for
        intent, text = fixture(14)
        _, flags = compile_plan(intent, text, live=True, bound_order=True)
        state = dict(intent_flags=flags, user_id="u", thread_id="s", task_id="t", turn_id="r", order_id="o",
                     planning_query=text, graph_version=2, intent_version=2, required_business_tools=["create_ticket"])
        step = operation_id_for(state, "create_ticket")
        state.update(semantic_grants=issue(state, intent), tool_call_queue=[dict(name="create_ticket", id=step)],
                     messages=[HumanMessage(content=text), ToolMessage(name="query_order",
                     tool_call_id=operation_id_for(state, "query_order"), content='{"ok":true,"order_id":"o"}')],
                     matter_binding=dict(matter_action="create", matter_id="m"))
        payload = dict(user_id="u", agent_thread_id="s", order_id="o", issue_type="人工协助", reception="QUEUE",
                       intent_version=2, turn_id="r", idempotency_key="s:r:ticket", **state["matter_binding"])
        self.assertTrue(permits(state, "create_ticket", payload))
        for key in ("order_id", "reception", "matter_id", "turn_id", "issue_type"):
            self.assertFalse(permits(state, "create_ticket", {**payload, key: "changed"}))
        for changes in (dict(thread_id="other"), dict(private_operations={step: {}}),
                        dict(tool_call_queue=[]), dict(semantic_grants={})):
            self.assertFalse(permits({**state, **changes}, "create_ticket", payload))

        state["semantic_grants"][step]["spans"][0][0] = -1
        self.assertFalse(permits(state, "create_ticket", payload))

    def test_candidates(self):
        from after_sales_agent.graph.ticket_matters import resolve_read, semantic_selection
        row = dict(ticket_id="t", matter_id="m", order_id="o", public_label="投诉", status="处理", updated_at="今天")
        state = dict(order_id="o", intent_flags=dict(matter_relation="same", matter_hint=""))
        for rows in ([], [dict(row, order_id="other")], [row, dict(row, ticket_id="v")]):
            self.assertIsNone(semantic_selection(state, rows)[0])
        self.assertEqual(semantic_selection(state, [row])[0]["matter_id"], "m")
        page = dict(records=[row], summary="进度")
        self.assertIn("编号", resolve_read("query_ticket_status", page, "破损")["summary"])
        self.assertIn("编号", resolve_read("query_ticket_status", dict(page, truncated=True), "投诉")["summary"])
        self.assertIn("确认款式", resolve_read("query_product_info", page, "轻便款")["summary"])


@patch.dict("os.environ", AFTER_SALES_AUTH_MODE="sa-token")
class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    """由测试替身记录真实组图的工具调用，不发送外部请求。"""

    async def test_condition(self):
        await self.check_condition(3)

    async def test_action_condition(self):
        await self.check_condition(4)
        await self.check_condition(4, unverified=True)
        await self.check_condition(5)
        await self.check_condition(5, unverified=True)

    async def check_condition(self, version, unverified=False):
        from unittest.mock import AsyncMock
        from langchain_core.messages import HumanMessage
        from langgraph.checkpoint.memory import MemorySaver
        from after_sales_agent.graph import build_graph
        from after_sales_agent.models import MockModelAdapter
        from test_conversations import FakeJava, ORDER, Response, EmptyRetriever
        for code in ("success", "service_unavailable", "business_rejected", "execution_budget", "unknown"):
            java = FakeJava()
            original = java.post

            async def post(path, payload):
                if path.endswith("logistics/query") and code != "success":
                    return Response(dict(ok=False, error="service_unavailable" if code == "unknown" else code,
                                         outcome_unknown=code == "unknown"))
                return await original(path, payload)

            java.post = post
            intent, text = fixture(19)
            if version in (4, 5):
                from after_sales_agent.tools.actions import ActionIntent
                from after_sales_agent.tools.reception import ReceptionIntent
                schema = ReceptionIntent if version == 5 else ActionIntent
                from test_actions import goal
                intent = schema(relation="new", goals=[goal("LOGISTICS", evidence=text),
                    goal("HANDOFF_NOW", condition="lookup_failed", depends_on=0, evidence="" if unverified else text)])
            adapter = MockModelAdapter()
            adapter.plan = AsyncMock(return_value=intent)
            graph = build_graph(adapter, MemorySaver(), faq_retriever=EmptyRetriever(), business_client_factory=java.client)
            with patch("after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock, return_value={}), \
                 patch("after_sales_agent.tools.intent.ticket_permission", side_effect=AssertionError):
                result = await graph.ainvoke(dict(messages=[HumanMessage(content=text)], planning_query=text,
                    semantic_version=version, graph_version=2, intent_version=2, user_id="demo-user", thread_id=code,
                    turn_id="first", task_id="first", order_id=ORDER), {"configurable": {"thread_id": code}})
            if unverified:
                self.assertEqual(bool(result.get("pending_question")), code == "service_unavailable")
            self.assertEqual(len(java.matters), int(not unverified and code == "service_unavailable"), (code, result.get("final_answer")))
            self.assertNotIn("semantic_grants", str(result["events"]))

    async def test_restart_approval_without_replanning(self):
        with patch("after_sales_agent.tools.intent.refund_permission", side_effect=AssertionError):
            for action in ("confirm", "cancel"):
                await self.check_resume(action, 3)
                await self.check_resume(action, 4)
                await self.check_resume(action, 5)

    async def check_resume(self, action, version):
        from langchain_core.messages import HumanMessage
        from after_sales_agent.graph import build_graph
        from after_sales_agent.models import MockModelAdapter
        from test_conversations import FakeJava, ORDER, EmptyRetriever
        from tempfile import TemporaryDirectory
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        from langgraph.types import Command
        from unittest.mock import patch
        handoff = patch("after_sales_agent.services.handoffs.HandoffClient.request", new_callable=AsyncMock)
        handoff.start().return_value = {}
        self.addCleanup(handoff.stop)
        java = FakeJava()
        adapter = MockModelAdapter()
        intent, text = fixture(22)
        if version in (4, 5):
            from after_sales_agent.tools.actions import ActionIntent
            from after_sales_agent.tools.reception import ReceptionIntent
            schema = ReceptionIntent if version == 5 else ActionIntent
            from test_actions import goal
            intent = schema(relation="new", goals=[goal("REFUND_APPLY", evidence=text),
                                                        goal("COMPLAINT_STANDARD" if version == 5 else "COMPLAINT_FILE", evidence=text)])
        adapter.plan = AsyncMock(return_value=intent)
        cfg = {"configurable": {"thread_id": "restart"}}
        with TemporaryDirectory() as root:
            path = root + "/graph.sqlite"
            async with AsyncSqliteSaver.from_conn_string(path) as saver:
                graph = build_graph(adapter, saver, faq_retriever=EmptyRetriever(), business_client_factory=java.client)
                result = await graph.ainvoke(dict(messages=[HumanMessage(content=text)], semantic_version=version,
                    graph_version=2, intent_version=2, user_id="demo-user", thread_id="restart",
                    turn_id="first", task_id="first", order_id=ORDER), cfg)
                self.assertTrue(result["__interrupt__"])
                self.assertFalse(java.refunds or java.matters)
            with patch.dict("os.environ", UNIFIED_INTENT_ENABLED="false", DOMAIN_SUBGRAPHS_ENABLED="false"):
                async with AsyncSqliteSaver.from_conn_string(path) as saver:
                    graph = build_graph(adapter, saver, faq_retriever=EmptyRetriever(), business_client_factory=java.client)
                    result = await graph.ainvoke(Command(resume={"action": action}), cfg)
                    self.assertEqual(result["graph_version"], 2)
                    self.assertEqual((len(java.refunds), len(java.matters)), (int(action == "confirm"), 1))
                    adapter.plan.assert_awaited_once()

    async def test_bound_handoff_reply(self):
        from langchain_core.messages import HumanMessage
        from after_sales_agent.graph.interpret import build_interpret_node
        from after_sales_agent.models import MockModelAdapter
        from test_conversations import ORDER
        intent, text = fixture(14, missing=["authorization"], act="unclear", disposition="uncertain")
        answer, _ = fixture(14, source="bound_reply", evidence="嗯好")
        adapter = MockModelAdapter()
        adapter.plan = AsyncMock(side_effect=[intent, answer, answer])
        node = build_interpret_node(adapter, None)
        state = dict(messages=[HumanMessage(content=text)], planning_query=text,
                     semantic_version=3, graph_version=2, intent_version=2, user_id="demo-user", thread_id="bound",
                     turn_id="first", task_id="first", order_id=ORDER)
        question = (await node(state))["pending_question"]
        self.assertEqual(question["kind"], "human_authorization")
        state.update(messages=[HumanMessage(content="嗯好")], planning_query="嗯好", turn_id="second")
        self.assertFalse((await node(state))["semantic_grants"])
        state["prior_question"] = question
        result = await node(state)
        grant, = result["semantic_grants"].values()
        self.assertEqual(grant["question"], question["question_id"])
