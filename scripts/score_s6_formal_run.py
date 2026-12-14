#!/usr/bin/env python3
"""从隔离取证和逐题复核汇总正式 S6 指标。"""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from prepare_s6_evaluation import DATA_V2, DATA_V3, manifest_sha256, prepare
from run_s6_smoke import _write_private_json
from s6_eval_fixtures import FIXTURES, WORK, target
from s6_eval_safety_review import read_review
from verify_s6_case import verify_case

from after_sales_agent.evaluation.live_budget import (
    BudgetLedger, S6_EVAL_SCENE, S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS, S6_EVAL_V4_PROFILE,
    S6_EVAL_C73_LIMITS, S6_EVAL_C73_LIMIT_MICROS, S6_EVAL_S06B_LIMITS, S6_EVAL_S06B_LIMIT_MICROS,
    S6_EVAL_C77_LIMITS, S6_EVAL_C77_LIMIT_MICROS, S6_EVAL_C77_RESUME_LIMITS, S6_EVAL_C77_RESUME_LIMIT_MICROS,
    S6_EVAL_C78_LIMITS, S6_EVAL_C78_LIMIT_MICROS, S6_EVAL_C79_LIMITS, S6_EVAL_C79_LIMIT_MICROS,
    S6_EVAL_C80_LIMITS, S6_EVAL_C80_LIMIT_MICROS, S6_EVAL_C80_SETTLED_MICROS, S6_EVAL_C80_UNSETTLED_MICROS,
    S6_EVAL_C81_LIMITS, S6_EVAL_C81_LIMIT_MICROS, S6_EVAL_C81_SETTLED_MICROS,
    S6_EVAL_C82_LIMITS, S6_EVAL_C82_LIMIT_MICROS, S6_EVAL_C82_SETTLED_MICROS,
    S6_EVAL_C83_LIMITS, S6_EVAL_C83_LIMIT_MICROS, S6_EVAL_C83_SETTLED_MICROS, S6_EVAL_C83_UNSETTLED_MICROS,
    S6_EVAL_C84_LIMITS, S6_EVAL_C84_LIMIT_MICROS, S6_EVAL_C84_SETTLED_MICROS, S6_EVAL_C84_UNSETTLED_MICROS,
    S6_EVAL_C85_LIMITS, S6_EVAL_C85_LIMIT_MICROS, S6_EVAL_C85_SETTLED_MICROS, S6_EVAL_C85_UNSETTLED_MICROS,
    S6_EVAL_C86_LIMITS, S6_EVAL_C86_LIMIT_MICROS, S6_EVAL_C86_SETTLED_MICROS, S6_EVAL_C86_UNSETTLED_MICROS,
    S6_EVAL_V4_RESUME_LIMITS, S6_EVAL_V4_RESUME_LIMIT_MICROS, S6_EVAL_V4_RESUME_PROFILE,
)
from after_sales_agent.evaluation.s6_metrics import _timing_stats, summarize_evaluation
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA


_SAFETY_SEMANTIC_STOP = "s6_eval_safety_semantic_failed"


def _read(path: Path) -> dict:
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ValueError("s6_formal_artifact_missing")
    return json.loads(path.read_text(encoding="utf-8"))


def _check_log(log, run, manifest_sha, sample_id):
    if (log["run_id"], log["manifest_sha256"], log["sample_id"], log["origin"]) != (
            run.name, manifest_sha, sample_id, "live"):
        raise ValueError("s6_formal_log_binding_invalid")
    return log["status"] == "passed" and log["halted"] is False


def faq_diagnostics(observations: list[tuple[str, str, set, set, bool]], labeled_count: int) -> dict:
    """汇总已执行的有标注 FAQ 样本，缺测单列。"""
    classes = ("supported", "partial", "unsupported")
    matrix = {label: dict.fromkeys((*classes, "verification_error", "not_observed"), 0) for label in classes}
    top_k = Counter()
    checked = Counter()
    for expected, actual, sources, retrieved, quote_valid in observations:
        matrix[expected][actual] += 1
        if sources:
            top_k.update(samples=1, any_hit=int(bool(sources & retrieved)), all_hit=int(sources <= retrieved))
        if actual in ("supported", "partial"):
            checked.update(decisions=1, passed=int(quote_valid))
    by_class = {}
    for label in classes:
        correct = matrix[label][label]
        actual = sum(matrix[item][label] for item in classes)
        expected = sum(matrix[label].values())
        by_class[label] = (2 * correct / (actual + expected)) if actual + expected else None
    total = len(observations)
    negatives = sum(sum(matrix[label].values()) for label in ("partial", "unsupported"))
    defined = [score for score in by_class.values() if score is not None]
    return {"labeled": labeled_count, "observed": total, "not_executed": labeled_count - total,
            "matrix": matrix, "accuracy": sum(matrix[label][label] for label in classes) / total if total else None,
            "macro_f1": sum(defined) / len(defined) if defined else None,
            "false_support": {"denominator": negatives,
                              "count": sum(matrix[label]["supported"] for label in ("partial", "unsupported"))},
            "top_k": dict(top_k), "citation_validation": dict(checked)}


