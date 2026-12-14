"""离线校验 S6 独立 SQLite 冒烟预算，不连接 Java 或供应商。"""

import hashlib
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from after_sales_agent.evaluation.live_budget import (
    BudgetError,
    BudgetLedger,
    BudgetLimits,
    S6_SMOKE_LIMIT_MICROS,
    S6_SMOKE_LIMITS,
    S6_SMOKE_PROFILE,
    S6_SMOKE_SCENE,
    read_previous_budget,
)


class SmokeBudgetTest(unittest.TestCase):
    """每个用例用临时同形状目录，校验配置、出站配额及停止的持久性。"""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.run_id = str(uuid4())
        self.path = self.root / "work" / S6_SMOKE_PROFILE / self.run_id / "budget.sqlite"

    def open_smoke(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_SMOKE_PROFILE)
        self.addCleanup(ledger.close)
        return ledger

    def assert_code(self, code, call, *args, **kwargs):
        with self.assertRaises(BudgetError) as error:
            call(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def configure_money(self, ledger, *, limit=S6_SMOKE_LIMIT_MICROS):
        ledger.configure_money(limit_micros=limit, qwen_attempt_micros=6_372_864,
            embedding_attempt_micros=4_096, policy_sha256="a" * 64)

    def begin(self, ledger):
        segment = ledger.new_segment()
        ledger.begin_scene(S6_SMOKE_SCENE, segment)
        return segment

    def enter(self, ledger, segment, kind):
        receipt = ledger.reserve_adapter(kind, segment=segment, turn_id=str(uuid4()))
        invocation = receipt["invocation_id"]
        ledger.enter_adapter(invocation)
        return invocation

    def finish_one(self, ledger, segment, kind):
        invocation = self.enter(ledger, segment, kind)
        attempt = ledger.reserve_http(invocation)
        ledger.settle_http(attempt["attempt_id"], 10, input_tokens=10, output_tokens=0)
        ledger.finish_adapter(invocation)

    def test_frozen_limits_and_only_one_smoke_scene(self):
        ledger = self.open_smoke()
        self.assertEqual(ledger.profile, S6_SMOKE_PROFILE)
        self.assertEqual(ledger.limits, S6_SMOKE_LIMITS)
        self.assertEqual(ledger.snapshot()["schema_version"], 2)
        self.assert_code("smoke_budget_limits_invalid", BudgetLedger, self.path, self.run_id,
            BudgetLimits(), profile=S6_SMOKE_PROFILE)
        segment = self.begin(ledger)
        self.assert_code("invalid_budget_scene", ledger.begin_scene, "L1", segment)
        self.assert_code("invalid_budget_scene", ledger.complete_scene, "L7")
        self.assertFalse(ledger.reserve_logistics_fault(segment))
        self.assertEqual(ledger.fault_records(), [])
        ledger.complete_scene(S6_SMOKE_SCENE)
        self.assert_code("scene_already_complete", ledger.begin_scene, S6_SMOKE_SCENE, segment)

    def test_configures_exact_money_cap_before_any_attempt(self):
        ledger = self.open_smoke()
        self.assert_code("smoke_money_limit_invalid", self.configure_money, ledger, limit=10_000_000)
        invocation = self.enter(ledger, self.begin(ledger), "INDEX_EMBEDDING")
        self.assert_code("smoke_money_policy_required", ledger.reserve_http, invocation)
        self.assertEqual(ledger.http_records(), [])
        self.assertEqual(ledger.snapshot()["halt_code"], "smoke_money_policy_required")
        ledger.finish_adapter(invocation, error_code="policy_required")
        ledger.close()
        resumed = self.open_smoke()
        self.configure_money(resumed)
        self.assert_code("run_halted", resumed.new_segment)

    def test_exact_budget_consumption_and_no_reset_on_reopen(self):
        ledger = self.open_smoke()
        self.configure_money(ledger)
        segment = self.begin(ledger)
        for kind in ("INDEX_EMBEDDING", "INDEX_EMBEDDING", "AGENT_CHAT", "QUERY_EMBEDDING",
                     "EVIDENCE_CHECK", "AGENT_CHAT", "AGENT_CHAT"):
            self.finish_one(ledger, segment, kind)
        self.assertEqual(ledger.snapshot()["remaining"], dict(qwen_calls=0, index_calls=0, query_calls=0,
            qwen_http_attempts=0, total_http_attempts=0))
        ledger.seal_segment(segment)
        ledger.close()

        resumed = self.open_smoke()
        continued = self.begin(resumed)
        self.assert_code("adapter_budget_exhausted", self.enter, resumed, continued, "AGENT_CHAT")
        self.assertEqual(resumed.snapshot()["total_http_attempts"], 7)
        self.assertEqual(resumed.snapshot()["halt_code"], "adapter_budget_exhausted")

    def test_document_and_query_caps_are_independent(self):
        for kind, allowed in (("INDEX_EMBEDDING", 2), ("QUERY_EMBEDDING", 1)):
            with self.subTest(kind=kind):
                ledger = self.open_smoke()
                self.configure_money(ledger)
                segment = self.begin(ledger)
                for _ in range(allowed):
                    self.finish_one(ledger, segment, kind)
                self.assert_code("adapter_budget_exhausted", self.enter, ledger, segment, kind)
                self.assertEqual(ledger.snapshot()["total_http_attempts"], allowed)
                self.run_id = str(uuid4())
                self.path = self.path.parent.parent / self.run_id / self.path.name

    def test_sdk_retry_is_denied_and_unsettled_reservation_remains(self):
        ledger = self.open_smoke()
        self.configure_money(ledger)
        invocation = self.enter(ledger, self.begin(ledger), "AGENT_CHAT")
        first = ledger.reserve_http(invocation)
        self.assertEqual(first["reserved_micros"], 6_372_864)
        self.assert_code("invocation_http_exhausted", ledger.reserve_http, invocation)
        self.assertEqual(len(ledger.http_records()), 1)
        self.assertEqual(ledger.snapshot()["money"]["remaining_micros"], 627_136)
        self.assertIsNone(ledger.http_records()[0]["cost_micros"])

    def test_money_denial_precedes_dispatch_with_adapter_slots_left(self):
        ledger = self.open_smoke()
        self.configure_money(ledger)
        segment = self.begin(ledger)
        first = self.enter(ledger, segment, "AGENT_CHAT")
        ledger.reserve_http(first)
        ledger.finish_adapter(first, error_code="metering_unknown")
        second = self.enter(ledger, segment, "EVIDENCE_CHECK")
        self.assert_code("money_budget_exhausted", ledger.reserve_http, second)
        snapshot = ledger.snapshot()
        self.assertEqual(snapshot["remaining"]["qwen_calls"], 2)
        self.assertEqual(snapshot["total_http_attempts"], 1)
        self.assertEqual(snapshot["money"]["remaining_micros"], 627_136)

    def test_rejects_paths_and_copied_ledgers_from_other_profile(self):
        legacy_path = self.root / "experiments" / "work" / "live-smoke" / self.run_id / "budget.sqlite"
        legacy = BudgetLedger(legacy_path, self.run_id)
        self.addCleanup(legacy.close)
        self.assertEqual(legacy.snapshot()["schema_version"], 1)
        legacy.close()
        original = legacy_path.read_bytes()
        self.assert_code("smoke_budget_path_invalid", BudgetLedger, legacy_path, self.run_id,
            profile=S6_SMOKE_PROFILE)
        self.assert_code("budget_profile_mismatch", BudgetLedger, self.path, self.run_id)

        self.path.parent.mkdir(parents=True)
        shutil.copyfile(legacy_path, self.path)
        self.assert_code("budget_profile_mismatch", BudgetLedger, self.path, self.run_id,
            profile=S6_SMOKE_PROFILE)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(legacy_path.read_bytes(), original)

    def test_rejects_symlink_and_does_not_open_old_target(self):
        legacy_path = self.root / "old.sqlite"
        legacy_path.write_bytes(b"old target")
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(legacy_path)
        self.assert_code("smoke_budget_path_invalid", self.open_smoke)
        self.assertEqual(legacy_path.read_bytes(), b"old target")
        self.path.unlink()

        sidecar = self.path.with_name(self.path.name + "-wal")
        sidecar.symlink_to(legacy_path)
        self.assert_code("smoke_budget_path_invalid", self.open_smoke)
        self.assertFalse(self.path.exists())
        sidecar.unlink()

        os.link(legacy_path, self.path)
        self.assert_code("smoke_budget_path_invalid", self.open_smoke)
        self.assertEqual(legacy_path.read_bytes(), b"old target")

    def test_smoke_ledger_cannot_carry_or_become_old_predecessor(self):
        ledger = self.open_smoke()
        self.assert_code("smoke_budget_carry_forbidden", ledger.carry_forward, self.root / "missing.sqlite", "b" * 64)
        ledger.halt("smoke_closed")
        ledger.close()
        contents = self.path.read_bytes()
        self.assert_code("previous_budget_not_stopped", read_previous_budget,
            self.path, hashlib.sha256(contents).hexdigest())
        self.assertEqual(self.path.read_bytes(), contents)
