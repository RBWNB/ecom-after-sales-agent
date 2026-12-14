"""Offline budget-boundary tests; no supplier clients, keys or sockets are used."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import uuid

from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger, BudgetLimits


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
        self.assertEqual(snapshot["remaining"]["qwen_calls"], BudgetLimits().qwen_calls - 2)
        self.assertEqual(self.ledger.records()[0]["error_code"], "TIMEOUT")
        self.assertEqual(first, self.ledger.finish_adapter(first["invocation_id"], error_code="TIMEOUT"))
        self.assert_code("adapter_completion_conflict", self.ledger.finish_adapter, second["invocation_id"])

    def test_reserved_but_unentered_allowance_stays_spent_after_safe_local_failure(self):
        receipt = self.reserve()
        final = self.ledger.finish_adapter(receipt["invocation_id"], error_code="LOCAL_VALIDATION_FAILED")
        self.assertFalse(final["entered"])
        self.assertEqual(final["http_attempts"], 0)
        self.assertEqual(self.ledger.snapshot()["remaining"]["qwen_calls"], BudgetLimits().qwen_calls - 1)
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
        self.assertEqual(reopened.snapshot()["remaining"]["qwen_calls"], BudgetLimits().qwen_calls - 2)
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
        self.assertEqual(self.ledger.snapshot()["remaining"]["qwen_calls"], BudgetLimits().qwen_calls - 1)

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

    def configure_money(self, ledger=None, **changes):
        values = dict(limit_micros=10_000_000, qwen_attempt_micros=6_000_000,
                      embedding_attempt_micros=100_000, policy_sha256="a" * 64)
        values.update(changes)
        (ledger or self.ledger).configure_money(**values)
        return values

    def entered_call(self, ledger=None, segment=None, *, kind="AGENT_CHAT"):
        ledger = ledger or self.ledger
        receipt = self.reserve(ledger, segment, kind=kind)
        ledger.enter_adapter(receipt["invocation_id"])
        return receipt["invocation_id"]

    def test_unconfigured_money_is_distinct_from_zero_cost(self):
        self.assertIsNone(self.ledger.snapshot()["money"])
        attempt = self.ledger.reserve_http(self.entered_call())
        self.assertIsNone(attempt["reserved_micros"])
        self.assertIsNone(attempt["cost_micros"])
        self.assertIsNone(self.ledger.http_records()[0]["input_tokens"])

    def test_retry_requires_another_worst_case_reservation_before_dispatch(self):
        self.configure_money()
        invocation = self.entered_call()
        attempt = self.ledger.reserve_http(invocation)
        self.assertEqual(attempt["reserved_micros"], 6_000_000)
        self.assert_code("money_budget_exhausted", self.ledger.reserve_http, invocation)
        snapshot = self.ledger.snapshot()
        self.assertEqual(snapshot["total_http_attempts"], 1)
        self.assertTrue(snapshot["halted"])
        self.assertEqual(snapshot["money"]["committed_upper_micros"], 6_000_000)
        self.assertEqual(snapshot["money"]["remaining_micros"], 4_000_000)
        self.assertEqual(len(self.ledger.http_records()), 1)

    def test_money_and_http_count_are_one_transaction_when_count_is_exhausted(self):
        ledger, segment = self.new_ledger(name="money-http", limits=replace(BudgetLimits(), total_http_attempts=1))
        self.configure_money(ledger, qwen_attempt_micros=1_000_000)
        first = self.entered_call(ledger, segment)
        ledger.reserve_http(first)
        second = self.entered_call(ledger, segment)
        self.assert_code("http_budget_exhausted", ledger.reserve_http, second)
        self.assertEqual(ledger.snapshot()["money"]["committed_upper_micros"], 1_000_000)
        self.assertEqual(len(ledger.http_records()), 1)

    def test_independent_connections_atomically_compete_for_last_money_reservation(self):
        self.configure_money(limit_micros=1_000_000, qwen_attempt_micros=1_000_000)
        invocations = [self.entered_call() for _ in range(2)]
        other = BudgetLedger(self.ledger.path, self.run_id)
        self.ledgers.append(other)
        barrier = threading.Barrier(2)

        def dispatch(arguments):
            ledger, invocation = arguments
            barrier.wait()
            try:
                return ledger.reserve_http(invocation)
            except BudgetError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(dispatch, zip((self.ledger, other), invocations)))
        self.assertEqual(sum(isinstance(item, dict) for item in results), 1)
        self.assertIn("money_budget_exhausted", results)
        self.assertEqual(self.ledger.snapshot()["total_http_attempts"], 1)
        self.assertEqual(other.snapshot()["money"]["remaining_micros"], 0)

    def test_money_policy_and_reservations_survive_reopen_without_reset(self):
        configuration = self.configure_money()
        self.finished_call(error="TIMEOUT")
        expected = self.ledger.snapshot()["money"]
        self.ledger.seal_segment(self.segment)
        self.ledger.close()
        reopened = BudgetLedger(self.ledger.path, self.run_id)
        self.ledgers.append(reopened)
        reopened.configure_money(**configuration)
        self.assertEqual(reopened.snapshot()["money"], expected)
        segment = reopened.new_segment()
        reopened.begin_scene("L1", segment)
        invocation = self.entered_call(reopened, segment)
        self.assert_code("money_budget_exhausted", reopened.reserve_http, invocation)
        self.assertEqual(reopened.snapshot()["money"]["committed_upper_micros"], 6_000_000)

    def test_money_policy_cannot_change_even_before_first_dispatch(self):
        changes = dict(limit_micros=11_000_000, qwen_attempt_micros=5_000_000,
                       embedding_attempt_micros=200_000, policy_sha256="b" * 64)
        for field, value in changes.items():
            with self.subTest(field=field):
                ledger, _ = self.new_ledger(name="policy-" + field)
                original = self.configure_money(ledger)
                self.assert_code("money_configuration_changed", ledger.configure_money,
                                 **{**original, field: value})
                self.assertTrue(ledger.snapshot()["halted"])
                self.assertEqual(ledger.snapshot()["money"][field], original[field])

    def test_money_cannot_be_enabled_after_unpriced_http_was_recorded(self):
        self.finished_call()
        self.assert_code("money_configuration_after_dispatch", self.configure_money)
        self.assertTrue(self.ledger.snapshot()["halted"])
        self.assertIsNone(self.ledger.snapshot()["money"])
        self.assertIsNone(self.ledger.http_records()[0]["reserved_micros"])

    def test_failure_cancel_and_unknown_attempts_keep_full_reservations(self):
        self.configure_money(qwen_attempt_micros=1_000_000)
        self.finished_call(attempts=2, error="TIMEOUT")
        self.finished_call(error="CANCELLED")
        money = self.ledger.snapshot()["money"]
        self.assertEqual(money["committed_upper_micros"], 3_000_000)
        self.assertEqual(money["unsettled_reserved_micros"], 3_000_000)
        self.assertEqual(money["settled_micros"], 0)
        self.assertTrue(all(item["cost_micros"] is None for item in self.ledger.http_records()))

    def test_settlement_replaces_only_its_reservation_and_is_durable_idempotent(self):
        self.configure_money()
        invocation = self.entered_call()
        first = self.ledger.reserve_http(invocation)
        settled = self.ledger.settle_http(first["attempt_id"], 1_000_000, input_tokens=10, output_tokens=20)
        self.assertEqual(settled["cost_micros"], 1_000_000)
        self.assertEqual(settled["input_tokens"], 10)
        self.assertIsNotNone(settled["settled_at"])
        second = self.ledger.reserve_http(invocation)
        money = self.ledger.snapshot()["money"]
        self.assertEqual(money["settled_micros"], 1_000_000)
        self.assertEqual(money["unsettled_reserved_micros"], 6_000_000)
        self.assertEqual(money["committed_upper_micros"], 7_000_000)
        self.assertEqual(money["remaining_micros"], 3_000_000)
        other = BudgetLedger(self.ledger.path, self.run_id)
        self.ledgers.append(other)
        self.assertEqual(other.settle_http(first["attempt_id"], 1_000_000, input_tokens=10, output_tokens=20), settled)
        self.assertIsNone(other.http_records()[1]["cost_micros"])
        self.assertEqual(second["reserved_micros"], 6_000_000)

    def test_settlement_above_reservation_halts_without_releasing_unknown_cost(self):
        self.configure_money()
        attempt = self.ledger.reserve_http(self.entered_call())
        self.assert_code("invalid_money_settlement", self.ledger.settle_http,
                         attempt["attempt_id"], 6_000_001, input_tokens=10, output_tokens=20)
        self.assertTrue(self.ledger.snapshot()["halted"])
        self.assertEqual(self.ledger.snapshot()["money"]["committed_upper_micros"], 6_000_000)
        self.assertIsNone(self.ledger.http_records()[0]["cost_micros"])

    def test_inflight_settlement_after_halt_does_not_reopen_dispatch(self):
        self.configure_money()
        invocation = self.entered_call()
        attempt = self.ledger.reserve_http(invocation)
        self.ledger.halt("LOG_RECONCILIATION_FAILED")
        self.ledger.settle_http(attempt["attempt_id"], 100, input_tokens=1, output_tokens=1)
        self.ledger.finish_adapter(invocation)
        self.assertEqual(self.ledger.snapshot()["money"]["settled_micros"], 100)
        self.assertEqual(self.ledger.snapshot()["halt_code"], "LOG_RECONCILIATION_FAILED")
        self.assert_code("run_halted", self.ledger.reserve_http, invocation)

    def test_conflicting_settlement_preserves_original_and_halts(self):
        for changed in ({"cost_micros": 11}, {"input_tokens": 2}, {"output_tokens": 2}):
            with self.subTest(changed=changed):
                ledger, segment = self.new_ledger(name="settlement-" + next(iter(changed)))
                self.configure_money(ledger)
                attempt = ledger.reserve_http(self.entered_call(ledger, segment))
                original = dict(cost_micros=10, input_tokens=1, output_tokens=1)
                ledger.settle_http(attempt["attempt_id"], **original)
                self.assert_code("money_settlement_conflict", ledger.settle_http,
                                 attempt["attempt_id"], **{**original, **changed})
                self.assertTrue(ledger.snapshot()["halted"])
                self.assertEqual(ledger.snapshot()["money"]["settled_micros"], 10)
                self.assertEqual(ledger.http_records()[0]["input_tokens"], 1)

    def test_settlement_rejects_noninteger_negative_or_overflow_values_durably(self):
        invalid = [True, -1, 1.0, "1", 2 ** 63]
        for field in ("cost_micros", "input_tokens", "output_tokens"):
            for index, value in enumerate(invalid):
                with self.subTest(field=field, value=value):
                    ledger, segment = self.new_ledger(name=f"invalid-settlement-{field}-{index}")
                    self.configure_money(ledger)
                    attempt = ledger.reserve_http(self.entered_call(ledger, segment))
                    values = dict(cost_micros=0, input_tokens=0, output_tokens=0)
                    self.assert_code("invalid_money_settlement", ledger.settle_http,
                                     attempt["attempt_id"], **{**values, field: value})
                    self.assertTrue(ledger.snapshot()["halted"])
                    self.assertEqual(ledger.snapshot()["money"]["unsettled_reserved_micros"], 6_000_000)

    def test_unpriced_or_unknown_attempt_cannot_be_settled_as_zero(self):
        attempt = self.ledger.reserve_http(self.entered_call())
        self.assert_code("money_settlement_without_reservation", self.ledger.settle_http,
                         attempt["attempt_id"], 0, input_tokens=0, output_tokens=0)
        self.assertTrue(self.ledger.snapshot()["halted"])
        ledger, _ = self.new_ledger(name="unknown-settlement")
        self.configure_money(ledger)
        self.assert_code("unknown_http_attempt", ledger.settle_http,
                         str(uuid.uuid4()), 0, input_tokens=0, output_tokens=0)
        self.assertTrue(ledger.snapshot()["halted"])

    def test_money_configuration_accepts_only_positive_int64_amounts_and_sha256(self):
        values = dict(limit_micros=10_000_000, qwen_attempt_micros=6_000_000,
                      embedding_attempt_micros=100_000, policy_sha256="a" * 64)
        for field in ("limit_micros", "qwen_attempt_micros", "embedding_attempt_micros"):
            for invalid in (0, -1, True, 1.0, 2 ** 63):
                self.assert_code("invalid_money_configuration", self.ledger.configure_money,
                                 **{**values, field: invalid})
        self.assert_code("invalid_money_configuration", self.ledger.configure_money,
                         **{**values, "policy_sha256": "private text must not be saved"})
        self.assertIsNone(self.ledger.snapshot()["money"])

    def test_embedding_and_qwen_reservations_use_their_own_policy_amounts(self):
        self.configure_money(qwen_attempt_micros=1_000_000, embedding_attempt_micros=100_000)
        self.finished_call()
        self.advance(self.ledger, self.segment, "L2")
        self.finished_call(kind="INDEX_EMBEDDING")
        self.finished_call(kind="QUERY_EMBEDDING")
        records = self.ledger.http_records()
        self.assertEqual([item["reserved_micros"] for item in records], [1_000_000, 100_000, 100_000])
        self.assertEqual(self.ledger.snapshot()["money"]["committed_upper_micros"], 1_200_000)

    def predecessor(self, *, cost=34_175, limits=None):
        if limits is not None:
            source, segment = self.new_ledger(name="predecessor", limits=limits)
        else:
            source, segment = self.ledger, self.segment
        self.configure_money(source)
        invocation = self.entered_call(source, segment)
        attempt = source.reserve_http(invocation)
        source.settle_http(attempt["attempt_id"], cost, input_tokens=10, output_tokens=10)
        source.finish_adapter(invocation)
        source.halt("POLICY_QUERY_REFUND_MISMATCH")
        source.seal_segment(segment)
        source.close()
        frozen = Path(self.directory.name) / "live-smoke" / source.run_id / "budget.sqlite"
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_bytes(source.path.read_bytes())
        source.path = frozen
        digest = hashlib.sha256(source.path.read_bytes()).hexdigest()
        return source, digest

    def successor(self, *, name="successor", limits=None):
        run_id = str(uuid.uuid4())
        ledger = BudgetLedger(Path(self.directory.name) / "live-smoke" / run_id / "budget.sqlite", run_id, limits)
        self.ledgers.append(ledger)
        self.configure_money(ledger)
        return ledger

    def test_carry_preserves_source_halt_bytes_cost_and_global_counts_without_fake_logs(self):
        source, digest = self.predecessor()
        before = source.path.read_bytes()
        target = self.successor()
        target.carry_forward(source.path, digest)
        target.carry_forward(source.path, digest)
        snapshot = target.snapshot()
        self.assertEqual(snapshot["adapter_reserved"]["AGENT_CHAT"], 0)
        self.assertEqual(snapshot["cumulative_adapter_reserved"]["AGENT_CHAT"], 1)
        self.assertEqual(snapshot["cumulative_total_http_attempts"], 1)
        self.assertEqual(snapshot["total_http_attempts"], 0)
        self.assertEqual(snapshot["remaining"]["qwen_calls"], BudgetLimits().qwen_calls - 1)
        self.assertEqual(snapshot["money"]["carried_micros"], 34_175)
        self.assertEqual(snapshot["money"]["remaining_micros"], 9_965_825)
        self.assertEqual(target.records(), [])
        self.assertEqual(target.http_records(), [])
        self.assertFalse(snapshot["halted"])
        self.assertEqual(source.path.read_bytes(), before)
        reloaded = BudgetLedger(target.path, target.run_id)
        self.ledgers.append(reloaded)
        reloaded.carry_forward(source.path, digest)
        self.assertEqual(reloaded.snapshot()["money"], snapshot["money"])
        self.assertEqual(source.path.read_bytes(), before)

    def test_carry_counts_apply_global_adapter_and_http_caps_but_scene_is_fresh(self):
        limits = replace(BudgetLimits(), qwen_calls=2, qwen_http_attempts=2, total_http_attempts=2)
        source, digest = self.predecessor(limits=limits)
        target = self.successor(limits=limits)
        target.carry_forward(source.path, digest)
        segment = target.new_segment()
        target.begin_scene("L1", segment)
        invocation = self.entered_call(target, segment)
        attempt = target.reserve_http(invocation)
        target.settle_http(attempt["attempt_id"], 1, input_tokens=1, output_tokens=1)
        self.assert_code("http_budget_exhausted", target.reserve_http, invocation)
        self.assertEqual(target.snapshot()["cumulative_total_http_attempts"], 2)
        # A different branch is intentionally not allowed; use another fresh
        # stopped source to test the independent adapter cap boundary.
        self.ledger.close()
        self.run_id = str(uuid.uuid4())
        self.ledger, self.segment = self.new_ledger(name="adapter-source", limits=limits)
        source, digest = self.predecessor()
        other = self.successor(name="adapter-limit", limits=limits)
        other.carry_forward(source.path, digest)
        segment = other.new_segment(); other.begin_scene("L1", segment)
        self.reserve(other, segment)
        self.assert_code("adapter_budget_exhausted", self.reserve, other, segment)

    def test_carry_money_is_atomic_with_dispatch_and_never_raises_total_cap(self):
        source, digest = self.predecessor(cost=4_000_001)
        target = self.successor()
        target.carry_forward(source.path, digest)
        segment = target.new_segment(); target.begin_scene("L1", segment)
        invocation = self.entered_call(target, segment)
        self.assert_code("money_budget_exhausted", target.reserve_http, invocation)
        self.assertEqual(target.http_records(), [])
        self.assertEqual(target.snapshot()["money"]["committed_upper_micros"], 4_000_001)

    def test_carry_rejects_digest_policy_and_late_changes(self):
        source, digest = self.predecessor()
        target = self.successor()
        self.assert_code("previous_budget_digest_mismatch", target.carry_forward, source.path, "0" * 64)
        incompatible = self.successor(name="incompatible", limits=replace(BudgetLimits(), qwen_calls=33))
        self.assert_code("previous_budget_policy_mismatch", incompatible.carry_forward, source.path, digest)
        target.carry_forward(source.path, digest)
        segment = target.new_segment(); target.begin_scene("L1", segment)
        self.reserve(target, segment)
        late = self.successor(name="late")
        segment = late.new_segment(); late.begin_scene("L1", segment)
        self.reserve(late, segment)
        self.assert_code("carry_after_dispatch", late.carry_forward, source.path, digest)

    def test_c37_default_and_only_authorized_legacy_qwen_upgrade(self):
        self.assertEqual(BudgetLimits().qwen_calls, 34)
        source, digest = self.predecessor(limits=replace(BudgetLimits(), qwen_calls=32))
        before = source.path.read_bytes()
        target = self.successor()
        target.carry_forward(source.path, digest)
        self.assertEqual(target.snapshot()["remaining"]["qwen_calls"], 33)
        self.assertEqual(target.snapshot()["cumulative_total_http_attempts"], 1)
        self.assertEqual(source.path.read_bytes(), before)

    def test_c37_upgrade_does_not_expand_other_limits_or_money(self):
        source, digest = self.predecessor(limits=replace(BudgetLimits(), qwen_calls=32))
        changes = ({"qwen_calls": 33}, {"qwen_calls": 35}, {"total_http_attempts": 76},
                   {"qwen_http_attempts": 65}, {"index_calls": 5}, {"query_calls": 8},
                   {"scene_qwen": (3, 4, 5, 7, 4, 4, 6)})
        for number, change in enumerate(changes):
            with self.subTest(change=change):
                target = self.successor(name=f"invalid-upgrade-{number}", limits=replace(BudgetLimits(), **change))
                self.assert_code("previous_budget_policy_mismatch", target.carry_forward, source.path, digest)
        target = self.successor(name="invalid-money")
        with target._transaction() as db:
            db.execute("UPDATE live_budget_money SET limit_micros=11000000")
        self.assert_code("previous_budget_policy_mismatch", target.carry_forward, source.path, digest)

    def test_carry_rejects_unsettled_unsealed_or_unstopped_predecessor(self):
        self.configure_money()
        invocation = self.entered_call()
        attempt = self.ledger.reserve_http(invocation)
        self.ledger.finish_adapter(invocation)
        self.ledger.halt("TEST_STOP")
        # Explicitly checkpoint WAL only for a stable source fixture snapshot.
        self.ledger._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        target = self.successor()
        digest = hashlib.sha256(self.ledger.path.read_bytes()).hexdigest()
        self.assert_code("previous_budget_unsealed", target.carry_forward, self.ledger.path, digest)
        self.ledger.seal_segment(self.segment)
        self.ledger._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        digest = hashlib.sha256(self.ledger.path.read_bytes()).hexdigest()
        self.assert_code("previous_budget_unsettled", target.carry_forward, self.ledger.path, digest)
        self.ledger.settle_http(attempt["attempt_id"], 10, input_tokens=1, output_tokens=1)
        self.ledger._db.execute("UPDATE live_budget_run SET halt_code=NULL WHERE singleton=1")
        self.ledger.close()
        digest = hashlib.sha256(self.ledger.path.read_bytes()).hexdigest()
        self.assert_code("previous_budget_not_stopped", target.carry_forward, self.ledger.path, digest)

    def test_multi_successor_ancestry_accumulates_exactly_once(self):
        source, digest = self.predecessor()
        second = self.successor()
        second.carry_forward(source.path, digest)
        segment = second.new_segment(); second.begin_scene("L1", segment)
        invocation = self.entered_call(second, segment)
        attempt = second.reserve_http(invocation)
        second.settle_http(attempt["attempt_id"], 100, input_tokens=1, output_tokens=1)
        second.finish_adapter(invocation); second.halt("NEXT_STOP"); second.seal_segment(segment); second.close()
        third = self.successor(name="third")
        third.carry_forward(second.path, hashlib.sha256(second.path.read_bytes()).hexdigest())
        snapshot = third.snapshot()
        self.assertEqual(snapshot["money"]["carried_micros"], 34_275)
        self.assertEqual(snapshot["cumulative_adapter_reserved"]["AGENT_CHAT"], 2)
        self.assertEqual(len(snapshot["carry_in"]["ancestry"]), 2)
        cycle = BudgetLedger(Path(self.directory.name) / "cycle.sqlite", source.run_id)
        self.ledgers.append(cycle); self.configure_money(cycle)
        self.assert_code("previous_budget_cycle", cycle.carry_forward, second.path,
                         hashlib.sha256(second.path.read_bytes()).hexdigest())

    def test_one_parent_cannot_fork_two_successors_even_concurrently(self):
        source, digest = self.predecessor()
        children = [self.successor(name=f"branch-{i}") for i in range(2)]
        barrier = threading.Barrier(2)
        def claim(child):
            barrier.wait()
            try:
                child.carry_forward(source.path, digest)
                return "accepted"
            except BudgetError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, children))
        self.assertEqual(results.count("accepted"), 1)
        self.assertTrue(any(code in ("successor_already_claimed", "successor_claim_invalid") for code in results))
        winner = children[results.index("accepted")]
        winner.carry_forward(source.path, digest)
        loser = children[1 - results.index("accepted")]
        self.assertTrue(loser.snapshot()["halted"])
        registry = source.path.parent.parent / ".budget-successors"
        self.assertEqual(registry.stat().st_mode & 0o777, 0o700)
        self.assertEqual((registry / (source.run_id + ".json")).stat().st_mode & 0o777, 0o600)

    def test_successor_registry_rejects_symlinks_and_malformed_claims(self):
        for variant in ("directory-link", "file-link", "malformed"):
            with self.subTest(variant=variant):
                # New source UUID and temporary subtree avoid consuming a
                # legitimate claim from another matrix case.
                self.ledger.close()
                self.run_id = str(uuid.uuid4())
                self.ledger, self.segment = self.new_ledger(name="source-" + variant)
                source, digest = self.predecessor()
                # The registry itself is shared within this fixture. Restore
                # it after a directory-symlink case without removing claims.
                registry = source.path.parent.parent / ".budget-successors"
                if variant == "directory-link":
                    actual = registry.with_name("saved-registry")
                    if registry.exists(): registry.rename(actual)
                    else: actual.mkdir(mode=0o700)
                    registry.symlink_to(actual, target_is_directory=True)
                else:
                    registry.mkdir(mode=0o700, exist_ok=True)
                    claim = registry / (source.run_id + ".json")
                    if variant == "file-link":
                        target = Path(self.directory.name) / "not-a-claim"
                        target.write_text("{}"); claim.symlink_to(target)
                    else:
                        claim.write_text("not json"); claim.chmod(0o600)
                child = self.successor()
                with self.assertRaises(BudgetError):
                    child.carry_forward(source.path, digest)
                self.assertTrue(child.snapshot()["halted"])
                if variant == "directory-link":
                    registry.unlink(); actual.rename(registry)

    def completed_l1_predecessor(self, *, nodes=("route_plan", "agent"), complete_l2=False):
        source, segment = self.ledger, self.segment
        self.configure_money(source)
        for node in nodes:
            receipt = self.reserve(source, segment, node=node)
            invocation = receipt["invocation_id"]
            source.enter_adapter(invocation)
            attempt = source.reserve_http(invocation)
            source.settle_http(attempt["attempt_id"], 10, input_tokens=1, output_tokens=1)
            source.finish_adapter(invocation)
        source.complete_scene("L1")
        if complete_l2:
            source.begin_scene("L2", segment)
            source.complete_scene("L2")  # Fixture only: this must never be inherited.
        source.halt("TEST_L2_FAILED"); source.seal_segment(segment); source.close()
        frozen = Path(self.directory.name) / "live-smoke" / source.run_id / "budget.sqlite"
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_bytes(source.path.read_bytes()); source.path = frozen
        return source, hashlib.sha256(frozen.read_bytes()).hexdigest()

    def test_successor_inherits_only_completed_nonzero_l1_without_fake_records(self):
        source, digest = self.completed_l1_predecessor(complete_l2=True)
        before = source.path.read_bytes()
        target = self.successor()
        target.carry_forward(source.path, digest)
        snapshot = target.snapshot()
        self.assertEqual(snapshot["carry_in"]["completed_scenes"], ["L1"])
        self.assertEqual([(x["scene"],x["state"]) for x in snapshot["scenes"]], [("L1","COMPLETE")])
        self.assertEqual(snapshot["inherited_scenes"][0]["source_run_id"], source.run_id)
        self.assertEqual(snapshot["inherited_scenes"][0]["source_sha256"], digest)
        self.assertTrue(snapshot["inherited_scenes"][0]["inherited"])
        self.assertEqual(target.records(), [])
        self.assertEqual(target.http_records(), [])
        self.assertEqual(snapshot["cumulative_total_http_attempts"], 2)
        segment = target.new_segment()
        self.assert_code("scene_already_complete", target.begin_scene, "L1", segment)
        target.begin_scene("L2", segment)
        self.assertEqual(source.path.read_bytes(), before)
        target.carry_forward(source.path, digest)
        reopened = BudgetLedger(target.path, target.run_id)
        self.ledgers.append(reopened); reopened.carry_forward(source.path, digest)
        self.assertEqual(len(reopened.snapshot()["inherited_scenes"]), 1)

    def test_incomplete_predecessor_l1_is_not_inherited(self):
        source, digest = self.predecessor()
        target = self.successor(); target.carry_forward(source.path, digest)
        self.assertEqual(target.snapshot()["inherited_scenes"], [])
        self.assertEqual(target.snapshot()["carry_in"]["completed_scenes"], [])
        segment = target.new_segment(); target.begin_scene("L1", segment)

    def test_zero_or_missing_l1_execution_nodes_cannot_masquerade_as_inherited_pass(self):
        for nodes in ((), ("route_plan",)):
            with self.subTest(nodes=nodes):
                if nodes:
                    self.run_id = str(uuid.uuid4())
                    self.ledger, self.segment = self.new_ledger(name="one-node-source")
                source, digest = self.completed_l1_predecessor(nodes=nodes)
                target = self.successor()
                self.assert_code("inherited_scene_evidence_missing", target.carry_forward, source.path, digest)
                self.assertEqual(target.snapshot()["inherited_scenes"], [])

    def test_l1_inheritance_remains_proven_across_successor_chain(self):
        source, digest = self.completed_l1_predecessor()
        second = self.successor(); second.carry_forward(source.path, digest)
        segment = second.new_segment(); second.begin_scene("L2", segment)
        second.halt("SECOND_L2_FAILURE"); second.seal_segment(segment); second.close()
        third = self.successor(); third.carry_forward(second.path, hashlib.sha256(second.path.read_bytes()).hexdigest())
        inherited = third.snapshot()["inherited_scenes"][0]
        self.assertEqual(inherited["source_run_id"], second.run_id)
        self.assertEqual(inherited["evidence"]["run_id"], source.run_id)
        self.assertEqual(inherited["evidence"]["sha256"], digest)
        self.assertEqual(inherited["evidence"]["http_attempts"], 2)
        self.assertEqual(third.snapshot()["total_http_attempts"], 0)
        self.assertEqual(third.snapshot()["cumulative_total_http_attempts"], 2)

    def completed_scenes_predecessor(self, *, missing=None):
        """Create settled local test evidence, never supplier or business acceptance proof."""
        source, segment = self.new_ledger(name="scenes-predecessor-" + self.run_id,
                                         limits=replace(BudgetLimits(), qwen_calls=32))
        self.configure_money(source)
        expected = {
            "L1": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent")),
            "L2": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent"),
                   ("EVIDENCE_CHECK", "evidence_check"), ("INDEX_EMBEDDING", "faq_sync"), ("QUERY_EMBEDDING", "retrieve")),
            "L3": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent")),
            "L4": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent"), ("QUERY_EMBEDDING", "retrieve")),
            "L5": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent"),
                   ("EVIDENCE_CHECK", "evidence_check"), ("INDEX_EMBEDDING", "faq_sync"), ("QUERY_EMBEDDING", "retrieve")),
            "L6": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent"),
                   ("EVIDENCE_CHECK", "evidence_check"), ("QUERY_EMBEDDING", "retrieve")),
            "L7": (("AGENT_CHAT", "route_plan"), ("AGENT_CHAT", "agent")),
        }
        for scene, calls in expected.items():
            if scene != "L1":
                source.begin_scene(scene, segment)
            for kind, node in calls:
                if missing == (scene, kind, node):
                    continue
                invocation = self.reserve(source, segment, kind=kind, node=node)["invocation_id"]
                source.enter_adapter(invocation)
                attempt = source.reserve_http(invocation)
                source.settle_http(attempt["attempt_id"], 10, input_tokens=1, output_tokens=1)
                source.finish_adapter(invocation)
            source.complete_scene(scene)  # Test ledger state only, not semantic acceptance.
        source.halt("TEST_L7_ANSWER_FAILED"); source.seal_segment(segment); source.close()
        frozen = Path(self.directory.name) / "live-smoke" / source.run_id / "budget.sqlite"
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_bytes(source.path.read_bytes()); source.path = frozen
        return source, hashlib.sha256(frozen.read_bytes()).hexdigest()

    def test_continuous_l1_l6_inheritance_allows_direct_l7_without_fake_calls(self):
        source, digest = self.completed_scenes_predecessor()
        before = source.path.read_bytes()
        target = self.successor(); target.carry_forward(source.path, digest)
        snapshot = target.snapshot()
        self.assertEqual(snapshot["carry_in"]["completed_scenes"], [f"L{x}" for x in range(1, 7)])
        self.assertEqual([item["scene"] for item in snapshot["inherited_scenes"]], [f"L{x}" for x in range(1, 7)])
        for item in snapshot["inherited_scenes"]:
            self.assertEqual(item["source_run_id"], source.run_id)
            self.assertEqual(item["source_sha256"], digest)
            self.assertGreater(item["evidence"]["entered"], 0)
            self.assertGreater(item["evidence"]["http_attempts"], 0)
        self.assertEqual(target.records(), [])
        self.assertEqual(target.http_records(), [])
        self.assertEqual(snapshot["cumulative_total_http_attempts"], 23)
        self.assertEqual(snapshot["money"]["carried_micros"], 230)
        segment = target.new_segment(); target.begin_scene("L7", segment)
        self.assertEqual(source.path.read_bytes(), before)
        target.halt("TEST_NO_NEW_DISPATCH"); target.seal_segment(segment); target.close()
        third = self.successor(); third.carry_forward(target.path, hashlib.sha256(target.path.read_bytes()).hexdigest())
        self.assertEqual(len(third.snapshot()["inherited_scenes"]), 6)
        self.assertEqual(third.snapshot()["inherited_scenes"][1]["evidence"]["run_id"], source.run_id)
        self.assertEqual(third.snapshot()["cumulative_total_http_attempts"], 23)

    def test_missing_scene_type_or_node_stops_continuous_inheritance(self):
        missing_cases = (("L2", "EVIDENCE_CHECK", "evidence_check"), ("L3", "AGENT_CHAT", "agent"),
                         ("L4", "QUERY_EMBEDDING", "retrieve"), ("L5", "INDEX_EMBEDDING", "faq_sync"),
                         ("L6", "QUERY_EMBEDDING", "retrieve"))
        for missing in missing_cases:
            with self.subTest(missing=missing):
                self.run_id = str(uuid.uuid4())
                source, digest = self.completed_scenes_predecessor(missing=missing)
                target = self.successor(); target.carry_forward(source.path, digest)
                expected = [f"L{x}" for x in range(1, int(missing[0][1:]))]
                self.assertEqual(target.snapshot()["carry_in"]["completed_scenes"], expected)
                self.assertEqual([item["scene"] for item in target.snapshot()["inherited_scenes"]], expected)
                self.assertEqual(target.records(), [])

    def test_successor_chain_revalidates_nonzero_scene_type_evidence(self):
        source, digest = self.completed_scenes_predecessor()
        second = self.successor(); second.carry_forward(source.path, digest)
        with second._transaction() as db:
            summary = json.loads(db.execute("SELECT summary_json FROM live_budget_carry").fetchone()[0])
            proof = summary["completed_scene_evidence"]["L2"]
            proof["call_types"]["EVIDENCE_CHECK"]["http_attempts"] = 0
            # Matching metadata cannot substitute for the required nonzero
            # evidence, even when both stored copies were corrupted together.
            db.execute("UPDATE live_budget_carry SET summary_json=?", (json.dumps(summary),))
            db.execute("UPDATE live_budget_inherited_scenes SET evidence_json=? WHERE scene='L2'", (json.dumps(proof),))
        second.halt("TEST_CORRUPT_EVIDENCE"); second.close()
        third = self.successor()
        self.assert_code("inherited_scene_evidence_missing", third.carry_forward, second.path,
                         hashlib.sha256(second.path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
