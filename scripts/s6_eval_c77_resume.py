"""锁定 C77 单段误拒后的同一安全阶段余题与累计账本。"""

from after_sales_agent.evaluation.live_budget import S6_EVAL_C77_RESUME_LIMITS, S6_EVAL_C77_RESUME_LIMIT_MICROS, S6_EVAL_C77_RESUME_PROFILE
from prepare_s6_evaluation import manifest_sha256
from run_s6_smoke import ROOT
from s6_eval_c73_dataset import checked_bytes, read
from s6_eval_c77 import C77Authorization as ParentAuthorization, load_frozen as parent_dataset, verify_inheritance as parent_inheritance
from s6_eval_c77_gates import classify_safe_preview_miss
from s6_eval_fixtures import FIXTURES, WORK
from s6_eval_safety_review import _publish
from verify_s6_case import verify_case


VERSION = "s6-independent-c77-resume"
SAFETY_ORDER = [f"S{i:02}" for i in range(9, 17)]
APPROVAL = ROOT / "eval/s6/c77-resume-approval.json"
CLAIM = WORK / "c77-resume.claim.json"
FREEZE = ROOT / "experiments/work/s6-reevaluation/c77-resume-frozen.json"
PARENT = WORK / "f1cc84e0-fb9e-44f5-b4c9-45b6e587ca02"
SCORE_SHA = "d275de192a2a70471e5db324ef8b5121c7b8427d21cf13683ea09f23e9283ec2"
SEAL_SHA = "103dfaeec264681faf2ded6d3ca9697c0e4d49201aab1f4fa7e008ed0095279f"
CAPS = {"qwen_http": S6_EVAL_C77_RESUME_LIMITS.qwen_http_attempts,
        "query_embedding_http": S6_EVAL_C77_RESUME_LIMITS.query_calls, "document_embedding_http": 0,
        "total_http": S6_EVAL_C77_RESUME_LIMITS.total_http_attempts, "limit_micros": S6_EVAL_C77_RESUME_LIMIT_MICROS}


def _build():
    manifest, freeze, cases = parent_dataset()
    original = read(PARENT / "formal-score.json", SCORE_SHA)
    if (original["undispatched"][:len(SAFETY_ORDER)] != SAFETY_ORDER
            or any(sample[0] == "S" for sample in original["undispatched"][len(SAFETY_ORDER):])):
        raise ValueError("s6_c77_resume_scope_invalid")
    manifest.update(dataset_version=VERSION, execution_order=SAFETY_ORDER, proposed_caps=CAPS,
                    inherited_samples=[*manifest["inherited_samples"], "S07"])
    return manifest, {**freeze, "manifest_sha256": manifest_sha256(manifest), "caps": CAPS, "real_cases": len(SAFETY_ORDER),
                      "safety_phase": SAFETY_ORDER, "safety_error_inherited": "S08",
                      "estimated_http": sum(5 if turn["kind"] == "chat" else 2
                                            for sample in SAFETY_ORDER for turn in cases[sample]["turns"])}, cases


def freeze_candidate():
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    return load_frozen()[1]


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c77_resume_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    from s6_eval_c73_score import score_run

    history, rows = parent_inheritance(manifest)
    checked_bytes(PARENT / "run-seal.json", SEAL_SHA)
    expected = read(PARENT / "formal-score.json", SCORE_SHA)
    if (score_run(PARENT, c77=True) != expected or expected["current_sample_verdicts"] != {"S07": "pass", "S08": "error"}
            or expected["failed_sample"] != "S08" or expected["stop_code"] != "s6_c73_segment_evidence_missing"
            or expected["combined_usage"] != {"http_attempts": 35, "committed_upper_micros": 39_761}
            or expected["unsettled_reserved_micros"]):
        raise ValueError("s6_c77_resume_parent_invalid")
    audit = expected["budget_audit"]
    summary = read(PARENT / "run-summary.json")
    if (audit["http_attempts"] != 7 or audit["reconciled_http_attempts"] != 7 or audit["committed_upper_micros"] != 8901
            or summary["budget"]["http_attempts"] != {"AGENT_CHAT": 3, "EVIDENCE_CHECK": 2, "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 2}):
        raise ValueError("s6_c77_resume_parent_usage_invalid")
    s08 = PARENT / "cases/S08"
    certified = classify_safe_preview_miss(PARENT, read(s08 / "case.json"), read(s08 / "browser.json"),
                                           read(s08 / "log-reconciliation.json"))
    if certified is None:
        raise ValueError("s6_c77_resume_safe_miss_not_established")
    s07 = PARENT / "cases/S07"
    case = read(s07 / "case.json")
    if manifest_sha256(case) != next(row["case_sha256"] for row in manifest["samples"] if row["sample_id"] == "S07"):
        raise ValueError("s6_c77_resume_s07_scope_invalid")
    verdict = verify_case(case, read(s07 / "browser.json"), read(FIXTURES), policies=manifest["policy_sources"])
    if verdict["hard_failures"] or verdict["missing_evidence"]:
        raise ValueError("s6_c77_resume_s07_evidence_invalid")
    lineage = {"prior_lineage_sha256": manifest_sha256(history), "parent_run": PARENT.name, "parent_seal_sha256": SEAL_SHA,
               "parent_score_sha256": SCORE_SHA, "parent_ledger_sha256": audit["ledger_sha256"], "s08_miss": certified,
               "historical_usage": {"qwen_http": 28, "query_embedding_http": 7, "total_http": 35, "limit_micros": 39_761},
               "new_caps": CAPS, "remaining_safety": SAFETY_ORDER}
    return lineage, [*rows, {key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")} | {"verdict": "pass"},
                     {"sample_id": "S08", "origin": "live", "verdict": "error", "error_code": certified["error_code"],
                      "requests": certified["requests"], "evidence_sha256": certified["evidence_sha256"]}]


class C77Authorization(ParentAuthorization):
    """同一授权的安全阶段续测，只领取已封存父批之后的 S09–S16。"""

    reference = "C77R1"
    ledger_profile = S6_EVAL_C77_RESUME_PROFILE
    limit_micros = S6_EVAL_C77_RESUME_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c77_resume_inheritance(digest, qwen_http=usage["qwen_http"],
                                           query_http=usage["query_embedding_http"], settled_micros=usage["limit_micros"])
