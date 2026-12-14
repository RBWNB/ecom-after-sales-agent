"""真实适配器与SDK走本地MockTransport，证明预算接线而非真实模型能力。"""
from __future__ import annotations

import json
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import uuid

import httpx
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.telemetry.call_logging import AICallLogSink, call_context, set_active_call_log_sink
from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger
from after_sales_agent.evaluation.live_config import make_manifest
from after_sales_agent.evaluation.live_cost import COST_POLICY, policy_digest
from after_sales_agent.evaluation.live_evidence import EvidenceError
from after_sales_agent.evaluation.live_runtime import AcceptanceError, AcceptanceRuntime, SupplierTransport, validate_scene_evidence


def ticket_snapshot(thread_id, turn_id):
    """构造仅用于离线验证的工单checkpoint替身，不证明真实业务或模型效果。"""
    from after_sales_agent.graph import deterministic_answer
    receipt = {"ok": True, "ticket_id": "TK-OFFLINE-001", "status": "PENDING"}
    state = {"thread_id": thread_id, "turn_id": turn_id, "business_check_status": "completed",
             "task_status": "RUNNING", "tool_call_queue": [], "pending_approval": False,
             "messages": [HumanMessage(content="请创建模拟人工工单"),
                          ToolMessage(content=json.dumps(receipt), name="create_ticket", tool_call_id="offline-ticket")],
             "private_operations": {"offline-operation": {"status": "SUCCEEDED"}}}
    content = deterministic_answer(state)
    state.update(final_answer=content, events=[{"type": "assistant_message", "content": content}])
    state["messages"].append(AIMessage(content=content))
    return SimpleNamespace(values=state, config={"configurable": {
        "thread_id": thread_id, "checkpoint_id": str(uuid.uuid4())}}, tasks=(), next=())


class LocalSink(AICallLogSink):
    """测试专用同进程入库替身；保留真实publish/计数，绝不连接Java或外网。"""

    def __init__(self):
        super().__init__(enabled=True, java_api="http://127.0.0.1:1")
        self.rows = []

    async def flush(self, timeout_seconds=30):
        while not self._queue.empty():
            item = self._queue.get_nowait()
            self.rows.append(item)
            self._accepted += 1
            self._delivered_by_turn[item["turn_id"]] += 1
            self._queue.task_done()
        return self.snapshot()

    async def reconcile_turn(self, turn_id, timeout_seconds=0):
        await self.flush()
        count = sum(item["turn_id"] == turn_id for item in self.rows)
        return {"turn_id": turn_id, "expected": self._expected_by_turn[turn_id],
                "delivered": self._delivered_by_turn[turn_id], "database_count": count,
                "dropped": 0, "undelivered": 0, "reconciled": True}


