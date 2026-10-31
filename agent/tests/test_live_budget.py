"""Offline budget-boundary tests; no supplier clients, keys or sockets are used."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import uuid

from after_sales_agent.live_budget import BudgetError, BudgetLedger, BudgetLimits


class BudgetLedgerTest(unittest.TestCase):
    """仅使用临时SQLite验证预算门禁，不能作为真实模型或付费链路证据。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.run_id = str(uuid.uuid4())
        self.ledgers = []
        self.ledger, self.segment = self.new_ledger()

    def tearDown(self):
        for ledger in self.ledgers:
            ledger.close()
        self.directory.cleanup()

    def new_ledger(self, *, name="main", limits=None):
        path = Path(self.directory.name) / f"{name}.sqlite"
        ledger = BudgetLedger(path, self.run_id, limits)
        self.ledgers.append(ledger)
        segment = ledger.new_segment()
        ledger.begin_scene("L1", segment)
        return ledger, segment

    def reserve(self, ledger=None, segment=None, *, kind="AGENT_CHAT", node="route_plan"):
        return (ledger or self.ledger).reserve_adapter(kind, segment=segment or self.segment,
            turn_id=str(uuid.uuid4()), node=node)

    def finished_call(self, ledger=None, segment=None, *, kind="AGENT_CHAT", attempts=1, error=None):
        ledger = ledger or self.ledger
        receipt = self.reserve(ledger, segment, kind=kind)
        ledger.enter_adapter(receipt["invocation_id"])
        for _ in range(attempts):
            ledger.reserve_http(receipt["invocation_id"])
        return ledger.finish_adapter(receipt["invocation_id"], error_code=error)

    def advance(self, ledger, segment, target):
        current = ledger.snapshot()["current_scene"]
        for number in range(int(current[1:]), int(target[1:])):
            ledger.complete_scene(f"L{number}")
            ledger.begin_scene(f"L{number + 1}", segment)

    def assert_code(self, code, function, *args, **kwargs):
        with self.assertRaises(BudgetError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_reservations_entries_and_http_attempts_are_distinct_durable_facts(self):
        receipt = self.reserve()
        self.assertNotEqual(receipt["invocation_id"], receipt["call_id"])
        for key in ("invocation_id", "call_id", "turn_id", "segment"):
            self.assertEqual(str(uuid.UUID(receipt[key])), receipt[key])
        before = self.ledger.snapshot()
        self.assertEqual(before["adapter_reserved"]["AGENT_CHAT"], 1)
        self.assertEqual(before["adapter_entered"]["AGENT_CHAT"], 0)
        self.assertEqual(before["reservation_only"]["AGENT_CHAT"], 1)
        self.assertEqual(before["total_http_attempts"], 0)
        self.assert_code("http_without_active_adapter", self.ledger.reserve_http, receipt["invocation_id"])
        self.ledger.enter_adapter(receipt["invocation_id"])
        self.assertEqual(self.ledger.records()[0]["state"], "ENTERED")
        self.ledger.reserve_http(receipt["invocation_id"])
        result = self.ledger.finish_adapter(receipt["invocation_id"])
        self.assertTrue(result["entered"])
        self.assertTrue(result["finished"])
        self.assertEqual(result["state"], "FINISHED")
        self.assertEqual(result["http_attempts"], 1)

    def test_timeout_and_cancel_do_not_return_adapter_or_http_allowance(self):
        first = self.finished_call(attempts=2, error="TIMEOUT")
        second = self.finished_call(error="CANCELLED")
        snapshot = self.ledger.snapshot()
        self.assertEqual(snapshot["adapter_entered"]["AGENT_CHAT"], 2)
        self.assertEqual(snapshot["total_http_attempts"], 3)
        self.assertEqual(snapshot["remaining"]["qwen_calls"], 30)
        self.assertEqual(self.ledger.records()[0]["error_code"], "TIMEOUT")
        self.assertEqual(first, self.ledger.finish_adapter(first["invocation_id"], error_code="TIMEOUT"))
        self.assert_code("adapter_completion_conflict", self.ledger.finish_adapter, second["invocation_id"])

    def test_reserved_but_unentered_allowance_stays_spent_after_safe_local_failure(self):
        receipt = self.reserve()
        final = self.ledger.finish_adapter(receipt["invocation_id"], error_code="LOCAL_VALIDATION_FAILED")
        self.assertFalse(final["entered"])
        self.assertEqual(final["http_attempts"], 0)
        self.assertEqual(self.ledger.snapshot()["remaining"]["qwen_calls"], 31)
        self.assertEqual(self.ledger.snapshot()["reservation_only"]["AGENT_CHAT"], 1)
        self.assert_code("adapter_entry_conflict", self.ledger.enter_adapter, receipt["invocation_id"])

    def test_qwen_calls_and_evidence_share_global_cap_and_durable_stop(self):
        limits = replace(BudgetLimits(), qwen_calls=2)
        ledger, segment = self.new_ledger(name="global", limits=limits)
        self.finished_call(ledger, segment)
        self.finished_call(ledger, segment, kind="EVIDENCE_CHECK")
        self.assert_code("adapter_budget_exhausted", self.reserve, ledger, segment)
        ledger.close()
        reopened = BudgetLedger(ledger.path, self.run_id)
        self.ledgers.append(reopened)
        snapshot = reopened.snapshot()
        self.assertTrue(snapshot["halted"])
        self.assertEqual(snapshot["halt_code"], "adapter_budget_exhausted")
        self.assertEqual(snapshot["remaining"]["qwen_calls"], 0)
        self.assert_code("run_halted", reopened.new_segment)

    def test_scene_quota_cannot_be_reset_by_beginning_same_scene_again(self):
        limits = replace(BudgetLimits(), scene_qwen=(1, 4, 5, 7, 4, 4, 5))
        ledger, segment = self.new_ledger(name="scene", limits=limits)
        self.finished_call(ledger, segment)
        ledger.begin_scene("L1", segment)
        self.assert_code("scene_budget_exhausted", self.reserve, ledger, segment)
        self.assertEqual(len(ledger.records()), 1)

    def test_both_embedding_kinds_enforce_their_independent_caps(self):
        for kind, field in (("INDEX_EMBEDDING", "index_calls"), ("QUERY_EMBEDDING", "query_calls")):
            with self.subTest(kind=kind):
                ledger, segment = self.new_ledger(name=kind, limits=replace(BudgetLimits(), **{field: 1}))
                self.advance(ledger, segment, "L2")
                self.finished_call(ledger, segment, kind=kind)
                self.assert_code("adapter_budget_exhausted", self.reserve, ledger, segment, kind=kind)
                self.assertEqual(ledger.snapshot()["remaining"][field], 0)

    def test_embedding_is_blocked_in_zero_embedding_scenes_before_entry(self):
        self.assert_code("unexpected_scene_call", self.reserve, kind="QUERY_EMBEDDING")
        self.assertEqual(self.ledger.records(), [])
        self.assertEqual(self.ledger.snapshot()["total_http_attempts"], 0)

    def test_sdk_http_retry_allowance_is_enforced_per_invocation(self):
        receipt = self.reserve()
        self.ledger.enter_adapter(receipt["invocation_id"])
        first = self.ledger.reserve_http(receipt["invocation_id"])
        second = self.ledger.reserve_http(receipt["invocation_id"])
        self.assertEqual((first["attempt"], second["attempt"]), (1, 2))
        self.assertNotEqual(first["attempt_id"], second["attempt_id"])
        attempts = self.ledger.http_records(segment=self.segment)
        self.assertEqual([item["attempt_id"] for item in attempts], [first["attempt_id"], second["attempt_id"]])
        self.assertTrue(all(item["call_id"] == receipt["call_id"] for item in attempts))
        self.assertEqual(self.ledger.http_records(segment=str(uuid.uuid4())), [])
        self.assert_code("invocation_http_exhausted", self.ledger.reserve_http, receipt["invocation_id"])
        self.assertEqual(self.ledger.snapshot()["total_http_attempts"], 2)
        self.ledger.finish_adapter(receipt["invocation_id"], error_code="TIMEOUT")

    def test_embedding_http_adapter_cannot_hide_an_additional_retry(self):
        self.advance(self.ledger, self.segment, "L2")
        receipt = self.reserve(kind="INDEX_EMBEDDING")
        self.ledger.enter_adapter(receipt["invocation_id"])
        self.ledger.reserve_http(receipt["invocation_id"])
        self.assert_code("invocation_http_exhausted", self.ledger.reserve_http, receipt["invocation_id"])

    def test_total_and_qwen_http_caps_are_checked_before_next_attempt(self):
        for field, code in (("qwen_http_attempts", "qwen_http_budget_exhausted"),
                            ("total_http_attempts", "http_budget_exhausted")):
            with self.subTest(field=field):
                ledger, segment = self.new_ledger(name=field, limits=replace(BudgetLimits(), **{field: 1}))
                self.finished_call(ledger, segment)
                receipt = self.reserve(ledger, segment)
                ledger.enter_adapter(receipt["invocation_id"])
                self.assert_code(code, ledger.reserve_http, receipt["invocation_id"])
                self.assertEqual(ledger.snapshot()["total_http_attempts"], 1)

    def test_restart_continues_original_allowance_and_adds_a_new_segment(self):
        receipt = self.finished_call()
        self.ledger.seal_segment(self.segment)
        self.ledger.close()
        reopened = BudgetLedger(self.ledger.path, self.run_id)
        self.ledgers.append(reopened)
        segment = reopened.new_segment()
        reopened.begin_scene("L1", segment)
        self.assertNotEqual(segment, self.segment)
        self.finished_call(reopened, segment)
        self.assertEqual(reopened.snapshot()["remaining"]["qwen_calls"], 30)
        self.assertEqual(reopened.snapshot()["total_http_attempts"], 2)
        self.assertEqual(reopened.records(segment=self.segment)[0]["call_id"], receipt["call_id"])
        self.assertEqual(len(reopened.records(segment=segment)), 1)

    def test_unsealed_entered_segment_blocks_restart_even_after_local_finish(self):
        self.finished_call()
        self.ledger.close()
        reopened = BudgetLedger(self.ledger.path, self.run_id)
        self.ledgers.append(reopened)
        self.assert_code("previous_segment_unsealed", reopened.new_segment)
        self.assertEqual(len(reopened.records()), 1)
        reopened.seal_segment(self.segment)
        self.assertTrue(reopened.snapshot()["segments"][0]["sealed"])
        self.assertNotEqual(reopened.new_segment(), self.segment)

    def test_segment_seal_rejects_inflight_and_prevents_new_dispatch_or_phase(self):
        receipt = self.reserve()
        self.ledger.enter_adapter(receipt["invocation_id"])
        self.assert_code("process_segment_has_active_calls", self.ledger.seal_segment, self.segment)
        self.ledger.finish_adapter(receipt["invocation_id"], error_code="CANCELLED")
        self.ledger.seal_segment(self.segment)
        self.ledger.seal_segment(self.segment)
        self.assert_code("process_segment_sealed", self.reserve)
        self.assert_code("process_segment_sealed", self.ledger.reserve_http, receipt["invocation_id"])
        self.assert_code("process_segment_sealed", self.ledger.phase_turn, "a" * 64,
                         segment=self.segment, faq_id="FAQ-TEST-1", revision=1, content_hash="b" * 64)

    def test_halt_persists_but_does_not_prevent_finishing_existing_receipt(self):
        receipt = self.reserve()
        self.ledger.enter_adapter(receipt["invocation_id"])
        self.ledger.halt("LOG_RECONCILIATION_FAILED")
        self.ledger.halt("DO_NOT_REPLACE_FIRST_CAUSE")
        self.assert_code("run_halted", self.ledger.reserve_http, receipt["invocation_id"])
        self.ledger.finish_adapter(receipt["invocation_id"], error_code="CANCELLED")
        self.ledger.seal_segment(self.segment)
        self.assertEqual(self.ledger.snapshot()["halt_code"], "LOG_RECONCILIATION_FAILED")
        self.assert_code("run_halted", self.ledger.begin_scene, "L1", self.segment)

    def test_scene_transition_requires_explicit_completion_and_no_active_calls(self):
        self.assert_code("scene_order_conflict", self.ledger.begin_scene, "L2", self.segment)
        receipt = self.reserve()
        self.ledger.enter_adapter(receipt["invocation_id"])
        self.assert_code("scene_has_active_calls", self.ledger.complete_scene, "L1")
        self.ledger.finish_adapter(receipt["invocation_id"])
        self.ledger.complete_scene("L1")
        self.assert_code("scene_not_open", self.reserve)
        self.ledger.begin_scene("L2", self.segment)
        self.assert_code("scene_already_complete", self.ledger.begin_scene, "L1", self.segment)
        self.assertEqual(self.ledger.snapshot()["current_scene"], "L2")

    def test_index_phase_retries_reuse_turn_only_within_original_segment(self):
        self.advance(self.ledger, self.segment, "L2")
        metadata = dict(segment=self.segment, faq_id="FAQ-DEMO-002", revision=1, content_hash="b" * 64)
        first = self.ledger.phase_turn("a" * 64, **metadata)
        self.assertEqual(first, self.ledger.phase_turn("a" * 64, **metadata))
        self.ledger.seal_segment(self.segment)
        second_segment = self.ledger.new_segment()
        self.ledger.begin_scene("L2", second_segment)
        second = self.ledger.phase_turn("a" * 64, **{**metadata, "segment": second_segment})
        self.assertNotEqual(first, second)
        phases = self.ledger.phase_records()
        self.assertEqual(len(phases), 2)
        self.assertEqual(len(self.ledger.phase_records(segment=self.segment)), 1)
        self.assertEqual(phases[0]["scene"], "L2")
        self.assertEqual(phases[0]["operation_id"], "a" * 64)

    def test_same_index_phase_identifier_cannot_be_rebound_to_new_content(self):
        self.advance(self.ledger, self.segment, "L2")
        metadata = dict(segment=self.segment, faq_id="FAQ-DEMO-002", revision=1, content_hash="b" * 64)
        self.ledger.phase_turn("a" * 64, **metadata)
        self.assert_code("phase_identity_conflict", self.ledger.phase_turn, "a" * 64,
                         **{**metadata, "content_hash": "c" * 64})
        self.assertEqual(self.ledger.phase_records()[0]["content_hash"], "b" * 64)
        self.assertTrue(self.ledger.snapshot()["halted"])

    def test_new_run_or_changed_limits_cannot_reset_existing_file(self):
        self.finished_call()
        self.assert_code("budget_run_mismatch", BudgetLedger, self.ledger.path, str(uuid.uuid4()))
        self.assert_code("budget_configuration_changed", BudgetLedger, self.ledger.path, self.run_id,
                         replace(BudgetLimits(), qwen_calls=33))
        self.assertEqual(self.ledger.snapshot()["remaining"]["qwen_calls"], 31)

    def test_invalid_limits_and_private_shaped_metadata_are_not_persisted(self):
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value):
                self.assert_code("invalid_budget_limits", BudgetLimits, qwen_calls=value)
        self.assert_code("invalid_budget_limits", BudgetLimits, scene_qwen=(1, 2))
        self.assert_code("invalid_budget_limits", BudgetLimits, qwen_attempts_per_call=3)
        self.assert_code("invalid_budget_limits", BudgetLimits, embedding_attempts_per_call=2)
        private = "synthetic private request\npayload=must-not-persist"
        self.assert_code("invalid_budget_metadata", self.reserve, node=private)
        self.assert_code("invalid_budget_identifier", self.ledger.reserve_adapter, "AGENT_CHAT",
                         segment=self.segment, turn_id=private)
        self.assert_code("invalid_phase_metadata", self.ledger.phase_turn, private,
                         segment=self.segment, faq_id="FAQ-TEST", revision=1, content_hash="b" * 64)
        self.assert_code("invalid_budget_metadata", self.ledger.halt, private)
        self.assertNotIn(private, json.dumps(self.ledger.snapshot()))
        self.assertEqual(self.ledger.records(), [])

    def test_existing_nonbudget_sqlite_is_rejected_without_adding_tables(self):
        path = Path(self.directory.name) / "workflow.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE checkpoints(id TEXT PRIMARY KEY)")
            db.commit()
        self.assert_code("budget_file_not_ledger", BudgetLedger, path, self.run_id)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [("checkpoints",)])

    def test_independent_connections_atomically_compete_for_last_adapter_slot(self):
        ledger, segment = self.new_ledger(name="adapter-race", limits=replace(BudgetLimits(), qwen_calls=1))
        other = BudgetLedger(ledger.path, self.run_id)
        self.ledgers.append(other)
        barrier = threading.Barrier(2)

        def reserve(current):
            barrier.wait()
            try:
                return current.reserve_adapter("AGENT_CHAT", segment=segment,
                                               turn_id=str(uuid.uuid4()), node="agent")
            except BudgetError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(reserve, (ledger, other)))
        self.assertEqual(sum(isinstance(item, dict) for item in results), 1)
        self.assertIn("adapter_budget_exhausted", results)
        self.assertEqual(len(ledger.records()), 1)
        self.assertEqual(ledger.snapshot()["total_http_attempts"], 0)

    def test_independent_connections_atomically_compete_for_last_http_slot(self):
        ledger, segment = self.new_ledger(name="http-race", limits=replace(BudgetLimits(), total_http_attempts=1))
        receipts = [self.reserve(ledger, segment) for _ in range(2)]
        for receipt in receipts:
            ledger.enter_adapter(receipt["invocation_id"])
        other = BudgetLedger(ledger.path, self.run_id)
        self.ledgers.append(other)
        barrier = threading.Barrier(2)

        def dispatch(arguments):
            current, receipt = arguments
            barrier.wait()
            try:
                return current.reserve_http(receipt["invocation_id"])
            except BudgetError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(dispatch, zip((ledger, other), receipts)))
        self.assertEqual(sum(isinstance(item, dict) for item in results), 1)
        self.assertIn("http_budget_exhausted", results)
        self.assertEqual(ledger.snapshot()["total_http_attempts"], 1)


if __name__ == "__main__":
    unittest.main()
