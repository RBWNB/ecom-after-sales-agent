"""验证 C62 中断前缀，并限定后继批次只能从尚未派发的 C21 继续。"""

from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from after_sales_agent.evaluation.live_budget import (S6_EVAL_SCENE, S6_EVAL_V2_LIMIT_MICROS, S6_EVAL_V2_LIMITS, S6_EVAL_V2_PROFILE,
                                          S6_EVAL_V3_RESUME_LIMIT_MICROS, S6_EVAL_V3_RESUME_LIMITS)
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA
from prepare_s6_evaluation import DATA_V3, manifest_sha256, prepare
from run_s6_smoke import LOCAL_ENV, ROOT
from s6_eval_fixtures import FIXTURES, WORK, target
from s6_eval_resume import _read, _validate_records
from verify_s6_case import verify_case


C62_RUN_ID = "9760ab8e-c55e-4ff9-a6e3-4f05f4bb24fa"
C62_HEAD = "42898bcd8422f464d0cf9bfe3eff069e54b26db0"
_C62_CLAIM = "bb704b11ad392f6eb5ef9309c934c3ba1e70ec3a45badd5543dbd00be4c9d769"
_C62_CAPTURE = "262a011c51ab79a4a30574f0ececae4d8ac651144b6e2dfb1ba1c033f1461780"
_C62_LEDGER = "5c9dec1886cc01f5f2307ee1ea87f9b32a4cef0f8f9a2c68beebc558013bedab"
_C62_WAL = "51d9b545cfe6ea8930cda09a4b1d05f60283dfda5269b312539ef2c2b2e6b6d6"
_C62_REVIEWS = "1b29da004852af895ce3f55662831812dc2edba0ac78748e8885521680ee2d9a"
_C21_MYSQL_RECEIPT = "57c378942d7ef3c0a5f34b6f88066a44c40278f28154343befd9cfd1ea8f8eae"
_C21 = "C21"
_C21_SCOPE = "cases/C21/provider/scope.json"
_STOP_CODE = "s6_eval_supervisor_interrupted_pre_dispatch"
_FAULTS = ("S17", "S18", "S19", "S20")
_LIVE_FINISHED = tuple(f"C{i:02}" for i in range(1, 21))
_FINISHED = (*_FAULTS, *_LIVE_FINISHED)
_COUNTS = {"AGENT_CHAT": 39, "EVIDENCE_CHECK": 8, "QUERY_EMBEDDING": 8, "INDEX_EMBEDDING": 0}
_COST_MICROS = 50_404
_STOP_MISSING = {"fixture_authority_missing_or_mismatch", "write_audit_missing", "write_receipt_delta_mismatch",
                 "receipt_hash_missing", "read_audit_missing", "request_terminal_missing"}
_RUN_FILES = ("manifest.json", "freeze.json", "execution-claim.json", "inherited-index.json", "policy.json", "target.json",
              "cases/C21/case.json", _C21_SCOPE)
_EVAL_CHANGES = {
    "AGENTS.md", "PLANS.md", "outputs/毕业设计-设计讨论与技术选型记录.md",
    "agent/src/after_sales_agent/live_budget.py", "agent/src/after_sales_agent/s6_eval_runtime.py",
    "agent/tests/test_s6_eval_budget.py", "agent/tests/test_s6_eval_runtime.py",
    "scripts/run_s6_eval_rehearsal.py", "scripts/s6_eval_authorization.py", "scripts/s6_eval_v3_resume.py",
    "scripts/score_s6_formal_run.py",
}


def require_v3_resume_source(head: str) -> None:
    """允许续测取证代码变化，保留原应用、依赖、题单和政策。"""
    if not isinstance(head, str) or not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("s6_eval_v3_resume_source_changed")
    try:
        common = subprocess.run(["git", "merge-base", "--is-ancestor", C62_HEAD, head], cwd=ROOT,
                                env=LOCAL_ENV, capture_output=True, check=False, timeout=5)
        diff = subprocess.check_output(["git", "diff", "--no-ext-diff", "--name-only", "-z", C62_HEAD, head, "--"],
                                       cwd=ROOT, env=LOCAL_ENV, timeout=5).decode("utf-8")
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("s6_eval_v3_resume_source_changed") from None
    if common.returncode or any(path not in _EVAL_CHANGES and not path.startswith(("docs/", "scripts/tests/"))
                                for path in diff.strip("\0").split("\0") if path):
        raise ValueError("s6_eval_v3_resume_source_changed")


