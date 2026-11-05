"""Last source admission before a node's answer is checkpointed or streamed."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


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
            or state.get("approval_decision") or state.get("task_status") == "UNKNOWN"):
        return False
    if any(operation.get("status") in ("IN_FLIGHT", "UNKNOWN")
           for operation in state.get("private_operations", {}).values()):
        return False
    messages = state.get("messages", [])
    start = next((index for index in range(len(messages) - 1, -1, -1)
                  if isinstance(messages[index], HumanMessage)), 0)
    return not any(isinstance(message, ToolMessage) for message in messages[start:])


def _quoted_policy_answer(citations: list[dict[str, Any]], state: dict[str, Any], status: str) -> str:
    """Render admitted source data without endorsing the model's extra prose."""
    content = "【演示政策】依据本轮已核验来源：\n" + "\n".join(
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
                content = (_quoted_policy_answer(citations, state, status)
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
