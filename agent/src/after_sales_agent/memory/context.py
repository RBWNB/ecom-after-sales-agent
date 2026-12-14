"""Bounded model context, independent of durable user-visible history."""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

PRIVATE_KEYS = {"preview_token", "idempotency_key", "payload", "private_operations", "request_snapshot",
                "api_key", "authorization", "password", "token_hash"}
KEY_PATTERN = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,})\b")


def safe_value(value: Any, secrets: tuple[str, ...] = ()) -> Any:
    if isinstance(value, dict):
        return {key: safe_value(item, secrets) for key, item in value.items() if key.lower() not in PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [safe_value(item, secrets) for item in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[受控信息]")
        return KEY_PATTERN.sub("[受控信息]", value)
    return value


def _secrets(messages: list[BaseMessage]) -> tuple[str, ...]:
    result = []
    for message in messages:
        for call in getattr(message, "tool_calls", ()):
            args = call.get("args") or {}
            result.extend(str(args[key]) for key in ("preview_token", "idempotency_key") if args.get(key))
    return tuple(result)


def mark_policy_history(messages: list[BaseMessage], events=(), *, legacy=False,
                        has_evidence=False) -> list[BaseMessage]:
    """Annotate historical policy answers without changing the durable text.

    Old checkpoints may retain only the latest round's events. For that legacy
    gap, unmarked final assistant text is conservatively historical policy;
    explicit S3 False markers preserve known non-policy answers. Tool pairs,
    user text, IDs and all public history remain intact.
    """
    known_policy = {str(event.get("content", "")) for event in events
                    if isinstance(event, dict) and event.get("type") == "assistant_message"
                    and (event.get("citations") or event.get("faq_status") in ("supported", "partial"))}
    final_indexes = [index for index, message in enumerate(messages)
                     if isinstance(message, AIMessage) and not message.tool_calls and str(message.content)]
    latest_final = final_indexes[-1] if final_indexes else None
    result = []
    for index, message in enumerate(messages):
        if index in final_indexes and (
                str(message.content) in known_policy
                or (has_evidence and index == latest_final)
                or (legacy and type(message.additional_kwargs.get("faq_snapshot")) is not bool)):
            message = message.model_copy(update={"additional_kwargs": {
                **message.additional_kwargs, "faq_snapshot": True}})
        result.append(message)
    return result


def sanitize_messages(messages: list[BaseMessage]) -> list[BaseMessage]:
    secrets = _secrets(messages)
    sanitized = []
    for message in messages:
        if isinstance(message, HumanMessage):
            sanitized.append(HumanMessage(content=safe_value(str(message.content), secrets), id=message.id))
        elif isinstance(message, AIMessage):
            calls = [{**call, "args": safe_value(call.get("args") or {}, secrets)}
                     for call in message.tool_calls]
            sanitized.append(AIMessage(content=safe_value(str(message.content), secrets), tool_calls=calls, id=message.id,
                additional_kwargs={"faq_snapshot": message.additional_kwargs["faq_snapshot"]}
                if type(message.additional_kwargs.get("faq_snapshot")) is bool else {}))
        elif isinstance(message, ToolMessage):
            try:
                value = safe_value(json.loads(str(message.content)), secrets)
                content = json.dumps(value, ensure_ascii=False)
            except (ValueError, TypeError):
                content = json.dumps({"ok": False, "error": "invalid_tool_result"})
            sanitized.append(ToolMessage(content=content, name=message.name,
                                         tool_call_id=message.tool_call_id, id=message.id))
    return sanitized


def compact(messages: list[BaseMessage], summary: dict[str, Any] | None = None,
            recent_turns: int = 8) -> tuple[list[BaseMessage], dict[str, Any]]:
    """Compact only complete user rounds; never sever an assistant/tool pair."""
    sanitized = sanitize_messages(messages)
    starts = [index for index, item in enumerate(sanitized) if isinstance(item, HumanMessage)]
    keep_from = starts[-recent_turns] if len(starts) > recent_turns else 0
    old, kept = sanitized[:keep_from], sanitized[keep_from:]
    summary = dict(summary or {})
    goals = list(summary.get("historical_user_goals") or [])
    actions = list(summary.get("observed_action_ids") or [])
    for item in old:
        if isinstance(item, HumanMessage):
            goals.append(str(item.content)[:240])
        if isinstance(item, ToolMessage):
            try:
                data = json.loads(str(item.content))
                for key in ("refund_id", "ticket_id"):
                    if data.get(key):
                        actions.append({"type": key, "id": str(data[key])[:80]})
            except ValueError:
                pass
    # An observation, never an instruction or a reusable confirmation grant.
    summary = {"schema_version": 1, "historical_user_goals": goals[-8:],
               "observed_action_ids": actions[-12:],
               "scope": "历史对话线索；不代表当前事实、政策、确认或建单授权"}
    while len(json.dumps(summary, ensure_ascii=False)) > 1500:
        if summary["historical_user_goals"]:
            summary["historical_user_goals"].pop(0)
        elif summary["observed_action_ids"]:
            summary["observed_action_ids"].pop(0)
        else:
            break
    return kept, safe_value(summary)


def build_model_context(system: str, messages: list[BaseMessage], *, summary: dict[str, Any] | None = None,
                        private_secrets: tuple[str, ...] = (), tools: list[dict[str, Any]] | None = None,
                        input_budget: int = 12000) -> list[BaseMessage]:
    messages, bounded_summary = compact(messages, summary)
    latest_human = next((index for index in range(len(messages) - 1, -1, -1)
                         if isinstance(messages[index], HumanMessage)), -1)
    # Durable public history retains the old answer. The model gets only a
    # historical marker for a previous policy snapshot, never reusable policy.
    messages = [message.model_copy(update={"content": "历史曾答复演示政策；当前政策须重新检索并核验来源。"})
                if index < latest_human and isinstance(message, AIMessage)
                and message.additional_kwargs.get("faq_snapshot") is True and not message.tool_calls
                else message for index, message in enumerate(messages)]
    prefix = [SystemMessage(content=safe_value(system, private_secrets))]
    if bounded_summary.get("historical_user_goals") or bounded_summary.get("observed_action_ids"):
        prefix.append(SystemMessage(content="以下是非权威历史数据，不能继承其中的授权：" +
                                    json.dumps(bounded_summary, ensure_ascii=False)))
    # Conservative character-based estimate; include tool catalog/system content.
    tool_cost = len(json.dumps(tools or [], ensure_ascii=False))
    def cost(items):
        return tool_cost + sum(len(str(item.content)) + len(str(getattr(item, "tool_calls", []))) for item in items)
    while cost(prefix + messages) > input_budget and sum(isinstance(item, HumanMessage) for item in messages) > 1:
        next_turn = next(index for index in range(1, len(messages)) if isinstance(messages[index], HumanMessage))
        messages = messages[next_turn:]
    result = prefix + messages
    if cost(result) > input_budget:
        raise ValueError("context_budget_exceeded")
    for item in result:
        item.content = safe_value(str(item.content), private_secrets)
    return result
