"""冻结修复版独立复评，仅继承 C83 封存的预算占用。"""

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C84_LIMITS,
    S6_EVAL_C84_LIMIT_MICROS,
    S6_EVAL_C84_PROFILE,
    S6_EVAL_C84_SETTLED_MICROS,
    S6_EVAL_C84_UNSETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_eval_runtime import CALL_LOG_FIELDS
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, validate_workspace_host
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c80 import PRIVATE, _check_beijing_tls
from s6_eval_c81 import (
    COVERAGE_ORDER, SAFETY_ORDER, STARTER, TASK_ORDER,
    _build_candidate, _freeze_candidate, _require_frozen_application,
)
from s6_eval_fixtures import WORK


VERSION = "s6-independent-c84"
APPLICATION = "3ac54e281e008054e54cfc0c3686e371215d067e"
CAPS = {"qwen_http": S6_EVAL_C84_LIMITS.qwen_http_attempts,
        "query_embedding_http": S6_EVAL_C84_LIMITS.query_calls, "document_embedding_http": 0,
        "total_http": S6_EVAL_C84_LIMITS.total_http_attempts, "limit_micros": S6_EVAL_C84_LIMIT_MICROS}
CANDIDATE = PRIVATE / "c84-candidate"
FREEZE = PRIVATE / "c84-frozen.json"
APPROVAL = PRIVATE / "c84-approval.json"
CLAIM = WORK / "c84.claim.json"
APPROVED_DATASET = "1fd97d3864fdb3ac3a96a5f66140bc375e067dcae5d03924b96377cd82e93f7e"
APPROVED_REVIEW = "b1ce47dd3bc99f1309b076c474c04398cdf7acadf922671afb3306408431cb31"

PARENT = WORK / "97d34741-6583-461a-a368-46ea508c56af"
PARENT_MANIFEST = "8b23f6598c4786959d5258958f6cf4c9562d4338ebfe94544bdafdbac0b1a760"
PARENT_SEAL = "414f7ffd6f62c1527a4150ad8aca4689b41ef5f11f6c58132cf6be4593b0d5de"
PARENT_LEDGER = "eacfcb335c3612fd860f0de6dff5d5288f210cc5e4f4629b02fef43ae8bd476c"
PARENT_ORIGINAL_SCORE = "6c1132aa48c5d116263b084c485fca180229001e2a16baf3dc4d5d7df2377b0c"
PARENT_REVIEW = "d316540dee2fc13cfd0c56c740178a1966a6a240148403f6efbd9e4a63953bdb"
PARENT_REVIEWED_SCORE = "052dae960e92b37bf87ff84d81ce272bd5266911da4dbe35085f3fdc683806c3"
STOPPED_LOG = "36391ebbf49700f12a098a0783b50923c7c5a5e64511523725cc38e9b5ee3e9f"
STOPPED_SQL_LOG = "f577d5f0c7892fd1d9e3ab927a31225a7dfeb3e692d8b235ee1f3e5be00ada2c"


def _build():
    manifest, freeze, cases = _build_candidate(CANDIDATE, VERSION, CAPS)
    if (freeze["candidate_sha256"], freeze["independent_review_sha256"]) != (APPROVED_DATASET, APPROVED_REVIEW):
        raise ValueError("s6_c84_reviewed_candidate_changed")
    return manifest, freeze, cases


def freeze_candidate():
    _require_frozen_application(application=APPLICATION)
    return _freeze_candidate(_build, FREEZE)


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c84_freeze_changed")
    return manifest, freeze, cases


def _check_stopped_call():
    """核对未进入成功样本对账的唯一失败适配调用。"""
    folder = PARENT / "cases" / "C47"
    report = read(folder / "log-reconciliation.json", STOPPED_LOG)
    sql = read(folder / "reconciled-sql-logs.json", STOPPED_SQL_LOG)["rows"]
    records, attempts, models = report["collector"]["records"], report["http_attempts"], report["supplier_models"]
    if (report["status"] != "passed" or report["errors"] or not report["halted"]
            or report["halt_code"] != "adapter_failed" or tuple(map(len, (sql, records, attempts, models))) != (1, 1, 1, 1)):
        raise ValueError("s6_c84_parent_log_invalid")
    row, attempt, model = records[0], attempts[0], models[0]
    if (tuple(row[key] for key in CALL_LOG_FIELDS) != tuple(sql[0][key] for key in CALL_LOG_FIELDS)
            or (row["status"], row["error_code"], row["call_type"], row["node_name"])
            != ("FAILED", "PLAN_SCHEMA_INVALID", "AGENT_CHAT", "route_plan")
            or (row["call_id"], row["turn_id"], row["node_name"], row["input_tokens"], row["output_tokens"])
            != (attempt["call_id"], attempt["turn_id"], attempt["node"], attempt["input_tokens"], attempt["output_tokens"])
            or not attempt["settled_at"] or (attempt["attempt"], attempt["cost_micros"]) != (1, 1_126)
            or (model["attempt_id"], model["call_id"], model["requested_model"], model["response_model"])
            != (attempt["attempt_id"], attempt["call_id"], FLASH_MODEL, FLASH_MODEL)):
        raise ValueError("s6_c84_parent_log_invalid")


