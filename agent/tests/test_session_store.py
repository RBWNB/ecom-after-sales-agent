from __future__ import annotations

import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from after_sales_agent.memory.history_projection import project_operation, project_public_event
from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.memory.state_contracts import (
    OperationBlocked,
    OperationConflict,
    OwnershipDenied,
    SessionNotFound,
    StoreError,
    VersionConflict,
)


class SessionStoreTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "checkpoints.sqlite"
        self.now = datetime(2026, 10, 29, 12, tzinfo=timezone.utc)
        self.store = SessionStore(self.path, clock=lambda: self.now)
        await self.store.initialize()

    async def asyncTearDown(self):
        await self.store.close()
        self.directory.cleanup()

    async def session(self, thread="one", owner="customer"):
        return await self.store.create_session(owner_id=owner, order_id="order-one", thread_id=thread)

    async def operation(self, thread="one", operation="preview-one", tool="refund_preview", payload=None):
        return await self.store.begin_operation(thread, operation_id=operation, task_id="task-one", tool=tool, group="refund", payload=payload or {"order_id": "order-one", "reason": "物流停滞"})

    async def reopen(self):
        await self.store.close()
        self.store = SessionStore(self.path, clock=lambda: self.now)
        await self.store.initialize()

    def test_trace_metadata_drops_values_unknown_keys_and_untrusted_summaries(self):
        from after_sales_agent.telemetry.run_metadata import admin_event, input_fields
        body = {"order_id": "CANARY", "notes": "CANARY", "preview_token": "CANARY", "CANARY": "secret"}
        event = project_public_event({"type": "tool_result", "input_fields": input_fields(body) + ["CANARY"],
                                      "input_summary": "CANARY", "payload": body})
        self.assertNotIn("CANARY", str(event))
        self.assertEqual(admin_event(event)["input_summary"], "订单号、备注（值已隐藏）")
        self.assertNotIn("input_summary", admin_event({**event, "dispatched": False}))
        for legacy in ({"type": "done"}, {"type": "done", "fallback_codes": ["CANARY"]}):
            self.assertNotIn("degraded", admin_event(project_public_event(legacy)))
        row = admin_event(project_public_event({"type": "done", "fallback_codes": ["CANARY", "local_answer"]}))
        self.assertTrue(row["degraded"])
        self.assertNotIn("CANARY", str(row))

    async def test_inbox_tracks_only_new_committed_replies_across_restart(self):
        await self.session()
        await self.session("other", "peer")
        await self.store.register_legacy("imported", {"owner_id":"customer", "order_id": "order-one", "messages": [
            AIMessage(content="历史回复", id="old")]})
        await self.store.append_events("one", [
            {"type": "user_message", "event_id": "u", "content": "问题"},
            {"type": "handoff_message", "event_id": "handoff:1", "sender_role": "AGENT", "content": "人工"},
            {"type": "done", "event_id": "d"},
        ])
        rows = await self.store.inbox_sessions("customer")
        self.assertEqual({r["thread_id"]: r["sequence"] for r in rows}, {"one": 0, "imported": 0})
        first = {"type": "assistant_message", "event_id": "a", "content": "正式回复"}
        second = dict(first, event_id="b", content="更新")
        await self.store.append_events("one", [first, second, first])
        await self.reopen()
        latest = next(r for r in await self.store.inbox_sessions("customer") if r["thread_id"] == "one")
        self.assertEqual((latest["sequence"], latest["preview"]), (5, "更新"))
        self.assertEqual((await self.store.inbox_sessions("peer"))[0]["sequence"], 0)
        self.now += timedelta(days=31)
        self.assertTrue(await self.store.mark_deleting("one"))
        self.assertEqual([r["thread_id"] for r in await self.store.inbox_sessions("customer")], ["imported"])

    async def test_admin_run_summary_scopes_each_turn_and_omits_content(self):
        await self.session()
        await self.store.append_events("one", [
            {"event_id": "plan", "turn_id": "a", "type": "plan_validated", "intent": "order"},
            {"event_id": "skip", "turn_id": "a", "type": "tool_result", "tool": "query_order", "dispatched": False},
            {"event_id": "order", "turn_id": "a", "type": "tool_result", "tool": "query_order", "ok": True},
            {"event_id": "other", "turn_id": "b", "type": "tool_result", "tool": "query_logistics"},
        ])
        run = {"id": "run", "customer_id": "customer", "thread_id": "one", "turn_id": "a"}
        self.assertEqual(await self.store.admin_run_summaries([run, {**run, "id": "bad", "customer_id": "other"}]),
                         {"run": {"order_id": "order-one", "intent": "order", "tool_count": 1}})

    async def test_handoff_only_projects_dispatched_tools_of_linked_turn(self):
        await self.session()
        await self.store.append_events("one", [
            {"event_id": "other", "turn_id": "a", "type": "user_message", "content": "其他咨询"},
            {"event_id": "skip", "turn_id": "b", "type": "tool_result", "tool": "query_order", "dispatched": False},
            {"event_id": "link", "turn_id": "b", "type": "tool_result", "tool": "create_ticket",
             "ok": True, "duration_ms": 80, "result": {"ticket_id": "TK1", "amount": 99}},
            {"event_id": "reply", "turn_id": "b", "type": "assistant_message", "content": "已转接"},
        ])
        self.assertEqual(await self.store.ticket_messages("one", "customer", "TK1"), [
            {"role": "售后助手", "content": "已转接", "steps": [{"tool": "create_ticket", "ok": True, "duration_ms": 80}]}
        ])
        self.assertEqual(await self.store.ticket_messages("one", "customer", "TK2"), [])

    async def test_order_directory_filters_before_paging_and_concurrent_open_is_atomic(self):
        await self.session("first")
        await self.store.create_session(owner_id="customer", order_id="second", thread_id="z")
        await self.session("other", "another-owner")
        page = await self.store.list_sessions("customer", order_id="order-one", limit=1)
        self.assertEqual([row["thread_id"] for row in page["items"]], ["first"])
        self.assertIsNone(page["next_cursor"])
        opened = await asyncio.gather(*(self.store.create_session(owner_id="customer", order_id="third", reopen=True)
                                        for _ in range(4)))
        self.assertEqual(len({row["thread_id"] for row in opened}), 1)
        self.assertEqual({row["order_id"] for row in await self.store.recent_order_sessions("customer")},
                         {"order-one", "second", "third"})

    async def test_directory_ownership_stable_paging_and_reads_do_not_refresh_activity(self):
        await self.session("a")
        await self.session("b")
        await self.session("other", "someone-else")
        first = await self.store.list_sessions("customer", limit=1)
        second = await self.store.list_sessions("customer", cursor=first["next_cursor"], limit=1)
        self.assertEqual([first["items"][0]["thread_id"], second["items"][0]["thread_id"]], ["b", "a"])
        self.assertIsNone(second["next_cursor"])
        before = (await self.store.get_session("a"))["last_activity_at"]
        self.now += timedelta(days=7)
        await self.store.list_sessions("customer")
        self.assertEqual((await self.store.get_session("a"))["last_activity_at"], before)
        with self.assertRaises(OwnershipDenied):
            await self.store.get_session("a", "someone-else")

    async def test_versioned_mutations_and_approval_private_projection(self):
        session = await self.session()
        approval = await self.store.bind_approval("one", binding_key="preview-one", draft={"refund_draft": {"amount": 12, "reason": "原因", "preview_token": "private-token"}, "editable_fields": ["reason", "notes"]})
        rebound = await self.store.bind_approval("one", binding_key="preview-one", draft={"refund_draft": {"reason": "原因", "amount": 12}, "editable_fields": ["reason", "notes"]})
        self.assertEqual(approval, rebound)
        changed = await self.store.update_session("one", expected_version=session["version"], status="WAITING_APPROVAL", pending_approval=approval, task_state={"task_id": "task-one", "preview_token": "private-token"})
        self.assertNotIn("private-token", json.dumps(changed))
        with self.assertRaises(VersionConflict):
            await self.store.update_session("one", expected_version=session["version"], title="stale")
        await self.reopen()
        self.assertEqual((await self.store.get_session("one"))["pending_approval"], approval)

    async def test_public_history_is_deduplicated_paginated_and_secret_free(self):
        await self.session()
        events = [
            {"event_id": "user-1", "type": "user_message", "content": "帮我退款", "turn_id": "turn-1", "message_id": "message-1"},
            {"event_id": "tool-1", "type": "tool_result", "tool": "refund_preview", "args": {"preview_token": "secret"}, "result": {"ok": True, "draft": {"amount": 99, "preview_token": "secret"}, "payload": {"secret": "secret"}}},
            {"event_id": "assistant-1", "type": "assistant_message", "content": "请确认", "citations": [{"doc_id": "FAQ-1", "quote": "原文", "preview_token": "secret"}]},
        ]
        first = await self.store.append_events("one", events)
        self.assertEqual(first, await self.store.append_events("one", events))
        self.assertEqual([item["sequence"] for item in first], [1, 2, 3])
        page = await self.store.list_events("one", owner_id="customer", limit=2)
        next_page = await self.store.list_events("one", after_sequence=page["next_sequence"])
        self.assertTrue(page["has_more"])
        self.assertEqual(len(next_page["items"]), 1)
        self.assertEqual(page["items"], page["events"])
        self.assertNotIn("secret", json.dumps(page))
        with self.assertRaises(OperationConflict):
            await self.store.append_events("one", [{**events[0], "content": "changed"}])
        self.assertEqual((await self.store.get_session("one"))["last_event_sequence"], 3)

    async def test_event_batch_rolls_back_if_a_later_event_has_no_stable_id(self):
        await self.session()
        with self.assertRaises(StoreError):
            await self.store.append_events("one", [{"event_id": "first", "type": "user_message", "content": "one"}, {"type": "assistant_message", "content": "two"}])
        self.assertEqual((await self.store.list_events("one"))["items"], [])

    async def test_inflight_is_durable_before_dispatch_and_restart_never_replays(self):
        await self.session()
        payload = {"idempotency_key": "original-key", "preview_token": "private-token"}
        started = await self.operation(tool="submit_refund", payload=payload)
        self.assertTrue(started["created"])
        await self.reopen()
        self.assertEqual(await self.store.recover_inflight(), 1)
        self.assertEqual(await self.store.recover_inflight(), 0)
        record = await self.store.get_operation("one", "preview-one")
        self.assertEqual(record["status"], "UNKNOWN")
        self.assertEqual(record["idempotency_key"], "original-key")
        self.assertEqual(record["payload"], payload)
        duplicate = await self.operation(tool="submit_refund", payload=payload)
        self.assertFalse(duplicate["created"])
        self.assertEqual(duplicate["status"], "UNKNOWN")
        self.assertNotIn("private-token", json.dumps(project_operation(record)))
        self.assertNotIn("original-key", json.dumps(project_operation(record)))
        with self.assertRaises(OperationBlocked):
            await self.operation(operation="new-preview")
        with self.assertRaises(OperationBlocked):
            await self.store.finish_operation("one", "preview-one", status="SUCCEEDED", result={"ok": True})

    async def test_request_identity_is_frozen_and_terminal_result_is_not_downgraded(self):
        await self.session()
        await self.operation()
        with self.assertRaises(OperationConflict):
            await self.operation(payload={"reason": "changed"})
        confirmed = await self.store.finish_operation("one", "preview-one", status="SUCCEEDED", result={"ok": True, "eligible": True})
        self.assertEqual((await self.store.mark_unknown("one", "preview-one"))["status"], "SUCCEEDED")
        self.assertEqual(confirmed["result"], {"ok": True, "eligible": True})
        self.assertTrue((await self.operation(operation="another-preview"))["created"])

    async def test_list_operations_is_a_read_only_private_receipt_listing(self):
        await self.session()
        await self.operation(payload={"preview_token": "private-token"})
        await self.store.finish_operation("one", "preview-one", status="SUCCEEDED", result={"ok": True, "refund_id": "RF-known"})
        self.now += timedelta(seconds=1)
        await self.operation(operation="later-preview")
        await self.store.mark_unknown("one", "later-preview")
        before = await self.store.get_session("one")
        self.now += timedelta(days=1)
        receipts = await self.store.list_operations("one")
        self.assertEqual([row["operation_id"] for row in receipts], ["preview-one", "later-preview"])
        self.assertEqual([row["status"] for row in receipts], ["SUCCEEDED", "UNKNOWN"])
        self.assertEqual(receipts[0]["payload"]["preview_token"], "private-token")
        after = await self.store.get_session("one")
        self.assertEqual(before["last_activity_at"], after["last_activity_at"])
        self.assertEqual(before["version"], after["version"])

    async def test_independent_connections_cannot_start_two_unresolved_refund_writes(self):
        await self.session()
        other = SessionStore(self.path, clock=lambda: self.now)
        await other.initialize()
        try:
            results = await asyncio.gather(self.operation(), other.begin_operation("one", operation_id="other", task_id="task-one", tool="submit_refund", group="refund", payload={"idempotency_key": "other-key"}), return_exceptions=True)
            self.assertEqual(sum(isinstance(result, dict) and result["created"] for result in results), 1)
            self.assertEqual(sum(isinstance(result, OperationBlocked) for result in results), 1)
        finally:
            await other.close()

    async def test_legacy_missing_owner_is_rejected_and_missing_time_uses_first_registration(self):
        with self.assertRaises(OwnershipDenied):
            await self.store.register_legacy("old", {"order_id": "order-one"})
        snapshot = {"user_id": "customer", "order_id": "order-one", "messages": [HumanMessage(content="问题"), AIMessage(content="答复")], "events": [{"type": "assistant_message", "content": "答复", "citations": [{"doc_id": "FAQ", "quote": "原文"}]}]}
        first = await self.store.register_legacy("old", snapshot, checkpoint_id="checkpoint-1")
        self.assertEqual(first["schema_version"], 1)
        first_events = await self.store.list_events("old")
        self.now += timedelta(days=10)
        again = await self.store.register_legacy("old", snapshot, checkpoint_id="checkpoint-2")
        self.assertEqual(first["last_activity_at"], again["last_activity_at"])
        self.assertEqual(len(first_events["items"]), 2)
        self.assertEqual(first_events["items"][1]["citations"][0]["quote"], "原文")
        self.assertEqual((await self.store.list_events("old"))["items"], first_events["items"])

    async def test_legacy_approval_binding_and_missing_turn_operation_key_survive_restart(self):
        snapshot = {"user_id": "customer", "order_id": "order-one", "pending_approval": True, "refund_draft": {"amount": 99, "preview_token": "private-token"}}
        first = await self.store.register_legacy("old-hitl", snapshot, checkpoint_id="checkpoint-1", interrupt_id="interrupt-1")
        await self.reopen()
        again = await self.store.register_legacy("old-hitl", snapshot, checkpoint_id="checkpoint-2", interrupt_id="interrupt-1")
        self.assertEqual(first["pending_approval"], again["pending_approval"])
        self.assertNotIn("private-token", json.dumps(again))
        incomplete = {"user_id": "customer", "order_id": "order-one", "messages": [AIMessage(content="", tool_calls=[{"name": "submit_refund", "args": {"preview_token": "private-token"}, "id": "write-call", "type": "tool_call"}])]}
        await self.store.register_legacy("old-write", incomplete)
        operation = (await self.store.get_unresolved("old-write"))[0]
        self.assertEqual(operation["idempotency_key"], "old-write:refund")
        self.assertEqual(operation["status"], "UNKNOWN")

    async def test_retention_exact_boundary_and_read_only_question_expiry(self):
        await self.session("idle")
        await self.session("question")
        await self.store.update_session("question", status="WAITING_USER", task_state={"question_id": "q1", "question": "补充原因"})
        self.now += timedelta(days=30, microseconds=-1)
        self.assertEqual(await self.store.cleanup_candidates(), [])
        self.now += timedelta(microseconds=1)
        self.assertEqual({row["thread_id"] for row in await self.store.cleanup_candidates()}, {"idle", "question"})

    async def test_cleanup_protects_running_hitl_unresolved_and_quarantined_legacy(self):
        for thread in ("running", "lease", "hitl", "inflight", "unknown"):
            await self.session(thread)
        await self.store.update_session("running", status="RUNNING")
        await self.store.update_session("lease", lease_until=self.now + timedelta(days=40))
        await self.store.update_session("hitl", pending_approval={"refund_draft": {"amount": 99, "expired": True}})
        await self.operation("inflight")
        await self.operation("unknown")
        await self.store.mark_unknown("unknown", "preview-one")
        await self.store.register_legacy("quarantined", {"user_id": "customer"})
        self.now += timedelta(days=31)
        self.assertEqual(await self.store.cleanup_candidates(), [])
        for thread in ("running", "lease", "hitl", "inflight", "unknown", "quarantined"):
            self.assertFalse(await self.store.mark_deleting(thread))

    async def test_cleanup_rechecks_activity_and_deleting_resume_cannot_revive_old_id(self):
        session = await self.session()
        await self.store.append_events("one", [{"event_id": "history", "type": "user_message", "content": "保留直到清理"}])
        self.now += timedelta(days=30)
        self.assertEqual(len(await self.store.cleanup_candidates()), 1)
        await self.store.update_session("one", touch=True)
        self.assertFalse(await self.store.mark_deleting("one"))
        self.now += timedelta(days=30)
        self.assertTrue(await self.store.mark_deleting("one"))
        with self.assertRaises(SessionNotFound):
            await self.store.register_legacy("one", {"user_id": "customer", "order_id": "order-one"})
        await self.reopen()
        self.assertEqual([row["thread_id"] for row in await self.store.list_deleting()], ["one"])
        self.assertTrue(await self.store.mark_deleting("one"))
        self.assertTrue(await self.store.finalize_delete("one"))
        self.assertTrue(await self.store.finalize_delete("one"))
        with self.assertRaises(SessionNotFound):
            await self.store.create_session(owner_id="customer", order_id="order-one", thread_id="one")
        with self.assertRaises(SessionNotFound):
            await self.store.register_legacy("one", {"user_id": "customer", "order_id": "order-one"})
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM app_public_events").fetchone()[0], 0)

    async def test_app_schema_never_rewrites_or_deletes_langgraph_tables(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE checkpoints(thread_id TEXT PRIMARY KEY,payload TEXT)")
            db.execute("INSERT INTO checkpoints VALUES(?,?)", ("one", "unchanged"))
        await self.session()
        self.now += timedelta(days=30)
        await self.store.mark_deleting("one")
        await self.store.finalize_delete("one")
        await self.reopen()
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT payload FROM checkpoints").fetchone()[0], "unchanged")

    async def test_unknown_state_version_is_read_only_and_never_a_cleanup_candidate(self):
        record = await self.store.register_legacy("future", {"user_id": "customer", "order_id": "order-one", "schema_version": "unrecognized"})
        self.assertEqual(record["status"], "QUARANTINED")
        self.assertTrue(record["migration_protected"])
        self.now += timedelta(days=90)
        self.assertEqual(await self.store.cleanup_candidates(), [])

    async def test_new_state_is_version_two_and_future_app_schema_is_rejected(self):
        self.assertEqual((await self.session())["schema_version"], 2)
        await self.store.close()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE app_schema_version SET version=999")
        with self.assertRaisesRegex(StoreError, "unsupported_app_schema_version"):
            await self.store.initialize()

    async def test_cancelled_commit_rolls_back_and_connection_remains_usable(self):
        committing = asyncio.Event()

        async def interrupted_commit():
            committing.set()
            await asyncio.Event().wait()

        with patch.object(self.store._connection(), "commit", new=interrupted_commit):
            task = asyncio.create_task(self.session("cancelled"))
            await committing.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with self.assertRaises(SessionNotFound):
            await self.store.get_session("cancelled")
        self.assertEqual((await self.session("next"))["thread_id"], "next")


class PublicProjectionTest(unittest.TestCase):
    def test_plan_steps_and_observable_events_drop_arguments_and_unknown_shapes(self):
        event = project_public_event({"type": "plan_created", "goal": "退款", "steps": [{"tool": "refund_preview", "args": {"preview_token": "secret"}}], "payload": {"preview_token": "secret"}, "provider": "mock"})
        self.assertEqual(event["steps"], [{"tool": "refund_preview"}])
        self.assertNotIn("secret", json.dumps(event))
        self.assertIsNone(project_public_event({"type": "raw_checkpoint", "payload": "secret"}))
        self.assertNotIn("secret", json.dumps(project_public_event({"type": "error", "message": "HTTP secret exception"})))


if __name__ == "__main__":
    unittest.main()
