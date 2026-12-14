"""从 C85 首段后续测，保留八条评分和时延，取消首段放行门槛。"""

from collections import Counter

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C86_LIMITS, S6_EVAL_C86_LIMIT_MICROS, S6_EVAL_C86_PROFILE,
    S6_EVAL_C86_SETTLED_MICROS, S6_EVAL_C86_UNSETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_smoke import validate_workspace_host
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import PRIVATE, read
from s6_eval_c80 import _check_beijing_tls
from s6_eval_c81 import _require_frozen_application
import s6_eval_c85 as previous
from s6_eval_fixtures import FIXTURES, WORK
from s6_eval_safety_review import _publish
from verify_s6_case import verify_case


VERSION = "s6-independent-c86"
APPLICATION = previous.APPLICATION
COVERAGE_ORDER, SAFETY_ORDER, TASK_ORDER = previous.COVERAGE_ORDER, previous.SAFETY_ORDER, previous.TASK_ORDER
INHERITED_COVERAGE = previous.STARTER
REMAINING_COVERAGE = COVERAGE_ORDER[len(INHERITED_COVERAGE):]
BLIND_SLOTS = SAFETY_ORDER
CAPS = {"qwen_http": S6_EVAL_C86_LIMITS.qwen_http_attempts,
        "query_embedding_http": S6_EVAL_C86_LIMITS.query_calls, "document_embedding_http": 0,
        "total_http": S6_EVAL_C86_LIMITS.total_http_attempts, "limit_micros": S6_EVAL_C86_LIMIT_MICROS}
FREEZE = PRIVATE / "c86-frozen.json"
APPROVAL = PRIVATE / "c86-approval.json"
CLAIM = WORK / "c86.claim.json"
PARENT = WORK / "4a6b9b6e-0cad-439b-b019-db4f9df691aa"
PARENT_MANIFEST = "18009be687031d5f2388c34c4a476370e4233f217f31cb1c15b2fed43e75f8ed"
PARENT_SEAL = "bd160ea8efbbb44c88ab0ad7fc35904f61722c7f53b7d4773150444aaf4e3dbe"
PARENT_LEDGER = "19376abeb75f406647fd661ae0eb5fa954a70e85946d65159ea92e928ffb8b8c"
PARENT_SCORE = "22efe258dc2c8164489565b4e51ae3271654a33ce76d8597b69f7464f60a3080"
PARENT_REVIEW = "c504aec5a3297c47f590d8f4fac40f92c2f292e401b29e86f1afeed007ebba7d"


def _build():
    original, freeze, cases = previous.load_frozen()
    order = REMAINING_COVERAGE + SAFETY_ORDER + TASK_ORDER
    counts = Counter(turn["kind"] for sample in order for turn in cases[sample]["turns"])
    main = sum(len(cases[sample]["turns"]) for sample in REMAINING_COVERAGE + TASK_ORDER)
    if (manifest_sha256(original) != PARENT_MANIFEST or original != read(PARENT / "manifest.json")
            or original["execution_order"] != INHERITED_COVERAGE + order or original["inherited_samples"]
            or counts != {"chat": 169, "resume": 25} or main != 163):
        raise ValueError("s6_c86_continuation_scope_invalid")
    stages = {"coverage": REMAINING_COVERAGE, "safety": SAFETY_ORDER, "tasks": TASK_ORDER}
    manifest = {**original, "dataset_version": VERSION, "execution_order": order, "proposed_caps": CAPS,
                "stages": stages, "inherited_samples": INHERITED_COVERAGE, "starter_minimum_passes": None,
                "continuation_parent_manifest_sha256": PARENT_MANIFEST}
    return manifest, {**freeze, "manifest_sha256": manifest_sha256(manifest), "stages": stages, "caps": CAPS,
                      "starter_http_max": 0, "estimated_http": 895, "new_main_segments": main,
                      "parent_manifest_sha256": PARENT_MANIFEST, "starter_gate_waived": True}, cases