def _read_ledger(run: Path, c21_segment: str) -> tuple[dict, dict]:
    """读取经固定摘要校验的副本，避免 SQLite 恢复过程触碰原账本及其 WAL。"""
    original, original_sha = _read(run / "budget.sqlite")
    wal, wal_sha = _read(run / "budget.sqlite-wal")
    if (original_sha, wal_sha) != (_C62_LEDGER, _C62_WAL) or (run / "budget.sqlite-journal").exists():
        raise ValueError("s6_eval_v3_resume_ledger_invalid")
    try:
        with TemporaryDirectory(prefix="s6-c62-ledger-") as temp:
            path = Path(temp) / "budget.sqlite"
            path.write_bytes(original)
            path.with_name("budget.sqlite-wal").write_bytes(wal)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA query_only=ON")
                ledger = db.execute("SELECT run_id,schema_version,halt_code,current_scene,limits_json FROM live_budget_run").fetchone()
                money = db.execute("SELECT limit_micros,qwen_attempt_micros,embedding_attempt_micros,policy_sha256 "
                                   "FROM live_budget_money").fetchone()
                segments = [dict(row) for row in db.execute("SELECT * FROM live_budget_segments ORDER BY created_at")]
                scenes = [dict(row) for row in db.execute("SELECT * FROM live_budget_scenes")]
                invalid = any(db.execute(f"SELECT 1 FROM {table}").fetchone() for table in (
                    "live_budget_carry", "live_budget_denials", "live_budget_inherited_scenes",
                    "live_budget_faults", "live_budget_phases",
                ))
                invocations = db.execute("SELECT invocation_id,state,error_code FROM live_budget_invocations").fetchall()
                rows = [dict(row) for row in db.execute(
                    "SELECT a.attempt_id,a.invocation_id,i.call_id,i.kind,i.scene,i.segment,i.turn_id,i.node,"
                    "a.number AS attempt,a.created_at,c.reserved_micros,c.cost_micros,c.input_tokens,"
                    "c.output_tokens,c.settled_at FROM live_budget_attempts a "
                    "JOIN live_budget_invocations i USING(invocation_id) "
                    "LEFT JOIN live_budget_attempt_costs c USING(attempt_id)"
                )]
    except sqlite3.Error:
        raise ValueError("s6_eval_v3_resume_ledger_invalid") from None
    limits = asdict(S6_EVAL_V2_LIMITS)
    limits["scene_qwen"] = list(limits["scene_qwen"])
    if (ledger is None or tuple(ledger)[:4] != (C62_RUN_ID, 6, None, S6_EVAL_SCENE)
            or json.loads(ledger["limits_json"]) != limits
            or money is None or tuple(money) != (S6_EVAL_V2_LIMIT_MICROS, FLASH_COST_POLICY["qwen_attempt_micros"],
                                FLASH_COST_POLICY["embedding_attempt_micros"], FLASH_POLICY_SHA)
            or [(scene["scene"], scene["state"], scene["completed_at"]) for scene in scenes] != [(S6_EVAL_SCENE, "OPEN", None)]
            or invalid or len(segments) != len(_LIVE_FINISHED) + 1 or segments[-1]["segment"] != c21_segment
            or segments[-1]["sealed"] or segments[-1]["sealed_at"] is not None
            or any(not segment["sealed"] or not segment["sealed_at"] for segment in segments[:-1])
            or {row["segment"] for row in rows} != {segment["segment"] for segment in segments[:-1]}
            or any(row["state"] != "FINISHED" or row["error_code"] is not None for row in invocations)
            or {row["invocation_id"] for row in invocations} != {row["invocation_id"] for row in rows}
            or len(invocations) != len(rows) or len({row["call_id"] for row in rows}) != len(rows)
            or any(row["scene"] != S6_EVAL_SCENE or row["attempt"] != 1 or not row["settled_at"]
                   or any(row[key] is None for key in ("cost_micros", "input_tokens", "output_tokens")) for row in rows)
            or Counter(row["kind"] for row in rows) != Counter(_COUNTS)
            or sum(row["cost_micros"] for row in rows) != _COST_MICROS):
        raise ValueError("s6_eval_v3_resume_ledger_invalid")
    budget = {
        "run_id": C62_RUN_ID, "schema_version": 6, "limits": limits, "carry_in": None,
        "halted": True, "halt_code": _STOP_CODE, "ledger_halted": False, "current_scene": S6_EVAL_SCENE,
        "http_attempts": _COUNTS.copy(), "total_http_attempts": len(rows), "scenes": scenes,
        "inherited_scenes": [], "local_faults": [], "adapter_reserved": _COUNTS.copy(),
        "adapter_entered": _COUNTS.copy(), "reservation_only": dict.fromkeys(_COUNTS, 0),
        "cumulative_adapter_reserved": _COUNTS.copy(), "cumulative_http_attempts": _COUNTS.copy(),
        "cumulative_total_http_attempts": len(rows),
        "remaining": {"qwen_calls": limits["qwen_calls"] - _COUNTS["AGENT_CHAT"] - _COUNTS["EVIDENCE_CHECK"],
                      "index_calls": limits["index_calls"] - _COUNTS["INDEX_EMBEDDING"],
                      "query_calls": limits["query_calls"] - _COUNTS["QUERY_EMBEDDING"],
                      "qwen_http_attempts": limits["qwen_http_attempts"] - _COUNTS["AGENT_CHAT"] - _COUNTS["EVIDENCE_CHECK"],
                      "total_http_attempts": limits["total_http_attempts"] - len(rows)},
        "segments": [{**segment, "sealed": bool(segment["sealed"])} for segment in segments], "denials": [],
        "money": {"limit_micros": money["limit_micros"], "policy_sha256": money["policy_sha256"],
                  "qwen_attempt_micros": money["qwen_attempt_micros"], "embedding_attempt_micros": money["embedding_attempt_micros"],
                  "settled_micros": _COST_MICROS, "local_settled_micros": _COST_MICROS, "carried_micros": 0,
                  "committed_upper_micros": _COST_MICROS, "unsettled_reserved_micros": 0,
                  "remaining_micros": money["limit_micros"] - _COST_MICROS},
    }
    if (any(getattr(S6_EVAL_V3_RESUME_LIMITS, key) != remaining for key, remaining in budget["remaining"].items())
            or S6_EVAL_V3_RESUME_LIMIT_MICROS != budget["money"]["remaining_micros"]):
        raise ValueError("s6_eval_v3_resume_limits_invalid")
    return budget, {row["call_id"]: row for row in rows}


