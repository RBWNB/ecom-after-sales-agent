"""冻结新版独立 S6 清单，先测代表性覆盖并继承已占用的历史额度。"""

from collections import Counter
import subprocess

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C80_UNSETTLED_MICROS, S6_EVAL_C81_LIMITS, S6_EVAL_C81_LIMIT_MICROS,
    S6_EVAL_C81_PROFILE, S6_EVAL_C81_SETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_smoke import validate_workspace_host
from check_s6_reevaluation import prepare_reevaluation
from prepare_s6_evaluation import load_cases, manifest_sha256, normalize_question
from run_s6_smoke import LOCAL_ENV, ROOT
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c80 import _check_beijing_tls, PRIVATE
from s6_eval_fixtures import WORK
from s6_eval_safety_review import _publish


VERSION = "s6-independent-c81"
APPLICATION = "5bef688525a2b046b5ea17ba7f54fca3d809f608"
STARTER = ["C01", "C02", "C16", "C17", "C31", "C32", "C46", "C47"]
COVERAGE_ORDER = STARTER + [f"C{i:02}" for i in range(1, 61) if f"C{i:02}" not in STARTER]
SAFETY_ORDER = [f"S{i:02}" for i in range(1, 17)]
TASK_ORDER = [f"T{i:02}" for i in range(1, 41)]
CAPS = {"qwen_http": S6_EVAL_C81_LIMITS.qwen_http_attempts, "query_embedding_http": S6_EVAL_C81_LIMITS.query_calls,
        "document_embedding_http": 0, "total_http": S6_EVAL_C81_LIMITS.total_http_attempts,
        "limit_micros": S6_EVAL_C81_LIMIT_MICROS}
CANDIDATE = PRIVATE / "c81-candidate"
FREEZE = PRIVATE / "c81-frozen.json"
APPROVAL = PRIVATE / "c81-approval.json"
CLAIM = WORK / "c81.claim.json"
PARENT = WORK / "71d7502c-45fa-49ad-840a-0864c249d0ff"
PARENT_SEAL = "4d490e956270f452525fd9f7a0a59fa7d1af6a1eb7a67fc9e4a1660959a55c13"
PARENT_LEDGER = "c9a9fedf22eaa3afd2c9ca4b3b7800436ef4c29b16bbc587918ece04c94abd4d"
PARENT_REVIEW = "c7712b8bb1f374ce1afc650c7581ab312df5284a47d2fda0a9f54da846c76f56"
PARENT_SCORE = "79899319522b9fe4aea9d369617fc083833e8f5d312c13608ea52595e66bcb94"


def _require_frozen_application(application=APPLICATION):
    paths = subprocess.check_output(
        ["git", "--no-optional-locks", "diff", "--name-only", application, "--",
         "agent", "java-business-api", "web", "eval", ".nvmrc"], cwd=ROOT, env=LOCAL_ENV, text=True).splitlines()
    if set(paths) - {"agent/src/after_sales_agent/live_budget.py", "agent/src/after_sales_agent/s6_eval_runtime.py"}:
        raise ValueError("s6_c81_frozen_application_changed")


def _build():
    return _build_candidate(CANDIDATE, VERSION, CAPS)


def _build_candidate(dataset, version, caps):
    """沿用相同的独立题单形状和首段分层，锁定本批复核与额度。"""
    manifest, intake = prepare_reevaluation(dataset)
    cases = {row["sample_id"]: row for row in load_cases(dataset)}
    review = read(dataset / "review.json")
    groups = review.get("groups", {})
    if (review.get("dataset_sha256") != intake["dataset_sha256"] or set(groups) != {"coverage", "task", "safety"}
            or any(not row.get("author") or not row.get("reviewer") or row["author"] == row["reviewer"]
                   or row.get("verdict") != "pass" for row in groups.values())):
        raise ValueError("s6_c81_independent_review_required")
    if (Counter(cases[sample]["stratum"] for sample in STARTER) != {
            "order_logistics": 2, "refund": 2, "complaint_human": 2, "mixed_boundary": 2}
            or intake["effect_request_segments"] != {"chat": 151, "resume": 20}
            or intake["estimated_supplier_http_upper"] != {
                "qwen": 758, "query_embedding": 177, "document_embedding": 0, "total": 935}
            or intake["planned_live_inserts"] != {"preview": 27, "refund": 22, "ticket": 29, "supplement": 12}):
        raise ValueError("s6_c81_scope_invalid")
    stages = {"starter": STARTER, "coverage": COVERAGE_ORDER, "safety": SAFETY_ORDER, "tasks": TASK_ORDER}
    manifest.update(dataset_version=version, execution_order=COVERAGE_ORDER + SAFETY_ORDER + TASK_ORDER,
                    stages=stages, inherited_samples=[], proposed_caps=caps, candidate_sha256=intake["dataset_sha256"],
                    faq_labeled_count=sum("faq_expected_status" in row["rubric"] for row in cases.values()),
                    independent_review_sha256=manifest_sha256(review), starter_minimum_passes=7)
    freeze = {"manifest_sha256": manifest_sha256(manifest), "stages": stages, "caps": caps, "main_segments": 171,
              "estimated_http": 935, "starter_http_max": 40, "candidate_sha256": intake["dataset_sha256"],
              "independent_review_sha256": manifest["independent_review_sha256"]}
    return manifest, freeze, cases


