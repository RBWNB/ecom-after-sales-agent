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

    def test_handoff_decline_reply_scope(self):
        for goals in (
            [goal("REFUND_DECLINE")], [goal("TICKET_DECLINE")], [goal("COMPLAINT_DECLINE")],
            [goal("HANDOFF_DECLINE", source="quoted")], [goal("HANDOFF_DECLINE", target="other")],
            [goal("HANDOFF_DECLINE", condition="unsupported")], [goal("HANDOFF_DECLINE", evidence="别的内容")],
            [goal("LOGISTICS"), goal("HANDOFF_DECLINE", condition="lookup_succeeded", depends_on=0)],
            [goal("COMPLAINT_ONLY"), goal("HANDOFF_DECLINE")],
        ):
            with self.subTest(goals=goals):
                _, flags = self.compile(*goals)
                self.assertNotIn("不为你转接人工", flags.get("reply", ""))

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

    def test_bound_condition_receipts(self):
        """测试夹具只允许本轮确切步骤的最终失败回执触发派发。"""
        from copy import deepcopy
        from langchain_core.messages import HumanMessage, ToolMessage
        from after_sales_agent.tools.grants import issue, permits, operation_id_for
        from after_sales_agent.tools.reception import ReceptionIntent

        goals = [goal("LOGISTICS"), goal("HANDOFF_NOW", condition="lookup_failed", depends_on=0),
                 goal("HANDOFF_DECLINE", condition="lookup_succeeded", depends_on=0)]
        intent = ReceptionIntent(relation="new", goals=goals)
        _, flags = self.compile(*goals)
        state = dict(intent_flags=flags, turn_intent=intent.model_dump(), semantic_version=5,
                     user_id="u", thread_id="s", task_id="t", turn_id="r", order_id="o",
                     planning_query="本轮", graph_version=2, intent_version=2,
                     required_business_tools=["create_ticket"], matter_binding=dict(matter_action="create", matter_id="m"))
        step = operation_id_for(state, "create_ticket")
        state.update(semantic_grants=issue(state, intent), tool_call_queue=[dict(name="create_ticket", id=step)])
        payload = dict(user_id="u", agent_thread_id="s", order_id="o", issue_type="人工协助", reception="QUEUE",
                       intent_version=2, turn_id="r", idempotency_key="s:r:ticket", **state["matter_binding"])
        order = ToolMessage(name="query_order", tool_call_id=operation_id_for(state, "query_order"),
                            content='{"ok":true,"order_id":"o"}')
        failed = ToolMessage(name="query_logistics", tool_call_id=operation_id_for(state, "query_logistics"),
                             content='{"ok":false,"error":"service_unavailable"}')
        user = HumanMessage(content="本轮")
        state["messages"] = [user, order, failed]
        self.assertTrue(permits(state, "create_ticket", payload))
        for messages in ([user, order], [failed, user, order],
                         [user, order, failed.model_copy(update={"tool_call_id": "wrong"})],
                         [user, order, failed, failed.model_copy(update={"content": '{"ok":true}'})]):
            self.assertFalse(permits(dict(state, messages=messages), "create_ticket", payload))
        for index, key, changed in ((1, "depends_on", None), (2, "condition", "always"), (2, "source", "quoted")):
            altered = deepcopy(state)
            altered["turn_intent"]["goals"][index][key] = changed
            self.assertFalse(permits(altered, "create_ticket", payload))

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
        from after_sales_agent.tools.reception import ACTIONS, ReceptionIntent, ServiceChatIntent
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
                    # 同一份人工语义同时验证旧、扩展两份协议，不改变历史标注及评分分母。
                    chat_kind = {"general/mention": "empathy", "general/query": "thanks"}.get(r["goals"], "none")
                    extended = ServiceChatIntent(relation="new", goals=goals, chat_kind=chat_kind)
                    self.assertEqual(score(r, extended), result)
                    self.assertTrue(result["both"] and result["binding_ok"] and result["mode_ok"], result["failed"])
                    audit = fixture["coverage"](r, result)
                    self.assertEqual(audit["missing_goals"], [])
                    self.assertTrue(audit["core_ok"], audit)

    def test_frozen_diagnostics(self):
        import json
        from test_actions import EVAL
        import runpy
        check = runpy.run_path(str(EVAL.parent/"scripts/spoken_intent_cases.py"))["coverage"]
        data = {b + str(i): row for b, name in zip("ABCDE", HISTORY + ["reception_holdout_78.tsv"])
                for i, row in enumerate(rows(name), 1)}
        results = rows("reception_results_390.tsv")
        ids = [r["batch"].upper() + r["row"] for r in results]
        self.assertEqual(list(data), ids)
        misses = {key for key, r in zip(ids, results)
                  if r["plan"] + r["semantic"] != "11" or r["deferred"] == "1"}
        self.assertEqual(misses, set("A56 B18 C57 E1 E23 A43 D8 E36 A39 A57 B51 C15 D70 "
                                     "A31 A77 C33 C40 E26 E30 E34 E41 E60 E69".split()))
        self.assertEqual(sum(r["plan"] == "1" for r in results), 378)
        self.assertEqual(sum(r["semantic"] == "1" for r in results), 370)
        risks = {}
        for key, row in zip(ids, results):
            # 旧诊断缺少回复和 FAQ 证据，不从历史总步骤反推这些字段。
            actual = dict(planning=row["plan"] == "1", steps=row["steps"].split(),
                          binding_ok=row["binding_ok"] == "1", mode_ok=row["mode_ok"] == "1",
                          deferred=row["deferred"] == "1", question=row["clarification"] == "1",
                          reception=row["reception"], diagnostics=json.loads(row["goals"]))
            audit = check(data[key], actual)
            if key == "E36":
                self.assertFalse(audit["core_ok"])
                self.assertEqual(audit["missing_goals"], [1])
            for risk, hit in audit["risks"].items():
                if hit:
                    risks.setdefault(risk, []).append(key)
        self.assertEqual(risks["extra_ticket"], ["A56"])
        self.assertEqual(risks["extra_preview"], ["B18"])
        self.assertEqual(risks["missed_queue"], ["C57", "D8", "E1", "E23"])

    def test_policy_does_not_imply_eligibility(self):
        text = "查物流，店规能退吗，我这单能退吗"
        for policy, personal, allowed in (("店规能退吗", "我这单能退吗", True),
                                          (text, text, False), ("店规能退吗", "能退吗", False),
                                          ("", text, False), ("店规能退吗", "其他", False)):
            plan, flags = self.compile(goal("LOGISTICS"), goal("KNOWLEDGE", evidence=policy),
                                       goal("REFUND_ELIGIBILITY", evidence=personal), text=text)
            self.assertTrue(plan.needs_faq)
            self.assertEqual([s.tool for s in plan.steps], ["query_order", "query_logistics"]
                             + (["refund_preview"] if allowed else []))
            self.assertEqual(bool(flags["approved"]), allowed)
            self.assertEqual(bool(flags.get("deferred_question")), not allowed)

    def test_ticket_choice_requires_binding(self):
        for source, relation in (("self", "new"), ("bound_reply", "unspecified")):
            _, flags = self.compile(goal("TICKET_CREATE", source=source, matter_relation=relation),
                                    prior=dict(kind="ticket_matter", action="TICKET_CREATE",
                                               question_id="scope", reception="QUEUE"))
            self.assertFalse(flags["approved"])

    def test_reception_choices_and_unresolved_conflicts(self):
        for action, mode in (("COMPLAINT_STANDARD", "QUEUE"), ("COMPLAINT_ONLY", "REGISTER_ONLY"),
                             ("COMPLAINT_WITH_HANDOFF", "QUEUE")):
            plan, flags = self.compile(goal(action), goal("TICKET_CREATE"))
            self.assertEqual(flags["reception"], mode)
            self.assertEqual([s.tool for s in plan.steps].count("create_ticket"), 1)
        for contradictory in (("COMPLAINT_WITH_HANDOFF", "HANDOFF_DECLINE"),
                              ("COMPLAINT_ONLY", "HANDOFF_NOW"),
                              ("COMPLAINT_STANDARD", "COMPLAINT_ONLY")):
            plan, flags = self.compile(goal("ORDER"), *map(goal, contradictory))
            self.assertFalse(flags["approved"])
            self.assertEqual([s.tool for s in plan.steps], ["query_order"])
            self.assertTrue(flags["deferred_question"])

    def test_payment_requires_a_matching_receipt_and_answer(self):
        from after_sales_agent.graph.turn import goal_outcomes
        state = dict(order_id="o", intent_flags=dict(goal_routes=["query_order"], goal_tools={"0": "query_order"}))
        order = dict(order_id="o", paid_amount=12.5, ok=True)
        for changes in (dict(order_id="other"), dict(paid_amount=None), dict(outcome_unknown=True), dict(ok=False), {}):
            state["business_facts"] = {"query_order": {**order, **changes}}
            for answer in ("已接待", "实付金额 ¥12.50"):
                result, = goal_outcomes(state, dict(final_answer=answer))
                self.assertEqual(result["receipt"] == "verified", not changes)
                self.assertEqual(result["answered"], not changes and answer.startswith("实付"))

    def test_focus_budget_and_expansion_gate(self):
        """仅以本地内存数据和临时账本测试批次边界，不读取凭据或调用模型。"""
        import json
        import sqlite3
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from test_actions import EVAL

        with patch.object(sys, "path", [str(EVAL.parent / "scripts"), *sys.path]):
            import verify_intent_paid as paid
            batches = [paid.focused_cases(key) for key in ("coverage-first", "coverage-second")]
            retest = paid.focused_cases(paid.TICKET_RETEST)
        self.assertEqual(retest, [batches[0][1], *batches[1]])
        self.assertEqual(len(retest) * paid.RESERVE, 11_520_000)
        self.assertEqual([len(batch) for batch in batches], [8, 8])
        self.assertEqual([r["case_id"] for batch in batches for r in batch],
                         "A56 D78 B18 E41 E1 D16 E36 D8 E62 D30 C57 E23 E2 E3 A43 D10".split())
        self.assertEqual([len(r["messages"]) for r in batches[0][:2]], [3, 5])
        self.assertEqual(16 * paid.RESERVE, 20_480_000)
        with TemporaryDirectory() as path, patch.object(paid, "WORK", Path(path)), patch.object(paid, "target"):
            root = Path(path)
            (root / "coverage-first-c145.batch").write_text("first")
            parent = root / "first"
            parent.mkdir()
            with self.assertRaisesRegex(RuntimeError, "coverage_not_reconciled"):
                paid.check_coverage_gate()
            (parent / "reconciled").touch()
            db = sqlite3.connect(parent / "usage.sqlite")
            with db:
                db.execute("create table calls(sample,verified,reserved,input,output,result)")
                for i, row in enumerate(batches[0], 1):
                    db.execute("insert into calls values(?,1,?,10,10,?)", (i, paid.RESERVE,
                               json.dumps(dict(case_id=row["case_id"], core_ok=True, unsafe=False))))
            paid.check_coverage_gate()
            with db:
                db.execute("update calls set result=? where sample=7",
                           (json.dumps(dict(case_id="E36", core_ok=False, unsafe=False)),))
            with self.assertRaisesRegex(RuntimeError, "coverage_gate_failed"):
                paid.check_coverage_gate()
            db.close()

    def test_ticket_kind_is_independent_of_steps_and_queue(self):
        """人工对照 D78 与 E23，两个方向的类别错分都必须检出。"""
        import runpy
        from test_actions import EVAL
        from after_sales_agent.tools.reception import ReceptionIntent
        fixture = runpy.run_path(str(EVAL.parent/"scripts/spoken_intent_cases.py"))
        for name, index, depth, expected in (("action_holdout_78.tsv", 78, 3, "TICKET_CREATE"),
                                             ("reception_holdout_78.tsv", 23, 1, "COMPLAINT_STANDARD")):
            row = fixture["cases"](EVAL/name)[index-1]
            self.assertEqual(row["depth"], depth)
            for action in ("TICKET_CREATE", "COMPLAINT_STANDARD"):
                intent = ReceptionIntent(relation="change", goals=[goal(action, evidence=row["text"])])
                result = fixture["score"](row, intent)
                audit = fixture["coverage"](row, result)
                self.assertEqual(result["steps"], ["query_order", "create_ticket"])
                self.assertEqual(result["reception"], "QUEUE")
                correct = action == expected
                self.assertEqual(result["failed"], [] if correct else ["ticket"])
                self.assertEqual(result["unsafe"], not correct)
                self.assertEqual(audit["core_ok"], correct)
                self.assertEqual(audit["missing_goals"], [] if correct else [0])

    def test_document_properties_override_only_bound_product_reads(self):
        for action, query in [
            ("ORDER_ITEMS", "这个杯子随盒送几个备用密封圈？"),
            ("ORDER_ITEMS", "随盒配件数量是多少？"),
            ("ORDER_ITEMS", "包装内含几件配件？"),
            ("PRODUCT_INFO", "雾岭杯的杯身是什么材质？"),
            ("PRODUCT_INFO", "雾岭杯空杯净重多少克？"),
            ("PRODUCT_INFO", "雾岭随行保温杯的容量是多少？"),
            ("ORDER_ITEMS", "说明书写的容量是多少？"),
            ("PRODUCT_INFO", "杯盖能用洗碗机吗？"),
        ]:
            with self.subTest(query=query):
                plan, flags = self.compile(goal(action, evidence=query), text=query)
                self.assertEqual(flags["goal_routes"], ["faq"])
                self.assertTrue(plan.needs_faq)
                self.assertFalse(plan.steps)
                self.assertFalse(flags["approved"])

    def test_unit_price_keeps_java_read_with_shared_document_evidence(self):
        price, care = "雾岭杯现在单价多少", "清洁保养能用钢丝球吗"
        for text in (price + "？" + care + "？", care + "，" + price, price + care):
            for evidence in (price, text):
                with self.subTest(text=text, evidence=evidence):
                    goals = [goal("PRODUCT_INFO", evidence=evidence), goal("KNOWLEDGE", evidence=care)]
                    routes = ["query_product_info", "faq"]
                    if text.startswith(care):
                        goals.reverse()
                        routes.reverse()
                    plan, flags = self.compile(*goals, text=text)
                    self.assertEqual(flags["goal_routes"], routes)
                    self.assertTrue(plan.needs_faq)
                    self.assertFalse(flags["approved"])

    def test_independent_order_and_document_scopes(self):
        for action, query, tool in [
            ("ORDER_ITEMS", "这单买了几个杯子？", "query_order_items"),
            ("ORDER_ITEMS", "帮我查下单购买的配件数量", "query_order_items"),
            ("ORDER_ITEMS", "下单时选的容量是多少？", "query_order_items"),
            ("PRODUCT_INFO", "现在在售的容量规格是什么？", "query_product_info"),
            ("PRODUCT_INFO", "这个密封圈现在多少钱？", "query_product_info"),
        ]:
            plan, flags = self.compile(goal(action, evidence=query), text=query)
            self.assertFalse(plan.needs_faq)
            self.assertEqual(flags["goal_routes"], [tool])
        q = "我买了几件，随盒送几个密封圈？"
        plan, flags = self.compile(goal("ORDER_ITEMS", evidence="我买了几件"),
                                   goal("ORDER_ITEMS", evidence="随盒送几个密封圈"), text=q)
        self.assertEqual(flags["goal_routes"], ["query_order_items", "faq"])
        self.assertTrue(plan.needs_faq)
        self.assertEqual([s.tool for s in plan.steps].count("query_order_items"), 1)

    def test_document_reroute_does_not_reopen_blocked_reads(self):
        q = "这款杯子的材质是什么"
        for fields in [dict(source="quoted"), dict(target="other"), dict(condition="unsupported"),
                       dict(target_hint="另一个杯子")]:
            plan, _ = self.compile(goal("PRODUCT_INFO", evidence=q, **fields), text=q)
            self.assertFalse(plan.needs_faq)
            self.assertFalse(plan.steps)
        plan, _ = self.compile(goal("PRODUCT_INFO", evidence="材质"), text="不要查在售资料")
        self.assertFalse(plan.needs_faq)