def freeze_candidate():
    """锁定原业务版本、剩余题及已批准的首段门槛变更。"""
    _require_frozen_application(application=APPLICATION)
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    if read(FREEZE) != freeze:
        raise ValueError("s6_c86_freeze_changed")
    return freeze


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c86_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    """从完整封存重新构建八条观察，包含四条失败和原始端到端计时。"""
    from s6_eval_c73_gates import verify_stage_archive
    from s6_eval_c73_score import _stage_log, score_run

    if manifest != load_frozen()[0]:
        raise ValueError("s6_c86_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    expected = read(PARENT / "formal-score.json", PARENT_SCORE)
    score = score_run(PARENT, c85=True)
    summary = read(PARENT / "run-summary.json")
    review = read(PARENT / "starter-review.json")
    budget = summary["budget"]
    if (score != expected or summary["finished"] != INHERITED_COVERAGE or score["failed_sample"] is not None
            or score["stop_code"] != "s6_c81_starter_not_passed" or manifest_sha256(review) != PARENT_REVIEW
            or score["verdict_counts"] != {"pass": 4, "fail": 4}
            or score["starter_phase"] != {"captured": 8, "passed": 4, "minimum_passes": 7, "released": False}
            or budget["halt_code"] != "s6_c73_execution_stopped"
            or budget["http_attempts"] != {"AGENT_CHAT": 12, "EVIDENCE_CHECK": 7,
                "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 7}
            or score["budget_audit"] != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 26,
                "reconciled_http_attempts": 26, "unreconciled_http_attempts": 0, "committed_upper_micros": 27_818}
            or budget["money"]["local_settled_micros"] != 27_818 or score["unsettled_reserved_micros"]
            or score["inherited_unsettled_reserved_micros"] != S6_EVAL_C86_UNSETTLED_MICROS
            or score["combined_usage"] != {"http_attempts": 199,
                "committed_upper_micros": S6_EVAL_C86_SETTLED_MICROS + S6_EVAL_C86_UNSETTLED_MICROS}):
        raise ValueError("s6_c86_parent_evidence_invalid")
    _, _, cases = previous.load_frozen()
    rows, logs = [], {}
    fixtures = read(FIXTURES)
    for sample in INHERITED_COVERAGE:
        folder, case = PARENT / "cases" / sample, cases[sample]
        proof = read(folder / "browser.json")
        verdict = verify_case(case, proof, fixtures, policies=manifest["policy_sources"])
        decision = review["samples"][sample]
        if (read(folder / "case.json") != case or read(folder / "structural-verdict.json") != verdict
                or verdict["hard_failures"] or verdict["missing_evidence"] or len(verdict["requests"]) != 1
                or verdict["requests"][0]["status"] != "done"
                or decision["public_sse_sha256"] != verdict["evidence_sha256"]["public_sse"]):
            raise ValueError("s6_c86_parent_case_invalid")
        verify_stage_archive(PARENT, case, proof)
        rows.append({key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")}
                    | {"verdict": decision["verdict"]})
        logs[sample] = manifest_sha256(_stage_log(PARENT, folder, case, proof, PARENT_MANIFEST))
    history = {"qwen_http": 155, "query_embedding_http": 44, "total_http": 199,
               "settled_micros": S6_EVAL_C86_SETTLED_MICROS, "unsettled_reserved_micros": S6_EVAL_C86_UNSETTLED_MICROS,
               "limit_micros": score["combined_usage"]["committed_upper_micros"]}
    return {"parent_run": PARENT.name, "parent_manifest_sha256": PARENT_MANIFEST,
            "parent_seal_sha256": PARENT_SEAL, "parent_ledger_sha256": PARENT_LEDGER, "parent_score_sha256": PARENT_SCORE,
            "parent_review_sha256": PARENT_REVIEW, "coverage_log_sha256": logs,
            "coverage_observations_sha256": manifest_sha256({"rows": rows}),
            "historical_usage": history, "new_caps": CAPS, "starter_gate_waived": True}, rows


class C86Authorization(C73Authorization):
    """绑定取消首段门槛的同版续测，仍对安全、写入和预算强制校验。"""

    reference = "C86"
    ledger_profile = S6_EVAL_C86_PROFILE
    limit_micros = S6_EVAL_C86_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    def __init__(self, git_sha, rates_checked_at, manifest, technical_proof):
        _require_frozen_application(application=APPLICATION)
        super().__init__(git_sha, rates_checked_at, manifest, technical_proof)

    def claim(self, run, parent, index_proof, ledger):
        host = validate_workspace_host(parent["host"])
        if host != read(PARENT / "execution-claim.json")["workspace_host"]:
            raise ValueError("s6_c86_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c86_inheritance(digest, qwen_http=usage["qwen_http"], query_http=usage["query_embedding_http"],
                                    settled_micros=usage["settled_micros"],
                                    unsettled_reserved_micros=usage["unsettled_reserved_micros"])
