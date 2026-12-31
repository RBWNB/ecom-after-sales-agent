"""Bounded execution with a durable record before every outbound side effect."""
from __future__ import annotations
from after_sales_agent.tools.protocols import GRANT_VERSIONS, SUPPORTED

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import time
from typing import Any, Awaitable, Callable

import httpx
from pydantic import ValidationError

from after_sales_agent.tools.tool_registry import Effect, ToolSpec
from after_sales_agent.tools.business_routing import user_requested_human, user_requested_refund_check
from langchain_core.messages import HumanMessage

# 临时预览只进入当前 SSE，最终核验答复单独写入公开历史。
reply_preview = ContextVar("reply_preview", default=None)
model_progress = ContextVar("model_progress", default=None)
order_lookup_only = ContextVar("order_lookup_only", default=False)
storefront_resume = ContextVar("storefront_resume", default=False)
storefront_chat = ContextVar("storefront_chat", default=False)
_deadline: ContextVar[float | None] = ContextVar("execution_deadline", default=None)

_PREVIEW_REJECTIONS = {
    "EXPIRED": "退款预检已过期，请重新预检。",
    "CANCELLED": "退款预检已取消。",
    "CONSUMED": "该预检已用于提交申请。",
    "INVALIDATED": "退款预检已失效，请重新预检并确认。",
    "AMOUNT_CHANGED": "实付金额已变化，请重新预检并确认。",
    "RULE_VERSION_CHANGED": "退款规则已变化，请重新预检并确认。",
    "ORDER_STATUS": "当前订单状态不适用该模拟退款规则。",
    "UNPAID": "当前实付金额不符合预检条件。",
    "LOGISTICS_STATUS": "物流状态已变化，请重新核验。",
    "STALLED_TOO_SHORT": "物流尚未停滞满72小时。",
    "FACTS_UNAVAILABLE": "暂未取得完整业务事实，无法核验。",
}


class ExecutionLimit(Exception):
    pass


@contextmanager
def execution_window(seconds: float = 90):
    token = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining_seconds() -> float:
    deadline = _deadline.get()
    return 90.0 if deadline is None else max(0.0, deadline - time.monotonic())


async def bounded(awaitable: Awaitable[Any]):
    remaining = remaining_seconds()
    if remaining <= 0:
        if hasattr(awaitable, "close"):
            awaitable.close()
        raise ExecutionLimit("execution_deadline")
    try:
        return await asyncio.wait_for(awaitable, timeout=remaining)
    except TimeoutError as error:
        raise ExecutionLimit("execution_deadline") from error


def failure(code: str, *, unknown=False) -> dict[str, Any]:
    messages = {"business_rejected": "业务系统拒绝了该操作，请按实际业务条件处理。",
                "service_unavailable": "业务查询暂不可用，尚未取得完整事实。",
                "invalid_response": "业务服务返回格式异常，无法确认结果。",
                "execution_budget": "本次处理已达到执行上限。",
                "write_outcome_unknown": "该操作结果尚未确认，需要核查；不会自动重复提交。",
                "operation_blocked": "本会话仍有结果未确认的同类操作，请先核查。"}
    return {"ok": False, "error": code, "message": messages.get(code, "当前操作无法完成。"),
            "outcome_unknown": unknown}


def _validate_result(spec: ToolSpec, result: Any):
    if not isinstance(result, dict):
        raise ValueError("invalid_response")
    try:
        spec.output_model.model_validate(result)
    except ValidationError:
        # Pydantic errors include input values, which may contain private data.
        raise ValueError("invalid_response") from None


def operation_id_for(state: dict[str, Any], tool: str) -> str:
    """Derive the same private operation identity for dispatch and history repair."""
    task_id = state.get("task_id") or state.get("turn_id") or state["thread_id"]
    step_id = f"{task_id}:{state.get('turn_id', '')}:{tool}"
    return hashlib.sha256(step_id.encode()).hexdigest()[:40]


def legacy_complaint_resume(state, payload):
    """兼容旧店铺审批。只允许原轮已授权且完成退款决定的同单投诉。"""
    from after_sales_agent.graph.turn import _current_turn_tool_results
    from .business_routing import requested_ticket_kind

    required = state.get("required_business_tools", ())
    if not {"query_order", "refund_preview", "create_ticket"}.issubset(required):
        return False
    for key, field in (("user_id", "user_id"), ("agent_thread_id", "thread_id"),
                       ("turn_id", "turn_id"), ("order_id", "order_id")):
        if not state.get(field) or payload.get(key) != state[field]:
            return False
    messages = state.get("messages", [])
    raw = next((str(m.content) for m in reversed(messages) if isinstance(m, HumanMessage)), "")
    if (not raw or (state.get("planning_query") or raw) != raw or payload.get("issue_type") != "投诉"
            or requested_ticket_kind(raw) != "投诉" or not user_requested_refund_check(raw)):
        return False
    results = _current_turn_tool_results(messages)
    order = results.get("query_order", {})
    if order.get("ok") is not True or order.get("order_id") != state["order_id"]:
        return False
    action = (state.get("approval_decision") or {}).get("action")
    if action == "cancel":
        receipt = results.get("cancel_refund", {})
        return receipt.get("ok") is True and receipt.get("cancelled") is True
    receipt = results.get("submit_refund", {})
    return (action == "confirm" and receipt.get("ok") is True and bool(receipt.get("refund_id"))
            and receipt.get("order_id") == state["order_id"])


