"""使用临时 SQLite 验证正式 S6 配额，无网络、Java 或凭据。"""

import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from after_sales_agent.evaluation.live_budget import (
    BudgetError,
    BudgetLedger,
    S6_EVAL_C52_LIMIT_MICROS,
    S6_EVAL_C52_LIMITS,
    S6_EVAL_C52_PROFILE,
    S6_EVAL_CONTINUATION_PROFILE,
    S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS,
    S6_EVAL_FOLLOWUP_LIVE_LIMITS,
    S6_EVAL_FOLLOWUP_LIVE_PROFILE,
    S6_EVAL_FOLLOWUP_OFFLINE_PROFILE,
    S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS,
    S6_EVAL_FOLLOWUP_RESUME_LIMITS,
    S6_EVAL_FOLLOWUP_RESUME_PROFILE,
    S6_EVAL_LATENCY_LIMIT_MICROS,
    S6_EVAL_LATENCY_LIMITS,
    S6_EVAL_LATENCY_PROFILE,
    S6_EVAL_LIMIT_MICROS,
    S6_EVAL_LIMITS,
    S6_EVAL_PROFILE,
    S6_EVAL_SCENE,
    S6_EVAL_V2_LIMIT_MICROS,
    S6_EVAL_V2_LIMITS,
    S6_EVAL_V2_PROFILE,
    S6_EVAL_V3_RESUME_LIMIT_MICROS,
    S6_EVAL_V3_RESUME_LIMITS,
    S6_EVAL_V3_RESUME_PROFILE,
    S6_EVAL_V4_LIMIT_MICROS,
    S6_EVAL_V4_LIMITS,
    S6_EVAL_V4_PROFILE,
    S6_EVAL_V4_RESUME_LIMIT_MICROS,
    S6_EVAL_V4_RESUME_LIMITS,
    S6_EVAL_V4_RESUME_PROFILE,
    S6_FAQ_CORRECTIVE_LIMIT_MICROS,
    S6_FAQ_CORRECTIVE_LIMITS,
    S6_FAQ_CORRECTIVE_PROFILE,
    S6_FAQ_LIVE_LIMIT_MICROS,
    S6_FAQ_LIVE_LIMITS,
    S6_FAQ_LIVE_PROFILE,
    S6_SMOKE_LIMITS,
    S6_SMOKE_PROFILE,
    S6_SMOKE_SCENE,
    S6_T24_CORRECTIVE_LIMIT_MICROS,
    S6_T24_CORRECTIVE_LIMITS,
    S6_T24_CORRECTIVE_PROFILE,
    S6_T24_LIVE_LIMIT_MICROS,
    S6_T24_LIVE_LIMITS,
    S6_T24_LIVE_PROFILE,
    read_completed_faq_budget,
    read_completed_t24_budget,
    read_previous_budget,
)


