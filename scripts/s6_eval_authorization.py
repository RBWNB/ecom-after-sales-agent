"""一次性领取 S6 批次，绑定冻结题单、源码和北京工作空间。"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from uuid import UUID

from prepare_s6_evaluation import (DATA_V2, DATA_V3, FAQ_CORRECTIVE_IDS, FAQ_LIVE_IDS, prepare,
                                   prepare_faq_live, prepare_t24_live, t24_live_case)
from run_s6_smoke import LOCAL_ENV, ROOT, WORK as SMOKE_WORK, require_clean
from s6_eval_fixtures import FIXTURES, WORK, check_target
from s6_eval_resume import read_stopped_formal, require_formal_resume_source
from s6_eval_v3_resume import read_stopped_v3, require_v3_resume_source
from s6_followup_live_cases import prepare_followup_c52, prepare_followup_live, prepare_followup_resume

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C52_LIMIT_MICROS, S6_EVAL_C52_LIMITS, S6_EVAL_C52_PROFILE,
    S6_EVAL_CONTINUATION_PROFILE, S6_EVAL_LIMIT_MICROS, S6_EVAL_LIMITS, S6_EVAL_PARENT_ID, S6_EVAL_PARENT_SHA,
    S6_EVAL_PROFILE, S6_EVAL_V2_LIMIT_MICROS, S6_EVAL_V2_LIMITS, S6_EVAL_V2_PROFILE,
    S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS, S6_EVAL_FOLLOWUP_LIVE_LIMITS, S6_EVAL_FOLLOWUP_LIVE_PROFILE,
    S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS, S6_EVAL_FOLLOWUP_RESUME_LIMITS, S6_EVAL_FOLLOWUP_RESUME_PROFILE,
    S6_EVAL_LATENCY_LIMIT_MICROS, S6_EVAL_LATENCY_LIMITS, S6_EVAL_LATENCY_PROFILE,
    S6_EVAL_RESUME_LIMIT_MICROS, S6_EVAL_RESUME_LIMITS, S6_EVAL_RESUME_PROFILE,
    S6_EVAL_V3_RESUME_LIMIT_MICROS, S6_EVAL_V3_RESUME_LIMITS, S6_EVAL_V3_RESUME_PROFILE,
    S6_EVAL_V4_LIMIT_MICROS, S6_EVAL_V4_LIMITS, S6_EVAL_V4_PROFILE,
    S6_EVAL_V4_RESUME_LIMIT_MICROS, S6_EVAL_V4_RESUME_LIMITS, S6_EVAL_V4_RESUME_PROFILE,
    S6_FAQ_CORRECTIVE_LIMIT_MICROS, S6_FAQ_CORRECTIVE_LIMITS, S6_FAQ_CORRECTIVE_PROFILE,
    S6_FAQ_LIVE_LIMIT_MICROS, S6_FAQ_LIVE_LIMITS, S6_FAQ_LIVE_PROFILE,
    S6_T24_CORRECTIVE_LIMIT_MICROS, S6_T24_CORRECTIVE_LIMITS, S6_T24_CORRECTIVE_PROFILE,
    S6_T24_LIVE_LIMIT_MICROS, S6_T24_LIVE_LIMITS, S6_T24_LIVE_PROFILE,
    read_completed_faq_budget, read_completed_t24_budget,
)
from after_sales_agent.evaluation.live_config import _freeze
from after_sales_agent.live_launcher import _read_project_key
from after_sales_agent.evaluation.s6_metrics import manifest_sha256
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA, validate_workspace_host


_CLAIM = WORK / "c54.claim.json"
_APPROVED_MANIFEST = "e659281495dc6e0a03b713bc6c763b95a974c71892540d2ec5e8f3d5a08a7042"
_HISTORICAL_EXECUTION = {
    "C54": "8a1c487b2f212a4dd71f8a735a2b95ddb32ff434",
    "C55": "5601848891b214bcfb68fdea2ef191bc36854693",
}
_FRESH_PROFILES = {
    "C57": (S6_FAQ_LIVE_PROFILE, S6_FAQ_LIVE_LIMITS, S6_FAQ_LIVE_LIMIT_MICROS),
    "C58": (S6_EVAL_V2_PROFILE, S6_EVAL_V2_LIMITS, S6_EVAL_V2_LIMIT_MICROS),
    "C59": (S6_FAQ_CORRECTIVE_PROFILE, S6_FAQ_CORRECTIVE_LIMITS, S6_FAQ_CORRECTIVE_LIMIT_MICROS),
    "C60": (S6_EVAL_RESUME_PROFILE, S6_EVAL_RESUME_LIMITS, S6_EVAL_RESUME_LIMIT_MICROS),
    "C61": (S6_T24_LIVE_PROFILE, S6_T24_LIVE_LIMITS, S6_T24_LIVE_LIMIT_MICROS),
    "C62": (S6_EVAL_V2_PROFILE, S6_EVAL_V2_LIMITS, S6_EVAL_V2_LIMIT_MICROS),
    "C63": (S6_T24_CORRECTIVE_PROFILE, S6_T24_CORRECTIVE_LIMITS, S6_T24_CORRECTIVE_LIMIT_MICROS),
    "C64": (S6_EVAL_V3_RESUME_PROFILE, S6_EVAL_V3_RESUME_LIMITS, S6_EVAL_V3_RESUME_LIMIT_MICROS),
    "C66": (S6_EVAL_FOLLOWUP_LIVE_PROFILE, S6_EVAL_FOLLOWUP_LIVE_LIMITS, S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS),
    "C67": (S6_EVAL_FOLLOWUP_RESUME_PROFILE, S6_EVAL_FOLLOWUP_RESUME_LIMITS, S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS),
    "C68": (S6_EVAL_C52_PROFILE, S6_EVAL_C52_LIMITS, S6_EVAL_C52_LIMIT_MICROS),
    "C69": (S6_EVAL_LATENCY_PROFILE, S6_EVAL_LATENCY_LIMITS, S6_EVAL_LATENCY_LIMIT_MICROS),
    "C70": (S6_EVAL_V4_PROFILE, S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS),
    "C71": (S6_EVAL_V4_PROFILE, S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS),
    "C72": (S6_EVAL_V4_RESUME_PROFILE, S6_EVAL_V4_RESUME_LIMITS, S6_EVAL_V4_RESUME_LIMIT_MICROS),
}
_C66_MANIFEST_SHA = "06b4260ecc6260f23f019badd10416af2c6bb3b0103752a4a06c9ecf87347a89"
_C67_MANIFEST_SHA = "978d333d4db0b74b597950c6e60bd823be4ee3c2f7b1d5492411b8f30ffa88ca"
_C68_MANIFEST_SHA = "df195f8edec8faebfe9590a18a33e5adbe81b22faa37679c2140eb026da6a94b"
_C69_MANIFEST_SHA = "e2655147acde63717c493fbb78c41e0eceeef5910ab5ef1c398d9472e86ae4ed"
_C70_MANIFEST_SHA = "7e02297f3e5784becba3c2e26b213ca21e683486b0b48f521b77c91b95cb402e"
_REEVALUATION = {"C69", "C70", "C71", "C72"}
_C70_RUN = "a1da344b-4e65-469b-bb69-04d06203cf40"
_C70_HEAD = "6a1a5fb3cf4d4dd6c6a914f8e3060f0ee80872a6"
_C70_STOPPED_SHA = {
    "claim_sha256": "30094c140f5dca4219a0dd43e85356c7d0a10eb4cc7d390860295092750cf183",
    "summary_sha256": "7d42a797ac5815320dde95673171170718e27318b58929d6de0d9695d5d0fc33",
    "ledger_sha256": "3436c225a7ed8e08f24a68633050bfdb713c7ebd3a4a0f78d6fbff5bd0d0e253",
    "score_sha256": "5c5db6b734c56118559a3500e473b473dfce77b0618a6a91345d06f8d45df29f",
}
_C71_BUSINESS_CHANGE = "agent/src/after_sales_agent/business_routing.py"
_C71_EVAL_CHANGES = {
    "AGENTS.md", "PLANS.md", "outputs/毕业设计-设计讨论与技术选型记录.md",
    "agent/src/after_sales_agent/s6_eval_runtime.py", "scripts/run_s6_eval_rehearsal.py",
    "scripts/s6_eval_authorization.py", "scripts/score_s6_formal_run.py",
}
_STOPPED_FAQ_RUN = "5c63c98a-c2bc-4f49-9294-c0c7923b52c5"
_STOPPED_FAQ_CLAIM_SHA = "651cfce4236c036858eca3957111841cc115ccfa23bdd2968a3540b0bf37548f"
_STOPPED_FAQ_SUMMARY_SHA = "5769fef230c91a5e7f3682d709fa3b0a3bf7736287e7b96c995445ed15e590d8"
_STOPPED_FAQ_LEDGER_SHA = "aac9cf177e0f751690434e4585ef14844d7e5c0f413ab5961b8cf2dbf0525cfd"
_STOPPED_T24_RUN = "df82fc1e-93e5-454d-a8fc-f42859c64a6e"
_STOPPED_T24_HEAD = "a40889fcaf801338e9dd53fe77bcac5de56fefa1"
_STOPPED_T24_CLAIM_SHA = "6ab52e40081be5c4c17874ff6a6cecafbe9b54e8fedd24082758d325dea4fa2f"
_STOPPED_T24_SUMMARY_SHA = "c3a5e97e860a0d3adf91b843ce6a21c3fac99bd790a755c9d3ddd6a3cf087d96"
_STOPPED_T24_LEDGER_SHA = "c35a13665e0c19cd98443b2360a47783503865d9eb12245b329712d17e8ea267"
_STOPPED_T24_LOG_SHA = "404eba13ae2f1136a04577d6290884b43e318caa00db06c28f7df7b9bff124ca"
_STOPPED_T24_BROWSER_SHA = "7f18dded1a3ea89896ffae3e0f1dc48f3acd182cc41195b8fc14d49df70c0d09"
_SHA256 = re.compile(r"[a-f0-9]{64}")
_GIT_SHA = re.compile(r"[a-f0-9]{40}")


def check_rates(value: str) -> None:
    """要求在本次启动前重新核对百炼规格和费率。"""
    try:
        checked = datetime.fromisoformat(value)
        recent = checked.utcoffset() is not None and timedelta() <= datetime.now(timezone.utc) - checked <= timedelta(hours=2)
    except (TypeError, ValueError, OverflowError):
        recent = False
    if not recent:
        raise ValueError("s6_eval_rate_check_required")


def _read_artifact(path: Path) -> tuple[dict, str]:
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("s6_eval_authorization_artifact_invalid")
    data = path.read_bytes()
    record = json.loads(data)
    if not isinstance(record, dict):
        raise ValueError("s6_eval_authorization_artifact_invalid")
    return record, sha256(data).hexdigest()


def require_reevaluation_source(head: str) -> None:
    """冻结候选应用和依赖，允许新增评测工具及其回归测试。"""
    from check_s6_reevaluation import V4_APPLICATION

    try:
        subprocess.run(["git", "merge-base", "--is-ancestor", V4_APPLICATION, head], cwd=ROOT,
                       env=LOCAL_ENV, capture_output=True, check=True, timeout=5)
        subprocess.run(["git", "diff", "--no-ext-diff", "--quiet", V4_APPLICATION, head, "--",
                        "agent", "java-business-api", "web", ".python-version", ".nvmrc",
                        ":(exclude)agent/tests", ":(exclude)agent/src/after_sales_agent/live_budget.py",
                        ":(exclude)agent/src/after_sales_agent/s6_eval_runtime.py"], cwd=ROOT,
                       env=LOCAL_ENV, capture_output=True, check=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("s6_eval_reevaluation_source_changed") from None


def _completed_latency_proof() -> dict:
    """以 C69 封存账本及逐题证据重算放行决定。"""
    from s6_latency_regression import read_latency_gate

    return read_latency_gate()


def _reevaluation_plan(reference: str) -> tuple[dict, dict]:
    from check_s6_reevaluation import prepare_formal_reevaluation, prepare_latency_regression

    return (prepare_latency_regression() if reference == "C69" else prepare_formal_reevaluation())[:2]


def require_c71_source(head: str, latency_head: str) -> None:
    """仅允许明确预检授权修复与评测接线，保留题单和应用其余部分。"""
    if (not isinstance(head, str) or not _GIT_SHA.fullmatch(head)
            or latency_head != _C70_HEAD or head == latency_head):
        raise ValueError("s6_eval_c71_source_changed")
    try:
        subprocess.run(["git", "merge-base", "--is-ancestor", latency_head, head], cwd=ROOT,
                       env=LOCAL_ENV, capture_output=True, check=True, timeout=5)
        changed = subprocess.check_output(
            ["git", "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", latency_head, head, "--"],
            cwd=ROOT, env=LOCAL_ENV, timeout=5,
        ).decode("utf-8").strip("\0").split("\0")
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("s6_eval_c71_source_changed") from None
    if (_C71_BUSINESS_CHANGE not in changed
            or any(path != _C71_BUSINESS_CHANGE and path not in _C71_EVAL_CHANGES
                   and not path.startswith(("docs/", "agent/tests/", "scripts/tests/")) for path in changed)):
        raise ValueError("s6_eval_c71_source_changed")


def read_stopped_c70(latency_gate: dict | None = None) -> dict:
    """复核原批未进入真实执行的封存证据，不打开其数据库或恢复批次。"""
    proof = _completed_latency_proof() if latency_gate is None else latency_gate
    run = WORK / _C70_RUN
    claim, claim_sha = _read_artifact(WORK / "c70.claim.json")
    local_claim, local_sha = _read_artifact(run / "execution-claim.json")
    summary, summary_sha = _read_artifact(run / "run-summary.json")
    score, score_sha = _read_artifact(run / "formal-score.json")
    manifest, _ = _read_artifact(run / "manifest.json")
    frozen, _ = _read_artifact(run / "freeze.json")
    expected, expected_freeze = _reevaluation_plan("C70")
    digest = manifest_sha256(manifest)
    ledger, folder = run / "budget.sqlite", run / "cases"
    if (ledger.resolve() != ledger or not ledger.is_file() or ledger.stat().st_nlink != 1
            or any(os.path.lexists(str(ledger) + suffix) for suffix in ("-wal", "-shm", "-journal"))
            or folder.resolve() != folder
            or {path.name for path in folder.iterdir()} != {"S17", "S18"}
            or any(path.resolve() != path or os.path.lexists(path / "log-reconciliation.json")
                   for path in folder.iterdir())):
        raise ValueError("s6_eval_stopped_c70_proof_invalid")
    hashes = {"claim_sha256": claim_sha, "summary_sha256": summary_sha,
              "ledger_sha256": sha256(ledger.read_bytes()).hexdigest(), "score_sha256": score_sha}
    budget = summary["budget"]
    if (hashes != _C70_STOPPED_SHA or claim != local_claim or claim_sha != local_sha
            or manifest != expected or frozen != expected_freeze or digest != _C70_MANIFEST_SHA
            or (claim["authorization"], claim["run_id"], claim["manifest_sha256"], claim["ledger_profile"],
                claim["http_limit"], claim["limit_micros"], claim["model"], claim["cost_policy_sha256"])
                != ("C70", run.name, digest, S6_EVAL_V4_PROFILE, 935, 5_000_000, FLASH_MODEL, FLASH_POLICY_SHA)
            or claim["latency_gate"] != proof or claim["freeze"] != {"head": _C70_HEAD, "worktree_clean": True,
                                                                      "lock_sha256": proof["lock_sha256"]}
            or proof["git_sha"] != _C70_HEAD or claim["workspace_host"] != proof["workspace_host"]
            or claim["index_source"] != proof["index_source"]
            or (summary["run_id"], summary["offline"], summary["planned"], summary["finished"],
                summary["failed_sample"], summary["stop_code"])
                != (run.name, False, expected["execution_order"], ["S17"], "S18", "s6_rehearsal_structural_evidence_failed")
            or (budget["run_id"], budget["halted"], budget["halt_code"], budget["total_http_attempts"],
                budget["money"], budget["segments"], budget["carry_in"])
                != (run.name, True, "s6_eval_execution_stopped", 0, None, [], None)
            or score["run_id"] != run.name or score["budget"] != budget
            or score["budget_audit"] != {"ledger_sha256": hashes["ledger_sha256"], "http_attempts": 0,
                                         "reconciled_http_attempts": 0, "unreconciled_http_attempts": 0,
                                         "committed_upper_micros": 0}):
        raise ValueError("s6_eval_stopped_c70_proof_invalid")
    try:
        with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            header = db.execute("SELECT run_id, schema_version, halt_code FROM live_budget_run").fetchall()
            activity = db.execute("""
                SELECT EXISTS(SELECT 1 FROM live_budget_attempts)
                    OR EXISTS(SELECT 1 FROM live_budget_invocations)
                    OR EXISTS(SELECT 1 FROM live_budget_segments)
                    OR EXISTS(SELECT 1 FROM live_budget_money)
                    OR EXISTS(SELECT 1 FROM live_budget_carry)
            """).fetchone()
    except sqlite3.Error:
        raise ValueError("s6_eval_stopped_c70_proof_invalid") from None
    if header != [(run.name, 17, "s6_eval_execution_stopped")] or activity != (0,):
        raise ValueError("s6_eval_stopped_c70_proof_invalid")
    return {"run_id": run.name, "git_sha": _C70_HEAD, "manifest_sha256": digest, **hashes,
            "http_attempts": 0, "settled_upper_micros": 0}


def _stopped_faq_proof() -> dict:
    """Verify the original C57 seal and debit its actual usage against the shared cap."""
    run = WORK / _STOPPED_FAQ_RUN
    claim, claim_sha = _read_artifact(WORK / "c57.claim.json")
    local_claim, local_sha = _read_artifact(run / "execution-claim.json")
    summary, summary_sha = _read_artifact(run / "run-summary.json")
    ledger = run / "budget.sqlite"
    if (ledger.resolve() != ledger or not ledger.is_file() or ledger.stat().st_nlink != 1
            or any(os.path.lexists(str(ledger) + suffix) for suffix in ("-wal", "-shm", "-journal"))
            or os.path.lexists(run / "faq-live-result.json")):
        raise ValueError("s6_eval_stopped_faq_artifact_invalid")
    ledger_sha = sha256(ledger.read_bytes()).hexdigest()
    budget, money = summary["budget"], summary["budget"]["money"]
    attempts, cost = budget["total_http_attempts"], money["committed_upper_micros"]
    if (claim != local_claim or claim_sha != _STOPPED_FAQ_CLAIM_SHA or local_sha != claim_sha
            or summary_sha != _STOPPED_FAQ_SUMMARY_SHA or ledger_sha != _STOPPED_FAQ_LEDGER_SHA
            or (claim["authorization"], claim["run_id"], summary["run_id"], budget["run_id"])
                != ("C57", _STOPPED_FAQ_RUN, _STOPPED_FAQ_RUN, _STOPPED_FAQ_RUN)
            or summary["planned"] != list(FAQ_LIVE_IDS) or summary["finished"] != ["C16"]
            or summary["failed_sample"] != "C18" or summary["stop_code"] != "s6_faq_rehearsal_call_profile_invalid"
            or budget["halted"] is not True or budget["halt_code"] != "s6_eval_execution_stopped"
            or budget["carry_in"] is not None or not all(item["sealed"] for item in budget["segments"])
            or money["unsettled_reserved_micros"] != 0 or money["local_settled_micros"] != cost
            or (attempts, cost) != (7, 6_828)
            or attempts + S6_FAQ_CORRECTIVE_LIMITS.total_http_attempts + S6_EVAL_V2_LIMITS.total_http_attempts > 804
            or cost + S6_FAQ_CORRECTIVE_LIMIT_MICROS + S6_EVAL_V2_LIMIT_MICROS > 8_000_000):
        raise ValueError("s6_eval_stopped_faq_proof_invalid")
    return {"run_id": _STOPPED_FAQ_RUN, "workspace_host": validate_workspace_host(claim["workspace_host"]),
        "claim_sha256": claim_sha, "summary_sha256": summary_sha, "ledger_sha256": ledger_sha,
        "http_attempts": attempts, "settled_upper_micros": cost}


def _completed_faq_proof() -> dict:
    """C58 requires a successful corrective C59 and the original stopped C57 seal."""
    prior = _stopped_faq_proof()
    claim, claim_sha = _read_artifact(WORK / "c59.claim.json")
    run_id = UUID(claim["run_id"])
    if run_id.version != 4 or str(run_id) != claim["run_id"]:
        raise ValueError("s6_eval_faq_live_proof_invalid")
    run = WORK / str(run_id)
    local_claim, _ = _read_artifact(run / "execution-claim.json")
    manifest, _ = _read_artifact(run / "manifest.json")
    result, result_sha = _read_artifact(run / "faq-live-result.json")
    summary, summary_sha = _read_artifact(run / "run-summary.json")
    expected_manifest, expected = prepare_faq_live(correction=True)
    digest = expected["manifest_sha256"]
    host = validate_workspace_host(claim["workspace_host"])
    head = claim["freeze"]["head"]
    if (claim != local_claim or claim.get("authorization") != "C59" or claim.get("prior_stopped") != prior
            or prior["workspace_host"] != host
            or claim.get("manifest_sha256") != digest or manifest != expected_manifest
            or claim.get("model") != FLASH_MODEL or claim.get("cost_policy_sha256") != FLASH_POLICY_SHA
            or claim.get("ledger_profile") != S6_FAQ_CORRECTIVE_PROFILE
            or claim.get("limit_micros") != S6_FAQ_CORRECTIVE_LIMIT_MICROS
            or claim.get("http_limit") != S6_FAQ_CORRECTIVE_LIMITS.total_http_attempts
            or not isinstance(head, str) or not _GIT_SHA.fullmatch(head) or claim["freeze"].get("worktree_clean") is not True):
        raise ValueError("s6_eval_faq_live_claim_invalid")
    ledger = read_completed_faq_budget(run / "budget.sqlite", str(run_id), FLASH_POLICY_SHA, profile=S6_FAQ_CORRECTIVE_PROFILE)
    expected_result = {"schema_version": 1, "authorization": "C59", "run_id": str(run_id), "status": "passed",
        "cases": list(FAQ_CORRECTIVE_IDS), "manifest_sha256": digest, "http_attempts": ledger["http_attempts"],
        "settled_upper_micros": ledger["settled_upper_micros"]}
    budget = summary["budget"]
    money = budget["money"]
    if (result != expected_result or summary.get("run_id") != str(run_id) or summary.get("offline") is not False
            or summary.get("finished") != list(FAQ_CORRECTIVE_IDS) or summary.get("planned") != list(FAQ_CORRECTIVE_IDS)
            or summary.get("failed_sample") is not None or summary.get("stop_code") is not None
            or budget.get("run_id") != str(run_id) or budget.get("halted") is not False
            or budget.get("carry_in") is not None or budget.get("total_http_attempts") != ledger["http_attempts"]
            or money.get("local_settled_micros") != ledger["settled_upper_micros"]
            or money.get("unsettled_reserved_micros") != 0):
        raise ValueError("s6_eval_faq_live_proof_invalid")
    return {"run_id": str(run_id), "workspace_host": host, "git_sha": head, "claim_sha256": claim_sha,
        "result_sha256": result_sha, "summary_sha256": summary_sha, "manifest_sha256": digest,
        "prior_stopped": prior, **ledger}


def _verify_t24_reconciliation(log: dict, attempts: list[dict], requests: list[dict], thread: str) -> None:
    """把已排空的同进程日志逐条绑定到冻结账本和两个浏览器请求段。"""
    collector = log["collector"]
    snapshot = collector["snapshot"]
    records = {row["call_id"]: row for row in collector["records"]}
    models = {row["attempt_id"]: row for row in log["supplier_models"]}
    turns = {row["turn_id"]: row for row in collector["turns"]}
    turn_ids = {row["turn_id"] for row in requests}
    if (log["thread_id"] != thread or log["requests"] != requests or log["http_attempts"] != attempts
            or log["index_phases"] or log["status"] != "passed" or log["errors"] or log["halted"] is not False
            or any(row["segment"] != log["segment"] for row in attempts)
            or collector["segment"] != log["segment"] or collector["status"] != "passed"
            or collector["errors"] or collector["unmatched_records"] or collector["reserved_not_entered"] != 0
            or collector["expected_invocations"] != len(attempts) or collector["nonzero_adapter_evidence"] is not True
            or snapshot["enabled"] is not True or snapshot["reconciled"] is not True
            or any(snapshot[key] != len(attempts) for key in ("expected", "delivered"))
            or any(snapshot[key] != 0 for key in ("dropped", "undelivered", "pending"))
            or len(records) != len(collector["records"]) or set(records) != {row["call_id"] for row in attempts}
            or len(models) != len(log["supplier_models"]) or set(models) != {row["attempt_id"] for row in attempts}
            or len(turns) != len(collector["turns"]) or set(turns) != turn_ids):
        raise ValueError("s6_eval_t24_reconciliation_invalid")
    for turn_id, counts in turns.items():
        expected = sum(row["turn_id"] == turn_id for row in attempts)
        if (counts["reconciled"] is not True or counts["dropped"] != 0 or counts["undelivered"] != 0
                or any(counts[key] != expected for key in ("expected", "delivered", "database_count"))):
            raise ValueError("s6_eval_t24_reconciliation_invalid")
    for attempt in attempts:
        row, model = records[attempt["call_id"]], models[attempt["attempt_id"]]
        embedding = attempt["kind"] == "QUERY_EMBEDDING"
        model_name = "text-embedding-v4" if embedding else FLASH_MODEL
        if (attempt["turn_id"] not in turn_ids or attempt["turn_id"] != row["turn_id"]
                or row["agent_thread_id"] != thread or row["call_type"] != attempt["kind"]
                or row["node_name"] != attempt["node"] or row["provider"] != "alibaba_model_studio"
                or row["status"] != "SUCCESS" or row["error_code"] is not None or row["model_name"] != model_name
                or row["input_tokens"] != attempt["input_tokens"]
                or (0 if embedding and row["output_tokens"] is None else row["output_tokens"]) != attempt["output_tokens"]
                or model["call_id"] != attempt["call_id"] or model["requested_model"] != model_name
                or model["response_model"] not in ({None, model_name} if embedding else {model_name})):
            raise ValueError("s6_eval_t24_reconciliation_invalid")


def _stopped_t24_proof() -> dict:
    """保留 C61 首次停测，扣除已结清调用，供 C63 领取及后续复核。"""
    run = WORK / _STOPPED_T24_RUN
    claim, claim_sha = _read_artifact(WORK / "c61.claim.json")
    local_claim, local_sha = _read_artifact(run / "execution-claim.json")
    summary, summary_sha = _read_artifact(run / "run-summary.json")
    log, log_sha = _read_artifact(run / "cases/T24/log-reconciliation.json")
    browser, browser_sha = _read_artifact(run / "cases/T24/browser.json")
    ledger = run / "budget.sqlite"
    if (ledger.resolve() != ledger or not ledger.is_file() or ledger.stat().st_nlink != 1
            or any(os.path.lexists(str(ledger) + suffix) for suffix in ("-wal", "-shm", "-journal"))
            or os.path.lexists(run / "t24-live-result.json")):
        raise ValueError("s6_eval_stopped_t24_artifact_invalid")
    ledger_sha = sha256(ledger.read_bytes()).hexdigest()
    if ((claim_sha, local_sha, summary_sha, ledger_sha, log_sha, browser_sha)
            != (_STOPPED_T24_CLAIM_SHA, _STOPPED_T24_CLAIM_SHA, _STOPPED_T24_SUMMARY_SHA,
                _STOPPED_T24_LEDGER_SHA, _STOPPED_T24_LOG_SHA, _STOPPED_T24_BROWSER_SHA)):
        raise ValueError("s6_eval_stopped_t24_proof_invalid")
    budget, money = summary["budget"], summary["budget"]["money"]
    attempts, cost = budget["total_http_attempts"], money["committed_upper_micros"]
    http, = log["http_attempts"]
    record, = log["collector"]["records"]
    turn, = browser["turns"]
    segment, = budget["segments"]
    if (claim != local_claim or claim.get("authorization") != "C61" or claim["freeze"]["head"] != _STOPPED_T24_HEAD
            or (claim["run_id"], summary["run_id"], budget["run_id"], log["run_id"]) != (run.name,) * 4
            or summary["planned"] != ["T24"] or summary["finished"] or summary["failed_sample"] != "T24"
            or summary["stop_code"] != "s6_eval_log_reconciliation_failed"
            or budget["halted"] is not True or budget["halt_code"] != "adapter_failed" or budget["carry_in"] is not None
            or segment["sealed"] is not True or segment["segment"] != http["segment"]
            or log["status"] != "failed" or log["errors"] != ["s6_eval_usage_or_status_mismatch"]
            or not log["collector"]["snapshot"]["reconciled"]
            or (record["status"], record["error_code"], record["node_name"]) != ("FAILED", "BAD_RESPONSE", "route_plan")
            or (http["kind"], http["node"], http["call_id"]) != ("AGENT_CHAT", "route_plan", record["call_id"])
            or not http["settled_at"] or http["cost_micros"] != cost
            or (http["input_tokens"], http["output_tokens"]) != (record["input_tokens"], record["output_tokens"])
            or turn["request"]["terminal_status"] != "WAITING_USER"
            or any(turn["sql"][key] for key in ("refund_preview", "refund_application", "service_ticket",
                                                "ticket_supplement", "business_operation_receipt", "sys_operation_log"))
            or money["unsettled_reserved_micros"] != 0 or money["local_settled_micros"] != cost
            or (attempts, cost) != (1, 1_113)
            or attempts + S6_T24_CORRECTIVE_LIMITS.total_http_attempts != S6_T24_LIVE_LIMITS.total_http_attempts
            or attempts + S6_T24_CORRECTIVE_LIMITS.qwen_http_attempts != S6_T24_LIVE_LIMITS.qwen_http_attempts
            or cost + S6_T24_CORRECTIVE_LIMIT_MICROS != S6_T24_LIVE_LIMIT_MICROS):
        raise ValueError("s6_eval_stopped_t24_proof_invalid")
    return {"run_id": run.name, "workspace_host": validate_workspace_host(claim["workspace_host"]),
        "claim_sha256": claim_sha, "summary_sha256": summary_sha, "ledger_sha256": ledger_sha,
        "reconciliation_sha256": log_sha, "browser_sha256": browser_sha, "index_source": claim["index_source"],
        "lock_sha256": claim["freeze"]["lock_sha256"], "http_attempts": attempts, "settled_upper_micros": cost}


def _completed_t24_proof() -> dict:
    """重新验证 C63 隔离证据和 C61 首次停测，供 C62 领取及计分时锁定。"""
    from run_s6_eval_rehearsal import verify_t24_live
    from verify_s6_case import verify_case

    prior = _stopped_t24_proof()
    claim, claim_sha = _read_artifact(WORK / "c63.claim.json")
    run_id = UUID(claim["run_id"])
    if run_id.version != 4 or str(run_id) != claim["run_id"]:
        raise ValueError("s6_eval_t24_live_proof_invalid")
    run = WORK / str(run_id)
    local_claim, _ = _read_artifact(run / "execution-claim.json")
    manifest, _ = _read_artifact(run / "manifest.json")
    result, result_sha = _read_artifact(run / "t24-live-result.json")
    summary, summary_sha = _read_artifact(run / "run-summary.json")
    index, _ = _read_artifact(run / "inherited-index.json")
    case_root = run / "cases/T24"
    case, _ = _read_artifact(case_root / "case.json")
    browser, browser_sha = _read_artifact(case_root / "browser.json")
    structural, structural_sha = _read_artifact(case_root / "structural-verdict.json")
    log, log_sha = _read_artifact(case_root / "log-reconciliation.json")
    fixtures, _ = _read_artifact(FIXTURES)
    expected_manifest, expected = prepare_t24_live(correction=True)
    digest = expected["manifest_sha256"]
    host = validate_workspace_host(claim["workspace_host"])
    head = claim["freeze"]["head"]
    index_source = {"run_id": S6_EVAL_PARENT_ID, "ledger_sha256": S6_EVAL_PARENT_SHA,
                    "index_copy_sha256": index["copy_sha256"]}
    if (claim != local_claim or claim.get("authorization") != "C63" or claim.get("prior_stopped") != prior
            or prior["workspace_host"] != host or prior["index_source"] != index_source
            or prior["lock_sha256"] != claim["freeze"]["lock_sha256"]
            or claim.get("manifest_sha256") != digest or manifest != expected_manifest
            or claim.get("model") != FLASH_MODEL or claim.get("cost_policy_sha256") != FLASH_POLICY_SHA
            or claim.get("ledger_profile") != S6_T24_CORRECTIVE_PROFILE
            or claim.get("limit_micros") != S6_T24_CORRECTIVE_LIMIT_MICROS
            or claim.get("http_limit") != S6_T24_CORRECTIVE_LIMITS.total_http_attempts
            or not isinstance(head, str) or not _GIT_SHA.fullmatch(head) or claim["freeze"].get("worktree_clean") is not True
            or claim.get("index_source") != index_source or index.get("parent_run_id") != S6_EVAL_PARENT_ID
            or not _SHA256.fullmatch(index["copy_sha256"]) or case != t24_live_case()
            or manifest_sha256(fixtures) != manifest["fixture_sha256"]
            or (browser["manifest_sha256"], browser["evidence_mode"]) != (digest, "live")
            or (log["run_id"], log["manifest_sha256"], log["sample_id"], log["case_sha256"], log["origin"])
            != (run.name, digest, "T24", manifest_sha256(case), "live")):
        raise ValueError("s6_eval_t24_live_claim_invalid")
    verified = verify_case(case, browser, fixtures)
    if (structural != verified or not verified["requires_semantic_review"]
            or verified["hard_failures"] or verified["missing_evidence"]):
        raise ValueError("s6_eval_t24_live_structural_invalid")
    verify_t24_live(browser)
    requests = [{"ordinal": ordinal, "kind": row["kind"], "turn_id": row["turn_id"]}
                for ordinal, row in enumerate(verified["requests"])]
    ledger, attempts = read_completed_t24_budget(run / "budget.sqlite", run.name, FLASH_POLICY_SHA,
                                                  profile_name=S6_T24_CORRECTIVE_PROFILE)
    _verify_t24_reconciliation(log, attempts, requests, browser["thread_id"])
    expected_result = {"schema_version": 1, "authorization": "C63", "run_id": run.name, "status": "passed",
        "sample_id": "T24", "manifest_sha256": digest, "http_attempts": ledger["http_attempts"],
        "settled_upper_micros": ledger["settled_upper_micros"]}
    budget, money = summary["budget"], summary["budget"]["money"]
    if (result != expected_result or summary.get("run_id") != run.name or summary.get("offline") is not False
            or summary.get("finished") != ["T24"] or summary.get("planned") != ["T24"]
            or summary.get("failed_sample") is not None or summary.get("stop_code") is not None
            or budget.get("run_id") != run.name or budget.get("halted") is not False
            or budget.get("carry_in") is not None or budget.get("total_http_attempts") != ledger["http_attempts"]
            or money.get("local_settled_micros") != ledger["settled_upper_micros"]
            or money.get("unsettled_reserved_micros") != 0):
        raise ValueError("s6_eval_t24_live_proof_invalid")
    return {"run_id": run.name, "workspace_host": host, "git_sha": head, "claim_sha256": claim_sha,
        "result_sha256": result_sha, "summary_sha256": summary_sha, "manifest_sha256": digest,
        "browser_sha256": browser_sha, "structural_sha256": structural_sha, "reconciliation_sha256": log_sha,
        "index_source": index_source, "lock_sha256": claim["freeze"]["lock_sha256"], "prior_stopped": prior, **ledger}


class FormalAuthorization:
    """绑定本批独立账本。跨题复用同一 Key，拒绝磁盘上的凭据更换。"""

    def __init__(self, git_sha: str, rates_checked_at: str, *, continuation: bool = False,
                 reference: str | None = None, manifest_sha: str | None = None):
        self.reference = reference if reference is not None else "C55" if continuation else "C54"
        self._fresh = self.reference in _FRESH_PROFILES
        if not self._fresh and (self.reference != ("C55" if continuation else "C54")
                                or git_sha != _HISTORICAL_EXECUTION[self.reference]):
            raise ValueError("s6_eval_historical_execution_version_required")
        if self._fresh and (continuation or not isinstance(manifest_sha, str) or not _SHA256.fullmatch(manifest_sha)):
            raise ValueError("s6_eval_authorized_manifest_mismatch")
        if self.reference == "C61" and git_sha != _STOPPED_T24_HEAD:
            raise ValueError("s6_eval_historical_execution_version_required")
        approved_followup = {"C66": _C66_MANIFEST_SHA, "C67": _C67_MANIFEST_SHA, "C68": _C68_MANIFEST_SHA,
                             "C69": _C69_MANIFEST_SHA,
                             **dict.fromkeys(("C70", "C71", "C72"), _C70_MANIFEST_SHA)}.get(self.reference)
        if approved_followup is not None and manifest_sha != approved_followup:
            raise ValueError("s6_eval_authorized_manifest_mismatch")
        require_clean(git_sha)
        check_rates(rates_checked_at)
        if self.reference in {"C69", "C70"}:
            require_reevaluation_source(git_sha)
        self.continuation = continuation
        self.inherit_index = (self._fresh and self.reference != "C66") or continuation
        self.claim_path = WORK / f"{self.reference.lower()}.claim.json"
        if WORK.resolve() != WORK or self.claim_path.exists() or self.claim_path.is_symlink():
            raise ValueError("s6_eval_authorization_already_claimed")
        self.ledger_profile, self.limits, self.limit_micros = _FRESH_PROFILES.get(self.reference, (
            S6_EVAL_CONTINUATION_PROFILE if continuation else S6_EVAL_PROFILE, S6_EVAL_LIMITS, S6_EVAL_LIMIT_MICROS))
        self.manifest_sha = manifest_sha if self._fresh else _APPROVED_MANIFEST
        self._stopped_proof = _stopped_faq_proof() if self.reference == "C59" else None
        self._stopped_t24_proof = _stopped_t24_proof() if self.reference == "C63" else None
        self._faq_proof = _completed_faq_proof() if self.reference in {"C58", "C60"} else None
        self._t24_proof = _completed_t24_proof() if self.reference in {"C62", "C64"} else None
        self._latency_proof = _completed_latency_proof() if self.reference in {"C70", "C71", "C72"} else None
        self._stopped_c70 = None
        if self.reference == "C70" and self._latency_proof["git_sha"] != git_sha:
            raise ValueError("s6_eval_latency_git_mismatch")
        if self.reference == "C71":
            require_c71_source(git_sha, self._latency_proof["git_sha"])
            self._stopped_c70 = read_stopped_c70(self._latency_proof)
        if self.reference == "C62" and self._t24_proof["git_sha"] != git_sha:
            raise ValueError("s6_eval_t24_live_git_mismatch")
        self._prior_formal = None
        self.resume_remaining = ()
        if self.reference == "C72":
            from s6_eval_c72_resume import require_source, stopped

            require_source(git_sha)
            self._prior_formal = stopped()
            self.resume_remaining = self._prior_formal["remaining"]
        elif self.reference == "C60":
            require_formal_resume_source(git_sha)
            self._prior_formal = read_stopped_formal()
            old = self._prior_formal["claim"]
            if old["faq_live_proof"] != self._faq_proof or old["manifest_sha256"] != manifest_sha:
                raise ValueError("s6_eval_resume_faq_proof_invalid")
            self.resume_remaining = self._prior_formal["remaining"]
        elif self.reference == "C64":
            require_v3_resume_source(git_sha)
            self._prior_formal = read_stopped_v3()
            old = self._prior_formal["claim"]
            if (old["t24_live_proof"] != self._t24_proof or old["manifest_sha256"] != manifest_sha
                    or old["freeze"]["head"] != self._t24_proof["git_sha"]):
                raise ValueError("s6_eval_resume_t24_proof_invalid")
            self.resume_remaining = self._prior_formal["remaining"]
        elif self._faq_proof and self._faq_proof["git_sha"] != git_sha:
            raise ValueError("s6_eval_faq_live_git_mismatch")
        self.git_sha = git_sha
        self.rates_checked_at = rates_checked_at
        self.record = None
        self._key_digest = None

    def claim(self, run: Path, manifest_sha: str, *, parent: dict | None = None, index_sha: str | None = None) -> dict:
        require_clean(self.git_sha)
        check_rates(self.rates_checked_at)
        if manifest_sha != self.manifest_sha or run.parent != WORK or run.resolve() != run:
            raise ValueError("s6_eval_authorized_manifest_mismatch")
        check_target(run)
        if self.reference in {"C67", "C68"} | _REEVALUATION:
            historical = WORK / "c66.claim.json"
        else:
            historical = _CLAIM if self.inherit_index else SMOKE_WORK / "c53.claim.json"
        if historical.is_symlink():
            raise ValueError("s6_eval_workspace_reference_invalid")
        prior = json.loads(historical.read_text(encoding="utf-8"))
        if prior.get("model") != FLASH_MODEL:
            raise ValueError("s6_eval_workspace_reference_invalid")
        host = validate_workspace_host(prior["workspace_host"])
        if self.continuation:
            if (parent is None or not index_sha or prior["authorization"] != "C54"
                    or prior["run_id"] != S6_EVAL_PARENT_ID or prior["manifest_sha256"] != manifest_sha
                    or parent["host"] != host or parent["ledger"]["sha256"] != S6_EVAL_PARENT_SHA):
                raise ValueError("s6_eval_continuation_claim_mismatch")
        record = {
            "authorization": self.reference, "run_id": run.name, "freeze": _freeze(ROOT),
            "manifest_sha256": manifest_sha, "model": FLASH_MODEL, "workspace_host": host,
            "rates_checked_at": self.rates_checked_at, "cost_policy_sha256": FLASH_POLICY_SHA,
            "limit_micros": self.limit_micros, "http_limit": self.limits.total_http_attempts,
        }
        if self.continuation:
            record["parent"] = {"run_id": S6_EVAL_PARENT_ID, "ledger_sha256": S6_EVAL_PARENT_SHA,
                                "index_copy_sha256": index_sha, "http_attempts": 6, "settled_micros": 400}
        if self.reference == "C66":
            manifest, _ = _read_artifact(run / "manifest.json")
            expected, _, _, _ = prepare_followup_live()
            expected_caps = {"qwen_http": self.limits.qwen_http_attempts, "query_embedding_http": self.limits.query_calls,
                             "document_embedding_http": self.limits.index_calls,
                             "total_http": self.limits.total_http_attempts, "limit_micros": self.limit_micros}
            # The C53 smoke claim uses its own schema; the file supplies only
            # the endpoint, which validate_workspace_host binds to its fixed digest.
            if (parent is not None or index_sha is not None
                    or os.path.lexists(run / "inherited-index.json") or manifest != expected
                    or manifest_sha256(manifest) != _C66_MANIFEST_SHA or manifest["proposed_caps"] != expected_caps):
                raise ValueError("s6_eval_c66_claim_mismatch")
            record["ledger_profile"] = self.ledger_profile
            record["source_hashes"] = sorted(item["content_hash"] for item in manifest["policy_sources"])
        elif self.reference in {"C67", "C68"}:
            from s6_followup_resume import read_c66_parent

            manifest, _ = _read_artifact(run / "manifest.json")
            index, _ = _read_artifact(run / "inherited-index.json")
            sealed = read_c66_parent(prepare_followup_live()[0], verify_mysql=False)
            lineage = sealed["lineage"]
            sources = {row["faq_id"]: row["content_hash"] for row in sealed["policies"]}
            prepare_cases = prepare_followup_c52 if self.reference == "C68" else prepare_followup_resume
            if (manifest != prepare_cases()[0] or manifest_sha256(manifest) != manifest_sha
                    or parent is None or parent["lineage"] != lineage or host != sealed["host"]
                    or index_sha != lineage["parent_index_sha256"] or index["copy_sha256"] != index_sha
                    or index["parent_run_id"] != lineage["parent_run_id"] or index["checked"]["sources"] != sources):
                raise ValueError(f"s6_eval_{self.reference.lower()}_claim_mismatch")
            record["ledger_profile"] = self.ledger_profile
            record["index_source"] = {"run_id": lineage["parent_run_id"], "index_copy_sha256": index_sha,
                                      "ledger_sha256": lineage["parent_ledger_sha256"]}
            record["prior_stopped"] = lineage
            combined_http = lineage["parent_http_attempts"] + self.limits.total_http_attempts
            combined_micros = lineage["parent_committed_upper_micros"] + self.limit_micros
            if self.reference == "C68":
                from s6_followup_c52_parent import read_c67_stop

                prior_c67 = read_c67_stop(prepare_followup_resume()[0])
                if (prior_c67["index_copy_sha256"] != index_sha
                        or combined_http + prior_c67["http_attempts"] != 34
                        or combined_micros + prior_c67["settled_upper_micros"] != 2_337_479):
                    raise ValueError("s6_eval_c68_claim_mismatch")
                record["prior_followup"] = prior_c67
            elif combined_http != 51 or combined_micros != 5_000_000:
                raise ValueError("s6_eval_c67_claim_mismatch")
        elif self.reference in _REEVALUATION:
            from after_sales_agent.rag.faq.contracts import IndexConfig
            from s6_followup_resume import C66_COLLECTION, read_c66_parent

            manifest, _ = _read_artifact(run / "manifest.json")
            freeze, _ = _read_artifact(run / "freeze.json")
            index, _ = _read_artifact(run / "inherited-index.json")
            expected, expected_freeze = _reevaluation_plan(self.reference)
            caps = {"qwen_http": self.limits.qwen_http_attempts, "query_embedding_http": self.limits.query_calls,
                    "document_embedding_http": 0, "total_http": self.limits.total_http_attempts,
                    "limit_micros": self.limit_micros}
            if self.reference == "C72":
                caps = {"qwen_http": caps["qwen_http"] + 5, "query_embedding_http": caps["query_embedding_http"] + 2,
                        "document_embedding_http": 0, "total_http": caps["total_http"] + 7,
                        "limit_micros": caps["limit_micros"] + 7242}
            original_manifest = prepare_followup_live()[0]
            parent_evidence = read_c66_parent(original_manifest, verify_mysql=False)
            lineage = parent_evidence["lineage"]
            sources = {row["faq_id"]: row["content_hash"] for row in parent_evidence["policies"]}
            fingerprint = IndexConfig("text-embedding-v4", 1024, C66_COLLECTION).fingerprint
            if (manifest != expected or manifest_sha256(manifest) != manifest_sha or freeze != expected_freeze
                    or manifest["proposed_caps"] != caps or self.limits.index_calls != 0
                    or manifest["policy_sources"] != original_manifest["policy_sources"]
                    or parent is None or parent["lineage"] != lineage or parent["policies"] != parent_evidence["policies"]
                    or parent["host"] != host or host != parent_evidence["host"]
                    or index_sha != lineage["parent_index_sha256"] or index["copy_sha256"] != index_sha
                    or index["parent_run_id"] != lineage["parent_run_id"]
                    or index["checked"] != {"count": 7, "index_fingerprint": fingerprint, "sources": sources}):
                raise ValueError(f"s6_eval_{self.reference.lower()}_claim_mismatch")
            record["ledger_profile"] = self.ledger_profile
            record["index_source"] = {"run_id": lineage["parent_run_id"], "index_copy_sha256": index_sha,
                                      "ledger_sha256": lineage["parent_ledger_sha256"]}
            if self.reference in {"C70", "C71", "C72"}:
                proof = _completed_latency_proof()
                if (proof != self._latency_proof or (self.reference == "C70" and proof["git_sha"] != record["freeze"]["head"])
                        or proof["workspace_host"] != host or proof["index_source"] != record["index_source"]
                        or proof["lock_sha256"] != record["freeze"]["lock_sha256"] or proof["run_id"] == run.name):
                    raise ValueError("s6_eval_latency_proof_changed")
                record["latency_gate"] = proof
                if self.reference == "C71":
                    prior_c70 = read_stopped_c70(proof)
                    if prior_c70 != self._stopped_c70 or prior_c70["run_id"] == run.name:
                        raise ValueError("s6_eval_stopped_c70_proof_changed")
                    record["prior_stopped"] = prior_c70
                if self.reference == "C72":
                    from s6_eval_c72_resume import stopped

                    old = stopped()
                    old_claim = old["claim"]
                    if (old["lineage"] != self._prior_formal["lineage"]
                            or old_claim["manifest_sha256"] != manifest_sha or old_claim["workspace_host"] != host
                            or old_claim["index_source"] != record["index_source"]
                            or old_claim["freeze"]["lock_sha256"] != record["freeze"]["lock_sha256"]):
                        raise ValueError("s6_eval_c72_claim_mismatch")
                    record["prior_formal"] = old["lineage"]
        elif self._fresh:
            manifest, _ = _read_artifact(run / "manifest.json")
            if self.reference in {"C58", "C60", "C62", "C64"}:
                expected, _ = prepare(DATA_V3 if self.reference in {"C62", "C64"} else DATA_V2)
            elif self.reference in {"C61", "C63"}:
                expected, _ = prepare_t24_live(correction=self.reference == "C63")
            else:
                expected, _ = prepare_faq_live(correction=self.reference == "C59")
            if manifest != expected or manifest_sha256(manifest) != manifest_sha:
                raise ValueError("s6_eval_authorized_manifest_mismatch")
            index, _ = _read_artifact(run / "inherited-index.json")
            if (parent is None or not isinstance(index_sha, str) or not _SHA256.fullmatch(index_sha)
                    or prior["authorization"] != "C54" or prior["run_id"] != S6_EVAL_PARENT_ID
                    or prior["manifest_sha256"] != _APPROVED_MANIFEST or parent["host"] != host
                    or parent["ledger"]["sha256"] != S6_EVAL_PARENT_SHA
                    or index["parent_run_id"] != S6_EVAL_PARENT_ID or index["copy_sha256"] != index_sha
                    or index["checked"]["sources"] != {row["faq_id"]: row["content_hash"] for row in parent["policies"]}):
                raise ValueError("s6_eval_fresh_index_claim_mismatch")
            record["ledger_profile"] = self.ledger_profile
            record["index_source"] = {"run_id": S6_EVAL_PARENT_ID, "ledger_sha256": S6_EVAL_PARENT_SHA,
                                      "index_copy_sha256": index_sha}
            if self._stopped_t24_proof:
                proof = _stopped_t24_proof()
                if (proof != self._stopped_t24_proof or proof["workspace_host"] != host
                        or proof["index_source"] != record["index_source"]
                        or proof["lock_sha256"] != record["freeze"]["lock_sha256"]):
                    raise ValueError("s6_eval_stopped_t24_proof_changed")
                record["prior_stopped"] = proof
            if self._t24_proof:
                proof = _completed_t24_proof()
                if (proof != self._t24_proof or proof["workspace_host"] != host
                        or proof["index_source"] != record["index_source"]
                        or proof["lock_sha256"] != record["freeze"]["lock_sha256"]):
                    raise ValueError("s6_eval_t24_live_proof_changed")
                record["t24_live_proof"] = proof
            if self._stopped_proof:
                proof = _stopped_faq_proof()
                if proof != self._stopped_proof or proof["workspace_host"] != host:
                    raise ValueError("s6_eval_stopped_faq_proof_changed")
                record["prior_stopped"] = proof
            if self._faq_proof:
                proof = _completed_faq_proof()
                if proof != self._faq_proof or proof["workspace_host"] != host:
                    raise ValueError("s6_eval_faq_live_proof_changed")
                record["faq_live_proof"] = proof
            if self._prior_formal:
                prior_formal = read_stopped_v3() if self.reference == "C64" else read_stopped_formal()
                old = prior_formal["claim"]
                if (prior_formal["lineage"] != self._prior_formal["lineage"]
                        or old["index_source"] != record["index_source"]
                        or old["workspace_host"] != host
                        or old["freeze"]["lock_sha256"] != record["freeze"]["lock_sha256"]):
                    raise ValueError("s6_eval_resume_claim_mismatch")
                record["prior_formal"] = prior_formal["lineage"]
        if record["freeze"]["head"] != self.git_sha or not record["freeze"]["worktree_clean"]:
            raise ValueError("s6_eval_git_freeze_changed")
        descriptor = os.open(self.claim_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as out:
            json.dump(record, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        directory = os.open(WORK, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self.record = record
        return record

    def validate(self, run: Path, manifest_sha: str) -> str:
        if not self.record or self.claim_path.is_symlink():
            raise ValueError("s6_eval_authorization_binding_invalid")
        current = json.loads(self.claim_path.read_text(encoding="utf-8"))
        if (current != self.record
                or current["run_id"] != run.name or current["manifest_sha256"] != manifest_sha):
            raise ValueError("s6_eval_authorization_binding_invalid")
        return current["workspace_host"]

    def read_key(self) -> str:
        if not self.record:
            raise ValueError("s6_eval_authorization_required")
        key = _read_project_key(str(ROOT))
        digest = sha256(key.encode()).digest()
        if self._key_digest not in (None, digest):
            raise ValueError("s6_eval_approved_key_changed")
        self._key_digest = digest
        return key
