"""真实内存日志sink加HTTP替身的证据契约；无外网、供应商或业务数据库调用。"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

import httpx

from after_sales_agent.telemetry.call_logging import (
    AICallLogSink, CallTimer, call_context, get_call_context, set_active_call_log_sink,
)
from after_sales_agent.evaluation.live_evidence import EvidenceCollector, EvidenceError
from after_sales_agent.evaluation.live_budget import BudgetLedger


class TestLedger:
    """仅供证据核对用例的账本替身，不提供真正的调用预算或供应商许可。"""

    def __init__(self):
        self.items = []
        self.halts = []

    def records(self, segment=None):
        return [dict(item) for item in self.items if segment is None or item["segment"] == segment]

    def halt(self, code):
        self.halts.append(code)

    def add(self, segment, *, kind="AGENT_CHAT", scene="L1", node="route_plan", entered=True, finished=True, turn=None):
        item = {"invocation_id": str(uuid.uuid4()), "call_id": str(uuid.uuid4()),
                "turn_id": turn or str(uuid.uuid4()), "segment": segment, "scene": scene,
                "kind": kind, "node": node, "entered": entered, "finished": finished}
        self.items.append(item)
        return item


class TestJavaLogBackend:
    """只在MockTransport中存放合成调用元数据，模拟Java去重投递与轮次计数。"""

    def __init__(self):
        self.calls = {}
        self.count_offset = 0
        self.on_count = None

    def handle(self, request):
        if request.method == "POST":
            calls = json.loads(request.content)["calls"]
            accepted = sum(item["call_id"] not in self.calls for item in calls)
            self.calls.update({item["call_id"]: item for item in calls})
            return httpx.Response(200, json={"accepted": accepted, "duplicates": len(calls) - accepted})
        turn = request.url.params["turn_id"]
        if self.on_count is not None:
            callback, self.on_count = self.on_count, None
            callback()
        count = sum(item["turn_id"] == turn for item in self.calls.values()) + self.count_offset
        return httpx.Response(200, json={"turn_id": turn, "count": count})


class LiveEvidenceTest(unittest.IsolatedAsyncioTestCase):
    """用真正队列/批投递验证同sink关联、缺失证据、隐私与重启分段边界。"""

    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.backend = TestJavaLogBackend()
        original_client = httpx.AsyncClient
        transport = httpx.MockTransport(self.backend.handle)

        def client(*args, **kwargs):
            kwargs["transport"] = transport
            return original_client(*args, **kwargs)

        self.patch = patch("after_sales_agent.telemetry.call_logging.httpx.AsyncClient", new=client)
        self.patch.start()
        self.ledger = TestLedger()
        self.segment = str(uuid.uuid4())
        self.sink = AICallLogSink(enabled=True, java_api="http://java.test", batch_delay_seconds=0)
        await self.sink.start()
        self.collector = EvidenceCollector(self.ledger, self.segment)
        self.collector.attach(self.sink, app=SimpleNamespace(state=SimpleNamespace(call_log_sink=self.sink)))
        set_active_call_log_sink(self.sink)

    async def asyncTearDown(self):
        await self.sink.close(timeout_seconds=0.1)
        self.collector.detach()
        set_active_call_log_sink(None)
        self.patch.stop()
        self.directory.cleanup()

    def emit(self, receipt, *, error=None):
        with call_context(call_id=receipt["call_id"], turn_id=receipt["turn_id"], node_name=receipt["node"]):
            CallTimer(provider="synthetic-test", model_name="synthetic-model",
                      call_type=receipt["kind"]).finish(usage={"input_tokens": 3}, error=error)

    async def test_actual_web_sink_exports_exact_ids_and_required_call_types(self):
        first = self.ledger.add(self.segment, scene="L2", kind="AGENT_CHAT", node="route_plan")
        second = self.ledger.add(self.segment, scene="L2", kind="EVIDENCE_CHECK", node="evidence_check")
        self.emit(first)
        self.emit(second)
        path = Path(self.directory.name) / "evidence.json"
        result = await self.collector.checkpoint(scene="L2", required_types=("AGENT_CHAT", "EVIDENCE_CHECK"),
                                                 min_nodes={"route_plan": 1}, destination=path)
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["nonzero_adapter_evidence"])
        self.assertEqual({item["call_id"] for item in result["records"]}, {first["call_id"], second["call_id"]})
        self.assertEqual(result["snapshot"]["expected"], 2)
        self.assertTrue(all(item["reconciled"] and item["database_count"] == 1 for item in result["turns"]))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(path.read_text())["segment"], self.segment)

    async def test_another_empty_sink_cannot_stand_in_for_the_web_sink(self):
        collector = EvidenceCollector(self.ledger, self.segment)
        another = AICallLogSink(enabled=True, java_api="http://java.test")
        with self.assertRaisesRegex(EvidenceError, "evidence_wrong_web_sink"):
            collector.attach(another, app=SimpleNamespace(state=SimpleNamespace(call_log_sink=self.sink)))
        self.assertIn("evidence_wrong_web_sink", self.ledger.halts)

    async def test_entered_call_without_timer_is_detected_even_when_sink_is_empty(self):
        self.ledger.add(self.segment)
        path = Path(self.directory.name) / "failed.json"
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint(destination=path)
        self.assertIn("evidence_missing_call_log", caught.exception.report["errors"])
        self.assertEqual(json.loads(path.read_text())["status"], "failed")
        self.assertTrue(self.ledger.halts)

    async def test_zero_equal_zero_requires_an_explicit_zero_call_phase(self):
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertIn("evidence_zero_call_not_allowed", caught.exception.report["errors"])

    async def test_explicit_read_only_zero_call_phase_cannot_claim_model_evidence(self):
        turn = str(uuid.uuid4())
        report = await self.collector.checkpoint(turn_ids=(turn,), allow_zero=True)
        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["zero_call_only"])
        self.assertFalse(report["nonzero_adapter_evidence"])
        self.assertEqual(report["turns"][0]["database_count"], 0)

    async def test_zero_phase_does_not_bypass_required_real_call_types(self):
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint(allow_zero=True, required_types=("INDEX_EMBEDDING",))
        self.assertIn("evidence_required_type_missing", caught.exception.report["errors"])

    async def test_failed_adapter_log_is_delivered_and_raw_errors_are_not_exported(self):
        receipt = self.ledger.add(self.segment)
        self.emit(receipt, error=httpx.ReadTimeout("synthetic-secret-key-and-raw-prompt"))
        report = await self.collector.checkpoint()
        self.assertEqual(report["records"][0]["status"], "FAILED")
        self.assertEqual(report["records"][0]["error_code"], "TIMEOUT")
        self.assertNotIn("synthetic-secret-key", json.dumps(report))
        self.assertNotIn("error_message", report["records"][0])

    async def test_unknown_and_mismatched_call_ids_stop_further_experiments(self):
        wrong_segment = str(uuid.uuid4())
        unregistered = self.ledger.add(wrong_segment)
        self.emit(unregistered)
        self.assertIn("evidence_unregistered_call", self.ledger.halts)
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint(allow_zero=True)
        self.assertIn("evidence_unregistered_call", caught.exception.report["errors"])

    async def test_registered_call_cannot_change_kind_or_phase_association(self):
        receipt = self.ledger.add(self.segment, kind="INDEX_EMBEDDING", node="faq_sync")
        self.emit({**receipt, "kind": "QUERY_EMBEDDING"})
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertIn("evidence_call_metadata_mismatch", caught.exception.report["errors"])

    async def test_extra_payload_credentials_and_free_error_text_never_reach_export_or_delivery(self):
        receipt = self.ledger.add(self.segment)
        self.sink.publish({"call_id": receipt["call_id"], "turn_id": receipt["turn_id"],
            "node_name": receipt["node"], "call_type": receipt["kind"], "status": "SUCCESS",
            "provider": "synthetic-test", "model_name": "synthetic-model", "duration_ms": 1,
            "started_at": "2026-10-31T01:00:00Z", "finished_at": "2026-10-31T01:00:01Z",
            "api_key": "synthetic-secret-credential", "payload": {"prompt": "synthetic-private-text"},
            "error_message": "synthetic-secret-credential"})
        result = await self.collector.checkpoint()
        encoded = json.dumps({"report": result, "delivered": self.backend.calls})
        for private in ("synthetic-secret-credential", "synthetic-private-text", "api_key", "payload", "error_message"):
            self.assertNotIn(private, encoded)

    async def test_duplicate_publication_does_not_hide_behind_database_idempotency(self):
        receipt = self.ledger.add(self.segment)
        self.emit(receipt)
        self.emit(receipt)
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertIn("evidence_duplicate_call_log", caught.exception.report["errors"])
        self.assertEqual(len(self.backend.calls), 1)

    async def test_database_count_mismatch_halts_despite_successful_delivery(self):
        receipt = self.ledger.add(self.segment)
        self.emit(receipt)
        self.backend.count_offset = 1
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertTrue(caught.exception.report["snapshot"]["reconciled"])
        self.assertIn("evidence_database_mismatch", caught.exception.report["errors"])

    async def test_queue_overflow_is_a_stop_condition(self):
        await self.sink.close()
        self.collector.detach()
        self.sink = AICallLogSink(enabled=True, java_api="http://java.test", queue_size=1)
        self.collector = EvidenceCollector(self.ledger, self.segment)
        self.collector.attach(self.sink)
        set_active_call_log_sink(self.sink)
        self.emit(self.ledger.add(self.segment))
        self.emit(self.ledger.add(self.segment))
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertEqual(caught.exception.report["snapshot"]["dropped"], 1)
        self.assertIn("evidence_log_not_drained", caught.exception.report["errors"])

    async def test_previous_process_counts_do_not_enter_new_segment_reconciliation(self):
        old = self.ledger.add(str(uuid.uuid4()))
        self.backend.calls[old["call_id"]] = {"call_id": old["call_id"], "turn_id": old["turn_id"]}
        current = self.ledger.add(self.segment)
        self.emit(current)
        result = await self.collector.checkpoint()
        self.assertEqual(result["expected_invocations"], 1)
        self.assertEqual(result["turns"][0]["turn_id"], current["turn_id"])
        self.assertEqual(result["turns"][0]["database_count"], 1)

    async def test_old_segment_uuid_reuse_is_not_compared_to_a_new_sink_zero(self):
        old = self.ledger.add(str(uuid.uuid4()))
        self.backend.calls[old["call_id"]] = {"call_id": old["call_id"], "turn_id": old["turn_id"]}
        current = self.ledger.add(self.segment, turn=old["turn_id"])
        self.emit(current)
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertIn("evidence_database_mismatch", caught.exception.report["errors"])

    async def test_reserved_but_not_entered_invocation_is_not_a_fake_log(self):
        self.ledger.add(self.segment, entered=False, finished=True)
        result = await self.collector.checkpoint(allow_zero=True)
        self.assertEqual(result["reserved_not_entered"], 1)
        self.assertEqual(result["records"], [])
        self.assertFalse(result["nonzero_adapter_evidence"])

    async def test_inflight_adapter_and_missing_required_nodes_prevent_checkpoint(self):
        receipt = self.ledger.add(self.segment, finished=False)
        self.emit(receipt)
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint(min_nodes={"agent": 1})
        self.assertIn("evidence_adapter_inflight", caught.exception.report["errors"])
        self.assertIn("evidence_required_node_missing", caught.exception.report["errors"])

    async def test_preallocated_call_context_is_scoped_and_immutable(self):
        before = get_call_context()
        receipt = self.ledger.add(self.segment)
        with call_context(call_id=receipt["call_id"], turn_id=receipt["turn_id"]):
            self.assertEqual(get_call_context().call_id, receipt["call_id"])
        self.assertIs(get_call_context(), before)

    async def test_work_started_during_checkpoint_is_detected_and_cannot_advance_scene(self):
        receipt = self.ledger.add(self.segment)
        self.emit(receipt)
        self.backend.on_count = lambda: self.ledger.add(self.segment, entered=False, finished=False)
        with self.assertRaises(EvidenceError) as caught:
            await self.collector.checkpoint()
        self.assertIn("evidence_activity_during_checkpoint", caught.exception.report["errors"])

    async def test_real_durable_ledger_receipt_matches_same_sink_call_id(self):
        ledger = BudgetLedger(Path(self.directory.name) / "ledger.sqlite", str(uuid.uuid4()))
        try:
            segment = ledger.new_segment()
            ledger.begin_scene("L1", segment)
            receipt = ledger.reserve_adapter("AGENT_CHAT", segment=segment,
                                             turn_id=str(uuid.uuid4()), node="route_plan")
            ledger.enter_adapter(receipt["invocation_id"])
            self.collector.detach()
            self.collector = EvidenceCollector(ledger, segment)
            self.collector.attach(self.sink)
            self.emit(receipt)
            ledger.finish_adapter(receipt["invocation_id"])
            result = await self.collector.checkpoint(scene="L1", required_types=("AGENT_CHAT",))
            self.assertEqual(result["expected_invocations"], 1)
            self.assertEqual(result["records"][0]["call_id"], receipt["call_id"])
        finally:
            self.collector.detach()
            ledger.close()


if __name__ == "__main__":
    unittest.main()
