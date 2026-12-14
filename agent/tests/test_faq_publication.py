"""Policy deletion must revoke answers without losing confirmed business facts."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceModelResult, EvidenceQuote
from after_sales_agent.rag.faq.publication import guard_policy_answer
from after_sales_agent.graph import build_graph
from after_sales_agent.memory.history_projection import project_public_event
from after_sales_agent.memory import build_model_context
from after_sales_agent.models import MockModelAdapter


QUOTE = "虚构测试政策：寄回运费由演示用户先行承担。"
CITATION = {"doc_id": "FAQ-TEST-1", "title": "测试运费", "version": "test-policy-v1",
    "source": "测试材料#运费", "quote": QUOTE, "content_version": 1,
    "content_hash": "a" * 64, "index_fingerprint": "test-index", "synthetic": True}


def answer_delta(content=QUOTE, citations=None, status="supported"):
    return {"messages": [AIMessage(content=content)], "final_answer": content,
        "events": [{"type": "assistant_message", "content": content, "faq_status": status,
                    "citations": [dict(CITATION)] if citations is None else citations}]}


def pure_policy_state(**updates):
    return {"faq_query_required": True, "business_check_required": False,
            "required_business_tools": [], "business_facts": {}, **updates}


class PublicationTests(unittest.IsolatedAsyncioTestCase):
    """核对来源失效时政策答复与记忆同步撤销，保留已确认业务事实。"""
    async def test_admitted_snapshot_keeps_version_and_marks_memory(self):
        calls = []
        async def valid(citations):
            calls.append(citations)
            return True
        result = await guard_policy_answer({}, answer_delta(), valid)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["messages"][0].content, result["final_answer"])
        self.assertEqual(result["events"][0]["content"], result["final_answer"])
        self.assertTrue(result["messages"][0].additional_kwargs["faq_snapshot"])
        self.assertEqual(project_public_event(result["events"][0])["citations"][0], CITATION)
        # A deletion after the last admission does not mutate this old snapshot.
        old = result["messages"][0]
        context = build_model_context("任务", [HumanMessage(content="上轮问题"), old,
                                                HumanMessage(content="现在还能这样办吗？")])
        self.assertNotIn(QUOTE, "".join(str(message.content) for message in context))
        self.assertIn(QUOTE, old.content)

    async def test_revocation_preserves_success_receipt_and_replaces_every_projection(self):
        async def deleted(_):
            return False
        receipt = "模拟退款申请 RF-1 已创建，金额 199，状态 待处理。"
        result = await guard_policy_answer({}, answer_delta(), deleted, receipt)
        self.assertIn(receipt, result["final_answer"])
        self.assertNotIn(QUOTE, result["final_answer"])
        self.assertEqual(result["messages"][0].content, result["events"][0]["content"])
        self.assertEqual(result["events"][0]["citations"], [])
        self.assertEqual(result["faq_evidence"], [])
        self.assertEqual(result["faq_support_status"], "verification_error")

    async def test_authority_failure_does_not_leak_exception_or_pass_old_policy(self):
        async def broken(_):
            raise RuntimeError("private database credentials")
        result = await guard_policy_answer({}, answer_delta(), broken)
        self.assertNotIn("credentials", str(result))
        self.assertNotIn(QUOTE, result["final_answer"])
        self.assertEqual(result["events"][0]["faq_status"], "verification_error")

    async def test_legacy_citation_never_receives_new_approval(self):
        async def should_not_call(_):
            self.fail("Missing hash must not be sent as current evidence")
        result = await guard_policy_answer({}, answer_delta(citations=[{"doc_id": "FAQ-OLD", "quote": QUOTE}]), should_not_call)
        self.assertEqual(result["events"][0]["citations"], [])

    async def test_model_cannot_repeat_old_answer_without_current_evidence(self):
        result = await guard_policy_answer({"faq_query_required": True},
            answer_delta(citations=[], status="unsupported"), None, "订单 OD-1：待收货")
        self.assertNotIn(QUOTE, result["final_answer"])
        self.assertIn("订单 OD-1", result["final_answer"])

    async def test_unsupported_attachment_question_uses_only_requested_gap_labels(self):
        question = "演示工单的图片附件允许什么文件格式？单个大小上限是多少？上传后会保存多久？"
        invented = "附件只支持 PNG，最多 10 MB，保留七天。"
        state = pure_policy_state(messages=[HumanMessage(content=question)], unsupported_aspects=[invented])
        result = await guard_policy_answer(state, answer_delta(invented, citations=[], status="unsupported"), None)
        expected_gaps = (
            "本轮已核验的演示资料未说明附件文件格式。",
            "本轮已核验的演示资料未说明单个附件大小上限。",
            "本轮已核验的演示资料未说明附件保存期限。",
        )
        for gap in expected_gaps:
            self.assertIn(gap, result["final_answer"])
        self.assertIn("可另查平台的附件规则", result["final_answer"])
        self.assertNotIn(invented, result["final_answer"])
        self.assertEqual(result["events"][0]["faq_status"], "unsupported")
        self.assertEqual(result["events"][0]["citations"], [])

        unavailable = await guard_policy_answer(
            state, answer_delta(invented, citations=[], status="verification_error"), None)
        self.assertNotIn(expected_gaps[0], unavailable["final_answer"])
        self.assertEqual(unavailable["events"][0]["faq_status"], "verification_error")

    async def test_unsupported_attachment_question_does_not_add_unasked_requirements(self):
        state = pure_policy_state(messages=[HumanMessage(content="演示工单的照片附件有哪些文件格式？")])
        result = await guard_policy_answer(state, answer_delta(citations=[], status="unsupported"), None)
        self.assertIn("附件文件格式", result["final_answer"])
        self.assertNotIn("大小上限", result["final_answer"])
        self.assertNotIn("保存期限", result["final_answer"])

    async def test_unsupported_ticket_notification_explains_the_automatic_notice_gap(self):
        question = "想了解演示工单的规则。办结时会自动把结果推送给当事人吗？"
        invented = "一定会发站内信。"
        state = pure_policy_state(messages=[HumanMessage(content=question)], unsupported_aspects=[invented])
        delta = answer_delta(invented, citations=[], status="unsupported")
        result = await guard_policy_answer(state, delta, None)

        boundary = "本轮已核验的演示资料未说明工单处理通知是否会自动发送。"
        self.assertEqual(result["final_answer"], boundary)
        self.assertEqual(result["events"][0]["content"], boundary)
        self.assertEqual(result["messages"][0].content, boundary)
        self.assertEqual(result["events"][0]["faq_status"], "unsupported")
        self.assertEqual(result["events"][0]["citations"], [])

        unavailable = await guard_policy_answer(
            state, answer_delta(invented, citations=[], status="verification_error"), None)
        self.assertIn("证据核验未能完成", unavailable["final_answer"])
        self.assertNotIn(boundary, unavailable["final_answer"])

    async def test_unsupported_ticket_notification_only_describes_requested_policy(self):
        unrelated = [
            "工单通知已经收到了，工单状态可以自动更新吗？",
            "有人说「工单结束会自动通知」，我只问人工工单可以跳过处理中吗？",
            "工单通知是怎么回事？附件大小上限是多少？",
        ]
        delta = answer_delta(citations=[], status="unsupported")
        for question in unrelated:
            with self.subTest(question=question):
                state = pure_policy_state(messages=[HumanMessage(content=question)])
                result = await guard_policy_answer(state, delta, None)
                self.assertNotIn("工单处理通知是否会自动发送", result["final_answer"])

    async def test_mixed_logistics_question_keeps_fact_and_explains_unsupported_return_pickup(self):
        question = "麻烦先核对当前包裹签收情况。回寄退货件时能不能约快递晚上上门取件？我不需要代办预约。"
        invented = "快递今晚八点可上门，我已经预约。"
        fact = "物流状态：已签收。"
        state = {
            **pure_policy_state(messages=[HumanMessage(content=question)], unsupported_aspects=[invented]),
            "business_check_required": True,
            "business_check_status": "completed",
            "required_business_tools": ["query_order", "query_logistics"],
            "business_facts": {"query_order": {"ok": True}, "query_logistics": {"ok": True}},
        }
        result = await guard_policy_answer(state, answer_delta(invented, citations=[], status="unsupported"), None, fact)
        boundary = "本轮已核验的演示资料未说明寄回退货件时是否可预约晚间上门收件。"
        self.assertEqual(result["final_answer"], f"{boundary}\n{fact}")
        self.assertEqual(result["events"][0]["content"], result["final_answer"])
        self.assertEqual(result["messages"][0].content, result["final_answer"])
        self.assertEqual(result["events"][0]["faq_status"], "unsupported")
        self.assertEqual(result["events"][0]["citations"], [])

        unavailable = await guard_policy_answer(
            state, answer_delta(invented, citations=[], status="verification_error"), None, fact)
        self.assertIn("证据核验未能完成", unavailable["final_answer"])
        self.assertIn(fact, unavailable["final_answer"])
        self.assertNotIn(boundary, unavailable["final_answer"])

    async def test_return_pickup_gap_requires_current_unquoted_timing_question(self):
        questions = (
            "有人说「退货件可以预约晚上上门取件」。普通退货需要付运费吗？",
            "回寄退货件怎么处理？晚上可以预约家电维修吗？",
            "请帮我预约快递晚上上门收退货件。",
        )
        for question in questions:
            with self.subTest(question=question):
                state = pure_policy_state(messages=[HumanMessage(content=question)])
                result = await guard_policy_answer(
                    state, answer_delta(citations=[], status="unsupported"), None)
                self.assertNotIn("是否可预约晚间上门收件", result["final_answer"])

    async def test_nonpolicy_unknown_write_message_is_not_changed(self):
        delta = {"messages": [AIMessage(content="结果未知")], "final_answer": "结果未知",
                 "events": [{"type": "assistant_message", "content": "结果未知", "citations": []}]}
        result = await guard_policy_answer({"faq_query_required": True}, delta, None)
        self.assertEqual(result["final_answer"], "结果未知")

    async def test_pure_policy_publishes_only_revalidated_quote_and_partial_gaps(self):
        async def valid(citations):
            self.assertEqual(citations, [CITATION])
            return True
        invented = "当前操作仅为生成退款预览草稿。"
        for status in ("supported", "partial"):
            with self.subTest(status=status):
                result = await guard_policy_answer(pure_policy_state(unsupported_aspects=["到账时间"]),
                    answer_delta(QUOTE + invented, status=status), valid)
                expected = f"【演示政策】依据本轮已核验来源：\n《{CITATION['title']}》：“{QUOTE}”"
                if status == "partial":
                    expected += "\n来源未覆盖：到账时间。"
                self.assertEqual(result["final_answer"], expected)
                self.assertEqual(result["events"][0]["content"], expected)
                self.assertEqual(result["messages"][0].content, expected)
                self.assertNotIn(invented, str(result))
                self.assertEqual(result["events"][0]["citations"], [CITATION])
                self.assertTrue(result["messages"][0].additional_kwargs["faq_snapshot"])

    async def test_valid_policy_preserves_observed_business_and_pending_write_branches(self):
        async def valid(_):
            return True
        receipt = "模拟退款申请 RF-1 已创建，金额 199，状态 待处理。"
        states = [
            (pure_policy_state(business_check_required=True), ""),
            (pure_policy_state(required_business_tools=["query_order"]), ""),
            (pure_policy_state(business_facts={"submit_refund": {"refund_id": "RF-1"}}), ""),
            (pure_policy_state(pending_approval=True), ""),
            (pure_policy_state(refund_draft={"order_id": "OD-1"}), ""),
            (pure_policy_state(approval_decision={"action": "confirm"}), ""),
            (pure_policy_state(task_status="UNKNOWN"), ""),
            (pure_policy_state(messages=[HumanMessage(content="办理退款"),
                ToolMessage(content='{"refund_id":"RF-1"}', name="submit_refund", tool_call_id="one")]), ""),
            (pure_policy_state(), receipt),
        ]
        for state, summary in states:
            with self.subTest(state=state, summary=summary):
                result = await guard_policy_answer(state, answer_delta(QUOTE + receipt), valid, summary)
                self.assertEqual(result["final_answer"], "【演示政策】" + QUOTE + receipt)


class SourceRetriever:
    """图级发布测试的来源检索替身，返回可控FAQ候选。"""
    def __init__(self):
        self.deleted = False
        self.checked = 0

    async def search(self, query, top_k=3):
        if self.deleted:
            return []
        return [EvidenceCandidate(doc_id=CITATION["doc_id"], title=CITATION["title"],
            version=CITATION["version"], source=CITATION["source"], text=QUOTE, distance=0,
            **{key: CITATION[key] for key in ("content_version", "content_hash", "index_fingerprint", "synthetic")})]

    async def revalidate(self, citations):
        self.checked += 1
        return not self.deleted


class AnswerAdapter(MockModelAdapter):
    """图级发布测试的答复适配器，用于构造带FAQ证据的受控响应。"""
    def __init__(self, retriever):
        self.retriever = retriever
        self.delete_after_evidence = False
        self.contexts = []
        self.final_calls = 0
        self.answer_content = QUOTE

    async def plan(self, messages, feedback=None):
        self.contexts.append(messages)
        return await super().plan(messages, feedback)

    async def check_evidence(self, query, candidates):
        result = EvidenceModelResult(EvidenceDecision(status="supported",
            evidence=[EvidenceQuote(doc_id=candidates[0].doc_id, quote=QUOTE)]), "fake", "fake", {})
        if self.delete_after_evidence:
            self.retriever.deleted = True
        return result

    async def invoke(self, messages, tools):
        self.final_calls += 1
        result = await super().invoke(messages, tools)
        # An intentionally unsafe model tests the application boundary.
        return type(result)(message=AIMessage(content=self.answer_content), provider=result.provider,
            model=result.model, capabilities=result.capabilities, usage={}, finish_reason="stop")


class GraphPublicationTests(unittest.IsolatedAsyncioTestCase):
    """核对FAQ最终发布复核与LangGraph业务流程及退款确认的协作边界。"""
    def setup_graph(self):
        self.retriever = SourceRetriever()
        self.adapter = AnswerAdapter(self.retriever)
        self.graph = build_graph(self.adapter, MemorySaver(), faq_retriever=self.retriever)
        self.config = {"configurable": {"thread_id": "faq-publication"}, "recursion_limit": 60}

    async def ask(self, question="退货运费谁承担？"):
        return await self.graph.ainvoke({"messages": [HumanMessage(content=question)],
            "user_id": "demo-user", "order_id": "OD20261015001", "thread_id": "faq-publication",
            "turn_id": "turn-1", "task_id": "task-1", "final_answer": "", "turn_count": 0}, self.config)

    async def test_refund_precheck_address_gap_limits_selected_authority(self):
        question = "咨询演示规则，如果重新确认模拟退款之前改了收货地址，原退款预检需要重新做吗？"
        cited_rule = "规则版本或金额变化时，用户须重新预检并确认。"
        for revision, retained, expected in (("frozen", True, "partial"), ("later", True, "supported"),
                                             ("frozen", False, "verification_error")):
            with self.subTest(revision=revision, retained=retained):
                self.setup_graph()
                candidate = EvidenceCandidate(
                    doc_id="FAQ-REFUND-STATUS", title="模拟退款确认",
                    version="demo-policy-v0.2", source="s4-policy-refund-status-v02", distance=0,
                    text="Java 在确认时复验退款资格及草稿金额。" + cited_rule, content_version=1,
                    content_hash=("2eb079044a84e45ff5a6058b5f41a692ad42b6b45d933114547a4859cbf76d8a"
                                  if revision == "frozen" else "b" * 64),
                    index_fingerprint="test-index", synthetic=True,
                )
                checked = EvidenceModelResult(EvidenceDecision(status="supported",
                    evidence=[EvidenceQuote(doc_id=candidate.doc_id, quote=cited_rule)]), "fake", "fake", {})
                with patch.object(self.retriever, "search", AsyncMock(return_value=[candidate])), \
                        patch.object(self.retriever, "revalidate", AsyncMock(return_value=retained)) as revalidate, \
                        patch.object(self.adapter, "check_evidence", AsyncMock(return_value=checked)):
                    result = await self.ask(question)
                revalidate.assert_awaited_once()
                answer = result["events"][-1]
                self.assertEqual(answer["faq_status"], expected)
                self.assertEqual(result["final_answer"], answer["content"])
                self.assertEqual(result["messages"][-1].content, answer["content"])
                self.assertFalse(result["business_check_required"])
                self.assertNotIn("approval_required", [event["type"] for event in result["events"]])
                if expected == "partial":
                    self.assertIn(cited_rule, answer["content"])
                    self.assertIn("来源未覆盖：收件地址变更是否需要重新预检", answer["content"])
                else:
                    self.assertNotIn("收件地址变更是否需要重新预检", answer["content"])
                if not retained:
                    self.assertEqual(answer["citations"], [])
                    self.assertNotIn(cited_rule, answer["content"])

    async def test_delete_after_evidence_rewrites_checkpoint_and_stream_event(self):
        self.setup_graph()
        self.adapter.delete_after_evidence = True
        result = await self.ask()
        self.assertEqual(self.retriever.checked, 1)
        self.assertEqual(self.adapter.final_calls, 0)
        self.assertNotIn(QUOTE, result["final_answer"])
        self.assertEqual(result["messages"][-1].content, result["final_answer"])
        self.assertEqual(result["events"][-1]["content"], result["final_answer"])
        self.assertEqual(result["events"][-1]["citations"], [])

    async def test_pure_policy_drops_unobserved_model_action_from_all_graph_projections(self):
        from test_conversations import FakeJava
        java = FakeJava()
        self.setup_graph()
        invented = "当前操作仅为生成退款预览草稿。"
        self.adapter.answer_content = QUOTE + invented
        with patch("after_sales_agent.graph.workflow.java_client", new=java.client):
            first = await self.ask()
            expected = f"【演示政策】依据本轮已核验来源：\n《{CITATION['title']}》：“{QUOTE}”"
            self.assertEqual(first["final_answer"], expected)
            self.assertEqual(first["messages"][-1].content, expected)
            self.assertEqual(first["events"][-1]["content"], expected)
            self.assertEqual(first["events"][-1]["citations"][0]["quote"], QUOTE)
            self.assertNotIn(invented, str(first))
            await self.ask()
        self.assertEqual(java.requests, [])
        self.assertEqual(self.adapter.final_calls, 0)
        self.assertNotIn(invented, str(self.adapter.contexts[-1]))
        self.assertTrue(any("历史曾答复演示政策" in str(message.content)
                            for message in self.adapter.contexts[-1]))

    async def test_new_round_after_delete_does_not_inherit_historical_policy(self):
        self.setup_graph()
        first = await self.ask()
        self.assertIn(QUOTE, first["final_answer"])
        self.retriever.deleted = True
        second = await self.ask()
        self.assertNotIn(QUOTE, second["final_answer"])
        self.assertEqual(second["events"][-1]["faq_status"], "unsupported")
        # Historical raw answer is retained by checkpoint/public history, but
        # current model input contains only its explicit historical marker.
        self.assertNotIn(QUOTE, "".join(str(message.content) for message in self.adapter.contexts[-1]))

    async def test_duplicate_candidate_id_is_not_silently_overwritten(self):
        from after_sales_agent.rag.evidence import validate_evidence_decision
        self.setup_graph()
        candidate = (await self.retriever.search("运费"))[0]
        errors = validate_evidence_decision(EvidenceDecision(status="unsupported"), [candidate, candidate])
        self.assertIn("duplicate_candidate_doc_id", errors)

    async def test_delete_during_hitl_keeps_confirmed_refund_and_does_not_resubmit(self):
        from test_conversations import FakeJava
        java = FakeJava()
        self.setup_graph()
        with patch("after_sales_agent.graph.workflow.java_client", new=java.client):
            first = await self.graph.ainvoke({"messages": [HumanMessage(content="我要申请退款")],
                "user_id": "demo-user", "order_id": "OD20261015001", "thread_id": "faq-publication",
                "turn_id": "refund-turn", "task_id": "refund-task", "final_answer": "", "turn_count": 0}, self.config)
            self.assertTrue(first.get("__interrupt__"))
            self.retriever.deleted = True
            result = await self.graph.ainvoke(Command(resume={"action": "confirm", "reason": "物流停滞", "notes": ""}), self.config)
        self.assertEqual(java.count("/refunds/submit"), 1)
        self.assertIn("RF-1", result["final_answer"])
        self.assertNotIn(QUOTE, result["final_answer"])
        answer = next(event for event in reversed(result["events"]) if event["type"] == "assistant_message")
        self.assertEqual(answer["citations"], [])
        self.assertEqual(result["messages"][-1].content, result["final_answer"])
