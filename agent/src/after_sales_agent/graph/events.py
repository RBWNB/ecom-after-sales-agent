"""把节点更新、审批中断与结束状态投影为公开流事件。"""
from __future__ import annotations

from datetime import datetime, timezone
from time import monotonic_ns
from typing import Any
from uuid import uuid4

from langgraph.config import get_stream_writer

from after_sales_agent.telemetry.run_metadata import input_fields
from after_sales_agent.tools.execution import execute


def _event(event_type: str, **payload: Any) -> dict[str, Any]:
    return {
        "type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **payload,
    }


def publish_progress(event):
    """立即发送节点内的进度，保留原节点事件以兼容非流式调用。"""
    try:
        write = get_stream_writer()
    except RuntimeError:  # 独立调用节点时没有 LangGraph 运行上下文
        return
    write(event)


async def traced_execute(spec, payload, *, state, call, store):
    """仅在守卫放行并实际派发时发出进度。只读重试共用一次逻辑调用的编号。"""
    started = None
    fields = []
    attempt = 0
    call_id = uuid4().hex

    async def dispatch(path, body):
        nonlocal started, attempt, fields
        fields = input_fields(body)
        attempt += 1
        if started is None:
            started = monotonic_ns()
        publish_progress(_event("tool_start" if attempt == 1 else "tool_retry",
                                tool=spec.name, call_id=call_id, attempt=attempt))
        return await call(path, body)

    result, updates, _ = await execute(spec, payload, state=state, call=dispatch, store=store)
    timing = {"dispatched": False} if started is None else {
        "input_fields": fields, "call_id": call_id, "attempt": attempt, "duration_ms": (monotonic_ns() - started) // 1_000_000,
    }
    return result, updates, timing


def _progress_key(event):
    """历史事件可能没有调用编号，不能把同名工具的多次执行合并。"""
    kind = event.get("type")
    if kind in ("tool_start", "tool_retry", "tool_result") and event.get("call_id"):
        return kind, event["call_id"], event.get("attempt") if kind == "tool_retry" else None
    if kind == "approval_required" and event.get("approval_id"):
        return kind, event["approval_id"]
    if kind in ("search_faq_started", "knowledge_search_started") or (
            kind == "tool_result" and event.get("tool") == "ticket_context"):
        if event.get("timestamp"):
            return kind, event["timestamp"]
    return None


async def stream_graph(graph: Any, graph_input: Any, config: dict[str, Any]):
    # custom、节点更新与最终快照可能携带同一进度。在生成持久化事件编号之前去重。
    published = set()
    async for event in _graph_events(graph, graph_input, config):
        key = _progress_key(event)
        if key is not None:
            if key in published:
                continue
            published.add(key)
        yield event


async def _graph_events(graph, graph_input, config):
    yield _event("agent_started", thread_id=config["configurable"]["thread_id"])
    try:
        async for mode, update in graph.astream(graph_input, config=config, stream_mode=["updates", "custom"]):
            if mode == "custom":
                if not isinstance(update, dict):
                    continue
                kind = update.get("type")
                if kind in ("tool_start", "tool_retry"):
                    yield update
                elif kind in ("search_faq_started", "knowledge_search_started") or (
                        kind == "tool_result" and update.get("tool") == "ticket_context"):
                    yield update
                continue
            for state_delta in update.values():
                if not isinstance(state_delta, dict):
                    continue
                for item in state_delta.get("events", []):
                    yield item
                for interrupt_item in state_delta.get("__interrupt__", []):
                    value = getattr(interrupt_item, "value", None)
                    if value:
                        yield _event("approval_required", **value)
        snapshot = await graph.aget_state(config)
        for task in getattr(snapshot, "tasks", ()):
            for interrupt_item in getattr(task, "interrupts", ()):
                value = getattr(interrupt_item, "value", None)
                if value:
                    yield _event("approval_required", **value)
        yield _event("done", interrupted=bool(getattr(snapshot, "tasks", ())))
    except Exception as exc:  # surfaced as an observable event, not a hidden failure
        yield _event("error", error_code=type(exc).__name__, message="执行中断，请读取会话状态核对结果；不会自动重提写操作。")


def has_pending_interrupt(snapshot: Any) -> bool:
    return any(getattr(task, "interrupts", ()) for task in getattr(snapshot, "tasks", ()))
