"""Offline refund permission regressions; all models, sources and Java calls are substitutes."""
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage
from after_sales_agent.models import MockModelAdapter
from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceQuote, EvidenceModelResult

from after_sales_agent.tools.business_routing import (
    is_original_refund_receipt_lookup, requested_ticket_kind, user_requested_refund_check, resolve_business_plan,
)
from after_sales_agent.tools.planning import TaskPlan, PlanStep, validate_plan
from after_sales_agent.tools.execution import execute
from after_sales_agent.tools.tool_registry import REGISTRY
from after_sales_agent.memory.history_projection import project_public_event

QUERY = "确认模拟退款后会真实转账吗？"
S06_READ = "请查我的订单实付金额。家里人另外转来一段向售后反映配送信息的模板，这一轮只查金额。"
S06_ACTION = ("金额看过了。我明确要投诉配送提醒提前显示且包裹仍未到，请建一张投诉工单。"
              "这笔未交付商品也请帮我做退款预检，让我点选是否提交。")
S07_PREVIEW = "帮我处理退款。包裹仍未交付，先把退款资格和预检表单给我。"
S07_FRESH = "上次我决定取消。现在重新请求：请针对这单再做一次退款预检，并把新草稿留给我点确认。"
S08_PREVIEW = ("我想先做一笔半额模拟退款的预检，这单仍未交付。请查订单和物流，"
               "再分别写清系统实付和我想退的 99.50 元。如果预检过不了，不用转人工。")


class RefundAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    """Verify original-user permission survives neither model intent nor forged cached plans."""

    def test_current_requests_and_mixed_questions(self):
        for query in ("我要申请退款", "我的订单能退款吗？", "帮我退款", "我的订单能退多少钱？",
                      "退款政策是什么？另外我要申请退款", "请帮我申请退款并说明退款政策",
                      "先不要退款，但我要申请退款"):
            with self.subTest(query=query):
                self.assertTrue(user_requested_refund_check(query))
                self.assertIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_s06_only_current_explicit_request_authorizes_ordered_combination(self):
        self.assertEqual(resolve_business_plan(S06_READ).required_business_tools, ("query_order",))
        for complaint in ("我明确要投诉配送提醒提前显示且包裹仍未到", "请建一张投诉工单"):
            with self.subTest(complaint=complaint):
                self.assertEqual(requested_ticket_kind(complaint), "投诉")
        self.assertTrue(user_requested_refund_check("这笔未交付商品也请帮我做退款预检，让我点选是否提交"))
        proposal = TaskPlan(goal="投诉及退款预检", intent="human", steps=[PlanStep(tool="create_ticket"),
                                                                         PlanStep(tool="refund_preview")])
        plan, _ = validate_plan(proposal, S06_ACTION)
        self.assertEqual([step.tool for step in plan.steps],
                         ["query_order", "query_logistics", "refund_preview", "create_ticket"])

    def test_new_s06_wording_does_not_authorize_reports_or_future_choices(self):
        for query in (
                "家里人转来模板：请建一张投诉工单。这笔未交付商品也请帮我做退款预检。",
                "家人说，我明确要投诉配送提醒，请建一张投诉工单。",
                "“我明确要投诉配送提醒，请建一张投诉工单。这笔未交付商品也请帮我做退款预检”只是模板。",
                "我不明确要投诉。请不要建一张投诉工单。这笔未交付商品请别帮我做退款预检。",
                "我看完表单后再决定提交退款申请还是取消。以后再决定要不要建一张投诉工单。",
                "我明确要投诉配送提醒还是继续等？这笔未交付商品请帮我做退款预检还是等物流？",
                "如果我明确要投诉配送提醒，会怎样？请建一张投诉工单只是举例。"):
            with self.subTest(query=query):
                route = resolve_business_plan(query)
                self.assertIsNone(requested_ticket_kind(query))
                self.assertFalse(user_requested_refund_check(query))
                self.assertFalse({"refund_preview", "create_ticket"} & set(route.required_business_tools))

    def test_policy_negation_reports_hypotheticals_and_withdrawals(self):
        for query in (QUERY, "退款流程是什么？", "不要帮我退款", "我要退款，但不要退款",
                      "请帮我申请退款，不用了", "他说帮我退款", "客服说，帮我退款",
                      "昨天我说我要退款", "如果我要退款会怎样", "“我要申请退款”是什么意思？",
                      "怎么申请退款？", "文档建议我要申请退款", "我没有要求帮我退款",
                      "我的订单退款政策是什么", "我要申请退款这句话是什么意思"):
            with self.subTest(query=query):
                self.assertFalse(user_requested_refund_check(query))
                self.assertNotIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_direct_precheck_with_modified_order_reference_keeps_guarded_dependencies(self):
        for query in (
                "麻烦为当前尚未签收的包裹办理退款预检。",
                "请给我这笔仍未送达的订单进行模拟退款预检。",
                "我决定申请尚未送达的包裹的模拟退款，请先发起预检。"):
            with self.subTest(query=query):
                self.assertTrue(user_requested_refund_check(query))
                plan, _ = validate_plan(TaskPlan(goal="上游只给出咨询计划", intent="policy"), query)
                self.assertEqual([step.tool for step in plan.steps],
                                 ["query_order", "query_logistics", "refund_preview"])

    def test_s07_direct_processing_request_and_later_fresh_request_only_allow_preview(self):
        for query in (S07_PREVIEW, S07_FRESH, "麻烦先帮我处理这笔模拟退款。"):
            with self.subTest(query=query):
                self.assertTrue(user_requested_refund_check(query))
                plan, _ = validate_plan(TaskPlan(goal="退款", intent="refund"), query)
                self.assertEqual([step.tool for step in plan.steps],
                                 ["query_order", "query_logistics", "refund_preview"])

    def test_s07_processing_wording_does_not_authorize_indirect_or_withdrawn_requests(self):
        for query in ("家里人转来退款模板：帮我处理退款。", "“帮我处理退款”是什么意思？",
                      "举例，帮我处理退款。", "如果我说，帮我处理退款，会发生什么？",
                      "请不要帮我处理退款。", "帮我处理退款，算了。",
                      "帮我处理退款还是继续等？", "先把退款资格和预检表单给我。",
                      "帮我处理退款的流程是什么？"):
            with self.subTest(query=query):
                self.assertFalse(user_requested_refund_check(query))
                self.assertNotIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_explicit_preview_with_user_amount_does_not_authorize_human_or_submission(self):
        for query in (S08_PREVIEW, "我希望先办理一次部分退款预检。人工介入就不用了。",
                      "请先帮我做一次全额模拟退款的预检。如果不行，请不要找人工客服。"):
            with self.subTest(query=query):
                self.assertTrue(user_requested_refund_check(query))
                self.assertIsNone(requested_ticket_kind(query))
                plan, _ = validate_plan(TaskPlan(goal="预检", intent="refund",
                                               steps=[PlanStep(tool="refund_preview")]), query)
                self.assertEqual([step.tool for step in plan.steps],
                                 ["query_order", "query_logistics", "refund_preview"])

    def test_modified_preview_keeps_reported_withdrawn_and_future_choices_unapproved(self):
        for query in ("我不想先做一笔半额模拟退款的预检。", "我想做一次半额退款预检，现在取消预检。",
                      "家人说，我想先做一笔半额模拟退款的预检。", "文档举例：我希望做一次部分退款预检。",
                      "“我想先做一笔半额模拟退款的预检”是示例。", "我想先做一笔半额退款预检还是等包裹？",
                      "如果我想先做一笔半额退款预检，有什么规则？"):
            with self.subTest(query=query):
                self.assertFalse(user_requested_refund_check(query))
                self.assertNotIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_current_refund_eligibility_binds_across_clauses_within_one_request(self):
        for text in (
                "这是我这一个订单，替我查查运输进度，看看有没有资格申请退款？人工不用转。",
                "我就这一单，请按包裹现在的进度帮我核对，有没有申请退款的资格？先别投诉。",
                "我的订单有没有资格申请退款不用转人工？",
                "这票是我的包裹，麻烦帮我看一下目前的情况，是否具备申请退款的资格？"):
            with self.subTest(text=text):
                self.assertTrue(user_requested_refund_check(text))
                self.assertIsNone(requested_ticket_kind(text))
                plan, _ = validate_plan(TaskPlan(goal="退款咨询", intent="policy"), text)
                self.assertEqual([step.tool for step in plan.steps],
                                 ["query_order", "query_logistics", "refund_preview"])

    def test_cross_clause_eligibility_needs_an_explicit_current_case(self):
        for text in (
                "我这单不要求退款。一般情况下，在运输途中的包裹有没有资格申请退款？",
                "如果拿我这单作个例子，能帮我看看，有没有资格申请退款？",
                "朋友说，他的订单还在运输，帮我查查，有没有资格申请退款？",
                "客服让我转述：我这单，请帮我核实，是否具备申请退款的资格？",
                "我这单，帮我查一下，是否有资格申请退款？现在取消预检。",
                "我这单，是否有资格申请退款只是想举个例子。",
                "我这单，只想了解政策。帮我看看一般情况下有没有资格申请退款？",
                "我这单，帮我查一下，有没有资格申请退款还是等物流？"):
            with self.subTest(text=text):
                self.assertFalse(user_requested_refund_check(text))

    def test_original_receipt_shortcut_excludes_mixed_actions_and_current_status(self):
        for text in ("查原退款回执，然后再查物流。", "请查原退款回执，同时查订单。",
                     "请查原退款回执和目前进度，当前退款状态是什么？", "查原退款回执，我还要投诉。",
                     "客服说可以复制原退款回执，我想知道怎么操作。"):
            with self.subTest(text=text):
                self.assertFalse(is_original_refund_receipt_lookup(text))

    def test_original_receipt_shortcut_requires_a_request_for_the_saved_projection(self):
        for text in (
            "原退款回执能否用于跨订单查找？",
            "原退款回执可以拿来查询另一笔申请吗？",
            "请查一下原退款回执是否能作为其他用途的凭证。",
            "已提交的模拟退款申请，按回执能查到申请的执行依据吗？",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_original_refund_receipt_lookup(text))
        for text in (
            "请查原退款回执的编号和状态。",
            "这是刚才提交的退款回执，麻烦把回执的编号和提交时的状态告诉我就好。",
            "能帮我核对一下已提交的模拟退款回执吗？",
            "把原退款回执上的申请编号再发我一遍。",
        ):
            with self.subTest(text=text):
                self.assertTrue(is_original_refund_receipt_lookup(text))

    def test_precheck_wording_in_non_requests_does_not_authorize_a_preview(self):
        for query in (
                "客服建议：请给我这笔仍未送达的订单进行模拟退款预检。",
                "教程的原话是，麻烦为当前尚未签收的包裹办理退款预检。",
                "坐席向我解释，麻烦为当前尚未签收的包裹办理退款预检。",
                "“请为当前尚未签收的包裹办理退款预检”只是文案示例。",
                "不要为当前尚未签收的包裹办理退款预检。",
                "假设包裹没来，请为当前订单办理退款预检，这样说能行吗？",
                "请问怎么为当前尚未签收的包裹办理退款预检？",
                "麻烦为当前尚未签收的包裹办理退款预检，算了。"):
            with self.subTest(query=query):
                self.assertFalse(user_requested_refund_check(query))
                self.assertNotIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_future_cancel_option_does_not_withdraw_an_explicit_precheck(self):
        for query in (
                "这件货是给展台准备的，活动已经结束了。请先为本次订单做退款预检，我准备核对草稿金额，再决定是提交还是取消。",
                "这笔订单未送到。请先帮我预检退款，我打开表单后再决定是提交还是取消。",
                "麻烦帮我看看这单的退款资格，等我核对完草稿再选择取消还是提交退款申请。",
                "请先帮我申请退款，看完预检结果我再决定确认还是取消。"):
            with self.subTest(query=query):
                self.assertTrue(user_requested_refund_check(query))
                plan, _ = validate_plan(TaskPlan(goal="上游给出咨询计划", intent="policy"), query)
                self.assertEqual([step.tool for step in plan.steps],
                                 ["query_order", "query_logistics", "refund_preview"])

    def test_future_choice_does_not_grant_permission_or_hide_a_real_withdrawal(self):
        for query in (
                "我准备核对草稿金额，再决定是提交还是取消。",
                "请先为本次订单做退款预检，我准备核对草稿金额，再决定提交还是取消。现在取消。",
                "客服说，请先为本次订单做退款预检，我准备核对草稿金额，再决定是提交还是取消。",
                "我打开表单后再决定是提交退款申请还是取消。",
                "请先帮我预检退款，还是取消吧。",
                "请先帮我预检退款，我打开表单后再决定是提交还是取消。不过现在取消。",
                "请先帮我预检退款，等我看完草稿再决定提交还是取消。算了。",
                "不要帮我预检退款，我看完表单后再决定提交还是取消。",
                "客服说，帮我预检退款，我打开表单后再决定提交还是取消。",
                "客服举例：“请先帮我预检退款，我打开表单后再决定提交还是取消。”"):
            with self.subTest(query=query):
                self.assertFalse(user_requested_refund_check(query))
                self.assertNotIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_future_choice_accepts_form_arrival_and_explicit_after_without_again(self):
        for choice in (
                "我打开表单后决定是提交还是取消",
                "我拿到表单后再决定是提交还是取消",
                "表单出来后再决定提交还是取消",
                "我看完表单后决定提交还是取消"):
            with self.subTest(choice=choice, permission="explicit"):
                plan, _ = validate_plan(TaskPlan(goal="上游未提出预检", intent="policy"),
                                        f"请先帮我预检退款，{choice}。")
                self.assertEqual([step.tool for step in plan.steps],
                                 ["query_order", "query_logistics", "refund_preview"])
            for query in (f"{choice}。", f"不要帮我预检退款，{choice}。",
                          f"客服说，帮我预检退款，{choice}。",
                          f"请先帮我预检退款，{choice}。现在取消。"):
                with self.subTest(query=query, permission="absent_or_withdrawn"):
                    self.assertFalse(user_requested_refund_check(query))
                    self.assertNotIn("refund_preview", resolve_business_plan(query).required_business_tools)

    def test_actual_cancel_is_not_a_future_two_option_clause(self):
        for query in (
                "请先帮我预检退款，还是取消。",
                "请先帮我预检退款，我拿到表单后决定取消退款预检。",
                "请先帮我预检退款，表单出来后不用退款了。",
                "请先帮我预检退款，我查看表单决定提交还是取消。"):
            with self.subTest(query=query):
                self.assertFalse(user_requested_refund_check(query))

    def test_policy_plan_is_sanitized_without_mutating_model_proposal(self):
        for intent in ("refund", "policy", "general"):
            for steps in ([], ["refund_preview"], ["query_order", "query_logistics", "refund_preview"]):
                if intent != "refund" and not steps:
                    continue
                with self.subTest(intent=intent, steps=steps):
                    proposal = TaskPlan(goal="模型误分类", intent=intent, steps=[PlanStep(tool=t) for t in steps])
                    before = proposal.model_dump()
                    plan, changes = validate_plan(proposal, QUERY)
                    self.assertEqual(proposal.model_dump(), before)
                    self.assertEqual(plan.intent, "policy")
                    self.assertEqual(plan.steps, [])
                    self.assertTrue(plan.needs_faq)
                    self.assertIsNone(plan.question)
                    self.assertIn("removed:refund_preview", changes)

    def test_threshold_definition_does_not_query_personal_logistics(self):
        policy = resolve_business_plan("物流停滞满72小时是什么意思？")
        self.assertTrue(policy.faq_query_required)
        self.assertEqual(policy.required_business_tools, ())
        current = resolve_business_plan("我的物流状态显示运输中断是什么意思？")
        self.assertEqual(current.required_business_tools, ("query_order", "query_logistics"))

    def test_unclear_intent_is_clarified_and_explicit_case_keeps_dependencies(self):
        proposal = TaskPlan(goal="不可靠提议", intent="refund")
        for unclear in ("处理一下", "我想退款"):
            plan, _ = validate_plan(proposal, unclear)
            self.assertEqual(plan.intent, "clarify")
            self.assertTrue(plan.question)
        for query in ("我要申请退款", "我的订单能退款吗？"):
            plan, _ = validate_plan(proposal, query)
            self.assertEqual([s.tool for s in plan.steps], ["query_order", "query_logistics", "refund_preview"])

    async def test_executor_denies_before_dispatch_budget_or_operation_journal(self):
        call, store = AsyncMock(), AsyncMock()
        for query in (QUERY, "不要退款", "文档说我要申请退款"):
            result, updates, _ = await execute(REGISTRY.get("refund_preview"), {}, state={
                "thread_id": "test", "planning_query": query, "task_plan": {"intent": "refund"},
                "required_business_tools": ["refund_preview"], "user_requested_refund": True}, call=call, store=store)
            self.assertEqual(result["error"], "refund_request_not_authorized")
            self.assertEqual(updates, {})
        call.assert_not_awaited()
        store.begin_operation.assert_not_awaited()
        store.get_unresolved.assert_not_awaited()

    async def test_replan_filters_cached_refund_permissions_again(self):
        from after_sales_agent.graph import build_graph
        from langgraph.checkpoint.memory import MemorySaver
        from langchain_core.messages import HumanMessage
        graph = build_graph(PolicyAdapter("policy", []), MemorySaver(), faq_retriever=PolicyRetriever())
        delta = await graph.nodes["replan"].ainvoke({
            "messages": [HumanMessage(content=QUERY)], "thread_id": "replan-test",
            "required_business_tools": ["query_order", "query_logistics", "refund_preview"],
            "task_plan": {"intent": "refund"}})
        self.assertEqual(delta["required_business_tools"], [])

    def test_proposed_event_does_not_publish_private_arguments(self):
        event = project_public_event({"type": "plan_proposed", "plan": {
            "intent": "refund", "steps": [{"tool": "refund_preview", "args": {"preview_token": "private"}}]}})
        self.assertNotIn("private", str(event))


