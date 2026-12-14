"""只读核验 C58 封存前缀与 C60 可续测范围。"""

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess

from prepare_s6_evaluation import DATA_V2, manifest_sha256, prepare
from run_s6_smoke import LOCAL_ENV, ROOT
from s6_eval_fixtures import WORK, target

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_RESUME_LIMIT_MICROS, S6_EVAL_RESUME_LIMITS, S6_EVAL_SCENE,
    S6_EVAL_V2_LIMIT_MICROS, S6_EVAL_V2_LIMITS, S6_EVAL_V2_PROFILE,
)
from after_sales_agent.evaluation.s6_eval_runtime import CALL_LOG_FIELDS
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA


C58_RUN_ID = "1dcf4e52-d9ef-4efe-81d3-e69a79f44f6b"
C58_HEAD = "cf6771bff90ffb18fa6cb50700aa66203e7073c1"
_C58_LEDGER = "7a76b97cff480eed41ef41a1234967f4500614a65ec43271e804039584367b2e"
_C58_SUMMARY = "e11b81ac42d41a1851cbc4b84d0e6e025b8f1016dc5e71ae82f810260c52fa94"
_C58_CLAIM = "8235e74a8d93d0abfd4259e157557829986d2708ae58938a697f58e2766f4f27"
_C58_ARTIFACTS = "fcad96d9e8c79f3be0638da01079751a21bda79c60bb31c7e85d9d75528a713f"
_FAILED = "C13"
_FAILED_COLLECTOR = "cases/C13/provider/80f2639e-fe09-4859-8200-e118590f12b1.json"
_FAULTS = ("S17", "S18", "S19", "S20")
_FINISHED = (*_FAULTS, *(f"C{i:02}" for i in range(1, 13)))
_RUN_FILES = ("manifest.json", "semantic-review.json", "formal-score.json", "inherited-index.json",
              "policy.json", "freeze.json", "run-summary.json", "execution-claim.json")
_EVAL_CHANGES = {
    "AGENTS.md", "PLANS.md", "outputs/毕业设计-设计讨论与技术选型记录.md",
    "agent/src/after_sales_agent/live_budget.py", "agent/src/after_sales_agent/s6_eval_runtime.py",
    "agent/tests/test_s6_eval_budget.py", "agent/tests/test_s6_eval_runtime.py",
    "scripts/capture_s6_case.cjs", "scripts/run_s6_eval_rehearsal.py", "scripts/s6_eval_authorization.py",
    "scripts/s6_eval_browser.cjs", "scripts/s6_eval_resume.py", "scripts/score_s6_formal_run.py",
}


def require_formal_resume_source(head: str) -> None:
    """允许新增取证和报告，冻结应用、锁文件与原题单。"""
    if not isinstance(head, str) or not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("s6_eval_resume_source_changed")
    try:
        common = subprocess.run(
            ["git", "merge-base", "--is-ancestor", C58_HEAD, head],
            cwd=ROOT, env=LOCAL_ENV, capture_output=True, check=False, timeout=5,
        )
        changed = subprocess.check_output(
            ["git", "diff", "--no-ext-diff", "--name-only", "-z", C58_HEAD, head, "--"],
            cwd=ROOT, env=LOCAL_ENV, timeout=5,
        ).decode("utf-8").strip("\0").split("\0")
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("s6_eval_resume_source_changed") from None
    if common.returncode or any(
        path not in _EVAL_CHANGES and not path.startswith(("docs/", "scripts/tests/"))
        for path in filter(None, changed)
    ):
        raise ValueError("s6_eval_resume_source_changed")


def _read(path: Path) -> tuple[bytes, str]:
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("s6_eval_resume_artifact_invalid")
    data = path.read_bytes()
    return data, sha256(data).hexdigest()


