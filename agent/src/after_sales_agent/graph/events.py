"""把节点更新、审批中断与结束状态投影为公开流事件。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _event(event_type: str, **payload: Any) -> dict[str, Any]:
    return {
        "type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **payload,
    }


async def stream_graph(graph: Any, graph_input: Any, config: dict[str, Any]):
    yield _event("agent_started", thread_id=config["configurable"]["thread_id"])
    try:
        async for update in graph.astream(graph_input, config=config, stream_mode="updates"):
            for node_name, state_delta in update.items():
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
        values = getattr(snapshot, "values", {}) or {}
        yield _event("done", interrupted=bool(getattr(snapshot, "tasks", ())))
    except Exception as exc:  # surfaced as an observable event, not a hidden failure
        yield _event("error", error_code=type(exc).__name__, message="执行中断，请读取会话状态核对结果；不会自动重提写操作。")


def has_pending_interrupt(snapshot: Any) -> bool:
    return any(getattr(task, "interrupts", ()) for task in getattr(snapshot, "tasks", ()))