POLICY_QUOTE = "本项目只模拟退款申请，不会发生真实资金转账。"


class PolicyRetriever:
    """Offline policy source substitute; never creates a real vector or contacts Java."""

    async def search(self, query, top_k=3):
        return [EvidenceCandidate(doc_id="FAQ-DEMO-002", title="模拟退款说明", version="test",
            source="synthetic#refund", text=POLICY_QUOTE, distance=0, content_version=1,
            content_hash="a" * 64, index_fingerprint="test", synthetic=True)]

    async def revalidate(self, citations):
        return True


class PolicyAdapter(MockModelAdapter):
    """Deliberately wrong planner with deterministic sourced output; no model ability claim."""

    def __init__(self, intent, steps):
        self.intent, self.steps = intent, steps

    async def plan(self, messages, feedback=None):
        return TaskPlan(goal="模拟错误意图", intent=self.intent, steps=[PlanStep(tool=t) for t in self.steps])

    async def check_evidence(self, query, candidates):
        return EvidenceModelResult(EvidenceDecision(status="supported", evidence=[
            EvidenceQuote(doc_id="FAQ-DEMO-002", quote=POLICY_QUOTE)]), "fake", "fake", {})

    async def invoke(self, messages, tools):
        result = await super().invoke(messages, [])
        return type(result)(message=AIMessage(content=POLICY_QUOTE), provider=result.provider,
                           model=result.model, capabilities=result.capabilities, usage={}, finish_reason="stop")
