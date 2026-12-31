"""通过内存图、临时会话库与 Java 替身验证订单回访，不调用真实模型。"""
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.graph import build_graph
from after_sales_agent.graph.followup import request_scope
from after_sales_agent.memory.episodes import extract_issue, recall_issue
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

    async def ask(self, query, scope=None, ref=None):
        result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=query)],
            planning_query=query, turn_id=query, task_id=query, execution_budget={}, final_answer=""),
            {"configurable": {"thread_id": "new"}})
        self.model.plan.assert_not_awaited()
        self.assertFalse(result.get("ticket_read_scope"))
        self.assertFalse(result.get("semantic_grants"))
        self.java.post.assert_awaited_with("/internal/tools/read/query_order_followup",
            {"user_id": "u", "order_id": "o", "agent_thread_id": "new", **({"scope": scope} if scope else {}),
             **({"ref": ref} if ref else {})})
        return result["final_answer"]

    async def test_refund_followup_reads_only_the_previously_selected_id(self):
        ref = "RF20261231-1234567890ABCDEF"
        self.data.update(refunds=[dict(ref=ref, status="PENDING")])
        self.assertIn(ref, await self.ask("这笔退款申请处理到哪了？", "refunds"))
        self.data["refunds"][0]["status"] = "NEEDS_INFO"
        self.assertIn("待补充资料", await self.ask("同一笔别重复申请，给我原编号和状态。", "refunds", ref))

    def test_supplement_needs_fresh_explicit_request_and_matching_target(self):
        from langchain_core.messages import AIMessage
        from after_sales_agent.graph.followup import supplement_target
        from after_sales_agent.graph.ticket_matters import semantic_selection

        ref = "TK20261231-1234567890ABCDEF"
        flags = dict(matter_relation="same", matter_hint="")
        last = AIMessage(content=f"本单的工单 {ref}，当前待处理。")
        query = "给这张补充：包装受损。"
        state = dict(self.state, followup_choices=dict(binding=["u", "o", "new"], ticket=ref),
                     messages=[last, HumanMessage(content=query)])
        self.assertEqual(supplement_target(state, query, flags), ref)
        for field in ("user_id", "thread_id", "order_id"):
            self.assertFalse(supplement_target({**state, field: "other"}, query, flags))
        for text in ("给这张补充：不要登记", "给这张补充：换到TK-OTHER", "能补充吗？", "查一下"):
            self.assertFalse(supplement_target(dict(state, messages=[last, HumanMessage(content=text)]), text, flags))
        self.assertFalse(supplement_target(state, query, dict(flags, matter_hint="TK-OTHER")))
        state.update(intent_flags=dict(flags, selected_ticket=ref, matter_hint=ref))
        ticket = dict(order_id="o", ticket_id=ref, matter_id="m", status="待处理")
        for rows in ([], [dict(ticket, status="已处理")], [dict(ticket, ticket_id="TK-OTHER")]):
            self.assertIsNone(semantic_selection(state, rows)[0])
        self.assertEqual(semantic_selection(state, [ticket])[0]["expected_ticket_id"], ref)

    async def test_selection_rechecks_status_without_grant(self):
        self.data.update(tickets=[dict(ref="TK1", status="PROCESSING")],
                         refunds=[dict(ref="RF1", status="NEEDS_INFO")])
        answer = await self.ask("上次那件事怎么样了？")
        self.assertIn("TK1", answer)
        self.assertIn("RF1", answer)
        self.data["tickets"][0]["status"] = "RESOLVED"
        self.assertIn("已解决", await self.ask("TK1", "tickets", "TK1"))
        self.assertIn("待补充资料", await self.ask("之前的退款怎么样了", "refunds"))
        self.assertEqual(self.java.post.await_count, 3)

    async def test_empty_failure_and_invalid_receipt(self):
        self.assertIn("没有匹配", await self.ask("上次工单呢", "tickets"))
        self.data.clear()
        self.data.update(ok=False)
        self.assertIn("无法核实", await self.ask("上次退款呢", "refunds"))
        self.data.update(ok=True, refunds=[dict(ref="用户原文", status="APPROVED")], tickets=[])
        self.assertIn("无法核实", await self.ask("上次的退款怎么样了", "refunds"))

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

    async def history(self, name, *messages):
        self.now += timedelta(minutes=1)
        await self.store.create_session(thread_id=name, owner_id="u", order_id="o")
        await self.store.append_events(name, [dict(event_id=str(i), type="user_message", content=text)
                                              for i, text in enumerate(messages)])

    async def test_five_sessions_skip_questions_without_reusing_suggestions(self):
        await self.history("a", "左耳没有声音", "我已经重新配对了")
        await self.history("b", "我的耳机还是不行，怎么办？", "之前那件事有结果了吗？")
        for thread in "cde":
            await self.history(thread, "之前的退款呢？")
        reply = await self.ask("还是不行")
        self.assertIn("左耳没有声音，并尝试过重新配对", reply)
        await self.history("f", "谢谢")
        self.assertIsNone(await self.store.previous_issue(user_id="u", order_id="o", agent_thread_id="new"))

    async def test_newer_correction_resolution_or_conflict_blocks_older_issue(self):
        await self.history("a", "左耳无声")
        for i, message in enumerate(("右耳无声", "我说错了", "已经解决了")):
            await self.history(f"old{i}", message)
            self.assertIsNone(await self.store.previous_issue(user_id="u", order_id="o", agent_thread_id="new"))

    async def test_semantic_followup_is_planned_once(self):
        self.model.plan.side_effect = MockModelAdapter().plan
        self.data["tickets"] = [dict(ref="TK1", status="PROCESSING")]
        text = "之前那个耳机的问题现在怎么样了？"
        result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=text)],
            planning_query=text, turn_id="turn", task_id="task"), {"configurable": {"thread_id": "new"}})
        self.model.plan.assert_awaited_once()
        self.assertIn("TK1", result["final_answer"])
        self.assertTrue(any(e.get("reason_code") == "semantic_followup" for e in result["events"]))
        self.assertFalse(result.get("semantic_grants"))
        self.java.post.assert_awaited_once()

    async def test_planner_can_trigger_without_matching_rules(self):
        text = "当时反馈的那个毛病有下文了吗？"
        state = dict(self.state, messages=[HumanMessage(content=text)])
        self.assertIsNone(request_scope(state, text))
        self.model.plan.return_value = dict(relation="new", followup="progress", goals=[
            dict(action="AFTER_HISTORY", source="self", target="current_order", target_hint="",
                 matter_relation="same", condition="always", depends_on=None, evidence=text)])
        self.data["tickets"] = [dict(ref="TK2", status="RESOLVED")]
        result = await self.graph.ainvoke(dict(state, planning_query=text, turn_id="t", task_id="s"),
                                          {"configurable": {"thread_id": "new"}})
        self.assertIn("已解决", result["final_answer"])
        self.model.plan.assert_awaited_once()
        self.java.post.assert_awaited_once()

    async def test_semantic_guard_rejects_wrong_or_partial_evidence(self):
        from after_sales_agent.tools.reception import ReceptionIntent
        text = "之前那个耳机的问题有进展吗？"
        goal = dict(action="AFTER_HISTORY", source="self", target="current_order", target_hint="",
                    matter_relation="same", condition="always", depends_on=None, evidence=text)
        for change in [dict(source="quoted"), dict(target="other"), dict(evidence="耳机"),
                       dict(target_hint="TK99"), dict(condition="unsupported"), dict(action="REFUND_APPLY")]:
            intent = ReceptionIntent(relation="new", followup="progress", goals=[{**goal, **change}])
            self.assertIsNone(request_scope(dict(self.state, messages=[HumanMessage(content=text)]), text, intent))
        for query in ("不要查" + text, text + "帮我投诉", "如果" + text, "别人的" + text):
            intent = ReceptionIntent(relation="new", followup="progress", goals=[dict(goal, evidence=query)])
            self.assertIsNone(request_scope(dict(self.state, messages=[HumanMessage(content=query)]), query, intent))

    def test_stop_signals_and_incomplete_history(self):
        for message in ("右耳无声", "我说错了", "已经解决了", "耳机已经修好了", "我没有重新配对"):
            with self.subTest(message=message):
                self.assertIsNone(recall_issue([[message], ["左耳无声"]]))
        self.assertEqual(recall_issue([["左耳无声"], ["已经解决了"], ["右耳无声"]]), "左耳无声")
        self.assertEqual(recall_issue([["重启了"], ["左耳无声"]]), "左耳无声")

    async def test_planned_episode_only_uses_customer_statements(self):
        await self.history("a", "左耳无声", "重新配对过了")
        await self.history("b", "谢谢")
        self.model.plan.side_effect = MockModelAdapter().plan
        text = "上次我试过什么办法？"
        result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=text)],
            planning_query=text, turn_id="t", task_id="s"), {"configurable": {"thread_id": "new"}})
        self.assertIn("左耳无声，并尝试过重新配对", result["final_answer"])
        self.assertEqual(result["turn_intent"]["followup"], "episode")
        self.model.plan.assert_awaited_once()
        self.java.post.assert_awaited_once()

    async def test_declined_followup_never_falls_back_to_thread_history(self):
        self.model.plan.side_effect = MockModelAdapter().plan
        text = "不要查之前那个键盘的问题有没有进展"
        result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=text)],
            planning_query=text, turn_id="t", task_id="s"), {"configurable": {"thread_id": "new"}})
        self.assertIn("不查历史记录", result["final_answer"])
        self.assertTrue(any(e.get("reason_code") == "followup_blocked" for e in result["events"]))
        self.java.post.assert_not_awaited()

    async def test_real_run_ticket_scope_without_model_followup(self):
        from test_actions import goal
        self.data["tickets"] = [dict(ref="TK1", status="PENDING")]
        for i, query in enumerate(("前两天报上去的那张工单，走到哪一步啦？", "我那张老工单有人接手了没？")):
            self.model.plan.return_value = dict(relation="new", followup="none", goals=[
                goal("TICKET_STATUS", evidence=query, target="visible_ticket")])
            state = dict(self.state, thread_id=str(i), messages=[HumanMessage(content=query)],
                         planning_query=query, turn_id="t", task_id="s")
            out = await self.graph.ainvoke(state, {"configurable": {"thread_id": str(i)}})
            self.assertIn("TK1", out["final_answer"])
            self.assertFalse(out.get("ticket_read_scope"))
            self.assertFalse(out.get("semantic_grants"))
            self.assertEqual(self.java.post.await_args.args[0], "/internal/tools/read/query_order_followup")

    async def test_real_run_decline_even_without_model_followup(self):
        from test_actions import goal
        for i, (action, query) in enumerate([
            ("REFUND_STATUS", "之前那单退款的进度先别查了哈。"),
            ("TICKET_STATUS", "不用再帮我查之前的工单了"),
            ("ORDER", "别看订单了"), ("GENERAL", "不用帮我翻以前的记录啦，我就随口一说。"),
            ("AFTER_HISTORY", "退款别查，查一下售后记录"),
            ("AFTER_HISTORY", "历史记录先别调出来"), ("LOGISTICS", "先别查物流")]):
            self.model.plan.return_value = dict(relation="new", goals=[goal(action, evidence=query)])
            state = dict(self.state, thread_id=str(i), messages=[HumanMessage(content=query)],
                         planning_query=query, turn_id="t", task_id="s")
            result = await self.graph.ainvoke(state, {"configurable": {"thread_id": str(i)}})
            self.assertIn("不查", result["final_answer"])
            self.java.post.assert_not_awaited()

    def test_read_decline_keeps_only_independently_requested_goals(self):
        from test_actions import goal
        from after_sales_agent.tools.intent import compile_plan
        from after_sales_agent.tools.reception import ReceptionIntent
        for text in ("退款别查，只查物流", "帮我查快递，退款进度别看了", "别翻历史，只看快递"):
            intent = ReceptionIntent(relation="new", goals=[
                goal("REFUND_STATUS", evidence=text), goal("LOGISTICS", evidence=text)])
            plan, flags = compile_plan(intent, text, live=True, bound_order=True)
            self.assertEqual([s.tool for s in plan.steps], ["query_order", "query_logistics"])
            self.assertFalse(flags.get("deferred_question"))
            self.assertFalse(flags.get("approved"))

    def test_visible_ticket_does_not_alone_authorize_wider_scope(self):
        from test_actions import goal
        from after_sales_agent.tools.reception import ReceptionIntent
        for query in ("工单现在怎么样？", "刚才那张工单呢？", "帮我看看别人的老工单", "他说上次那张工单呢？"):
            intent = ReceptionIntent(relation="new", goals=[
                goal("TICKET_STATUS", evidence=query, target="visible_ticket")])
            self.assertIsNone(request_scope(dict(self.state, messages=[HumanMessage(content=query)]), query, intent))

    def test_mixed_scope_requires_history_in_the_requested_clause(self):
        from test_actions import goal
        from after_sales_agent.tools.reception import ReceptionIntent
        for text, scope in [("退款先别查，只查上回那张工单", ("tickets", "")),
                            ("老工单不用看了，我只想知道上次那笔退款批没批", ("refunds", "")),
                            ("之前的退款别查，只查工单", None)]:
            intent = ReceptionIntent(relation="new", goals=[
                goal("REFUND_STATUS", evidence=text), goal("TICKET_STATUS", evidence=text)])
            state = dict(self.state, messages=[HumanMessage(content=text)])
            self.assertEqual(request_scope(state, text, intent), scope)

    async def test_decline_and_status_from_browser_run(self):
        """复用实测动作，未持久化的证据分别用完整分句和带标点分句重建。"""
        from test_actions import goal
        self.data.update(tickets=[dict(ref="TK1", status="PENDING")],
                         refunds=[dict(ref="RF1", status="REJECTED")])
        cases = [
            ("退款的进度别查了，只查上回那张工单。", "REFUND_DECLINE", "TICKET_STATUS", "tickets", "TK1", "RF1"),
            ("老工单不用看了，我只想知道上次那笔退款批没批。", "TICKET_DECLINE", "REFUND_STATUS", "refunds", "RF1", "TK1"),
        ]
        for text, decline, query, scope, found, hidden in cases:
            first, last = text.split("，")
            for evidence in (last, last[:-1], text):
                thread = scope + str(len(evidence))
                self.java.post.reset_mock()
                self.model.plan.return_value = dict(relation="new", followup="none", goals=[
                    goal(decline, evidence=first, target="visible_ticket" if scope == "refunds" else "current_order"),
                    goal(query, evidence=evidence, target="visible_ticket" if scope == "tickets" else "current_order")])
                state = dict(self.state, thread_id=thread, messages=[HumanMessage(content=text)],
                             planning_query=text, turn_id="t", task_id="s")
                result = await self.graph.ainvoke(state, {"configurable": {"thread_id": thread}})
                self.java.post.assert_awaited_once_with("/internal/tools/read/query_order_followup",
                    dict(user_id="u", order_id="o", agent_thread_id=thread, scope=scope))
                self.assertIn(found, result["final_answer"])
                self.assertNotIn(hidden, result["final_answer"])

    def test_mixed_history_rejects_partial_and_unrelated_evidence(self):
        from test_actions import goal
        from after_sales_agent.tools.reception import ReceptionIntent
        text = "退款别查，只查上回那张工单。"
        state = dict(self.state, messages=[HumanMessage(content=text)])
        for evidence in ("工单", "退款别查", "上回那张工单", "查一下老工单"):
            intent = ReceptionIntent(relation="new", goals=[
                goal("REFUND_DECLINE", evidence="退款别查"), goal("TICKET_STATUS", evidence=evidence)])
            self.assertIsNone(request_scope(state, text, intent))

    async def planned(self, text, *goals, followup="progress"):
        self.model.plan.return_value = dict(relation="new", followup=followup, goals=list(goals))
        result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=text)],
            planning_query=text, turn_id=text, task_id=text, execution_budget={}, final_answer=""),
            {"configurable": {"thread_id": "new"}})
        self.assertFalse(result.get("semantic_grants"))
        self.assertFalse(result.get("ticket_read_scope"))
        return result["final_answer"]

    async def test_decline_with_colloquial_ignore(self):
        from test_actions import goal
        self.data["tickets"] = [dict(ref="TK1", status="PENDING")]
        for end in ("退钱那事甭管了", "退款先放一边", "退款先搁一搁"):
            clause = "帮我看看之前那张工单"
            answer = await self.planned(clause + "，" + end + "。",
                goal("TICKET_STATUS", evidence=clause, target="visible_ticket"),
                goal("REFUND_DECLINE", evidence=end), followup="none")
            self.assertIn("待处理", answer)
            self.assertEqual(self.java.post.await_args.args[1]["scope"], "tickets")

    async def test_dual_history_status(self):
        from test_actions import goal
        self.data.update(tickets=[dict(ref="TK1", status="PENDING")], refunds=[dict(ref="RF1", status="REJECTED")])
        text = "之前的退款和老工单都有啥进展呀？"
        answer = await self.planned(text, goal("REFUND_STATUS", evidence=text),
                                    goal("TICKET_STATUS", evidence=text, target="visible_ticket"))
        self.assertIn("待处理", answer)
        self.assertIn("已驳回", answer)
        self.java.post.assert_awaited_once()

    async def test_first_turn_explicit_number(self):
        from test_actions import goal
        ref = "TK20261229-0000000000000003"
        self.data["tickets"] = [dict(ref=ref, status="PROCESSING"), dict(ref="TK4", status="RESOLVED")]
        text = f"上次的工单 {ref} 现在处理到哪了？"
        answer = await self.planned(text, goal("TICKET_STATUS", evidence=text, target="visible_ticket", target_hint=ref))
        self.assertIn("处理中", answer)
        self.assertNotIn("TK4", answer)
        self.assertEqual(self.java.post.await_args.args[1]["ref"], ref)

    async def test_ticket_only_selection_cannot_expand(self):
        from test_actions import goal
        text = "退款就不用查啦，只看之前的工单。"
        ref = "TK20261229-0000000000000003"
        self.data["tickets"] = [dict(ref=ref, status="PROCESSING"), dict(ref="TK4", status="RESOLVED")]
        answer = await self.planned(text, goal("REFUND_DECLINE", evidence="退款就不用查啦"),
                                    goal("TICKET_STATUS", evidence="只看之前的工单。", target="visible_ticket"))
        self.assertIn(ref, answer)
        self.model.plan.reset_mock()
        self.java.post.reset_mock()
        for query in ("退款", "RF20261229-0000000000000005", "TK20261229-0000000000000009"):
            result = await self.graph.ainvoke(dict(self.state, messages=[HumanMessage(content=query)],
                planning_query=query, turn_id=query, task_id=query), {"configurable": {"thread_id": "new"}})
            self.assertIn(ref, result["final_answer"])
            self.java.post.assert_not_awaited()
        self.assertIn("处理中", await self.ask(ref, "tickets", ref))

    def test_dual_read_boundary(self):
        from after_sales_agent.tools.reception import ReceptionIntent
        from test_actions import goal
        for prefix, change in [("如果", {}), ("他说", {}), ("别人的", {}), ("", dict(source="reported")),
                               ("", dict(condition="unsupported")), ("", dict(target="other")),
                               ("", dict(evidence="不在原句"))]:
            text = prefix + "之前的退款和工单都有进展吗"
            intent = ReceptionIntent(relation="new", followup="progress", goals=[
                goal("REFUND_STATUS", evidence=text), goal("TICKET_STATUS", **{"evidence": text, **change})])
            state = dict(self.state, messages=[HumanMessage(content=text)])
            self.assertIsNone(request_scope(state, text, intent))

    async def test_bad_reference_does_not_list_cases(self):
        from test_actions import goal
        for ref in ("TK20261229-000", "RF20261229-0000000000000003"):
            text = f"上次工单 {ref} 有进展吗？"
            answer = await self.planned(text, goal("TICKET_STATUS", evidence=text, target_hint=ref))
            self.assertIn("核对", answer)
            self.java.post.assert_not_awaited()

    def test_selection_bound_to_order_user_and_thread(self):
        from langchain_core.messages import AIMessage
        from after_sales_agent.graph.followup import SELECT
        state = dict(self.state, messages=[AIMessage(content=SELECT), HumanMessage(content="TK1")],
                     followup_choices=dict(binding=["u", "o", "new"], refs={"TK1": "tickets"}))
        for key in ("user_id", "order_id", "thread_id"):
            self.assertEqual(request_scope({**state, key: "other"}, "TK1"), ("expired", ""))

    async def test_narrow_category_excludes_new_candidates(self):
        self.data.update(tickets=[dict(ref="TK1", status="PENDING")], refunds=[dict(ref="RF1", status="REJECTED")])
        await self.ask("上次那件事怎么样了？")
        self.data["tickets"].append(dict(ref="TK2", status="RESOLVED"))
        answer = await self.ask("工单", "tickets")
        self.assertIn("待处理", answer)
        self.assertNotIn("TK2", answer)