async def execute(spec: ToolSpec, payload: dict[str, Any], *, state: dict[str, Any],
                  call: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
                  store: Any = None) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    if order_lookup_only.get() and spec.name not in {"query_order", "query_logistics"}:
        return failure("operation_blocked"), {}, []
    ticket_allowed = False
    if state.get("semantic_version", 2) not in SUPPORTED:
        return failure("operation_blocked"), {}, []
    semantic = state.get("semantic_version") in GRANT_VERSIONS
    if semantic and spec.name in ("create_ticket", "ticket_context", "refund_preview"):
        from .grants import permits
        if not permits(state, spec.name, payload):
            return failure("operation_blocked"), {}, []
        ticket_allowed = spec.name != "refund_preview"
    elif state.get("intent_version") == 2 and spec.name in ("create_ticket", "ticket_context"):
        from .intent import ticket_permission
        flags = state.get("intent_flags", {})
        raw = next((str(m.content) for m in reversed(state.get("messages", [])) if isinstance(m, HumanMessage)), "")
        kind, reception = ticket_permission(raw, state.get("prior_question"))
        ticket_allowed = (bool(kind and reception) and flags.get("ticket_kind") == kind
                          and flags.get("reception") == reception and "create_ticket" in state.get("required_business_tools", [])
                          and (spec.name == "ticket_context" or (payload.get("issue_type") == kind
                               and payload.get("reception") == reception and payload.get("order_id") == state.get("order_id"))))
        if not ticket_allowed:
            return failure("human_request_not_authorized"), {}, []
        if flags.get("depends_on"):
            from after_sales_agent.graph.turn import _current_turn_tool_results
            result = _current_turn_tool_results(state.get("messages", [])).get(flags["depends_on"], {})
            if result.get("ok") is not False or result.get("outcome_unknown"):
                return failure("human_condition_not_met"), {}, []
    elif storefront_resume.get() and spec.name == "create_ticket" and state.get("intent_version", 1) == 1:
        ticket_allowed = legacy_complaint_resume(state, payload)
    if storefront_resume.get() and not ticket_allowed and spec.name not in {"submit_refund", "cancel_refund", "query_order", "query_logistics"}:
        return failure("operation_blocked"), {}, []
    domain_read = spec.authorization == "domain_read"
    if domain_read and not (state.get("graph_version") == 2 and state.get("intent_version") == 2
                            and spec.name in state.get("required_business_tools", [])
                            and state.get("intent_flags", {}).get("domain_read")):
        return failure("operation_blocked"), {}, []
    if storefront_chat.get() and not domain_read and not ticket_allowed and spec.name not in {"query_order", "query_logistics", "refund_preview"}:
        return failure("operation_blocked"), {}, []
    if not semantic and spec.authorization in ("refund_intent", "explicit_human_request"):
        # Re-evaluate the user text at dispatch, including old checkpoints.
        query = state.get("planning_query") or next((str(m.content) for m in reversed(
            state.get("messages", [])) if isinstance(m, HumanMessage)), "")
        if spec.authorization == "refund_intent":
            if state.get("intent_version") == 2:
                from .intent import refund_permission
                raw = next((str(m.content) for m in reversed(state.get("messages", [])) if isinstance(m, HumanMessage)), "")
                permitted = raw == query and refund_permission(raw, state.get("intent_flags", {}).get("refund_detail"))
            else:
                permitted = user_requested_refund_check(query)
            if not permitted:
                return failure("refund_request_not_authorized"), {}, []
        if spec.authorization == "explicit_human_request" and not ticket_allowed and not user_requested_human(query):
            return failure("human_request_not_authorized"), {}, []
    if spec.authorization == "hitl_cancel" and state.get("approval_decision", {}).get("action") != "cancel":
        return failure("cancel_not_authorized"), {}, []
    budget = dict(state.get("execution_budget") or {})
    attempts = dict(budget.get("attempts") or {})
    events: list[dict[str, Any]] = []
    task_id = state.get("task_id") or state.get("turn_id") or state["thread_id"]
    step_id = f"{task_id}:{state.get('turn_id', '')}:{spec.name}"
    max_attempts = 2 if spec.effect == Effect.READ else 1
    operation_id = operation_id_for(state, spec.name)
    side_effect = spec.effect != Effect.READ
    group = "refund" if spec.name in ("refund_preview", "submit_refund", "cancel_refund") else "ticket"
    if spec.name == "refund_preview":
        payload = {**payload, "operation_id": operation_id}
    private_operations = dict(state.get("private_operations") or {})
    if side_effect and any(item.get("group") == group and item.get("status") in ("IN_FLIGHT", "UNKNOWN")
                           for item in private_operations.values()):
        return failure("operation_blocked", unknown=True), {"execution_budget": budget}, events
    if side_effect and store:
        unresolved = await store.get_unresolved(state["thread_id"], group=group)
        if unresolved:
            return failure("operation_blocked", unknown=True), {"execution_budget": budget}, events
    if side_effect and operation_id in private_operations:
        previous = private_operations[operation_id]
        return previous.get("result") or failure("write_outcome_unknown", unknown=True), {}, events

    def updates():
        budget["attempts"] = attempts
        return {"execution_budget": budget, "private_operations": private_operations}

    while attempts.get(step_id, 0) < max_attempts:
        reserve_submit = spec.effect == Effect.PREVIEW or (state.get("pending_approval") and spec.effect != Effect.CONFIRMATION)
        cap = 7 if reserve_submit else 8
        if budget.get("tool_calls", 0) >= cap or remaining_seconds() <= 0:
            return failure("execution_budget"), updates(), events
        if side_effect and store:
            try:
                receipt = await store.begin_operation(state["thread_id"], operation_id=operation_id,
                    task_id=task_id, tool=spec.name, group=group, payload=payload,
                    idempotency_key=payload.get("idempotency_key"))
                if not receipt.get("created", True):
                    return receipt.get("result") or failure("write_outcome_unknown", unknown=True), updates(), events
            except Exception as error:
                if getattr(error, "code", None):
                    return failure("operation_blocked", unknown=True), updates(), events
                raise
        attempts[step_id] = attempts.get(step_id, 0) + 1
        budget["tool_calls"] = budget.get("tool_calls", 0) + 1
        if side_effect:
            private_operations[operation_id] = {"group": group, "tool": spec.name,
                "status": "IN_FLIGHT", "payload": payload, "operation_id": operation_id}
        unknown = False
        transient = False
        dispatched = False

        async def dispatch():
            nonlocal dispatched
            dispatched = True
            return await call(spec.path, payload)

        try:
            result = await bounded(dispatch())
            _validate_result(spec, result)
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            # Only explicit client rejection is a definite refusal of a write.
            definite_rejection = False
            rejection = {}
            if status in (400, 403, 404, 409, 422):
                try:
                    rejection = error.response.json()
                    definite_rejection = isinstance(rejection, dict) and rejection.get("ok") is False
                except ValueError:
                    pass
            unknown = side_effect and not definite_rejection
            transient = status in (408, 429) or status >= 500
            result = failure("write_outcome_unknown" if unknown else
                             "service_unavailable" if transient else "business_rejected", unknown=unknown)
            if definite_rejection and group == "refund":
                code = rejection.get("decision_code")
                if isinstance(code, str) and code in _PREVIEW_REJECTIONS:
                    result.update(decision_code=code, message=_PREVIEW_REJECTIONS[code])
                    preview_status = rejection.get("preview_status")
                    if preview_status in ("EXPIRED", "CANCELLED", "CONSUMED", "INVALIDATED", "ELIGIBLE"):
                        result["preview_status"] = preview_status
        except ExecutionLimit:
            # The deadline can expire while the intent is being committed.
            # An operation that never entered dispatch has no unknown outcome.
            unknown = side_effect and dispatched
            transient = dispatched
            result = failure("write_outcome_unknown" if unknown else
                             "service_unavailable" if dispatched else "execution_budget", unknown=unknown)
        except (httpx.HTTPError, TimeoutError):
            unknown = side_effect
            transient = True
            result = failure("write_outcome_unknown" if unknown else "service_unavailable", unknown=unknown)
        except (ValueError, TypeError):
            unknown = side_effect
            result = failure("write_outcome_unknown" if unknown else "invalid_response", unknown=unknown)
        except asyncio.CancelledError:
            if side_effect and store:
                await asyncio.shield(store.mark_unknown(state["thread_id"], operation_id))
            raise
        if side_effect:
            status = "UNKNOWN" if unknown else "SUCCEEDED" if result.get("ok", True) else "REJECTED"
            private_operations[operation_id].update(status=status, result=result)
            if store:
                if unknown:
                    await store.mark_unknown(state["thread_id"], operation_id)
                else:
                    await store.finish_operation(state["thread_id"], operation_id, status=status, result=result)
        if spec.effect == Effect.READ and transient and attempts[step_id] < max_attempts and remaining_seconds() > 0:
            events.append({"type": "tool_retry", "tool": spec.name, "attempt": attempts[step_id] + 1,
                           "summary": "只读查询暂时失败，按预算重试一次"})
            continue
        return result, updates(), events
    return failure("execution_budget"), updates(), events