def _read_capture(run: Path) -> dict:
    paths = list(_RUN_FILES)
    for sample in _FINISHED:
        folder = f"cases/{sample}"
        paths.extend(f"{folder}/{name}" for name in ("case.json", "browser.json", "structural-verdict.json"))
        if sample in _LIVE_FINISHED:
            paths.extend(f"{folder}/{name}" for name in ("log-reconciliation.json", "provider/scope.json"))
    files = {name: _read(run / name) for name in paths}
    cases = run / "cases"
    partial = cases / _C21
    if (manifest_sha256({name: digest for name, (_, digest) in files.items()}) != _C62_CAPTURE
            or cases.is_symlink() or {path.name for path in cases.iterdir()} != {*_FINISHED, _C21}
            or {path.name for path in partial.iterdir()} != {"case.json", "java.log", "provider"}
            or {path.name for path in (partial / "provider").iterdir()} != {"scope.json"}
            or (run / "run-summary.json").exists() or (run / "run-summary.json").is_symlink()):
        raise ValueError("s6_eval_v3_resume_capture_invalid")
    return {name: json.loads(data) for name, (data, _) in files.items()}


def read_stopped_v3() -> dict:
    """只读绑定 C62 的证据和账本；中断状态供评分使用，不改写原记录。"""
    run = WORK / C62_RUN_ID
    target(run)
    capture = _read_capture(run)
    manifest, claim, freeze = (capture[name] for name in ("manifest.json", "execution-claim.json", "freeze.json"))
    expected, frozen = prepare(DATA_V3)
    digest = frozen["manifest_sha256"]
    global_claim, claim_sha = _read(WORK / "c62.claim.json")
    if (manifest != expected or freeze != frozen or claim_sha != _C62_CLAIM or json.loads(global_claim) != claim
            or (claim["authorization"], claim["run_id"], claim["freeze"]["head"], claim["manifest_sha256"],
                claim["model"], claim["cost_policy_sha256"], claim["ledger_profile"], claim["limit_micros"], claim["http_limit"])
            != ("C62", C62_RUN_ID, C62_HEAD, digest, FLASH_MODEL, FLASH_POLICY_SHA, S6_EVAL_V2_PROFILE,
                S6_EVAL_V2_LIMIT_MICROS, S6_EVAL_V2_LIMITS.total_http_attempts)):
        raise ValueError("s6_eval_v3_resume_claim_invalid")
    sample_map = {row["sample_id"]: row for row in manifest["samples"]}
    planned = (*_FAULTS, *(sample for sample, row in sample_map.items() if row["origin"] == "live"))
    remaining = planned[len(_FINISHED):]
    if planned[:len(_FINISHED)] != _FINISHED or len(remaining) != 96 or remaining[0] != _C21:
        raise ValueError("s6_eval_v3_resume_scope_invalid")
    c21_scope = capture[_C21_SCOPE]
    c21_hash = sample_map[_C21]["case_sha256"]
    if (manifest_sha256(capture["cases/C21/case.json"]) != c21_hash
            or c21_scope != {"run_id": C62_RUN_ID, "sample_id": _C21, "segment": c21_scope["segment"],
                             "manifest_sha256": digest, "case_sha256": c21_hash}):
        raise ValueError("s6_eval_v3_resume_scope_invalid")
    budget, attempts = _read_ledger(run, c21_scope["segment"])
    fixtures = json.loads(_read(FIXTURES)[0])
    reviews_bytes, reviews_sha = _read(run / "semantic-review.json")
    reviews = json.loads(reviews_bytes)
    if (reviews_sha != _C62_REVIEWS or (reviews["run_id"], reviews["manifest_sha256"]) != (C62_RUN_ID, digest)
            or manifest_sha256(fixtures) != manifest["fixture_sha256"]):
        raise ValueError("s6_eval_v3_resume_reviews_invalid")
    reviewed = set()
    for sample in _FINISHED:
        folder = f"cases/{sample}"
        case, browser, verdict = (capture[f"{folder}/{name}"] for name in (
            "case.json", "browser.json", "structural-verdict.json",
        ))
        item = sample_map[sample]
        if (manifest_sha256(case) != item["case_sha256"] or browser["manifest_sha256"] != digest
                or browser["evidence_mode"] != item["origin"] or verify_case(case, browser, fixtures) != verdict
                or verdict["hard_failures"] or _STOP_MISSING.intersection(verdict["missing_evidence"])
                or sample in _FAULTS and verdict["missing_evidence"]):
            raise ValueError("s6_eval_v3_resume_case_invalid")
        if not verdict["missing_evidence"]:
            review = reviews["samples"].get(sample, {})
            if (review.get("verdict") not in {"pass", "fail"} or not str(review.get("reason", "")).strip()
                    or review.get("public_sse_sha256") != verdict["evidence_sha256"]["public_sse"]):
                raise ValueError("s6_eval_v3_resume_reviews_invalid")
            reviewed.add(sample)
        if sample in _LIVE_FINISHED:
            log = capture[f"{folder}/log-reconciliation.json"]
            scope = capture[f"{folder}/provider/scope.json"]
            if (scope != {"run_id": C62_RUN_ID, "sample_id": sample, "segment": log["segment"],
                          "manifest_sha256": digest, "case_sha256": item["case_sha256"]}
                    or any(log[key] != value for key, value in scope.items())
                    or (log["origin"], log["status"], log["thread_id"], log["halted"], log["halt_code"])
                    != ("live", "passed", browser["thread_id"], False, None) or log["errors"]
                    or log["collector"]["segment"] != log["segment"]
                    or {row["call_id"] for row in log["http_attempts"]} != {row["call_id"] for row in log["collector"]["records"]}
                    or any(attempts.get(row["call_id"]) != row for row in log["http_attempts"])):
                raise ValueError("s6_eval_v3_resume_log_invalid")
            _validate_records(log["collector"], attempts, browser)
    if attempts or set(reviews["samples"]) != reviewed:
        raise ValueError("s6_eval_v3_resume_evidence_invalid")
    receipt, receipt_sha = _read(WORK / "c62-c21-mysql-receipt.json")
    if (receipt_sha != _C21_MYSQL_RECEIPT or json.loads(receipt) != {
            "schema_version": 1, "run_id": C62_RUN_ID, "sample_id": _C21, "ai_call_rows": 0, "business_rows": 0,
    }):
        raise ValueError("s6_eval_v3_resume_c21_receipt_invalid")
    lineage = {"run_id": C62_RUN_ID, "git_sha": C62_HEAD, "claim_sha256": claim_sha, "evidence_sha256": _C62_CAPTURE,
               "ledger_sha256": _C62_LEDGER, "ledger_wal_sha256": _C62_WAL, "reviews_sha256": reviews_sha,
               "pre_dispatch_receipt_sha256": receipt_sha, "interrupted_before_sample": _C21,
               "http_attempts": budget["total_http_attempts"], "settled_upper_micros": _COST_MICROS}
    summary = {"run_id": C62_RUN_ID, "offline": False, "finished": list(_FINISHED), "planned": list(planned),
               "budget": budget, "failed_sample": None, "stop_code": _STOP_CODE}
    return {"run": run, "manifest": manifest, "claim": claim, "summary": summary, "finished": _FINISHED,
            "remaining": remaining, "reviews": reviews, "failed_sample": None, "lineage": lineage}
