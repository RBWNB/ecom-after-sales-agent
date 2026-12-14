"""Last source admission before a node's answer is checkpointed or streamed."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.tools.business_routing import _QUOTED_TEXT, followup_policy_scope
from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceQuote, numbered_evidence_candidates

# Narrow deductions are reviewed against these exact source revisions. Editing a
# source changes its hash and returns the turn to the general evidence renderer.
_STALLED_POLICY = ("demo-policy-v0.2", "a0f4027c975b1aa147bae91e084c07185c6db543ff723384d8ebba557054f2a2")
_REFUND_STATUS_POLICY = ("demo-policy-v0.2", "2eb079044a84e45ff5a6058b5f41a692ad42b6b45d933114547a4859cbf76d8a")
_QUALITY_POLICY = ("demo-policy-v0.1", "d022d3344a274dc8b9122f6ca67de113abb7e59219cdd4db9a4a4caab2d02a41")
_RETURN_POLICY = ("demo-policy-v0.1", "f7e5cc4c18cf9561786c550388ce86b423ad414c4f17139fb1a0de2ba9a3f5a5")
_FREIGHT_POLICY = ("demo-policy-v0.1", "f79cb8b59f49b90adc5c2a272aab95acf126ffd0fd41f7116a1b0662cbf15cf8")
_TICKET_POLICY = ("demo-ticket-policy-v0.1", "877987770c627691595fc3df276537bf9c11152f957c90a5242c61dedf8645e1")
_WARRANTY_POLICY = ("demo-policy-v0.1", "689397dadaab8bed00ee14abcaf7eec0e316ff182d631c11cd40f8333bdd3aa9")
_STALLED_SCOPE = "物流停滞专项规则适用于待收货、实付金额大于零且物流状态为运输中断的订单"
_STALL_HOURS = 72
_TIME_RULE = f"从最后一次物流事件到业务核验时刻计算实际经过时间，满{_STALL_HOURS}小时后达到时间门槛"
_CONFIRMATION = "合格时展示实付全额的只读退款金额，由用户明确确认后提交模拟申请"
_QUALITY_MATERIAL = "请保留商品和包装，并在工单中说明问题现象"
_QUALITY_REVIEW = "坐席根据订单和问题材料人工核查"
_ORDINARY_RETURN_COMPLETENESS = "商品、配件和包装应保持完整"

# A recognized question scoped to one decision needs all of its reviewed facts.
# A same-topic fragment such as the new application's status cannot explain
# whether a complaint can substitute for a confirmation.
_FOLLOWUP_EVIDENCE = {
    "bank_reconciliation": (
        (_REFUND_STATUS_POLICY, "仅记录模拟退款申请，不发生真实资金转账", "模拟申请的资金边界"),
    ),
    "return_and_quality_records": (
        (_RETURN_POLICY, _ORDINARY_RETURN_COMPLETENESS, "普通退换的完整性要求"),
        (_QUALITY_POLICY, _QUALITY_MATERIAL, "质量问题现象和材料"),
        (_QUALITY_POLICY, _QUALITY_REVIEW, "质量问题核查人"),
    ),
    "warranty_consultation": (
        (_WARRANTY_POLICY, "签收后 30 个自然日内提交保修咨询工单", "保修咨询窗口"),
        (_WARRANTY_POLICY, "不代表实际商品质保承诺", "保修承诺边界"),
        (_QUALITY_POLICY, _QUALITY_REVIEW, "质量问题核查人"),
    ),
    "complaint_confirmation": (
        (_STALLED_POLICY, _CONFIRMATION, "投诉记录能否代替显式退款确认"),
    ),
    "chat_confirmation": (
        (_STALLED_POLICY, _CONFIRMATION, "聊天文字能否代替预检表单上的显式确认"),
    ),
    "preview_and_submission": (
        (_STALLED_POLICY, _CONFIRMATION, "预检草稿与显式退款确认的区别"),
        (_REFUND_STATUS_POLICY, "新建申请的状态为待处理", "提交后的模拟申请状态"),
    ),
    "delivered_example": (
        (_STALLED_POLICY, _STALLED_SCOPE, "物流停滞专项的适用条件"),
        (_STALLED_POLICY, "其他订单状态不适用本条专项规则", "已交付订单是否适用本条专项"),
    ),
    "freight_compensation": (
        (_FREIGHT_POLICY, "经坐席确认属于商品质量问题时，可在工单中申请运费补偿", "运费补偿的申请入口"),
        (_FREIGHT_POLICY, "客服 Agent 不应直接承诺已经退款或补偿，具体结果以坐席核查和业务系统记录为准",
         "运费补偿的核查与结果"),
    ),
    "quality_vs_ordinary_returns": (
        (_RETURN_POLICY, f"签收后 7 个自然日内，可以提交退货或换货申请；{_ORDINARY_RETURN_COMPLETENESS}",
         "普通退换的时限和材料"),
        (_RETURN_POLICY, "不要仅凭这条普通退换规则自动拒绝", "质量问题是否适用普通退换限制"),
        (_QUALITY_POLICY, _QUALITY_MATERIAL, "质量工单的材料"),
        (_QUALITY_POLICY, _QUALITY_REVIEW, "质量工单的坐席核查"),
    ),
    "ticket_transition": (
        (_TICKET_POLICY, "按待处理、处理中、已处理的顺序流转，不能跳过处理中", "演示工单的流转顺序"),
    ),
    "ticket_processing": (
        (_TICKET_POLICY, "待处理表示已记录、等待坐席受理；处理中表示坐席已开始处理；已处理表示本工单的处理流程已结束",
         "三个工单状态的含义"),
    ),
    "ticket_authorization": (
        (_TICKET_POLICY, "在当前对话明确提出投诉或要求建单，才可创建对应工单；助手建议转人工本身不构成用户授权",
         "建单授权与助手建议的区别"),
    ),
    "ticket_order_state": (
        (_TICKET_POLICY, "工单状态和订单、物流状态分别记录，工单已处理不能用来判断订单是否送达",
         "工单状态与订单状态的关系"),
    ),
    "order_and_stall_rule": (
        (_STALLED_POLICY, _STALLED_SCOPE, "物流停滞专项的订单与运输条件"),
        (_STALLED_POLICY, _TIME_RULE, "物流末次事件的 72 小时门槛"),
    ),
}
_FOLLOWUP_EVIDENCE["logistics_and_freight"] = _FOLLOWUP_EVIDENCE["freight_compensation"]
_REVIEWED_REVISIONS = {revision for requirements in _FOLLOWUP_EVIDENCE.values()
                       for revision, _, _ in requirements}
_BANK_GAP = "银行批次汇总和银行回单同步规则"
_FREIGHT_GAP = "本单是否已由坐席确认质量问题、运费补偿是否获批"
_WARRANTY_DAY = re.compile(r"签收后\s*第\s*([1-9]\d{0,3})\s*个?自然日")

_FOLLOWUP_CONCLUSIONS = {
    "complaint_confirmation": "投诉工单不能代替退款确认。退款预检合格后，仍需用户显式确认才能提交模拟申请。",
    "chat_confirmation": ("聊天文字不能代替表单确认。退款预检合格后，须由用户在有效预检表单上显式确认，才会提交模拟申请。"
                          "本轮只说明规则，未发起审批或写入个案记录。"),
    "preview_and_submission": "预检合格只产生退款草稿。用户显式确认后才能提交模拟申请，新建申请才会进入待处理状态。",
    "delivered_example": "本条专项不适用。示例订单已经交付，物流中断再久也不改变专项只适用于待收货订单的条件。",
    "freight_compensation": "运费不会自动退回。坐席确认质量问题后，可以在工单中申请运费补偿，具体金额和结果以坐席核查和业务记录为准。",
    "quality_vs_ordinary_returns": "普通退换要求签收后 7 个自然日内申请，商品、配件和包装完整。质量故障应进入工单，由坐席根据订单和材料人工核查，保留商品、包装并说明故障现象。不能仅按普通退换条件拒绝。",
    "ticket_transition": "工单只能按待处理 → 处理中 → 已处理流转，不能跳过处理中。",
    "ticket_processing": "处理中表示坐席已开始处理。待处理表示已记录并等待坐席受理，已处理表示该工单的处理流程已经结束。",
    "ticket_authorization": "建单需要用户在本轮明确提出投诉或要求建单。助手建议转人工本身不构成授权，因此示例不会创建工单。",
    "ticket_order_state": "可以。工单处理状态与订单、物流状态分别记录，工单已处理不能用来判断订单是否送达。",
}
_ORDER_AND_STALL_GAP = "当前订单的个案物流状态和实际经过时长"
_RULE_EXAMPLE = re.compile(r"演示(?:规则|政策|条件|规定)|政策(?:例子|示例)|假设|假如|假定|如果|例如|举(?:个)?例")
_REFUND_EXAMPLE = re.compile(rf"{_RULE_EXAMPLE.pattern}|演示退款规则|譬如|虚构订单")
_EXAMPLE_CLAUSE_END = r"(?=$|[，,。！？!?；;\n])"
_LATEST_EVENT = r"(?:最近一条|末次|最后一次)(?:物流事件|物流)"
_LATEST_EVENT_YESTERDAY = re.compile(
    rf"(?:^|[，,。；;])(?:但|可)?{_LATEST_EVENT}(?:在)?昨天(?:才)?(?:发生|更新){_EXAMPLE_CLAUSE_END}"
)
_LATEST_EVENT_HOURS = re.compile(
    rf"(?:^|[，,。；;]){_LATEST_EVENT}(?:距|到)(?:业务)?核验(?:时刻)?\s*(\d{{1,4}})\s*小时{_EXAMPLE_CLAUSE_END}"
)
_ZERO_PAID = re.compile(rf"实付(?:金额)?(?:是|为)?(?:零|0(?:\.00?)?)(?:元)?{_EXAMPLE_CLAUSE_END}")
_QUALIFIED_PREVIEW_EXAMPLE = re.compile(
    r"(?:^|[：:，,。]|有(?:一)?个)(?:已|已经|已明确)通过(?:了)?(?:模拟)?退款预检"
)
_PAID_AMOUNT = re.compile(
    rf"实付(?:金额)?(?:是|为)?\s*[¥￥]?\s*(\d{{1,10}}(?:\.\d{{1,2}})?)\s*元{_EXAMPLE_CLAUSE_END}"
)
_UNCERTAIN_PAID = re.compile(r"(?:并非|不是|没有|未|不确定|不清楚|可能|大约|约|估计)[^，,。！？!?]{0,6}实付")
_DRAFT_AMOUNT_QUESTION = re.compile(r"草稿金额[^。！？!?]{0,12}(?:展示|显示)(?:哪个|哪一个|什么|多少)")
_MIXED_REFUND_EXAMPLE = re.compile(r"我(?:这|的)|另(?:外|一笔)|顺便|同时|还想|退款到账|转账|运费|保修|赔偿")
_RECEIVED_EXAMPLE = re.compile(
    r"(?<!未)(?<!没)(?<!不)(?<!没有)(?<!不是)(?<!并非)"
    r"(?:(?:已经|已)(?:签收|收货|收到)|(?:收到商品|签收|收货|到货)(?:之后|后|时))"
)
_AMBIGUOUS_QUALITY_EXAMPLE = re.compile(
    r"(?:并非|不是|没有|尚未|不确定|不清楚|是否|可能|好像).{0,4}(?:签收|收货|收到|到货)"
    r"|(?:签收|收货|收到|到货).{0,6}(?:或|也可能).{0,6}(?:运输|未收|未签|没到)"
    r"|另外|同时|顺便|再问|还想|也想|保修|质保|运费|赔偿|补偿|到账|多久|几天|多少钱"
)
_TIME_QUESTION = re.compile(r"(?:时间|时长|停滞)门槛|时间条件|(?:达到|满足|超过).{0,4}门槛")
_ELAPSED = re.compile(
    r"(?:实际|已经|已|只|仅)(?:只|仅)?(?:经过了?|过去了?|过了)\s*"
    r"(?P<hours>\d{1,4}|[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二两三四五六七八九])"
    r"\s*(?:个)?(?P<hour_unit>小时)(?:\s*(?:又\s*)?(?P<minutes>\d{1,2})\s*分钟)?"
)
_UNCERTAIN_TIME = re.compile(
    r"约|左右|上下|差不多|至少|至多|不到|不足|或者|分钟|秒|半小时"
    r"|小时\s*(?:多|到|至|又|零|加|半|[-—~～]|\d+分)"
    r"|(?:没|未|不曾|并非|不是)(?:有|曾|实际|已经|已|只|仅|经过|过去|过|满|到){0,8}\s*(?:\d|[零一二两三四五六七八九十])"
    r"|(?:下单|付款|支付|发货|签收|收货)后|从.{0,4}(?:下单|付款|支付|发货|签收|收货)"
    r"|保修|质保|换货|运费|补偿|赔偿|到账|审核时限"
)
_RETURN_MATERIAL = re.compile(
    r"(?:缺少|缺了|少了|找不到|没找到|丢了|遗失了?)[^，,。！？!?；;]{0,8}(?P<object>配件|包装|商品)"
    r"|(?P<subject>配件|包装|商品)(?:已|已经|仍|还|也)?(?:缺失|不全|不齐|不完整|找不到|丢失|遗失)"
)
_RETURN_MATERIAL_AMBIGUITY = re.compile(
    r"不确定|不清楚|可能|也许|听说|据说|转述|引述|另外|顺便|再问"
    r"|(?:没有|并非|不是|未|不)(?:存在|发现|有)?(?:缺少|缺了|缺失|缺件|少了|找不到|遗失|丢失|丢了)"
    r"|(?:是否|有没有)(?:真的|确实)?(?:缺少|缺失|缺件|找不到|遗失|丢失)"
    r"|找回|补齐|(?:已(?:经)?|都)找到"
)


def followup_source_revisions(query: str) -> set[tuple[str, str]]:
    """返回已识别问法的权威来源版本，不提供候选或绕过发布复核。"""
    return {revision for revision, _, _ in _FOLLOWUP_EVIDENCE.get(followup_policy_scope(query), ())}


def has_current_ticket_receipt(state: dict[str, Any]) -> bool:
    """Admit only this turn's successful tool receipt, never a model claim or history.

    An unresolved write always takes precedence, even when another tool has a
    successful receipt. This predicate performs no business or provider call.
    """
    if state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN"):
        return False
    if any(operation.get("status") in ("IN_FLIGHT", "UNKNOWN")
           for operation in state.get("private_operations", {}).values()):
        return False
    messages = state.get("messages", [])
    start = next((index for index in range(len(messages) - 1, -1, -1)
                  if isinstance(messages[index], HumanMessage)), 0)
    results = {}
    for message in messages[start:]:
        if isinstance(message, ToolMessage) and message.name:
            try:
                result = json.loads(str(message.content))
            except (TypeError, ValueError):
                continue
            if isinstance(result, dict):
                results[message.name] = result
    if any(result.get("outcome_unknown") for result in results.values()):
        return False
    ticket = results.get("create_ticket", {})
    return (ticket.get("ok") is True and isinstance(ticket.get("ticket_id"), str)
            and bool(ticket["ticket_id"].strip()))


def _pure_policy_turn(state: dict[str, Any], business_summary: str) -> bool:
    """Limit quote-only publication to a round with no business work to preserve.

    A receipt or unresolved approval/write takes precedence over route flags.
    Historical receipts before the current user message do not make a new
    policy question into a business action.
    """
    if (not state.get("faq_query_required") or business_summary
            or state.get("business_check_required") or state.get("required_business_tools")
            or state.get("business_facts") or state.get("tool_call_queue")
            or state.get("pending_approval") or state.get("refund_draft")
            or state.get("approval_decision") or state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")):
        return False
    if any(operation.get("status") in ("IN_FLIGHT", "UNKNOWN")
           for operation in state.get("private_operations", {}).values()):
        return False
    messages = state.get("messages", [])
    start = next((index for index in range(len(messages) - 1, -1, -1)
                  if isinstance(messages[index], HumanMessage)), 0)
    return not any(isinstance(message, ToolMessage) for message in messages[start:])


def _policy_example(state: dict[str, Any], *, include_refund_examples: bool = False) -> str | None:
    if (not _pure_policy_turn(state, "")
            or state.get("pending_question") or state.get("user_requested_human")):
        return None
    question = next((message.content for message in reversed(state.get("messages", []))
                     if isinstance(message, HumanMessage)), None)
    if not isinstance(question, str) or question.count("？") + question.count("?") > 1:
        return None
    examples = _REFUND_EXAMPLE if include_refund_examples else _RULE_EXAMPLE
    if (not examples.search(question) or not (
            re.search(r"吗|么|是否|算不算|够不够|能否|可否|能不能", question)
            or include_refund_examples and _DRAFT_AMOUNT_QUESTION.search(question))):
        return None
    return question


def _application_scope(question: str, mixed: bool) -> str | None:
    """在当前轮已确定的读/政策路径内识别需要对照的规则，保留额外诉求。"""
    if re.search(r"另外|除此之外|顺便|还要查|同时查|另一个问题", question):
        return None
    if mixed:
        if (re.search(r"运费(?:补偿|报销)", question) and "质量" in question
                and re.search(r"物流|轨迹", question) and re.search(r"核对|核查|检查|能否|是否", question)
                and not re.search(r"退款|预检|保修|发票|抬头|税号", question)):
            return "logistics_and_freight"
        return None
    if (re.search(r"模拟退款", question) and re.search(r"银行", question)
            and re.search(r"回单|对账", question) and re.search(r"批次|汇总|同步", question)
            and not re.search(r"跨月|退货|资格|预检|保修|运费", question)):
        return "bank_reconciliation"
    if (re.search(r"普通退[换货]", question) and re.search(r"质量核查|质量问题", question)
            and re.search(r"材料|包装|配件", question) and re.search(r"记录|症状|现象", question)
            and not re.search(r"运费|保修|退款|期限|天数", question)):
        return "return_and_quality_records"
    if (len(_WARRANTY_DAY.findall(question)) == 1 and "咨询" in question
            and re.search(r"保修|维修|承诺", question) and re.search(r"故障|失败|失灵|异常", question)
            and re.search(r"预置(?:的)?(?:演示)?(?:商品|耳机)", question)
            and not re.search(r"非预置|未预置|不属于|未签收|没有签收|并非|不是|不确定|大约|可能|左右|至少|至多|或者|还是第|运费|退款", question)
            and len(re.findall(r"\d+\s*(?:个)?(?:自然)?[日天]", question)) == 1):
        return "warranty_consultation"
    return None


def _followup_state_scope(state: dict[str, Any]) -> str | None:
    question = next((message.content for message in reversed(state.get("messages", []))
                     if isinstance(message, HumanMessage)), None)
    scope = followup_policy_scope(question) if isinstance(question, str) else None
    if scope is None and isinstance(question, str) and state.get("faq_query_required"):
        scope = _application_scope(question, bool(state.get("business_check_required")))
        if scope and any((c.get("version"), c.get("content_hash")) not in _REVIEWED_REVISIONS
                         for c in state.get("faq_candidates", [])):
            return None
    if (scope is None or state.get("pending_question") or state.get("user_requested_human")
            or state.get("pending_approval") or state.get("refund_draft") or state.get("approval_decision")
            or state.get("tool_call_queue")
            or state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")
            or any(op.get("status") in ("IN_FLIGHT", "UNKNOWN")
                   for op in state.get("private_operations", {}).values())):
        return None
    if scope == "logistics_and_freight":
        return scope if (state.get("business_check_required") and
                         list(state.get("required_business_tools", ())) == ["query_order", "query_logistics"]) else None
    if scope == "order_and_stall_rule":
        return scope if (state.get("faq_query_required") and state.get("business_check_required")
                         and list(state.get("required_business_tools", ())) == ["query_order"]) else None
    return scope if _pure_policy_turn(state, "") else None


def followup_evidence(
    state: dict[str, Any], candidates: list[EvidenceCandidate],
) -> tuple[EvidenceDecision | None, bool]:
    """返回规则证据及所需政策原文是否齐全。"""
    scope = _followup_state_scope(state)
    if scope is None:
        return None, False
    # 新增或换版的来源可能已回答原先的缺口，交给通用核验器重新判断。
    if scope in ("bank_reconciliation", "return_and_quality_records", "warranty_consultation",
                 "logistics_and_freight") and any(
            (c.version, c.content_hash) not in _REVIEWED_REVISIONS for c in candidates):
        return None, False
    revisions = {}
    for candidate in candidates:
        if candidate.synthetic is True and candidate.content_version == 1 and candidate.index_fingerprint:
            revisions.setdefault((candidate.version, candidate.content_hash), []).append(candidate)

    evidence = []
    missing = []
    for revision, anchor, label in _FOLLOWUP_EVIDENCE[scope]:
        matched = next((EvidenceQuote(doc_id=source.doc_id, quote=passage["text"])
                        for source in revisions.get(revision, ())
                        for passage in numbered_evidence_candidates([source])[0]["passages"]
                        if anchor in passage["text"]), None)
        if matched is None:
            missing.append(label)
        elif matched not in evidence:
            evidence.append(matched)
    complete = not missing
    if scope == "bank_reconciliation":
        missing.append(_BANK_GAP)
    if scope == "logistics_and_freight":
        missing.append(_FREIGHT_GAP)
    if scope == "order_and_stall_rule":
        # 政策原文可以齐全，当前订单的个案物流仍未经核验。
        missing.append(_ORDER_AND_STALL_GAP)
    return EvidenceDecision(status=("partial" if missing else "supported") if evidence else "unsupported",
                            evidence=evidence, unsupported_aspects=missing), complete


def followup_policy_response(state: dict[str, Any], citations: list[dict[str, Any]], status: str) -> str | None:
    """渲染已知规则问答，混合问题仅使用当前 Java 查询得到的订单状态。"""
    scope = _followup_state_scope(state)
    if scope is None:
        return None
    if status == "unsupported":
        labels = state.get("unsupported_aspects") or []
        if labels:
            return f"【演示政策】现有来源不足以核验：{'、'.join(labels)}。"
        return None
    def cited(revision: tuple[str, str], anchor: str) -> bool:
        return any((item.get("version"), item.get("content_hash")) == revision
                   and item.get("synthetic") is True and item.get("content_version") == 1
                   and item.get("index_fingerprint") and anchor in str(item.get("quote", ""))
                   for item in citations)

    if (scope == "preview_and_submission" and status == "partial" and cited(_STALLED_POLICY, _CONFIRMATION)):
        return "预检合格只产生退款草稿。用户显式确认后才能提交模拟申请。"
    if not all(cited(revision, anchor) for revision, anchor, _ in _FOLLOWUP_EVIDENCE[scope]):
        return None
    if scope == "bank_reconciliation" and status == "partial" and _BANK_GAP in state.get("unsupported_aspects", []):
        return "系统只记录模拟申请，不发生真实资金转账。现行来源未规定按银行批次汇总或同步电子回单。"
    if scope == "return_and_quality_records" and status == "supported":
        return ("普通退换需核对商品、配件和包装的完整性；疑似质量问题还须保留商品和包装、记录实际症状，"
                "由坐席结合订单和问题材料核查。完整性记录不能替代症状记录。")
    if scope == "warranty_consultation" and status == "supported":
        question = next(m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage))
        day = int(_WARRANTY_DAY.search(question).group(1))
        window = ("在 30 个自然日窗口内，可以提交保修咨询工单" if day <= 30
                  else "已超出此条款的 30 个自然日咨询窗口，其他处理途径须另行核实")
        return (f"按题设，签收后第 {day} 个自然日{window}。疑似故障由坐席结合订单和问题材料核查，"
                "不能承诺最终保修或维修结果。")
    if scope == "logistics_and_freight" and status == "partial":
        facts = state.get("business_facts", {})
        if (state.get("business_check_status") == "completed" and state.get("order_id")
                and all(facts.get(tool, {}).get("ok") is True and facts[tool].get("order_id") == state["order_id"]
                        for tool in ("query_order", "query_logistics")) and facts["query_logistics"].get("status")):
            return (f"本轮 Java 物流状态为{facts['query_logistics']['status']}。物流轨迹不能证明坐席已确认质量问题。"
                    "经坐席确认质量问题后才可在工单中申请寄回运费补偿，是否获批须核查业务记录。")
        return None
    if scope != "order_and_stall_rule":
        return _FOLLOWUP_CONCLUSIONS.get(scope) if status == "supported" else None
    order = state.get("business_facts", {}).get("query_order") or {}
    if (status == "partial" and state.get("business_check_status") == "completed"
            and order.get("ok") is True and order.get("order_id") == state.get("order_id") and order.get("status")):
        return (f"本轮 Java 核验结果：订单状态为{order['status']}。仅有待收货和实付金额大于零还不够，"
                "仍需核验物流状态为运输中断，且从最后一次物流事件到业务核验时已满 72 小时。"
                "本轮尚未核验物流，不能据此判断这笔订单的退款资格。")
    return None


def _quality_scope_example(question: str) -> bool:
    return bool(_RECEIVED_EXAMPLE.search(question)
                and not _AMBIGUOUS_QUALITY_EXAMPLE.search(question)
                and re.search(r"质量|故障|破损|损坏|坏了", question)
                and re.search(r"(?:物流|快递).{0,5}(?:停滞|中断|停运|不更新)", question)
                and re.search(r"(?:套用|适用|同一套|同样|一样|照搬)[^。！？!?]{0,35}(?:吗|么)[？?。]?\s*$", question))


def complete_quality_scope_evidence(
    state: dict[str, Any], candidates: list[EvidenceCandidate], decision: EvidenceDecision,
) -> EvidenceDecision:
    """补齐单一政策对照所需的原文。只用本轮已入选且版本匹配的来源。"""
    question = _policy_example(state)
    if decision.status != "supported" or question is None or not _quality_scope_example(question):
        return decision
    revisions = {(item.version, item.content_hash): item for item in candidates
                 if item.synthetic is True and item.content_version == 1 and item.index_fingerprint}
    stalled, quality = revisions.get(_STALLED_POLICY), revisions.get(_QUALITY_POLICY)
    if stalled is None:
        return decision
    scope = next((item for item in decision.evidence
                  if item.doc_id == stalled.doc_id and _STALLED_SCOPE in item.quote), None)
    if scope is None:
        return decision
    if quality is not None and quality.index_fingerprint == stalled.index_fingerprint:
        if all(any(item.doc_id == quality.doc_id and anchor in item.quote for item in decision.evidence)
               for anchor in (_QUALITY_MATERIAL, _QUALITY_REVIEW)):
            return decision
        passages = numbered_evidence_candidates([quality])[0]["passages"]
        quotes = [next((item["text"] for item in passages if anchor in item["text"]), None)
                  for anchor in (_QUALITY_MATERIAL, _QUALITY_REVIEW)]
        if all(quotes):
            quality_quotes = [EvidenceQuote(doc_id=quality.doc_id, quote=quote) for quote in dict.fromkeys(quotes)]
            return EvidenceDecision(status="supported", evidence=[scope, *quality_quotes])
    return EvidenceDecision(status="partial", evidence=[scope], unsupported_aspects=["签收后质量问题的材料和核查流程"])


def _ordinary_return_material_example(question: str, quotes: list[str]) -> str | None:
    """Apply the completeness condition to stated missing items, without deciding a return."""
    if not any(_ORDINARY_RETURN_COMPLETENESS in quote for quote in quotes):
        return None
    text = _QUOTED_TEXT.sub("", question)
    if (not re.search(r"普通(?:退换|退货|换货)", text)
            or not re.search(r"符合|满足|适用|条件|能不能|可不可以|能否|可否", text)
            or _RETURN_MATERIAL_AMBIGUITY.search(text)):
        return None
    missing = _RETURN_MATERIAL.search(text)
    if missing is None:
        return None
    material = missing.group("object") or missing.group("subject")
    if re.search(rf"(?<!其余)(?<!其他){material}(?:都|均|仍|还)?(?:齐全|完整)", text):
        return None
    return (f"按题述，{material}缺失或不完整。即使仍在申请期限内，也不满足普通退换要求的完整性条件。"
            "具体处理结果需要核查。")


def _refund_policy_example(question: str, quotes: list[str]) -> str | None:
    """Apply the admitted policy to explicit hypothetical facts, with no case inference."""
    text = re.sub(r"\s+", "", _QUOTED_TEXT.sub("", question))
    if not _REFUND_EXAMPLE.search(text) or _MIXED_REFUND_EXAMPLE.search(text):
        return None
    if _DRAFT_AMOUNT_QUESTION.search(text) and any(_CONFIRMATION in quote for quote in quotes):
        amounts = _PAID_AMOUNT.findall(text)
        if (_QUALIFIED_PREVIEW_EXAMPLE.search(text) and not _UNCERTAIN_PAID.search(text)
                and text.count("实付") == len(amounts) == 1
                and (amount := Decimal(amounts[0])) > 0):
            return f"按题设，合格的退款草稿金额应展示 ¥{amount:.2f}，即实际支付的全额。"
    if not any(_TIME_RULE in quote for quote in quotes):
        return None
    if (_TIME_QUESTION.search(text) and len(_LATEST_EVENT_YESTERDAY.findall(text)) == 1
            and len(re.findall(_LATEST_EVENT, text)) == 1):
        return (f"按题设，最近一次物流事件在昨天发生，距核验未满 {_STALL_HOURS} 小时。"
                "时间从最后一次物流事件起算，包裹发出的时间不能用于判断是否达到门槛。")
    durations = _LATEST_EVENT_HOURS.findall(text)
    if (len(durations) == 1 and len(re.findall(_LATEST_EVENT, text)) == 1
            and not _UNCERTAIN_PAID.search(text) and text.count("实付") == 1 and _ZERO_PAID.search(text)
            and re.search(r"(?:时间|时长|门槛)[^。！？!?]{0,12}(?:符合|适用|满足|合格)", text)
            and any(_STALLED_SCOPE in quote for quote in quotes)):
        hours = int(durations[0])
        comparison = "已满" if hours >= _STALL_HOURS else "未满"
        return (f"按题设，末次物流事件到核验的 {hours} 小时{comparison} {_STALL_HOURS} 小时，"
                "但实付为零，不符合专项要求的实付金额大于零条件。")
    return None


def deterministic_policy_conclusion(
    state: dict[str, Any], citations: list[dict[str, Any]], status: str,
) -> str | None:
    """Derive a read-only conclusion from a known policy excerpt and explicit example."""
    question = _policy_example(state, include_refund_examples=True)
    if status != "supported" or question is None:
        return None
    excerpts: dict[tuple[str, str], list[str]] = {}
    for item in citations:
        version, digest, quote = item.get("version"), item.get("content_hash"), item.get("quote")
        if (isinstance(version, str) and isinstance(digest, str) and isinstance(quote, str)
                and item.get("synthetic") is True and item.get("content_version") == 1 and item.get("index_fingerprint")):
            excerpts.setdefault((version, digest), []).append(quote)

    stalled = excerpts.get(_STALLED_POLICY, [])
    refund_conclusion = _refund_policy_example(question, stalled)
    if refund_conclusion:
        return refund_conclusion
    if not _RULE_EXAMPLE.search(question):
        return None
    quality = excerpts.get(_QUALITY_POLICY, [])
    material_conclusion = _ordinary_return_material_example(question, excerpts.get(_RETURN_POLICY, []))
    if material_conclusion:
        return material_conclusion
    if _quality_scope_example(question):
        if (any(_STALLED_SCOPE in quote for quote in stalled)
                and all(any(anchor in quote for quote in quality) for anchor in (_QUALITY_MATERIAL, _QUALITY_REVIEW))):
            return (
                "不能直接套用。物流停滞专项适用于待收货、实付金额大于零且物流状态为运输中断的订单。"
                "签收后的质量问题可保留商品和包装，在工单中说明问题现象，由坐席根据订单和材料人工核查。"
            )
        return None

    if not _TIME_QUESTION.search(question) or not any(_TIME_RULE in quote for quote in stalled):
        return None
    durations = list(_ELAPSED.finditer(question))
    if len(durations) != 1:
        return None
    duration = durations[0]
    minutes_text = duration.group("minutes")
    minutes = int(minutes_text) if minutes_text else 0
    # Keep the hour expression and surrounding words for ambiguity checks. Only
    # the exact optional minute component belongs to the recognized duration.
    if minutes >= 60 or _UNCERTAIN_TIME.search(question[:duration.end("hour_unit")] + question[duration.end():]):
        return None
    token = duration.group("hours")
    if token.isdecimal():
        hours = int(token)
    else:
        digits = {char: value for value, char in enumerate("零一二三四五六七八九")}
        digits["两"] = 2
        tens, sep, units = token.partition("十")
        hours = 10 * digits.get(tens, 1) + digits.get(units, 0) if sep else digits[tens]
    elapsed = f"{hours} 小时" + (f" {minutes} 分钟" if minutes_text else "")
    if hours * 60 + minutes < _STALL_HOURS * 60:
        return f"按示例给出的实际时长，{elapsed}未满 {_STALL_HOURS} 小时，尚未达到物流停滞专项的时间门槛。"
    return f"按示例给出的实际时长，{elapsed}已满 {_STALL_HOURS} 小时，达到物流停滞专项的时间门槛。"


_REFUND_ADDRESS_CHANGE = re.compile(
    r"(?:改动|更改|修改|改了|变更|变化|调整|更换|换了|更新)[^。！？!?，,]{0,6}地址"
    r"|地址[^。！？!?，,]{0,6}(?:改动|更改|修改|改了|变更|变化|调整|更换|换了|更新)"
)
_REFUND_RECHECK_ANCHORS = ("Java 在确认时复验退款资格及草稿金额", "规则版本或金额变化时，用户须重新预检并确认")
_ATTACHMENT_REQUEST = re.compile(r"附件|(?:上传|附上|提供)[^。！？!?]{0,8}(?:文件|视频|音频|照片|图片|截图|凭证)")
_ATTACHMENT_GAPS = (
    ("附件文件格式", re.compile(r"格式|扩展名|后缀|文件类型")),
    ("单个附件大小上限", re.compile(r"大小|容量|体积|多大|(?:单个|每个|单份).{0,5}上限")),
    ("附件保存期限", re.compile(
        r"(?:保存|保留|留存|存储)[^。！？!?]{0,5}(?:期|时间|多久|多长|几)"
        r"|(?:多久|多长时间)[^。！？!?]{0,5}(?:删除|清理|保存|保留|过期)"
    )),
)
_TICKET_NOTIFICATION_AUTOMATION = re.compile(
    r"(?:自动|主动)[^，,。！？!?；;\n]{0,16}(?:通知|提醒|短信|站内信|邮件|推送|告知)"
    r"|(?:通知|提醒|短信|站内信|邮件)[^，,。！？!?；;\n]{0,8}(?:自动|主动)(?:发|推送|送达)"
)
_POLICY_QUESTION = re.compile(r"是否|会不会|有没有|会否|能否|能不能|[吗？?]")
_RETURN_SHIPMENT = re.compile(r"回寄|寄回|退回件|退货件|退货包裹|寄退货|寄退件")
_PICKUP_BOOKING = re.compile(r"预约|约(?:时间|时段|快递|上门|晚上|晚间|夜间)")
_EVENING_PICKUP = re.compile(
    r"(?:晚间|晚上|夜间)[^，,。！？!?；;\n]{0,12}上门(?:收|取)(?:件|货)"
    r"|上门(?:收|取)(?:件|货)[^，,。！？!?；;\n]{0,12}(?:晚间|晚上|夜间)"
)
_LOGISTICS_READS = frozenset(("query_order", "query_logistics"))


_UNVERIFIED_ELIGIBILITY = re.compile(
    r"refund_preview|(?:本单|当前订单|这(?:笔|个)订单|该订单|本订单)(?:已(?:经)?|确实)?"
    r"(?:具备|达到|满足|符合)(?:本次|专项|模拟)?退款(?:的)?(?:预检条件|资格|条件)"
)


def _read_only_eligibility_claim(state: dict[str, Any], content: str) -> bool:
    """成功查单、查物流只能证明返回的事实，不能据此发布个案预检结论。"""
    reads = set(state.get("required_business_tools", ()))
    return bool(state.get("business_check_status") == "completed" and reads and reads <= _LOGISTICS_READS
                and not state.get("pending_approval") and not state.get("refund_draft")
                and not state.get("approval_decision") and not state.get("tool_call_queue")
                and state.get("task_status") not in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")
                and not any(op.get("status") in ("IN_FLIGHT", "UNKNOWN")
                            for op in state.get("private_operations", {}).values())
                and _UNVERIFIED_ELIGIBILITY.search(content))


def _current_gap_question(state: dict[str, Any], business_summary: str = "", *, include_logistics: bool = False) -> str:
    if state.get("pending_question") or state.get("user_requested_human"):
        return ""
    if not _pure_policy_turn(state, business_summary):
        # A completed order/parcel lookup can inform the separate factual part
        # of the answer. It cannot establish any return pickup policy.
        if (not include_logistics or not business_summary or state.get("business_check_status") != "completed"
                or set(state.get("required_business_tools", ())) != _LOGISTICS_READS
                or state.get("pending_approval") or state.get("refund_draft") or state.get("approval_decision")
                or state.get("tool_call_queue") or state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")
                or any(op.get("status") in ("IN_FLIGHT", "UNKNOWN")
                       for op in state.get("private_operations", {}).values())):
            return ""
        facts = state.get("business_facts", {})
        if set(facts) != _LOGISTICS_READS or not all(result.get("ok") is True for result in facts.values()):
            return ""
    question = next((message.content for message in reversed(state.get("messages", []))
                     if isinstance(message, HumanMessage)), "")
    return question if isinstance(question, str) else ""


def mark_refund_address_gap(
    state: dict[str, Any], candidates: list[EvidenceCandidate], decision: EvidenceDecision,
) -> EvidenceDecision:
    """保留确认规则的原文，标明已知退款规则没有覆盖地址变化。"""
    question = _current_gap_question(state)
    if (decision.status != "supported" or not decision.evidence or "退款" not in question
            or not re.search(r"预检|确认|申请|草稿", question) or not _REFUND_ADDRESS_CHANGE.search(question)):
        return decision
    approved = {source.doc_id: source.text for source in candidates
                if (source.version, source.content_hash) == _REFUND_STATUS_POLICY and source.synthetic is True
                and source.content_version == 1 and source.index_fingerprint}
    if (not all(item.doc_id in approved and item.quote in approved[item.doc_id] for item in decision.evidence)
            or not any(anchor in item.quote for item in decision.evidence for anchor in _REFUND_RECHECK_ANCHORS)):
        return decision
    return decision.model_copy(update={"status": "partial",
        "unsupported_aspects": ["收件地址变更是否需要重新预检及如何影响现有退款预检"]})


def _quoted_policy_answer(
    citations: list[dict[str, Any]], state: dict[str, Any], status: str, conclusion: str | None = None,
) -> str:
    """Render admitted source data without endorsing the model's extra prose."""
    content = "【演示政策】" + (f"{conclusion}\n" if conclusion else "") + "依据本轮已核验来源：\n" + "\n".join(
        f"《{item['title']}》：“{item['quote']}”" for item in citations)
    if status == "partial" and state.get("unsupported_aspects"):
        content += "\n来源未覆盖：" + "、".join(state["unsupported_aspects"]) + "。"
    return content


