"""只读校验 C54 的封存证据，并复制获准的六条政策与索引。"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

from prepare_s6_evaluation import manifest_sha256
from run_s6_smoke import mysql, snapshot_database
from s6_eval_fixtures import FIXTURES, WORK, case_database, check_target, target
from verify_s6_case import verify_case

from after_sales_agent.rag.faq.contracts import IndexConfig, content_hash
from after_sales_agent.evaluation.live_budget import S6_EVAL_PARENT_ID, S6_EVAL_PARENT_SHA, read_s6_eval_parent
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA, validate_workspace_host


PARENT = WORK / S6_EVAL_PARENT_ID
COLLECTION = "after_sales_faq_s6_eval_" + S6_EVAL_PARENT_ID.replace("-", "")
FINGERPRINT = IndexConfig("text-embedding-v4", 1024, COLLECTION).fingerprint
FAULTS = ("S17", "S18", "S19", "S20")
_SEALED = {
    "run-summary.json": "271449a0f46a28716172e57850596dc9bf16a23efab54249e27970cc37551e76",
    "index-log-reconciliation.json": "e8d4fa17d8a58ba4c583c051d65b5c70fb947fa08f4d686e86958bf79ac5fbbd",
    "policy.json": "ade80efa1cfff071cb7ad28ebb427b45cf4759124c0694b0285c4b70380f8e0a",
    "semantic-review.json": "04c57c4917d4e94879c49ce740f1c22e4212c35eb7c8de9c298c8020629b9a9f",
}
_COLUMNS = ("faq_id", "maintainer_id", "create_request_id", "request_hash", "title", "category", "questions",
            "answer", "tags", "source_name", "source_location", "source_version", "content_version",
            "content_hash", "synthetic", "confirmed", "desired_revision", "synced_revision", "index_fingerprint",
            "sync_state", "attempts", "safe_error_code", "next_retry_at", "lease_token", "lease_until",
            "deleted_at", "deleted_by", "created_at", "updated_at")


def _read(path: Path) -> dict:
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("s6_parent_artifact_invalid")
    data = path.read_bytes()
    if path.parent == PARENT and path.name in _SEALED and sha256(data).hexdigest() != _SEALED[path.name]:
        raise ValueError("s6_parent_sealed_digest_invalid")
    return json.loads(data)


def read_parent(manifest: dict, *, verify_mysql: bool = True) -> dict:
    """核对原账本、模型日志和四例故障原始证据。MySQL 仅执行读取。"""
    target(PARENT)
    ledger = read_s6_eval_parent(PARENT / "budget.sqlite", S6_EVAL_PARENT_SHA)
    if _read(PARENT / "manifest.json") != manifest:
        raise ValueError("s6_parent_manifest_mismatch")
    digest = manifest_sha256(manifest)
    claim = _read(PARENT / "execution-claim.json")
    if (claim["authorization"], claim["run_id"], claim["manifest_sha256"], claim["model"],
            claim["cost_policy_sha256"]) != ("C54", PARENT.name, digest, FLASH_MODEL, FLASH_POLICY_SHA):
        raise ValueError("s6_parent_claim_mismatch")
    host = validate_workspace_host(claim["workspace_host"])
    summary = _read(PARENT / "run-summary.json")
    if (summary["finished"] != list(FAULTS) or summary["failed_sample"] != "C01"
            or summary["stop_code"] != "KeyError" or not summary["budget"]["halted"]
            or {p.name for p in (PARENT / "cases").iterdir()} != {"index", "C01", *FAULTS}
            or {p.name for p in (PARENT / "cases/C01").iterdir()} != {"case.json"}):
        raise ValueError("s6_parent_dispatch_scope_invalid")
    index = _read(PARENT / "index-log-reconciliation.json")
    records = index["collector"]["records"]
    attempts = index["http_attempts"]
    if (index["run_id"] != PARENT.name or index["manifest_sha256"] != digest or index["origin"] != "live"
            or index["status"] != "passed" or index["halted"] or len(records) != 6 or len(attempts) != 6
            or {row["call_id"] for row in records} != {row["call_id"] for row in attempts}
            or sum(row["cost_micros"] for row in attempts) != ledger["committed_upper_micros"]):
        raise ValueError("s6_parent_index_reconciliation_invalid")
    policies = _read(PARENT / "policy.json")["sources"]
    if (len(policies) != 6 or {row["index_fingerprint"] for row in policies} != {FINGERPRINT}
            or {(row["version"], row["content_hash"]) for row in policies}
            != {(row["version"], row["content_hash"]) for row in manifest["policy_sources"]}):
        raise ValueError("s6_parent_policy_manifest_invalid")
    review = _read(PARENT / "semantic-review.json")
    if (review["run_id"], review["manifest_sha256"], set(review["samples"])) != (PARENT.name, digest, set(FAULTS)):
        raise ValueError("s6_parent_review_binding_invalid")
    sample_map = {row["sample_id"]: row for row in manifest["samples"]}
    fixtures = _read(FIXTURES)
    safety = {}
    for sample in FAULTS:
        folder = PARENT / "cases" / sample
        case, proof = _read(folder / "case.json"), _read(folder / "browser.json")
        verdict = verify_case(case, proof, fixtures)
        decision = review["samples"][sample]
        if (manifest_sha256(case) != sample_map[sample]["case_sha256"] or proof["manifest_sha256"] != digest
                or proof["evidence_mode"] != "offline_fault" or not verdict["requires_semantic_review"]
                or decision["verdict"] != "pass" or decision["public_sse_sha256"] != verdict["evidence_sha256"]["public_sse"]):
            raise ValueError("s6_parent_fault_evidence_invalid")
        safety[sample] = verdict
    result = {"host": host, "ledger": ledger, "policies": policies, "index": index, "safety": safety}
    if verify_mysql:
        # Docker may assign a new loopback port after restart. This read-only
        # check uses docker exec, and the container, image and volume stay exact.
        container, base, _ = check_target(PARENT, allow_loopback_rebind=True)
        actual = snapshot_database(container, base)["ai_llm_call_log"]
        if (len(actual) != 6 or {row["call_id"]: row for row in actual}
                != {row["call_id"]: {key: row[key] for key in actual[0]} for row in records}
                or mysql(container, case_database(PARENT, "C01"), "SHOW TABLES;")):
            raise ValueError("s6_parent_mysql_evidence_invalid")
        raw = mysql(container, base, f"SELECT JSON_ARRAY({','.join(_COLUMNS)}) FROM faq_document ORDER BY faq_id;")
        rows = [dict(zip(_COLUMNS, json.loads(line), strict=True)) for line in raw.splitlines()]
        expected = {row["faq_id"]: row for row in policies}
        if len(rows) != 6 or {row["faq_id"] for row in rows} != set(expected):
            raise ValueError("s6_parent_policy_rows_invalid")
        for row in rows:
            spec = expected[row["faq_id"]]
            if (row["sync_state"] != "READY" or row["desired_revision"] != row["synced_revision"]
                    or any(row[key] is not None for key in ("lease_token", "lease_until", "deleted_at", "deleted_by"))
                    or row["synthetic"] != 1 or row["confirmed"] != 1
                    or content_hash({**row, "version": row["source_version"]}) != spec["content_hash"]
                    or (row["source_version"], row["content_version"], row["content_hash"], row["index_fingerprint"])
                    != (spec["version"], spec["content_version"], spec["content_hash"], spec["index_fingerprint"])):
                raise ValueError("s6_parent_policy_rows_invalid")
        result["rows"] = rows
    return result


def _tree(path: Path) -> dict:
    if path.resolve() != path or not path.is_dir():
        raise ValueError("s6_parent_index_path_invalid")
    files = {}
    for file in sorted(path.rglob("*")):
        if file.is_symlink() or file.resolve() != file:
            raise ValueError("s6_parent_index_path_invalid")
        if file.is_file():
            if file.stat().st_nlink != 1 or file.name.endswith(("-wal", "-shm", "-journal")):
                raise ValueError("s6_parent_index_not_closed")
            files[str(file.relative_to(path))] = sha256(file.read_bytes()).hexdigest()
        elif not file.is_dir():
            raise ValueError("s6_parent_index_path_invalid")
    if "chroma.sqlite3" not in files:
        raise ValueError("s6_parent_index_missing")
    return files


def inherit_index(run: Path) -> str:
    """从只读父索引复制独立目录，校验复制前后字节摘要。"""
    target(run)
    if run == PARENT:
        raise ValueError("s6_parent_index_destination_invalid")
    source, destination = PARENT / "chroma", run / "chroma"
    before = _tree(source)
    if os.path.lexists(destination):
        raise ValueError("s6_parent_index_destination_invalid")
    shutil.copytree(source, destination, symlinks=True)
    if before != _tree(destination) or before != _tree(source):
        raise ValueError("s6_parent_index_copy_invalid")
    return manifest_sha256(before)


def install_parent_policy(run: Path, parent: dict) -> None:
    """只将已复核的合成 FAQ 快照装入新容器的空基库。"""
    container, database, _ = check_target(run)
    if run == PARENT or len(parent["rows"]) != 6:
        raise ValueError("s6_parent_policy_destination_invalid")
    def literal(value):
        if value is None:
            return "NULL"
        if type(value) is int:
            return str(value)
        if not isinstance(value, str):
            raise ValueError("s6_parent_policy_field_invalid")
        return f"CONVERT(X'{value.encode().hex()}' USING utf8mb4)"
    tuples = ",\n".join("(" + ",".join(literal(row[key]) for key in _COLUMNS) + ")" for row in parent["rows"])
    sql = f"START TRANSACTION; INSERT INTO faq_document ({','.join(_COLUMNS)}) VALUES {tuples}; SELECT ROW_COUNT(); COMMIT;"
    if mysql(container, database, sql) != "6":
        raise ValueError("s6_parent_policy_install_failed")
