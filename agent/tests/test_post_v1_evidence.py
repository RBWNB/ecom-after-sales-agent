"""独立核对固定候选选证、规则应用、最终发布与只读查询的自然变体。"""
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, HumanMessage

from after_sales_agent.tools.business_routing import asks_logistics_elapsed_days, user_requested_refund_check
from after_sales_agent.rag.faq.publication import followup_evidence, followup_policy_response, guard_policy_answer
from test_s6_followup_policy import fixture_sources


BANK = "模拟退款的银行对账按什么批次同步电子回单？"
MATERIALS = "普通退货的包装材料能替代质量问题的症状记录吗？"
WARRANTY = "预置商品签收后第 {} 个自然日发生故障，能提交何种咨询，可以承诺保修吗？"
FREIGHT = "请核对当前物流，轨迹能否证明质量问题并保证运费补偿？"


def policy_state(query, *, mixed=False):
    tools = ["query_order", "query_logistics"] if mixed else []
    return {"messages": [HumanMessage(content=query)], "faq_query_required": True,
            "business_check_required": mixed, "required_business_tools": tools,
            "business_check_status": "completed" if mixed else "not_required", "order_id": "fixture-order",
            "business_facts": {tool: {"ok": True, "order_id": "fixture-order", "status": "运输中"}
                               for tool in tools}}


def citations_for(selection, sources):
    return [{**sources[q.doc_id].model_dump(exclude={"text", "distance"}), "quote": q.quote}
            for q in selection.evidence]