def _read_attempts(path: Path) -> dict:
    data, digest = _read(path)
    if (any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))
            or digest != _C58_LEDGER):
        raise ValueError("s6_eval_resume_ledger_invalid")
    with closing(sqlite3.connect(":memory:")) as db:
        # The sealed file retains a WAL header. Normalize only the pinned copy.
        db.deserialize(data[:18] + b"\x01\x01" + data[20:])
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        run = db.execute("SELECT run_id,schema_version,halt_code,current_scene FROM live_budget_run").fetchone()
        money = db.execute("SELECT limit_micros,policy_sha256 FROM live_budget_money").fetchone()
        segments = db.execute("SELECT segment,sealed FROM live_budget_segments").fetchall()
        rows = [dict(row) for row in db.execute(
            "SELECT a.attempt_id,a.invocation_id,i.call_id,i.kind,i.scene,i.segment,i.turn_id,i.node,"
            "a.number AS attempt,a.created_at,c.reserved_micros,c.cost_micros,c.input_tokens,"
            "c.output_tokens,c.settled_at FROM live_budget_attempts a "
            "JOIN live_budget_invocations i USING(invocation_id) "
            "LEFT JOIN live_budget_attempt_costs c USING(attempt_id)"
        )]
        if (tuple(run) != (C58_RUN_ID, 6, "s6_eval_segment_not_reconciled", S6_EVAL_SCENE)
                or tuple(money) != (S6_EVAL_V2_LIMIT_MICROS, FLASH_POLICY_SHA)
                or len(segments) != 13 or not all(row["sealed"] == 1 for row in segments)
                or db.execute("SELECT 1 FROM live_budget_carry").fetchone()
                or db.execute("SELECT 1 FROM live_budget_invocations WHERE state!='FINISHED' OR error_code IS NOT NULL").fetchone()
                or len(rows) != 32 or len({row["invocation_id"] for row in rows}) != len(rows)
                or {row["segment"] for row in rows} != {row["segment"] for row in segments}
                or any(not row["settled_at"] or row["cost_micros"] is None or row["attempt"] != 1 for row in rows)):
            raise ValueError("s6_eval_resume_ledger_invalid")
    return {row["call_id"]: row for row in rows}


def _validate_records(collector: dict, attempts: dict, browser: dict) -> list[dict]:
    records = collector["records"]
    ids = {row["call_id"] for row in records}
    count = len(records)
    snapshot = collector["snapshot"]
    turns = {turn["request"]["turn_id"] for turn in browser["turns"]}
    by_turn = Counter(row["turn_id"] for row in records)
    if (collector["status"] != "passed" or collector["errors"] or not count or len(ids) != count
            or collector["unmatched_records"] or not snapshot["reconciled"]
            or any(snapshot[key] != count for key in ("expected", "delivered", "accepted"))
            or any(snapshot[key] != 0 for key in ("duplicates", "dropped", "undelivered", "failed", "pending"))
            or {row["turn_id"] for row in collector["turns"]} != turns
            or any(not row["reconciled"] or row["dropped"] or row["undelivered"]
                   or any(row[key] != by_turn[row["turn_id"]] for key in ("expected", "delivered", "database_count"))
                   for row in collector["turns"])
            or ids != {key for key, row in attempts.items() if row["segment"] == collector["segment"]}):
        raise ValueError("s6_eval_resume_collector_invalid")
    for record in records:
        attempt = attempts.pop(record["call_id"])
        embedding = attempt["kind"] == "QUERY_EMBEDDING"
        if (record["status"] != "SUCCESS" or record["error_code"] is not None
                or record["agent_thread_id"] != browser["thread_id"] or record["turn_id"] not in turns
                or (record["turn_id"], record["call_type"], record["node_name"], record["input_tokens"])
                != (attempt["turn_id"], attempt["kind"], attempt["node"], attempt["input_tokens"])
                or (0 if embedding else record["output_tokens"]) != attempt["output_tokens"]):
            raise ValueError("s6_eval_resume_call_binding_invalid")
    return sorted(({key: row[key] for key in CALL_LOG_FIELDS} for row in records), key=lambda row: row["call_id"])


