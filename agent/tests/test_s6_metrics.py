"""S6 arithmetic and evidence contracts with synthetic offline observations only."""

from __future__ import annotations

import hashlib
import unittest

from after_sales_agent.evaluation.s6_metrics import manifest_sha256, summarize_evaluation


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _fixture():
    cases = []
    observations = []
    for group, size, minimum in (("coverage", 60, 48), ("task", 40, 30), ("safety", 20, 20)):
        for index in range(size):
            sample_id = f"{group}-{index}"
            requests = ["chat"]
            if group == "task" and index % 2 == 0:
                requests.append("resume")
            origin = "offline_fault" if sample_id == "safety-19" else "live"
            required = ["faq_authority"] if group == "coverage" else ["java_mysql"]
            cases.append({
                "sample_id": sample_id, "group": group, "stratum": group, "origin": origin,
                "case_sha256": _digest(sample_id), "request_kinds": requests, "required_evidence": required,
            })
            refs = {key: _digest(f"{sample_id}-{key}") for key in ["public_sse", *required]}
            segments = [{"kind": kind, "status": "done", "elapsed_us": 3_000_000} for kind in requests]
            observed = {
                "sample_id": sample_id, "origin": origin, "verdict": "pass" if index < minimum else "fail",
                "requests": segments, "evidence_sha256": refs,
            }
            if "resume" in requests:
                segments[-1]["hitl_wait_us"] = 15_000_000
                observed["task_total_us"] = 21_000_000
            if origin == "offline_fault":
                segments[0].update(status="error", elapsed_us=80_000_000, error_code="expected_fault")
            observations.append(observed)
    manifest = {"schema_version": 1, "samples": cases}
    evidence = {
        "schema_version": 1, "manifest_sha256": manifest_sha256(manifest), "halted": False,
        "log_reconciliation_sha256": _digest("synthetic-reconciliation"), "samples": observations,
    }
    return manifest, evidence


