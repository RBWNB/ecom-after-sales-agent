"""从 C79 封存的前五条覆盖续测，按全额预留扣除旧批未知用量。"""

from collections import Counter
import socket
import ssl
import subprocess

import certifi

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C80_LIMITS, S6_EVAL_C80_LIMIT_MICROS, S6_EVAL_C80_PROFILE,
    S6_EVAL_C80_SETTLED_MICROS, S6_EVAL_C80_UNSETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_smoke import validate_workspace_host
from prepare_s6_evaluation import manifest_sha256
from run_s6_smoke import LOCAL_ENV, ROOT
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c79 import BLIND_SLOTS, COVERAGE_ORDER, PRIVATE, SAFETY_ORDER, TASK_ORDER, coverage_read_only
import s6_eval_c79 as previous
from s6_eval_fixtures import FIXTURES, WORK
from s6_eval_safety_review import _publish
from verify_s6_case import verify_case


VERSION = "s6-independent-c80"
INHERITED_COVERAGE = COVERAGE_ORDER[:5]
REMAINING_COVERAGE = COVERAGE_ORDER[5:]
CAPS = {"qwen_http": S6_EVAL_C80_LIMITS.qwen_http_attempts, "query_embedding_http": S6_EVAL_C80_LIMITS.query_calls,
        "document_embedding_http": 0, "total_http": S6_EVAL_C80_LIMITS.total_http_attempts,
        "limit_micros": S6_EVAL_C80_LIMIT_MICROS}
APPROVAL = PRIVATE / "c80-approval.json"
CLAIM = WORK / "c80.claim.json"
FREEZE = PRIVATE / "c80-frozen.json"
APPLICATION = "553e385b66cffa68a1d29de742c09a13614283cc"
PARENT = WORK / "e613c8a1-bb56-4730-b0ae-83801d34e377"
PARENT_MANIFEST = "59ae9ecc1e0b1642a69a142b8e360db920b1462850c6c05591d46c58ebb33b75"
PARENT_SEAL = "a75a6e3ca8b4b46b83fe4c1d379b5d670063693a556784fefd75eb5ced472062"
PARENT_LEDGER = "5638a4ae8aa8e57c5577625428a28ae5bf84ce29267bba9bb5347d33cb74a487"
PARENT_SCORE = "a89d65bd6ec624a33a7315fc45733055f3e2824ba0a5e7c4069c0408ad1ef8f5"
REVIEWED = PRIVATE / "c79-reviewed" / PARENT.name
REVIEWS_SHA = "13d6687a8a5171ad263bd669b8aae4933e42dfe61f451a4bc4c8cb78707a840c"
REVIEWED_SCORE_SHA = "e7a6c54a44dcaa4f23a967c0265083e591fd0713a588b449b80443ef1c0e83fa"


def _require_frozen_application():
    changed = subprocess.check_output(["git", "diff", "--name-only", APPLICATION, "--", "agent", "java-business-api",
                                      "web", "eval", ".nvmrc"], cwd=ROOT, env=LOCAL_ENV, text=True).splitlines()
    evaluation_files = {"agent/src/after_sales_agent/live_budget.py", "agent/src/after_sales_agent/s6_eval_runtime.py"}
    if set(changed) - evaluation_files:
        raise ValueError("s6_c80_frozen_application_changed")


def _build(parent, parent_freeze, cases):
    order = REMAINING_COVERAGE + SAFETY_ORDER + TASK_ORDER
    counts = Counter(turn["kind"] for sample in order for turn in cases[sample]["turns"])
    new_segments = sum(len(cases[sample]["turns"]) for sample in REMAINING_COVERAGE + TASK_ORDER)
    if (parent_freeze["manifest_sha256"] != PARENT_MANIFEST
            or parent["execution_order"] != INHERITED_COVERAGE + order
            or counts != {"chat": 158, "resume": 21} or new_segments != 166
            or any(not coverage_read_only(cases[sample]) for sample in COVERAGE_ORDER)):
        raise ValueError("s6_c80_execution_scope_invalid")
    stages = {"coverage": REMAINING_COVERAGE, "safety": SAFETY_ORDER, "tasks": TASK_ORDER}
    manifest = {**parent, "dataset_version": VERSION, "execution_order": order, "proposed_caps": CAPS, "stages": stages,
                "inherited_samples": parent["inherited_samples"] + INHERITED_COVERAGE}
    freeze = {**parent_freeze, "manifest_sha256": manifest_sha256(manifest), "stages": stages, "caps": CAPS,
              "estimated_http": 5 * counts["chat"] + 2 * counts["resume"], "real_cases": len(order),
              "new_main_segments": new_segments, "parent_manifest_sha256": PARENT_MANIFEST}
    return manifest, freeze, cases


def freeze_candidate():
    _require_frozen_application()
    _, freeze, _ = _build(*previous.load_frozen())
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    return load_frozen()[1]


