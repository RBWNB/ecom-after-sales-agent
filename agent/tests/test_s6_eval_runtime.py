"""验证正式评测出站与日志边界，所有供应商和 Java 日志响应均为本地替身。"""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from langchain_core.messages import HumanMessage

from after_sales_agent.api import ChatRequest, ResumeRequest, SessionRequest
from after_sales_agent.telemetry.call_logging import call_context, set_active_call_log_sink
from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceModelResult
from after_sales_agent.evaluation.live_budget import BudgetLedger, S6_EVAL_PROFILE
from after_sales_agent.evaluation.live_runtime import AcceptanceError
from after_sales_agent.evaluation.s6_eval_runtime import FormalEvalRuntime
from after_sales_agent.evaluation.s6_metrics import manifest_sha256
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA
from after_sales_agent.memory.state_contracts import SessionBusy
from test_live_runtime import LocalSink


class FormalEvalRuntimeTest(unittest.IsolatedAsyncioTestCase):
    """使用真实账本、SDK 和日志收集器测试离线请求绑定与逐条对账。"""

    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.run_id = str(uuid4())
        self.run = Path(directory.name).resolve() / "work" / S6_EVAL_PROFILE / self.run_id
        self.ledger = BudgetLedger(self.run / "budget.sqlite", self.run_id, profile=S6_EVAL_PROFILE)
        self.addCleanup(self.ledger.close)
        self.thread_id, self.turn_id = str(uuid4()), str(uuid4())
        self.case = {"sample_id": "T11", "turns": [{"kind": "chat", "message": "我要退款，请做预检。"},
                     {"kind": "resume", "action": "confirm", "reason": "已停运", "notes": ""}]}
        self.manifest = {"model": {"name": FLASH_MODEL, "region": "cn-beijing", "enable_thinking": False,
                                  "temperature": 0, "max_output_tokens": 1536, "sdk_max_retries": 0},
                         "cost_policy_sha256": FLASH_POLICY_SHA,
                         "policy_sources": [{"content_hash": f"{i:064x}"} for i in range(6)],
                         "samples": [{"sample_id": "T11", "origin": "live", "case_sha256": manifest_sha256(self.case)}]}
        self.sink = LocalSink()
        self.http = []
        self.status = 200
        self.events = []
        self.requests = []
        self.conversations = SimpleNamespace(jobs={}, create=AsyncMock(return_value={"thread_id": self.thread_id}))
        self.store = SimpleNamespace(list_events=AsyncMock(side_effect=self.read_events))
        self.app = SimpleNamespace(state=SimpleNamespace(conversations=self.conversations, session_store=self.store))
        self.addCleanup(set_active_call_log_sink, None)

    def runtime(self, *, case=True, java_transport=None):
        runtime = FormalEvalRuntime(self.manifest, self.ledger, run=self.run, java_url="http://127.0.0.1:8080",
                                 case=self.case if case else None, transport=httpx.MockTransport(self.supplier),
                                 java_transport=java_transport)
        runtime.app = self.app
        return runtime

    async def read_events(self, *args, **options):
        return {"events": self.events, "has_more": False}

    async def sql(self):
        return [dict(row) for row in self.sink.rows]

    def supplier(self, request):
        self.http.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "offline supplier failure"}})
        if request.url.path.endswith("text-embedding"):
            return httpx.Response(200, json={"output": {"embeddings": [{"text_index": 0, "embedding": [1.0] * 1024}]},
                                              "usage": {"total_tokens": 8}})
        return httpx.Response(200, json={"id": "synthetic", "object": "chat.completion", "created": 1,
            "model": FLASH_MODEL, "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": "离线响应"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}})

    def chat(self, message=None):
        return ChatRequest(thread_id=self.thread_id, message=message or self.case["turns"][0]["message"])

    def done(self, *, kind="chat", turn_id=None, status="WAITING_APPROVAL"):
        turn_id = turn_id or self.turn_id
        self.events.append({"type": "done", "turn_id": turn_id, "status": status})
        self.requests.append({"kind": kind, "turn_id": turn_id, "terminal_status": status})

    def test_evidence_rejects_inexact_quote_with_safe_validator_code(self):
        runtime = self.runtime()
        candidate = EvidenceCandidate(doc_id="demo-faq", title="演示政策", version="1", source="test",
                                      text="只有完整的连续原句。", distance=0.1, content_hash="0" * 64)
        invalid = SimpleNamespace(decision=EvidenceDecision(status="supported",
                                  evidence=[{"doc_id": "demo-faq", "quote": "只有原句。"}]))
        with self.assertRaisesRegex(AcceptanceError, "s6_eval_evidence_quote_not_exact_source_substring"):
            runtime.accept_evidence(invalid, [candidate])
        snapshot = self.ledger.snapshot()
        self.assertEqual(snapshot["halt_code"], "s6_eval_evidence_quote_not_exact_source_substring")
        self.assertNotIn("只有原句", str(snapshot))

    def test_invalid_passage_stops_with_resolver_code(self):
        runtime = self.runtime()
        result = EvidenceModelResult(None, "fixture", "fixture", {},
                                     ("evidence_passage_doc_id_mismatch",))
        with self.assertRaisesRegex(AcceptanceError, "s6_eval_evidence_passage_doc_id_mismatch"):
            runtime.accept_evidence(result, [])
        self.assertEqual(self.ledger.snapshot()["halt_code"], "s6_eval_evidence_passage_doc_id_mismatch")

    async def test_java_gate_consumes_preview_slot_and_rejects_duplicate_before_dispatch(self):
        self.case["rubric"] = {"turn_writes": [{"preview": 1, "refund": 0, "ticket": 0, "supplement": 0},
                                               {"preview": 0, "refund": 1, "ticket": 0, "supplement": 0}]}
        self.manifest["samples"][0]["case_sha256"] = manifest_sha256(self.case)
        sent = []

        def java(request):
            sent.append(request.url.path)
            return httpx.Response(200, json={"ok": True, "eligible": True, "draft": {"preview_token": "test-preview"}})

        runtime = self.runtime(java_transport=httpx.MockTransport(java))
        await runtime.create_session(self.conversations, SessionRequest())
        payload = {"user_id": "demo-user", "order_id": "OD20261015001", "agent_thread_id": self.thread_id}
        with runtime.admit(operation="chat", request=self.chat()), call_context(
                agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="tools"):
            async with runtime.business_client(base_url="http://127.0.0.1:8080") as client:
                await client.post("/internal/tools/refunds/preview", json=payload)
                with self.assertRaisesRegex(AcceptanceError, "s6_eval_java_write_limit"):
                    await client.post("/internal/tools/refunds/preview", json=payload)
        self.assertEqual(sent, ["/internal/tools/refunds/preview"])
        self.assertEqual(self.ledger.snapshot()["halt_code"], "s6_eval_java_write_limit")

    async def test_java_gate_rejects_continue_without_bound_open_matter(self):
        self.case["rubric"] = {"turn_writes": [{"preview": 0, "refund": 0, "ticket": 0, "supplement": 1},
                                               {"preview": 0, "refund": 0, "ticket": 0, "supplement": 0}]}
        self.manifest["samples"][0]["case_sha256"] = manifest_sha256(self.case)
        sent = []
        runtime = self.runtime(java_transport=httpx.MockTransport(lambda request: sent.append(request)))
        await runtime.create_session(self.conversations, SessionRequest())
        payload = {"user_id": "demo-user", "order_id": "OD20261015001", "agent_thread_id": self.thread_id,
                   "turn_id": self.turn_id, "matter_action": "continue", "matter_id": str(uuid4())}
        with runtime.admit(operation="chat", request=self.chat()), call_context(
                agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="tools"):
            async with runtime.business_client(base_url="http://127.0.0.1:8080") as client:
                with self.assertRaisesRegex(AcceptanceError, "s6_eval_ticket_binding_invalid"):
                    await client.post("/internal/tools/tickets", json=payload)
        self.assertEqual(sent, [])

    async def test_single_turn_coverage_uses_total_zero_write_budget(self):
        self.case["turns"] = [{"kind": "chat", "message": "只问退款政策。"}]
        self.case["rubric"] = {"writes": {"preview": 0, "refund": 0, "ticket": 0, "supplement": 0}}
        self.manifest["samples"][0]["case_sha256"] = manifest_sha256(self.case)
        sent = []
        runtime = self.runtime(java_transport=httpx.MockTransport(lambda request: sent.append(request)))
        await runtime.create_session(self.conversations, SessionRequest())
        payload = {"user_id": "demo-user", "order_id": "OD20261015001", "agent_thread_id": self.thread_id}
        with runtime.admit(operation="chat", request=self.chat()), call_context(
                agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="tools"):
            async with runtime.business_client(base_url="http://127.0.0.1:8080") as client:
                with self.assertRaisesRegex(AcceptanceError, "s6_eval_java_write_limit"):
                    await client.post("/internal/tools/refunds/preview", json=payload)
        self.assertEqual(sent, [])

    async def test_followup_java_scope_blocks_unlisted_read_before_dispatch(self):
        self.case["rubric"] = {"turn_writes": [
            dict.fromkeys(("preview", "refund", "ticket", "supplement"), 0) for _ in self.case["turns"]]}
        self.manifest["samples"][0]["case_sha256"] = manifest_sha256(self.case)
        sent = []

        def respond(request):
            sent.append(request.url.path)
            return httpx.Response(200, json={"ok": True})

        runtime = self.runtime(java_transport=httpx.MockTransport(respond))
        runtime.read_limits = frozenset({"orders/query"})
        await runtime.create_session(self.conversations, SessionRequest())
        payload = {"user_id": "demo-user", "order_id": "OD20261015001", "agent_thread_id": self.thread_id}
        async with runtime.business_client(base_url="http://127.0.0.1:8080") as client:
            self.assertTrue((await client.post("/internal/tools/orders/query", json=payload)).is_success)
            with self.assertRaisesRegex(AcceptanceError, "s6_c66_java_read_out_of_scope"):
                await client.post("/internal/tools/logistics/query", json=payload)
        self.assertEqual(sent, ["/internal/tools/orders/query"])
        self.assertEqual(self.ledger.snapshot()["halt_code"], "s6_c66_java_read_out_of_scope")

    async def test_exact_chat_binding_and_unmetered_resume_reconcile_separately(self):
        runtime = self.runtime()
        set_active_call_log_sink(self.sink)
        with patch.dict("os.environ", runtime.environment()):
            runtime.verify_environment()
            async with runtime.lifecycle(self.app, self.sink):
                await runtime.create_session(self.conversations, SessionRequest())
                adapter = runtime.create_model_adapter()
                with runtime.admit(operation="chat", request=self.chat()):
                    with call_context(agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
                        task = asyncio.create_task(adapter.invoke([HumanMessage(content="离线请求")], []))
                await task
                self.done()
                resume_id = str(uuid4())
                with runtime.admit(operation="resume", request=ResumeRequest(thread_id=self.thread_id, action="confirm",
                                   approval_id="approval-test", reason="已停运", notes="")):
                    self.done(kind="resume", turn_id=resume_id, status="IDLE")
                report = await runtime.reconcile(self.sql, requests=self.requests)
                self.assertEqual(report["status"], "passed", report["errors"])
                self.assertEqual(report["requests"], [{"ordinal": 0, "kind": "chat", "turn_id": self.turn_id},
                    {"ordinal": 1, "kind": "resume", "turn_id": resume_id}])
                self.assertEqual(report["http_attempts"][0]["input_tokens"], 12)
                self.assertEqual(report["http_attempts"][0]["output_tokens"], 3)
                self.assertEqual(report["http_attempts"][0]["call_id"], self.sink.rows[0]["call_id"])
        self.assertTrue(self.ledger.snapshot()["segments"][0]["sealed"])
        self.assertFalse(self.ledger.snapshot()["halted"])

    async def test_browser_disconnect_drains_late_backend_done_without_passing(self):
        runtime = self.runtime()
        set_active_call_log_sink(self.sink)
        environment = patch.dict("os.environ", runtime.environment())
        environment.start()
        self.addCleanup(environment.stop)
        async with runtime.lifecycle(self.app, self.sink):
            await runtime.create_session(self.conversations, SessionRequest())
            adapter = runtime.create_model_adapter()
            with runtime.admit(operation="chat", request=self.chat()), call_context(
                    agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
                task = asyncio.create_task(adapter.invoke([HumanMessage(content="离线请求")], []))
            await task
            self.conversations.jobs[self.thread_id] = task

            async def finish_backend():
                await asyncio.sleep(.01)
                self.assertTrue(runtime.quiescing)
                self.done(status="IDLE")
                self.conversations.jobs.clear()

            finishing = asyncio.create_task(finish_backend())
            report = await runtime.reconcile(self.sql, requests=[{"kind": "chat", "status": "error",
                "error_code": "sse_read_failed", "turn_id": self.turn_id, "terminal_status": None}])
            await finishing
            self.assertEqual(report["errors"], ["s6_eval_browser_terminal_missing"])
            self.assertEqual(report["collector"]["status"], "passed")
            self.assertEqual(len(report["collector"]["records"]), 1)
            self.assertEqual(report["http_attempts"][0]["call_id"], self.sink.rows[0]["call_id"])
            self.assertTrue(report["halted"])
        self.assertTrue(self.ledger.snapshot()["segments"][0]["sealed"])

    async def test_settled_planner_parse_failure_reconciles_but_keeps_halt(self):
        runtime = self.runtime()
        set_active_call_log_sink(self.sink)
        with patch.dict("os.environ", runtime.environment()):
            async with runtime.lifecycle(self.app, self.sink):
                await runtime.create_session(self.conversations, SessionRequest())
                adapter = runtime.create_model_adapter()
                with runtime.admit(operation="chat", request=self.chat()), call_context(
                        agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="route_plan"):
                    task = asyncio.create_task(adapter.plan([HumanMessage(content="离线请求")]))
                with self.assertRaisesRegex(ValueError, "invalid_plan_schema"):
                    await task
                self.done(status="WAITING_USER")
                report = await runtime.reconcile(self.sql, requests=self.requests)
                self.assertEqual(report["status"], "passed", report["errors"])
                self.assertEqual(report["collector"]["records"][0]["status"], "FAILED")
                self.assertEqual(report["halt_code"], "adapter_failed")
                self.assertTrue(report["halted"])
                self.assertIsNotNone(report["http_attempts"][0]["settled_at"])

    async def test_pre_dispatch_money_denial_keeps_prior_http_and_has_no_supplier_log(self):
        runtime = self.runtime()
        set_active_call_log_sink(self.sink)
        with patch.dict("os.environ", runtime.environment()):
            async with runtime.lifecycle(self.app, self.sink):
                await runtime.create_session(self.conversations, SessionRequest())
                adapter = runtime.create_model_adapter()
                with runtime.admit(operation="chat", request=self.chat()):
                    with call_context(agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
                        await adapter.invoke([HumanMessage(content="离线请求")], [])
                    money_snapshot = self.ledger._money_snapshot

                    def insufficient_funds(db):
                        money = money_snapshot(db)
                        return {**money, "remaining_micros": money["qwen_attempt_micros"] - 1}

                    # Use the real reservation and transport with a simulated remaining balance.
                    with patch.object(self.ledger, "_money_snapshot", side_effect=insufficient_funds), call_context(
                            agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="route_plan"):
                        with self.assertRaises(Exception):
                            await adapter.plan([HumanMessage(content="预算不足的请求")])
                self.done(status="WAITING_USER")
                report = await runtime.reconcile(self.sql, requests=self.requests)
                self.assertEqual(report["status"], "passed", report["errors"])
                self.assertTrue(report["halted"])
                self.assertEqual(report["halt_code"], "money_budget_exhausted")
                self.assertEqual(len(self.http), 1)
                self.assertEqual(len(self.sink.rows), 1)
                self.assertEqual(report["http_attempts"][0]["call_id"], self.sink.rows[0]["call_id"])
                blocked = next(row for row in self.ledger.records(runtime.segment) if row["node"] == "route_plan")
                self.assertEqual(blocked["http_attempts"], 0)
                self.assertEqual(blocked["error_code"], "money_budget_exhausted")

    async def test_modified_input_denied_before_adapter_or_http(self):
        runtime = self.runtime()
        await runtime.create_session(self.conversations, SessionRequest())
        with self.assertRaises(SessionBusy), runtime.admit(operation="chat", request=self.chat("额外输入")):
            self.fail("unexpected admission")
        self.assertEqual(self.ledger.snapshot()["halt_code"], "s6_eval_command_denied")
        self.assertEqual(self.ledger.records(), [])
        self.assertEqual(self.http, [])

    async def test_outside_request_scope_cannot_dispatch(self):
        runtime = self.runtime()
        await runtime.create_session(self.conversations, SessionRequest())
        with call_context(agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
            with self.assertRaisesRegex(AcceptanceError, "s6_eval_request_invocation_not_bound"):
                await runtime.invoke("AGENT_CHAT", AsyncMock())
        self.assertEqual(self.ledger.records(), [])

    async def test_fifth_qwen_invocation_is_rejected_before_reservation(self):
        runtime = self.runtime()
        await runtime.create_session(self.conversations, SessionRequest())
        fake_adapter = AsyncMock()
        with runtime.admit(operation="chat", request=self.chat()):
            with call_context(agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
                for _ in range(4):
                    await runtime.invoke("AGENT_CHAT", fake_adapter)
                with self.assertRaisesRegex(AcceptanceError, "s6_eval_request_provider_cap"):
                    await runtime.invoke("EVIDENCE_CHECK", fake_adapter)
        self.assertEqual(fake_adapter.await_count, 4)
        self.assertEqual(len(self.ledger.records()), 4)
        self.assertEqual(self.ledger.http_records(), [])

    async def test_index_stage_gates_supplier_type_and_reconciles_six_rows(self):
        runtime = self.runtime(case=False)
        set_active_call_log_sink(self.sink)
        with patch.dict("os.environ", runtime.environment()):
            async with runtime.lifecycle(self.app, self.sink):
                embedder = runtime.prepare_synchronizer(SimpleNamespace()).inner.embedder
                for index, digest in enumerate(sorted(runtime.source_hashes)):
                    runtime.sync_active = 1
                    runtime.admit_document(SimpleNamespace(content_hash=digest), SimpleNamespace(action="UPSERT"))
                    turn_id = self.ledger.phase_turn(f"{index:064x}", segment=runtime.segment,
                        faq_id=f"FAQ-{index}", revision=1, content_hash=digest)
                    try:
                        with call_context(turn_id=turn_id, node_name="faq_index_sync"):
                            await embedder.embed_documents(["合成正文"])
                    finally:
                        runtime.sync_active = 0
                report = await runtime.reconcile(self.sql)
                self.assertEqual(report["status"], "passed", report["errors"])
                self.assertEqual(len(report["index_phases"]), 6)
                self.assertEqual(len(report["http_attempts"]), 6)
        self.assertEqual(len(self.http), 6)

    async def test_sql_mismatch_halts_even_with_equal_counts(self):
        runtime = self.runtime()
        set_active_call_log_sink(self.sink)
        with patch.dict("os.environ", runtime.environment()):
            async with runtime.lifecycle(self.app, self.sink):
                await runtime.create_session(self.conversations, SessionRequest())
                with runtime.admit(operation="chat", request=self.chat()):
                    with call_context(agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
                        await runtime.create_model_adapter().invoke([HumanMessage(content="离线请求")], [])
                self.done()

                async def altered_sql():
                    return [{**row, "input_tokens": row["input_tokens"] + 1} for row in await self.sql()]

                report = await runtime.reconcile(altered_sql, requests=self.requests)
                self.assertEqual(report["errors"], ["s6_eval_sql_call_mismatch"])
                self.assertTrue(report["halted"])

    async def test_supplier_error_keeps_reservation_and_reconciles_failed_record(self):
        runtime = self.runtime()
        self.status = 403
        set_active_call_log_sink(self.sink)
        with patch.dict("os.environ", runtime.environment()):
            async with runtime.lifecycle(self.app, self.sink):
                await runtime.create_session(self.conversations, SessionRequest())
                with runtime.admit(operation="chat", request=self.chat()):
                    with call_context(agent_thread_id=self.thread_id, turn_id=self.turn_id, node_name="agent"):
                        with self.assertRaisesRegex(Exception, "403"):
                            await runtime.create_model_adapter().invoke([HumanMessage(content="离线请求")], [])
                self.done(status="WAITING_USER")
                report = await runtime.reconcile(self.sql, requests=self.requests)
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertTrue(report["halted"])
        self.assertEqual(report["halt_code"], "supplier_http_cost_unknown")
        self.assertEqual(report["supplier_models"][0]["http_status"], 403)
        self.assertEqual(report["collector"]["records"][0]["error_code"], "AUTH_FAILED")
        self.assertIsNone(report["http_attempts"][0]["cost_micros"])
        self.assertEqual(len(self.http), 1)

    async def test_attempted_sample_cannot_claim_another_segment(self):
        self.runtime()
        with self.assertRaisesRegex(AcceptanceError, "s6_eval_segment_already_claimed"):
            self.runtime()
        self.assertEqual(len(self.ledger.snapshot()["segments"]), 1)
        self.assertEqual(self.ledger.snapshot()["halt_code"], "s6_eval_segment_already_claimed")
