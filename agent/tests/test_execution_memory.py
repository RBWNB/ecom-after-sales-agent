from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.tools.execution import execute, execution_window, order_lookup_only
from after_sales_agent.memory import build_model_context, compact
from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.tools.tool_registry import REGISTRY


class ExecutionContractTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.database = Path(self.directory.name) / "execution.sqlite"
        self.store = SessionStore(self.database)
        await self.store.initialize()
        await self.store.create_session(owner_id="demo-user", order_id="order-one", thread_id="thread-one")
        self.state = {"thread_id": "thread-one", "task_id": "task-one", "turn_id": "turn-one",
                      "execution_budget": {}, "private_operations": {}, "planning_query": "我要申请退款"}

    async def asyncTearDown(self):
        await self.store.close()
        self.directory.cleanup()

    async def test_storefront_capability_stops_case_writes_before_dispatch(self):
        async def unexpected(path, body):
            self.fail("只读订单会话派发了写工具")
        token = order_lookup_only.set(True)
        try:
            for name in ("refund_preview", "submit_refund", "create_ticket", "cancel_refund"):
                result, _, _ = await execute(REGISTRY.get(name), {}, state=self.state, call=unexpected, store=self.store)
                self.assertEqual(result["error"], "operation_blocked")
            self.assertFalse(await self.store.list_operations("thread-one"))
        finally:
            order_lookup_only.reset(token)

    async def test_ticket_uses_real_store_group_and_commits_intent_before_dispatch(self):
        payload = {"user_id": "demo-user", "order_id": "order-one", "idempotency_key": "ticket-original-key"}
        calls = []

        async def call(path, body):
            calls.append((path, body))
            observer = SessionStore(self.database)
            await observer.initialize()
            try:
                records = await observer.get_unresolved("thread-one", group="ticket")
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["status"], "IN_FLIGHT")
                self.assertEqual(records[0]["payload"], payload)
                self.assertEqual(records[0]["idempotency_key"], "ticket-original-key")
            finally:
                await observer.close()
            return {"ok": True, "ticket_id": "TK-synthetic"}

        state = {**self.state, "planning_query": "请转人工"}
        result, updates, _ = await execute(REGISTRY.get("create_ticket"), payload, state=state,
                                            call=call, store=self.store)
        self.assertTrue(result["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(await self.store.get_unresolved("thread-one"), [])
        self.assertEqual(updates["execution_budget"]["tool_calls"], 1)
        # Replaying the same logical operation reads the durable result, not Java.
        replay, _, _ = await execute(REGISTRY.get("create_ticket"), payload, state=state,
                                      call=call, store=self.store)
        self.assertEqual(replay, result)
        self.assertEqual(len(calls), 1)

    async def test_408_and_429_writes_remain_unknown_and_block_new_operation_keys(self):
        for status in (408, 429):
            with self.subTest(status=status):
                thread = f"unknown-{status}"
                await self.store.create_session(owner_id="demo-user", order_id="order-one", thread_id=thread)
                state = {**self.state, "thread_id": thread}
                payload = {"preview_token": "synthetic-private-preview", "idempotency_key": f"original-{status}"}
                calls = []

                async def call(path, body):
                    calls.append(body)
                    request = httpx.Request("POST", "http://java.invalid" + path)
                    response = httpx.Response(status, json={"ok": False, "detail": "transport_failure"}, request=request)
                    raise httpx.HTTPStatusError("synthetic failure", request=request, response=response)

                result, _, _ = await execute(REGISTRY.get("submit_refund"), payload, state=state,
                                               call=call, store=self.store)
                self.assertTrue(result["outcome_unknown"])
                records = await self.store.get_unresolved(thread, group="refund")
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["status"], "UNKNOWN")
                self.assertEqual(records[0]["payload"], payload)
                self.assertEqual(records[0]["idempotency_key"], payload["idempotency_key"])
                blocked, _, _ = await execute(REGISTRY.get("submit_refund"),
                    {**payload, "idempotency_key": "must-not-send-new-key"},
                    state={**state, "turn_id": "later-turn"}, call=call, store=self.store)
                self.assertEqual(blocked["error"], "operation_blocked")
                self.assertEqual(len(calls), 1)

    async def test_read_timeout_retries_once_and_persists_consumed_attempt_budget(self):
        calls = []

        async def call(path, payload):
            calls.append(path)
            if len(calls) == 1:
                raise httpx.ReadTimeout("synthetic read timeout")
            return {"ok": True, "order_id": "order-one", "paid_amount": 199}

        result, updates, events = await execute(REGISTRY.get("query_order"), {}, state=self.state, call=call)
        self.assertTrue(result["ok"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(updates["execution_budget"]["tool_calls"], 2)
        self.assertEqual([event["type"] for event in events], ["tool_retry"])
        exhausted, _, _ = await execute(REGISTRY.get("query_order"), {}, state={**self.state, **updates}, call=call)
        self.assertEqual(exhausted["error"], "execution_budget")
        self.assertEqual(len(calls), 2)

    async def test_permanent_read_4xx_is_not_retried(self):
        calls = []

        async def call(path, payload):
            calls.append(path)
            request = httpx.Request("POST", "http://java.invalid" + path)
            response = httpx.Response(403, json={"ok": False}, request=request)
            raise httpx.HTTPStatusError("synthetic refusal", request=request, response=response)

        result, updates, events = await execute(REGISTRY.get("query_order"), {}, state=self.state, call=call)
        self.assertEqual(result["error"], "business_rejected")
        self.assertFalse(result["outcome_unknown"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(updates["execution_budget"]["tool_calls"], 1)
        self.assertEqual(events, [])

    async def test_exhausted_deadline_does_not_dispatch_or_journal_a_new_write(self):
        calls = []

        async def call(path, payload):
            calls.append(path)
            return {"ok": True, "refund_id": "must-not-exist", "amount": 199}

        with execution_window(0):
            result, _, _ = await execute(REGISTRY.get("submit_refund"), {"idempotency_key": "never-sent"},
                                          state=self.state, call=call, store=self.store)
        self.assertEqual(result["error"], "execution_budget")
        self.assertEqual(calls, [])
        self.assertEqual(await self.store.get_unresolved("thread-one"), [])

    async def test_preview_reserves_a_submit_slot_and_cannot_start_in_last_slot(self):
        calls = []

        async def call(path, payload):
            calls.append(path)
            if path.endswith("/preview"):
                return {"ok": True, "eligible": True, "draft": {"preview_token": "synthetic-private", "amount": 199}}
            return {"ok": True, "refund_id": "RF-synthetic", "amount": 199}

        denied, _, _ = await execute(REGISTRY.get("refund_preview"), {},
            state={**self.state, "execution_budget": {"tool_calls": 7}}, call=call, store=self.store)
        self.assertEqual(denied["error"], "execution_budget")
        self.assertEqual(calls, [])
        preview, updates, _ = await execute(REGISTRY.get("refund_preview"), {},
            state={**self.state, "execution_budget": {"tool_calls": 6}}, call=call, store=self.store)
        self.assertTrue(preview["eligible"])
        submitted, final_updates, _ = await execute(REGISTRY.get("submit_refund"),
            {"preview_token": "synthetic-private", "idempotency_key": "refund-original-key"},
            state={**self.state, **updates}, call=call, store=self.store)
        self.assertTrue(submitted["ok"])
        self.assertEqual(final_updates["execution_budget"]["tool_calls"], 8)
        self.assertEqual(calls, ["/internal/tools/refunds/preview", "/internal/tools/refunds/submit"])

    async def test_deadline_expiring_during_journal_commit_is_not_an_unknown_write(self):
        calls = []

        async def call(path, payload):
            calls.append(path)
            return {"ok": True, "refund_id": "must-not-exist", "amount": 199}

        with patch("after_sales_agent.tools.execution.remaining_seconds", side_effect=[1, 0]):
            result, _, _ = await execute(REGISTRY.get("submit_refund"), {"idempotency_key": "never-dispatched"},
                                          state=self.state, call=call, store=self.store)
        self.assertEqual(result["error"], "execution_budget")
        self.assertFalse(result["outcome_unknown"])
        self.assertEqual(calls, [])
        self.assertEqual(await self.store.get_unresolved("thread-one"), [])
        receipts = await self.store.list_operations("thread-one")
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["status"], "REJECTED")

    async def test_another_authorized_write_cannot_spend_pending_refund_submit_slot(self):
        calls = []

        async def call(path, payload):
            calls.append(path)
            if path.endswith("/preview"):
                return {"ok": True, "eligible": True, "draft": {"preview_token": "synthetic-private", "amount": 199}}
            if path.endswith("/tickets"):
                return {"ok": True, "ticket_id": "TK-synthetic"}
            return {"ok": True, "refund_id": "RF-synthetic", "amount": 199}

        preview, updates, _ = await execute(REGISTRY.get("refund_preview"), {},
            state={**self.state, "execution_budget": {"tool_calls": 6}}, call=call, store=self.store)
        self.assertTrue(preview["eligible"])
        # The graph sets pending_approval after an eligible preview, before any
        # remaining authorized tool such as a human-handoff ticket is processed.
        state = {**self.state, **updates, "pending_approval": True, "refund_draft": preview["draft"],
                 "planning_query": "我要申请退款，请转人工"}
        _, ticket_updates, _ = await execute(REGISTRY.get("create_ticket"), {"idempotency_key": "ticket-original-key"},
            state=state, call=call, store=self.store)
        submitted, _, _ = await execute(REGISTRY.get("submit_refund"),
            {"preview_token": "synthetic-private", "idempotency_key": "refund-original-key"},
            state={**state, **ticket_updates}, call=call, store=self.store)
        self.assertTrue(submitted["ok"], "a successfully offered HITL must retain its reserved submit allowance")
        self.assertEqual(calls.count("/internal/tools/refunds/submit"), 1)


class MemoryContractTest(unittest.TestCase):
    def round(self, number: int, *, final=True):
        call_id = f"call-{number}"
        return [HumanMessage(content=f"用户目标{number}"),
                AIMessage(content="", tool_calls=[{"name": "query_order", "args": {}, "id": call_id}]),
                ToolMessage(name="query_order", tool_call_id=call_id,
                            content=json.dumps({"ok": True, "refund_id": f"RF-{number}"})),
                *([AIMessage(content=f"答复{number}")] if final else [])]

    def assert_tool_pairs(self, messages):
        call_ids = {call["id"] for message in messages if isinstance(message, AIMessage)
                    for call in message.tool_calls}
        result_ids = {message.tool_call_id for message in messages if isinstance(message, ToolMessage)}
        self.assertEqual(call_ids, result_ids)

    def test_compaction_preserves_recent_complete_rounds_and_current_tool_pairs(self):
        messages = [item for index in range(10) for item in self.round(index, final=index != 9)]
        kept, summary = compact(messages, recent_turns=2)
        self.assertEqual([item.content for item in kept if isinstance(item, HumanMessage)], ["用户目标8", "用户目标9"])
        self.assert_tool_pairs(kept)
        self.assertIn({"type": "refund_id", "id": "RF-0"}, summary["observed_action_ids"])
        self.assertIn("不代表当前事实", summary["scope"])
        self.assertEqual(len(messages), 39, "model compaction must not mutate durable/public history input")

    def test_private_payload_and_credential_values_never_enter_model_or_summary(self):
        token, key = "synthetic-preview-credential", "synthetic-original-operation-key"
        messages = [HumanMessage(content="帮我退款"),
            AIMessage(content="", tool_calls=[{"name": "submit_refund", "id": "private-call", "args": {
                "preview_token": token, "idempotency_key": key, "notes": token,
                "payload": {"request_snapshot": {"preview_token": token}}}}]),
            ToolMessage(name="submit_refund", tool_call_id="private-call", content=json.dumps({
                "ok": True, "refund_id": "RF-public", "preview_token": token,
                "private_operations": {"payload": {"idempotency_key": key}}})),
            AIMessage(content=f"合成答复 {token} {key}"), HumanMessage(content="请继续查询")]
        kept, summary = compact(messages, recent_turns=1)
        context = build_model_context("受控系统提示 " + token, messages,
            private_secrets=(token, key), summary=summary)
        encoded = json.dumps([item.model_dump() for item in context], ensure_ascii=False)
        for private in (token, key, "preview_token", "idempotency_key", "private_operations", "request_snapshot"):
            self.assertNotIn(private, encoded)
            self.assertNotIn(private, json.dumps(summary, ensure_ascii=False))
        self.assertEqual([item.content for item in kept], ["请继续查询"])
        self.assert_tool_pairs(context)

    def test_oversized_current_round_is_rejected_instead_of_severing_tool_pair(self):
        current = [HumanMessage(content="当前必要信息" * 200),
                   AIMessage(content="", tool_calls=[{"name": "query_order", "args": {}, "id": "current-call"}]),
                   ToolMessage(content=json.dumps({"ok": True, "details": "必要事实" * 200}),
                               name="query_order", tool_call_id="current-call")]
        with self.assertRaisesRegex(ValueError, "context_budget_exceeded"):
            build_model_context("必须保留的约束", current, input_budget=200)
        self.assert_tool_pairs(current)


if __name__ == "__main__":
    unittest.main()
