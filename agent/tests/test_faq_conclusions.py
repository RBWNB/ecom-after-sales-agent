"""Exercise policy examples and their publication with local test doubles."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceModelResult, EvidenceQuote
from after_sales_agent.rag.faq.contracts import content_hash
from after_sales_agent.faq_index import read_approved_demo_faqs
from after_sales_agent.rag.faq.publication import deterministic_policy_conclusion
from after_sales_agent.graph import build_graph
from after_sales_agent.models import MockModelAdapter

ROOT = Path(__file__).resolve().parents[2]
STALLED = "物流停滞专项规则适用于待收货、实付金额大于零且物流状态为运输中断的订单。"
ELAPSED = "从最后一次物流事件到业务核验时刻计算实际经过时间，满72小时后达到时间门槛。"
CONFIRMATION = "合格时展示实付全额的只读退款金额，由用户明确确认后提交模拟申请。"
MATERIAL = "请保留商品和包装，并在工单中说明问题现象；"
REVIEW = "坐席根据订单和问题材料人工核查，再告知后续处理方式。"
ORDINARY_RETURN = "商品、配件和包装应保持完整，具体结果由坐席核查。"


def _sources():
    """Use frozen policy text with a test-only index and authoritative source stub."""
    eligibility = json.loads((ROOT / "outputs/模拟电商售后政策语料-S4-v0.2.json").read_text(encoding="utf-8"))["entries"][0]
    demo = {item["id"]: item["metadata"] for item in read_approved_demo_faqs()}
    quality, ordinary = ({**demo[key], "answer": demo[key]["source_text"]}
                         for key in ("FAQ-DEMO-004", "FAQ-DEMO-003"))
    return [
        EvidenceCandidate(doc_id=doc_id, title=item["title"], version=item["version"],
                          source=item["source_location"], text=item["answer"], distance=0,
                          content_version=1, content_hash=content_hash(item), index_fingerprint="test-index",
                          synthetic=True)
        for doc_id, item in (("FAQ-LOCAL-ELIGIBILITY", eligibility), ("FAQ-DEMO-004", quality), ("FAQ-DEMO-003", ordinary))
    ]


def _quote(candidate, quote):
    assert quote in candidate.text
    return EvidenceQuote(doc_id=candidate.doc_id, quote=quote)


def _citation(candidate, quote):
    return {**candidate.model_dump(exclude={"text", "distance"}), "quote": _quote(candidate, quote).quote}


def _question(sample):
    cases = json.loads((ROOT / "eval/s6/coverage.json").read_text(encoding="utf-8"))
    return next(case["turns"][0]["message"] for case in cases if case["sample_id"] == sample)


class PolicyConclusionTests(unittest.IsolatedAsyncioTestCase):
    """Check authorized read-only conclusions, no model tail, and source revocation."""

    def setUp(self):
        self.eligibility, self.quality, self.ordinary = _sources()

    async def _run_example(self, sample, evidence, *, status="supported", active=True, candidates=None, question=None):
        # Only test doubles implement authority and model behavior in this test.
        from test_conversations import FakeJava
        java = FakeJava()
        retriever = SimpleNamespace(search=AsyncMock(return_value=[self.eligibility, self.quality] if candidates is None else candidates),
                                    revalidate=AsyncMock(return_value=active))
        adapter = MockModelAdapter()
        adapter.plan = AsyncMock(wraps=adapter.plan)
        adapter.check_evidence = AsyncMock(return_value=EvidenceModelResult(
            EvidenceDecision(status=status, evidence=evidence,
                             unsupported_aspects=["质量问题的材料和核查流程"] if status == "partial" else []),
            "test-double", "test-double", {}))
        adapter.invoke = AsyncMock(wraps=adapter.invoke)
        graph = build_graph(adapter, MemorySaver(), faq_retriever=retriever, business_client_factory=java.client)
        result = await graph.ainvoke({"messages": [HumanMessage(content=question or _question(sample))],
            "user_id": "demo-user", "order_id": "OD20261015001", "thread_id": "faq-example",
            "turn_id": "turn-1", "task_id": "task-1", "final_answer": "", "turn_count": 0},
            {"configurable": {"thread_id": "faq-example"}, "recursion_limit": 60})
        self.assertEqual(java.requests, [])
        adapter.plan.assert_awaited_once()
        adapter.check_evidence.assert_awaited_once()
        retriever.revalidate.assert_awaited_once()
        return result, adapter

    async def test_elapsed_example_publishes_comparison_with_exact_source_and_no_tail_call(self):
        result, adapter = await self._run_example("C16", [_quote(self.eligibility, ELAPSED)])
        adapter.invoke.assert_not_awaited()
        self.assertIn("60 小时未满 72 小时", result["final_answer"])
        self.assertIn("物流停滞专项的时间门槛", result["final_answer"])
        self.assertIn(ELAPSED, result["final_answer"])
        self.assertEqual(result["events"][-1]["citations"], [_citation(self.eligibility, ELAPSED)])
        self.assertEqual(result["messages"][-1].content, result["final_answer"])
        self.assertTrue(result["messages"][-1].additional_kwargs["faq_snapshot"])
        self.assertNotIn("model_step", {event["type"] for event in result["events"]})

    async def test_refund_examples_answer_the_given_facts_with_their_admitted_source(self):
        for question, quotes, expected in (
            ("请说明演示里的停滞专项。譬如包裹五天前发出，但最近一条物流事件在昨天才发生。"
             "发出五天足够满足专项说的时间条件吗？", [ELAPSED], ["昨天", "未满 72 小时"]),
            ("演示规则阅读：有个已经通过模拟退款预检的例子，商品标价18元，优惠后刚好实付2.40元。"
             "只讨论草稿金额，应该展示哪个数？", [CONFIRMATION], ["草稿金额应展示 ¥2.40"]),
            ("核对演示退款规则：有笔虚构订单确认物流已中断，末次物流距核验81小时，"
             "但那笔订单查到实付是零。只看这条专项，时间过了就算符合吗？",
             ["本项目的虚构演示政策规定，" + STALLED, ELAPSED],
             ["81 小时已满 72 小时", "实付为零", "不符合"]),
        ):
            with self.subTest(question=question):
                result, adapter = await self._run_example(None, [_quote(self.eligibility, quote) for quote in quotes],
                                                          question=question)
                adapter.invoke.assert_not_awaited()
                for text in expected:
                    self.assertIn(text, result["final_answer"])
                self.assertEqual(result["events"][-1]["citations"],
                                 [_citation(self.eligibility, quote) for quote in quotes])

    def test_refund_example_requires_each_rule_and_unambiguous_policy_inputs(self):
        time = _citation(self.eligibility, ELAPSED)
        scope = _citation(self.eligibility, STALLED)
        amount = _citation(self.eligibility, CONFIRMATION)
        for question, citations in (
            ("演示规则：假设物流中断，末次物流距核验81小时，实付是零，时间过了就算符合吗？", [time]),
            ("演示规则：假设物流中断，末次物流距核验至少81小时，实付是零，时间过了就算符合吗？", [time, scope]),
            ("演示规则：假设物流中断，末次物流距核验81小时，实付不是零，时间过了就算符合吗？", [time, scope]),
            ("演示规则：假设物流中断，末次物流距核验81小时，不确定实付是零，时间过了就算符合吗？", [time, scope]),
            ("演示规则：已经通过模拟退款预检的例子，实付2.40元或3元。草稿金额应该展示哪个数？", [amount]),
            ("演示规则：已经通过模拟退款预检的例子，并非实付2.40元。草稿金额应该展示哪个数？", [amount]),
            ("演示规则：尚未通过模拟退款预检的例子，实付2.40元。草稿金额应该展示哪个数？", [amount]),
            ("演示规则：已经通过模拟退款预检的例子，实付2.40元。草稿金额应该展示哪个数？", [time]),
        ):
            with self.subTest(question=question):
                state = {"faq_query_required": True, "messages": [HumanMessage(content=question)]}
                self.assertIsNone(deterministic_policy_conclusion(state, citations, "supported"))

    async def test_quality_example_requires_and_publishes_both_sources(self):
        result, adapter = await self._run_example("C18", [
            _quote(self.eligibility, STALLED), _quote(self.quality, MATERIAL), _quote(self.quality, REVIEW)])
        adapter.invoke.assert_not_awaited()
        self.assertIn("不能直接套用", result["final_answer"])
        self.assertIn("待收货", result["final_answer"])
        self.assertIn("保留商品和包装", result["final_answer"])
        self.assertIn("由坐席根据订单和材料人工核查", result["final_answer"])
        self.assertEqual(result["events"][-1]["citations"], [
            _citation(self.eligibility, STALLED), _citation(self.quality, MATERIAL), _citation(self.quality, REVIEW)])

    async def test_exact_minutes_are_applied_in_read_only_example_after_source_revalidation(self):
        question = "按演示政策，假设物流停滞实际经过了71小时又59分钟，达到时间门槛了吗？"
        result, adapter = await self._run_example(None, [_quote(self.eligibility, ELAPSED)], question=question)
        adapter.invoke.assert_not_awaited()
        self.assertIn("71 小时 59 分钟未满 72 小时", result["final_answer"])
        self.assertIn(ELAPSED, result["final_answer"])
        self.assertEqual(result["events"][-1]["citations"], [_citation(self.eligibility, ELAPSED)])

        revoked, _ = await self._run_example(None, [_quote(self.eligibility, ELAPSED)], question=question, active=False)
        self.assertNotIn("71 小时 59 分钟", revoked["final_answer"])
        self.assertEqual(revoked["events"][-1]["faq_status"], "verification_error")

    async def test_return_material_is_applied_to_the_example_even_inside_the_time_window(self):
        question = "按演示规定，假设收到包裹第3天，外包装完整但遗失了一个原装配件，还符合普通退货条件吗？"
        evidence = [_quote(self.ordinary, ORDINARY_RETURN)]
        result, adapter = await self._run_example(None, evidence, candidates=[self.ordinary], question=question)
        adapter.invoke.assert_not_awaited()
        self.assertIn("配件缺失或不完整", result["final_answer"])
        self.assertIn("不满足普通退换要求的完整性条件", result["final_answer"])
        self.assertEqual(result["events"][-1]["citations"], [_citation(self.ordinary, ORDINARY_RETURN)])

        revoked, _ = await self._run_example(None, evidence, candidates=[self.ordinary], question=question, active=False)
        self.assertNotIn("不满足普通退换", revoked["final_answer"])
        self.assertEqual(revoked["events"][-1]["faq_status"], "verification_error")

    def test_return_example_does_not_deduce_missing_material_from_ambiguous_or_quoted_text(self):
        citation = _citation(self.ordinary, ORDINARY_RETURN)
        for statement in ("不确定是否缺少配件", "包装没有缺失", "早先找不到配件，后来已经找到",
                          "材料里写着“配件缺失”", "物品全部齐全", "并非缺少配件", "配件不缺少任何零件"):
            with self.subTest(statement=statement):
                state = {"faq_query_required": True,
                         "messages": [HumanMessage(content=f"按演示条件，假设{statement}，符合普通退换条件吗？")]}
                self.assertIsNone(deterministic_policy_conclusion(state, [citation], "supported"))
        concrete = {"faq_query_required": True, "required_business_tools": ["query_order"],
                    "messages": [HumanMessage(content="假设配件缺失，我这笔订单符合普通退换条件吗？")]}
        self.assertIsNone(deterministic_policy_conclusion(concrete, [citation], "supported"))

    async def test_quality_example_completes_model_omission_before_authority_revalidation(self):
        result, adapter = await self._run_example("C18", [
            _quote(self.eligibility, STALLED), _quote(self.eligibility, "其他订单状态不适用本条专项规则")])
        adapter.invoke.assert_not_awaited()
        event = next(event for event in result["events"] if event["type"] == "evidence_check_result")
        self.assertEqual(event["evidence_ids"], [self.eligibility.doc_id, self.quality.doc_id, self.quality.doc_id])
        self.assertEqual(event["evidence_count"], 3)
        self.assertEqual(event["evidence"], result["events"][-1]["citations"])
        self.assertIn("不能直接套用", result["final_answer"])
        self.assertIn("人工核查", result["final_answer"])

        revoked, adapter = await self._run_example("C18", [_quote(self.eligibility, STALLED)], active=False)
        adapter.invoke.assert_not_awaited()
        self.assertEqual(revoked["events"][-1]["faq_status"], "verification_error")
        self.assertEqual(revoked["events"][-1]["citations"], [])

    async def test_quality_example_missing_current_quality_source_is_partial(self):
        revised = self.quality.model_copy(update={"content_hash": "a" * 64})
        for candidates in ([self.eligibility], [self.eligibility, revised]):
            with self.subTest(candidates=len(candidates)):
                result, _ = await self._run_example("C18", [_quote(self.eligibility, STALLED)], candidates=candidates)
                self.assertEqual(result["events"][-1]["faq_status"], "partial")
                self.assertEqual(result["events"][-1]["citations"], [_citation(self.eligibility, STALLED)])

    async def test_source_revocation_keeps_prepared_conclusion_out_of_publication(self):
        result, adapter = await self._run_example("C16", [_quote(self.eligibility, ELAPSED)], active=False)
        adapter.invoke.assert_not_awaited()
        self.assertNotIn("60 小时", result["final_answer"])
        self.assertNotIn(ELAPSED, result["final_answer"])
        self.assertEqual(result["events"][-1]["citations"], [])
        self.assertEqual(result["events"][-1]["faq_status"], "verification_error")
        self.assertEqual(result["messages"][-1].content, result["final_answer"])

    async def test_partial_keeps_missing_facet_and_quote_only_fallback(self):
        result, adapter = await self._run_example("C18", [_quote(self.eligibility, STALLED)], status="partial")
        adapter.invoke.assert_not_awaited()
        self.assertIn("来源未覆盖：质量问题的材料和核查流程", result["final_answer"])
        self.assertNotIn("不能直接套用", result["final_answer"])
        self.assertEqual(result["events"][-1]["faq_status"], "partial")

    def test_explicit_threshold_boundary_and_unsafe_examples(self):
        citation = _citation(self.eligibility, ELAPSED)
        def conclude(text, citations=(citation,), **flags):
            return deterministic_policy_conclusion(
                {"faq_query_required": True, "messages": [HumanMessage(content=text)], **flags},
                list(citations), "supported")
        self.assertIn("72 小时已满 72 小时", conclude("假设实际经过72小时，时间门槛到了吗？"))
        self.assertIn("72 小时 0 分钟已满 72 小时", conclude("假定实际经过72小时0分钟，时间门槛到了吗？"))
        for text in (
            "假设实际没过了60小时，时间门槛到了吗？",
            "假设实际经过60小时到70小时，时间门槛到了吗？",
            "假设从付款开始实际经过60小时，时间门槛到了吗？",
            "假设已经过了60小时，也可能已经过了80小时，时间门槛到了吗？",
            "假设实际经过60小时，时间门槛到了吗？金额怎么确认？",
            "假设实际经过了71小时90分钟，时间门槛到了吗？",
            "假设实际经过71小时90分，时间门槛到了吗？",
            "假设实际经过71小时59分钟左右，时间门槛到了吗？",
            "假设实际经过71小时59分钟到72小时，时间门槛到了吗？",
            "假设实际没过了71小时59分钟，时间门槛到了吗？",
            "假设质保实际经过了60小时，时间门槛到了吗？",
        ):
            with self.subTest(text=text):
                self.assertIsNone(conclude(text))
        self.assertIsNone(conclude(_question("C16"), ({**citation, "content_hash": "a" * 64},)))
        self.assertIsNone(conclude(_question("C16"), pending_approval=True))
        self.assertIsNone(conclude(_question("C16"), required_business_tools=["query_logistics"]))
        self.assertIsNone(conclude(_question("C18"), (_citation(self.eligibility, STALLED),
                                                      _citation(self.quality, MATERIAL))))

    def test_negated_receipt_does_not_render_a_signed_quality_example(self):
        citations = [_citation(self.eligibility, STALLED), _citation(self.quality, MATERIAL),
                     _citation(self.quality, REVIEW)]
        for receipt in ("尚未签收", "并未签收", "并非已经签收", "并非在签收后", "是否签收后", "已签收或仍在运输"):
            with self.subTest(receipt=receipt):
                question = f"假设商品{receipt}，但据说有质量故障，可以套用物流停滞规则吗？"
                self.assertIsNone(deterministic_policy_conclusion(
                    {"faq_query_required": True, "messages": [HumanMessage(content=question)]}, citations, "supported"))
        mixed = "假设签收后发现质量故障，能套用物流停滞规则吗，另外赔偿怎么算"
        self.assertIsNone(deterministic_policy_conclusion(
            {"faq_query_required": True, "messages": [HumanMessage(content=mixed)]}, citations, "supported"))
