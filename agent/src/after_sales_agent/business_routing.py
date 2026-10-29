from __future__ import annotations

import re
from dataclasses import dataclass


TOOL_ORDER = ("query_order", "query_logistics", "refund_preview", "create_ticket")

_POLICY_TERMS = (
    "规则", "政策", "条件", "标准", "多久", "几天", "时效", "流程", "怎么处理",
    "如何处理", "怎么申请", "如何申请", "可以申请吗", "能不能申请", "收费吗", "运费",
    "赔偿", "保修", "退货", "换货", "维修", "补发", "退款",
)
_PERSONAL_REFERENCES = (
    "我的订单", "我这单", "我这笔", "这单", "这笔订单", "当前订单", "这个订单", "该订单",
    "订单号", "我的包裹", "我包裹", "我的快递", "我快递", "我这件", "这件商品",
    "我的物流", "我物流", "帮我查", "帮我看看", "替我", "帮我申请", "帮我退款", "给我退款",
)
_CURRENT_ORDER_FACTS = (
    "查订单", "订单状态", "订单进度", "订单详情", "订单信息", "实付金额", "支付金额",
    "买的什么", "什么时候付款", "是否付款", "有没有付款",
)
_CURRENT_LOGISTICS_FACTS = (
    "查物流", "查询物流", "物流到哪", "快递到哪", "包裹到哪", "物流信息", "物流状态",
    "物流轨迹", "没收到", "未收到", "还没收到", "还没到", "显示签收", "已签收",
    "物流停滞", "物流卡住", "包裹卡", "包裹停滞", "快递卡住", "物流未更新", "包裹在哪",
)
_REFUND_ACTIONS = (
    "帮我退款", "替我退款", "我要退款", "我要申请退款", "帮我申请退款",
    "开始退款预检", "帮我预检", "替我预检", "我要预检", "生成退款申请", "提交退款申请",
)
_REFUND_ELIGIBILITY_QUESTIONS = (
    "能不能退", "能退吗", "能退款吗", "可以退吗", "可以退款吗", "是否能退",
    "是否能退款", "是否可以退", "是否可以退款", "符合退款", "符合条件吗", "能退多少钱", "能退多少", "退多少钱",
    "退款条件", "可申请退款吗", "可以申请退款吗", "是否可以申请退款", "能申请退款吗", "能否申请退款",
)
_HUMAN_ACTIONS = (
    "转人工", "转接人工", "请转人工", "人工客服", "找人工", "我要人工", "需要人工",
    "请人工联系", "联系人工", "让人工处理", "我要人工处理", "人工跟进", "创建工单",
    "提交工单", "转给客服", "转交客服", "找客服", "客服介入",
)
_CURRENT_DELAY = re.compile(
    r"(?:停滞|卡住|卡了|未更新).{0,8}(?:\d+|[一二两三四五六七八九十]+)\s*天(?:了|啦)"
)


@dataclass(frozen=True)
class BusinessRoutePlan:
    faq_query_required: bool
    faq_support_status: str
    business_check_required: bool
    required_business_tools: tuple[str, ...]
    business_check_reason_codes: tuple[str, ...]
    user_requested_human: bool


def resolve_business_plan(query: str) -> BusinessRoutePlan:
    """Resolve mandatory policy/business routes from the original user text.

    FAQ evidence is deliberately not an input: it cannot decide whether Java
    order facts or a refund preview are required.
    """
    text = re.sub(r"\s+", "", query).lower()
    has_personal_reference = any(term in text for term in _PERSONAL_REFERENCES)
    explicit_human_request = any(term in text for term in _HUMAN_ACTIONS)

    faq_query_required = any(term in text for term in _POLICY_TERMS)
    current_order_query = any(term in text for term in _CURRENT_ORDER_FACTS)
    current_logistics_query = any(term in text for term in _CURRENT_LOGISTICS_FACTS)
    current_delay = bool(_CURRENT_DELAY.search(text))

    explicit_refund_action = any(term in text for term in _REFUND_ACTIONS)
    personal_refund_eligibility = has_personal_reference and any(
        term in text
        for term in (*_REFUND_ELIGIBILITY_QUESTIONS, "退款资格", "退款预检", "退款金额")
    )
    personal_delay_refund = current_delay and "退款" in text
    refund_preview_required = (
        explicit_refund_action or personal_refund_eligibility or personal_delay_refund
    )

    required: set[str] = set()
    reasons: list[str] = []
    if refund_preview_required:
        required.update(("query_order", "query_logistics", "refund_preview"))
        reasons.append("personal_refund_check")
    else:
        if current_order_query or (has_personal_reference and "订单" in text and not faq_query_required):
            required.add("query_order")
            reasons.append("current_order_fact")
        if current_logistics_query or current_delay:
            # A general threshold question such as “物流停滞几天可退款” is a
            # policy query; a present-tense case such as “物流卡了五天了” is not.
            current_case_signal = any(
                term in text
                for term in ("没收到", "未收到", "还没收到", "显示签收", "已签收", "物流卡了", "包裹卡")
            )
            general_threshold = (
                faq_query_required
                and not has_personal_reference
                and not current_delay
                and not current_case_signal
            )
            if not general_threshold:
                required.update(("query_order", "query_logistics"))
                reasons.append("current_logistics_fact")

    if explicit_human_request:
        required.add("create_ticket")
        reasons.append("explicit_human_request")
    ordered_tools = tuple(name for name in TOOL_ORDER if name in required)
    return BusinessRoutePlan(
        faq_query_required=faq_query_required,
        faq_support_status="not_checked",
        business_check_required=bool(ordered_tools),
        required_business_tools=ordered_tools,
        business_check_reason_codes=tuple(dict.fromkeys(reasons)),
        user_requested_human=explicit_human_request,
    )
