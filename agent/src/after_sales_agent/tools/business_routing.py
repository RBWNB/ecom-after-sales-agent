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
_UNDELIVERED = r"(?:尚未|仍未|还未|还没|未|没有|没)(?:送达|交付|签收|收到)"
_CURRENT_REFUND_TARGET = rf"(?:我的|我?这(?:笔|个)?|当前|本次|该)(?:{_UNDELIVERED}的?)?(?:订单|包裹|商品)"
_EXPLICIT_REFUND_PRECHECK = re.compile(
    rf"(?:(?:(?:请|麻烦|劳烦)你?(?:先)?(?:为|给|替)(?:{_CURRENT_REFUND_TARGET}|我)"
    r"|(?:请|麻烦|劳烦)?(?:先)?帮我|我(?:想(?:要)?|希望|要|需要|要求|决定))"
    r"(?:先)?(?:做|进行|发起|办理|启动)(?:一次|一下|一笔)?(?:半额|部分|全额)?(?:模拟)?退款(?:的)?预检"
    rf"|我(?:明确)?(?:要求|决定|选择|要)申请{_UNDELIVERED}的?(?:订单|包裹|商品)的模拟退款)"
    r"(?:一下|吧|谢谢)?"
)
_TARGET_FIRST_PRECHECK = re.compile(
    rf"{_CURRENT_REFUND_TARGET}(?:也)?请(?:先)?帮我(?:先)?做(?:一次|一下)?(?:模拟)?退款预检(?:一下|吧|谢谢)?"
)
_DIRECT_REFUND_HANDLING = re.compile(r"(?:请|麻烦|劳烦)?(?:先)?帮我(?:先)?处理(?:这笔|这单的)?(?:模拟)?退款(?:吧|谢谢)?")
_REQUEST_EXAMPLE = re.compile(
    r"如果|假设|假定|假如|假想|倘若|万一|要是|举例|例如|示例|示范|原话|转述|引述|^若"
    r"|(?:客服|坐席|商家|卖家|教程|文档)(?:向我|给我|对我)?(?:这样|这么)?"
    r"(?:解释|说明|回复)(?:说|如下|[：:]|$)"
)
_REFUND_ELIGIBILITY_QUESTIONS = (
    "能不能退", "能退吗", "能退款吗", "可以退吗", "可以退款吗", "是否能退",
    "是否能退款", "是否可以退", "是否可以退款", "符合退款", "符合条件吗", "能退多少钱", "能退多少", "退多少钱",
    "退款条件", "可申请退款吗", "可以申请退款吗", "是否可以申请退款", "能申请退款吗", "能否申请退款",
)
_HUMAN_ACTIONS = (
    "人工协助", "请求人工协助", "转人工", "转接人工", "请转人工", "人工客服", "找人工", "我要人工", "需要人工",
    "请人工联系", "联系人工", "让人工处理", "我要人工处理", "人工跟进", "创建工单",
    "提交工单", "转给客服", "转交客服", "找客服", "客服介入",
    "创建投诉工单", "提交投诉工单", "创建售后工单", "提交售后工单",
    "我要投诉", "我想投诉", "帮我投诉", "替我投诉", "请投诉", "退款并投诉", "退款且投诉",
    "请继续跟进", "帮我继续跟进", "我要继续跟进",
)
_EXPLICIT_COMPLAINT_CREATE = (
    r"我要为(?:本次|这次)?(?:配送|派送|物流|快递)(?:通知|服务)?(?:问题|延误|异常)新建投诉工单"
)
_HUMAN_ACTION = re.compile("|".join(
    [f"^{_EXPLICIT_COMPLAINT_CREATE}$", r"我(?:现在|目前|这次|也|还|明确)*需要人工",
     *(re.escape(item) for item in sorted(_HUMAN_ACTIONS, key=len, reverse=True))]
))
_CURRENT_COMPLAINT = re.compile(r"^我明确要投诉|^请(?:你)?(?:建|新建|创建)一张投诉工单(?:吧|谢谢)?$")
_DIRECT_COMPLAINT_CLAUSE = re.compile(rf"(?:^|[，,。！!；;\n]){_EXPLICIT_COMPLAINT_CREATE}(?=$|[，,。！!；;\n])")
_QUOTED_TEXT = re.compile(
    r"```[\s\S]*?(?:```|$)|`[^`]*(?:`|$)|“[^”]*(?:”|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)"
    r'|《[^》]*(?:》|$)|"[^"]*(?:"|$)|\'[^\']*(?:\'|$)'
)
_REQUEST_CLAUSE_BOUNDARY = r"[，,。.!！?？；;\n]+|但是|不过|然而|但|改为|改成|然后|接着|后来"
_REPORTED_REQUEST = re.compile(
    r"(?:他|她|他们|别人|有人|朋友|同事|家里人|家人|商家|卖家|客服|坐席|机器人|系统|页面|网页|faq|政策|文档|教程)"
    r".{0,6}?(?:说|建议|提议|让我|叫我|要求我|提醒|提示|推荐|写着|显示|表示|问我|转来|转发|转述|转给我)"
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
_REFUND_CLAUSE_BOUNDARY = re.compile(_REQUEST_CLAUSE_BOUNDARY + r"|并且|并|同时")
_REFUND_REQUEST_BOUNDARY = re.compile(r"[。.!！?？；;\n]+|但是|不过|然而|但|改为|改成|然后|接着|后来|另外|顺便")
_CURRENT_CASE_REFERENCE = re.compile(
    r"(?:我(?:的|(?:就)?这(?:一(?:笔|个)?|笔|个)?)|这(?:一(?:笔|个)?|笔|个)?|本(?:次|笔|单)?|当前)(?:订单|包裹|商品|单)"
)
_CURRENT_CASE_LOOKUP = re.compile(r"(?:帮|给|替|为)我(?:先)?(?:查|核实|核对|看)|(?:请|麻烦|劳烦)(?:先)?(?:查|核实|核对|看)")
_CASE_ELIGIBILITY = re.compile(
    r"(?:有(?:没有)?|具备|够不够|符合)(?:申请|办理)?(?:模拟)?退款(?:的)?(?:资格|条件)"
    r"|(?:有(?:没有)?|具备|够不够|符合)(?:资格|条件)(?:来)?(?:申请|办理)?(?:模拟)?退款"
    r"|能否申请退款"
)
_NON_CASE_QUALIFICATION = re.compile(r"一般(?:情况下|而言|来说)|通常|只想了解政策|通用规则|别人的|家人的|朋友的|其他(?:人|订单)")
_DECLINED_HUMAN_ACTION = re.compile(
    r"(?:不用|不要|不需要|不想|不打算|不必|别)(?:再|先)?(?:转(?:接)?人工|找(?:人工)?客服|投诉)"
    r"|(?:转(?:接)?人工|找(?:人工)?客服|投诉)(?:就|先|暂时)?(?:不用了?|不要了?|不需要|不必)"
)
REFUND_RECEIPT_ID = re.compile(
    r"(?<![0-9a-z_-])(?:RF\d{8}-[0-9a-f]{16}|RF-[0-9a-z-]{1,40}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?![0-9a-z_-])", re.I,
)
_REFUND_FORM = r"(?:表单|草稿|预检结果)"
_REFUND_SUBMISSION_OPTION = r"(?:提交|确认)(?:(?:模拟)?退款申请)?"
_DEFERRED_REFUND_CHOICE = re.compile(
    rf"(^|{_REFUND_CLAUSE_BOUNDARY.pattern})"
    # Without 再/才, require an explicit 之后/后 to mark the decision as future.
    rf"(?:(?:等)?(?:(?:我)?(?:打开|查看|核对|看完|看过|拿到)(?:完)?{_REFUND_FORM}|{_REFUND_FORM}出来)"
    r"(?:(?:之后|后)(?:我)?(?:再|才)?|(?:我)?(?:再|才))"
    r"|(?:我)?(?:准备|打算|会先)(?:查看|核对|看完)(?:退款)?草稿(?:金额)?[，,](?:我)?(?:再|才))"
    r"(?:决定|选择)(?:是|要)?"
    rf"(?:{_REFUND_SUBMISSION_OPTION}还是取消|取消还是{_REFUND_SUBMISSION_OPTION})"
    rf"(?=$|{_REFUND_CLAUSE_BOUNDARY.pattern})"
)
_INFORMATIONAL_REQUEST = re.compile(r"如何|怎么|什么意思|是什么意思|什么是|规则|政策|流程|收费|费用|按钮|选项|功能|例子|示例|引用|转述")
_DIRECT_REQUEST_PREFIX = re.compile(
    r"(?:请|麻烦|劳烦|帮我|为我|替我|给我|我(?:现在|这次|就|也|还|明确)*"
    r"(?:要|需要|希望|同意|决定|选择|要求|想(?:要|请|让)?))"
    r"(?:你|现在|马上|直接|立即|先|继续|再次|重新|帮我|为我|替我|给我|让|安排|一下|尽快)*$"
)
_TICKET_COMMAND_PREFIX = re.compile(
    r"(?:现在|这次|本次|先|就|直接|马上|立即|继续|再次|再|也|并且|并|同时)*"
    r"(?:(?:查不到|查不了|查询失败|查询不成功)(?:就|再))?"
)
_TICKET_COMMAND_SUFFIX = re.compile(r"(?:我|处理|跟进|一下|吧|呀|啦|啊|谢谢)*")
_TICKET_MENTION_PREFIX = re.compile(r"建议|推荐|提示|提到|提及|为例|(?:客户|用户|买家|助手|模型).{0,8}说")
_TICKET_HYPOTHETICAL_SUFFIX = re.compile(
    r"^(?:的话|的时候|(?:时|后)(?:会|是否|要|能)|的(?:说法|条件|含义)"
    r"|有没有|有什么|有哪些|需不需要|要不要"
    r"|(?:还|也)?(?:需要|需|要|得|会)[^。！？!?]*(?:什么|哪些|多少|[吗么]$))"
)
_EXPLICIT_SELF_REQUEST = re.compile(r"我(?:明确)?(?:要求|决定|选择|同意)|我的请求是|明确要求")
_CURRENT_DELAY = re.compile(
    r"(?:停滞|卡住|卡了|未更新).{0,8}(?:\d+|[一二两三四五六七八九十]+)\s*天(?:了|啦)"
)
_DIRECT_LOOKUP = re.compile(
    r"(?:请|麻烦|劳烦)?(?:帮我|给我)?(?:查下|查询|查|核实|核对|查看|看看)(?:一下)?"
    r"(?:我这笔|我的|当前|这笔|这)?(?:订单(?:(?:的)?(?:当前)?(?:状态|详情|信息|实付金额|支付金额|付款时间))?"
    r"|物流(?:(?:的)?(?:当前)?(?:状态|信息|轨迹))?)(?:[。！!？?])?"
)
_NUMBERED_LOGISTICS_LOOKUP = re.compile(
    r"(?:请|麻烦|劳烦|能否|能|可以)?(?:帮我|给我)?(?:查(?:询|看|下)?|核实|核对)(?:一下)?"
    r"(?P<order_id>OD\d+)(?:的)?物流(?:记录|状态|信息|轨迹)"
    r"(?:(?:有没有|有无|是否|是不是|是否已经)(?:已经|已)?(?:签收|送达|交付)(?:记录)?)?(?:吗|么)?"
)
_DEMO_POLICY_ONLY_CLAUSE = re.compile(
    r"(?:另外|这里)?(?:我)?(?:本轮|这轮|本次|这次)?(?:只(?:问|咨询|想了解)|仅(?:问|咨询|了解))"
    r"[^，,。！？!?；;]{0,10}演示[^，,。！？!?；;]{0,6}(?:政策|规则)"
)


def is_direct_fact_lookup(query: str) -> bool:
    """只有完整的单一查询句式才采用确定性订单或物流答复。"""
    return _DIRECT_LOOKUP.fullmatch(re.sub(r"\s+", "", query)) is not None


def asks_logistics_elapsed_days(query: str) -> bool:
    """仅识别当前包裹的停更计时查询；其他订单、办理或额外问题保留常规规划。"""
    text = re.sub(r"\s+", "", query)
    text = re.sub(r"‘(连续未更新|未更新|停更)’", r"\1", text)
    clauses = [part for part in re.split(r"[，,。；;！？!?]", text) if part]
    lookup = r"(?:请|麻烦)?(?:先)?(?:查|核对|核实)(?:一下)?(?:这票|这单|当前|我的)物流(?:记录|轨迹)?"
    # 仅当整轮都是查询、计时口径和展示要求时跳过模型澄清。
    display = (r"(?:要|想)?(?:给|为)(?:包裹|快递|订单)(?:写|做|加)(?:一?个|一条)?(?:连续)?(?:未更新|停更)(?:记录|备注)"
               r"|按(?:物流|系统)返回的完整天数(?:写|记录|填写)"
               r"|(?:请)?(?:告诉我|核对|查下|看看)?(?:连续)?(?:未更新|停更)(?:的)?(?:完整)?(?:天数|多少天|几天)")
    basis = (r"(?:备注里)?(?:能不能|可以|是否|能否|是)?(?:把这个数字)?(?:写成|算作|算|按|从)?"
             r"(?:从)?(?:付款|支付)(?:时|时间)?(?:开始|起)(?:算|计|计算)?(?:的天数)?(?:吗|么)?")
    return (any(re.fullmatch(lookup, part) for part in clauses)
            and any(re.fullmatch(basis, part) for part in clauses)
            and any(re.fullmatch(display, part) for part in clauses)
            and all(re.fullmatch(f"(?:{lookup}|{display}|{basis})", part) for part in clauses))


def is_demo_policy_with_current_logistics_lookup(query: str, order_id: str) -> bool:
    """识别指定当前订单的只读物流问句及单独声明的演示政策问句。"""
    text = re.sub(r"[^\S\n]+", "", _QUOTED_TEXT.sub("", query))
    if set(re.findall(r"OD\d+", text)) != {order_id}:
        return False
    clauses = [clause for clause in re.split(_REQUEST_CLAUSE_BOUNDARY, text) if clause]
    lookups = [clause for clause in clauses if _NUMBERED_LOGISTICS_LOOKUP.fullmatch(clause)]
    if (len(lookups) != 1 or not any(_DEMO_POLICY_ONLY_CLAUSE.match(clause) for clause in clauses)
            or user_requested_refund_check(query) or user_requested_human(query)):
        return False
    other_clauses = (re.sub(r"^(?:另外|再|也|同时|顺便)", "", clause) for clause in clauses if clause != lookups[0])
    return not any(_DIRECT_LOOKUP.fullmatch(clause) or _CURRENT_CASE_LOOKUP.match(clause)
                   or re.match(r"(?:请|麻烦|劳烦)?(?:帮我|为我|替我|给我)?(?:预约|安排上门)", clause)
                   for clause in other_clauses)


def requested_ticket_kind(query: str) -> str | None:
    """Recognize current, unquoted requests, with the latest explicit clause winning.

    This is a conservative authorization gate, not a general semantic classifier.
    Quoted examples, third-party suggestions and ordinary complaints never grant
    permission; complex or implicit phrasing can be clarified by the planner.
    """
    if re.fullmatch(r"(?:请帮我登记投诉|帮我登记投诉|登记投诉|我要投诉|帮我投诉|我想投诉)[，,。 ]*(?:但|但是|不过)?(?:不要|不用|无需|不需要)转人工[。！!]?", query.strip()):
        return "投诉"
    unquoted = _QUOTED_TEXT.sub("", query.lower())
    text = re.sub(r"[^\S\n]+", "", unquoted)
    authorized = None
    reported_introduction = False
    spans = re.split(_REQUEST_CLAUSE_BOUNDARY, text)
    clauses = ((clause, clause == span) for span in spans for clause in filter(None, span.split("还是")))
    for clause, uninterrupted in clauses:
        matches = list(_HUMAN_ACTION.finditer(clause))
        # 新口语表达只在完整请求句中成立，不从“还是”分开的备选项中取授权。
        current = _CURRENT_COMPLAINT.match(clause) if uninterrupted else None
        if current and not (_REQUEST_EXAMPLE.search(clause) or re.search(r"是否|要不要|[吗么]$", clause)):
            matches.insert(0, current)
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
        if _REQUEST_EXAMPLE.search(clause):
            continue
        for match in matches:
            action = match.group()
            prefix, suffix = clause[:match.start()], clause[match.end():]
            # “别忘了转人工” is a reminder, rather than a refusal of handoff.
            prefix = re.sub(r"(?:别|不要)忘(?:记|了)?", "", prefix)
            direct = _DIRECT_REQUEST_PREFIX.search(prefix)
            if _NEGATIVE_REQUEST.search(prefix) or re.match(
                r"^(?:就|先|暂时)?(?:不用|不要|不需要|不必|算了|免了|取消)", suffix
            ):
                authorized = None
            elif re.search(r"进度|处理好了吗|处理结果|工单状态", clause) and re.search(r"查|询问|看看|如何", clause):
                continue
            elif _INFORMATIONAL_REQUEST.search(clause) and not direct:
                continue
            elif _TICKET_MENTION_PREFIX.search(prefix) or _TICKET_HYPOTHETICAL_SUFFIX.search(suffix):
                continue
            elif action.endswith("新建投诉工单"):
                if (_DIRECT_COMPLAINT_CLAUSE.search(text)
                        and not re.search(r"如果|假设|假如|倘若|万一|要是|示例|转述|引述", text)):
                    authorized = "投诉"
            elif action in ("退款并投诉", "退款且投诉") and (prefix or suffix in ("吗", "么")) and not direct:
                continue
            elif not (direct or action.startswith(("请", "我", "帮我", "替我"))
                      or _TICKET_COMMAND_PREFIX.fullmatch(prefix) and _TICKET_COMMAND_SUFFIX.fullmatch(suffix)):
                # A weak action word can authorize only as a standalone command
                # or with a current request marker. Narrative mentions alone cannot.
                continue
            else:
                if "投诉" in action:
                    authorized = "投诉"
                elif authorized is None:
                    authorized = "人工协助"
    return authorized


def user_requested_human(query: str) -> bool:
    return requested_ticket_kind(query) is not None


def _refund_request_clauses(text: str):
    """Keep only preceding context from the same request for an eligibility question."""
    for request in _REFUND_REQUEST_BOUNDARY.split(text):
        # Keep an explicitly deferred two-option decision intact across the
        # comma so its trailing 取消 does not look like a current withdrawal.
        request = _DEFERRED_REFUND_CHOICE.sub(r"\1", request)
        prior = []
        for span in filter(None, _REFUND_CLAUSE_BOUNDARY.split(request)):
            scope = "，".join([*prior, span])
            yield from ((clause, clause == span, scope) for clause in filter(None, span.split("还是")))
            prior.append(span)


def user_requested_refund_check(query: str) -> bool:
    """Conservative current-user permission for a case preview, never model intent.

    Quotes/reports/hypotheticals cannot grant permission. Unrecognized phrasing
    remains a clarification rather than an inferred refund operation.
    """
    text = re.sub(r"[^\S\n]+", "", _QUOTED_TEXT.sub("", query.lower()))
    authorized = False
    reported_introduction = False
    example_introduction = False
    for clause, uninterrupted, scope in _refund_request_clauses(text):
        # A request-shaped continuation can still be part of a hypothetical example.
        example_introduction |= bool(_REQUEST_EXAMPLE.search(clause))
        if _REPORTED_REQUEST.search(clause) or _HISTORICAL_REQUEST.search(clause):
            reported_introduction = True
            continue
        if reported_introduction:
            if not _EXPLICIT_SELF_REQUEST.search(clause):
                continue
            reported_introduction = False
        explicit_precheck = uninterrupted and bool(_EXPLICIT_REFUND_PRECHECK.fullmatch(clause)
                                                   or _TARGET_FIRST_PRECHECK.fullmatch(clause)
                                                   or _DIRECT_REFUND_HANDLING.fullmatch(clause))
        action = explicit_precheck or any(term in clause for term in _REFUND_ACTIONS)
        personal = any(term in clause for term in _PERSONAL_REFERENCES)
        eligibility = personal and any(term in clause for term in (
            *_REFUND_ELIGIBILITY_QUESTIONS, "退款资格", "退款预检", "退款金额"))
        scoped_eligibility = (uninterrupted and not (example_introduction or _NON_CASE_QUALIFICATION.search(scope))
                              and _CASE_ELIGIBILITY.search(clause) and _CURRENT_CASE_REFERENCE.search(scope)
                              and (_CURRENT_CASE_REFERENCE.search(clause) or _CURRENT_CASE_LOOKUP.search(scope)))
        delay = bool(_CURRENT_DELAY.search(clause)) and "退款" in clause
        refund_declined = _NEGATIVE_REQUEST.search(_DECLINED_HUMAN_ACTION.sub("", clause))
        if "退款" in clause and refund_declined:
            authorized = False
            continue
        if not (action or eligibility or scoped_eligibility or delay):
            if _REQUEST_WITHDRAWAL.fullmatch(clause.removesuffix("预检")):
                authorized = False
            continue
        if refund_declined:
            authorized = False
            continue
        if explicit_precheck and example_introduction:
            continue
        if re.search(r"如果|假如|倘若|万一|要是|如何|怎么|什么意思|是什么|规则|政策|流程|例子|示例|转述", clause):
            continue
        authorized = True
    return authorized


_RECEIPT_READ_PREFIX = r"(?:现在|这次|请|麻烦|劳烦|帮我|替我|能帮我|我只想|我想|只|仅|先|再|就)*"
_RECEIPT_READ_FIELD = r"(?:回执(?:记录|内容)?|编号|状态)"
_RECEIPT_READ_COMMAND = re.compile(
    rf"{_RECEIPT_READ_PREFIX}(?:查(?:一下|询|下)?|看(?:看|一下)?|查看|核对|回显|复制|给我|告诉我|发我)"
    rf"(?:一下)?.*{_RECEIPT_READ_FIELD}(?:原样|一下|吧|吗|谢谢)?"
    rf"|{_RECEIPT_READ_PREFIX}(?:把|将).*{_RECEIPT_READ_FIELD}(?:原样)?(?:再|都|一起)?"
    r"(?:告诉我|给我|发我|回显|展示给我|复制给我)(?:一遍|吧|吗|谢谢|就好|就行|即可|就可以)?"
)


def is_original_refund_receipt_lookup(query: str) -> bool:
    """A narrow request for the saved receipt in this session, without a new case action."""
    text = re.sub(r"\s+", "", _QUOTED_TEXT.sub("", query))
    if ("回执" not in text or not re.search(r"退款|模拟申请", text)
            or not re.search(r"原(?:来|始|编号|退款|申请|回执)|刚(?:才)?提交|已提交|当时|提交时|回执(?:上|所载|里的)", text)
            or re.search(r"(?:现在|当前|最新)(?:的)?(?:退款)?(?:状态|进度)|到账|如何|怎么|政策|流程|样例|例子|举例"
                         r"|假设|如果|别人|他人|家人|朋友|其他(?:订单|会话)|另外|顺便|同时"
                         r"|(?:再|也|并)(?:请|帮我)?(?:查|查询|核对)(?:一下)?(?:订单|物流|工单)"
                         r"|(?:还要|也要|还想|也想|还需要)(?:投诉|转人工|退款|申请退款|建单|建工单)", text)):
        return False
    clauses = re.split(r"[，,。！？!?；;：:]+", text)
    direct = any(_RECEIPT_READ_COMMAND.fullmatch(clause)
                 and not re.search(r"是否|能否|可否|能不能|可不可以|用于|用来|跨订单|跨会话", clause)
                 for clause in clauses)
    return direct and not (user_requested_refund_check(query) or user_requested_human(query))


def followup_policy_scope(query: str) -> str | None:
    """识别几类需要明确结论的演示问法，实际操作和复合请求仍走常规规划。"""
    text = re.sub(r"\s+", "", _QUOTED_TEXT.sub("", query))
    if (not text or sum(text.count(mark) for mark in ("？", "?")) > 1
            or re.search(r"另外|顺便|除此之外|再帮我|同时帮我|还帮我|订单号|工单号|TK-|OD\d", text, re.I)
            or re.search(r"(?:物流|快递|包裹).{0,5}(?:到哪|在哪|到哪里)"
                         r"|(?:查|查下|查询|核实|核对|查看|看看)(?:一下)?(?:我的|当前|这笔|该)?(?:物流|快递|包裹)", text)
            or user_requested_refund_check(query) or user_requested_human(query)):
        return None

    if (re.search(r"(?:核实|查|确认)(?:一下)?(?:我这笔|我这|我的|这笔|当前|这)订单(?:的当前|的)?状态", text)
            and "待收货" in text and re.search(r"实付|已付", text)
            and re.search(r"物流.{0,6}(?:核验|校验)|(?:核验|校验)物流", text)
            and re.search(r"是否|足够|能否|可以|还要|还需要", text)):
        return "order_and_stall_rule"

    # A rule question may mention a hypothetical status or a customer's words.
    # An explicit lookup in the unquoted text always prevents this shortcut.
    if re.search(r"(?:查|查询|核实|核对|查看)(?:一下)?(?:我(?:这笔|的)?|当前|这笔|该)?(?:订单|物流|快递|工单)(?:号|状态|详情|信息|进度|轨迹)?", text):
        return None
    if re.search(r"我(?:这笔|的)订单|我(?:的)?(?:包裹|快递|物流|工单)", text):
        return None
    if re.search(r"(?:请|帮我|给我|麻烦|我要|我想要|我想|我要求)(?:你|帮我|马上|直接)?"
                 r"(?:投诉|(?:创建|新建|建|提交)(?:投诉|人工|售后)?工单)"
                 r"|帮我(?:申请)?退款|(?:我|请|帮我|给我)(?:确认|提交)(?:模拟)?退款(?:申请)?[。！!]*$", text):
        return None

    if (re.search(r"投诉(?:记录|工单|单)", query) and "退款" in text and "确认" in text
            and re.search(r"代表|代替|当作|算是|算不算|等于|视为|意味着", text)):
        return "complaint_confirmation"
    if (re.search(r"退款|预检|模拟申请", query)
            and re.search(r"聊天|对话(?:框|窗口|里|中)|消息(?:里|中)", text)
            and re.search(r"确认|同意|批准|提交", text)
            and re.search(r"同一(?:个|种)|一样|相同|等同|等于|代替|替代|取代|算(?:不算|是|作)|视为"
                          r"|(?:能|会|可|就|直接|自动).{0,6}(?:提交|生效|算确认)", text)):
        return "chat_confirmation"
    if ("预检" in text and re.search(r"合格|通过", text) and re.search(r"申请历史|已提交|写(?:进|入).{0,6}申请|(?:算|等于).{0,6}(?:提交|申请)", text)
            and re.search(r"没.{0,5}(?:决定|确认)|未(?:经|做出)?确认|没有确认|只.{0,3}预检|要不要确认|等于|算", text)):
        return "preview_and_submission"
    if (re.search(r"演示|假设|假想|如果|假如|例如|举例", text)
            and re.search(r"订单(?:状态)?(?:是|为|已)?(?:已交付|交付完成|已签收|已收货)", text)
            and not re.search(r"(?:没|未|不|否认|不确定).{0,4}(?:交付|签收|收货|送达)"
                              r"|(?:交付|签收|收货).{0,6}(?:或者|或许|或仍|或还|或可能|但可能)", text)
            and re.search(r"运输中断|物流停滞|轨迹.{0,3}(?:停滞|中断)", text)
            and "专项" in text and re.search(r"适用|套用|还能用|能否用|是否能用|能用吗|还能走", text)):
        return "delivered_example"
    if (re.search(r"运费", text) and re.search(r"质量问题|质量故障", text)
            and re.search(r"坐席.{0,5}确认|确认.{0,6}质量", text)
            and re.search(r"自动.{0,10}(?:退|打回|补偿|到账)|(?:退|补偿).{0,5}自动", text)):
        return "freight_compensation"
    if (re.search(r"普通(?:退换|换货|退货)", text) and re.search(r"质量(?:故障|问题)|质量异常", text)
            and re.search(r"窗口|期限|包装|配件", text)
            and re.search(r"路径|继续|如何处理|怎么处理|自动拒绝", text)):
        return "quality_vs_ordinary_returns"
    if not re.search(r"工单|坐席", text):
        return None
    if (re.search(r"已处理|结案|办结", text) and re.search(r"订单|物流|送达", text)
            and re.search(r"待收货|送达|同一个对象|同一状态", text)):
        return "ticket_order_state"
    if (re.search(r"已处理|完成|结束|结案", text) and re.search(r"跳过|直接设|直接改|直接变|直接标", text)
            and re.search(r"状态|还没人处理|待处理|新单", text)):
        return "ticket_transition"
    if re.search(r"处理中", text) and re.search(r"含义|意思|代表|开始处理|结案|队列", text):
        return "ticket_processing"
    if (re.search(r"(?:建议|推荐).{0,6}(?:坐席|人工)|模型建议", text)
            and re.search(r"自行.{0,4}(?:工单|建单)|自动.{0,6}(?:工单|建单)|(?:工单|建单).{0,3}吗", text)):
        return "ticket_authorization"
    return None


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
    policy_scope = followup_policy_scope(query)
    if policy_scope == "order_and_stall_rule":
        return BusinessRoutePlan(True, "not_checked", True, ("query_order",), ("current_order_fact",), False)
    if policy_scope:
        return BusinessRoutePlan(True, "not_checked", False, (), (), False)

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