def _policy_unavailable(status: str, state: dict[str, Any], business_summary: str = "") -> str:
    if status != "unsupported":
        return "当前FAQ来源检索或证据核验未能完成，不能确认相关政策细节。"
    question = _current_gap_question(state, business_summary)
    attachment_gaps = ([label for label, pattern in _ATTACHMENT_GAPS if pattern.search(question)]
                       if _ATTACHMENT_REQUEST.search(question) else [])
    gaps = attachment_gaps.copy()
    unquoted = _QUOTED_TEXT.sub("", question)
    if "工单" in unquoted and any(
        _TICKET_NOTIFICATION_AUTOMATION.search(clause) and _POLICY_QUESTION.search(clause)
        for clause in re.split(r"[。！!；;\n]+", unquoted)
    ):
        gaps.append("工单处理通知是否会自动发送")
    pickup_question = _QUOTED_TEXT.sub("", _current_gap_question(state, business_summary, include_logistics=True))
    if any(all(pattern.search(clause) for pattern in (_RETURN_SHIPMENT, _PICKUP_BOOKING, _EVENING_PICKUP, _POLICY_QUESTION))
           for clause in re.split(r"(?<=[。！？!?；;\n])", pickup_question)):
        gaps.append("寄回退货件时是否可预约晚间上门收件")
    if not gaps:
        return "现有演示政策没有提供足以回答该问题的直接依据。"
    lines = [f"本轮已核验的演示资料未说明{label}。" for label in gaps]
    if attachment_gaps:
        lines.append("可另查平台的附件规则，或向支持人员核实。")
    return "\n".join(lines)


