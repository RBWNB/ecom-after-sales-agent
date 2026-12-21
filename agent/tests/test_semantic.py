"""冻结上一批计划偏差，使用人工标注的协议夹具。"""
import csv
from pathlib import Path
import unittest
from unittest.mock import patch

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
