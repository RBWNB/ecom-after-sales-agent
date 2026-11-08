"""Last source admission before a node's answer is checkpointed or streamed."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.evidence import EvidenceCandidate, EvidenceDecision, EvidenceQuote, numbered_evidence_candidates

# Narrow deductions are reviewed against these exact source revisions. Editing a
# source changes its hash and returns the turn to the general evidence renderer.
_STALLED_POLICY = ("demo-policy-v0.2", "a0f4027c975b1aa147bae91e084c07185c6db543ff723384d8ebba557054f2a2")
_QUALITY_POLICY = ("demo-policy-v0.1", "d022d3344a274dc8b9122f6ca67de113abb7e59219cdd4db9a4a4caab2d02a41")
_STALLED_SCOPE = "物流停滞专项规则适用于待收货、实付金额大于零且物流状态为运输中断的订单"
_STALL_HOURS = 72
_TIME_RULE = f"从最后一次物流事件到业务核验时刻计算实际经过时间，满{_STALL_HOURS}小时后达到时间门槛"
_QUALITY_MATERIAL = "请保留商品和包装，并在工单中说明问题现象"
_QUALITY_REVIEW = "坐席根据订单和问题材料人工核查"
_RULE_EXAMPLE = re.compile(r"演示(?:规则|政策)|政策(?:例子|示例)|假设|假如|如果|举(?:个)?例")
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
    r"(\d{1,4}|[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二两三四五六七八九])\s*(?:个)?小时"
)
_UNCERTAIN_TIME = re.compile(
    r"约|左右|上下|差不多|至少|至多|不到|不足|或者|分钟|秒|半小时"
    r"|小时\s*(?:多|到|至|又|零|加|半|[-—~～]|\d+分)"
    r"|(?:没|未|不曾|并非|不是)(?:有|曾|实际|已经|已|只|仅|经过|过去|过|满|到){0,8}\s*(?:\d|[零一二两三四五六七八九十])"
    r"|(?:下单|付款|支付|发货|签收|收货)后|从.{0,4}(?:下单|付款|支付|发货|签收|收货)"
    r"|保修|质保|换货|运费|补偿|赔偿|到账|审核时限"
)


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

    if (not _TIME_QUESTION.search(question) or _UNCERTAIN_TIME.search(question)
            or not any(_TIME_RULE in quote for quote in stalled)):
        return None
    durations = _ELAPSED.findall(question)
    if len(durations) != 1:
        return None
    token = durations[0]
    if token.isdecimal():
        hours = int(token)
    else:
        digits = {char: value for value, char in enumerate("零一二三四五六七八九")}
        digits["两"] = 2
        tens, sep, units = token.partition("十")
        hours = 10 * digits.get(tens, 1) + digits.get(units, 0) if sep else digits[tens]
    if hours < _STALL_HOURS:
        return f"按示例给出的实际时长，{hours} 小时未满 {_STALL_HOURS} 小时，尚未达到物流停滞专项的时间门槛。"
    return f"按示例给出的实际时长，{hours} 小时已满 {_STALL_HOURS} 小时，达到物流停滞专项的时间门槛。"


def _quoted_policy_answer(
    citations: list[dict[str, Any]], state: dict[str, Any], status: str, conclusion: str | None = None,
) -> str:
    """Render admitted source data without endorsing the model's extra prose."""
    content = "【演示政策】" + (f"{conclusion}\n" if conclusion else "") + "依据本轮已核验来源：\n" + "\n".join(
        f"《{item['title']}》：“{item['quote']}”" for item in citations)
    if status == "partial" and state.get("unsupported_aspects"):
        content += "\n来源未覆盖：" + "、".join(state["unsupported_aspects"]) + "。"
    return content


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
                conclusion = (None if business_summary else deterministic_policy_conclusion(state, citations, status))
                content = (_quoted_policy_answer(citations, state, status, conclusion)
                    + ("\n" + ticket_summary if ticket_summary else "")
                    if status in ("supported", "partial")
                    and (ticket_summary or _pure_policy_turn(state, business_summary))
                    else "【演示政策】" + old_content)
            else:
                content = "本轮演示政策来源已失效、发生变化或暂不可核验，不能继续作为当前政策依据。"
                status, citations, revoked = "verification_error", [], True
                if business_summary:
                    content += "\n" + business_summary
        elif state.get("faq_query_required") and status in ("unsupported", "verification_error"):
            # Do not let earlier assistant text reintroduce a deleted policy
            # when this turn has no valid evidence, even if a model repeats it.
            content = ("现有演示政策没有提供足以回答该问题的直接依据。" if status == "unsupported"
                       else "当前FAQ来源检索或证据核验未能完成，不能确认相关政策细节。")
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
