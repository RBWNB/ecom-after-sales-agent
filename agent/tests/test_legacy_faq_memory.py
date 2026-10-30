"""S2 history lacks S3 policy markers and must not revive deleted policy text."""
from __future__ import annotations

import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.memory import build_model_context, mark_policy_history, sanitize_messages


POLICY = "旧演示政策：运费由用户承担。"


class LegacyFAQMemoryTests(unittest.TestCase):
    """核对缺少S3标记的旧会话仅作为历史线索，不恢复已失效政策的当前效力。"""
    def test_matching_old_event_marks_policy_without_changing_public_text(self):
        old = AIMessage(content=POLICY, id="old-answer", additional_kwargs={"other": "kept"})
        result = mark_policy_history([HumanMessage(content="运费？"), old], [
            {"type": "assistant_message", "content": POLICY, "faq_status": "supported", "citations": [{"doc_id": "OLD"}]}])
        self.assertTrue(result[-1].additional_kwargs["faq_snapshot"])
        self.assertEqual(result[-1].additional_kwargs["other"], "kept")
        self.assertEqual(result[-1].id, "old-answer")
        self.assertEqual(result[-1].content, POLICY)
        self.assertNotIn("faq_snapshot", old.additional_kwargs)

    def test_legacy_unmarked_earlier_answers_are_hidden_for_indirect_followup(self):
        messages = [HumanMessage(content="运费如何处理？"), AIMessage(content=POLICY),
                    HumanMessage(content="谢谢"), AIMessage(content="不客气"),
                    HumanMessage(content="还按刚才那样办吗？")]
        # The checkpoint's latest events contain only the unrelated last round.
        marked = mark_policy_history(messages, [{"type": "assistant_message", "content": "不客气"}], legacy=True)
        context = build_model_context("当前任务", marked)
        self.assertNotIn(POLICY, "".join(str(item.content) for item in context))
        self.assertEqual(marked[1].content, POLICY)
        self.assertEqual(messages[1].content, POLICY)

    def test_explicit_false_s3_nonpolicy_marker_survives_sanitizing_and_legacy_pass(self):
        business = AIMessage(content="已取消本次退款，未提交申请。", additional_kwargs={"faq_snapshot": False})
        result = mark_policy_history(sanitize_messages([business]), legacy=True)
        self.assertIs(result[0].additional_kwargs["faq_snapshot"], False)
        context = build_model_context("当前任务", [HumanMessage(content="取消"), result[0], HumanMessage(content="结果呢？")])
        self.assertIn(business.content, "".join(str(item.content) for item in context))

    def test_current_evidence_marks_latest_final_when_no_old_event_exists(self):
        messages = [AIMessage(content="无关旧答复", additional_kwargs={"faq_snapshot": False}), AIMessage(content=POLICY)]
        marked = mark_policy_history(messages, has_evidence=True)
        self.assertIs(marked[0].additional_kwargs["faq_snapshot"], False)
        self.assertIs(marked[1].additional_kwargs["faq_snapshot"], True)

    def test_marking_does_not_break_tool_pairs_or_alter_user_text(self):
        human = HumanMessage(content=POLICY)
        call = AIMessage(content="", tool_calls=[{"name": "query_order", "args": {}, "id": "tool-1", "type": "tool_call"}])
        tool = ToolMessage(content='{"ok":true}', name="query_order", tool_call_id="tool-1")
        empty = AIMessage(content="")
        result = mark_policy_history([human, call, tool, empty], legacy=True)
        self.assertIs(result[0], human)
        self.assertIs(result[1], call)
        self.assertIs(result[2], tool)
        self.assertIs(result[3], empty)

    def test_default_pass_does_not_guess_unmarked_content_without_legacy_flag(self):
        old = AIMessage(content=POLICY)
        self.assertIs(mark_policy_history([old])[0], old)


if __name__ == "__main__":
    unittest.main()
