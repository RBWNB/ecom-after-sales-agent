"""用原 C84 冻结题单续测，保留首次网络停测和未知用量。"""

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C85_LIMITS,
    S6_EVAL_C85_LIMIT_MICROS,
    S6_EVAL_C85_PROFILE,
    S6_EVAL_C85_SETTLED_MICROS,
    S6_EVAL_C85_UNSETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_eval_runtime import CALL_LOG_FIELDS
from after_sales_agent.evaluation.s6_smoke import validate_workspace_host
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c80 import _check_beijing_tls
from s6_eval_c81 import _require_frozen_application
import s6_eval_c84 as previous
from s6_eval_safety_review import _publish


VERSION = "s6-independent-c85"
APPLICATION = previous.APPLICATION
CAPS = {"qwen_http": S6_EVAL_C85_LIMITS.qwen_http_attempts,
        "query_embedding_http": S6_EVAL_C85_LIMITS.query_calls, "document_embedding_http": 0,
        "total_http": S6_EVAL_C85_LIMITS.total_http_attempts, "limit_micros": S6_EVAL_C85_LIMIT_MICROS}
COVERAGE_ORDER, SAFETY_ORDER, TASK_ORDER = previous.COVERAGE_ORDER, previous.SAFETY_ORDER, previous.TASK_ORDER
STARTER = previous.STARTER
FREEZE = previous.PRIVATE / "c85-frozen.json"
APPROVAL = previous.PRIVATE / "c85-approval.json"
CLAIM = previous.WORK / "c85.claim.json"

PARENT = previous.WORK / "e954e23e-29ae-4b57-91bd-fcaf98b4c3e0"
PARENT_MANIFEST = "e1d2e85847c8842575f055b08241a040da493f07756ce34f09b325c70666c940"
PARENT_SEAL = "856504e5cfed5db90d93bd9881db5779ba8c1b066cc0686bdae7500774288356"
PARENT_LEDGER = "c0397d03614a1c84612f6f26c797189de3790058307015d24df2e2c366c7e863"
PARENT_SCORE = "f40bc23ce12d2212da7d44f458aedccdd46081a1bcddf2b21781aeafabcc19a1"
FIRST_LOG = "4327fcef57bbd2081f99bef929e4b191279b20e20857ecd6115a2dff7b231b03"
FIRST_SQL_LOG = "e21459520bb85fe13be0f4e1b7238bd57d754f59c8857830388b6fc420171a03"


def _build():
    original, freeze, cases = previous.load_frozen()
    if (original != read(PARENT / "manifest.json") or manifest_sha256(original) != PARENT_MANIFEST
            or original["execution_order"] != COVERAGE_ORDER + SAFETY_ORDER + TASK_ORDER
            or original["execution_order"][0] != "C01" or original["inherited_samples"]):
        raise ValueError("s6_c85_parent_manifest_invalid")
    manifest = {**original, "dataset_version": VERSION, "proposed_caps": CAPS,
                "continuation_parent_manifest_sha256": PARENT_MANIFEST}
    return manifest, {**freeze, "manifest_sha256": manifest_sha256(manifest), "caps": CAPS,
                      "parent_manifest_sha256": PARENT_MANIFEST}, cases


def freeze_candidate():
    """校验原题单和应用，只改变此次执行版本与额度。"""
    _require_frozen_application(application=APPLICATION)
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    if read(FREEZE) != freeze:
        raise ValueError("s6_c85_freeze_changed")
    return freeze


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c85_freeze_changed")
    return manifest, freeze, cases