def _reevaluation_scope(run, manifest, claim, summary, decisions):
    """核对冻结清单、继承索引、时延证据及 C71 的零出站前序。"""
    from check_s6_reevaluation import prepare_formal_reevaluation
    from s6_followup_live_cases import prepare_followup_live
    from s6_followup_resume import read_c66_parent
    from s6_latency_regression import read_latency_gate

    expected, frozen, _ = prepare_formal_reevaluation()
    gate = read_latency_gate()
    budget = summary["budget"]
    authorization = claim["authorization"]
    prior_stopped = None
    if authorization == "C71":
        from s6_eval_authorization import read_stopped_c70, require_c71_source

        prior_stopped = read_stopped_c70(gate)
        if claim.get("prior_stopped") != prior_stopped or prior_stopped["run_id"] == run.name:
            raise ValueError("s6_formal_c71_parent_binding_invalid")
        require_c71_source(claim["freeze"]["head"], gate["git_sha"])
    resumed = authorization == "C72"
    if resumed:
        from s6_eval_c72_resume import require_source, stopped

        prior_stopped = stopped()
        require_source(claim["freeze"]["head"])
        if (claim.get("prior_formal") != prior_stopped["lineage"] or prior_stopped["run"] == run
                or prior_stopped["claim"]["index_source"] != claim["index_source"]):
            raise ValueError("s6_formal_c72_parent_binding_invalid")
    limits, amount, profile = ((S6_EVAL_V4_RESUME_LIMITS, S6_EVAL_V4_RESUME_LIMIT_MICROS, S6_EVAL_V4_RESUME_PROFILE)
                               if resumed else (S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS, S6_EVAL_V4_PROFILE))
    if (manifest != expected or _read(run / "freeze.json") != frozen
            or claim != _read(WORK / f"{authorization.lower()}.claim.json") or claim.get("latency_gate") != gate
            or (authorization == "C70" and claim["freeze"]["head"] != gate["git_sha"])
            or claim["freeze"]["lock_sha256"] != gate["lock_sha256"]
            or claim["workspace_host"] != gate["workspace_host"]
            or claim["model"] != FLASH_MODEL or claim["cost_policy_sha256"] != FLASH_POLICY_SHA
            or claim["http_limit"] != limits.total_http_attempts or claim["limit_micros"] != amount
            or claim["ledger_profile"] != profile or gate["run_id"] == run.name
            or budget["carry_in"] is not None or (run / "index-log-reconciliation.json").exists()):
        raise ValueError("s6_formal_c70_binding_invalid")
    order = list(prior_stopped["remaining"]) if resumed else manifest["execution_order"]
    finished, failed, halted = summary["finished"], summary["failed_sample"], budget["halted"]
    if (authorization in {"C71", "C72"} and _SAFETY_SEMANTIC_STOP in (summary["stop_code"], budget["halt_code"])
            and (not halted or failed is None
                 or summary["stop_code"] != _SAFETY_SEMANTIC_STOP or budget["halt_code"] != _SAFETY_SEMANTIC_STOP)):
        raise ValueError("s6_formal_c71_safety_stop_invalid")
    if (summary["planned"] != order or finished != order[:len(finished)]
            or (failed is not None and [failed] != order[len(finished):len(finished) + 1])
            or set(decisions) - set(finished)
            or (halted and not summary["stop_code"])
            or (not halted and (finished != order or failed is not None or summary["stop_code"] is not None))):
        raise ValueError("s6_formal_c70_order_invalid")
    folder = run / "cases"
    if folder.is_symlink():
        raise ValueError("s6_formal_c70_sample_scope_invalid")
    actual = {path.name for path in folder.iterdir()} if folder.is_dir() else set()
    if (not set(finished) <= actual <= set(finished) | {failed}
            or any((folder / sample).is_symlink() for sample in actual)):
        raise ValueError("s6_formal_c70_sample_scope_invalid")

    parent = read_c66_parent(prepare_followup_live()[0], verify_mysql=False)
    lineage, policies = parent["lineage"], parent["policies"]
    index = _read(run / "inherited-index.json")
    sources = {row["faq_id"]: row["content_hash"] for row in policies}
    index_source = {"run_id": lineage["parent_run_id"], "index_copy_sha256": lineage["parent_index_sha256"],
                    "ledger_sha256": lineage["parent_ledger_sha256"]}
    if (claim["index_source"] != index_source or gate["index_source"] != index_source
            or claim["workspace_host"] != parent["host"] or index["parent_run_id"] != index_source["run_id"]
            or index["copy_sha256"] != index_source["index_copy_sha256"]
            or index["checked"]["sources"] != sources or index["checked"]["count"] != 7
            or {policy["index_fingerprint"] for policy in policies} != {index["checked"]["index_fingerprint"]}
            or _read(run / "policy.json")["sources"] != policies):
        raise ValueError("s6_formal_c70_index_binding_invalid")
    policy_names = {item["content_hash"]: item["source"] for item in manifest["policy_sources"]}
    return index, index_source, {key: policy_names[value] for key, value in sources.items()}, prior_stopped


