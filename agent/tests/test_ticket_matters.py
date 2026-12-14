"""Regression coverage for current descriptions and prior matter references."""
import unittest

from after_sales_agent.tools.business_routing import requested_ticket_kind
from after_sales_agent.graph.ticket_matters import needs_context, select_matter


class TicketMatterTests(unittest.TestCase):
    """Check the no-write decisions made before the Java ticket API."""

    current_description = (
        "我按配送通知等了一整天也没见到货，请创建投诉工单，把这件事记进去。"
        "我还没收到这笔订单，请帮我申请退款。"
    )
    prior = {"ticket_id": "TK-7", "matter_id": "matter-7", "order_id": "order-1"}

    def select(self, text, matters, *, has_previous=False):
        return select_matter(text, matters, task_id="task-1",
                             thread_id="thread-1", has_previous=has_previous)

    def test_creation_uses_empty_java_context_for_current_description(self):
        for text in (self.current_description, "请创建投诉工单， 将这件事记录到本次投诉工单里。"):
            with self.subTest(text=text):
                self.assertTrue(needs_context(text, has_previous=False))
                selection, prompt = self.select(text, [])
                self.assertEqual(selection["matter_action"], "create")
                self.assertEqual(prompt, "")

    def test_current_description_does_not_implicitly_reuse_a_prior_ticket(self):
        selection, prompt = self.select(self.current_description, [self.prior])
        self.assertIsNone(selection)
        self.assertIn("TK-7", prompt)
        self.assertIsNone(self.select(self.current_description, [], has_previous=True)[0])

    def test_weak_reference_or_typed_continuation_cannot_create_without_history(self):
        for text in ("请创建投诉工单，这件事你知道。", "请继续跟进这件事"):
            with self.subTest(text=text):
                self.assertIsNone(self.select(text, [])[0])

    def test_explicit_followup_preserves_authoritative_matter(self):
        for text in ("请继续跟进这件事", "这件事", "请继续跟进 TK-7"):
            with self.subTest(text=text):
                selection, prompt = self.select(text, [self.prior], has_previous=True)
                self.assertEqual(selection, {"matter_action": "continue", "matter_id": "matter-7",
                                             "order_id": "order-1"})
                self.assertEqual(prompt, "")
        two = [self.prior, {"ticket_id": "TK-8", "matter_id": "matter-8"}]
        self.assertIsNone(self.select("请继续跟进这件事", two, has_previous=True)[0])
        self.assertEqual(self.select("请继续跟进 TK-7", two, has_previous=True)[0]["matter_id"], "matter-7")

    def test_conflicting_new_matter_and_explicit_ticket_never_creates(self):
        text = "请创建投诉工单，这是新事项，TK-99。"
        self.assertTrue(needs_context(text, has_previous=False))
        self.assertIsNone(self.select(text, [])[0])
        self.assertIsNone(self.select("我要投诉新事项，请接着处理原工单。", [self.prior])[0])

    def test_nonempty_invalid_java_context_does_not_count_as_empty(self):
        for text in (self.current_description, "请创建投诉工单"):
            with self.subTest(text=text):
                self.assertIsNone(self.select(text, [{"ticket_id": "TK-7"}])[0])

    def test_explicit_delivery_complaint_command_has_authorization_without_hypotheticals(self):
        explicit = "我要为配送问题新建投诉工单"
        self.assertEqual(requested_ticket_kind(f"没送来，{explicit}，请把这件事写进工单里。"), "投诉")
        for text in (explicit + "？", "如果订单仍未送达，" + explicit, f"客服说，{explicit}。",
                     f"请解释「{explicit}」的功能。", f"{explicit}，先不用了。"):
            with self.subTest(text=text):
                self.assertIsNone(requested_ticket_kind(text))

    def test_complaint_can_refer_to_current_delivery_description_only_with_empty_context(self):
        text = "物流显示签收，可承运人没有说清交付情况。我想投诉这件事。"
        self.assertTrue(needs_context(text, False))
        self.assertEqual(self.select(text, [])[0]["matter_action"], "create")
        self.assertIsNone(self.select(text, [self.prior], has_previous=True)[0])
        self.assertIsNone(self.select("我想投诉这件事。", [])[0])
        self.assertIsNone(self.select("上次物流显示签收。我想投诉这件事。", [])[0])