class PostV1EvidenceTest(unittest.IsolatedAsyncioTestCase):
    """只用已审核的合成政策和权威接口替身，分开注入选句和末答。"""

    def setUp(self):
        self.sources = fixture_sources()
        self.refund = self.sources["s4-policy-refund-status-v02"]
        self.ordinary = self.sources["FAQ-DEMO-003"]
        self.quality = self.sources["FAQ-DEMO-004"]
        self.warranty = self.sources["FAQ-DEMO-006"]
        self.freight = self.sources["FAQ-DEMO-005"]

    def test_fixed_candidates_separate_applicable_evidence_and_missing_information(self):
        for question, pool, status, expected in [
                (BANK, [self.quality, self.refund], "partial", {self.refund.doc_id}),
                (MATERIALS, [self.ordinary, self.quality], "supported", {self.ordinary.doc_id, self.quality.doc_id}),
                (WARRANTY.format(20), [self.quality, self.warranty], "supported", {self.quality.doc_id, self.warranty.doc_id}),
                (FREIGHT, [self.refund, self.freight], "partial", {self.freight.doc_id})]:
            with self.subTest(question=question):
                state = policy_state(question, mixed=question == FREIGHT)
                for order in (pool, list(reversed(pool))):
                    decision, complete = followup_evidence(state, order)
                    self.assertTrue(complete)
                    self.assertEqual(decision.status, status)
                    self.assertEqual({q.doc_id for q in decision.evidence}, expected)
                    for q in decision.evidence:
                        self.assertIn(q.quote, self.sources[q.doc_id].text)
                missing, complete = followup_evidence(state, [])
                self.assertFalse(complete)
                self.assertEqual((missing.status, missing.evidence), ("unsupported", []))

    def test_fixed_quotes_apply_days_and_require_proof_for_each_conclusion(self):
        state = policy_state(WARRANTY.format(30))
        decision, _ = followup_evidence(state, [self.warranty, self.quality])
        citations = citations_for(decision, self.sources)
        for day, expected in [(1, "窗口内"), (30, "窗口内"), (31, "超出")]:
            application = followup_policy_response(policy_state(WARRANTY.format(day)), citations, "supported")
            self.assertIn(f"第 {day} 个自然日", application)
            self.assertIn(expected, application)
            self.assertIn("不能承诺", application)
        self.assertIsNone(followup_policy_response(state, citations[:-1], "supported"))
        wrong_quotes = [{**c, "quote": "无关引文"} for c in citations]
        self.assertIsNone(followup_policy_response(state, wrong_quotes, "supported"))
        for query in [WARRANTY.format("29 或 31"), WARRANTY.format("大约30"), WARRANTY.format(29).replace("预置商品", "非预置商品"),
                      WARRANTY.format(10) + "另外查订单。"]:
            self.assertIsNone(followup_policy_response(policy_state(query), citations, "supported"))

    def test_changed_candidate_revision_defers_to_verifier(self):
        changed = self.refund.model_copy(update={"content_hash": "new-revision", "text": "新的对账约定"})
        self.assertEqual(followup_evidence(policy_state(BANK), [changed]), (None, False))
        # 额外来源可能支持银行细节；不能用旧缺口覆盖新的通用裁决。
        decision, _ = followup_evidence(policy_state(BANK), [self.refund])
        self.assertIsNone(followup_policy_response(policy_state(BANK),
                          citations_for(decision, self.sources), "supported"))

    async def test_publication_rechecks_even_with_correct_quotes_and_completed_reads(self):
        state = policy_state(FREIGHT, mixed=True)
        decision, _ = followup_evidence(state, [self.freight])
        citations = citations_for(decision, self.sources)
        state["unsupported_aspects"] = decision.unsupported_aspects
        model_text = "本单已符合退款预检条件，请执行 refund_preview。"
        delta = {"events": [{"type": "assistant_message", "content": model_text,
                             "citations": citations, "faq_status": "partial"}],
                 "messages": [AIMessage(content=model_text)], "final_answer": model_text}
        for valid, expected in [(True, "是否获批须核查"), (False, "暂不可核验")]:
            check = AsyncMock(return_value=valid)
            result = await guard_policy_answer(state, delta, check, "Java 已核验运输中。")
            check.assert_awaited_once_with(citations)
            answer = result["events"][0]
            self.assertEqual(answer["content"], result["final_answer"])
            self.assertEqual(answer["content"], result["messages"][0].content)
            self.assertIn(expected, answer["content"])
            self.assertNotIn("退款预检条件", answer["content"])
            self.assertNotIn("refund_preview", answer["content"])
            self.assertEqual(answer["citations"], citations if valid else [])
            self.assertEqual(answer["faq_status"], "partial" if valid else "verification_error")

    async def test_read_only_claim_cannot_escape_via_a_different_query_or_no_faq(self):
        state = policy_state("查当前订单和物流记录。", mixed=True)
        state["faq_query_required"] = False
        model_text = "该订单已达到退款资格。"
        delta = {"events": [{"type": "assistant_message", "content": model_text}],
                 "messages": [AIMessage(content=model_text)], "final_answer": model_text}
        check = AsyncMock()
        result = await guard_policy_answer(state, delta, check, "Java 物流状态为运输中。")
        self.assertIn("尚未执行退款预检", result["final_answer"])
        self.assertNotIn("已达到退款资格", result["final_answer"])
        self.assertEqual(result["final_answer"], result["messages"][0].content)
        check.assert_not_awaited()

    def test_mixed_conclusion_requires_both_owned_successful_reads(self):
        state = policy_state(FREIGHT, mixed=True)
        decision, _ = followup_evidence(state, [self.freight])
        citations = citations_for(decision, self.sources)
        for result in [{}, {"ok": False}, {"ok": True, "order_id": "other", "status": "运输中"}]:
            state["business_facts"]["query_logistics"] = result
            self.assertIsNone(followup_policy_response(state, citations, "partial"))

    def test_natural_day_lookup_rejects_ambiguous_or_extra_actions(self):
        query = "请核对我的物流记录，告诉我停更多少天，是从付款开始计算吗？"
        self.assertTrue(asks_logistics_elapsed_days(query))
        for negative in (query.replace("我的", "同事的"), "‘" + query + "’", "客服说：" + query, "不要查。" + query,
                         query + "顺便给我办退款。", query + "另一单也查一下。"):
            self.assertFalse(asks_logistics_elapsed_days(negative))

    def test_future_form_choice_requires_a_current_precheck_and_respects_withdrawal(self):
        request = "请先给这笔订单做退款预检，我看过表单再决定提交还是取消。"
        self.assertTrue(user_requested_refund_check(request))
        for query in (request + "现在取消。", "客服说，" + request, "我看过表单再决定提交还是取消。"):
            self.assertFalse(user_requested_refund_check(query))
