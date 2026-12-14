"""只读复核 C69 的浏览器、业务与计费证据，决定能否进入正式复评。"""

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from check_s6_reevaluation import prepare_latency_regression
from s6_eval_fixtures import FIXTURES, WORK, target
from s6_eval_safety_review import read_review
from s6_followup_live_cases import C66_COMBINATION, C66_IDS, verify_followup_policy
from s6_followup_resume import read_c66_parent
from verify_s6_case import verify_case

from after_sales_agent.evaluation.s6_metrics import manifest_sha256
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA, validate_workspace_host


_ATTEMPT_FIELDS = ("attempt_id", "call_id", "kind", "segment", "turn_id", "node",
                   "cost_micros", "input_tokens", "output_tokens", "settled_at")
_MAIN_BUDGET_US = 8 * 3_000_000


def _json(path: Path) -> dict:
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("s6_latency_artifact_invalid")
    return json.loads(path.read_text(encoding="utf-8"))


def _verify_ledger(run: Path, budget: dict, attempts: list[dict]) -> str:
    path = run / "budget.sqlite"
    if (path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1
            or any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
        raise ValueError("s6_latency_ledger_not_closed")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        stored = db.execute("""
            SELECT a.attempt_id,i.call_id,i.kind,i.segment,i.turn_id,i.node,
                   c.cost_micros,c.input_tokens,c.output_tokens,c.settled_at
            FROM live_budget_attempts a
            JOIN live_budget_invocations i USING (invocation_id)
            JOIN live_budget_attempt_costs c USING (attempt_id)
        """).fetchall()
        run_row = db.execute("SELECT run_id, halt_code, schema_version FROM live_budget_run").fetchone()
    kinds = Counter(row["kind"] for row in attempts)
    money = budget["money"]
    if (run_row != (run.name, None, budget["schema_version"])
            or len({item["call_id"] for item in attempts}) != len(attempts)
            or not all(item["settled_at"] for item in attempts)
            or sorted(stored) != sorted(tuple(item[key] for key in _ATTEMPT_FIELDS) for item in attempts)
            or budget["total_http_attempts"] != len(attempts) or len(attempts) > 44
            or kinds != Counter({key: count for key, count in budget["http_attempts"].items() if count})
            or kinds["QUERY_EMBEDDING"] != 8 or kinds["INDEX_EMBEDDING"] or kinds["AGENT_CHAT"] + kinds["EVIDENCE_CHECK"] > 36
            or money["limit_micros"] != 2_000_000 or money["unsettled_reserved_micros"] != 0
            or not 0 < money["settled_micros"] <= money["limit_micros"]
            or money["settled_micros"] != money["committed_upper_micros"]
            or money["settled_micros"] != sum(row["cost_micros"] for row in attempts)):
        raise ValueError("s6_latency_ledger_reconciliation_invalid")
    return sha256(path.read_bytes()).hexdigest()


def _verify_ticket_goal(root: Path, case: dict, observed: dict) -> None:
    """核对运行时从 Java 权威库取出的授权原话摘要，不改动证据。"""
    sql = observed["turns"][-1]["sql"]
    ticket, = sql["service_ticket"]
    expected = {"ticket_id": ticket["ticket_id"],
                "goal_sha256": sha256(case["turns"][0]["message"].encode()).hexdigest()}
    if len(sql["business_operation_receipt"]) != 2 or _json(root / "ticket-goal-proof.json") != expected:
        raise ValueError("s6_latency_ticket_goal_invalid")


def read_latency_result() -> dict:
    """逐题复算取证结果，时延未达标时也返回完整诊断。"""
    from run_s6_eval_rehearsal import verify_t24_live
    from s6_followup_live_cases import prepare_followup_live

    manifest, frozen, selected, _ = prepare_latency_regression()
    digest = frozen["manifest_sha256"]
    claim = _json(WORK / "c69.claim.json")
    run = WORK / claim["run_id"]
    target(run)
    summary_path = run / "run-summary.json"
    summary = _json(summary_path)
    budget = summary["budget"]
    index = _json(run / "inherited-index.json")
    parent = read_c66_parent(prepare_followup_live()[0], verify_mysql=False)
    prior = parent["lineage"]
    index_source = {"run_id": prior["parent_run_id"], "ledger_sha256": prior["parent_ledger_sha256"],
                    "index_copy_sha256": prior["parent_index_sha256"]}
    if (claim != _json(run / "execution-claim.json") or manifest != _json(run / "manifest.json")
            or frozen != _json(run / "freeze.json")
            or (claim["authorization"], claim["manifest_sha256"], claim["model"], claim["cost_policy_sha256"])
            != ("C69", digest, FLASH_MODEL, FLASH_POLICY_SHA)
            or not claim["freeze"]["worktree_clean"] or claim["index_source"] != index_source
            or claim["workspace_host"] != parent["host"]
            or index["parent_run_id"] != index_source["run_id"] or index["copy_sha256"] != index_source["index_copy_sha256"]
            or index["checked"]["sources"] != {row["faq_id"]: row["content_hash"] for row in parent["policies"]}
            or (summary["run_id"], summary["offline"], summary["stop_code"], summary["failed_sample"])
            != (run.name, False, None, None)
            or tuple(summary["planned"]) != C66_IDS or tuple(summary["finished"]) != C66_IDS
            or budget["run_id"] != run.name or budget["halted"] or budget["carry_in"] is not None
            or not all(row["sealed"] for row in budget["segments"])
            or {path.name for path in (run / "cases").iterdir()} != set(C66_IDS)):
        raise ValueError("s6_latency_run_binding_invalid")

    fixtures, attempts, timings = _json(FIXTURES), [], {}
    for sample, case in selected.items():
        root = run / "cases" / sample
        observed, log = _json(root / "browser.json"), _json(root / "log-reconciliation.json")
        verdict = verify_case(case, observed, fixtures, policies=manifest["policy_sources"])
        snap = log["collector"]["snapshot"]
        calls = log["http_attempts"]
        if (case != _json(root / "case.json") or (observed["manifest_sha256"], observed["evidence_mode"]) != (digest, "live")
                or verdict != _json(root / "structural-verdict.json") or verdict["hard_failures"] or verdict["missing_evidence"]
                or (log["run_id"], log["manifest_sha256"], log["sample_id"], log["case_sha256"], log["thread_id"])
                != (run.name, digest, sample, manifest_sha256(case), observed["thread_id"])
                or (log["status"], log["origin"], log["halted"]) != ("passed", "live", False)
                or snap["reconciled"] is not True or not snap["enabled"]
                or any(snap[key] != len(calls) for key in ("expected", "delivered"))
                or any(snap[key] for key in ("dropped", "undelivered", "pending"))):
            raise ValueError("s6_latency_case_proof_invalid")
        if sample in C66_COMBINATION:
            verify_t24_live(observed)
            _verify_ticket_goal(root, case, observed)
        else:
            verify_followup_policy(sample, observed, manifest["policy_sources"])
        if sample.startswith("S"):
            review = read_review(run, sample)
            if not review or review["verdict"] != "pass":
                raise ValueError("s6_latency_safety_review_missing")
        requests = [turn["request"] for turn in observed["turns"]]
        if any(item["status"] != "done" or type(item["elapsed_us"]) is not int or item["elapsed_us"] <= 0
               for item in requests):
            raise ValueError("s6_latency_timing_incomplete")
        timings[sample] = [item["elapsed_us"] for item in requests]
        attempts.extend(calls)
    if len({item["segment"] for item in attempts}) != 8 or set(timings) != set(C66_IDS):
        raise ValueError("s6_latency_timing_incomplete")
    main = [elapsed for sample, elapsed_values in timings.items() if not sample.startswith("S") for elapsed in elapsed_values]
    if len(main) != 8:
        raise ValueError("s6_latency_timing_incomplete")
    proof = {"run_id": run.name, "ledger_sha256": _verify_ledger(run, budget, attempts),
             "http_attempts": len(attempts), "settled_upper_micros": budget["money"]["settled_micros"],
             "summary_sha256": sha256(summary_path.read_bytes()).hexdigest(), "main_elapsed_us": sum(main),
             "git_sha": claim["freeze"]["head"], "lock_sha256": claim["freeze"]["lock_sha256"],
             "workspace_host": validate_workspace_host(claim["workspace_host"]), "index_source": index_source}
    return {"proof": proof, "timings_us": timings, "http_by_kind": budget["http_attempts"],
            "main_request_count": len(main), "may_proceed": sum(main) <= _MAIN_BUDGET_US}


def read_latency_gate() -> dict:
    """只有八场全部完成且八个主请求段均值不超过三秒才放行 C70。"""
    result = read_latency_result()
    if not result["may_proceed"]:
        raise ValueError("s6_latency_regression_threshold_not_met")
    return result["proof"]