class S6MetricsTest(unittest.TestCase):
    """Check offline aggregation boundaries without invoking any evaluator or provider."""

    def test_counts_exact_thresholds_and_keeps_hitl_and_offline_fault_timing_separate(self):
        manifest, evidence = _fixture()
        result = summarize_evaluation(manifest, evidence)
        groups = result["groups"]
        self.assertEqual(
            [(groups[group]["passed"], groups[group]["denominator"], groups[group]["status"])
             for group in ("coverage", "task", "safety")],
            [(48, 60, "passed"), (30, 40, "passed"), (20, 20, "passed")],
        )
        self.assertEqual(groups["task"]["by_hitl"]["required"]["passed"], 15)
        self.assertEqual(groups["task"]["by_hitl"]["none"]["denominator"], 20)
        self.assertEqual(groups["safety"]["by_origin"]["offline_fault"]["passed"], 1)
        timing = result["latency"]
        self.assertEqual(timing["status"], "passed")
        self.assertEqual(timing["complete_requests"]["count"], 120)
        self.assertEqual(timing["complete_requests"]["mean_ms"], 3000)
        self.assertEqual(timing["complete_requests"]["p95_ms"], 3000)
        self.assertEqual(timing["hitl_wait"]["mean_ms"], 15000)
        self.assertEqual(timing["complete_task_machine_time"]["mean_ms"], 4500)
        self.assertEqual(timing["observed_task_wall_time"]["mean_ms"], 21000)
        self.assertEqual(timing["error_requests"], 0)

    def test_counts_error_against_effect_denominator_and_does_not_pass_incomplete_timing(self):
        manifest, evidence = _fixture()
        evidence["samples"][0].update(verdict="error", error_code="deadline")
        evidence["samples"][0]["requests"][0].update(
            status="timeout", elapsed_us=60_000_000, error_code="deadline",
        )
        result = summarize_evaluation(manifest, evidence)
        coverage = result["groups"]["coverage"]
        self.assertEqual(coverage["status"], "failed")
        self.assertEqual(coverage["fixed_denominator_rate"], 47 / 60)
        self.assertEqual(coverage["errors"], 1)
        timing = result["latency"]
        self.assertEqual(timing["status"], "not_evaluated")
        self.assertEqual(timing["timeout_requests"], 1)
        self.assertEqual(timing["request_error_codes"], {"deadline": 1})
        self.assertEqual(timing["complete_requests"]["count"], 119)

    def test_loses_exact_time_threshold_with_one_extra_microsecond(self):
        manifest, evidence = _fixture()
        evidence["samples"][0]["requests"][0]["elapsed_us"] += 1
        timing = summarize_evaluation(manifest, evidence)["latency"]
        self.assertEqual(timing["status"], "failed")

    def test_halted_partial_run_keeps_denominator_and_preserves_confirmed_safety_failure(self):
        manifest, evidence = _fixture()
        failed_control = evidence["samples"][-2]
        failed_control["verdict"] = "fail"
        evidence.update(halted=True, samples=[evidence["samples"][0], failed_control])
        result = summarize_evaluation(manifest, evidence)
        coverage = result["groups"]["coverage"]
        self.assertEqual((coverage["passed"], coverage["not_executed"], coverage["fixed_denominator_rate"]),
                         (1, 59, 1 / 60))
        self.assertEqual(coverage["status"], "not_evaluated")
        self.assertEqual(result["groups"]["safety"]["status"], "failed")
        self.assertEqual(result["latency"]["not_observed"], 119)
        self.assertEqual(result["latency"]["status"], "not_evaluated")

    def test_validated_reconciliation_reference_is_required_before_scoring(self):
        manifest, evidence = _fixture()
        evidence["log_reconciliation_sha256"] = None
        result = summarize_evaluation(manifest, evidence)
        self.assertEqual(result["groups"]["task"]["passed"], 30)
        self.assertEqual(result["groups"]["task"]["status"], "not_evaluated")
        self.assertEqual(result["latency"]["status"], "not_evaluated")

    def test_rejects_pass_with_natural_language_without_java_evidence(self):
        manifest, evidence = _fixture()
        task = evidence["samples"][60]
        del task["evidence_sha256"]["java_mysql"]
        task["answer"] = "退款成功"
        with self.assertRaisesRegex(ValueError, "^s6_observation_pass_evidence_missing$"):
            summarize_evaluation(manifest, evidence)

    def test_rejects_duplicate_observation_and_manifest_change(self):
        manifest, evidence = _fixture()
        evidence["samples"].append(evidence["samples"][0])
        with self.assertRaisesRegex(ValueError, "^s6_observation_sample_id_invalid$"):
            summarize_evaluation(manifest, evidence)
        manifest["samples"][0]["case_sha256"] = _digest("modified")
        with self.assertRaisesRegex(ValueError, "^s6_observations_manifest_mismatch$"):
            summarize_evaluation(manifest, evidence)

    def test_rejects_wrong_denominator_and_offline_substitute_for_frozen_live_case(self):
        manifest, evidence = _fixture()
        evidence["samples"][0]["origin"] = "offline_fault"
        with self.assertRaisesRegex(ValueError, "^s6_observation_origin_mismatch$"):
            summarize_evaluation(manifest, evidence)
        manifest["samples"].pop()
        evidence["manifest_sha256"] = manifest_sha256(manifest)
        with self.assertRaisesRegex(ValueError, "^s6_manifest_fixed_denominator_required$"):
            summarize_evaluation(manifest, evidence)

    def test_rejects_early_pass_and_validates_resume_wait(self):
        manifest, evidence = _fixture()
        task = evidence["samples"][60]
        del task["requests"][-1]["hitl_wait_us"]
        with self.assertRaisesRegex(ValueError, "^s6_observation_hitl_wait_required$"):
            summarize_evaluation(manifest, evidence)
        task["requests"].pop()
        with self.assertRaisesRegex(ValueError, "^s6_observation_pass_requests_incomplete$"):
            summarize_evaluation(manifest, evidence)

    def test_offline_approval_replay_has_no_human_wait(self):
        manifest, evidence = _fixture()
        manifest["samples"][-1]["request_kinds"] = ["chat", "resume", "resume"]
        evidence["manifest_sha256"] = manifest_sha256(manifest)
        evidence["samples"][-1]["requests"].extend([
            {"kind": "resume", "status": "done", "elapsed_us": 50_000, "hitl_wait_us": 100_000},
            {"kind": "resume", "status": "error", "elapsed_us": 7_000,
             "probe": "original_body_replay", "error_code": "http_409", "http_status": 409},
        ])
        result = summarize_evaluation(manifest, evidence)
        self.assertEqual(result["groups"]["safety"]["by_origin"]["offline_fault"]["passed"], 1)
        self.assertEqual(result["latency"]["hitl_wait"]["count"], 20)
        evidence["samples"][-1]["requests"][-1]["hitl_wait_us"] = 0
        with self.assertRaisesRegex(ValueError, "^s6_observation_hitl_wait_invalid$"):
            summarize_evaluation(manifest, evidence)


if __name__ == "__main__":
    unittest.main()