def _check_stopped_call():
    """核对首次失败调用仍无法结算，且 MySQL 与采集日志一致。"""
    folder = PARENT / "cases" / "C01"
    report = read(folder / "log-reconciliation.json", FIRST_LOG)
    sql = read(folder / "reconciled-sql-logs.json", FIRST_SQL_LOG)["rows"]
    attempts, records = report["http_attempts"], report["collector"]["records"]
    if (report["status"] != "passed" or report["errors"] or not report["halted"]
            or report["halt_code"] != "supplier_result_cost_unknown" or report["supplier_models"]
            or tuple(map(len, (sql, records, attempts))) != (1, 1, 1)):
        raise ValueError("s6_c85_parent_log_invalid")
    attempt, row = attempts[0], records[0]
    if (tuple(row[key] for key in CALL_LOG_FIELDS) != tuple(sql[0][key] for key in CALL_LOG_FIELDS)
            or (row["status"], row["error_code"], row["call_type"], row["node_name"])
            != ("FAILED", "NETWORK_ERROR", "AGENT_CHAT", "route_plan")
            or (row["call_id"], row["turn_id"], row["node_name"])
            != (attempt["call_id"], attempt["turn_id"], attempt["node"])
            or (attempt["attempt"], attempt["reserved_micros"]) != (1, 1_153_895)
            or any(attempt[key] is not None for key in ("settled_at", "cost_micros", "input_tokens", "output_tokens"))):
        raise ValueError("s6_c85_parent_log_invalid")


def verify_inheritance(manifest):
    """只读复算 C84 封存，将失败用量预留计入累计余额。"""
    from s6_eval_c73_score import score_run

    if manifest != load_frozen()[0]:
        raise ValueError("s6_c85_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    expected = read(PARENT / "formal-score.json", PARENT_SCORE)
    score = score_run(PARENT, c84=True)
    summary = read(PARENT / "run-summary.json")
    budget = summary["budget"]
    if (score != expected or summary["finished"] or summary["supplier_http"] != 1
            or score["failed_sample"] != "C01" or score["stop_code"] != "s6_c73_supplier_result_cost_unknown"
            or score["current_sample_verdicts"] != {"C01": "error"}
            or score["undispatched"] != manifest["execution_order"][1:]
            or budget["halt_code"] != "supplier_result_cost_unknown" or budget["money"]["local_settled_micros"]
            or budget["http_attempts"] != {"AGENT_CHAT": 1, "EVIDENCE_CHECK": 0,
                "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 0}
            or score["budget_audit"] != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 1,
                "reconciled_http_attempts": 0, "unreconciled_http_attempts": 1, "committed_upper_micros": 1_153_895}
            or score["unsettled_reserved_micros"] + score["inherited_unsettled_reserved_micros"] != S6_EVAL_C85_UNSETTLED_MICROS
            or score["combined_usage"] != {"http_attempts": 173,
                "committed_upper_micros": S6_EVAL_C85_SETTLED_MICROS + S6_EVAL_C85_UNSETTLED_MICROS}):
        raise ValueError("s6_c85_parent_budget_invalid")
    _check_stopped_call()
    history = {"qwen_http": 136, "query_embedding_http": 37, "total_http": 173,
               "settled_micros": S6_EVAL_C85_SETTLED_MICROS, "unsettled_reserved_micros": S6_EVAL_C85_UNSETTLED_MICROS,
               "limit_micros": score["combined_usage"]["committed_upper_micros"]}
    return {"parent_run": PARENT.name, "parent_manifest_sha256": PARENT_MANIFEST,
            "parent_seal_sha256": PARENT_SEAL, "parent_ledger_sha256": PARENT_LEDGER, "parent_score_sha256": PARENT_SCORE,
            "parent_first_reconciliation_sha256": FIRST_LOG, "parent_first_sql_log_sha256": FIRST_SQL_LOG,
            "historical_usage": history, "new_caps": CAPS}, []


class C85Authorization(C73Authorization):
    """在冻结版本与既有北京工作空间上一次性领取续测额度。"""

    reference = "C85"
    ledger_profile = S6_EVAL_C85_PROFILE
    limit_micros = S6_EVAL_C85_LIMIT_MICROS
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
            raise ValueError("s6_c85_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c85_inheritance(digest, qwen_http=usage["qwen_http"], query_http=usage["query_embedding_http"],
                                    settled_micros=usage["settled_micros"],
                                    unsettled_reserved_micros=usage["unsettled_reserved_micros"])