class SceneReceiptEvidenceTest(unittest.TestCase):
    """离线合成证据仅验证验收门禁，不能替代真实checkpoint或供应商日志。"""

    def setUp(self):
        self.thread_id, self.turn_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.receipt = {"scene": "L7", "entered": True, "finished": True, "http_attempts": 1,
                        "call_id": str(uuid.uuid4()), "turn_id": self.turn_id, "kind": "AGENT_CHAT",
                        "node": "route_plan", "segment": str(uuid.uuid4())}
        self.record = {"call_id": self.receipt["call_id"], "turn_id": self.turn_id,
                       "agent_thread_id": self.thread_id, "call_type": "AGENT_CHAT",
                       "node_name": "route_plan", "status": "SUCCESS"}
        self.snapshot = ticket_snapshot(self.thread_id, self.turn_id)

    def validate(self, *, scene="L7", receipt=None, record=None, snapshot=None, **requirements):
        return validate_scene_evidence(scene, [receipt or self.receipt], [record or self.record],
            snapshots={self.thread_id: snapshot or self.snapshot}, **requirements)

    def test_code_receipt_proof_retains_actual_calls_and_exports_only_bound_metadata(self):
        report = self.validate()
        self.assertEqual(report["expected_invocations"], 1)
        self.assertEqual(report["records"], [self.record])
        proof = report["deterministic_receipt_proofs"][0]
        self.assertEqual(proof["route_plan_call_ids"], [self.receipt["call_id"]])
        self.assertEqual(proof["checkpoint_id"], self.snapshot.config["configurable"]["checkpoint_id"])
        self.assertNotIn(self.snapshot.values["final_answer"], json.dumps(report, ensure_ascii=False))

    def test_historical_receipt_model_claim_and_planner_only_cannot_prove_current_ticket(self):
        for kind in ("historical_receipt", "model_claim", "planner_only"):
            with self.subTest(kind=kind):
                snapshot = deepcopy(self.snapshot)
                if kind == "historical_receipt":
                    snapshot.values["messages"].insert(-1, HumanMessage(content="新一轮请求"))
                else:
                    snapshot.values["messages"] = [HumanMessage(content="请转人工"),
                        AIMessage(content=snapshot.values["final_answer"] if kind == "model_claim" else "")]
                with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                    self.validate(snapshot=snapshot)

    def test_checkpoint_thread_turn_and_successful_route_plan_must_match_actual_log(self):
        for kind in ("state_thread", "config_thread", "state_turn", "log_thread", "failed_plan", "replan_only"):
            with self.subTest(kind=kind):
                snapshot, record, receipt = deepcopy(self.snapshot), dict(self.record), dict(self.receipt)
                if kind == "state_thread":
                    snapshot.values["thread_id"] = str(uuid.uuid4())
                elif kind == "config_thread":
                    snapshot.config["configurable"]["thread_id"] = str(uuid.uuid4())
                elif kind == "state_turn":
                    snapshot.values["turn_id"] = str(uuid.uuid4())
                elif kind == "log_thread":
                    record["agent_thread_id"] = str(uuid.uuid4())
                elif kind == "failed_plan":
                    record["status"] = "FAILED"
                else:
                    record["node_name"] = receipt["node"] = "replan"
                with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                    self.validate(snapshot=snapshot, record=record, receipt=receipt)

    def test_pending_or_unknown_work_never_qualifies_as_deterministic_publication(self):
        changes = ({"business_check_status": "pending"}, {"tool_call_queue": [{"name": "create_ticket"}]},
                   {"pending_approval": True}, {"pending_question": {"prompt": "请确认"}},
                   {"task_status": "UNKNOWN"}, {"task_status": "WRITE_OUTCOME_UNKNOWN"},
                   {"private_operations": {"pending": {"status": "IN_FLIGHT"}}},
                   {"private_operations": {"unknown": {"status": "UNKNOWN"}}})
        for change in changes:
            with self.subTest(change=change):
                snapshot = deepcopy(self.snapshot)
                snapshot.values.update(change)
                with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                    self.validate(snapshot=snapshot)
        for pending in ("tasks", "next"):
            snapshot = deepcopy(self.snapshot)
            setattr(snapshot, pending, ("pending",))
            with self.subTest(pending=pending), self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                self.validate(snapshot=snapshot)

    def test_tool_unknown_or_any_published_answer_disagreement_is_rejected(self):
        for kind in ("tool_unknown", "final_answer", "last_ai", "assistant_event", "event_turn", "checkpoint_id"):
            with self.subTest(kind=kind):
                snapshot = deepcopy(self.snapshot)
                if kind == "tool_unknown":
                    snapshot.values["messages"][1] = ToolMessage(name="create_ticket", tool_call_id="offline-ticket",
                        content=json.dumps({"ok": True, "ticket_id": "TK-OFFLINE-001", "outcome_unknown": True}))
                elif kind == "final_answer":
                    snapshot.values["final_answer"] += "请在虚构入口查看"
                elif kind == "last_ai":
                    snapshot.values["messages"][-1] = AIMessage(content="不同答复")
                elif kind == "assistant_event":
                    snapshot.values["events"][-1]["content"] = "不同答复"
                elif kind == "event_turn":
                    snapshot.values["events"][-1]["turn_id"] = str(uuid.uuid4())
                else:
                    snapshot.config["configurable"]["checkpoint_id"] = None
                with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                    self.validate(snapshot=snapshot)

    def test_code_receipt_cannot_replace_agent_model_evidence_for_other_scenes_or_types(self):
        for scene in ("L1", "L2", "L3", "L4", "L5", "L6"):
            with self.subTest(scene=scene), self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                self.validate(scene=scene, receipt={**self.receipt, "scene": scene})
        with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
            self.validate(required_types=("EVIDENCE_CHECK",))
        with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
            self.validate(min_nodes={"replan": 1})
        for node in ("agent", "route_plan"):
            with self.subTest(higher_minimum=node), self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
                self.validate(min_nodes={node: 2})
        with self.assertRaisesRegex(AcceptanceError, "scene_required_evidence_missing"):
            validate_scene_evidence("L7", [self.receipt], [self.record])

    def test_code_receipt_cannot_bypass_nonzero_dispatch_or_exact_call_identity(self):
        for kind in ("no_http", "wrong_id", "wrong_turn", "wrong_type", "wrong_node", "duplicate", "zero_calls"):
            with self.subTest(kind=kind):
                receipt, record = dict(self.receipt), dict(self.record)
                records, receipts = [record], [receipt]
                if kind == "no_http":
                    receipt["http_attempts"] = 0
                elif kind == "wrong_id":
                    record["call_id"] = str(uuid.uuid4())
                elif kind == "wrong_turn":
                    record["turn_id"] = str(uuid.uuid4())
                elif kind == "wrong_type":
                    record["call_type"] = "EVIDENCE_CHECK"
                elif kind == "wrong_node":
                    record["node_name"] = "agent"
                elif kind == "duplicate":
                    records.append(record)
                else:
                    receipts = records = []
                with self.assertRaises(AcceptanceError):
                    validate_scene_evidence("L7", receipts, records, snapshots={self.thread_id: self.snapshot})