def pure_policy_answer(state: dict[str, Any], citations: list[dict[str, Any]], status: str) -> str | None:
    """生成只含本轮证据的答复，公开前仍由 Java 复核来源。"""
    if state.get("pending_question") or state.get("user_requested_human") or not _pure_policy_turn(state, ""):
        return None
    if citations and status in ("supported", "partial"):
        return _quoted_policy_answer(citations, state, status)
    if not citations and status in ("unsupported", "verification_error"):
        return _policy_unavailable(status, state)
    return None


async def guard_policy_answer(
    state: dict[str, Any],
    delta: dict[str, Any],
    revalidate: Callable[[list[dict[str, Any]]], Awaitable[bool]] | None,
    business_summary: str = "",
) -> dict[str, Any]:
    """Keep the public answer and next-turn memory within admitted policy evidence.

    Already published search/evidence events remain historical observations. A
    successful final check admits an immutable snapshot; deletion after that
    point does not recall the answer. Pure policy answers quote that snapshot
    instead of publishing model-added actions. This gate performs no business
    action. A successful current-turn ticket publishes the code-built business
    summary instead of model-added entry points or future-action promises.
    """
    events = delta.get("events", [])
    answers = [event for event in events if event.get("type") == "assistant_message"]
    if not answers:
        return delta
    replacements: dict[str, tuple[str, bool]] = {}
    ticket_summary = business_summary if has_current_ticket_receipt(state) else ""
    revoked = False
    updated_events = []
    for event in events:
        if event.get("type") != "assistant_message":
            updated_events.append(event)
            continue
        status = event.get("faq_status", "not_checked")
        citations = event.get("citations") or []
        old_content = str(event.get("content", ""))
        content, snapshot = ticket_summary or old_content, False
        unverified_eligibility = business_summary and _read_only_eligibility_claim(state, old_content)
        if unverified_eligibility:
            content = business_summary + "。本轮仅查询业务事实，尚未执行退款预检。"
        if citations or status in ("supported", "partial"):
            # Legacy citations are readable history, never current evidence.
            complete = bool(citations) and all(
                item.get("synthetic") is True and item.get("content_hash")
                and item.get("content_version") and item.get("index_fingerprint")
                for item in citations
            )
            try:
                valid = bool(complete and revalidate and await asyncio.wait_for(revalidate(citations), 5))
            except Exception:
                valid = False
            if valid:
                snapshot = True
                followup = followup_policy_response(state, citations, status)
                if followup:
                    content = _quoted_policy_answer(citations, state, status, followup)
                elif _followup_state_scope(state) in ("order_and_stall_rule", "logistics_and_freight"):
                    content = _quoted_policy_answer(citations, state, status)
                    if business_summary:
                        content += "\n" + business_summary
                elif status in ("supported", "partial") and (
                        ticket_summary or _pure_policy_turn(state, business_summary)):
                    conclusion = None if business_summary else deterministic_policy_conclusion(state, citations, status)
                    content = _quoted_policy_answer(citations, state, status, conclusion)
                    if ticket_summary:
                        content += "\n" + ticket_summary
                else:
                    content = (_quoted_policy_answer(citations, state, status) + "\n" + content
                               if unverified_eligibility else "【演示政策】" + old_content)
            else:
                content = "本轮演示政策来源已失效、发生变化或暂不可核验，不能继续作为当前政策依据。"
                status, citations, revoked = "verification_error", [], True
                if business_summary:
                    content += "\n" + business_summary
        elif state.get("faq_query_required") and status in ("unsupported", "verification_error"):
            # Do not let earlier assistant text reintroduce a deleted policy
            # when this turn has no valid evidence, even if a model repeats it.
            content = followup_policy_response(state, citations, status) or _policy_unavailable(status, state, business_summary)
            if business_summary:
                content += "\n" + business_summary
        replacements[old_content] = (content, snapshot)
        updated_events.append({**event, "content": content, "faq_status": status, "citations": citations})
    messages = []
    for message in delta.get("messages", []):
        if isinstance(message, AIMessage) and str(message.content) in replacements:
            content, snapshot = replacements[str(message.content)]
            message = message.model_copy(update={"content": content,
                "additional_kwargs": {**message.additional_kwargs, "faq_snapshot": snapshot}})
        messages.append(message)
    result = {**delta, "events": updated_events}
    if "messages" in delta:
        result["messages"] = messages
    if str(delta.get("final_answer", "")) in replacements:
        result["final_answer"] = replacements[str(delta["final_answer"])][0]
    if revoked:
        result.update(faq_support_status="verification_error", faq_evidence=[], faq_candidates=[],
                      unsupported_aspects=[])
    return result
