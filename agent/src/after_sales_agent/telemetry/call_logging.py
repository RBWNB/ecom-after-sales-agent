"""Best-effort, bounded delivery of metadata for real model API calls.

The queue is deliberately in memory. A process crash can lose pending records; callers
can use ``flush_call_logs`` to check that a controlled evaluation run was delivered.
Prompts, responses, user messages, and credentials are never part of this payload.
"""

from __future__ import annotations

import asyncio
import ssl
import socket
import logging
import os
import time
import uuid
from collections import Counter
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Iterator, Mapping

import httpx

from after_sales_agent.service_auth import java_client
from after_sales_agent.telemetry.shop_timing import observe_adapter


LOGGER = logging.getLogger(__name__)
_BATCH_PATH = "/internal/telemetry/llm-calls/batch"
PLAN_PARSE_ERROR_CODES = frozenset({"PLAN_JSON_INVALID", "PLAN_SCHEMA_INVALID", "PLAN_PARSE_INVALID"})


@dataclass(frozen=True)
class CallContext:
    """绑定请求和节点元数据；受控验收可预分配调用ID，普通运行仍自动生成。"""
    agent_thread_id: str | None = None
    turn_id: str | None = None
    node_name: str | None = None
    call_id: str | None = None
    skip_publish: Callable[[], bool] | None = None
    observe_call: Callable[[], None] | None = None


_call_context: ContextVar[CallContext] = ContextVar("ai_call_context", default=CallContext())
_active_sink: AICallLogSink | None = None


@contextmanager
def call_context(**fields: str | Callable[[], bool | None] | None) -> Iterator[None]:
    """Bind trusted request/node identifiers without sharing them across tasks."""
    token = _call_context.set(replace(_call_context.get(), **fields))
    try:
        yield
    finally:
        _call_context.reset(token)


def get_call_context() -> CallContext:
    """只读取得当前异步上下文的安全关联标识，不含模型输入或凭据。"""
    return _call_context.get()


def set_active_call_log_sink(sink: AICallLogSink | None) -> None:
    global _active_sink
    _active_sink = sink


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _token_count(usage: Mapping[str, Any] | None, key: str) -> int | None:
    if not usage:
        return None
    value = usage.get(key)
    if isinstance(value, bool):
        return None
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    return count if count >= 0 else None


def _safe_error(exc: BaseException) -> tuple[str, str]:
    """Map exception type/status to a stable code without reading its raw text."""
    status = getattr(exc, "status_code", None)
    if status is None and isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
    name = type(exc).__name__.lower()
    if isinstance(exc, asyncio.CancelledError):
        code = "CANCELLED"
    elif status == 429 or "ratelimit" in name:
        code = "RATE_LIMITED"
    elif status in (401, 403) or "auth" in name:
        code = "AUTH_FAILED"
    elif "timeout" in name or isinstance(exc, TimeoutError):
        code = "TIMEOUT"
    elif "connection" in name or "network" in name or isinstance(exc, httpx.RequestError):
        code = "NETWORK_ERROR"
        cause = exc
        for _ in range(6):
            if isinstance(cause, ssl.SSLError):
                code = "TLS_ERROR"
                break
            if isinstance(cause, socket.gaierror):
                code = "DNS_ERROR"
                break
            if isinstance(cause, (TimeoutError, httpx.TimeoutException)):
                code = "TIMEOUT"
                break
            cause = cause.__cause__ or cause.__context__
            if not cause:
                break
    elif isinstance(exc, (ValueError, UnicodeError)):
        code = "BAD_RESPONSE"
    else:
        code = "MODEL_ERROR"
    detail = "外部调用已取消" if code == "CANCELLED" else (
        f"HTTP {status}" if isinstance(status, int) else "外部调用失败"
    )
    return code, detail