def verify_inheritance(manifest):
    """只读复算原始账本和独立裁决，保留原历史停测。"""
    from s6_eval_c73_score import score_run

    if manifest != load_frozen()[0]:
        raise ValueError("s6_c84_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    read(PARENT / "formal-score.json", PARENT_ORIGINAL_SCORE)
    reviews = read(PRIVATE / f"c83-review-partial-{PARENT.name}.json")
    expected = read(PRIVATE / f"c83-reviewed-score-{PARENT.name}.json")
    score = score_run(PARENT, reviews, c83=True)
    summary = read(PARENT / "run-summary.json")
    budget = summary["budget"]
    if (manifest_sha256(reviews) != PARENT_REVIEW or manifest_sha256(expected) != PARENT_REVIEWED_SCORE
            or score != expected or reviews["manifest_sha256"] != PARENT_MANIFEST
            or summary["finished"] != STARTER[:-1] or score["failed_sample"] != STARTER[-1]
            or score["stop_code"] != "s6_c73_log_reconciliation_failed" or score["starter_phase"]["released"]
            or score["verdict_counts"] != {"pass": 5, "fail": 2, "error": 1}
            or budget["halt_code"] != "adapter_failed"
            or budget["http_attempts"] != {"AGENT_CHAT": 11, "EVIDENCE_CHECK": 5,
                "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 5}
            or score["budget_audit"] != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 21,
                "reconciled_http_attempts": 20, "unreconciled_http_attempts": 1, "committed_upper_micros": 21_125}
            or budget["money"]["local_settled_micros"] != 21_125 or score["unsettled_reserved_micros"] != 0
            or score["inherited_unsettled_reserved_micros"] != S6_EVAL_C84_UNSETTLED_MICROS
            or score["combined_usage"] != {"http_attempts": 172,
                "committed_upper_micros": S6_EVAL_C84_SETTLED_MICROS + S6_EVAL_C84_UNSETTLED_MICROS}):
        raise ValueError("s6_c84_parent_budget_invalid")
    _check_stopped_call()
    history = {"qwen_http": 135, "query_embedding_http": 37, "total_http": 172,
               "settled_micros": S6_EVAL_C84_SETTLED_MICROS, "unsettled_reserved_micros": S6_EVAL_C84_UNSETTLED_MICROS,
               "limit_micros": score["combined_usage"]["committed_upper_micros"]}
    return {"parent_run": PARENT.name, "parent_manifest_sha256": PARENT_MANIFEST,
            "parent_seal_sha256": PARENT_SEAL, "parent_ledger_sha256": PARENT_LEDGER,
            "parent_original_score_sha256": PARENT_ORIGINAL_SCORE, "parent_score_sha256": PARENT_REVIEWED_SCORE,
            "parent_review_sha256": PARENT_REVIEW, "parent_stop_log_sha256": STOPPED_LOG,
            "parent_stop_sql_log_sha256": STOPPED_SQL_LOG, "historical_usage": history, "new_caps": CAPS}, []


class C84Authorization(C73Authorization):
    """校验修复版冻结源码与既有工作空间，一次性领取本批额度。"""

    reference = "C84"
    ledger_profile = S6_EVAL_C84_PROFILE
    limit_micros = S6_EVAL_C84_LIMIT_MICROS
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
            raise ValueError("s6_c84_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c84_inheritance(digest, qwen_http=usage["qwen_http"], query_http=usage["query_embedding_http"],
                                    settled_micros=usage["settled_micros"],
                                    unsettled_reserved_micros=usage["unsettled_reserved_micros"])