class FormalEvaluationBudgetTest(unittest.TestCase):
    """验证正式批独立账本的配额、出站前费用预留及持久停止。"""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.run_id = str(uuid4())
        self.path = self.root / "work" / S6_EVAL_PROFILE / self.run_id / "budget.sqlite"

    def open_eval(self, path=None):
        ledger = BudgetLedger(path or self.path, self.run_id, profile=S6_EVAL_PROFILE)
        self.addCleanup(ledger.close)
        return ledger

    def assert_code(self, code, call, *args, **kwargs):
        with self.assertRaises(BudgetError) as error:
            call(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def configure_money(self, ledger, *, limit=S6_EVAL_LIMIT_MICROS):
        ledger.configure_money(limit_micros=limit, qwen_attempt_micros=1_153_895,
            embedding_attempt_micros=4_096, policy_sha256="a" * 64)

    def begin(self, ledger):
        segment = ledger.new_segment()
        ledger.begin_scene(S6_EVAL_SCENE, segment)
        return segment

    def reserve(self, ledger, segment, kind, *, node=None):
        return ledger.reserve_adapter(kind, segment=segment, turn_id=str(uuid4()), node=node)["invocation_id"]

    def enter(self, ledger, segment, kind, *, node=None):
        invocation = self.reserve(ledger, segment, kind, node=node)
        ledger.enter_adapter(invocation)
        return invocation

    def finish_one(self, ledger, segment, kind, *, node=None):
        invocation = self.enter(ledger, segment, kind, node=node)
        attempt = ledger.reserve_http(invocation)
        ledger.settle_http(attempt["attempt_id"], 10, input_tokens=10, output_tokens=0)
        ledger.finish_adapter(invocation)

    def test_single_scene_with_frozen_limits_and_no_predecessor(self):
        ledger = self.open_eval()
        self.assertEqual(ledger.profile, S6_EVAL_PROFILE)
        self.assertEqual(ledger.limits, S6_EVAL_LIMITS)
        self.assertEqual(ledger.snapshot()["schema_version"], 3)
        self.assert_code("eval_budget_limits_invalid", BudgetLedger, self.path, self.run_id,
            S6_SMOKE_LIMITS, profile=S6_EVAL_PROFILE)
        segment = self.begin(ledger)
        for scene in ("L7", S6_SMOKE_SCENE):
            self.assert_code("invalid_budget_scene", ledger.begin_scene, scene, segment)
        self.assertEqual([row["scene"] for row in ledger.snapshot()["scenes"]], [S6_EVAL_SCENE])
        self.assertFalse(ledger.reserve_logistics_fault(segment))
        self.assert_code("eval_budget_carry_forbidden", ledger.carry_forward, self.root / "absent.sqlite", "b" * 64)
        ledger.complete_scene(S6_EVAL_SCENE)
        self.assert_code("scene_already_complete", ledger.begin_scene, S6_EVAL_SCENE, segment)
        ledger.halt("eval_closed")
        ledger.close()
        contents = self.path.read_bytes()
        self.assert_code("previous_budget_not_stopped", read_previous_budget,
            self.path, hashlib.sha256(contents).hexdigest())
        self.assertEqual(self.path.read_bytes(), contents)

    def test_requires_exact_money_cap_before_adapter_reservation(self):
        ledger = self.open_eval()
        self.assert_code("eval_money_limit_invalid", self.configure_money, ledger, limit=7_000_001)
        self.assert_code("eval_money_policy_required", self.reserve, ledger, self.begin(ledger), "AGENT_CHAT")
        self.assertEqual(ledger.records(), [])
        self.assertEqual(ledger.http_records(), [])
        self.assertEqual(ledger.snapshot()["halt_code"], "eval_money_policy_required")
        ledger.close()

        resumed = self.open_eval()
        self.configure_money(resumed)
        self.assert_code("run_halted", resumed.new_segment)

    def test_continuation_carries_six_attempts_and_settled_cost_without_reopening_parent(self):
        parent = self.open_eval()
        self.configure_money(parent)
        segment = self.begin(parent)
        for cost in (65, 65, 65, 65, 70, 70):
            invocation = self.enter(parent, segment, "INDEX_EMBEDDING")
            attempt = parent.reserve_http(invocation)
            parent.settle_http(attempt["attempt_id"], cost, input_tokens=cost * 2, output_tokens=0)
            parent.finish_adapter(invocation)
        parent.seal_segment(segment)
        parent.halt("s6_eval_execution_stopped")
        parent.close()
        original = self.path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()

        def new_child():
            identifier = str(uuid4())
            ledger = BudgetLedger(self.path.parent.parent / identifier / "budget.sqlite", identifier,
                                  profile=S6_EVAL_CONTINUATION_PROFILE)
            self.addCleanup(ledger.close)
            self.configure_money(ledger)
            return ledger

        missing = new_child()
        self.assert_code("eval_money_policy_required", self.reserve, missing, self.begin(missing), "AGENT_CHAT")
        with patch("after_sales_agent.evaluation.live_budget.S6_EVAL_PARENT_ID", self.run_id), patch(
                "after_sales_agent.evaluation.live_budget.S6_EVAL_PARENT_SHA", digest):
            child = new_child()
            child.carry_forward(self.path, digest)
            child.carry_forward(self.path, digest)
            other = new_child()
            self.assert_code("successor_already_claimed", other.carry_forward, self.path, digest)
            self.assertEqual(child.snapshot()["cumulative_total_http_attempts"], 6)
            self.assertEqual(child.snapshot()["money"]["remaining_micros"], 6_999_600)
            self.assertEqual(child.records(), [])
            child_segment = self.begin(child)
            self.finish_one(child, child_segment, "AGENT_CHAT")
            self.assertEqual(child.snapshot()["cumulative_total_http_attempts"], 7)
            self.assertEqual(child.snapshot()["money"]["committed_upper_micros"], 410)
            self.assert_code("adapter_budget_exhausted", self.reserve, child, child_segment, "INDEX_EMBEDDING")
            self.assertEqual(self.path.read_bytes(), original)

    def test_all_http_limits_preserved_across_reopen(self):
        ledger = self.open_eval()
        self.configure_money(ledger)
        segment = self.begin(ledger)
        planned = {"INDEX_EMBEDDING": 6, "QUERY_EMBEDDING": 148, "AGENT_CHAT": 320, "EVIDENCE_CHECK": 320}
        for kind, count in planned.items():
            for _ in range(count):
                self.finish_one(ledger, segment, kind)
        ledger.seal_segment(segment)
        ledger.close()

        resumed = self.open_eval()
        snapshot = resumed.snapshot()
        self.assertEqual(snapshot["http_attempts"], planned)
        self.assertEqual(snapshot["total_http_attempts"], 794)
        self.assertEqual(snapshot["remaining"], dict(qwen_calls=0, index_calls=0, query_calls=0,
            qwen_http_attempts=0, total_http_attempts=0))
        self.assertEqual(snapshot["money"]["settled_micros"], 7_940)
        self.assert_code("adapter_budget_exhausted", self.reserve, resumed, self.begin(resumed), "EVIDENCE_CHECK")
        self.assertEqual(resumed.snapshot()["halt_code"], "adapter_budget_exhausted")

    def test_fresh_profiles_block_document_embedding_before_reserving_an_attempt(self):
        profiles = [(S6_FAQ_LIVE_PROFILE, S6_FAQ_LIVE_LIMITS, 5, S6_FAQ_LIVE_LIMIT_MICROS, "faq_live"),
                    (S6_EVAL_V2_PROFILE, S6_EVAL_V2_LIMITS, 6, S6_EVAL_V2_LIMIT_MICROS, "eval_v2"),
                    (S6_FAQ_CORRECTIVE_PROFILE, S6_FAQ_CORRECTIVE_LIMITS, 7, S6_FAQ_CORRECTIVE_LIMIT_MICROS, "faq_corrective"),
                    (S6_T24_LIVE_PROFILE, S6_T24_LIVE_LIMITS, 9, S6_T24_LIVE_LIMIT_MICROS, "t24_live"),
                    (S6_T24_CORRECTIVE_PROFILE, S6_T24_CORRECTIVE_LIMITS, 10, S6_T24_CORRECTIVE_LIMIT_MICROS, "t24_corrective"),
                    (S6_EVAL_V3_RESUME_PROFILE, S6_EVAL_V3_RESUME_LIMITS, 11, S6_EVAL_V3_RESUME_LIMIT_MICROS, "eval_v3_resume"),
                    (S6_EVAL_FOLLOWUP_RESUME_PROFILE, S6_EVAL_FOLLOWUP_RESUME_LIMITS, 14,
                     S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS, "eval_followup_resume"),
                    (S6_EVAL_C52_PROFILE, S6_EVAL_C52_LIMITS, 15, S6_EVAL_C52_LIMIT_MICROS, "eval_c52"),
                    (S6_EVAL_LATENCY_PROFILE, S6_EVAL_LATENCY_LIMITS, 16, S6_EVAL_LATENCY_LIMIT_MICROS, "eval_latency"),
                    (S6_EVAL_V4_PROFILE, S6_EVAL_V4_LIMITS, 17, S6_EVAL_V4_LIMIT_MICROS, "eval_v4"),
                    (S6_EVAL_V4_RESUME_PROFILE, S6_EVAL_V4_RESUME_LIMITS, 18,
                     S6_EVAL_V4_RESUME_LIMIT_MICROS, "eval_v4_resume")]
        for profile, limits, schema_version, cap, prefix in profiles:
            with self.subTest(profile=profile):
                run_id = str(uuid4())
                path = self.path.parent.parent / run_id / self.path.name
                ledger = BudgetLedger(path, run_id, profile=profile)
                self.addCleanup(ledger.close)
                self.assertEqual(ledger.limits, limits)
                self.assertEqual(ledger.snapshot()["schema_version"], schema_version)
                self.assert_code(f"{prefix}_money_limit_invalid", self.configure_money, ledger, limit=cap + 1)
                self.configure_money(ledger, limit=cap)
                self.assert_code(f"{prefix}_budget_carry_forbidden", ledger.carry_forward,
                                 self.root / "absent.sqlite", "b" * 64)
                segment = self.begin(ledger)
                self.finish_one(ledger, segment, "QUERY_EMBEDDING")
                self.assert_code("adapter_budget_exhausted", self.reserve, ledger, segment, "INDEX_EMBEDDING")
                self.assertEqual(ledger.snapshot()["http_attempts"]["INDEX_EMBEDDING"], 0)
                self.assertEqual(ledger.snapshot()["money"]["carried_micros"], 0)
                ledger.close()
                reopened = BudgetLedger(path, run_id, profile=profile)
                self.addCleanup(reopened.close)
                self.assert_code("run_halted", reopened.new_segment)
                self.assert_code("budget_profile_mismatch", BudgetLedger, path, run_id, profile=S6_EVAL_PROFILE)

    def test_v3_resume_stops_at_remaining_c62_limits(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_V3_RESUME_PROFILE)
        self.addCleanup(ledger.close)
        self.assert_code("eval_v3_resume_money_limit_invalid", self.configure_money, ledger, limit=4_949_597)
        self.configure_money(ledger, limit=4_949_596)
        segment = self.begin(ledger)
        for kind, count in (("AGENT_CHAT", 300), ("EVIDENCE_CHECK", 293), ("QUERY_EMBEDDING", 140)):
            for _ in range(count):
                self.finish_one(ledger, segment, kind)
        ledger.seal_segment(segment)
        ledger.close()

        reopened = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_V3_RESUME_PROFILE)
        self.addCleanup(reopened.close)
        snapshot = reopened.snapshot()
        self.assertEqual(snapshot["total_http_attempts"], 733)
        self.assertEqual(snapshot["remaining"], dict(qwen_calls=0, index_calls=0, query_calls=0,
            qwen_http_attempts=0, total_http_attempts=0))
        self.assert_code("adapter_budget_exhausted", self.reserve, reopened, self.begin(reopened), "AGENT_CHAT")
        self.assertEqual(reopened.snapshot()["total_http_attempts"], 733)

    def test_followup_live_persists_all_four_limits_and_isolates_previous_profiles(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_FOLLOWUP_LIVE_PROFILE)
        self.addCleanup(ledger.close)
        self.assertEqual(ledger.limits, S6_EVAL_FOLLOWUP_LIVE_LIMITS)
        self.assertEqual(ledger.snapshot()["schema_version"], 13)
        self.assert_code("eval_followup_live_money_limit_invalid", self.configure_money, ledger, limit=5_000_001)
        self.configure_money(ledger, limit=S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS)
        self.assert_code("eval_followup_live_budget_carry_forbidden", ledger.carry_forward,
                         self.root / "absent.sqlite", "b" * 64)
        segment = self.begin(ledger)
        planned = {"INDEX_EMBEDDING": 7, "QUERY_EMBEDDING": 8, "AGENT_CHAT": 18, "EVIDENCE_CHECK": 18}
        for kind, count in planned.items():
            for _ in range(count):
                self.finish_one(ledger, segment, kind)
        ledger.seal_segment(segment)
        ledger.close()

        for profile in (S6_EVAL_FOLLOWUP_OFFLINE_PROFILE, S6_EVAL_V3_RESUME_PROFILE):
            self.assert_code("budget_profile_mismatch", BudgetLedger, self.path, self.run_id, profile=profile)
        reopened = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_FOLLOWUP_LIVE_PROFILE)
        self.addCleanup(reopened.close)
        snapshot = reopened.snapshot()
        self.assertEqual(snapshot["http_attempts"], planned)
        self.assertEqual(snapshot["total_http_attempts"], 51)
        self.assertTrue(all(value == 0 for value in snapshot["remaining"].values()))
        self.assertEqual(snapshot["money"]["limit_micros"], 5_000_000)
        self.assertEqual(snapshot["money"]["committed_upper_micros"], 510)
        self.assert_code("adapter_budget_exhausted", self.reserve, reopened, self.begin(reopened), "AGENT_CHAT")
        self.assertEqual(reopened.snapshot()["total_http_attempts"], 51)

    def test_followup_live_money_reservations_stop_before_fifth_unknown_attempt(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_FOLLOWUP_LIVE_PROFILE)
        self.addCleanup(ledger.close)
        self.configure_money(ledger, limit=S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS)
        segment = self.begin(ledger)
        for _ in range(4):
            invocation = self.enter(ledger, segment, "AGENT_CHAT")
            ledger.reserve_http(invocation)
            ledger.finish_adapter(invocation, error_code="metering_unknown")
        final = self.enter(ledger, segment, "EVIDENCE_CHECK")
        self.assert_code("money_budget_exhausted", ledger.reserve_http, final)
        snapshot = ledger.snapshot()
        self.assertEqual(snapshot["total_http_attempts"], 4)
        self.assertEqual(snapshot["remaining"]["total_http_attempts"], 47)
        self.assertEqual(snapshot["money"]["unsettled_reserved_micros"], 4_615_580)
        self.assertEqual(snapshot["money"]["remaining_micros"], 384_420)

    def test_followup_resume_enforces_c66_remaining_allowance_after_reopen(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_FOLLOWUP_RESUME_PROFILE)
        self.addCleanup(ledger.close)
        self.assert_code("eval_followup_resume_budget_limits_invalid", BudgetLedger, self.path, self.run_id,
                         S6_EVAL_FOLLOWUP_LIVE_LIMITS, profile=S6_EVAL_FOLLOWUP_RESUME_PROFILE)
        self.assert_code("eval_followup_resume_money_limit_invalid", self.configure_money, ledger, limit=5_000_000)
        self.configure_money(ledger, limit=4_996_476)
        segment = self.begin(ledger)
        planned = {"INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 7, "AGENT_CHAT": 17, "EVIDENCE_CHECK": 17}
        for kind, count in planned.items():
            for _ in range(count):
                self.finish_one(ledger, segment, kind)
        ledger.seal_segment(segment)
        ledger.close()

        self.assert_code("budget_profile_mismatch", BudgetLedger, self.path, self.run_id,
                         profile=S6_EVAL_FOLLOWUP_LIVE_PROFILE)
        reopened = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_FOLLOWUP_RESUME_PROFILE)
        self.addCleanup(reopened.close)
        snapshot = reopened.snapshot()
        self.assertEqual(snapshot["http_attempts"], planned)
        self.assertEqual(snapshot["total_http_attempts"], 41)
        self.assertEqual(snapshot["remaining"], dict(qwen_calls=0, index_calls=0, query_calls=0,
                                                     qwen_http_attempts=0, total_http_attempts=0))
        self.assertEqual(snapshot["money"]["limit_micros"], 4_996_476)
        self.assertEqual(snapshot["money"]["committed_upper_micros"], 410)
        self.assert_code("adapter_budget_exhausted", self.reserve, reopened, self.begin(reopened), "AGENT_CHAT")
        self.assertEqual(reopened.snapshot()["total_http_attempts"], 41)

    def test_c52_only_allows_one_worst_case_reservation_for_each_planned_call(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_C52_PROFILE)
        self.addCleanup(ledger.close)
        self.assert_code("eval_c52_budget_limits_invalid", BudgetLedger, self.path, self.run_id,
                         S6_EVAL_FOLLOWUP_RESUME_LIMITS, profile=S6_EVAL_C52_PROFILE)
        self.configure_money(ledger, limit=2_311_886)
        segment = self.begin(ledger)
        for kind, cost in (("AGENT_CHAT", 1_153_895), ("QUERY_EMBEDDING", 4_096), ("EVIDENCE_CHECK", 1_153_895)):
            invocation = self.enter(ledger, segment, kind)
            attempt = ledger.reserve_http(invocation)
            self.assertEqual(attempt["reserved_micros"], cost)
            ledger.settle_http(attempt["attempt_id"], cost, input_tokens=10, output_tokens=0)
            ledger.finish_adapter(invocation)
        ledger.seal_segment(segment)
        ledger.close()

        self.assert_code("budget_profile_mismatch", BudgetLedger, self.path, self.run_id,
                         profile=S6_EVAL_FOLLOWUP_RESUME_PROFILE)
        reopened = BudgetLedger(self.path, self.run_id, profile=S6_EVAL_C52_PROFILE)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.limits.qwen_attempts_per_call, 1)
        snapshot = reopened.snapshot()
        self.assertEqual(snapshot["http_attempts"],
                         {"AGENT_CHAT": 1, "QUERY_EMBEDDING": 1, "EVIDENCE_CHECK": 1, "INDEX_EMBEDDING": 0})
        self.assertEqual(snapshot["total_http_attempts"], 3)
        self.assertEqual(snapshot["money"]["committed_upper_micros"], 2_311_886)
        self.assertEqual(snapshot["money"]["remaining_micros"], 0)
        self.assertTrue(all(value == 0 for value in snapshot["remaining"].values()))
        self.assert_code("adapter_budget_exhausted", self.reserve, reopened, self.begin(reopened), "AGENT_CHAT")
        self.assertEqual(reopened.snapshot()["total_http_attempts"], 3)

    def test_latency_pilot_and_formal_reevaluation_keep_separate_frozen_allowances(self):
        profiles = (
            (S6_EVAL_LATENCY_PROFILE, S6_EVAL_V4_PROFILE, 2_000_000, 18, 8, 44),
            (S6_EVAL_V4_PROFILE, S6_EVAL_LATENCY_PROFILE, 5_000_000, 379, 177, 935),
        )
        for profile, other_profile, cap, each_qwen_kind, query_calls, total_http in profiles:
            with self.subTest(profile=profile):
                run_id = str(uuid4())
                path = self.path.parent.parent / run_id / self.path.name
                ledger = BudgetLedger(path, run_id, profile=profile)
                self.addCleanup(ledger.close)
                self.configure_money(ledger, limit=cap)
                segment = self.begin(ledger)
                planned = {"AGENT_CHAT": each_qwen_kind, "EVIDENCE_CHECK": each_qwen_kind,
                           "QUERY_EMBEDDING": query_calls, "INDEX_EMBEDDING": 0}
                for kind, count in planned.items():
                    for _ in range(count):
                        self.finish_one(ledger, segment, kind)
                ledger.seal_segment(segment)
                ledger.close()

                self.assert_code("budget_profile_mismatch", BudgetLedger, path, run_id, profile=other_profile)
                reopened = BudgetLedger(path, run_id, profile=profile)
                self.addCleanup(reopened.close)
                snapshot = reopened.snapshot()
                self.assertEqual(snapshot["http_attempts"], planned)
                self.assertEqual(snapshot["total_http_attempts"], total_http)
                self.assertEqual(snapshot["money"]["limit_micros"], cap)
                self.assertEqual(snapshot["money"]["committed_upper_micros"], 10 * total_http)
                self.assertTrue(all(value == 0 for value in snapshot["remaining"].values()))
                self.assert_code("adapter_budget_exhausted", self.reserve, reopened, self.begin(reopened), "AGENT_CHAT")
                self.assertEqual(reopened.snapshot()["total_http_attempts"], total_http)

    def test_completed_faq_ledger_requires_seal_settlement_and_three_calls_per_case(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_FAQ_LIVE_PROFILE)
        self.addCleanup(ledger.close)
        self.configure_money(ledger, limit=S6_FAQ_LIVE_LIMIT_MICROS)
        for _ in range(4):
            segment = self.begin(ledger)
            self.finish_one(ledger, segment, "QUERY_EMBEDDING", node="search_faq")
            self.finish_one(ledger, segment, "AGENT_CHAT", node="route_plan")
            self.finish_one(ledger, segment, "EVIDENCE_CHECK", node="evidence_check")
            ledger.seal_segment(segment)
        self.assert_code("faq_live_budget_not_closed", read_completed_faq_budget, self.path, self.run_id, "a" * 64)
        ledger.complete_scene(S6_EVAL_SCENE)
        ledger.close()
        original = self.path.read_bytes()
        self.assertEqual(read_completed_faq_budget(self.path, self.run_id, "a" * 64), {
            "http_attempts": 12, "settled_upper_micros": 120, "ledger_sha256": hashlib.sha256(original).hexdigest()})
        self.assertEqual(self.path.read_bytes(), original)
        self.assert_code("faq_live_budget_not_completed", read_completed_faq_budget, self.path, self.run_id, "b" * 64)

    def test_t24_reader_requires_closed_settled_regression_ledger(self):
        ledger = BudgetLedger(self.path, self.run_id, profile=S6_T24_LIVE_PROFILE)
        self.addCleanup(ledger.close)
        self.configure_money(ledger, limit=S6_T24_LIVE_LIMIT_MICROS)
        segment = self.begin(ledger)
        self.finish_one(ledger, segment, "AGENT_CHAT", node="route_plan")
        self.finish_one(ledger, segment, "QUERY_EMBEDDING", node="search_faq")
        self.finish_one(ledger, segment, "EVIDENCE_CHECK", node="evidence_check")
        self.assert_code("t24_live_budget_not_closed", read_completed_t24_budget, self.path, self.run_id, "a" * 64)
        attempts = ledger.http_records(segment)
        ledger.seal_segment(segment)
        ledger.complete_scene(S6_EVAL_SCENE)
        ledger.close()
        original = self.path.read_bytes()
        self.assertEqual(read_completed_t24_budget(self.path, self.run_id, "a" * 64), ({
            "http_attempts": 3, "settled_upper_micros": 30, "ledger_sha256": hashlib.sha256(original).hexdigest()},
            attempts))
        self.assert_code("t24_live_budget_not_completed", read_completed_t24_budget, self.path, self.run_id, "b" * 64)
        self.assertEqual(self.path.read_bytes(), original)

    def test_sdk_retry_cannot_reserve_second_attempt(self):
        for profile, cap in ((S6_EVAL_PROFILE, S6_EVAL_LIMIT_MICROS),
                             (S6_EVAL_FOLLOWUP_LIVE_PROFILE, S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS),
                             (S6_EVAL_V3_RESUME_PROFILE, S6_EVAL_V3_RESUME_LIMIT_MICROS),
                             (S6_EVAL_C52_PROFILE, S6_EVAL_C52_LIMIT_MICROS),
                             (S6_EVAL_LATENCY_PROFILE, S6_EVAL_LATENCY_LIMIT_MICROS),
                             (S6_EVAL_V4_PROFILE, S6_EVAL_V4_LIMIT_MICROS)):
            with self.subTest(profile=profile):
                run_id = str(uuid4())
                path = self.path.parent.parent / run_id / self.path.name
                ledger = BudgetLedger(path, run_id, profile=profile)
                self.addCleanup(ledger.close)
                self.configure_money(ledger, limit=cap)
                invocation = self.enter(ledger, self.begin(ledger), "AGENT_CHAT")
                first = ledger.reserve_http(invocation)
                self.assert_code("invocation_http_exhausted", ledger.reserve_http, invocation)
                self.assertEqual(first["reserved_micros"], 1_153_895)
                self.assertEqual(ledger.http_records(), [first])
                self.assertEqual(ledger.snapshot()["money"]["unsettled_reserved_micros"], 1_153_895)

    def test_money_cap_stops_http_while_request_slots_remain(self):
        ledger = self.open_eval()
        self.configure_money(ledger)
        segment = self.begin(ledger)
        for _ in range(6):
            invocation = self.enter(ledger, segment, "AGENT_CHAT")
            ledger.reserve_http(invocation)
            ledger.finish_adapter(invocation, error_code="metering_unknown")
        final = self.enter(ledger, segment, "EVIDENCE_CHECK")
        self.assert_code("money_budget_exhausted", ledger.reserve_http, final)
        snapshot = ledger.snapshot()
        self.assertEqual(snapshot["total_http_attempts"], 6)
        self.assertEqual(snapshot["remaining"]["qwen_calls"], 633)
        self.assertEqual(snapshot["money"]["unsettled_reserved_micros"], 6_923_370)
        self.assertEqual(snapshot["money"]["remaining_micros"], 76_630)

    def test_rejects_cross_profile_ledger_without_mutation(self):
        smoke_path = self.root / "work" / S6_SMOKE_PROFILE / self.run_id / "budget.sqlite"
        smoke = BudgetLedger(smoke_path, self.run_id, profile=S6_SMOKE_PROFILE)
        self.addCleanup(smoke.close)
        smoke.close()
        original = smoke_path.read_bytes()
        self.assert_code("eval_budget_path_invalid", self.open_eval, smoke_path)
        self.assert_code("budget_profile_mismatch", BudgetLedger, self.path, self.run_id)

        self.path.parent.mkdir(parents=True)
        shutil.copyfile(smoke_path, self.path)
        self.assert_code("budget_profile_mismatch", self.open_eval)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(smoke_path.read_bytes(), original)
