from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from after_sales_agent.memory.retention import RetentionWorker
from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.memory.state_contracts import SessionNotFound


class FakeSaver:
    def __init__(self):
        self.calls: list[str] = []
        self.deleted: set[str] = set()
        self.fail = False
        self.before_delete = None

    async def adelete_thread(self, thread_id):
        self.calls.append(thread_id)
        if self.before_delete:
            await self.before_delete(thread_id)
        if self.fail:
            raise RuntimeError("private-token-must-not-escape")
        self.deleted.add(thread_id)


class RetentionWorkerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "checkpoint.sqlite"
        self.now = datetime(2026, 10, 29, tzinfo=timezone.utc)
        self.store = SessionStore(self.path, clock=lambda: self.now)
        await self.store.initialize()
        self.saver = FakeSaver()

    async def asyncTearDown(self):
        await self.store.close()
        self.directory.cleanup()

    async def session(self, thread="idle"):
        return await self.store.create_session(thread_id=thread, owner_id="customer", order_id="order")

    async def reopen(self):
        await self.store.close()
        self.store = SessionStore(self.path, clock=lambda: self.now)
        await self.store.initialize()

    async def test_boundary_and_every_protected_state_skip_saver_cleanup(self):
        for thread in ("idle", "running", "hitl", "inflight", "unknown", "lease"):
            await self.session(thread)
        await self.store.update_session("running", status="RUNNING")
        await self.store.update_session("hitl", pending_approval={"refund_draft": {"amount": 1, "expired": True}})
        await self.store.update_session("lease", lease_until=self.now + timedelta(days=40))
        for thread in ("inflight", "unknown"):
            await self.store.begin_operation(thread, operation_id="preview", task_id="task", tool="refund_preview", group="refund", payload={"reason": "reason"})
        await self.store.mark_unknown("unknown", "preview")
        worker = RetentionWorker(self.store, self.saver)
        self.now += timedelta(days=30, microseconds=-1)
        self.assertEqual((await worker.sweep())["deleted"], 0)
        self.now += timedelta(microseconds=1)
        self.assertEqual((await worker.sweep())["deleted"], 1)
        self.assertEqual(self.saver.calls, ["idle"])
        for thread in ("running", "hitl", "inflight", "unknown", "lease"):
            await self.store.get_session(thread)

    async def test_human_activity_protects_history_and_unavailable_java_defers_cleanup(self):
        await self.session()
        self.now += timedelta(days=31)
        handoffs = AsyncMock()
        worker = RetentionWorker(self.store, self.saver, handoffs=handoffs)
        handoffs.request.return_value = True
        self.assertEqual((await worker.sweep())["skipped"], 1)
        handoffs.request.side_effect = ConnectionError()
        self.assertEqual((await worker.sweep())["failed"], 1)
        self.assertEqual(self.saver.calls, [])
        handoffs.request.side_effect = [False, None]
        self.assertEqual((await worker.sweep())["deleted"], 1)
        handoffs.request.assert_awaited_with("DELETE", "history", "customer", "idle")

    async def test_saver_failure_after_reservation_survives_restart(self):
        await self.session()
        self.now += timedelta(days=30)
        self.saver.fail = True
        failed = await RetentionWorker(self.store, self.saver).sweep()
        self.assertEqual(failed["failed"], 1)
        self.assertNotIn("private-token", json.dumps(failed))
        self.assertEqual(failed["errors"][0]["code"], "checkpoint_delete_failed")
        self.assertEqual(len(await self.store.list_deleting()), 1)
        await self.reopen()
        self.saver.fail = False
        self.assertEqual((await RetentionWorker(self.store, self.saver).sweep())["deleted"], 1)
        with self.assertRaises(SessionNotFound):
            await self.store.get_session("idle")

    async def test_failure_between_saver_and_app_commit_repeats_only_safe_deletion(self):
        await self.session()
        self.now += timedelta(days=30)
        with patch.object(self.store, "finalize_delete", side_effect=RuntimeError("private-error")):
            failed = await RetentionWorker(self.store, self.saver).sweep()
        self.assertEqual(failed["errors"][0]["code"], "session_finalize_failed")
        self.assertEqual(self.saver.deleted, {"idle"})
        await self.reopen()
        result = await RetentionWorker(self.store, self.saver).sweep()
        self.assertEqual(result["deleted"], 1)
        self.assertEqual(self.saver.calls, ["idle", "idle"])
        with self.assertRaises(SessionNotFound):
            await self.store.register_legacy("idle", {"user_id": "customer", "order_id": "order"})

    async def test_new_user_action_wins_between_selection_and_reservation(self):
        await self.session()
        self.now += timedelta(days=30)
        selected = asyncio.Event()
        original_candidates = self.store.cleanup_candidates

        async def signal_selection(**kwargs):
            candidates = await original_candidates(**kwargs)
            selected.set()
            return candidates

        async with self.store.thread_lock("idle"):
            with patch.object(self.store, "cleanup_candidates", new=signal_selection):
                sweep = asyncio.create_task(RetentionWorker(self.store, self.saver).sweep())
                await selected.wait()
                await self.store.update_session("idle", touch=True)
        result = await sweep
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(self.saver.calls, [])
        await self.store.get_session("idle")

    async def test_saver_wait_does_not_hold_an_application_database_transaction(self):
        await self.session()
        self.now += timedelta(days=30)

        async def unrelated_request(_thread_id):
            await self.session("accepted-during-saver-wait")

        self.saver.before_delete = unrelated_request
        result = await asyncio.wait_for(RetentionWorker(self.store, self.saver).sweep(), timeout=1)
        self.assertEqual(result["deleted"], 1)
        await self.store.get_session("accepted-during-saver-wait")

    async def test_cancelled_sweep_leaves_durable_deleting_progress(self):
        await self.session()
        self.now += timedelta(days=30)
        entered_saver = asyncio.Event()

        async def interrupted_delete(_thread_id):
            entered_saver.set()
            await asyncio.Event().wait()

        self.saver.before_delete = interrupted_delete
        sweep = asyncio.create_task(RetentionWorker(self.store, self.saver).sweep())
        await entered_saver.wait()
        sweep.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await sweep
        await self.reopen()
        self.assertEqual(len(await self.store.list_deleting()), 1)
        self.saver.before_delete = None
        self.assertEqual((await RetentionWorker(self.store, self.saver).sweep())["deleted"], 1)

    async def test_background_loop_stops_without_starting_a_sweep(self):
        stop = asyncio.Event()
        stop.set()
        await RetentionWorker(self.store, self.saver).run_forever(stop_event=stop)
        self.assertEqual(self.saver.calls, [])


if __name__ == "__main__":
    unittest.main()
