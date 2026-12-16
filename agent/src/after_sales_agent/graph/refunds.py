"""显式审批、退款提交与取消。"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import interrupt

from after_sales_agent.memory import (
    safe_value,
)
from after_sales_agent.tools.execution import (
    operation_id_for,
)
from after_sales_agent.tools.tool_registry import REGISTRY

from .events import _event, traced_execute
from .state import AgentState
from .turn import (
    _operation_key,
    _public_result,
    _result_summary,
    approval_has_pending_complaint,
)


def build_refunds_nodes(call_java, session_store):
    async def approval_node(state: AgentState) -> dict[str, Any]:
        draft = state.get("refund_draft", {})
        user_draft = {key: value for key, value in draft.items() if key != "preview_token"}
        approval_id = state.get("approval_id") or "approval-" + _operation_key(state, "refund")
        if session_store:
            session = await session_store.get_session(state["thread_id"])
            existing = session.get("pending_approval")
            if existing and state.get("schema_version", 1) < 2:
                approval_id = existing["approval_id"]
            else:
                bound = await session_store.bind_approval(state["thread_id"],
                    binding_key=_operation_key(state, "refund"), draft=draft)
                approval_id = bound["approval_id"]
        decision = interrupt(
            {
                "approval_id": approval_id,
                "kind": "refund_confirmation",
                "title": "请确认退款申请",
                "refund_draft": user_draft,
                "complaint_pending": approval_has_pending_complaint(state),
                "editable_fields": ["reason", "notes"],
                "read_only_fields": ["amount"],
            }
        )
        return {
            "approval_decision": decision,
            "pending_approval": False,
            "events": [
                _event(
                    "approval_decision",
                    action=decision.get("action", "cancel"),
                    summary="用户已确认退款申请" if decision.get("action") == "confirm" else "用户请求取消本次退款预检",
                )
            ],
        }

    async def submit_refund_node(state: AgentState) -> dict[str, Any]:
        decision = state.get("approval_decision", {})
        draft = state.get("refund_draft", {})
        payload = {
            "user_id": state["user_id"],
            "order_id": state["order_id"],
            "agent_thread_id": state["thread_id"],
            "reason": str(decision.get("reason", draft.get("reason", "物流长时间未更新")))[:60],
            "notes": str(decision.get("notes", draft.get("notes", "")))[:200],
            "preview_token": draft.get("preview_token", ""),
            "idempotency_key": _operation_key(state, "refund"),
        }
        result, execution_updates, timing = await traced_execute(
            REGISTRY.get("submit_refund"), payload, state=state, call=call_java, store=session_store)
        call_id = f"approval-{state['thread_id']}"
        messages = [
            AIMessage(
                content="",
                tool_calls=[{"name": "submit_refund", "args": safe_value(payload), "id": call_id, "type": "tool_call"}],
            ),
            ToolMessage(
                content=json.dumps(_public_result(result), ensure_ascii=False),
                tool_call_id=call_id,
                name="submit_refund",
            ),
        ]
        return {
            **execution_updates,
            "messages": messages,
            "events": [
                _event(
                    "tool_result",
                    tool="submit_refund",
                    ok=result.get("ok", False),
                    **timing, summary=_result_summary("submit_refund", result),
                    result=_public_result(result),
                    **({"event_id": f"operation:{operation_id_for(state, 'submit_refund')}:confirmed"}
                       if result.get("ok") else {}),
                )
            ],
        }

    async def cancel_refund_node(state: AgentState) -> dict[str, Any]:
        payload = {"user_id": state["user_id"], "order_id": state["order_id"], "agent_thread_id": state["thread_id"],
                   "preview_token": state.get("refund_draft", {}).get("preview_token", ""),
                   "idempotency_key": _operation_key(state, "cancel-refund")}
        result, updates, timing = await traced_execute(REGISTRY.get("cancel_refund"), payload,
                                             state=state, call=call_java, store=session_store)
        call_id = f"cancel-{state['thread_id']}"
        public = _public_result(result)
        events = [_event("tool_result", tool="cancel_refund", ok=result.get("ok", False),
                         **timing, summary=_result_summary("cancel_refund", result), result=public,
                         **({"event_id": f"operation:{operation_id_for(state, 'cancel_refund')}:confirmed"}
                            if result.get("ok") else {}))]
        if result.get("ok") and result.get("cancelled"):
            events.append(_event("refund_cancelled", summary="已取消本次退款预检，未写入退款申请"))
        return {**updates,
                "messages": [AIMessage(content="", tool_calls=[{"name": "cancel_refund", "args": {},
                                                               "id": call_id, "type": "tool_call"}]),
                             ToolMessage(content=json.dumps(public, ensure_ascii=False),
                                         tool_call_id=call_id, name="cancel_refund")], "events": events}

    return approval_node, submit_refund_node, cancel_refund_node
