"""Last source admission before a node's answer is checkpointed or streamed."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.business_routing import followup_policy_scope
from after_sales_agent.evidence import EvidenceCandidate, EvidenceDecision, EvidenceQuote, numbered_evidence_candidates

# Narrow deductions are reviewed against these exact source revisions. Editing a
# source changes its hash and returns the turn to the general evidence renderer.
_STALLED_POLICY = ("demo-policy-v0.2", "a0f4027c975b1aa147bae91e084c07185c6db543ff723384d8ebba557054f2a2")
_REFUND_STATUS_POLICY = ("demo-policy-v0.2", "2eb079044a84e45ff5a6058b5f41a692ad42b6b45d933114547a4859cbf76d8a")
_QUALITY_POLICY = ("demo-policy-v0.1", "d022d3344a274dc8b9122f6ca67de113abb7e59219cdd4db9a4a4caab2d02a41")
_RETURN_POLICY = ("demo-policy-v0.1", "f7e5cc4c18cf9561786c550388ce86b423ad414c4f17139fb1a0de2ba9a3f5a5")
_FREIGHT_POLICY = ("demo-policy-v0.1", "f79cb8b59f49b90adc5c2a272aab95acf126ffd0fd41f7116a1b0662cbf15cf8")
_TICKET_POLICY = ("demo-ticket-policy-v0.1", "877987770c627691595fc3df276537bf9c11152f957c90a5242c61dedf8645e1")
_STALLED_SCOPE = "物流停滞专项规则适用于待收货、实付金额大于零且物流状态为运输中断的订单"
_STALL_HOURS = 72
_TIME_RULE = f"从最后一次物流事件到业务核验时刻计算实际经过时间，满{_STALL_HOURS}小时后达到时间门槛"
_CONFIRMATION = "合格时展示实付全额的只读退款金额，由用户明确确认后提交模拟申请"
_QUALITY_MATERIAL = "请保留商品和包装，并在工单中说明问题现象"
_QUALITY_REVIEW = "坐席根据订单和问题材料人工核查"

# A recognized question scoped to one decision needs all of its reviewed facts.
# A same-topic fragment such as the new application's status cannot explain
# whether a complaint can substitute for a confirmation.
_FOLLOWUP_EVIDENCE = {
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
        (_RETURN_POLICY, "签收后 7 个自然日内，可以提交退货或换货申请；商品、配件和包装应保持完整",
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
_RULE_EXAMPLE = re.compile(r"演示(?:规则|政策)|政策(?:例子|示例)|假设|假如|假定|如果|例如|举(?:个)?例")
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


def _policy_example(state: dict[str, Any]) -> str | None:
    if (not _pure_policy_turn(state, "")
            or state.get("pending_question") or state.get("user_requested_human")):
        return None
    question = next((message.content for message in reversed(state.get("messages", []))
                     if isinstance(message, HumanMessage)), None)
    if (not isinstance(question, str) or question.count("？") + question.count("?") > 1
            or not _RULE_EXAMPLE.search(question)
            or not re.search(r"吗|么|是否|算不算|够不够", question)):
        return None
    return question


def _followup_state_scope(state: dict[str, Any]) -> str | None:
    question = next((message.content for message in reversed(state.get("messages", []))
                     if isinstance(message, HumanMessage)), None)
    scope = followup_policy_scope(question) if isinstance(question, str) else None
    if (scope is None or state.get("pending_question") or state.get("user_requested_human")
            or state.get("pending_approval") or state.get("refund_draft") or state.get("approval_decision")
            or state.get("tool_call_queue")
            or state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")
            or any(op.get("status") in ("IN_FLIGHT", "UNKNOWN")
                   for op in state.get("private_operations", {}).values())):
        return None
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
    if scope != "order_and_stall_rule":
        return _FOLLOWUP_CONCLUSIONS[scope] if status == "supported" else None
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


def deterministic_policy_conclusion(
    state: dict[str, Any], citations: list[dict[str, Any]], status: str,
) -> str | None:
    """Derive a read-only conclusion from a known policy excerpt and explicit example."""
    question = _policy_example(state)
    if status != "supported" or question is None:
        return None
    excerpts: dict[tuple[str, str], list[str]] = {}
    for item in citations:
        version, digest, quote = item.get("version"), item.get("content_hash"), item.get("quote")
        if (isinstance(version, str) and isinstance(digest, str) and isinstance(quote, str)
                and item.get("synthetic") is True and item.get("content_version") == 1 and item.get("index_fingerprint")):
            excerpts.setdefault((version, digest), []).append(quote)

    stalled = excerpts.get(_STALLED_POLICY, [])
    quality = excerpts.get(_QUALITY_POLICY, [])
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


def _quoted_policy_answer(
    citations: list[dict[str, Any]], state: dict[str, Any], status: str, conclusion: str | None = None,
) -> str:
    """Render admitted source data without endorsing the model's extra prose."""
    content = "【演示政策】" + (f"{conclusion}\n" if conclusion else "") + "依据本轮已核验来源：\n" + "\n".join(
        f"《{item['title']}》：“{item['quote']}”" for item in citations)
    if status == "partial" and state.get("unsupported_aspects"):
        content += "\n来源未覆盖：" + "、".join(state["unsupported_aspects"]) + "。"
    return content


def _policy_unavailable(status: str) -> str:
    return ("现有演示政策没有提供足以回答该问题的直接依据。" if status == "unsupported"
            else "当前FAQ来源检索或证据核验未能完成，不能确认相关政策细节。")


def pure_policy_answer(state: dict[str, Any], citations: list[dict[str, Any]], status: str) -> str | None:
    """生成只含本轮证据的答复，公开前仍由 Java 复核来源。"""
    if state.get("pending_question") or state.get("user_requested_human") or not _pure_policy_turn(state, ""):
        return None
    if citations and status in ("supported", "partial"):
        return _quoted_policy_answer(citations, state, status)
    if not citations and status in ("unsupported", "verification_error"):
        return _policy_unavailable(status)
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
                elif _followup_state_scope(state) == "order_and_stall_rule":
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
                    content = "【演示政策】" + old_content
            else:
                content = "本轮演示政策来源已失效、发生变化或暂不可核验，不能继续作为当前政策依据。"
                status, citations, revoked = "verification_error", [], True
                if business_summary:
                    content += "\n" + business_summary
        elif state.get("faq_query_required") and status in ("unsupported", "verification_error"):
            # Do not let earlier assistant text reintroduce a deleted policy
            # when this turn has no valid evidence, even if a model repeats it.
            content = followup_policy_response(state, citations, status) or _policy_unavailable(status)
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
