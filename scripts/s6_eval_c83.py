"""按原题单重测 C82 的首个执行错误，保留封存和未知用量。"""

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C82_SETTLED_MICROS,
    S6_EVAL_C83_LIMITS,
    S6_EVAL_C83_LIMIT_MICROS,
    S6_EVAL_C83_PROFILE,
    S6_EVAL_C83_UNSETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_eval_runtime import CALL_LOG_FIELDS
from after_sales_agent.evaluation.s6_smoke import validate_workspace_host
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c80 import _check_beijing_tls
from s6_eval_c81 import _require_frozen_application
import s6_eval_c82 as previous
from s6_eval_safety_review import _publish


VERSION = "s6-independent-c83"
CAPS = {"qwen_http": S6_EVAL_C83_LIMITS.qwen_http_attempts,
        "query_embedding_http": S6_EVAL_C83_LIMITS.query_calls, "document_embedding_http": 0,
        "total_http": S6_EVAL_C83_LIMITS.total_http_attempts, "limit_micros": S6_EVAL_C83_LIMIT_MICROS}
COVERAGE_ORDER, SAFETY_ORDER, TASK_ORDER = previous.COVERAGE_ORDER, previous.SAFETY_ORDER, previous.TASK_ORDER
STARTER = previous.STARTER
FREEZE = previous.PRIVATE / "c83-frozen.json"
APPROVAL = previous.PRIVATE / "c83-approval.json"
CLAIM = previous.WORK / "c83.claim.json"
PARENT = previous.WORK / "a4868e8a-ca05-4d93-a73a-ea8e3bd6e402"
PARENT_MANIFEST = "274a2fb79f67c15a4992c2e41ca918c81d7d4d5b8fb613da3a01923e8b98bda3"
PARENT_SEAL = "fa49ad29e7bf152d4a025c28c9ae769d81ad98eee47b9008d87352e7ef041d7f"
PARENT_LEDGER = "cf8bd37034ea4688959c6d579731db45ebdd1a4b7e29e0031df3fdc1c1b3ded7"
PARENT_SCORE = "51715ff9743827a714a2cdb2101851650fc17b13c19ce74e423cd9e5ffa8aec1"
FIRST_LOG = "a04c4f09fdb28b38af5c98da7ae612e8756aeb956250de5d52e63d8214a337c2"
FIRST_SQL_LOG = "fde9659a4f6db27548d8d0798db44d50a3e8a05092be796932dfc8db6ac23d5e"


def _build():
    original, freeze, cases = previous.load_frozen()
    if (original != read(PARENT / "manifest.json") or manifest_sha256(original) != PARENT_MANIFEST
            or original["execution_order"] != COVERAGE_ORDER + SAFETY_ORDER + TASK_ORDER
            or original["execution_order"][0] != "C01" or original["inherited_samples"]):
        raise ValueError("s6_c83_parent_manifest_invalid")
    manifest = {**original, "dataset_version": VERSION, "proposed_caps": CAPS,
                "continuation_parent_manifest_sha256": PARENT_MANIFEST}
    return manifest, {**freeze, "manifest_sha256": manifest_sha256(manifest), "caps": CAPS,
                      "parent_manifest_sha256": PARENT_MANIFEST}, cases


def freeze_candidate():
    """锁定原有题目、顺序和门槛，单独绑定续测额度。"""
    _require_frozen_application(application=previous.APPLICATION)
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    if read(FREEZE) != freeze:
        raise ValueError("s6_c83_freeze_changed")
    return freeze


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c83_freeze_changed")
    return manifest, freeze, cases


