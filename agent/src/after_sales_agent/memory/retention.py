"""Resumable cleanup of eligible application sessions, using saver public APIs."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.memory.state_contracts import SessionNotFound, VersionConflict


LOGGER = logging.getLogger(__name__)


class RetentionWorker:
    """Single-process sweeper; the service recovers operation state at startup.

    A DELETING marker commits before saver cleanup. If either subsequent step
    fails or is cancelled, a later sweep can repeat saver cleanup safely. This
    worker checks Java retention protection before deleting portal history.
    """

    def __init__(self, store: SessionStore, saver: Any, retention_days: int = 30, *, batch_size: int = 100, handoffs=None) -> None:
        if retention_days < 1 or batch_size < 1:
            raise ValueError("invalid_retention_configuration")
        self.handoffs = handoffs
        self.store = store
        self.saver = saver
        self.retention_days = retention_days
        self.batch_size = min(batch_size, 1000)
        self._sweep_lock = asyncio.Lock()

    async def sweep(self) -> dict[str, Any]:
        async with self._sweep_lock:
            result: dict[str, Any] = {"deleted": 0, "skipped": 0, "failed": 0, "errors": []}
            pending = await self.store.list_deleting(limit=self.batch_size)
            remaining = self.batch_size - len(pending)
            candidates = await self.store.cleanup_candidates(retention_days=self.retention_days, limit=remaining) if remaining else []
            for session in [*pending, *candidates]:
                thread_id = session["thread_id"]
                phase = "retention_reservation_failed"
                try:
                    async with self.store.thread_lock(thread_id):
                        if self.handoffs and await self.handoffs.request("GET", "protected", session["owner_id"], thread_id):
                            result["skipped"] += 1
                            continue
                        reserved = await self.store.mark_deleting(thread_id, retention_days=self.retention_days, expected_version=session["version"])
                        if not reserved:
                            result["skipped"] += 1
                            continue
                        # No SessionStore transaction remains open here.
                        phase = "checkpoint_delete_failed"
                        await self.saver.adelete_thread(thread_id)
                        phase = "session_finalize_failed"
                        if self.handoffs:
                            await self.handoffs.request("DELETE", "history", session["owner_id"], thread_id)
                        await self.store.finalize_delete(thread_id)
                        result["deleted"] += 1
                except (SessionNotFound, VersionConflict):
                    # A concurrent accepted user action wins over stale selection.
                    result["skipped"] += 1
                except Exception:
                    result["failed"] += 1
                    result["errors"].append({"thread_id": thread_id, "code": phase})
            return result

    async def run_forever(self, *, interval_seconds: float = 3600, stop_event: asyncio.Event | None = None) -> None:
        if interval_seconds <= 0:
            raise ValueError("invalid_retention_interval")
        stop = stop_event or asyncio.Event()
        while not stop.is_set():
            try:
                result = await self.sweep()
                if result["failed"]:
                    LOGGER.warning("Session cleanup has %s deferred failures", result["failed"])
            except Exception:
                # No raw exceptions: database errors may contain private details.
                LOGGER.warning("Session cleanup deferred: retention_scan_failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
            except TimeoutError:
                pass
