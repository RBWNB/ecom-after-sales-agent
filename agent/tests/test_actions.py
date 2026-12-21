"""第四版动作协议的冻结回归与执行边界。"""
import csv
from pathlib import Path
import unittest

EVAL = Path(__file__).resolve().parents[2] / "eval"
SOURCES = ["spoken_intent_78.tsv", "spoken_fresh_78.tsv", "semantic_holdout_78.tsv"]


def rows(name):
    return list(csv.DictReader((EVAL/name).read_text().splitlines(), delimiter="\t"))


class BaselineTests(unittest.TestCase):
    """校验三组历史样例完整性，禁止删除失败分母。"""
    def test_frozen(self):
        from collections import Counter
        records = rows("semantic_results_234.tsv")
        self.assertEqual(Counter(r["semantic"] + r["plan"] for r in records),
                         {"11": 173, "10": 35, "00": 18, "01": 8})
        for batch, source in zip("abc", SOURCES):
            self.assertEqual(len(rows(source)), 78)
            self.assertEqual([int(r["row"]) for r in records if r["batch"] == batch], list(range(1, 79)))


def goal(action, **changes):
    return {**dict(action=action, source="self", target="current_order", target_hint="", evidence="本轮",
                   condition="always", depends_on=None, matter_relation="unspecified"), **changes}


class ActionTests(unittest.TestCase):
    """人工结构化动作夹具，不表示真实模型理解能力。"""
    def test_schema(self):
        from after_sales_agent.tools.actions import ActionIntent, LABELS
        from after_sales_agent.tools.intent import strict_format
        from pydantic import ValidationError
        schema = strict_format(ActionIntent)
        self.assertNotIn("$ref", str(schema))
        for name in LABELS:
            value = ActionIntent(relation="new", goals=[goal(name)])
            self.assertEqual(value, ActionIntent.model_validate_json(value.model_dump_json()))
        for invalid in (goal("submit_refund"), goal("ORDER", authorized=True),
                        goal("HANDOFF_NOW", condition="lookup_failed", depends_on=0)):
            with self.assertRaises(ValidationError):
                ActionIntent(relation="new", goals=[invalid])

    def test_read_isolation(self):
        from after_sales_agent.tools.intent import compile_plan
        from after_sales_agent.tools.actions import ActionIntent
        for changes in (dict(source="quoted"), dict(target="other"), dict(evidence="伪造")):
            intent = ActionIntent(relation="new", goals=[
                goal("LOGISTICS", target_hint="无关提示"), goal("HANDOFF_NOW", **changes), goal("KNOWLEDGE")])
            plan, flags = compile_plan(intent, "本轮", live=True, bound_order=True)
            self.assertEqual([s.tool for s in plan.steps], ["query_order", "query_logistics"])
            self.assertTrue(plan.needs_faq)
            self.assertTrue(flags["blocked"].get("1"))
            self.assertFalse(flags["approved"])

    def test_frozen_compilation(self):
        import runpy
        from after_sales_agent.tools.actions import ActionIntent, LABELS
        score = runpy.run_path(str(EVAL.parent/"scripts/spoken_intent_cases.py"))["score"]
        inverse = {v: k for k, v in LABELS.items()}
        for source in SOURCES:
            for index, row in enumerate(rows(source), 1):
                with self.subTest(source=source, index=index):
                    goals = []
                    for item in row["goals"].split():
                        label, _, ref = item.partition("?")
                        condition = ("lookup_failed" if ref else "unsupported"
                                     if row["plan"] == "clarify" and "/request" in label else "always")
                        goals.append(goal(inverse[label], evidence=row["text"], condition=condition,
                                          depends_on=int(ref) if ref else None))
                    intent = ActionIntent(relation="new", goals=goals)
                    row.update(prior=None, depth=1)
                    result = score(row, intent)
                    self.assertTrue(result["both"], result["failed"])
                    self.assertNotIn(row["text"], str(result["diagnostics"]))

    def test_conflicts(self):
        from after_sales_agent.tools.actions import ActionIntent
        from after_sales_agent.tools.intent import compile_plan
        for goals in ([goal("HANDOFF_NOW"), goal("HANDOFF_GUIDE")],
                      [goal("HANDOFF_NOW"), goal("HANDOFF_DECLINE")],
                      [goal("COMPLAINT_FILE", source="quoted")],
                      [goal("HANDOFF_NOW", source="bound_reply")],
                      [goal("REFUND_APPLY"), goal("REFUND_DECLINE")],
                      [goal("REFUND_APPLY", source="bound_reply")],
                      [goal("HANDOFF_NOW", condition="unsupported")]):
            intent = ActionIntent(relation="new", goals=goals)
            plan, flags = compile_plan(intent, "本轮", live=True, bound_order=True)
            self.assertFalse(plan.steps)
            self.assertFalse(flags["approved"])