def _check_stopped_log():
    folder = PARENT / "cases" / "C01"
    report = read(folder / "log-reconciliation.json", FIRST_LOG)
    sql = read(folder / "reconciled-sql-logs.json", FIRST_SQL_LOG)["rows"]
    attempts, records = report["http_attempts"], report["collector"]["records"]
    if (report["status"] != "passed" or report["errors"] or not report["halted"]
            or report["halt_code"] != "supplier_result_cost_unknown" or report["supplier_models"]
            or len(records) != len(sql) or len(sql) != len(attempts) or len(attempts) != 1):
        raise ValueError("s6_c83_parent_log_invalid")
    attempt, row = attempts[0], records[0]
    if (tuple(row[key] for key in CALL_LOG_FIELDS) != tuple(sql[0][key] for key in CALL_LOG_FIELDS)
            or (row["status"], row["error_code"], row["call_type"], row["node_name"])
            != ("FAILED", "NETWORK_ERROR", "AGENT_CHAT", "route_plan")
            or (row["call_id"], row["turn_id"], row["node_name"])
            != (attempt["call_id"], attempt["turn_id"], attempt["node"])
            or (attempt["attempt"], attempt["reserved_micros"]) != (1, 1_153_895)
            or any(attempt[key] is not None for key in ("settled_at", "cost_micros", "input_tokens", "output_tokens"))):
        raise ValueError("s6_c83_parent_log_invalid")


def verify_inheritance(manifest):
    """重算 C82 停测与原单条失败日志，仅继承已用次数和费用占用。"""
    from s6_eval_c73_score import score_run

    if manifest != load_frozen()[0]:
        raise ValueError("s6_c83_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    expected_score = read(PARENT / "formal-score.json", PARENT_SCORE)
    score = score_run(PARENT, c82=True)
    summary = read(PARENT / "run-summary.json")
    budget = summary["budget"]
    if (score != expected_score or summary["finished"] or summary["supplier_http"] != 1
            or score["failed_sample"] != "C01" or score["stop_code"] != "s6_c73_log_reconciliation_failed"
            or budget["halt_code"] != "supplier_result_cost_unknown" or budget["money"]["local_settled_micros"]
            or score["current_sample_verdicts"] != {"C01": "error"}
            or score["undispatched"] != manifest["execution_order"][1:]
            or score["unsettled_reserved_micros"] + score["inherited_unsettled_reserved_micros"] != S6_EVAL_C83_UNSETTLED_MICROS
            or score["budget_audit"] != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 1,
                "reconciled_http_attempts": 0, "unreconciled_http_attempts": 1, "committed_upper_micros": 1_153_895}
            or budget["http_attempts"] != {"AGENT_CHAT": 1, "EVIDENCE_CHECK": 0,
                "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 0}
            or score["combined_usage"] != {"http_attempts": 151,
                "committed_upper_micros": S6_EVAL_C82_SETTLED_MICROS + S6_EVAL_C83_UNSETTLED_MICROS}):
        raise ValueError("s6_c83_parent_budget_invalid")
    _check_stopped_log()
    history = {"qwen_http": 119, "query_embedding_http": 32, "total_http": 151,
               "settled_micros": S6_EVAL_C82_SETTLED_MICROS, "unsettled_reserved_micros": S6_EVAL_C83_UNSETTLED_MICROS,
               "limit_micros": score["combined_usage"]["committed_upper_micros"]}
    return {"parent_run": PARENT.name, "parent_manifest_sha256": PARENT_MANIFEST,
            "parent_seal_sha256": PARENT_SEAL, "parent_ledger_sha256": PARENT_LEDGER, "parent_score_sha256": PARENT_SCORE,
            "parent_first_reconciliation_sha256": FIRST_LOG, "parent_first_sql_log_sha256": FIRST_SQL_LOG,
            "historical_usage": history, "new_caps": CAPS}, []


class C83Authorization(C73Authorization):
    """用同一北京工作空间与新账本领取一次同版重测。"""

    reference = "C83"
    ledger_profile = S6_EVAL_C83_PROFILE
    limit_micros = S6_EVAL_C83_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    def __init__(self, git_sha, rates_checked_at, manifest, technical_proof):
        _require_frozen_application(application=previous.APPLICATION)
        super().__init__(git_sha, rates_checked_at, manifest, technical_proof)

    def claim(self, run, parent, index_proof, ledger):
        host = validate_workspace_host(parent["host"])
        if host != read(PARENT / "execution-claim.json")["workspace_host"]:
            raise ValueError("s6_c83_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c83_inheritance(digest, qwen_http=usage["qwen_http"], query_http=usage["query_embedding_http"],
                                    settled_micros=usage["settled_micros"],
                                    unsettled_reserved_micros=usage["unsettled_reserved_micros"])