class CallTimer:
    """Measure one adapter invocation, including its own client retry if configured."""

    def __init__(self, *, provider: str, model_name: str, call_type: str) -> None:
        self.provider = provider
        self.model_name = model_name
        self.call_type = call_type
        self.started_at = _utc_now()
        self._started_ns = time.perf_counter_ns()
        self._finished = False

    def finish(
        self,
        *,
        usage: Mapping[str, Any] | None = None,
        error: BaseException | None = None,
        plan_parse_code: str | None = None,
    ) -> None:
        if self._finished:
            return
        self._finished = True
        context = _call_context.get()
        if context.skip_publish and context.skip_publish():
            return
        if context.observe_call:
            context.observe_call()
        input_tokens = _token_count(usage, "input_tokens")
        if self.call_type.endswith("EMBEDDING") and input_tokens is None:
            # text-embedding-v4 reports only total_tokens, which counts input text.
            input_tokens = _token_count(usage, "prompt_tokens")
            if input_tokens is None:
                input_tokens = _token_count(usage, "total_tokens")
        output_tokens = _token_count(usage, "output_tokens")
        observe_adapter(self.call_type, input_tokens, output_tokens)
        sink = _active_sink
        if sink is None or not sink.enabled:
            return
        error_code, error_message = _safe_error(error) if error is not None else (None, None)
        if self.call_type == "AGENT_CHAT" and error_code == "BAD_RESPONSE" and plan_parse_code in PLAN_PARSE_ERROR_CODES:
            error_code = plan_parse_code
        finished_at = _utc_now()
        if finished_at < self.started_at:
            finished_at = self.started_at
        sink.publish(
            {
                "call_id": context.call_id or str(uuid.uuid4()),
                "agent_thread_id": context.agent_thread_id,
                "turn_id": context.turn_id,
                "node_name": context.node_name,
                "provider": self.provider,
                "model_name": self.model_name,
                "call_type": self.call_type,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "duration_ms": max(
                    0, min(4_294_967_295, (time.perf_counter_ns() - self._started_ns) // 1_000_000)
                ),
                "status": "FAILED" if error is not None else "SUCCESS",
                "error_code": error_code,
                "error_message": error_message,
                "started_at": self.started_at,
                "finished_at": finished_at,
            }
        )


class AICallLogSink:
    """Single worker preserves a bounded pending set and retries the same call IDs."""

    def __init__(
        self,
        *,
        enabled: bool,
        java_api: str,
        queue_size: int = 256,
        batch_size: int = 20,
        batch_delay_seconds: float = 0.1,
    ) -> None:
        self.enabled = enabled
        self.java_api = java_api.rstrip("/")
        self.batch_size = max(1, min(50, batch_size))
        self.batch_delay_seconds = max(0.0, batch_delay_seconds)
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max(1, queue_size))
        self._worker: asyncio.Task[None] | None = None
        self._expected = 0
        self._accepted = 0
        self._duplicates = 0
        self._dropped = 0
        self._undelivered = 0
        self._failed = 0  # Failed HTTP batch attempts; retry can later deliver the records.
        self._expected_by_turn: Counter[str] = Counter()
        self._delivered_by_turn: Counter[str] = Counter()
        self._dropped_by_turn: Counter[str] = Counter()
        self._undelivered_by_turn: Counter[str] = Counter()

    @classmethod
    def from_env(cls) -> AICallLogSink:
        return cls(
            enabled=os.getenv("AI_CALL_LOG_ENABLED", "false").strip().lower() == "true",
            java_api=os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080"),
            queue_size=int(os.getenv("AI_CALL_LOG_QUEUE_SIZE", "256")),
            batch_size=int(os.getenv("AI_CALL_LOG_BATCH_SIZE", "20")),
        )

    async def start(self) -> None:
        if self.enabled and self._worker is None:
            self._worker = asyncio.create_task(self._run(), name="ai-call-log-delivery")

    def publish(self, record: dict[str, Any]) -> None:
        if not self.enabled:
            return
        self._expected += 1
        turn_id = record.get("turn_id")
        if isinstance(turn_id, str) and turn_id:
            self._expected_by_turn[turn_id] += 1
        try:
            self._queue.put_nowait(record)
        except asyncio.QueueFull:
            self._dropped += 1
            if isinstance(turn_id, str) and turn_id:
                self._dropped_by_turn[turn_id] += 1
            if self._dropped == 1 or self._dropped % 100 == 0:
                LOGGER.warning("AI 调用日志队列已满，累计丢弃 %s 条元数据", self._dropped)

    async def _run(self) -> None:
        async with java_client(base_url=self.java_api, timeout=5.0) as client:
            while True:
                first = await self._queue.get()
                batch = [first]
                if self.batch_delay_seconds:
                    await asyncio.sleep(self.batch_delay_seconds)
                while len(batch) < self.batch_size:
                    try:
                        batch.append(self._queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break
                retry_delay = 0.25
                for attempt in range(1, 5):
                    try:
                        response = await client.post(_BATCH_PATH, json={"calls": batch})
                        response.raise_for_status()
                        acknowledgement = response.json()
                        accepted = int(acknowledgement["accepted"])
                        duplicates = int(acknowledgement["duplicates"])
                        if accepted < 0 or duplicates < 0 or accepted + duplicates != len(batch):
                            raise ValueError("AI 调用日志批次确认数量不匹配")
                    except Exception as exc:
                        self._failed += 1
                        if self._failed == 1 or self._failed % 20 == 0:
                            LOGGER.warning("AI 调用日志批量投递失败：%s", type(exc).__name__)
                        if self._permanent_client_error(exc) or attempt == 4:
                            self._mark_undelivered(batch)
                            LOGGER.warning("AI 调用日志批次终止，未送达 %s 条元数据", len(batch))
                            break
                        await asyncio.sleep(retry_delay)
                        retry_delay = min(retry_delay * 2, 5.0)
                        continue
                    self._accepted += accepted
                    self._duplicates += duplicates
                    for record in batch:
                        turn_id = record.get("turn_id")
                        if isinstance(turn_id, str) and turn_id:
                            self._delivered_by_turn[turn_id] += 1
                        self._queue.task_done()
                    break

    def _permanent_client_error(self, exc: BaseException) -> bool:
        if not isinstance(exc, httpx.HTTPStatusError):
            return False
        status = exc.response.status_code
        return 400 <= status < 500 and status not in (408, 425, 429)

    def _mark_undelivered(self, batch: list[dict[str, Any]]) -> None:
        self._undelivered += len(batch)
        for record in batch:
            turn_id = record.get("turn_id")
            if isinstance(turn_id, str) and turn_id:
                self._undelivered_by_turn[turn_id] += 1
            self._queue.task_done()

    def snapshot(self) -> dict[str, int | bool]:
        delivered = self._accepted + self._duplicates
        pending = max(0, self._expected - delivered - self._dropped - self._undelivered)
        return {
            "enabled": self.enabled,
            "expected": self._expected,
            "delivered": delivered,
            "accepted": self._accepted,
            "duplicates": self._duplicates,
            "dropped": self._dropped,
            "undelivered": self._undelivered,
            "failed": self._failed,
            "pending": pending,
            "reconciled": (pending == 0 and self._dropped == 0
                           and self._undelivered == 0 and delivered == self._expected),
        }

    async def flush(self, timeout_seconds: float = 10.0) -> dict[str, int | bool]:
        """Wait for delivery; ``reconciled`` is false on timeout or overflow."""
        if self.enabled and self._worker is not None:
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._queue.join(), timeout=max(0.0, timeout_seconds))
        return self.snapshot()

    async def reconcile_turn(self, turn_id: str, timeout_seconds: float = 10.0) -> dict[str, int | bool | None | str]:
        """Compare one controlled run against Java's committed count after draining."""
        await self.flush(timeout_seconds)
        expected = self._expected_by_turn[turn_id]
        delivered = self._delivered_by_turn[turn_id]
        dropped = self._dropped_by_turn[turn_id]
        undelivered = self._undelivered_by_turn[turn_id]
        database_count: int | None = None
        if self.enabled:
            try:
                async with java_client(base_url=self.java_api, timeout=5.0) as client:
                    response = await client.get(
                        "/internal/telemetry/llm-calls/count", params={"turn_id": turn_id}
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if payload.get("turn_id") != turn_id:
                        raise ValueError("AI 调用日志对账轮次不匹配")
                    database_count = int(payload["count"])
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                database_count = None
        return {
            "turn_id": turn_id,
            "expected": expected,
            "delivered": delivered,
            "dropped": dropped,
            "undelivered": undelivered,
            "database_count": database_count,
            "reconciled": (self.enabled and dropped == 0 and undelivered == 0
                           and delivered == expected and database_count == expected),
        }

    async def close(self, timeout_seconds: float = 5.0) -> dict[str, int | bool]:
        result = await self.flush(timeout_seconds)
        if self._worker is not None:
            self._worker.cancel()
            with suppress(asyncio.CancelledError):
                await self._worker
            self._worker = None
        return result


async def flush_call_logs(timeout_seconds: float = 10.0) -> dict[str, int | bool]:
    sink = _active_sink
    if sink is None:
        return {"enabled": False, "expected": 0, "delivered": 0, "accepted": 0,
                "duplicates": 0, "dropped": 0, "undelivered": 0,
                "failed": 0, "pending": 0, "reconciled": False}
    return await sink.flush(timeout_seconds)


async def reconcile_turn_logs(turn_id: str, timeout_seconds: float = 10.0) -> dict[str, int | bool | None | str]:
    sink = _active_sink
    if sink is None:
        return {"turn_id": turn_id, "expected": 0, "delivered": 0, "dropped": 0,
                "undelivered": 0, "database_count": None, "reconciled": False}
    return await sink.reconcile_turn(turn_id, timeout_seconds)


@asynccontextmanager
async def active_call_logging_from_env() -> AsyncIterator[AICallLogSink]:
    """Enable the same collector for the API or a controlled offline evaluation."""
    sink = AICallLogSink.from_env()
    await sink.start()
    set_active_call_log_sink(sink)
    try:
        yield sink
    finally:
        result = await sink.close()
        if sink.enabled and not result["reconciled"]:
            LOGGER.warning("AI 调用日志结束时未完成对账：%s", result)
        set_active_call_log_sink(None)
