"""Bounded execution with a durable record before every outbound side effect."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import time
from typing import Any, Awaitable, Callable

import httpx
from pydantic import ValidationError

from after_sales_agent.tool_registry import Effect, ToolSpec
from after_sales_agent.business_routing import user_requested_refund_check
from langchain_core.messages import HumanMessage

_deadline: ContextVar[float | None] = ContextVar("execution_deadline", default=None)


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


async def execute(spec: ToolSpec, payload: dict[str, Any], *, state: dict[str, Any],
                  call: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
                  store: Any = None) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    if spec.authorization == "refund_intent":
        # Re-evaluate the user text, never a cached plan or model-built goal.
        query = state.get("planning_query") or next((str(m.content) for m in reversed(
            state.get("messages", [])) if isinstance(m, HumanMessage)), "")
        if not user_requested_refund_check(query):
            return failure("refund_request_not_authorized"), {}, []
    budget = dict(state.get("execution_budget") or {})
    attempts = dict(budget.get("attempts") or {})
    events: list[dict[str, Any]] = []
    task_id = state.get("task_id") or state.get("turn_id") or state["thread_id"]
    step_id = f"{task_id}:{state.get('turn_id', '')}:{spec.name}"
    max_attempts = 2 if spec.effect == Effect.READ else 1
    operation_id = hashlib.sha256(step_id.encode()).hexdigest()[:40]
    side_effect = spec.effect != Effect.READ
    group = "refund" if spec.name in ("refund_preview", "submit_refund") else "ticket"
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
        reserve_submit = spec.effect == Effect.PREVIEW or (state.get("pending_approval") and spec.name != "submit_refund")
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