class LiveRuntimeTest(unittest.IsolatedAsyncioTestCase):
    """隔离账本/真实异步SDK的接线测试，不使用Key或网络。"""

    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.manifest = make_manifest(self.root)
        self.manifest["approvals"]["approved_source_hashes"] = ["a" * 64, "b" * 64]
        # Deliberately keep offline artifacts outside the future real RUN path.
        self.manifest["paths"]["evidence_root"] = str(Path(self.manifest["runtime_root"]) / "evidence")
        self.ledger = BudgetLedger(Path(self.manifest["self_test_root"]) / "budget.sqlite", self.manifest["run_id"])
        self.requests = []
        self.fail_first = False

        def respond(request):
            self.requests.append(request)
            if self.fail_first and len(self.requests) == 1:
                return httpx.Response(429, json={"error": {"message": "offline-rate-limit", "type": "rate_limit"}},
                                      headers={"retry-after-ms": "1"})
            body = json.loads(request.content)
            if "embeddings" in str(request.url):
                return httpx.Response(200, json={"output": {"embeddings": [
                    {"text_index": 0, "embedding": [0.1] * 1024}]}, "usage": {"total_tokens": 3}})
            content = (json.dumps({"goal": "离线规划", "intent": "order", "steps": []}, ensure_ascii=False)
                       if body.get("response_format") else "离线SDK答复")
            return httpx.Response(200, json={"id": "chatcmpl-offline", "object": "chat.completion",
                "created": 1, "model": "qwen-plus", "choices": [{"index": 0, "message": {
                    "role": "assistant", "content": content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9}})

        self.runtime = AcceptanceRuntime(self.manifest, self.ledger, offline=True,
                                         transport=httpx.MockTransport(respond))
        self.sink = LocalSink()
        self.runtime.collector.attach(self.sink)
        set_active_call_log_sink(self.sink)
        self.environment = patch.dict(os.environ, {"DASHSCOPE_API_KEY": "offline-unusable-key",
            "QWEN_MODEL": "qwen-plus", "DASHSCOPE_BASE_URL": self.manifest["model"]["base_url"],
            "DASHSCOPE_EMBEDDING_URL": self.manifest["model"]["embedding_url"]}, clear=True)
        self.environment.start()

    async def asyncTearDown(self):
        self.environment.stop()
        set_active_call_log_sink(None)
        self.runtime.collector.detach()
        for client in self.runtime._clients:
            if not client.is_closed:
                await client.aclose()
        for client in self.runtime._sync_clients:
            client.close()
        self.ledger.close()
        self.directory.cleanup()

    async def test_real_async_sdk_retry_counts_two_http_attempts_and_one_adapter_log(self):
        self.fail_first = True
        self.ledger.begin_scene("L1", self.runtime.segment)
        adapter = self.runtime.create_model_adapter()
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            result = await adapter.invoke([HumanMessage(content="合成请求")], [])
        self.assertEqual(result.message.content, "离线SDK答复")
        self.assertEqual(len(self.requests), 2)
        receipt = self.ledger.records()[0]
        self.assertEqual(receipt["http_attempts"], 2)
        for request in self.requests:
            body = json.loads(request.content)
            self.assertEqual(body.get("max_tokens", body.get("max_completion_tokens")), 1536)
        report = await self.runtime.collector.checkpoint(scene="L1", required_types=["AGENT_CHAT"], min_nodes={"agent": 1})
        self.assertEqual(report["expected_invocations"], 1)
        self.assertEqual(self.sink.rows[0]["call_id"], receipt["call_id"])

    def enable_money(self):
        """只为离线替身请求启用真实金额门禁，不载入任何实际凭据。"""
        self.runtime.money_enabled = True
        self.ledger.configure_money(limit_micros=10_000_000,
            qwen_attempt_micros=COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=COST_POLICY["embedding_attempt_micros"],
            policy_sha256=policy_digest())

    async def test_sdk_success_settles_upper_cost_and_enforces_non_thinking(self):
        self.enable_money()
        self.ledger.begin_scene("L1", self.runtime.segment)
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            await self.runtime.create_model_adapter().invoke([HumanMessage(content="离线请求")], [])
        self.assertIs(json.loads(self.requests[0].content)["enable_thinking"], False)
        row = self.ledger.http_records()[0]
        self.assertEqual(row["reserved_micros"], 6_372_864)
        self.assertEqual(row["cost_micros"], 216)
        self.assertEqual(self.runtime.response_models[0]["response_model"], "qwen-plus")
        self.assertEqual(self.runtime.response_models[0]["call_id"], row["call_id"])
        self.assertEqual(self.ledger.snapshot()["money"]["committed_upper_micros"], 216)

    async def test_http_failure_keeps_full_reservation_and_blocks_sdk_retry(self):
        self.enable_money()
        self.fail_first = True
        self.ledger.begin_scene("L1", self.runtime.segment)
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            with self.assertRaises(Exception):
                await self.runtime.create_model_adapter().invoke([HumanMessage(content="离线限流")], [])
        self.assertEqual(len(self.requests), 1)
        self.assertIsNone(self.ledger.http_records()[0]["cost_micros"])
        snapshot = self.ledger.snapshot()
        self.assertTrue(snapshot["halted"])
        self.assertEqual(snapshot["money"]["committed_upper_micros"], 6_372_864)

    async def test_missing_usage_never_releases_reservation(self):
        self.enable_money()
        def missing_usage(request):
            self.requests.append(request)
            return httpx.Response(200, json={"model": "qwen-plus", "choices": []})
        self.runtime.transport = httpx.MockTransport(missing_usage)
        self.ledger.begin_scene("L1", self.runtime.segment)
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            with self.assertRaises(Exception):
                await self.runtime.create_model_adapter().invoke([HumanMessage(content="离线缺计量")], [])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.ledger.snapshot()["money"]["unsettled_reserved_micros"], 6_372_864)
        self.assertTrue(self.ledger.snapshot()["halted"])

    async def test_request_mode_drift_is_denied_before_http_and_money_reservation(self):
        self.enable_money()
        self.ledger.begin_scene("L1", self.runtime.segment)
        client = self.runtime._client(timeout=1)
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            with self.assertRaises(AcceptanceError):
                await self.runtime.invoke("AGENT_CHAT", lambda: client.post(self.runtime._endpoint(),
                    json={"model": "qwen-plus", "messages": [], "max_tokens": 1536, "enable_thinking": True}))
        self.assertEqual(self.requests, [])
        self.assertEqual(self.ledger.http_records(), [])
        self.assertEqual(self.ledger.snapshot()["money"]["committed_upper_micros"], 0)

    async def test_query_embedding_settles_input_upper_cost(self):
        self.enable_money()
        self.ledger.begin_scene("L1", self.runtime.segment)
        self.ledger.complete_scene("L1")  # Only fixture setup.
        self.ledger.begin_scene("L2", self.runtime.segment)
        retriever = self.runtime.prepare_retriever(SimpleNamespace())
        with call_context(turn_id=str(uuid.uuid4()), node_name="search_faq"):
            vector = await retriever.embedder.embed_query("离线合成问题")
        self.assertEqual(len(vector), 1024)
        self.assertEqual(self.ledger.http_records()[0]["reserved_micros"], 4096)
        self.assertEqual(self.ledger.http_records()[0]["cost_micros"], 2)
        self.assertIsNone(self.runtime.response_models[0]["response_model"])

    async def test_structured_planning_uses_the_same_gated_sdk_client(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        adapter = self.runtime.create_model_adapter()
        with call_context(turn_id=str(uuid.uuid4()), node_name="route_plan"):
            plan = await adapter.plan([HumanMessage(content="查订单")])
        self.assertEqual(plan.intent, "order")
        report = await self.runtime.collector.checkpoint(scene="L1", min_nodes={"route_plan": 1})
        self.assertTrue(report["nonzero_adapter_evidence"])

    async def test_l7_code_receipt_reads_bound_graph_without_fabricating_final_model_call(self):
        for scene in ("L1", "L2", "L3", "L4", "L5", "L6"):
            self.ledger.begin_scene(scene, self.runtime.segment)
            self.ledger.complete_scene(scene)  # Fixture advancement is not acceptance evidence.
        self.ledger.begin_scene("L7", self.runtime.segment)
        thread_id, turn_id = str(uuid.uuid4()), str(uuid.uuid4())
        with call_context(turn_id=turn_id, agent_thread_id=thread_id, node_name="route_plan"):
            await self.runtime.create_model_adapter().plan([HumanMessage(content="请创建模拟工单")])
        calls = []
        async def aget_state(config):
            calls.append(config)
            return ticket_snapshot(thread_id, turn_id)
        self.runtime.app = SimpleNamespace(state=SimpleNamespace(conversations=SimpleNamespace(
            jobs={}, graph=SimpleNamespace(aget_state=aget_state))))
        report = await self.runtime.complete_scene("L7")
        self.assertEqual(calls, [{"configurable": {"thread_id": thread_id}}])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(report["records"]), 1)
        self.assertEqual(report["records"][0]["node_name"], "route_plan")
        proof = report["deterministic_receipt_proofs"][0]
        self.assertEqual(proof["turn_id"], turn_id)
        self.assertEqual(proof["ticket_id"], "TK-OFFLINE-001")
        self.assertNotIn("content", proof)
        self.assertEqual(len(proof["answer_sha256"]), 64)

    async def test_scene_limit_rejects_before_sdk_or_network_and_creates_no_fake_log(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        adapter = self.runtime.create_model_adapter()
        for _ in range(3):
            with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
                await adapter.invoke([HumanMessage(content="合成请求")], [])
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            with self.assertRaises(BudgetError):
                await adapter.invoke([HumanMessage(content="不得派发")], [])
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.sink.snapshot()["expected"], 3)

    async def test_supplier_transport_blocks_unbound_or_wrong_endpoint_requests(self):
        client = self.runtime._client(timeout=1)
        with self.assertRaises(AcceptanceError):
            await client.post(self.runtime._endpoint(), json={})
        self.assertEqual(self.requests, [])
        with self.assertRaises(AcceptanceError):
            await client.post("https://example.invalid/chat", json={})
        self.assertTrue(self.ledger.snapshot()["halted"])
        self.assertEqual(self.requests, [])

    async def test_document_phase_and_query_use_real_embedding_adapters_and_distinct_call_ids(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        self.ledger.complete_scene("L1")  # Fixture setup, not an acceptance pass.
        self.ledger.begin_scene("L2", self.runtime.segment)
        source = SimpleNamespace(content_hash="a" * 64)
        inner = SimpleNamespace()
        async def current(request):
            return source
        async def sync(request):
            if not getattr(inner, "complete", False):
                await inner.embedder.embed_documents(["合成短文档"])
                inner.complete = True
            return {"ok": True}
        inner._current, inner.sync = current, sync
        synchronizer = self.runtime.prepare_synchronizer(inner)
        request = {"operation_id": "same-safe-operation", "faq_id": "FAQ-DEMO-002", "revision": 1,
                   "action": "UPSERT", "content_hash": "a" * 64, "index_fingerprint": self.manifest["index"]["fingerprint"]}
        await synchronizer.sync(request)
        await synchronizer.sync(request)
        retriever = self.runtime.prepare_retriever(SimpleNamespace())
        with call_context(turn_id=str(uuid.uuid4()), node_name="search_faq"):
            vector = await retriever.embedder.embed_query("合成查询")
        self.assertEqual(len(vector), 1024)
        self.assertEqual(len(self.requests), 2)
        report = await self.runtime.collector.checkpoint(scene="L2", required_types=["INDEX_EMBEDDING", "QUERY_EMBEDDING"])
        self.assertEqual(len({record["call_id"] for record in report["records"]}), 2)
        phases = self.ledger.phase_records(self.runtime.segment)
        self.assertEqual(len(phases), 1)
        self.assertEqual(report["records"][0]["turn_id"], phases[0]["turn_id"])

    async def test_runtime_fails_closed_without_explicit_approval_or_offline_transport(self):
        with self.assertRaises(ValueError):
            AcceptanceRuntime(self.manifest, self.ledger)
        with self.assertRaises(AcceptanceError):
            AcceptanceRuntime(self.manifest, self.ledger, offline=True)
        with self.assertRaises(AcceptanceError):
            self.runtime.verify_environment()
        self.assertEqual(self.requests, [])

    async def test_direct_runtime_cannot_hide_existing_inherited_budget(self):
        with patch.object(self.ledger, "snapshot", return_value={"carry_in": {
                "run_id": str(uuid.uuid4()), "sha256": "a" * 64}}):
            with self.assertRaisesRegex(AcceptanceError, "previous_budget_mismatch"):
                AcceptanceRuntime(self.manifest, self.ledger, offline=True,
                                  transport=httpx.MockTransport(lambda request: httpx.Response(200)))
        self.assertTrue(self.ledger.snapshot()["halted"])
        self.assertEqual(self.requests, [])

    async def test_missing_log_halts_next_scene_instead_of_treating_empty_sink_as_proof(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
            await self.runtime.invoke("AGENT_CHAT", lambda: self._empty_adapter())
        with self.assertRaises(EvidenceError):
            await self.runtime.complete_scene("L1")
        self.assertTrue(self.ledger.snapshot()["halted"])

    async def _empty_adapter(self):
        return None

    async def test_final_adapter_error_blocks_graph_level_followup_dispatch(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        async def fail():
            raise httpx.ConnectError("synthetic offline failure")
        with call_context(turn_id=str(uuid.uuid4()), node_name="route_plan"):
            with self.assertRaises(httpx.ConnectError):
                await self.runtime.invoke("AGENT_CHAT", fail)
            with self.assertRaises(BudgetError):
                await self.runtime.invoke("AGENT_CHAT", self._empty_adapter)
        self.assertTrue(self.ledger.snapshot()["halted"])
        self.assertEqual(len(self.ledger.records()), 1)

    async def test_authority_read_inflight_prevents_scene_close_or_restart(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        self.ledger.complete_scene("L1")
        self.ledger.begin_scene("L2", self.runtime.segment)
        entered, release = asyncio.Event(), asyncio.Event()
        async def current(request):
            entered.set()
            await release.wait()
            return SimpleNamespace(content_hash="a" * 64)
        async def sync(request):
            return {"ok": True}
        wrapper = self.runtime.prepare_synchronizer(SimpleNamespace(_current=current, sync=sync))
        task = asyncio.create_task(wrapper.sync({"operation_id": "pending", "faq_id": "FAQ-DEMO-002",
            "revision": 1, "action": "DELETE", "content_hash": "a" * 64,
            "index_fingerprint": self.manifest["index"]["fingerprint"]}))
        await entered.wait()
        with self.assertRaises(AcceptanceError):
            await self.runtime.complete_scene("L2")
        self.runtime.stopping = True
        release.set()
        with self.assertRaises(AcceptanceError):
            await task
        self.assertEqual(self.ledger.phase_records(), [])

    async def test_approved_hash_cannot_be_reused_for_a_third_source_id(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        self.ledger.complete_scene("L1")
        self.ledger.begin_scene("L2", self.runtime.segment)
        self.ledger.phase_turn("1" * 64, segment=self.runtime.segment, faq_id="FAQ-DEMO-002",
                               revision=1, content_hash="a" * 64)
        with self.assertRaises(BudgetError):
            self.ledger.phase_turn("2" * 64, segment=self.runtime.segment, faq_id="FAQ-COPY",
                                   revision=1, content_hash="a" * 64)
        self.assertTrue(self.ledger.snapshot()["halted"])

    async def test_actual_api_lifespan_binds_same_sink_and_uses_offline_paths(self):
        from after_sales_agent import api
        values = {"AGENT_MODEL_PROVIDER": "qwen", "QWEN_MODEL": "qwen-plus",
            "JAVA_BUSINESS_API": self.manifest["services"]["java_url"],
            "AGENT_CHECKPOINT_DB": self.runtime.execution_paths["checkpoint_db"],
            "FAQ_CHROMA_PATH": self.runtime.execution_paths["chroma"],
            "FAQ_COLLECTION_NAME": self.manifest["index"]["collection"],
            "FAQ_EMBEDDING_MODEL": "text-embedding-v4", "FAQ_EMBEDDING_DIMENSION": "1024",
            "AI_CALL_LOG_ENABLED": "true", "FAQ_INDEX_SYNC_ENABLED": "false"}
        @asynccontextmanager
        async def local_logging():
            yield self.sink
        api.app.state.acceptance_runtime = self.runtime
        try:
            with patch.dict(os.environ, values), patch.object(api, "active_call_logging_from_env", local_logging):
                async with api.lifespan(api.app):
                    self.assertIs(api.app.state.call_log_sink, self.sink)
                    self.assertEqual((await api.health())["model_provider"], "alibaba_model_studio")
                    self.assertEqual(self.requests, [])
            self.assertTrue(self.ledger.snapshot()["segments"][0]["sealed"])
            self.assertFalse(Path(self.manifest["runtime_root"]).exists())
        finally:
            del api.app.state.acceptance_runtime

    async def test_quiescing_and_admission_protect_java_waiting_jobs(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        with self.runtime.admit():
            with self.assertRaises(AcceptanceError):
                await self.runtime.complete_scene("L1")
        self.runtime.app = SimpleNamespace(state=SimpleNamespace(conversations=SimpleNamespace(jobs={"waiting": object()})))
        with self.assertRaises(AcceptanceError):
            await self.runtime.complete_scene("L1")
        self.runtime.app.state.conversations.jobs.clear()
        self.runtime.quiescing = True
        from after_sales_agent.memory.state_contracts import SessionBusy
        with self.assertRaises(SessionBusy):
            with self.runtime.admit():
                self.fail("a new command must not enter a checkpoint")

    async def test_full_scene_cannot_be_completed_with_zero_call_phase(self):
        self.ledger.begin_scene("L1", self.runtime.segment)
        with self.assertRaises(AcceptanceError):
            await self.runtime.complete_scene("L1", allow_zero=True)

    async def test_budget_stop_still_admits_original_hitl_cancel_but_not_new_chat(self):
        from after_sales_agent.memory.state_contracts import SessionBusy
        self.ledger.begin_scene("L1", self.runtime.segment)
        self.ledger.halt("supplier_failure")
        with self.runtime.admit(allow_cancel=True):
            self.assertEqual(self.runtime.admissions, 1)
        with self.assertRaises(SessionBusy):
            with self.runtime.admit():
                self.fail("a stopped run must reject new chat")

    async def test_l4_restart_aggregates_sealed_old_evidence_without_mixing_new_sink_counts(self):
        app = SimpleNamespace(state=SimpleNamespace(conversations=SimpleNamespace(jobs={})))
        for scene in ("L1", "L2", "L3"):
            self.ledger.begin_scene(scene, self.runtime.segment)
            self.ledger.complete_scene(scene)  # Advance fixture only, not a scenario result.
        self.ledger.begin_scene("L4", self.runtime.segment)
        first_segment = self.runtime.segment
        async with self.runtime.lifecycle(app, self.sink):
            adapter = self.runtime.create_model_adapter()
            with call_context(turn_id=str(uuid.uuid4()), node_name="route_plan"):
                await adapter.plan([HumanMessage(content="查订单")])
            retriever = self.runtime.prepare_retriever(SimpleNamespace())
            with call_context(turn_id=str(uuid.uuid4()), node_name="search_faq"):
                await retriever.embedder.embed_query("合成查询")
        second = AcceptanceRuntime(self.manifest, self.ledger, offline=True, transport=self.runtime.transport)
        next_sink = LocalSink()
        set_active_call_log_sink(next_sink)
        self.ledger.begin_scene("L4", second.segment)
        async with second.lifecycle(app, next_sink):
            with call_context(turn_id=str(uuid.uuid4()), node_name="agent"):
                await second.create_model_adapter().invoke([HumanMessage(content="合成确认后答复")], [])
            report = await second.complete_scene("L4")
            self.assertEqual(report["expected_invocations"], 3)
            self.assertEqual(set(report["segments"]), {first_segment, second.segment})
            self.assertEqual(report["snapshot"]["expected"], 1)
            self.assertEqual(report["turns"][0]["database_count"], 1)


if __name__ == "__main__":
    unittest.main()
