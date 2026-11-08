"""在临时运行目录核对付费批次的一次性领取及证据门禁。"""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from prepare_s6_evaluation import DATA_V2, FAQ_CORRECTIVE_IDS, FAQ_LIVE_IDS, prepare, prepare_faq_live
import s6_eval_authorization as auth

from after_sales_agent.live_budget import BudgetLedger, S6_EVAL_SCENE, S6_FAQ_CORRECTIVE_PROFILE
from after_sales_agent.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA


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
        self.enterContext(patch.object(auth, "_freeze", return_value={"head": self.head, "worktree_clean": True}))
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