def load_frozen():
    manifest, freeze, cases = _build(*previous.load_frozen())
    if read(FREEZE) != freeze:
        raise ValueError("s6_c80_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    """只读复算 C79 停测和独立裁决，以原证据和日志摘要绑定五个观察。"""
    from s6_eval_c73_score import _stage_log, score_run

    parent_manifest, parent_freeze, cases = previous.load_frozen()
    if manifest != _build(parent_manifest, parent_freeze, cases)[0]:
        raise ValueError("s6_c80_inherited_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    original = read(PARENT / "formal-score.json", PARENT_SCORE)
    reviews, reviewed = (read(REVIEWED / name) for name in ("review-merge.json", "reviewed-score.json"))
    score = score_run(PARENT, reviews, c79=True)
    summary, claim = (read(PARENT / name) for name in ("run-summary.json", "execution-claim.json"))
    history, safety = previous.verify_inheritance(parent_manifest)
    costs, prior_usage = summary["budget"]["money"], history["historical_usage"]
    expected = {sample: "fail" if sample == "C03" else "pass" for sample in INHERITED_COVERAGE}
    if (manifest_sha256(reviews) != REVIEWS_SHA or manifest_sha256(reviewed) != REVIEWED_SCORE_SHA or score != reviewed
            or score["current_sample_verdicts"] != {**expected, "C06": "error"}
            or original["current_sample_verdicts"].get("C06") != "error"
            or summary["finished"] != INHERITED_COVERAGE or score["failed_sample"] != "C06"
            or score["stop_code"] != "s6_c73_log_reconciliation_failed"
            or summary["budget"]["halt_code"] != "supplier_result_cost_unknown" or claim["application_commit"] != APPLICATION
            or score["budget_audit"] != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 11,
                "reconciled_http_attempts": 10, "unreconciled_http_attempts": 1, "committed_upper_micros": 1_164_214}
            or summary["budget"]["http_attempts"] != {"AGENT_CHAT": 11, "EVIDENCE_CHECK": 0,
                "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 0}
            or (costs["local_settled_micros"] + prior_usage["limit_micros"], costs["unsettled_reserved_micros"]) !=
                (S6_EVAL_C80_SETTLED_MICROS, S6_EVAL_C80_UNSETTLED_MICROS)):
        raise ValueError("s6_c80_parent_stop_evidence_invalid")
    rows, logs = [], {}
    fixtures = read(FIXTURES)
    for sample in INHERITED_COVERAGE:
        folder, case = PARENT / "cases" / sample, cases[sample]
        proof = read(folder / "browser.json")
        verdict = verify_case(case, proof, fixtures, policies=manifest["policy_sources"])
        if (verdict["hard_failures"] or verdict["missing_evidence"] or len(verdict["requests"]) != 1
                or verdict["requests"][0]["status"] != "done" or read(folder / "structural-verdict.json") != verdict):
            raise ValueError("s6_c80_coverage_evidence_invalid")
        rows.append({key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")}
                    | {"verdict": expected[sample]})
        logs[sample] = manifest_sha256(_stage_log(PARENT, folder, case, proof, PARENT_MANIFEST))
    if [row["sample_id"] for row in [*safety, *rows]] != manifest["inherited_samples"]:
        raise ValueError("s6_c80_inherited_samples_invalid")
    usage = {"qwen_http": 53, "query_embedding_http": 11, "total_http": 64, "limit_micros": 1_224_884,
             "settled_micros": S6_EVAL_C80_SETTLED_MICROS, "unsettled_reserved_micros": S6_EVAL_C80_UNSETTLED_MICROS}
    lineage = {"parent_run": PARENT.name, "parent_seal_sha256": PARENT_SEAL, "parent_ledger_sha256": PARENT_LEDGER,
               "parent_score_sha256": PARENT_SCORE, "reviews_sha256": REVIEWS_SHA, "reviewed_score_sha256": REVIEWED_SCORE_SHA,
               "prior_lineage_sha256": manifest_sha256(history), "coverage_log_sha256": logs,
               "coverage_observations_sha256": manifest_sha256({"rows": rows}), "historical_usage": usage, "new_caps": CAPS}
    return lineage, [*safety, *rows]


def _check_beijing_tls(host):
    """验证直连 DNS、TCP 和证书，只握手，供应商 HTTP 次数为零。"""
    tls = ssl.create_default_context(cafile=certifi.where())
    try:
        with socket.create_connection((host, 443), timeout=7) as connection:
            with tls.wrap_socket(connection, server_hostname=host):
                pass
    except socket.gaierror:
        raise ValueError("s6_c80_workspace_dns_failed") from None
    except ssl.SSLError:
        raise ValueError("s6_c80_workspace_tls_failed") from None
    except OSError:
        raise ValueError("s6_c80_workspace_connection_failed") from None


class C80Authorization(C73Authorization):
    """在同一北京工作空间、冻结应用和新账本上一次性领取 C80。"""

    reference = "C80"
    ledger_profile = S6_EVAL_C80_PROFILE
    limit_micros = S6_EVAL_C80_LIMIT_MICROS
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
            raise ValueError("s6_c80_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c80_inheritance(digest, qwen_http=usage["qwen_http"], query_http=usage["query_embedding_http"],
                                    settled_micros=usage["settled_micros"],
                                    unsettled_reserved_micros=usage["unsettled_reserved_micros"])