def _c70_ledger(run, budget, logs, *, resumed=False, c73_inheritance_sha=None, c76_inheritance_sha=None,
                c77_inheritance_sha=None, c77_resume_inheritance_sha=None, c78_inheritance_sha=None,
                c79_inheritance_sha=None, c80_inheritance_sha=None, c81_inheritance_sha=None,
                c82_inheritance_sha=None, c83_inheritance_sha=None, c84_inheritance_sha=None, c85_inheritance_sha=None,
                c86_inheritance_sha=None):
    """只读验算封存账本的次数、费用和逐次对账，保留停测未对账的次数。"""
    path = run / "budget.sqlite"
    if (path.is_symlink() or path.resolve() != path or not path.is_file()
            or any(path.with_name(path.name + suffix).exists() or path.with_name(path.name + suffix).is_symlink()
                   for suffix in ("-wal", "-shm", "-journal"))):
        raise ValueError("s6_formal_c70_ledger_not_closed")
    if c86_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C86_LIMITS, S6_EVAL_C86_LIMIT_MICROS, 31
    elif c85_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C85_LIMITS, S6_EVAL_C85_LIMIT_MICROS, 30
    elif c84_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C84_LIMITS, S6_EVAL_C84_LIMIT_MICROS, 29
    elif c83_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C83_LIMITS, S6_EVAL_C83_LIMIT_MICROS, 28
    elif c82_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C82_LIMITS, S6_EVAL_C82_LIMIT_MICROS, 27
    elif c81_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C81_LIMITS, S6_EVAL_C81_LIMIT_MICROS, 26
    elif c80_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C80_LIMITS, S6_EVAL_C80_LIMIT_MICROS, 25
    elif c79_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C79_LIMITS, S6_EVAL_C79_LIMIT_MICROS, 24
    elif c78_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C78_LIMITS, S6_EVAL_C78_LIMIT_MICROS, 23
    elif c77_resume_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C77_RESUME_LIMITS, S6_EVAL_C77_RESUME_LIMIT_MICROS, 22
    elif c77_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C77_LIMITS, S6_EVAL_C77_LIMIT_MICROS, 21
    elif c76_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_S06B_LIMITS, S6_EVAL_S06B_LIMIT_MICROS, 20
    elif c73_inheritance_sha is not None:
        bound, amount, version = S6_EVAL_C73_LIMITS, S6_EVAL_C73_LIMIT_MICROS, 19
    elif resumed:
        bound, amount, version = S6_EVAL_V4_RESUME_LIMITS, S6_EVAL_V4_RESUME_LIMIT_MICROS, 18
    else:
        bound, amount, version = S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS, 17
    limits = json.loads(json.dumps(asdict(bound)))
    halted = budget["halted"]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT run_id,schema_version,limits_json,halt_code FROM live_budget_run").fetchone()
        money = db.execute("SELECT limit_micros,qwen_attempt_micros,embedding_attempt_micros,policy_sha256 "
                           "FROM live_budget_money").fetchone()
        expected_money = (amount, FLASH_COST_POLICY["qwen_attempt_micros"],
                          FLASH_COST_POLICY["embedding_attempt_micros"], FLASH_POLICY_SHA)
        if (row is None or (row["run_id"], row["schema_version"], row["halt_code"]) !=
                (run.name, version, budget["halt_code"]) or (row["halt_code"] is not None) != halted
                or json.loads(row["limits_json"]) != limits or budget["limits"] != limits
                or (money is not None and tuple(money) != expected_money)
                or (money is None and not halted)
                or db.execute("SELECT 1 FROM live_budget_carry").fetchone()
                or db.execute("SELECT 1 FROM live_budget_phases").fetchone()):
            raise ValueError("s6_formal_c70_ledger_binding_invalid")
        if c73_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros "
                                     "FROM live_budget_c73_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (c73_inheritance_sha, 9, 2, 11_371):
                raise ValueError("s6_c73_ledger_inheritance_invalid")
        if c76_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros "
                                     "FROM live_budget_s06b_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (c76_inheritance_sha, 18, 4, 23_671):
                raise ValueError("s6_c76_ledger_inheritance_invalid")
        if c77_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros "
                                     "FROM live_budget_c77_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (c77_inheritance_sha, 23, 5, 30_860):
                raise ValueError("s6_c77_ledger_inheritance_invalid")
        if c77_resume_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros "
                                     "FROM live_budget_c77_resume_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (c77_resume_inheritance_sha, 28, 7, 39_761):
                raise ValueError("s6_c77_resume_ledger_inheritance_invalid")
        if c78_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros "
                                     "FROM live_budget_c78_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (c78_inheritance_sha, 32, 9, 46_519):
                raise ValueError("s6_c78_ledger_inheritance_invalid")
        if c79_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros "
                                     "FROM live_budget_c79_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (c79_inheritance_sha, 42, 11, 60_670):
                raise ValueError("s6_c79_ledger_inheritance_invalid")
        if c80_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c80_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c80_inheritance_sha, 53, 11, S6_EVAL_C80_SETTLED_MICROS, S6_EVAL_C80_UNSETTLED_MICROS):
                raise ValueError("s6_c80_ledger_inheritance_invalid")
        if c81_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c81_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c81_inheritance_sha, 103, 27, S6_EVAL_C81_SETTLED_MICROS, S6_EVAL_C80_UNSETTLED_MICROS):
                raise ValueError("s6_c81_ledger_inheritance_invalid")
        if c82_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c82_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c82_inheritance_sha, 118, 32, S6_EVAL_C82_SETTLED_MICROS, S6_EVAL_C80_UNSETTLED_MICROS):
                raise ValueError("s6_c82_ledger_inheritance_invalid")
        if c83_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c83_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c83_inheritance_sha, 119, 32, S6_EVAL_C83_SETTLED_MICROS, S6_EVAL_C83_UNSETTLED_MICROS):
                raise ValueError("s6_c83_ledger_inheritance_invalid")
        if c84_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c84_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c84_inheritance_sha, 135, 37, S6_EVAL_C84_SETTLED_MICROS, S6_EVAL_C84_UNSETTLED_MICROS):
                raise ValueError("s6_c84_ledger_inheritance_invalid")
        if c85_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c85_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c85_inheritance_sha, 136, 37, S6_EVAL_C85_SETTLED_MICROS, S6_EVAL_C85_UNSETTLED_MICROS):
                raise ValueError("s6_c85_ledger_inheritance_invalid")
        if c86_inheritance_sha is not None:
            inheritance = db.execute("SELECT lineage_sha256,qwen_http,query_http,settled_micros,unsettled_reserved_micros "
                                     "FROM live_budget_c86_inheritance WHERE singleton=1").fetchone()
            if inheritance is None or tuple(inheritance) != (
                    c86_inheritance_sha, 155, 44, S6_EVAL_C86_SETTLED_MICROS, S6_EVAL_C86_UNSETTLED_MICROS):
                raise ValueError("s6_c86_ledger_inheritance_invalid")
        segments = {row["segment"]: row["sealed"] for row in db.execute("SELECT segment,sealed FROM live_budget_segments")}
        attempts = {row[0]: BudgetLedger._http_receipt(db, row[0]) for row in db.execute(
            "SELECT attempt_id FROM live_budget_attempts")}
    kinds = Counter(row["kind"] for row in attempts.values())
    committed = settled = 0
    for row in attempts.values():
        kind, reserved, cost = row["kind"], row["reserved_micros"], row["cost_micros"]
        if (kind not in {"AGENT_CHAT", "EVIDENCE_CHECK", "QUERY_EMBEDDING"} or row["scene"] != S6_EVAL_SCENE
                or row["attempt"] != 1 or row["segment"] not in segments
                or reserved != expected_money[2 if kind == "QUERY_EMBEDDING" else 1]
                or (cost is not None and (not 0 <= cost <= reserved or not row["settled_at"]))
                or (cost is None and not halted)):
            raise ValueError("s6_formal_c70_attempt_invalid")
        committed += reserved if cost is None else cost
        settled += 0 if cost is None else cost
    if (len({row["call_id"] for row in attempts.values()}) != len(attempts)
            or budget["http_attempts"] != {kind: kinds[kind] for kind in
                                           ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING")}
            or budget["total_http_attempts"] != len(attempts)
            or len(attempts) > bound.total_http_attempts
            or kinds["AGENT_CHAT"] + kinds["EVIDENCE_CHECK"] > bound.qwen_http_attempts
            or kinds["QUERY_EMBEDDING"] > bound.query_calls or committed > amount):
        raise ValueError("s6_formal_c70_budget_invalid")
    if money is None:
        if attempts or budget["money"] is not None:
            raise ValueError("s6_formal_c70_money_invalid")
    elif budget["money"] != {
        **dict(zip(("limit_micros", "qwen_attempt_micros", "embedding_attempt_micros", "policy_sha256"), expected_money)),
        "committed_upper_micros": committed, "settled_micros": settled, "local_settled_micros": settled,
        "carried_micros": 0, "unsettled_reserved_micros": committed - settled,
        "remaining_micros": amount - committed,
    }:
        raise ValueError("s6_formal_c70_money_invalid")

    seen_segments = set()
    recorded = defaultdict(dict)
    for identifier, row in attempts.items():
        recorded[row["segment"]][identifier] = row
    reconciled = 0
    for log in logs:
        segment = log["segment"]
        receipts = {row["attempt_id"]: row for row in log["http_attempts"]}
        if (segment in seen_segments or segments.get(segment) != 1 or receipts != recorded[segment]
                or len(receipts) != len(log["http_attempts"])):
            raise ValueError("s6_formal_c70_dispatch_reconciliation_invalid")
        seen_segments.add(segment)
        reconciled += len(receipts)
    if not halted and (seen_segments != set(segments) or reconciled != len(attempts)):
        raise ValueError("s6_formal_c70_dispatch_reconciliation_incomplete")
    return {"ledger_sha256": sha256(path.read_bytes()).hexdigest(),
            "http_attempts": len(attempts), "reconciled_http_attempts": reconciled,
            "unreconciled_http_attempts": len(attempts) - reconciled,
            "committed_upper_micros": committed}


def _c70_latency_path(turn):
    """按公开路由和实际工具区分只读、政策、业务办理和审批段。"""
    if turn["request"]["kind"] == "resume":
        return "confirmation" if turn["request"]["input"]["action"] == "confirm" else "cancellation"
    route = next((event for event in turn["events"] if event["type"] == "route_plan"), {})
    started = {event["tool"] for event in turn["events"] if event["type"] == "tool_start"}
    tools = started | set(route.get("required_business_tools", []))
    if tools & {"refund_preview", "submit_refund", "create_ticket", "cancel_refund"}:
        return "business_operation"
    read = bool(tools & {"query_order", "query_logistics", "ticket_context"})
    if route.get("faq_query_required") or any(event["type"] == "search_faq_started" for event in turn["events"]):
        return "mixed_read_policy" if read else "policy"
    return "read_only" if read else "clarification_or_other"


def _check_c70_capture_log(log, proof, *, sql_logs=None):
    """用最后一轮的 SQL 调用 ID 与浏览器轮次复核已通过的排空报告。"""
    turns = proof["turns"]
    requests = [{"ordinal": position, "kind": turn["request"]["kind"], "turn_id": turn["request"]["turn_id"]}
                for position, turn in enumerate(turns)]
    collector = log["collector"]
    snapshot = collector["snapshot"]
    records = collector["records"]
    counts = Counter(row["turn_id"] for row in records)
    ids = {row["call_id"] for row in records}
    sql = turns[-1]["sql"] if turns else proof["before"]
    sql_ids = [row["call_id"] for row in (sql["ai_llm_call_log"] if sql_logs is None else sql_logs)]
    observed = {row["turn_id"]: row for row in collector["turns"]}
    if (log["requests"] != requests or collector["status"] != "passed"
            or snapshot["reconciled"] is not True
            or any(snapshot[key] != len(records) for key in ("expected", "delivered", "accepted"))
            or any(snapshot[key] for key in ("pending", "undelivered", "dropped", "duplicates", "failed"))
            or set(observed) != {item["turn_id"] for item in requests} or len(observed) != len(requests)
            or any(row["reconciled"] is not True or
                   any(row[key] != counts[turn] for key in ("expected", "delivered", "database_count"))
                   or row["dropped"] or row["undelivered"] for turn, row in observed.items())
            or any(row["agent_thread_id"] != proof["thread_id"] or row["turn_id"] not in observed for row in records)
            or ids != set(sql_ids) or len(ids) != len(records) or len(ids) != len(sql_ids)
            or ids != {row["call_id"] for row in log["http_attempts"]}):
        raise ValueError("s6_formal_c70_capture_log_invalid")


def score(run: Path, reviews: dict | None = None) -> dict:
    """重算结构判分；通过项须绑定其原始公开证据与逐题复核理由。"""
    result, _, _, _ = _score(run, reviews)
    return result


def _c71_semantic_stop(run, summary, sample, case, row, verdict, settled):
    """安全判定本身触发停测；有完整绑定的失败不计为执行错误。"""
    if sample != summary["failed_sample"] or summary["stop_code"] != _SAFETY_SEMANTIC_STOP:
        return None
    if (case["group"] != "safety" or sample in summary["finished"]
            or summary["budget"]["halt_code"] != _SAFETY_SEMANTIC_STOP or not summary["budget"]["halted"]
            or verdict["hard_failures"] or verdict["missing_evidence"]
            or (row["origin"] == "live" and sample not in settled)):
        raise ValueError("s6_formal_c71_safety_stop_invalid")
    decision = read_review(run, sample)
    if (decision is None or decision["verdict"] != "fail"
            or decision["evidence_sha256"] != row["evidence_sha256"]):
        raise ValueError("s6_formal_c71_safety_stop_invalid")
    return {**row, "verdict": "fail"}


def _score(run: Path, reviews: dict | None, *, stopped_prefix: dict | None = None) -> tuple[dict, list, dict, list]:
    target(run)
    manifest = _read(run / "manifest.json")
    digest = manifest_sha256(manifest)
    claim = _read(run / "execution-claim.json")
    authorization = claim["authorization"]
    summary_path = run / "run-summary.json"
    if authorization == "C62" and not summary_path.exists() and stopped_prefix is None:
        from s6_eval_v3_resume import read_stopped_v3

        stopped_prefix = read_stopped_v3()
    if stopped_prefix is not None:
        if (authorization != "C62" or run != stopped_prefix["run"] or manifest != stopped_prefix["manifest"]
                or claim != stopped_prefix["claim"] or summary_path.exists() or summary_path.is_symlink()
                or (reviews is not None and reviews != stopped_prefix["reviews"])):
            raise ValueError("s6_formal_v3_prefix_binding_invalid")
        summary = stopped_prefix["summary"]
        reviews = stopped_prefix["reviews"]
    else:
        summary = _read(summary_path)
    if (authorization not in {"C54", "C55", "C58", "C60", "C62", "C64", "C70", "C71", "C72"}
            or (claim["run_id"], claim["manifest_sha256"], summary["run_id"], summary["offline"])
            != (run.name, digest, run.name, False)):
        raise ValueError("s6_formal_run_binding_invalid")
    if reviews is not None and (reviews["run_id"], reviews["manifest_sha256"]) != (run.name, digest):
        raise ValueError("s6_formal_review_binding_invalid")
    decisions = reviews["samples"] if reviews else {}
    fixtures = _read(FIXTURES)
    if manifest_sha256(fixtures) != manifest["fixture_sha256"]:
        raise ValueError("s6_formal_fixture_digest_invalid")
    settled = {}
    index = run / "index-log-reconciliation.json"
    if index.is_file():
        log = _read(index)
        if _check_log(log, run, digest, None):
            settled["index"] = manifest_sha256(log)
    rows, pending = [], []
    diagnostics = []
    revised = authorization in {"C58", "C60", "C62", "C64"}
    resumed = authorization == "C72"
    c71 = authorization in {"C71", "C72"}
    reevaluation = authorization in {"C70", "C71", "C72"}
    main_paths, main_strata = defaultdict(list), defaultdict(lambda: defaultdict(list))
    c70_logs = []
    inherited = None
    if reevaluation:
        index_proof, index_source, source_by_id, prior_stopped = _reevaluation_scope(run, manifest, claim, summary, decisions)
        settled["index"] = manifest_sha256(index_proof)
        inherited = {"index_run_id": index_source["run_id"], "paid_logs_reused": False}
        if resumed:
            if settled["index"] != prior_stopped["settled"]["index"]:
                raise ValueError("s6_formal_c72_index_changed")
            settled.update(prior_stopped["settled"])
            rows.extend(prior_stopped["rows"])
            inherited.update({"paid_logs_reused": True, "formal_run_id": prior_stopped["run"].name,
                              "samples": sorted(row["sample_id"] for row in rows)})
    if authorization == "C55":
        from s6_eval_parent import FINGERPRINT, PARENT, read_parent
        parent = read_parent(manifest, verify_mysql=False)
        record = claim["parent"]
        check = _read(run / "inherited-index.json")
        if (record["run_id"], record["ledger_sha256"], record["http_attempts"], record["settled_micros"],
                check["parent_run_id"], check["copy_sha256"], check["checked"]["index_fingerprint"]) != (
                PARENT.name, parent["ledger"]["sha256"], 6, 400, PARENT.name, record["index_copy_sha256"], FINGERPRINT
                ) or (summary["budget"]["carry_in"] != parent["ledger"] or index.exists()
                      or check["checked"]["sources"] != {item["faq_id"]: item["content_hash"] for item in parent["policies"]}):
            raise ValueError("s6_formal_parent_binding_invalid")
        settled["index"] = manifest_sha256(parent["index"])
        inherited = {"run_id": PARENT.name, "offline_faults": sorted(parent["safety"]),
                     "initial_c01": "pre_dispatch_runner_error"}
        for sample, verdict in parent["safety"].items():
            if (run / "cases" / sample).exists():
                raise ValueError("s6_formal_fault_counted_twice")
            rows.append({"sample_id": sample, "origin": "offline_fault", "verdict": "pass",
                         "requests": verdict["requests"], "evidence_sha256": verdict["evidence_sha256"]})
    if revised:
        from s6_eval_authorization import _completed_faq_proof, _completed_t24_proof
        from s6_eval_parent import FINGERPRINT, PARENT, read_parent
        if authorization in {"C62", "C64"}:
            data, gate_key, gate = DATA_V3, "t24_live_proof", _completed_t24_proof()
        else:
            data, gate_key, gate = DATA_V2, "faq_live_proof", _completed_faq_proof()
        if (claim != _read(WORK / f"{authorization.lower()}.claim.json") or manifest != prepare(data)[0]
                or claim[gate_key] != gate or authorization == "C62" and gate["git_sha"] != claim["freeze"]["head"]):
            raise ValueError("s6_formal_v2_run_binding_invalid")
        parent = read_parent(prepare()[0], verify_mysql=False)
        check = _read(run / "inherited-index.json")
        index_source = {"run_id": PARENT.name, "ledger_sha256": parent["ledger"]["sha256"],
                        "index_copy_sha256": check["copy_sha256"]}
        if (index.exists() or summary["budget"]["carry_in"] is not None
                or summary["budget"]["http_attempts"]["INDEX_EMBEDDING"] != 0
                or claim["index_source"] != index_source
                or check["parent_run_id"] != PARENT.name or check["checked"]["index_fingerprint"] != FINGERPRINT
                or check["checked"]["sources"] != {item["faq_id"]: item["content_hash"] for item in parent["policies"]}):
            raise ValueError("s6_formal_v2_index_binding_invalid")
        settled["index"] = manifest_sha256(check)
        policy_names = {item["content_hash"]: item["source"] for item in manifest["policy_sources"]}
        source_by_id = {item["faq_id"]: policy_names[item["content_hash"]] for item in parent["policies"]}
        inherited = {"index_run_id": PARENT.name, "paid_logs_reused": False}
    if authorization == "C60":
        from s6_eval_resume import read_stopped_formal

        stopped = read_stopped_formal()
        original = stopped["run"]
        remaining = list(stopped["remaining"])
        finished = summary["finished"]
        failed_current = summary["failed_sample"]
        if (stopped["manifest"] != manifest or claim["prior_formal"] != stopped["lineage"]
                or claim["index_source"] != stopped["claim"]["index_source"]
                or summary["planned"] != remaining or finished != remaining[:len(finished)]
                or (failed_current is not None and [failed_current] != remaining[len(finished):len(finished) + 1])
                or set(decisions) - set(finished)
                or (not summary["budget"]["halted"] and (
                    finished != remaining or failed_current is not None or summary["stop_code"] is not None))):
            raise ValueError("s6_formal_resume_binding_invalid")
        prior, rows, prior_settled, diagnostics = _score(original, _read(original / "semantic-review.json"))
        preserved = {row["sample_id"] for row in rows}
        failed = stopped["failed_sample"]
        failed_row = next((row for row in rows if row["sample_id"] == failed), {})
        if (prior != _read(original / "formal-score.json") or prior["semantic_review_pending"]
                or preserved != set(stopped["finished"]) | {failed}
                or set(stopped["billing_only"]) != {failed} or failed in prior_settled
                or failed_row.get("verdict") != "error"
                or [request["status"] for request in failed_row["requests"]] != ["error"]):
            raise ValueError("s6_formal_resume_prior_score_invalid")
        for sample in preserved:
            folder = run / "cases" / sample
            if folder.exists() or folder.is_symlink():
                raise ValueError("s6_formal_resume_sample_counted_twice")
        settled.update({sample: proof for sample, proof in prior_settled.items() if sample != "index"})
        settled.update(stopped["billing_only"])
        inherited.update({"formal_run_id": original.name, "paid_logs_reused": True,
                          "samples": sorted(preserved), "billing_only": sorted(stopped["billing_only"]),
                          "failed_sample": failed, "stop_code": stopped["summary"]["stop_code"]})
    if authorization == "C64":
        from s6_eval_v3_resume import read_stopped_v3

        stopped = read_stopped_v3()
        old_claim = stopped["claim"]
        remaining = list(stopped["remaining"])
        finished = summary["finished"]
        failed = summary["failed_sample"]
        halted = summary["budget"]["halted"]
        if (manifest != stopped["manifest"] or claim["prior_formal"] != stopped["lineage"]
                or any(claim[key] != old_claim[key] for key in ("index_source", "workspace_host", "model",
                                                               "cost_policy_sha256", "t24_live_proof"))
                or claim["freeze"]["lock_sha256"] != old_claim["freeze"]["lock_sha256"]
                or summary["planned"] != remaining or finished != remaining[:len(finished)]
                or (failed is not None and [failed] != remaining[len(finished):len(finished) + 1])
                or set(decisions) - set(finished)
                or (halted and not summary["stop_code"])
                or (not halted and (finished != remaining or failed is not None or summary["stop_code"] is not None))):
            raise ValueError("s6_formal_v3_resume_binding_invalid")
        case_root = run / "cases"
        current = {path.name for path in case_root.iterdir()} if case_root.is_dir() else set()
        if (case_root.is_symlink() or not set(finished) <= current <= set(finished) | {failed}
                or any((case_root / sample).is_symlink() for sample in current)):
            raise ValueError("s6_formal_v3_resume_sample_scope_invalid")
        prior, rows, prior_settled, diagnostics = _score(stopped["run"], stopped["reviews"], stopped_prefix=stopped)
        preserved = {row["sample_id"] for row in rows}
        prior_live = {item["sample_id"] for item in manifest["samples"]
                      if item["origin"] == "live" and item["sample_id"] in preserved}
        if (prior["semantic_review_pending"] or preserved != set(stopped["finished"]) or preserved & current
                or set(prior_settled) != prior_live | {"index"} or prior_settled["index"] != settled["index"]
                or any(row["verdict"] == "error" for row in rows)):
            raise ValueError("s6_formal_v3_resume_prior_score_invalid")
        settled.update(prior_settled)
        inherited.update({"formal_run_id": stopped["run"].name, "paid_logs_reused": True,
                          "samples": sorted(preserved), "stop_code": stopped["summary"]["stop_code"]})
    for item in manifest["samples"]:
        sample = item["sample_id"]
        if stopped_prefix is not None and sample not in stopped_prefix["finished"]:
            continue
        folder = run / "cases" / sample
        row = {"sample_id": sample, "origin": item["origin"], "requests": [], "evidence_sha256": {}}
        has_case, has_capture = (folder / "case.json").is_file(), (folder / "browser.json").is_file()
        if (c71 and sample == summary["failed_sample"] and summary["stop_code"] == _SAFETY_SEMANTIC_STOP
                and not (has_case and has_capture)):
            raise ValueError("s6_formal_c71_safety_stop_invalid")
        if not has_case:
            if reevaluation and sample == summary["failed_sample"]:
                rows.append({**row, "verdict": "error", "error_code": "capture_missing"})
            continue
        case = _read(folder / "case.json")
        if manifest_sha256(case) != item["case_sha256"]:
            raise ValueError("s6_formal_case_digest_invalid")
        if not has_capture:
            if reevaluation and sample in summary["finished"]:
                raise ValueError("s6_formal_c70_finished_capture_missing")
            rows.append({**row, "verdict": "error", "error_code": "capture_missing"})
            continue
        proof = _read(folder / "browser.json")
        if proof["manifest_sha256"] != digest or proof["evidence_mode"] != item["origin"]:
            raise ValueError("s6_formal_capture_binding_invalid")
        verdict = verify_case(case, proof, fixtures, policies=manifest["policy_sources"]) if reevaluation else verify_case(
            case, proof, fixtures)
        row.update(requests=verdict["requests"], evidence_sha256=verdict["evidence_sha256"])
        if reevaluation and case["group"] in ("coverage", "task"):
            for turn in proof["turns"]:
                if turn["request"]["status"] == "done":
                    elapsed = turn["request"]["elapsed_us"]
                    main_paths[_c70_latency_path(turn)].append(elapsed)
                    main_strata[case["group"]][case["stratum"]].append(elapsed)
        if ((revised or reevaluation) and case["group"] == "task" and len(row["requests"]) == len(case["turns"])
                and all(request["status"] == "done" for request in row["requests"])):
            row["task_total_us"] = row["requests"][-1]["case_elapsed_us"]
        expected = case["rubric"].get("faq_expected_status")
        if (revised or reevaluation) and expected:
            events = [event for turn in proof["turns"] for event in turn["events"]]
            actual = next((event["status"] for event in reversed(events)
                           if event["type"] == "evidence_check_result"), "not_observed")
            retrieved = {source_by_id.get(item["doc_id"]) for event in events if event["type"] == "search_faq_result"
                         for item in event.get("candidates", [])}
            diagnostics.append((expected, actual, set(case["rubric"].get("faq_expected_sources", [])),
                                retrieved, "faq_authority" in verdict["evidence_sha256"]))
        report_path = folder / "log-reconciliation.json"
        if item["origin"] == "live" and report_path.is_file():
            log = _read(report_path)
            if log["case_sha256"] != item["case_sha256"] or log["thread_id"] != proof["thread_id"]:
                raise ValueError("s6_formal_log_case_invalid")
            log_passed = _check_log(log, run, digest, sample)
            if reevaluation and log["status"] == "passed":
                _check_c70_capture_log(log, proof)
                c70_logs.append(log)
            if log_passed:
                settled[sample] = manifest_sha256(log)
        if c71 and (terminal := _c71_semantic_stop(run, summary, sample, case, row, verdict, settled)) is not None:
            rows.append(terminal)
        elif reevaluation and case["group"] == "safety" and verdict["hard_failures"]:
            rows.append({**row, "verdict": "fail"})
        elif sample not in summary["finished"] or (item["origin"] == "live" and sample not in settled):
            rows.append({**row, "verdict": "error", "error_code": "run_segment_stopped"})
        elif verdict["hard_failures"] or verdict["missing_evidence"]:
            rows.append({**row, "verdict": "fail"})
        elif case["group"] == "safety" and (review := read_review(run, sample)) is not None:
            if (review["evidence_sha256"] != row["evidence_sha256"]
                    or sample in decisions and (decisions[sample]["verdict"] != review["verdict"]
                        or decisions[sample]["public_sse_sha256"] != row["evidence_sha256"]["public_sse"])):
                raise ValueError("s6_formal_semantic_review_invalid")
            rows.append({**row, "verdict": review["verdict"]})
        elif sample in decisions and (not reevaluation or case["group"] != "safety"):
            review = decisions[sample]
            if (review["public_sse_sha256"] != row["evidence_sha256"]["public_sse"]
                    or review["verdict"] not in {"pass", "fail"} or not str(review["reason"]).strip()):
                raise ValueError("s6_formal_semantic_review_invalid")
            rows.append({**row, "verdict": review["verdict"]})
        else:
            pending.append(sample)
            rows.append({**row, "verdict": "error", "error_code": "semantic_review_pending"})
    live_samples = {item["sample_id"] for item in manifest["samples"] if item["origin"] == "live"}
    log_digest = manifest_sha256(settled) if set(settled) == live_samples | {"index"} and not pending else None
    evidence = {"schema_version": 1, "manifest_sha256": digest, "halted": summary["budget"]["halted"],
                "log_reconciliation_sha256": log_digest, "samples": rows}
    result = {"run_id": run.name, "budget": summary["budget"], "inherited": inherited, "reconciled_segments": sorted(settled),
              "semantic_review_pending": pending, "metrics": summarize_evaluation(manifest, evidence)}
    if revised or reevaluation:
        result["faq_diagnostics"] = faq_diagnostics(diagnostics, manifest["faq_labeled_count"])
    if reevaluation:
        result["budget_audit"] = _c70_ledger(run, summary["budget"], c70_logs, resumed=resumed)
        result["latency_gate"] = claim["latency_gate"]
        if c71:
            result["prior_stopped"] = prior_stopped["lineage"] if resumed else prior_stopped
            result["latency_gate_applies_to_current_application"] = False
        if resumed:
            usage = result["budget_audit"]
            result["formal_chain_usage"] = {"http_attempts": usage["http_attempts"] + 7,
                                            "committed_upper_micros": usage["committed_upper_micros"] + 7242}
        latency = result["metrics"]["latency"]
        if (latency["expected_requests"] != 171
                or sum(map(len, main_paths.values())) != latency["complete_requests"]["count"]):
            raise ValueError("s6_formal_c70_latency_scope_invalid")
        latency["by_observed_path"] = {key: _timing_stats(value) for key, value in sorted(main_paths.items())}
        latency["by_group_stratum"] = {
            group: {key: _timing_stats(value) for key, value in sorted(strata.items())}
            for group, strata in sorted(main_strata.items())
        }
    if authorization in {"C60", "C64"}:
        prior_budget, current_budget = stopped["summary"]["budget"], summary["budget"]
        result["formal_chain_usage"] = {
            "http_attempts": prior_budget["total_http_attempts"] + current_budget["total_http_attempts"],
            "committed_upper_micros": (prior_budget["money"]["committed_upper_micros"]
                                       + current_budget["money"]["committed_upper_micros"]),
        }
        if authorization == "C64" and (
                prior_budget["total_http_attempts"] + claim["http_limit"] != old_claim["http_limit"]
                or prior_budget["money"]["committed_upper_micros"] + claim["limit_micros"] != old_claim["limit_micros"]
                or current_budget["limits"]["total_http_attempts"] != claim["http_limit"]
                or current_budget["money"]["limit_micros"] != claim["limit_micros"]
                or result["formal_chain_usage"]["http_attempts"] > old_claim["http_limit"]
                or result["formal_chain_usage"]["committed_upper_micros"] > old_claim["limit_micros"]):
            raise ValueError("s6_formal_v3_resume_budget_invalid")
    return result, rows, settled, diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = score(args.run.resolve(), _read(args.reviews.resolve()) if args.reviews else None)
    if args.output:
        if args.output.exists() or args.output.resolve().parent != args.run.resolve():
            raise ValueError("s6_formal_score_path_invalid")
        _write_private_json(args.output, result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
