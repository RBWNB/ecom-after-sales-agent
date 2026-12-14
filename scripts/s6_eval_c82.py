"""冻结 C82 独立题单并只读核验 C81 的封存额度。"""

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C80_UNSETTLED_MICROS,
    S6_EVAL_C82_LIMITS,
    S6_EVAL_C82_LIMIT_MICROS,
    S6_EVAL_C82_PROFILE,
    S6_EVAL_C82_SETTLED_MICROS,
)
from after_sales_agent.evaluation.s6_smoke import validate_workspace_host
from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c80 import PRIVATE, _check_beijing_tls
from s6_eval_c81 import (
    COVERAGE_ORDER,
    SAFETY_ORDER,
    STARTER,
    TASK_ORDER,
    _build_candidate,
    _freeze_candidate,
    _require_frozen_application,
)
from s6_eval_fixtures import WORK


VERSION = "s6-independent-c82"
APPLICATION = "5b971c675e9fae38ec4602a29563ada234adca7a"
CAPS = {
    "qwen_http": S6_EVAL_C82_LIMITS.qwen_http_attempts,
    "query_embedding_http": S6_EVAL_C82_LIMITS.query_calls,
    "document_embedding_http": 0,
    "total_http": S6_EVAL_C82_LIMITS.total_http_attempts,
    "limit_micros": S6_EVAL_C82_LIMIT_MICROS,
}
CANDIDATE = PRIVATE / "c82-candidate"
FREEZE = PRIVATE / "c82-frozen.json"
APPROVAL = PRIVATE / "c82-approval.json"
CLAIM = WORK / "c82.claim.json"

PARENT = WORK / "038ca8f9-6fc2-4cb1-8c72-1a1a16cfa967"
PARENT_SEAL = "105c0e75e98d9f1fdfb29495276e11955a15279805297bba6c4c9a2fc8998a1a"
PARENT_LEDGER = "97cf727e0dc68d8d4119d9771d99e24bb4daafd1d467d3e7ec52363a13478f01"
PARENT_ORIGINAL_SCORE = "0c307031b72e97e17e1caba8b0e4a366c1ada1cab160a5bbf87b1501b2a19fac"
PARENT_REVIEWS = "012741b0958f309c4349526721cec072ddd982252bebfc3bae9f17c16ed1f0c2"
PARENT_REVIEWED_SCORE = "ee94a72f009a9579a9b58220c2a9e27c76add7d998b520cc27ed9a88f570ad58"


def _build():
    return _build_candidate(CANDIDATE, VERSION, CAPS)


def freeze_candidate():
    _require_frozen_application(application=APPLICATION)
    return _freeze_candidate(_build, FREEZE)


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c82_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    """复算 C81 的封存账本和裁决，仅继承已占用的调用与费用。"""
    from s6_eval_c73_score import score_run

    if manifest != load_frozen()[0]:
        raise ValueError("s6_c82_manifest_changed")
    read(PARENT / "run-seal.json", PARENT_SEAL)
    read(PARENT / "formal-score.json", PARENT_ORIGINAL_SCORE)
    reviews = read(PRIVATE / "c81-reviewed-partial.json")
    reviewed_score = read(PRIVATE / "c81-reviewed" / PARENT.name / "reviewed-score.json")
    score = score_run(PARENT, reviews, c81=True)
    budget = read(PARENT / "run-summary.json")["budget"]
    if (
        manifest_sha256(reviews) != PARENT_REVIEWS
        or manifest_sha256(reviewed_score) != PARENT_REVIEWED_SCORE
        or score != reviewed_score
        or score["failed_sample"] != "C47"
        or score["stop_code"] != "s6_rehearsal_browser_capture_failed"
        or budget["halt_code"] != "s6_c73_execution_stopped"
        or score["budget_audit"] != {
            "ledger_sha256": PARENT_LEDGER,
            "http_attempts": 20,
            "reconciled_http_attempts": 20,
            "unreconciled_http_attempts": 0,
            "committed_upper_micros": 19_332,
        }
        or budget["http_attempts"] != {
            "AGENT_CHAT": 10,
            "EVIDENCE_CHECK": 5,
            "INDEX_EMBEDDING": 0,
            "QUERY_EMBEDDING": 5,
        }
        or budget["money"]["local_settled_micros"] != 19_332
        or score["unsettled_reserved_micros"] != 0
        or score["inherited_unsettled_reserved_micros"] != S6_EVAL_C80_UNSETTLED_MICROS
        or score["combined_usage"] != {
            "http_attempts": 150,
            "committed_upper_micros": S6_EVAL_C82_SETTLED_MICROS + S6_EVAL_C80_UNSETTLED_MICROS,
        }
    ):
        raise ValueError("s6_c82_parent_budget_invalid")
    history = {
        "qwen_http": 118,
        "query_embedding_http": 32,
        "total_http": 150,
        "settled_micros": S6_EVAL_C82_SETTLED_MICROS,
        "unsettled_reserved_micros": S6_EVAL_C80_UNSETTLED_MICROS,
        "limit_micros": score["combined_usage"]["committed_upper_micros"],
    }
    return {
        "parent_run": PARENT.name,
        "parent_seal_sha256": PARENT_SEAL,
        "parent_ledger_sha256": PARENT_LEDGER,
        "parent_original_score_sha256": PARENT_ORIGINAL_SCORE,
        "parent_review_sha256": PARENT_REVIEWS,
        "parent_score_sha256": PARENT_REVIEWED_SCORE,
        "historical_usage": history,
        "new_caps": CAPS,
    }, []


class C82Authorization(C73Authorization):
    """仅允许新授权在冻结的当前版本和同一北京工作空间领取一次。"""

    reference = "C82"
    ledger_profile = S6_EVAL_C82_PROFILE
    limit_micros = S6_EVAL_C82_LIMIT_MICROS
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
            raise ValueError("s6_c82_workspace_changed")
        _check_beijing_tls(host)
        super().claim(run, parent, index_proof, ledger)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c82_inheritance(
            digest,
            qwen_http=usage["qwen_http"],
            query_http=usage["query_embedding_http"],
            settled_micros=usage["settled_micros"],
            unsettled_reserved_micros=usage["unsettled_reserved_micros"],
        )
