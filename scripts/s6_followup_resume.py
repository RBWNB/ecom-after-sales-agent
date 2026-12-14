"""只读核对 C66 封存证据，在 C67 隔离环境复制七条已结清文档向量。"""

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3

from prepare_s6_evaluation import manifest_sha256
from run_s6_smoke import mysql, snapshot_database
from s6_eval_fixtures import WORK, case_database, check_target, target
from s6_eval_parent import _COLUMNS, _tree
from s6_followup_live_cases import C66_IDS

from after_sales_agent.rag.faq.contracts import IndexConfig
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA, validate_workspace_host


C66_PARENT = WORK / "6aba0edb-af7b-4ff4-a9eb-07bac78fab67"
C66_COLLECTION = "after_sales_faq_s6_eval_" + C66_PARENT.name.replace("-", "")
_LEDGER_SHA = "2c0b8428cd7ccc0633b973251ff56884a93250444262e29da914e25bc74c20c7"
_INDEX_SHA = "bf89fc84d1de9bfe39cf7fd882db0489b1ab9075313327b10c5e698d73965429"
_ROWS_SHA = "ec3ce145e5c76651ab8c903f3a1a2cb0b3710a4e03093aac2df11f2687d1ee50"
_SEALED = {
    "execution-claim.json": "a6af8e533d20eea734b803aadff81044fca62037697479a2611b856b9455df17",
    "manifest.json": "2d95bb8f15bf6dc107f53ae5250622a9d69a1c95f5d9ec9280847db831bd7db0",
    "run-summary.json": "ce9470dca2719320f9dd1a5c58a33edd0cda43fa1893e0b693bf1d33db72795c",
    "policy.json": "f6c5f6f7ce7c650a415eb2045163c69be96c96f42c77d1d47ec9188d9bf79f68",
    "index-log-reconciliation.json": "bf29b96cf7eed98ef91bc12afc760d5462e32be6464c565e4af5a2772832e6a2",
    "cases/S10/log-reconciliation.json": "98e17e45df650bec7cb842f8c8268ca8c07c4e3f24036068f99ddb0f35fbe5fb",
    "cases/S10/browser.json": "8abb4f987c872051a09ebea31611fa8e989131c0bac2c86e292a25f2eca297a2",
    "cases/S10/structural-verdict.json": "9f97f604bfbd9e833c0df411e47a1ce7761cec38ee6be9b30dd908ede24d8d57",
}
_WRITES = ("refund_preview", "refund_application", "service_ticket", "ticket_matter", "ticket_supplement",
           "ticket_status_history", "business_operation_receipt")


def _sealed(path: Path, digest: str) -> bytes:
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("s6_c66_artifact_invalid")
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("s6_c66_artifact_digest_mismatch")
    return data


def _read(name: str) -> dict:
    return json.loads(_sealed(C66_PARENT / name, _SEALED[name]))


def _attempts(report: dict, *, digest: str, sample: str | None, counts: dict, micros: int) -> list[dict]:
    rows, attempts = report["collector"]["records"], report["http_attempts"]
    snap = report["collector"]["snapshot"]
    by_call = {row["call_id"]: row for row in rows}
    if ((report["run_id"], report["manifest_sha256"], report["sample_id"], report["origin"])
            != (C66_PARENT.name, digest, sample, "live")
            or report["status"] != "passed" or report["errors"] or report["halted"]
            or not snap["reconciled"] or any(snap[key] for key in ("dropped", "undelivered", "pending"))
            or snap["expected"] != len(attempts) or snap["delivered"] != len(attempts)
            or len(by_call) != len(rows) or len(by_call) != len(attempts)
            or by_call.keys() != {item["call_id"] for item in attempts}
            or Counter(item["kind"] for item in attempts) != counts
            or sum(item["cost_micros"] for item in attempts) != micros):
        raise ValueError("s6_c66_log_reconciliation_invalid")
    for item in attempts:
        row = by_call[item["call_id"]]
        if (not item["settled_at"] or item["attempt"] != 1 or item["segment"] != report["segment"]
                or row["status"] != "SUCCESS" or row["error_code"] is not None
                or (row["call_type"], row["turn_id"], row["node_name"], row["input_tokens"], row["output_tokens"] or 0)
                != (item["kind"], item["turn_id"], item["node"], item["input_tokens"], item["output_tokens"])):
            raise ValueError("s6_c66_log_reconciliation_invalid")
    return attempts


