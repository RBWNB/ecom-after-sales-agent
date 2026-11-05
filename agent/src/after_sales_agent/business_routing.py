from __future__ import annotations

import re
from dataclasses import dataclass


TOOL_ORDER = ("query_order", "query_logistics", "refund_preview", "create_ticket")

_POLICY_TERMS = (
    "规则", "政策", "条件", "标准", "多久", "几天", "时效", "流程", "怎么处理", "是什么意思",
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
    "创建投诉工单", "提交投诉工单", "创建售后工单", "提交售后工单",
    "我要投诉", "我想投诉", "帮我投诉", "替我投诉", "请投诉", "退款并投诉", "退款且投诉",
    "请继续跟进", "帮我继续跟进", "我要继续跟进",
)
_HUMAN_ACTION = re.compile("|".join(re.escape(item) for item in sorted(_HUMAN_ACTIONS, key=len, reverse=True)))
_QUOTED_TEXT = re.compile(
    r"```[\s\S]*?(?:```|$)|`[^`]*(?:`|$)|“[^”]*(?:”|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)"
    r'|《[^》]*(?:》|$)|"[^"]*(?:"|$)|\'[^\']*(?:\'|$)'
)
_HUMAN_CLAUSE = re.compile(r"[，,。.!！?？；;\n]+|但是|不过|然而|但|还是|改为|改成|然后|接着|后来")
_REPORTED_REQUEST = re.compile(
    r"(?:他|她|他们|别人|有人|朋友|同事|商家|卖家|客服|坐席|机器人|系统|页面|网页|faq|政策|文档|教程)"
    r".{0,6}?(?:说|建议|提议|让我|叫我|要求我|提醒|提示|推荐|写着|显示|表示|问我)"
)
_HISTORICAL_REQUEST = re.compile(r"(?:之前|此前|昨天|上次|原来|曾经|刚才).{0,8}(?:说|提过|想|要|打算)")
_NEGATIVE_REQUEST = re.compile(
    r"不要|不用|(?<!特)别|不需要|无需|不必|暂不|先不|暂时不|不想|不愿|不希望|不打算|取消"
    r"|没有要求|没要求|没有让|没让|没说要|不是(?:想|要|让|请|要求)?|不$"
)
_REQUEST_WITHDRAWAL = re.compile(
    r"^(?:我|那|这次|这个|先|暂时|现在|请|就)*(?:不用|不要|不需要|不必|无需|暂不|先不|别|拒绝|取消|算了|免了|没有同意)"
    r"(?:了|吧|啦|谢谢)?$"
)
_INFORMATIONAL_REQUEST = re.compile(r"如何|怎么|什么意思|是什么意思|什么是|规则|政策|流程|收费|费用|按钮|选项|功能|例子|示例|引用|转述")
_DIRECT_REQUEST_PREFIX = re.compile(
    r"(?:请|麻烦|劳烦|帮我|为我|替我|给我|我(?:要|需要|希望|同意|决定|选择|要求)|我想(?:要|请|让))"
    r"(?:你|马上|直接|立即|先|继续|帮我|为我|替我|给我|让|安排|一下|尽快)*$"
)
_EXPLICIT_SELF_REQUEST = re.compile(r"我(?:明确)?(?:要求|决定|选择|同意)|我的请求是|明确要求")
_CURRENT_DELAY = re.compile(
    r"(?:停滞|卡住|卡了|未更新).{0,8}(?:\d+|[一二两三四五六七八九十]+)\s*天(?:了|啦)"
)


