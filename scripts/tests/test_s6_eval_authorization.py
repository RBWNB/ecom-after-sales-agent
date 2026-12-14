"""在临时运行目录核对付费批次的一次性领取及证据门禁。"""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from prepare_s6_evaluation import (DATA_V2, DATA_V3, FAQ_CORRECTIVE_IDS, FAQ_LIVE_IDS, manifest_sha256, prepare,
                                   prepare_faq_live, prepare_t24_live, t24_live_case)
import s6_eval_authorization as auth

from after_sales_agent.evaluation.live_budget import (BudgetLedger, S6_EVAL_SCENE, S6_FAQ_CORRECTIVE_PROFILE,
                                          S6_T24_CORRECTIVE_PROFILE, S6_T24_LIVE_PROFILE)
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA


class FreshFormalAuthorizationTest(TestCase):
    """验证授权链、封存账本和持久领取，Git、容器及密钥入口使用替身。"""

    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory())).resolve() / "work/s6-eval"
        self.work.mkdir(parents=True)
        self.head = "a" * 40
        self.rates = datetime.now(timezone.utc).isoformat()
        self.host = "test-only-host"
        self.index_sha = "b" * 64
        self.policies = [{"faq_id": f"test-{number}", "content_hash": "c" * 64} for number in range(6)]
        self.parent = {"host": self.host, "ledger": {"sha256": auth.S6_EVAL_PARENT_SHA}, "policies": self.policies}
        self.enterContext(patch.multiple(auth, WORK=self.work, _CLAIM=self.work / "c54.claim.json"))
        self.enterContext(patch.object(auth, "require_clean"))
        self.enterContext(patch.object(auth, "check_target"))
        self.enterContext(patch.object(auth, "validate_workspace_host", side_effect=lambda host: host))
        self.enterContext(patch.object(auth, "_freeze", return_value={
            "head": self.head, "worktree_clean": True, "lock_sha256": {},
        }))
        self.write(self.work / "c54.claim.json", {"authorization": "C54", "run_id": auth.S6_EVAL_PARENT_ID,
            "manifest_sha256": auth._APPROVED_MANIFEST, "model": FLASH_MODEL, "workspace_host": self.host})

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value), encoding="utf-8")

    def new_run(self, manifest):
        run = self.work / str(uuid4())
        run.mkdir()
        self.write(run / "manifest.json", manifest)
        self.write(run / "inherited-index.json", {"parent_run_id": auth.S6_EVAL_PARENT_ID,
            "copy_sha256": self.index_sha, "checked": {"sources": {row["faq_id"]: row["content_hash"] for row in self.policies}}})
        return run

    def new_reevaluation_run(self, manifest, frozen):
        from after_sales_agent.rag.faq.contracts import IndexConfig
        from s6_followup_resume import C66_COLLECTION, C66_PARENT

        run = self.new_run(manifest)
        self.write(run / "freeze.json", frozen)
        policies = [{"faq_id": f"test-{index}", "content_hash": row["content_hash"]}
                    for index, row in enumerate(manifest["policy_sources"])]
        checked = {"count": 7, "index_fingerprint": IndexConfig("text-embedding-v4", 1024, C66_COLLECTION).fingerprint,
                   "sources": {row["faq_id"]: row["content_hash"] for row in policies}}
        lineage = {"parent_run_id": C66_PARENT.name, "parent_index_sha256": self.index_sha,
                   "parent_ledger_sha256": "d" * 64}
        parent = {"host": self.host, "lineage": lineage, "policies": policies}
        self.enterContext(patch("s6_followup_resume.read_c66_parent", return_value=parent))
        self.enterContext(patch.object(auth, "require_reevaluation_source"))
        self.write(self.work / "c66.claim.json", {"workspace_host": self.host, "model": FLASH_MODEL})
        self.write(run / "inherited-index.json", {"parent_run_id": C66_PARENT.name,
                                                "copy_sha256": self.index_sha, "checked": checked})
        return run, parent

    def test_c69_claim_requires_frozen_plan_and_exact_c66_index(self):
        from check_s6_reevaluation import prepare_latency_regression

        manifest, frozen, _, _ = prepare_latency_regression()
        run, parent = self.new_reevaluation_run(manifest, frozen)
        digest = manifest_sha256(manifest)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorized_manifest_mismatch"):
            auth.FormalAuthorization(self.head, self.rates, reference="C69", manifest_sha="0" * 64)
        authorization = auth.FormalAuthorization(self.head, self.rates, reference="C69", manifest_sha=digest)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_required"):
            authorization.read_key()
        with self.assertRaisesRegex(ValueError, "s6_eval_c69_claim_mismatch"):
            authorization.claim(run, digest, parent=parent, index_sha="0" * 64)
        self.write(run / "freeze.json", {**frozen, "manifest_sha256": "0" * 64})
        with self.assertRaisesRegex(ValueError, "s6_eval_c69_claim_mismatch"):
            authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertFalse(authorization.claim_path.exists())
        self.write(run / "freeze.json", frozen)
        claim = authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertEqual((claim["http_limit"], claim["limit_micros"], authorization.limits.index_calls), (44, 2_000_000, 0))
        self.assertEqual(claim["index_source"]["run_id"], parent["lineage"]["parent_run_id"])
        self.assertNotIn("latency_gate", claim)
        self.assertNotIn("parent", claim)

    def test_c70_requires_passing_same_head_latency_proof_unchanged_at_claim(self):
        from s6_followup_live_cases import prepare_followup_live

        manifest = {**prepare_followup_live()[0], "dataset_version": "synthetic-test-v4",
                    "proposed_caps": {"qwen_http": 758, "query_embedding_http": 177,
                                      "document_embedding_http": 0, "total_http": 935, "limit_micros": 5_000_000}}
        digest = manifest_sha256(manifest)
        frozen = {"manifest_sha256": digest, "synthetic_test_only": True}
        run, parent = self.new_reevaluation_run(manifest, frozen)
        lineage = parent["lineage"]
        proof = {"git_sha": self.head, "workspace_host": self.host, "lock_sha256": {}, "run_id": str(uuid4()),
                 "index_source": {"run_id": lineage["parent_run_id"], "index_copy_sha256": self.index_sha,
                                  "ledger_sha256": lineage["parent_ledger_sha256"]}, "main_elapsed_us": [1_500_000] * 8}
        self.enterContext(patch.object(auth, "_C70_MANIFEST_SHA", digest))
        self.enterContext(patch.object(auth, "_reevaluation_plan", return_value=(manifest, frozen)))
        read_latency = self.enterContext(patch.object(auth, "_completed_latency_proof"))
        read_latency.side_effect = ValueError("s6_eval_test_latency_not_passed")
        with self.assertRaisesRegex(ValueError, "s6_eval_test_latency_not_passed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C70", manifest_sha=digest)
        read_latency.side_effect = None
        read_latency.return_value = {**proof, "git_sha": "b" * 40}
        with self.assertRaisesRegex(ValueError, "s6_eval_latency_git_mismatch"):
            auth.FormalAuthorization(self.head, self.rates, reference="C70", manifest_sha=digest)
        for key, wrong in (("workspace_host", "other-host"), ("index_source", {}), ("lock_sha256", {"changed": "yes"}),
                           ("run_id", run.name)):
            with self.subTest(key=key):
                read_latency.return_value = {**proof, key: wrong}
                authorization = auth.FormalAuthorization(self.head, self.rates, reference="C70", manifest_sha=digest)
                with self.assertRaisesRegex(ValueError, "s6_eval_latency_proof_changed"):
                    authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
                self.assertFalse(authorization.claim_path.exists())
        read_latency.return_value = proof
        authorization = auth.FormalAuthorization(self.head, self.rates, reference="C70", manifest_sha=digest)
        read_latency.return_value = {**proof, "main_elapsed_us": [2_000_000] * 8}
        with self.assertRaisesRegex(ValueError, "s6_eval_latency_proof_changed"):
            authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        read_latency.return_value = proof
        claim = authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertEqual((claim["http_limit"], claim["limit_micros"], authorization.limits.index_calls), (935, 5_000_000, 0))
        self.assertEqual(claim["latency_gate"], proof)
        self.assertNotIn("parent", claim)

    def test_c71_claim_preserves_c70_zero_call_seal_and_requires_new_head(self):
        from s6_followup_live_cases import prepare_followup_live

        manifest = {**prepare_followup_live()[0],
                    "proposed_caps": {"qwen_http": 758, "query_embedding_http": 177,
                                      "document_embedding_http": 0, "total_http": 935, "limit_micros": 5_000_000}}
        digest = manifest_sha256(manifest)
        frozen = {"manifest_sha256": digest}
        run, parent = self.new_reevaluation_run(manifest, frozen)
        lineage = parent["lineage"]
        latency = {"git_sha": auth._C70_HEAD, "workspace_host": self.host, "lock_sha256": {}, "run_id": str(uuid4()),
                   "index_source": {"run_id": lineage["parent_run_id"], "index_copy_sha256": self.index_sha,
                                    "ledger_sha256": lineage["parent_ledger_sha256"]}}
        stopped = {"run_id": auth._C70_RUN, "http_attempts": 0, "settled_upper_micros": 0,
                   "ledger_sha256": auth._C70_STOPPED_SHA["ledger_sha256"]}
        self.enterContext(patch.object(auth, "_C70_MANIFEST_SHA", digest))
        self.enterContext(patch.object(auth, "_reevaluation_plan", return_value=(manifest, frozen)))
        self.enterContext(patch.object(auth, "_completed_latency_proof", return_value=latency))
        change_list = self.enterContext(patch.object(auth.subprocess, "check_output"))
        self.enterContext(patch.object(auth.subprocess, "run"))
        change_list.return_value = auth._C71_BUSINESS_CHANGE.encode() + b"\0scripts/run_s6_eval_rehearsal.py\0"
        prior = self.enterContext(patch.object(auth, "read_stopped_c70", return_value=stopped))
        with self.assertRaisesRegex(ValueError, "s6_eval_c71_source_changed"):
            auth.FormalAuthorization(auth._C70_HEAD, self.rates, reference="C71", manifest_sha=digest)
        authorization = auth.FormalAuthorization(self.head, self.rates, reference="C71", manifest_sha=digest)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_required"):
            authorization.read_key()
        prior.return_value = {**stopped, "http_attempts": 1}
        with self.assertRaisesRegex(ValueError, "s6_eval_stopped_c70_proof_changed"):
            authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertFalse(authorization.claim_path.exists())
        prior.return_value = stopped
        claim = authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertEqual(claim["prior_stopped"], stopped)
        self.assertEqual(claim["latency_gate"], latency)
        self.assertEqual(claim["freeze"]["head"], self.head)
        self.assertEqual((claim["http_limit"], claim["limit_micros"], authorization.limits.index_calls), (935, 5_000_000, 0))
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C71", manifest_sha=digest)

    def test_c71_source_rejects_unrelated_production_changes_and_missing_fix(self):
        self.enterContext(patch.object(auth.subprocess, "run"))
        changes = self.enterContext(patch.object(auth.subprocess, "check_output"))
        for paths in (("scripts/run_s6_eval_rehearsal.py",),
                      (auth._C71_BUSINESS_CHANGE, "agent/src/after_sales_agent/execution.py"),
                      (auth._C71_BUSINESS_CHANGE, "scripts/check_s6_reevaluation.py")):
            with self.subTest(paths=paths):
                changes.return_value = ("\0".join(paths) + "\0").encode()
                with self.assertRaisesRegex(ValueError, "s6_eval_c71_source_changed"):
                    auth.require_c71_source(self.head, auth._C70_HEAD)

    def test_c66_claim_freezes_seven_new_sources_without_historical_ledger(self):
        from s6_followup_live_cases import C66_IDS, prepare_followup_live

        manifest, frozen, cases, sources = prepare_followup_live()
        digest = frozen["manifest_sha256"]
        self.assertEqual(tuple(cases), C66_IDS)
        self.assertEqual(len(sources), 7)
        self.write(self.work / "c53.claim.json", {"workspace_host": self.host, "model": FLASH_MODEL,
                                                  "incremental_http_limit": 7})
        self.enterContext(patch.object(auth, "SMOKE_WORK", self.work))
        with self.assertRaisesRegex(ValueError, "s6_eval_authorized_manifest_mismatch"):
            auth.FormalAuthorization(self.head, self.rates, reference="C66", manifest_sha="0" * 64)
        authorization = auth.FormalAuthorization(self.head, self.rates, reference="C66", manifest_sha=digest)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_required"):
            authorization.read_key()
        run = self.new_run(manifest)
        self.assertFalse(authorization.inherit_index)
        with self.assertRaisesRegex(ValueError, "s6_eval_c66_claim_mismatch"):
            authorization.claim(run, digest)
        (run / "inherited-index.json").unlink()
        claim = authorization.claim(run, digest)
        self.assertEqual((claim["http_limit"], claim["limit_micros"]), (51, 5_000_000))
        self.assertEqual(len(claim["source_hashes"]), 7)
        self.assertNotIn("parent", claim)
        self.assertNotIn("index_source", claim)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C66", manifest_sha=digest)

    def test_c67_only_claims_the_verified_c66_copy_and_residual_caps(self):
        from s6_followup_live_cases import prepare_followup_live, prepare_followup_resume

        prior, prior_frozen, prior_cases, _ = prepare_followup_live()
        manifest, frozen, cases, _ = prepare_followup_resume()
        self.assertEqual(cases, prior_cases)
        self.assertEqual(manifest["policy_sources"], prior["policy_sources"])
        digest = frozen["manifest_sha256"]
        lineage = {"parent_run_id": auth.S6_EVAL_PARENT_ID, "parent_index_sha256": self.index_sha,
                   "parent_ledger_sha256": "d" * 64, "parent_http_attempts": 10,
                   "parent_committed_upper_micros": 3524}
        self.policies.append({"faq_id": "test-6", "content_hash": "e" * 64})
        parent = {**self.parent, "lineage": lineage}
        self.enterContext(patch("s6_followup_resume.read_c66_parent", return_value=parent))
        self.write(self.work / "c66.claim.json", {"workspace_host": self.host, "model": FLASH_MODEL})
        with self.assertRaisesRegex(ValueError, "s6_eval_authorized_manifest_mismatch"):
            auth.FormalAuthorization(self.head, self.rates, reference="C67", manifest_sha=prior_frozen["manifest_sha256"])
        authorization = auth.FormalAuthorization(self.head, self.rates, reference="C67", manifest_sha=digest)
        self.assertTrue(authorization.inherit_index)
        self.assertEqual(authorization.limits.index_calls, 0)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_required"):
            authorization.read_key()
        run = self.new_run(manifest)
        with self.assertRaisesRegex(ValueError, "s6_eval_c67_claim_mismatch"):
            authorization.claim(run, digest, parent=parent, index_sha="0" * 64)
        self.assertFalse(authorization.claim_path.exists())
        claim = authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertEqual((claim["http_limit"], claim["limit_micros"]), (41, 4_996_476))
        self.assertEqual(claim["prior_stopped"], lineage)
        self.assertEqual(claim["index_source"]["index_copy_sha256"], self.index_sha)

    def test_c68_claims_only_unstarted_c52_with_both_predecessors_bound(self):
        from s6_followup_live_cases import prepare_followup_c52, prepare_followup_resume

        manifest, frozen, cases, _ = prepare_followup_c52()
        previous, _, previous_cases, _ = prepare_followup_resume()
        self.assertEqual(cases, {"C52": previous_cases["C52"]})
        self.assertEqual(manifest["java_read_scope"], {"C52": ["orders/query"]})
        self.assertEqual(manifest["policy_sources"], previous["policy_sources"])
        lineage = {"parent_run_id": auth.S6_EVAL_PARENT_ID, "parent_index_sha256": self.index_sha,
                   "parent_ledger_sha256": "d" * 64, "parent_http_attempts": 10,
                   "parent_committed_upper_micros": 3524}
        parent = {**self.parent, "lineage": lineage}
        stopped = {"http_attempts": 21, "settled_upper_micros": 22_069, "index_copy_sha256": self.index_sha}
        self.enterContext(patch("s6_followup_resume.read_c66_parent", return_value=parent))
        read_prior = self.enterContext(patch("s6_followup_c52_parent.read_c67_stop"))
        self.write(self.work / "c66.claim.json", {"workspace_host": self.host, "model": FLASH_MODEL})
        digest = frozen["manifest_sha256"]
        authorization = auth.FormalAuthorization(self.head, self.rates, reference="C68", manifest_sha=digest)
        run = self.new_run(manifest)
        read_prior.return_value = {**stopped, "http_attempts": 22}
        with self.assertRaisesRegex(ValueError, "s6_eval_c68_claim_mismatch"):
            authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertFalse(authorization.claim_path.exists())
        read_prior.return_value = stopped
        claim = authorization.claim(run, digest, parent=parent, index_sha=self.index_sha)
        self.assertEqual((claim["http_limit"], claim["limit_micros"]), (3, 2_311_886))
        self.assertEqual(claim["prior_stopped"], lineage)
        self.assertEqual(claim["prior_followup"], stopped)
        read_prior.assert_called_with(previous)

    def make_stopped_faq(self):
        run = self.work / str(uuid4())
        run.mkdir()
        claim = {"run_id": run.name, "authorization": "C57", "workspace_host": self.host}
        self.write(self.work / "c57.claim.json", claim)
        self.write(run / "execution-claim.json", claim)
        self.write(run / "run-summary.json", {"run_id": run.name, "finished": ["C16"], "planned": list(FAQ_LIVE_IDS),
            "failed_sample": "C18", "stop_code": "s6_faq_rehearsal_call_profile_invalid", "budget": {
                "run_id": run.name, "halted": True, "halt_code": "s6_eval_execution_stopped", "carry_in": None,
                "segments": [{"sealed": True}, {"sealed": True}], "total_http_attempts": 7,
                "money": {"committed_upper_micros": 6_828, "local_settled_micros": 6_828, "unsettled_reserved_micros": 0}}})
        (run / "budget.sqlite").write_bytes(b"test-only stopped budget bytes")
        self.enterContext(patch.multiple(auth, _STOPPED_FAQ_RUN=run.name,
            _STOPPED_FAQ_CLAIM_SHA=sha256((run / "execution-claim.json").read_bytes()).hexdigest(),
            _STOPPED_FAQ_SUMMARY_SHA=sha256((run / "run-summary.json").read_bytes()).hexdigest(),
            _STOPPED_FAQ_LEDGER_SHA=sha256((run / "budget.sqlite").read_bytes()).hexdigest()))
        return run

    def claim_corrective(self):
        manifest, frozen = prepare_faq_live(correction=True)
        digest = frozen["manifest_sha256"]
        run = self.new_run(manifest)
        authority = auth.FormalAuthorization(self.head, self.rates, reference="C59", manifest_sha=digest)
        claim = authority.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual((claim["http_limit"], claim["limit_micros"]), (9, 2_990_000))
        self.assertEqual(claim["prior_stopped"]["http_attempts"], 7)
        self.write(run / "execution-claim.json", claim)
        return run, digest

    def complete_faq(self, run, digest):
        ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_FAQ_CORRECTIVE_PROFILE)
        self.addCleanup(ledger.close)
        ledger.configure_money(limit_micros=auth.S6_FAQ_CORRECTIVE_LIMIT_MICROS,
            qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        for _ in FAQ_CORRECTIVE_IDS:
            segment = ledger.new_segment()
            ledger.begin_scene(S6_EVAL_SCENE, segment)
            for kind, node in (("AGENT_CHAT", "route_plan"), ("QUERY_EMBEDDING", "search_faq"),
                               ("EVIDENCE_CHECK", "evidence_check")):
                invocation = ledger.reserve_adapter(kind, segment=segment, turn_id=str(uuid4()), node=node)["invocation_id"]
                ledger.enter_adapter(invocation)
                attempt = ledger.reserve_http(invocation)
                ledger.settle_http(attempt["attempt_id"], 10, input_tokens=10, output_tokens=0)
                ledger.finish_adapter(invocation)
            ledger.seal_segment(segment)
        ledger.complete_scene(S6_EVAL_SCENE)
        summary = {"run_id": run.name, "offline": False, "planned": list(FAQ_CORRECTIVE_IDS),
            "finished": list(FAQ_CORRECTIVE_IDS), "budget": ledger.snapshot(), "failed_sample": None, "stop_code": None}
        ledger.close()
        self.write(run / "run-summary.json", summary)
        self.write(run / "faq-live-result.json", {"schema_version": 1, "authorization": "C59", "run_id": run.name,
            "status": "passed", "cases": list(FAQ_CORRECTIVE_IDS), "manifest_sha256": digest,
            "http_attempts": 9, "settled_upper_micros": 90})
        return summary

    def test_claim_rejects_wrong_index_and_cannot_be_reused(self):
        manifest, frozen = prepare_faq_live()
        digest = frozen["manifest_sha256"]
        run = self.new_run(manifest)
        first = auth.FormalAuthorization(self.head, self.rates, reference="C57", manifest_sha=digest)
        second = auth.FormalAuthorization(self.head, self.rates, reference="C57", manifest_sha=digest)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_required"):
            first.read_key()
        with self.assertRaisesRegex(ValueError, "s6_eval_fresh_index_claim_mismatch"):
            first.claim(run, digest, parent=self.parent, index_sha="e" * 64)
        record = first.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual(record["http_limit"], 16)
        self.assertEqual(first.validate(run, digest), self.host)
        with self.assertRaises(FileExistsError):
            second.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C57", manifest_sha=digest)

    def test_formal_claim_requires_completed_faq_summary_and_preserves_separate_limits(self):
        manifest, frozen = prepare(DATA_V2)
        digest = frozen["manifest_sha256"]
        stopped = self.make_stopped_faq()
        original_budget = (stopped / "budget.sqlite").read_bytes()
        (stopped / "budget.sqlite").write_bytes(original_budget + b"corrupt")
        with self.assertRaisesRegex(ValueError, "s6_eval_stopped_faq_proof_invalid"):
            self.claim_corrective()
        (stopped / "budget.sqlite").write_bytes(original_budget)
        smoke, smoke_digest = self.claim_corrective()
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_artifact_invalid"):
            auth.FormalAuthorization(self.head, self.rates, reference="C58", manifest_sha=digest)
        summary = self.complete_faq(smoke, smoke_digest)
        with self.assertRaisesRegex(ValueError, "s6_eval_faq_live_git_mismatch"):
            auth.FormalAuthorization("d" * 40, self.rates, reference="C58", manifest_sha=digest)
        authority = auth.FormalAuthorization(self.head, self.rates, reference="C58", manifest_sha=digest)
        formal = self.new_run(manifest)
        self.write(smoke / "run-summary.json", {**summary, "finished": list(FAQ_CORRECTIVE_IDS[:-1])})
        with self.assertRaisesRegex(ValueError, "s6_eval_faq_live_proof_invalid"):
            authority.claim(formal, digest, parent=self.parent, index_sha=self.index_sha)
        self.write(smoke / "run-summary.json", summary)
        record = authority.claim(formal, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual((record["limit_micros"], record["http_limit"]), (5_000_000, 788))
        self.assertEqual(record["faq_live_proof"]["run_id"], smoke.name)
        self.assertEqual(record["faq_live_proof"]["prior_stopped"]["run_id"], stopped.name)
        self.assertEqual((stopped / "budget.sqlite").read_bytes(), original_budget)
        self.assertNotIn("parent", record)

    def test_c60_requires_matching_immutable_lineage_and_debits_c58_usage(self):
        manifest, frozen = prepare(DATA_V2)
        digest = frozen["manifest_sha256"]
        faq = {"workspace_host": self.host, "git_sha": "d" * 40}
        lineage = {"run_id": str(uuid4()), "http_attempts": 32, "settled_upper_micros": 29_236}
        prior = {"lineage": lineage, "remaining": ("C14", "S16"), "claim": {
            "faq_live_proof": faq, "manifest_sha256": digest, "workspace_host": self.host,
            "freeze": {"lock_sha256": {}}, "index_source": {"run_id": auth.S6_EVAL_PARENT_ID,
                "ledger_sha256": auth.S6_EVAL_PARENT_SHA, "index_copy_sha256": self.index_sha},
        }}
        self.enterContext(patch.object(auth, "_completed_faq_proof", return_value=faq))
        source_check = self.enterContext(patch.object(auth, "require_formal_resume_source"))
        predecessor = self.enterContext(patch.object(auth, "read_stopped_formal", return_value=prior))
        self.enterContext(patch.object(auth, "_freeze", return_value={
            "head": self.head, "worktree_clean": True, "lock_sha256": {},
        }))
        run = self.new_run(manifest)
        authority = auth.FormalAuthorization(self.head, self.rates, reference="C60", manifest_sha=digest)
        source_check.assert_called_once_with(self.head)
        self.assertTrue(authority.inherit_index)
        self.assertFalse(authority.continuation)
        self.assertEqual(authority.resume_remaining, ("C14", "S16"))
        predecessor.return_value = {**prior, "lineage": {**lineage, "http_attempts": 31}}
        with self.assertRaisesRegex(ValueError, "s6_eval_resume_claim_mismatch"):
            authority.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertFalse(authority.claim_path.exists())
        predecessor.return_value = prior
        record = authority.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual(record["prior_formal"], lineage)
        self.assertEqual(record["faq_live_proof"], faq)
        self.assertEqual((record["limit_micros"], record["http_limit"]), (4_970_764, 756))
        self.assertEqual((authority.limits.qwen_calls, authority.limits.query_calls, authority.limits.index_calls),
                         (611, 145, 0))
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C60", manifest_sha=digest)

    def stop_t24(self, run, digest):
        """构造仅含一次已结算规划失败的 C61 封存测试记录。"""
        case_root = run / "cases/T24"
        case_root.mkdir(parents=True)
        ledger_path = run / "budget.sqlite"
        ledger = BudgetLedger(ledger_path, run.name, profile=S6_T24_LIVE_PROFILE)
        self.addCleanup(ledger.close)
        ledger.configure_money(limit_micros=auth.S6_T24_LIVE_LIMIT_MICROS,
            qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        segment = ledger.new_segment()
        ledger.begin_scene(S6_EVAL_SCENE, segment)
        invocation = ledger.reserve_adapter("AGENT_CHAT", segment=segment, turn_id=str(uuid4()),
                                            node="route_plan")["invocation_id"]
        ledger.enter_adapter(invocation)
        attempt = ledger.reserve_http(invocation)
        ledger.settle_http(attempt["attempt_id"], 1_113, input_tokens=939, output_tokens=134)
        ledger.finish_adapter(invocation, error_code="adapter_failed")
        ledger.halt("adapter_failed")
        ledger.seal_segment(segment)
        attempts = ledger.http_records(segment)
        self.write(run / "run-summary.json", {"run_id": run.name, "planned": ["T24"], "finished": [],
            "failed_sample": "T24", "stop_code": "s6_eval_log_reconciliation_failed", "budget": ledger.snapshot()})
        ledger.close()
        self.write(case_root / "log-reconciliation.json", {"run_id": run.name, "status": "failed",
            "errors": ["s6_eval_usage_or_status_mismatch"], "http_attempts": attempts,
            "collector": {"snapshot": {"reconciled": True}, "records": [{"status": "FAILED",
                "error_code": "BAD_RESPONSE", "node_name": "route_plan", "call_id": attempts[0]["call_id"],
                "input_tokens": 939, "output_tokens": 134}]}})
        self.write(case_root / "browser.json", {"manifest_sha256": digest,
            "turns": [{"request": {"terminal_status": "WAITING_USER"}, "sql": {key: [] for key in
                ("refund_preview", "refund_application", "service_ticket", "ticket_supplement",
                 "business_operation_receipt", "sys_operation_log")}}]})

        def digest_of(path):
            return sha256(path.read_bytes()).hexdigest()

        self.enterContext(patch.multiple(auth, _STOPPED_T24_RUN=run.name,
            _STOPPED_T24_CLAIM_SHA=digest_of(run / "execution-claim.json"),
            _STOPPED_T24_SUMMARY_SHA=digest_of(run / "run-summary.json"), _STOPPED_T24_LEDGER_SHA=digest_of(ledger_path),
            _STOPPED_T24_LOG_SHA=digest_of(case_root / "log-reconciliation.json"),
            _STOPPED_T24_BROWSER_SHA=digest_of(case_root / "browser.json")))
        return ledger_path

    def test_c64_binds_c62_prefix_and_rejects_evidence_change_before_claim(self):
        manifest, frozen = prepare(DATA_V3)
        digest = frozen["manifest_sha256"]
        t24 = {"git_sha": "d" * 40, "workspace_host": self.host, "lock_sha256": {},
               "index_source": {"run_id": auth.S6_EVAL_PARENT_ID,
                                "ledger_sha256": auth.S6_EVAL_PARENT_SHA, "index_copy_sha256": self.index_sha}}
        lineage = {"run_id": str(uuid4()), "http_attempts": 55, "settled_upper_micros": 50_404}
        stopped = {"lineage": lineage, "remaining": ("C21", "S16"), "claim": {
            "t24_live_proof": t24, "manifest_sha256": digest, "workspace_host": self.host,
            "freeze": {"head": t24["git_sha"], "lock_sha256": {}}, "index_source": t24["index_source"],
        }}
        self.enterContext(patch.object(auth, "_completed_t24_proof", return_value=t24))
        guard = self.enterContext(patch.object(auth, "require_v3_resume_source"))
        predecessor = self.enterContext(patch.object(auth, "read_stopped_v3", return_value=stopped))
        authority = auth.FormalAuthorization(self.head, self.rates, reference="C64", manifest_sha=digest)
        guard.assert_called_once_with(self.head)
        self.assertEqual(authority.resume_remaining, ("C21", "S16"))
        run = self.new_run(manifest)
        predecessor.return_value = {**stopped, "lineage": {**lineage, "http_attempts": 54}}
        with self.assertRaisesRegex(ValueError, "s6_eval_resume_claim_mismatch"):
            authority.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertFalse(authority.claim_path.exists())
        predecessor.return_value = stopped
        record = authority.claim(run, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual(record["prior_formal"], lineage)
        self.assertEqual(record["t24_live_proof"], t24)
        self.assertEqual((record["http_limit"], record["limit_micros"]), (733, 4_949_596))
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C64", manifest_sha=digest)

    def complete_t24(self, run, digest):
        case_root = run / "cases/T24"
        case_root.mkdir(parents=True)
        case = t24_live_case()
        self.write(case_root / "case.json", case)
        thread, chat, resume = (str(uuid4()) for _ in range(3))
        requests = [{"kind": "chat", "turn_id": chat}, {"kind": "resume", "turn_id": resume}]
        browser = {"manifest_sha256": digest, "evidence_mode": "live", "thread_id": thread,
                   "turns": [{"request": request} for request in requests]}
        structural = {"requires_semantic_review": True, "hard_failures": [], "missing_evidence": [],
                      "requests": requests}
        self.write(case_root / "browser.json", browser)
        self.write(case_root / "structural-verdict.json", structural)
        self.enterContext(patch("verify_s6_case.verify_case", return_value=structural))
        self.enterContext(patch("run_s6_eval_rehearsal.verify_t24_live"))
        ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_T24_CORRECTIVE_PROFILE)
        self.addCleanup(ledger.close)
        ledger.configure_money(limit_micros=auth.S6_T24_CORRECTIVE_LIMIT_MICROS,
            qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        segment = ledger.new_segment()
        ledger.begin_scene(S6_EVAL_SCENE, segment)
        for kind, node in (("AGENT_CHAT", "route_plan"), ("QUERY_EMBEDDING", "search_faq"),
                           ("EVIDENCE_CHECK", "evidence_check")):
            invocation = ledger.reserve_adapter(kind, segment=segment, turn_id=chat, node=node)["invocation_id"]
            ledger.enter_adapter(invocation)
            attempt = ledger.reserve_http(invocation)
            ledger.settle_http(attempt["attempt_id"], 10, input_tokens=10, output_tokens=0)
            ledger.finish_adapter(invocation)
        attempts = ledger.http_records(segment)
        ledger.seal_segment(segment)
        ledger.complete_scene(S6_EVAL_SCENE)
        summary = {"run_id": run.name, "offline": False, "planned": ["T24"], "finished": ["T24"],
                   "budget": ledger.snapshot(), "failed_sample": None, "stop_code": None}
        ledger.close()
        self.write(run / "run-summary.json", summary)
        self.write(run / "t24-live-result.json", {"schema_version": 1, "authorization": "C63", "run_id": run.name,
            "status": "passed", "sample_id": "T24", "manifest_sha256": digest,
            "http_attempts": len(attempts), "settled_upper_micros": 30})
        records = []
        models = []
        for attempt in attempts:
            embedding = attempt["kind"] == "QUERY_EMBEDDING"
            model = "text-embedding-v4" if embedding else FLASH_MODEL
            records.append({"call_id": attempt["call_id"], "turn_id": chat, "agent_thread_id": thread,
                "call_type": attempt["kind"], "node_name": attempt["node"], "provider": "alibaba_model_studio",
                "status": "SUCCESS", "error_code": None, "model_name": model,
                "input_tokens": 10, "output_tokens": None if embedding else 0})
            models.append({"attempt_id": attempt["attempt_id"], "call_id": attempt["call_id"],
                "requested_model": model, "response_model": None if embedding else model})
        counts = [{"turn_id": turn, "expected": count, "delivered": count, "database_count": count,
                   "dropped": 0, "undelivered": 0, "reconciled": True} for turn, count in ((chat, 3), (resume, 0))]
        collector = {"segment": segment, "status": "passed", "errors": [], "unmatched_records": [],
            "expected_invocations": 3, "reserved_not_entered": 0, "nonzero_adapter_evidence": True,
            "records": records, "turns": counts, "snapshot": {"enabled": True, "reconciled": True,
                "expected": 3, "delivered": 3, "accepted": 2, "duplicates": 1, "dropped": 0, "undelivered": 0,
                "failed": 1, "pending": 0}}
        log = {"run_id": run.name, "manifest_sha256": digest, "sample_id": "T24", "case_sha256": manifest_sha256(case),
            "origin": "live", "thread_id": thread, "segment": segment, "status": "passed", "errors": [],
            "halted": False, "index_phases": [], "http_attempts": attempts, "supplier_models": models,
            "collector": collector, "requests": [{"ordinal": i, **row} for i, row in enumerate(requests)]}
        self.write(case_root / "log-reconciliation.json", log)
        return log

    def test_c62_claim_requires_same_commit_and_verifiable_t24_receipts(self):
        regression, frozen = prepare_t24_live()
        digest = frozen["manifest_sha256"]
        stopped = self.new_run(regression)
        self.enterContext(patch.object(auth, "_STOPPED_T24_HEAD", self.head))
        authority = auth.FormalAuthorization(self.head, self.rates, reference="C61", manifest_sha=digest)
        c61 = authority.claim(stopped, digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual((c61["http_limit"], c61["limit_micros"], authority.limits.index_calls), (7, 2_000_000, 0))
        (stopped / "execution-claim.json").write_bytes(authority.claim_path.read_bytes())
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C61", manifest_sha=digest)

        old_budget = self.stop_t24(stopped, digest)
        original = old_budget.read_bytes()
        correction, frozen = prepare_t24_live(correction=True)
        corrective_digest = frozen["manifest_sha256"]
        run = self.new_run(correction)
        old_budget.write_bytes(original + b"test-only tampering")
        with self.assertRaisesRegex(ValueError, "s6_eval_stopped_t24_proof_invalid"):
            auth.FormalAuthorization(self.head, self.rates, reference="C63", manifest_sha=corrective_digest)
        old_budget.write_bytes(original)
        corrective = auth.FormalAuthorization(self.head, self.rates, reference="C63", manifest_sha=corrective_digest)
        c63 = corrective.claim(run, corrective_digest, parent=self.parent, index_sha=self.index_sha)
        prior = c63["prior_stopped"]
        self.assertEqual(prior["run_id"], stopped.name)
        self.assertEqual((c63["http_limit"] + prior["http_attempts"],
                          c63["limit_micros"] + prior["settled_upper_micros"]), (7, 2_000_000))
        self.write(run / "execution-claim.json", c63)
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_already_claimed"):
            auth.FormalAuthorization(self.head, self.rates, reference="C63", manifest_sha=corrective_digest)

        formal, frozen = prepare(DATA_V3)
        formal_digest = frozen["manifest_sha256"]
        with self.assertRaisesRegex(ValueError, "s6_eval_authorization_artifact_invalid"):
            auth.FormalAuthorization(self.head, self.rates, reference="C62", manifest_sha=formal_digest)
        log = self.complete_t24(run, corrective_digest)
        with self.assertRaisesRegex(ValueError, "s6_eval_t24_live_git_mismatch"):
            auth.FormalAuthorization("d" * 40, self.rates, reference="C62", manifest_sha=formal_digest)
        c62_authority = auth.FormalAuthorization(self.head, self.rates, reference="C62", manifest_sha=formal_digest)
        formal_run = self.new_run(formal)
        log_path = run / "cases/T24/log-reconciliation.json"
        self.write(log_path, {**log, "http_attempts": log["http_attempts"][1:]})
        with self.assertRaisesRegex(ValueError, "s6_eval_t24_reconciliation_invalid"):
            c62_authority.claim(formal_run, formal_digest, parent=self.parent, index_sha=self.index_sha)
        self.assertFalse(c62_authority.claim_path.exists())
        self.write(log_path, log)
        c62 = c62_authority.claim(formal_run, formal_digest, parent=self.parent, index_sha=self.index_sha)
        self.assertEqual((c62["http_limit"], c62["limit_micros"], c62_authority.limits.index_calls), (788, 5_000_000, 0))
        self.assertEqual(c62["t24_live_proof"], auth._completed_t24_proof())
        self.assertEqual(old_budget.read_bytes(), original)