def _check_ledger(summary: dict, attempts: list[dict]) -> dict:
    path = C66_PARENT / "budget.sqlite"
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("s6_c66_ledger_open")
    _sealed(path, _LEDGER_SHA)
    budget = summary["budget"]
    money = budget["money"]
    if (summary["run_id"] != C66_PARENT.name or summary["offline"] is not False
            or tuple(summary["planned"]) != C66_IDS or summary["finished"] or summary["failed_sample"] != "S10"
            or summary["stop_code"] != "s6_rehearsal_structural_evidence_failed"
            or budget["run_id"] != C66_PARENT.name or budget["carry_in"] is not None
            or not budget["halted"] or budget["halt_code"] != "s6_eval_execution_stopped"
            or not all(row["sealed"] for row in budget["segments"])
            or (budget["total_http_attempts"], money["committed_upper_micros"],
                money["local_settled_micros"], money["unsettled_reserved_micros"]) != (10, 3524, 3524, 0)):
        raise ValueError("s6_c66_ledger_summary_invalid")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        stored = db.execute("""
            SELECT a.attempt_id, a.invocation_id, i.call_id, i.kind, i.segment, i.turn_id, i.node,
                   a.number, c.cost_micros, c.input_tokens, c.output_tokens, c.settled_at
            FROM live_budget_attempts a
            JOIN live_budget_invocations i ON i.invocation_id = a.invocation_id
            JOIN live_budget_attempt_costs c ON c.attempt_id = a.attempt_id
        """).fetchall()
    fields = ("attempt_id", "invocation_id", "call_id", "kind", "segment", "turn_id", "node",
              "attempt", "cost_micros", "input_tokens", "output_tokens", "settled_at")
    if sorted(stored) != sorted(tuple(item[key] for key in fields) for item in attempts):
        raise ValueError("s6_c66_ledger_reconciliation_invalid")
    return {"run_id": C66_PARENT.name, "sha256": _LEDGER_SHA, "http_attempts": budget["http_attempts"],
            "total_http_attempts": 10, "committed_upper_micros": 3524}


def _read_policy_rows(policies: list[dict], index: dict, first: dict) -> list[dict]:
    container, base, _ = check_target(C66_PARENT, allow_loopback_rebind=True)
    for database, report in ((base, index), (case_database(C66_PARENT, "S10"), first)):
        snap = snapshot_database(container, database)
        actual = snap["ai_llm_call_log"]
        expected = report["collector"]["records"]
        expected_audit = Counter((row["faq_id"], "CREATE_FAQ", "SUCCESS") for row in policies) if database == base else Counter()
        actual_audit = Counter((row["biz_id"], row["operation_type"], row["result"]) for row in snap["sys_operation_log"])
        if (any(snap[key] for key in _WRITES) or actual_audit != expected_audit
                or not actual or len(actual) != len(expected)
                or {row["call_id"]: row for row in actual}
                != {row["call_id"]: {key: row[key] for key in actual[0]} for row in expected}):
            raise ValueError("s6_c66_mysql_evidence_invalid")
    raw = mysql(container, base, f"""
START TRANSACTION READ ONLY;
SELECT JSON_ARRAY({','.join(_COLUMNS)}) FROM faq_document ORDER BY faq_id;
COMMIT;
""")
    rows = [dict(zip(_COLUMNS, json.loads(line), strict=True)) for line in raw.splitlines()]
    if (len(rows) != 7 or manifest_sha256({"rows": rows}) != _ROWS_SHA
            or {(row["faq_id"], row["content_hash"]) for row in rows}
            != {(row["faq_id"], row["content_hash"]) for row in policies}):
        raise ValueError("s6_c66_authority_rows_invalid")
    return rows