def requested_ticket_kind(query: str) -> str | None:
    """Recognize current, unquoted requests, with the latest explicit clause winning.

    This is a conservative authorization gate, not a general semantic classifier.
    Quoted examples, third-party suggestions and ordinary complaints never grant
    permission; complex or implicit phrasing can be clarified by the planner.
    """
    unquoted = _QUOTED_TEXT.sub("", query.lower())
    text = re.sub(r"[^\S\n]+", "", unquoted)
    authorized = None
    reported_introduction = False
    for clause in filter(None, _HUMAN_CLAUSE.split(text)):
        matches = list(_HUMAN_ACTION.finditer(clause))
        reported = bool(_REPORTED_REQUEST.search(clause) or _HISTORICAL_REQUEST.search(clause))
        if reported:
            # Also protect a following bare clause in “客服说，转人工即可”.
            reported_introduction = not matches
            continue
        if reported_introduction:
            if not _EXPLICIT_SELF_REQUEST.search(clause):
                continue
            reported_introduction = False
        if not matches:
            if _REQUEST_WITHDRAWAL.fullmatch(clause):
                authorized = None
            continue
        if re.search(r"如果|假如|倘若|万一|要是", clause):
            continue
        for match in matches:
            prefix, suffix = clause[:match.start()], clause[match.end():]
            # “别忘了转人工” is a reminder, rather than a refusal of handoff.
            prefix = re.sub(r"(?:别|不要)忘(?:记|了)?", "", prefix)
            if _NEGATIVE_REQUEST.search(prefix) or re.match(
                r"^(?:就|先|暂时)?(?:不用|不要|不需要|不必|算了|免了|取消)", suffix
            ):
                authorized = None
            elif re.search(r"进度|处理好了吗|处理结果|工单状态", clause) and re.search(r"查|询问|看看|如何", clause):
                continue
            elif _INFORMATIONAL_REQUEST.search(clause) and not _DIRECT_REQUEST_PREFIX.search(prefix):
                continue
            elif match.group() in ("退款并投诉", "退款且投诉") and (prefix or suffix in ("吗", "么")) and not _DIRECT_REQUEST_PREFIX.search(prefix):
                continue
            else:
                if "投诉" in match.group():
                    authorized = "投诉"
                elif authorized is None:
                    authorized = "人工协助"
    return authorized


def user_requested_human(query: str) -> bool:
    return requested_ticket_kind(query) is not None


def user_requested_refund_check(query: str) -> bool:
    """Conservative current-user permission for a case preview, never model intent.

    Quotes/reports/hypotheticals cannot grant permission. Unrecognized phrasing
    remains a clarification rather than an inferred refund operation.
    """
    text = re.sub(r"[^\S\n]+", "", _QUOTED_TEXT.sub("", query.lower()))
    authorized = False
    reported_introduction = False
    for clause in filter(None, re.split(_HUMAN_CLAUSE.pattern + r"|并且|并|同时", text)):
        if _REPORTED_REQUEST.search(clause) or _HISTORICAL_REQUEST.search(clause):
            reported_introduction = True
            continue
        if reported_introduction:
            if not _EXPLICIT_SELF_REQUEST.search(clause):
                continue
            reported_introduction = False
        action = any(term in clause for term in _REFUND_ACTIONS)
        personal = any(term in clause for term in _PERSONAL_REFERENCES)
        eligibility = personal and any(term in clause for term in (
            *_REFUND_ELIGIBILITY_QUESTIONS, "退款资格", "退款预检", "退款金额"))
        delay = bool(_CURRENT_DELAY.search(clause)) and "退款" in clause
        if "退款" in clause and _NEGATIVE_REQUEST.search(clause):
            authorized = False
            continue
        if not (action or eligibility or delay):
            if _REQUEST_WITHDRAWAL.fullmatch(clause):
                authorized = False
            continue
        if _NEGATIVE_REQUEST.search(clause):
            authorized = False
            continue
        if re.search(r"如果|假如|倘若|万一|要是|如何|怎么|什么意思|是什么|规则|政策|流程|例子|示例|转述", clause):
            continue
        authorized = True
    return authorized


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
    explicit_human_request = user_requested_human(query)

    faq_query_required = any(term in text for term in _POLICY_TERMS)
    current_order_query = any(term in text for term in _CURRENT_ORDER_FACTS)
    current_logistics_query = any(term in text for term in _CURRENT_LOGISTICS_FACTS)
    current_delay = bool(_CURRENT_DELAY.search(text))

    refund_preview_required = user_requested_refund_check(query)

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
