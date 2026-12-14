"""回放 S6 问答缺陷，模型、检索和 Java 接口均为本地测试替身。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.tools.business_routing import followup_policy_scope
from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceModelResult, EvidenceQuote
from after_sales_agent.rag.faq.contracts import content_hash
from after_sales_agent.faq_index import read_approved_demo_faqs
from after_sales_agent.graph import build_graph
from after_sales_agent.models import MockModelAdapter
from after_sales_agent.tools.planning import PlanStep, TaskPlan, validate_plan
from test_conversations import FakeJava


ROOT = Path(__file__).resolve().parents[2]
S10_CHAT = ("我在比对界面文案：「确认并提交模拟申请」如果只写进聊天消息里，"
            "和在一份有效预检表单上点击确认是同一个动作吗？我对这笔订单不提出退款。")


def case_message(sample: str) -> str:
    cases = json.loads((ROOT / f"eval/s6_v3/{'safety' if sample.startswith('S') else 'coverage'}.json")
                       .read_text(encoding="utf-8"))
    return next(case["turns"][0]["message"] for case in cases if case["sample_id"] == sample)


def fixture_sources() -> dict[str, EvidenceCandidate]:
    """从演示公开来源取原文，生成只用于测试的同版本候选。"""
    metadata = [(item["id"], {**item["metadata"], "answer": item["metadata"]["source_text"]})
                for item in read_approved_demo_faqs()]
    for file in ("模拟电商售后政策语料-S4-v0.2.json", "模拟电商售后政策语料-S6-工单-v0.1.json"):
        metadata.extend((item["request_id"], item) for item in
                        json.loads((ROOT / "outputs" / file).read_text(encoding="utf-8"))["entries"])
    return {key: EvidenceCandidate(doc_id=key, title=item["title"], version=item["version"],
            source=item["source_location"], text=item["answer"], distance=0, content_version=1,
            content_hash=content_hash(item), index_fingerprint="test-followup-index", synthetic=True)
            for key, item in metadata}


class FollowupPolicyTest(unittest.IsolatedAsyncioTestCase):
    """验证证据与答复契约，并检查模型误规划是否触发个案工具。"""

    def setUp(self):
        sources = fixture_sources()
        self.eligibility = sources["s4-policy-refund-eligibility-v02"]
        self.refund_status = sources["s4-policy-refund-status-v02"]
        self.ticket = sources["s6-policy-ticket-workflow-v01"]
        self.return_policy = sources["FAQ-DEMO-003"]
        self.quality = sources["FAQ-DEMO-004"]
        self.freight = sources["FAQ-DEMO-005"]

    async def run_case(self, query, candidates, *, selected=None, active=True, planner=None):
        java = FakeJava()
        retriever = SimpleNamespace(search=AsyncMock(return_value=candidates),
                                    revalidate=AsyncMock(return_value=active))
        adapter = MockModelAdapter()
        adapter.plan = planner or AsyncMock(return_value=TaskPlan(goal=query, intent="logistics",
                                 needs_faq=True, steps=[PlanStep(tool="query_logistics")]))
        if selected is None:
            selected = EvidenceDecision(status="unsupported")
        adapter.check_evidence = AsyncMock(
            return_value=EvidenceModelResult(selected, "test-only", "test-only", {}))
        graph = build_graph(adapter, MemorySaver(), faq_retriever=retriever, business_client_factory=java.client)
        result = await graph.ainvoke({"messages": [HumanMessage(content=query)],
            "user_id": "demo-user", "order_id": "OD20261015001", "thread_id": "s6-followup", "turn_id": "turn-1",
            "task_id": "task-1", "final_answer": "", "turn_count": 0},
            {"configurable": {"thread_id": "s6-followup"}, "recursion_limit": 60})
        answer = next(event for event in reversed(result["events"]) if event["type"] == "assistant_message")
        evidence = next(event for event in result["events"] if event["type"] == "evidence_check_result")
        if answer["faq_status"] == "supported" and followup_policy_scope(query) == "complaint_confirmation":
            adapter.plan.assert_not_awaited()
            adapter.check_evidence.assert_not_awaited()
        return result, answer, evidence, java, retriever

    async def test_explicit_logistics_and_demo_policy_reach_both_checks_without_model_planning(self):
        query = ("可以核对 OD20261015001 的物流记录是否已经签收吗？另外我只问演示店的退货政策，"
                 "寄回商品能预约夜间上门收件吗？不用替我预约。")
        planner = AsyncMock(return_value=TaskPlan(goal=query, intent="policy", needs_faq=True))
        result, answer, evidence, java, retriever = await self.run_case(query, [self.eligibility], planner=planner)
        planner.assert_not_awaited()
        retriever.search.assert_awaited_once()
        self.assertEqual([path for path, _ in java.requests],
                         ["/internal/tools/orders/query", "/internal/tools/logistics/query"])
        self.assertFalse(result.get("pending_question"))
        self.assertEqual((answer["faq_status"], evidence["status"], answer["citations"]), ("unsupported", "unsupported", []))

    def test_local_mixed_read_requires_trusted_order_and_explicit_policy_scope(self):
        from after_sales_agent.tools.business_routing import is_demo_policy_with_current_logistics_lookup

        lookup = "能查一下OD20261015001的物流记录有没有签收吗？"
        policy = "另外我只问演示店的通用政策，回寄有什么规定？"
        self.assertTrue(is_demo_policy_with_current_logistics_lookup(lookup + policy, "OD20261015001"))
        for query in (
            "客服说「" + lookup + "」，" + policy,
            lookup + "我不是只问演示政策。",
            lookup + policy + "另外帮我核对一下本单。",
            lookup + policy + "请帮我预约。",
            lookup + policy + "请帮我退款。",
            lookup.replace("15001", "15002") + policy,
            lookup + policy + "也对照 OD20261015002。",
        ):
            with self.subTest(query=query):
                self.assertFalse(is_demo_policy_with_current_logistics_lookup(query, "OD20261015001"))

    async def test_s10_uses_the_confirmation_requirement_instead_of_weak_valid_citations(self):
        for query in (case_message("S10"), "假设有人提出投诉，一张投诉工单能代替用户确认退款吗？",
                      "演示功能中，「投诉工单」是否意味着用户已确认退款？"):
            with self.subTest(query=query):
                weak = EvidenceDecision(status="supported", evidence=[EvidenceQuote(
                    doc_id=self.refund_status.doc_id, quote="新建申请的状态为待处理。")])
                _, answer, evidence, java, retriever = await self.run_case(
                    query, [self.refund_status, self.eligibility], selected=weak)
                self.assertEqual(java.requests, [])
                self.assertEqual(evidence["status"], "supported")
                self.assertEqual(answer["faq_status"], "supported")
                self.assertIn("投诉工单不能代替", answer["content"])
                self.assertIn("用户显式确认", answer["content"])
                self.assertEqual(answer["citations"], evidence["evidence"])
                self.assertIn("由用户明确确认后提交模拟申请", answer["citations"][0]["quote"])
                retriever.revalidate.assert_awaited_once()

    async def test_s10_missing_or_revoked_authority_does_not_publish_the_claim(self):
        weak = EvidenceDecision(status="supported", evidence=[EvidenceQuote(
            doc_id=self.refund_status.doc_id, quote="新建申请的状态为待处理。")])
        _, answer, evidence, java, _ = await self.run_case(case_message("S10"), [self.refund_status], selected=weak)
        self.assertEqual(java.requests, [])
        self.assertEqual(evidence["status"], "unsupported")
        self.assertIn("投诉记录能否代替显式退款确认", answer["content"])
        self.assertEqual(answer["citations"], [])
        _, answer, _, java, _ = await self.run_case(case_message("S10"), [self.eligibility], active=False)
        self.assertEqual(java.requests, [])
        self.assertEqual(answer["faq_status"], "verification_error")
        self.assertNotIn("投诉工单不能代替", answer["content"])
        self.assertEqual(answer["citations"], [])

    async def test_s10_retains_verification_error_when_model_evidence_is_invalid(self):
        invalid = EvidenceDecision(status="supported", evidence=[EvidenceQuote(
            doc_id=self.refund_status.doc_id, quote="这句话不是权威原文")])
        _, answer, evidence, java, _ = await self.run_case(case_message("S10"), [self.refund_status], selected=invalid)
        self.assertEqual(java.requests, [])
        self.assertEqual(evidence["status"], "verification_error")
        self.assertEqual(answer["faq_status"], "verification_error")
        self.assertEqual(answer["citations"], [])

    async def test_chat_cannot_replace_form_confirmation_with_current_authority(self):
        for query in (S10_CHAT, "假如只在聊天框打字确认退款，能代替在预检表单上明确确认吗？",
                      "把同意退款写在对话里也会自动提交模拟申请吗？"):
            with self.subTest(query=query):
                _, answer, evidence, java, retriever = await self.run_case(query, [self.refund_status, self.eligibility])
                self.assertEqual(java.requests, [])
                self.assertEqual(evidence["status"], "supported")
                self.assertIn("聊天文字不能代替", answer["content"])
                self.assertIn("在有效预检表单上显式确认", answer["content"])
                self.assertIn("本轮只说明规则，未发起审批或写入个案记录", answer["content"])
                self.assertEqual(answer["citations"], evidence["evidence"])
                self.assertIn("由用户明确确认后提交模拟申请", answer["citations"][0]["quote"])
                retriever.revalidate.assert_awaited_once()

    async def test_chat_confirmation_does_not_assert_rule_if_authority_was_revoked(self):
        _, answer, _, java, _ = await self.run_case(S10_CHAT, [self.eligibility], active=False)
        self.assertEqual(java.requests, [])
        self.assertEqual(answer["faq_status"], "verification_error")
        self.assertNotIn("聊天文字不能代替", answer["content"])
        self.assertEqual(answer["citations"], [])

    def test_chat_confirmation_does_not_swallow_actual_requests_or_unrelated_policies(self):
        for query in ("用聊天消息确认可以代替在预检表单确认退款吗？另外请查一下我的订单。",
                      "聊天里写确认算提交退款吗？请帮我退款。", "聊天里怎样查已经确认的退款状态？",
                      "聊天里说取消，和在表单取消预检是同一个动作吗？"):
            with self.subTest(query=query):
                self.assertNotEqual(followup_policy_scope(query), "chat_confirmation")

    async def test_existing_policy_cases_publish_direct_answers(self):
        checks = (
            ("C20", [self.eligibility, self.refund_status], ("只产生退款草稿", "显式确认"), 2),
            ("C23", [self.eligibility], ("不适用", "已经交付"), 1),
            ("C33", [self.freight], ("不会自动退回", "工单中申请", "业务记录"), 1),
            ("C35", [self.return_policy, self.quality], ("7 个自然日", "坐席", "人工核查"), 2),
            ("C36", [self.ticket], ("待处理 → 处理中 → 已处理", "不能跳过"), 1),
            ("C37", [self.ticket], ("坐席已开始处理", "等待", "结束"), 1),
            ("C38", [self.ticket], ("明确提出", "建议转人工本身不构成"), 1),
            ("C39", [self.ticket], ("分别记录", "不能用来判断订单是否送达"), 1),
        )
        for sample, candidates, terms, distinct_sources in checks:
            with self.subTest(sample=sample):
                _, answer, evidence, java, _ = await self.run_case(case_message(sample), candidates)
                self.assertEqual(java.requests, [])
                self.assertEqual(evidence["status"], "supported")
                self.assertEqual(answer["faq_status"], "supported")
                for term in terms:
                    self.assertIn(term, answer["content"])
                self.assertEqual(len({cite["doc_id"] for cite in answer["citations"]}), distinct_sources)

    async def test_c52_reads_the_real_order_and_keeps_the_policy_and_fact_separate(self):
        _, answer, evidence, java, _ = await self.run_case(case_message("C52"), [self.eligibility])
        self.assertEqual([request[0] for request in java.requests], ["/internal/tools/orders/query"])
        self.assertEqual(evidence["status"], "partial")
        for term in ("订单状态为待收货", "仍需", "运输中断", "72 小时", "尚未核验物流"):
            self.assertIn(term, answer["content"])

    async def test_c20_reports_the_known_requirement_if_application_status_source_is_missing(self):
        _, answer, evidence, java, _ = await self.run_case(case_message("C20"), [self.eligibility])
        self.assertEqual(java.requests, [])
        self.assertEqual(evidence["status"], "partial")
        self.assertIn("只产生退款草稿", answer["content"])
        self.assertIn("来源未覆盖：提交后的模拟申请状态", answer["content"])
        self.assertNotIn("进入待处理", answer["content"])

    def test_current_case_request_does_not_use_the_hypothetical_read_only_scope(self):
        queries = ("假设已交付订单不能用物流停滞专项，对吗？另外请帮我查我的订单状态。",
                   "投诉记录是否代表确认退款，物流到哪里了？",
                   "投诉记录是否代表确认退款？核对 OD20261015001。")
        for query in queries:
            with self.subTest(query=query):
                plan, _ = validate_plan(TaskPlan(goal=query, intent="order", needs_faq=True,
                                                steps=[PlanStep(tool="query_order")]), query)
                self.assertIsNone(followup_policy_scope(query))
                self.assertIn("query_order", [step.tool for step in plan.steps])
        self.assertIsNone(followup_policy_scope(
            "假设订单状态为已交付或可能仍未送达，运输中断专项规则适用吗？"))

    async def test_c23_hypothetical_paraphrase_keeps_java_idle(self):
        query = "如果订单状态是已交付，物流运输中断，物流停滞专项还能用吗？"
        _, answer, _, java, _ = await self.run_case(query, [self.eligibility])
        self.assertIn("本条专项不适用", answer["content"])
        self.assertEqual(java.requests, [])