def read_stopped_formal() -> dict:
    """绑定 C58 原始浏览器证据和独立费用复核，保留 C13 首次错误。"""
    run = WORK / C58_RUN_ID
    target(run)
    paths = list(_RUN_FILES)
    paths.append(_FAILED_COLLECTOR)
    for sample in (*_FINISHED, _FAILED):
        folder = f"cases/{sample}"
        paths.extend((f"{folder}/case.json", f"{folder}/browser.json"))
        if sample != _FAILED:
            paths.append(f"{folder}/structural-verdict.json")
            if sample not in _FAULTS:
                paths.append(f"{folder}/log-reconciliation.json")
    loaded = {name: _read(run / name) for name in paths}
    evidence_sha = manifest_sha256({name: digest for name, (_, digest) in loaded.items()})
    global_claim, claim_sha = _read(WORK / "c58.claim.json")
    if (evidence_sha != _C58_ARTIFACTS or claim_sha != _C58_CLAIM
            or loaded["execution-claim.json"][0] != global_claim or loaded["run-summary.json"][1] != _C58_SUMMARY
            or (run / "cases").is_symlink()
            or {path.name for path in (run / "cases").iterdir()} != {*_FINISHED, _FAILED}
            or os.path.lexists(run / "cases/C13/log-reconciliation.json")):
        raise ValueError("s6_eval_resume_seal_invalid")
    artifacts = {name: json.loads(data) for name, (data, _) in loaded.items()}
    manifest, summary, claim = (artifacts[name] for name in ("manifest.json", "run-summary.json", "execution-claim.json"))
    expected, frozen = prepare(DATA_V2)
    digest = frozen["manifest_sha256"]
    case_map = {case["sample_id"]: case for case in manifest["samples"]}
    planned = (*_FAULTS, *(sample for sample, case in case_map.items() if case["origin"] == "live"))
    remaining = planned[len(_FINISHED) + 1:]
    if (manifest != expected or claim["manifest_sha256"] != digest or claim["freeze"]["head"] != C58_HEAD
            or claim["authorization"] != "C58" or claim["run_id"] != run.name or claim["model"] != FLASH_MODEL
            or claim["cost_policy_sha256"] != FLASH_POLICY_SHA or claim["ledger_profile"] != S6_EVAL_V2_PROFILE
            or summary["run_id"] != run.name or summary["offline"] is not False
            or tuple(summary["planned"]) != planned or planned[:len(_FINISHED) + 1] != (*_FINISHED, _FAILED)
            or tuple(summary["finished"]) != _FINISHED or summary["failed_sample"] != _FAILED
            or summary["stop_code"] != "s6_eval_reconciliation_not_idle" or len(remaining) != 103):
        raise ValueError("s6_eval_resume_scope_invalid")
    attempts = _read_attempts(run / "budget.sqlite")
    counts = Counter(row["kind"] for row in attempts.values())
    cost = sum(row["cost_micros"] for row in attempts.values())
    budget = summary["budget"]
    if (counts != {"AGENT_CHAT": 26, "EVIDENCE_CHECK": 3, "QUERY_EMBEDDING": 3} or cost != 29_236
            or budget["halted"] is not True or budget["carry_in"] is not None
            or budget["total_http_attempts"] + S6_EVAL_RESUME_LIMITS.total_http_attempts != S6_EVAL_V2_LIMITS.total_http_attempts
            or counts.total() != budget["total_http_attempts"]
            or counts["AGENT_CHAT"] + counts["EVIDENCE_CHECK"] + S6_EVAL_RESUME_LIMITS.qwen_calls != S6_EVAL_V2_LIMITS.qwen_calls
            or counts["QUERY_EMBEDDING"] + S6_EVAL_RESUME_LIMITS.query_calls != S6_EVAL_V2_LIMITS.query_calls
            or cost != budget["money"]["committed_upper_micros"] or budget["money"]["unsettled_reserved_micros"]
            or cost + S6_EVAL_RESUME_LIMIT_MICROS != S6_EVAL_V2_LIMIT_MICROS):
        raise ValueError("s6_eval_resume_limits_invalid")
    for sample in (*_FINISHED, _FAILED):
        folder = f"cases/{sample}"
        case, browser = artifacts[f"{folder}/case.json"], artifacts[f"{folder}/browser.json"]
        item = case_map[sample]
        if (manifest_sha256(case) != item["case_sha256"] or browser["manifest_sha256"] != digest
                or browser["evidence_mode"] != item["origin"]):
            raise ValueError("s6_eval_resume_case_invalid")
        if sample not in (*_FAULTS, _FAILED):
            log = artifacts[f"{folder}/log-reconciliation.json"]
            if (log["run_id"], log["sample_id"], log["manifest_sha256"], log["thread_id"], log["status"], log["halted"]) != (
                run.name, sample, digest, browser["thread_id"], "passed", False
            ) or any(attempts.get(row["call_id"]) != row for row in log["http_attempts"]):
                raise ValueError("s6_eval_resume_reconciliation_invalid")
            _validate_records(log["collector"], attempts, browser)
    failed = artifacts["cases/C13/browser.json"]
    request = failed["turns"][0]["request"]
    failed_rows = _validate_records(artifacts[_FAILED_COLLECTOR], attempts, failed)
    receipt_bytes, receipt_sha = _read(WORK / "c58-c13-mysql-receipt.json")
    if (attempts or len(failed["turns"]) != 1 or request["status"] != "error" or request["done_us"] is not None
            or request["terminal_status"] is not None or request["error_code"] != "sse_read_failed"
            or json.loads(receipt_bytes) != {"schema_version": 1, "run_id": run.name, "sample_id": _FAILED,
                "collector_sha256": loaded[_FAILED_COLLECTOR][1], "rows_sha256": manifest_sha256({"rows": failed_rows}),
                "count": 4, "business_rows": 0}):
        raise ValueError("s6_eval_resume_c13_receipt_invalid")
    lineage = {"run_id": run.name, "git_sha": C58_HEAD, "claim_sha256": claim_sha, "summary_sha256": _C58_SUMMARY,
               "ledger_sha256": _C58_LEDGER, "evidence_sha256": evidence_sha, "billing_receipt_sha256": receipt_sha,
               "http_attempts": counts.total(), "settled_upper_micros": cost}
    return {"run": run, "manifest": manifest, "summary": summary, "claim": claim, "finished": _FINISHED,
            "failed_sample": _FAILED, "remaining": remaining, "lineage": lineage, "billing_only": {_FAILED: receipt_sha}}
