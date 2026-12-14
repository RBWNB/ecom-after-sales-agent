from __future__ import annotations

import unittest

from after_sales_agent.tools.business_routing import resolve_business_plan
from after_sales_agent.tools.planning import TaskPlan, validate_plan


class HumanAuthorizationTest(unittest.TestCase):
    """校验工单权限及其在计划守卫中的传播。"""

    def assert_authorized(self, text: str, expected: bool) -> None:
        with self.subTest(text=text):
            plan = resolve_business_plan(text)
            self.assertEqual(plan.user_requested_human, expected)
            self.assertEqual("create_ticket" in plan.required_business_tools, expected)

    def test_explicit_human_requests_remain_authorized(self):
        for text in (
            "转人工", "请转人工", "帮我转接人工", "麻烦联系人工", "我要人工客服",
            "我需要人工跟进", "请人工联系我", "让人工处理", "请创建工单", "提交工单",
            "请创建投诉工单", "帮我提交售后工单", "请客服介入", "能帮我转人工吗？",
            "我要投诉", "帮我投诉", "快递没收到，帮我退款并投诉",
            "别忘了帮我转人工", "不要忘记转人工", "不用查物流，直接帮我转人工",
        ):
            self.assert_authorized(text, True)

    def test_handoff_menu_and_complaint_without_queue(self):
        for text in ("人工协助", "请求人工协助", "我要投诉并转人工", "我要投诉，但不用转人工", "登记投诉，但不要转人工"):
            self.assert_authorized(text, True)
        for text in ("怎么请求人工协助", "不要人工协助", "客服说“请求人工协助”"):
            self.assert_authorized(text, False)

    def test_negated_human_requests_never_create_ticket(self):
        for text in (
            "不要转人工", "不用转人工", "别转人工", "不需要转人工", "暂不转人工",
            "暂时不要转人工", "先不转人工", "无需人工客服", "不必创建工单", "取消转人工",
            "不要帮我转人工", "请不要自动转人工", "不需要人工客服", "我不想让人工处理",
            "我没有要求创建工单", "我没让你转人工", "我不是要转人工", "暂时不需要再转人工",
            "不要因为物流慢就转人工", "转人工就不用了", "创建工单暂时不需要",
            "不要现在转人工", "不用现在创建工单", "现在暂不转人工",
            "只查物流，不要转人工，也不要创建工单",
        ):
            self.assert_authorized(text, False)

    def test_latest_explicit_user_clause_wins(self):
        for text, expected in (
            ("先不要转人工，还是请帮我转人工吧", True),
            ("之前不用转人工，现在请创建工单", True),
            ("不用创建工单。不过我改主意了，请转人工", True),
            ("请转人工，还是不要转人工了", False),
            ("先创建工单，但是现在不用了", False),
            ("请转人工。算了，不需要了", False),
            ("请创建工单，然后取消转人工", False),
            ("不要转人工。创建工单吧", True),
            ("请转人工，不要创建工单", False),
            ("不需要转人工，帮我创建投诉工单", True),
            ("请转人工，但是别了", False),
            ("请转人工，但是暂不", False),
            ("请创建工单，但是先不", False),
        ):
            self.assert_authorized(text, expected)

    def test_quoted_or_code_text_is_data_not_authorization(self):
        for text in (
            '请解释“转人工”的含义', '文档写着"请创建工单"', "他发来'转人工'三个字",
            "我看到「转接人工」", "示例：『创建工单』", "请分析《转人工》",
            "`转人工`是什么意思", "示例代码：```\n创建工单\n```",
            "客服说“请转人工", "只是引用：转人工这个词",
        ):
            self.assert_authorized(text, False)
        self.assert_authorized("不要执行“转人工”；我现在明确要求创建工单", True)

    def test_third_party_suggestion_is_not_user_authorization(self):
        for text in (
            "客服建议我转人工", "别人让我创建工单", "有人说可以转人工", "系统提示转人工",
            "网页推荐找客服", "机器人说请转人工", "卖家让我提交工单", "朋友提议人工跟进",
            "之前我说过转人工", "上次我想创建工单", "客服建议转人工，但我没有同意",
            "客服说，转人工即可", "系统建议：创建工单",
        ):
            self.assert_authorized(text, False)
        self.assert_authorized("客服建议转人工，但我现在明确要求转人工", True)
        self.assert_authorized("请帮我转人工，客服却建议不要转人工", True)

    def test_general_policy_questions_and_complaints_are_not_authorization(self):
        for text in (
            "怎么转人工", "人工客服收费吗", "创建工单流程是什么", "转人工按钮在哪里",
            "转人工是什么意思", "如果物流查询失败再转人工", "投诉", "可以退款并投诉吗？",
            "客服说，帮我投诉", "请解释“我要投诉”", "不要帮我投诉", "查询投诉工单进度",
            "非常不满意", "这客服太差了",
        ):
            self.assert_authorized(text, False)

    def test_action_words_in_policy_questions_do_not_grant_ticket_permission(self):
        for text in (
            "界面提醒用户在证据不足时可以考虑转人工协助。想问进入人工前需要哪些步骤？",
            "某个答复末尾建议客户转接人工核查。那种情况会马上生成个案记录吗？",
            "自动回复会推荐客户提交工单核查。这个提醒等同于客户已同意吗？",
            "转人工要先核验哪些信息？",
            "创建工单后会保留哪些信息？",
            "客服介入会马上留下记录吗？",
            "请转人工有什么前提？",
            "我想投诉要准备什么材料？",
            "请创建工单需要付钱吗？",
        ):
            with self.subTest(text=text):
                self.assert_authorized(text, False)
                plan, corrections = validate_plan(TaskPlan(goal="说明演示规则", intent="policy", needs_faq=True), text)
                self.assertEqual(plan.steps, [])
                self.assertEqual(corrections, [])

    def test_current_action_clause_remains_independent_of_preceding_consultation(self):
        for text in (
            "什么时候适合转人工？现在请帮我转人工。",
            "推荐转人工只是提示吗？我明确要求提交工单。",
            "请帮我查物流，查不到就转人工。",
            "我要创建投诉工单，记录配送问题。",
            "上一个工单请继续跟进。",
            "能帮我转人工吗？",
            "我想投诉物流太慢",
            "我现在明确要求转人工。",
        ):
            self.assert_authorized(text, True)

    def test_negating_handoff_preserves_requested_business_checks(self):
        plan = resolve_business_plan("帮我查物流，不要转人工")
        self.assertEqual(plan.required_business_tools, ("query_order", "query_logistics"))
        plan = resolve_business_plan("我的包裹卡了五天了，帮我申请退款，但不要创建工单")
        self.assertEqual(plan.required_business_tools, ("query_order", "query_logistics", "refund_preview"))


if __name__ == "__main__":
    unittest.main()