def read_c66_parent(manifest: dict, *, verify_mysql: bool = True) -> dict:
    """校验旧批两个进程段的账本、索引、业务零写入及权威来源。"""
    target(C66_PARENT)
    digest = manifest_sha256(manifest)
    claim = _read("execution-claim.json")
    if (_read("manifest.json") != manifest
            or json.loads(_sealed(WORK / "c66.claim.json", _SEALED["execution-claim.json"])) != claim
            or (claim["authorization"], claim["run_id"], claim["manifest_sha256"], claim["model"], claim["cost_policy_sha256"])
            != ("C66", C66_PARENT.name, digest, FLASH_MODEL, FLASH_POLICY_SHA)):
        raise ValueError("s6_c66_parent_claim_invalid")
    index, first = _read("index-log-reconciliation.json"), _read("cases/S10/log-reconciliation.json")
    attempts = _attempts(index, digest=digest, sample=None, counts={"INDEX_EMBEDDING": 7}, micros=489)
    attempts += _attempts(first, digest=digest, sample="S10",
                          counts={"AGENT_CHAT": 1, "QUERY_EMBEDDING": 1, "EVIDENCE_CHECK": 1}, micros=3035)
    ledger = _check_ledger(_read("run-summary.json"), attempts)
    turn, = _read("cases/S10/browser.json")["turns"]
    if (turn["request"]["terminal_status"] != "IDLE"
            or any(turn["sql"][key] for key in (*_WRITES, "sys_operation_log"))
            or _read("cases/S10/structural-verdict.json")["missing_evidence"] != ["citation_required"]):
        raise ValueError("s6_c66_parent_stop_invalid")
    policies = _read("policy.json")["sources"]
    fingerprint = IndexConfig("text-embedding-v4", 1024, C66_COLLECTION).fingerprint
    phases = index["index_phases"]
    if (len(policies) != 7 or len(phases) != 7 or {row["index_fingerprint"] for row in policies} != {fingerprint}
            or {(row["version"], row["content_hash"]) for row in policies}
            != {(row["version"], row["content_hash"]) for row in manifest["policy_sources"]}
            or {(row["faq_id"], row["content_hash"]) for row in phases}
            != {(row["faq_id"], row["content_hash"]) for row in policies}
            or manifest_sha256(_tree(C66_PARENT / "chroma")) != _INDEX_SHA):
        raise ValueError("s6_c66_parent_index_invalid")
    lineage = {"parent_run_id": C66_PARENT.name, "parent_manifest_sha256": digest,
               "parent_ledger_sha256": _LEDGER_SHA, "parent_http_attempts": 10,
               "parent_committed_upper_micros": 3524, "parent_index_sha256": _INDEX_SHA,
               "parent_policy_rows_sha256": _ROWS_SHA, "parent_failed_sample": "S10",
               "parent_halt_code": "s6_eval_execution_stopped"}
    result = {"host": validate_workspace_host(claim["workspace_host"]),
              "ledger": ledger, "policies": policies, "lineage": lineage}
    if verify_mysql:
        result["rows"] = _read_policy_rows(policies, index, first)
    return result


def inherit_c66_index(run: Path) -> str:
    """复制索引文件到新证据目录，校验两边内容摘要。"""
    target(run)
    source, destination = C66_PARENT / "chroma", run / "chroma"
    if run == C66_PARENT or os.path.lexists(destination):
        raise ValueError("s6_c67_index_destination_invalid")
    if manifest_sha256(_tree(source)) != _INDEX_SHA:
        raise ValueError("s6_c66_parent_index_invalid")
    shutil.copytree(source, destination, symlinks=True)
    if manifest_sha256(_tree(destination)) != _INDEX_SHA or manifest_sha256(_tree(source)) != _INDEX_SHA:
        raise ValueError("s6_c67_index_copy_invalid")
    return _INDEX_SHA


def install_c66_policy(run: Path, parent: dict, *, portal: bool = False) -> None:
    """仅在新隔离库的空 FAQ 表恢复已核对的七条权威快照。"""
    container, database, _ = check_target(run)
    rows = parent["rows"]
    if run == C66_PARENT or len(rows) != 7 or manifest_sha256({"rows": rows}) != _ROWS_SHA:
        raise ValueError("s6_c67_policy_destination_invalid")

    def literal(value):
        if value is None:
            return "NULL"
        if type(value) is int:
            return str(value)
        if not isinstance(value, str):
            raise ValueError("s6_c66_policy_field_invalid")
        return f"CONVERT(X'{value.encode().hex()}' USING utf8mb4)"

    tuples = ",\n".join("(" + ",".join(literal(row[key]) for key in _COLUMNS) + ")" for row in rows)
    # Single-purpose database is locked to this run. Check the baseline
    # before inserting so an unexpected prior installation is preserved.
    table = "faq_global" if portal else "faq_document"
    if mysql(container, database, f"SELECT COUNT(*) FROM {table};") != "0":
        raise ValueError("s6_c67_policy_destination_invalid")
    sql = f"START TRANSACTION; INSERT INTO {table} ({','.join(_COLUMNS)}) VALUES {tuples}; SELECT ROW_COUNT(); COMMIT;"
    if mysql(container, database, sql) != "7":
        raise ValueError("s6_c67_policy_install_failed")
