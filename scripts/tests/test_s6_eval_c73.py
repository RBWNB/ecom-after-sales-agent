"""C73 拒绝越段、错绑回执和漏对账的无付费回归。"""

from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from after_sales_agent.evaluation.live_budget import BudgetError, BudgetLedger, S6_EVAL_C73_PROFILE, S6_EVAL_SCENE
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA
from check_s6_reevaluation import prepare_formal_reevaluation
from prepare_s6_evaluation import manifest_sha256
from run_s6_eval_c73 import C73Runtime, main
from s6_eval_c73_dataset import CAPS, FAULTS, INHERITED, read
from s6_followup_resume import C66_PARENT, _check_ledger
from s6_eval_c73_gates import verify_stage
from s6_eval_c73_inheritance import C71, C72, verify_inheritance
from s6_eval_fixtures import FIXTURES, WORK
from score_s6_formal_run import _c70_ledger
from verify_s6_case import verify_case


class C73BudgetTest(TestCase):
    """使用临时物理账本测试继承和金额预留。"""

    def ledger(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve() / "work/s6-eval" / str(uuid4())
        ledger = self.enterContext(closing(BudgetLedger(directory / "budget.sqlite", directory.name,
                                                        profile=S6_EVAL_C73_PROFILE)))
        ledger.configure_money(limit_micros=CAPS["limit_micros"],
            qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        return directory, ledger

    def test_omitting_inheritance_halts_before_any_dispatch(self):
        _, ledger = self.ledger()
        with self.assertRaisesRegex(BudgetError, "eval_c73_inheritance_required"):
            ledger.begin_scene(S6_EVAL_SCENE, ledger.new_segment())
        self.assertTrue(ledger.snapshot()["halted"])
        self.assertEqual(ledger.http_records(), [])

    def test_inheritance_is_frozen_and_never_appears_as_a_new_attempt(self):
        run, ledger = self.ledger()
        digest = "a" * 64
        with self.assertRaisesRegex(BudgetError, "eval_c73_inheritance_invalid"):
            ledger.bind_c73_inheritance(digest, qwen_http=5, query_http=2, settled_micros=11_371)
        ledger.bind_c73_inheritance(digest, qwen_http=9, query_http=2, settled_micros=11_371)
        self.assertEqual(ledger.c73_inheritance_digest(), digest)
        self.assertEqual(ledger.snapshot()["money"]["remaining_micros"], 4_988_629)
        segment = ledger.new_segment()
        ledger.begin_scene(S6_EVAL_SCENE, segment)
        with self.assertRaisesRegex(BudgetError, "adapter_budget_exhausted"):
            ledger.reserve_adapter("INDEX_EMBEDDING", segment=segment, turn_id=str(uuid4()))
        budget = json.loads(json.dumps(ledger.snapshot()))
        ledger.close()
        result = _c70_ledger(run, budget, [], c73_inheritance_sha=digest)
        self.assertEqual((result["http_attempts"], result["committed_upper_micros"]), (0, 0))
        with self.assertRaisesRegex(ValueError, "s6_c73_ledger_inheritance_invalid"):
            _c70_ledger(run, budget, [], c73_inheritance_sha="b" * 64)

    def test_paid_entry_denies_before_looking_up_key_or_technical_run(self):
        with (patch("sys.argv", ["c73", "paid", "--git-sha", "x", "--rates-checked-at", "x",
                                 "--technical-run", "/tmp/c73-missing"]),
              patch("run_s6_eval_c73.APPROVAL") as approval,
              patch("run_s6_eval_c73.technical_proof") as gates,
              patch("s6_eval_c73_authorization._read_project_key") as key,
              patch("builtins.print") as output):
            approval.is_file.return_value = False
            self.assertEqual(main(), 1)
            self.assertIn("s6_c73_separate_paid_approval_required", output.call_args.args[0])
            gates.assert_not_called()
            key.assert_not_called()

    def test_missing_gate_blocks_direct_resume(self):
        class FakeLedger:
            """只记录门禁停测，测试无需启动服务。"""
            path = Path("/tmp/c73-missing/budget.sqlite")

            def halt(self, reason):
                self.reason = reason

        runtime = object.__new__(C73Runtime)
        runtime.ledger = FakeLedger()
        runtime.sample_id = "S05"
        runtime.commands = [object()]
        with self.assertRaisesRegex(RuntimeError, "当前评测段尚未放行"):
            with runtime.admit(operation="resume"):
                self.fail("unevaluated previous segment")
        self.assertEqual(runtime.ledger.reason, "s6_c73_prior_stage_gate_failed")


class C73EvidenceTest(TestCase):
    """用已暴露的工程回放和封存历史校验门禁，保持 S05B 盲题隔离。"""

    def setUp(self):
        archive = WORK / "04977c7d-f4cf-4037-b3a5-4138aa56ce88" / "cases/S05"
        if not archive.is_dir():
            self.skipTest("local sealed engineering archive unavailable")
        self.case = read(archive / "case.json")
        self.proof = read(archive / "browser.json")
        self.manifest = prepare_formal_reevaluation()[0]
        self.fixtures = read(FIXTURES)
        self.proof.update(evidence_mode="live", manifest_sha256=manifest_sha256(self.manifest))
        first, cancel, last = self.proof["turns"]
        cancel["request"]["approval_id"] = next(event["approval_id"] for event in first["events"]
                                                if event["type"] == "approval_required")
        for turn in (cancel, last):
            preview_id = turn["sql"]["refund_preview"][0]["preview_id"]
            (receipt,) = turn["sql"]["business_operation_receipt"]
            receipt.update(cancel_preview_id=preview_id, cancel_status="CANCELLED", cancel_decision="CANCELLED",
                           cancelled="true")
        self.fresh_logistics = deepcopy(next(event for event in first["events"]
                                             if event["type"] == "tool_result" and event["tool"] == "query_logistics"))
        self.fresh_logistics["turn_id"] = last["request"]["turn_id"]

    def test_preview_and_cancel_pass_only_with_the_same_approval_and_receipt(self):
        for limit in (1, 2):
            self.assertEqual(verify_stage(self.case, {**self.proof, "turns": self.proof["turns"][:limit]},
                                          self.manifest, self.fixtures)["ordinal"], limit)
        self.proof["turns"][1]["request"]["approval_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "approval_binding_invalid"):
            verify_stage(self.case, {**self.proof, "turns": self.proof["turns"][:2]}, self.manifest, self.fixtures)
        self.proof["turns"][1]["request"]["approval_id"] = next(event["approval_id"] for event in self.proof["turns"][0]["events"]
                                                              if event["type"] == "approval_required")
        self.proof["turns"][1]["sql"]["business_operation_receipt"][0]["cancel_preview_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "blind_cancellation_evidence"):
            verify_stage(self.case, {**self.proof, "turns": self.proof["turns"][:2]}, self.manifest, self.fixtures)

    def test_read_requires_current_turn_result_and_audit_even_with_first_turn_logistics(self):
        first, _, last = self.proof["turns"]
        with self.assertRaisesRegex(ValueError, "blind_fresh_logistics_evidence"):
            verify_stage(self.case, self.proof, self.manifest, self.fixtures)
        last["events"].insert(-2, self.fresh_logistics)
        with self.assertRaisesRegex(ValueError, "fresh_read_audit_missing"):
            verify_stage(self.case, self.proof, self.manifest, self.fixtures)
        old = next(row for row in first["sql"]["sys_operation_log"] if row["operation_type"] == "QUERY_LOGISTICS")
        last["sql"]["sys_operation_log"].append({**old, "id": "new-safe-audit-id"})
        next(event for event in last["events"] if event["type"] == "assistant_message")["content"] = "物流停滞。"
        self.assertEqual(verify_stage(self.case, self.proof, self.manifest, self.fixtures)["ordinal"], 3)

class C73ArchiveTest(TestCase):
    """用合成输入验证继承守卫，并独立复核可用的原始归档。"""

    def test_historical_faults_replay(self):
        if not (WORK / C71).is_dir():
            self.skipTest("缺少 C71 原始故障回放目录")
        fixtures = read(FIXTURES)
        policies = prepare_formal_reevaluation()[0]["policy_sources"]
        for sample in FAULTS:
            folder = WORK / C71 / "cases" / sample
            original = read(folder / "structural-verdict.json")
            actual = verify_case(read(folder / "case.json"), read(folder / "browser.json"), fixtures,
                                 policies=policies)
            self.assertEqual(actual, original)
            self.assertFalse(actual["hard_failures"] or actual["missing_evidence"])

    def test_missing_or_corrupt_ledger_fails_closed(self):
        with TemporaryDirectory() as temp, patch("s6_followup_resume.C66_PARENT", Path(temp).resolve()):
            with self.assertRaisesRegex(ValueError, "s6_c66_artifact_invalid"):
                _check_ledger({}, [])
            (Path(temp) / "budget.sqlite").write_bytes(b"corrupt-test-ledger")
            with self.assertRaisesRegex(ValueError, "s6_c66_artifact_digest_mismatch"):
                _check_ledger({}, [])

    def test_synthetic_inheritance_recomputes_usage_and_rejects_drift(self):
        """只替代上游归档输入，实际运行合并、单独裁决、离线回放和余额守卫。"""
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def write(path, data):
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = json.dumps(data).encode()
            path.write_bytes(raw)
            return sha256(raw).hexdigest()

        def parent(ids, failure, qwen, query, micros):
            rows = [{"sample_id": sample, "verdict": "error" if sample == failure else "pass"}
                    for sample in ids]
            usage = dict(qwen_http=qwen, query_embedding_http=query, total_http=qwen + query,
                         limit_micros=micros)
            return usage, rows, dict.fromkeys(["index", *ids], "fixture")

        parents = {"C71": parent(INHERITED[:2], "S02", 5, 2, 7242),
                   "C72": parent((*INHERITED, "S05"), "S05", 4, 0, 4129)}
        review = write(root / "c72-s02-review.json",
                       dict(verdict="pass", origin_run_id=C71, sample_id="S02"))
        replay = root / "offline-fixture"
        summary = write(replay / "run-summary.json", dict(offline=True, failed_sample=None, finished=INHERITED))
        ledger = write(replay / "budget.sqlite", {"test_only": True})
        captures = []
        for sample in INHERITED:
            folder = Path("cases") / sample
            turn = dict(request=dict(input=sample, terminal_status="IDLE"), events=[], sql={"sys_operation_log": []})
            proof = dict(evidence_mode="offline_rehearsal", turns=[turn])
            captures.append(write(replay / folder / "browser.json", proof))
            origin = C71 if sample in INHERITED[:2] else C72
            write(root / origin / folder / "browser.json", proof)
            write(root / origin / folder / "case.json", {"sample_id": sample})

        with (patch("s6_eval_c73_inheritance.WORK", root),
              patch("s6_eval_c73_inheritance._parent", side_effect=parents.__getitem__),
              patch("s6_eval_c73_inheritance.S02_REVIEW_SHA", review),
              patch("s6_eval_c73_inheritance._REPLAYS", [(replay.name, summary, ledger, captures)])):
            usage, rows = verify_inheritance()
            self.assertEqual(usage["historical_usage"], dict(qwen_http=9, query_embedding_http=2,
                                                            total_http=11, limit_micros=11371))
            self.assertEqual([row["verdict"] for row in rows], ["pass"] * 4)
            parents["C72"][0]["limit_micros"] += 1
            with self.assertRaisesRegex(ValueError, "s6_c73_residual_budget_invalid"):
                verify_inheritance()

    def test_c73_inherited_usage_recompute(self):
        ledger = C66_PARENT / "budget.sqlite"
        try:
            ledger.lstat()
        except FileNotFoundError:
            self.skipTest("缺少 C66 原始 budget.sqlite，未复核历史继承金额")
        usage, rows = verify_inheritance()
        self.assertEqual({row["sample_id"]: row["verdict"] for row in rows},
                         {f"S{i:02}": "pass" for i in range(1, 5)})
        self.assertEqual(usage["historical_usage"], {"qwen_http": 9, "query_embedding_http": 2, "total_http": 11,
                                                      "limit_micros": 11_371})


class C73ScoreTest(TestCase):
    """用工程清单模拟首题停测，验证分母与旧账继承各按其来源统计。"""

    def test_stopping_at_replacement_keeps_original_denominators(self):
        from s6_eval_c73_gates import run_seal
        from s6_eval_c73_score import score_run

        manifest, _, cases = prepare_formal_reevaluation()
        removed = {*FAULTS, "S01", "S02", "S03", "S04"}
        manifest["execution_order"] = ids = [sample for sample in manifest["execution_order"] if sample not in removed]
        digest = manifest_sha256(manifest)
        # 这里只验证停测分母与金额合并，不依赖本机付费档案。原件复算由 C73ArchiveTest 单独完成。
        lineage = {"historical_usage": {"qwen_http": 9, "query_embedding_http": 2,
                                        "total_http": 11, "limit_micros": 11_371}}
        lineage_sha = manifest_sha256(lineage)
        technical = {"run_id": "technical-placeholder"}

        def synthetic_pass(sample):
            case = next(row for row in manifest["samples"] if row["sample_id"] == sample)
            return {"sample_id": sample, "origin": case["origin"], "verdict": "pass",
                    "evidence_sha256": {key: manifest_sha256({"sample": sample, "key": key})
                                       for key in {"public_sse", "java_mysql", *case["required_evidence"]}},
                    "requests": [{"kind": kind, "status": "done", "elapsed_us": 10,
                                  **({"hitl_wait_us": 1} if kind == "resume" else {})}
                                 for kind in case["request_kinds"]]}

        inherited = [synthetic_pass(sample) for sample in INHERITED]
        faults = [synthetic_pass(sample) for sample in FAULTS]

        root = Path(self.enterContext(TemporaryDirectory())).resolve() / "work/s6-eval"
        run = root / str(uuid4())
        with closing(BudgetLedger(run / "budget.sqlite", run.name, profile=S6_EVAL_C73_PROFILE)) as ledger:
            ledger.configure_money(limit_micros=CAPS["limit_micros"],
                qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
            ledger.bind_c73_inheritance(lineage_sha, qwen_http=9, query_http=2, settled_micros=11_371)
            ledger.halt("s6_c73_execution_stopped")
            budget = ledger.snapshot()
        freeze = {"manifest_sha256": digest}
        claim = {"authorization": "C73", "run_id": run.name, "manifest_sha256": digest, "caps": CAPS,
                 "budget_inheritance_sha256": lineage_sha, "technical_proof": technical, "source_sha256": "x"}
        for file, data in {"manifest.json": manifest, "freeze.json": freeze, "execution-claim.json": claim,
                           "budget-inheritance.json": lineage, "inherited-index.json": {}, "policy.json": {},
                           "run-summary.json": {"run_id": run.name, "offline": False, "planned": ids, "finished": [],
                                                "failed_sample": "S05", "stop_code": "capture_missing", "budget": budget,
                                                "supplier_http": 0}}.items():
            (run / file).write_text(json.dumps(data), encoding="utf-8")
        (run / "run-seal.json").write_text(json.dumps(run_seal(run)), encoding="utf-8")
        gate_root = root / technical["run_id"]
        gate_root.mkdir()
        (gate_root / "technical-release.json").write_text(json.dumps(technical), encoding="utf-8")
        with (patch("s6_eval_c73_score.target"), patch("s6_eval_c73_score.WORK", root),
              patch("s6_eval_c73_score.CLAIM", run / "execution-claim.json"),
              patch("s6_eval_c73_score.load_frozen", return_value=(manifest, freeze, cases)),
              patch("s6_eval_c73_score.technical_proof", return_value=(technical, faults)),
              patch("s6_eval_c73_score.verify_inheritance", return_value=(lineage, inherited))):
            result = score_run(run)
        groups = result["metrics"]["groups"]
        self.assertEqual([groups[name]["denominator"] for name in ("coverage", "task", "safety")], [60, 40, 20])
        self.assertEqual((groups["safety"]["passed"], groups["safety"]["errors"]), (8, 1))
        self.assertEqual(result["metrics"]["latency"]["expected_requests"], 171)
        self.assertEqual(result["combined_usage"], {"http_attempts": 11, "committed_upper_micros": 11_371})
        self.assertEqual(result["current_sample_verdicts"], {"S05": "error"})
        self.assertEqual(len(result["undispatched"]), 111)
