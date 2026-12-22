"""第五版回归夹具仅验证结构和业务边界，不代表真实模型输出。"""
from collections import Counter
from unittest import TestCase

from test_actions import SOURCES, rows, goal

HISTORY = [*SOURCES, "action_holdout_78.tsv"]


class ReceptionTests(TestCase):
    """保留第四版 312 轮评分分母及接待风险样例。"""
    def test_baseline(self):
        results = rows("action_results_312.tsv")
        self.assertEqual(Counter(r["semantic"] + r["plan"] for r in results),
                         {"11": 292, "10": 3, "01": 5, "00": 12})
        cases = [r for name in HISTORY for r in rows(name)]
        self.assertEqual(len(cases), 312)
        self.assertEqual(sum("ifL" in r["plan"] for r in cases), 18)
        self.assertEqual(sum("register" in r["plan"] for r in cases), 12)
        self.assertEqual(sum("queue complaint" in r["plan"] for r in cases), 15)

    def test_closed_schema(self):
        from pydantic import ValidationError
        from after_sales_agent.tools.intent import strict_format
        from after_sales_agent.tools.reception import ReceptionIntent, COMPLAINTS
        schema = strict_format(ReceptionIntent)
        self.assertNotIn("$ref", str(schema))
        for choice in COMPLAINTS:
            obj = ReceptionIntent(relation="new", goals=[goal(choice)])
            self.assertEqual(obj.goals[0].kind, "complaint")
        for bad in (goal("COMPLAINT_FILE"), goal("COMPLAINT_STANDARD", reception="QUEUE")):
            with self.assertRaises(ValidationError):
                ReceptionIntent(relation="new", goals=[bad])

    def compile(self, *goals, prior=None, text="本轮"):
        from after_sales_agent.tools.intent import compile_plan
        from after_sales_agent.tools.reception import ReceptionIntent
        return compile_plan(ReceptionIntent(relation="new", goals=list(goals)), text,
                            live=True, bound_order=True, continuation=prior)

    def test_conditional_refusal(self):
        from pydantic import ValidationError
        for action, condition, ref in (("HANDOFF_DECLINE", "lookup_failed", 0),
                                       ("HANDOFF_DECLINE", "always", None),
                                       ("HANDOFF_NOW", "lookup_succeeded", 0),
                                       ("HANDOFF_NOW", "always", 0),
                                       ("HANDOFF_NOW", "lookup_failed", None)):
            plan, flags = self.compile(goal("LOGISTICS"), goal(action, condition=condition, depends_on=ref))
            self.assertEqual([s.tool for s in plan.steps], ["query_order", "query_logistics"])
            self.assertFalse(flags.get("ask_on_failure") or flags["approved"])
        for ref in (-1, 1, 2):
            with self.assertRaises(ValidationError):
                self.compile(goal("LOGISTICS"), goal("HANDOFF_NOW", condition="lookup_failed", depends_on=ref))

    def test_reception_and_conflicts(self):
        for action, expected in (("COMPLAINT_STANDARD", "QUEUE"), ("COMPLAINT_WITH_HANDOFF", "QUEUE"),
                                 ("COMPLAINT_ONLY", "REGISTER_ONLY")):
            plan, f = self.compile(goal(action))
            self.assertEqual(f["reception"], expected)
            self.assertEqual([s.tool for s in plan.steps], ["query_order", "create_ticket"])
        _, f = self.compile(goal("COMPLAINT_DECLINE"), goal("HANDOFF_NOW"))
        self.assertEqual((f["ticket_kind"], f["reception"]), ("人工协助", "QUEUE"))
        plan, f = self.compile(goal("TICKET_CREATE"), goal("ORDER_ITEMS"), goal("COMPLAINT_ONLY"))
        self.assertEqual(f["approved"]["create_ticket"], [2, 0])
        self.assertEqual([s.tool for s in plan.steps], ["query_order", "query_order_items", "create_ticket"])
        self.assertEqual(f["reception"], "REGISTER_ONLY")
        for pair in [(goal("TICKET_CREATE", matter_relation="new"), goal("COMPLAINT_ONLY")),
                     (goal("HANDOFF_NOW"), goal("COMPLAINT_ONLY")),
                     (goal("TICKET_DECLINE"), goal("HANDOFF_NOW")),
                     (goal("COMPLAINT_STANDARD"), goal("HANDOFF_DECLINE")),
                     (goal("COMPLAINT_ONLY", target="other"), goal("ORDER"))]:
            _, flags = self.compile(*pair)
            self.assertFalse(flags["approved"])

    def test_complementary(self):
        yes = goal("HANDOFF_NOW", condition="lookup_failed", depends_on=0)
        for branch in ("always", "lookup_failed", "lookup_succeeded"):
            no = goal("HANDOFF_DECLINE", condition=branch, depends_on=None if branch == "always" else 0)
            _, f = self.compile(goal("LOGISTICS"), yes, no)
            if branch == "lookup_succeeded":
                self.assertEqual(f["approved"]["create_ticket"], [1, 2])
            else:
                self.assertFalse(f["approved"])

    def test_scoped_choice(self):
        plan, f = self.compile(goal("COMPLAINT_RECEPTION_UNCLEAR"))
        self.assertTrue(plan.question and f["reception_choice"])
        prior = dict(kind="complaint_reception", question_id="id")
        for name in ("COMPLAINT_STANDARD", "HANDOFF_NOW", "COMPLAINT_ONLY", "COMPLAINT_WITH_HANDOFF"):
            _, f = self.compile(goal(name, source="bound_reply"), prior=prior)
            self.assertEqual(bool(f["approved"]), name in ("COMPLAINT_ONLY", "COMPLAINT_WITH_HANDOFF"))
        previous = dict(kind="ticket_matter", action="COMPLAINT_ONLY", question_id="matter", reception="REGISTER_ONLY")
        _, f = self.compile(goal("COMPLAINT_STANDARD", matter_relation="same"), prior=previous)
        self.assertFalse(f["approved"])
        _, f = self.compile(goal("COMPLAINT_ONLY", source="bound_reply", matter_relation="new"), prior=previous)
        self.assertEqual(f["reception"], "REGISTER_ONLY")

    def test_all_frozen_targets(self):
        import runpy
        from test_actions import EVAL
        from after_sales_agent.tools.reception import ACTIONS, ReceptionIntent
        fixture = runpy.run_path(str(EVAL.parent/"scripts/spoken_intent_cases.py"))
        score = fixture["score"]
        inverse = {v: k for k, v in ACTIONS.items()}
        for name in [*HISTORY, "reception_holdout_78.tsv"]:
            for index, r in enumerate(fixture["cases"](EVAL/name), 1):
                with self.subTest(name=name, row=index):
                    goals = []
                    labels = r["goals"].split()
                    paired = "complaint/request" in labels and "handoff/request" in labels
                    for label in labels:
                        if paired and label == "handoff/request":
                            continue
                        key, _, ref = label.partition("?")
                        if key == "handoff/decline" and "register" in r["plan"]:
                            continue
                        action = inverse[key]
                        if key == "complaint/request":
                            action = ("COMPLAINT_ONLY" if "register" in r["plan"] else
                                      "COMPLAINT_WITH_HANDOFF" if paired else "COMPLAINT_STANDARD")
                        condition = ("lookup_failed" if ref else "unsupported"
                                     if r["plan"] == "clarify" and "/request" in key else "always")
                        choice = (r["prior"] or {}).get("kind") == "complaint_reception"
                        goals.append(goal(action, evidence=r["text"], condition=condition,
                                          source="bound_reply" if choice else "self",
                                          depends_on=int(ref) if ref else None))
                    result = score(r, ReceptionIntent(relation="new", goals=goals))
                    self.assertTrue(result["both"] and result["binding_ok"] and result["mode_ok"], result["failed"])