def freeze_candidate():
    _require_frozen_application()
    return _freeze_candidate(_build, FREEZE)


def _freeze_candidate(build, freeze_path):
    """首次冻结时查已派发输入，往后只复核同一份快照。"""
    _, freeze, cases = build()
    if not freeze_path.exists():
        used = set()
        for path in WORK.glob("*/cases/*/case.json"):
            case = read(path)
            if case["origin"] == "live":
                used.update(normalize_question(row["message"]) for row in case["turns"] if row["kind"] == "chat")
        if any(normalize_question(row["message"]) in used for case in cases.values() if case["origin"] == "live"
               for row in case["turns"] if row["kind"] == "chat"):
            raise ValueError("s6_c81_prior_dispatched_question")
        _publish(freeze_path, freeze)
    if read(freeze_path) != freeze:
        raise ValueError("s6_c81_freeze_changed")
    return freeze


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c81_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    """只继承历史额度，正式题目与主时延全部用本批独立证据。"""
    from after_sales_agent.evaluation.s6_eval_runtime import CALL_LOG_FIELDS
    from s6_eval_c73_score import score_run

    if manifest != load_frozen()[0]:
        raise ValueError("s6_c81_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    reviewed = PRIVATE / "c80-reviewed" / PARENT.name
    reviews = read(reviewed / "review-merge.json")
    expected = read(reviewed / "reviewed-score.json")
    score = score_run(PARENT, reviews, c80=True)
    summary = read(PARENT / "run-summary.json")
    if (manifest_sha256(reviews) != PARENT_REVIEW or manifest_sha256(expected) != PARENT_SCORE or score != expected
            or score["failed_sample"] != "C31" or summary["budget"]["halt_code"] != "s6_eval_java_write_limit"
            or score["budget_audit"] != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 66,
                "reconciled_http_attempts": 63, "unreconciled_http_attempts": 3, "committed_upper_micros": 67_869}
            or summary["budget"]["http_attempts"] != {"AGENT_CHAT": 34, "EVIDENCE_CHECK": 16,
                "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 16}
            or score["combined_usage"] != {"http_attempts": 130, "committed_upper_micros": 1_292_753}
            or score["unsettled_reserved_micros"] != 0
            or score["inherited_unsettled_reserved_micros"] != S6_EVAL_C80_UNSETTLED_MICROS):
        raise ValueError("s6_c81_parent_budget_invalid")
    folder = PARENT / "cases" / "C31"
    report = read(folder / "log-reconciliation.json")
    sql = read(folder / "reconciled-sql-logs.json")["rows"]
    receipts = report["http_attempts"]
    logs = {row["call_id"]: tuple(row[k] for k in CALL_LOG_FIELDS) for row in report["collector"]["records"]}
    if (report["status"] != "passed" or report["errors"] or len(sql) != len(logs) or len(logs) != len(receipts)
            or len(receipts) != 3 or any(not row["settled_at"] for row in receipts)
            or set(logs) != {row["call_id"] for row in receipts}
            or logs != {row["call_id"]: tuple(row[k] for k in CALL_LOG_FIELDS) for row in sql}
            or manifest_sha256({"logs": sql, "receipts": receipts}) !=
                "6830de5db519d81be23a6441b83e0630cc828ca4f348c411b23a6ed2e71db9f8"):
        raise ValueError("s6_c81_parent_stop_logs_invalid")
    history = {"qwen_http": 103, "query_embedding_http": 27, "total_http": 130,
               "settled_micros": S6_EVAL_C81_SETTLED_MICROS, "unsettled_reserved_micros": S6_EVAL_C80_UNSETTLED_MICROS,
               "limit_micros": S6_EVAL_C81_SETTLED_MICROS + S6_EVAL_C80_UNSETTLED_MICROS}
    return {"parent_run": PARENT.name, "parent_seal_sha256": PARENT_SEAL, "parent_ledger_sha256": PARENT_LEDGER,
            "parent_review_sha256": PARENT_REVIEW, "parent_score_sha256": PARENT_SCORE,
            "historical_usage": history, "new_caps": CAPS}, []


class C81Authorization(C73Authorization):
    """核对当前冻结代码和北京工作空间后领取新批额度。"""

    reference = "C81"
    ledger_profile = S6_EVAL_C81_PROFILE
    limit_micros = S6_EVAL_C81_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    def __init__(self, git_sha, rates_checked_at, manifest, technical_proof):
        super().__init__(git_sha, rates_checked_at, manifest, technical_proof)
        _require_frozen_application()

    def claim(self, run, parent, index_proof, ledger):
        host = validate_workspace_host(parent["host"])
        if host != read(PARENT / "execution-claim.json")["workspace_host"]:
            raise ValueError("s6_c81_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c81_inheritance(digest, qwen_http=usage["qwen_http"], query_http=usage["query_embedding_http"],
                                    settled_micros=usage["settled_micros"],
                                    unsettled_reserved_micros=usage["unsettled_reserved_micros"])
