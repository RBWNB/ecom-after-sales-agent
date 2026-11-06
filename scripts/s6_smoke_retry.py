"""只读核验 S6 首跑证据，为一次补跑保留已发生次数和未结费用。"""

from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat


PARENT_RUN = "a946b621-397e-436a-ab57-74df61073ea3"
PARENT_LEDGER_SHA256 = "062d892f54bf9dff4d109cedef022df0ea589f7c0e96dd246612b8b8027af8a8"
_PARENT_SQL_SHA256 = "2cf1c289b3615120f3bc351e577f6fa260ef06ec9a11f1a03c043946098e48ef"
_PARENT_HALT = "supplier_http_cost_unknown"
_PARENT_CLAIM = {"run_id": PARENT_RUN, "git_sha": "598bcafd6f2614b7df7df6876cbd2327b8cdde85",
                 "rate_checked_at": "2026-11-06T11:57:33+00:00"}
_KINDS = ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING")
_ZERO_BUSINESS_TABLES = ("refund_preview", "refund_application", "service_ticket", "ticket_matter",
                         "ticket_supplement", "ticket_status_history", "business_operation_receipt")


class SmokeRetryError(RuntimeError):
    """用稳定原因码报告首跑核验失败，避免回显私有运行证据。"""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _read_file(path: Path, digest: str | None = None) -> bytes:
    if path.resolve() != path:
        raise SmokeRetryError("s6_retry_parent_path_invalid")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise SmokeRetryError("s6_retry_parent_path_invalid")
        data = stream.read()
    if digest is not None and sha256(data).hexdigest() != digest:
        raise SmokeRetryError("s6_retry_parent_digest_mismatch")
    return data


def _ledger_evidence(ledger_path: Path) -> list[sqlite3.Row]:
    sidecars = [ledger_path.with_name(ledger_path.name + suffix) for suffix in ("-wal", "-shm", "-journal")]
    if any(os.path.lexists(path) for path in sidecars):
        raise SmokeRetryError("s6_retry_parent_not_closed")
    data = _read_file(ledger_path, PARENT_LEDGER_SHA256)
    if any(os.path.lexists(path) for path in sidecars):
        raise SmokeRetryError("s6_retry_parent_not_closed")
    # SQLite 保留已封存 WAL 数据库的文件头标记。仅在内存副本中转换，以免访问任何磁盘日志。
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(data[:18] + b"\x01\x01" + data[20:])
        db.execute("PRAGMA query_only=ON")
        run = db.execute("SELECT run_id,schema_version,halt_code,current_scene FROM live_budget_run").fetchall()
        scenes = db.execute("SELECT scene,state FROM live_budget_scenes").fetchall()
        segments = db.execute("SELECT sealed,sealed_at FROM live_budget_segments").fetchall()
        policy = db.execute("SELECT limit_micros,qwen_attempt_micros,embedding_attempt_micros FROM live_budget_money").fetchall()
        if (run != [(PARENT_RUN, 2, _PARENT_HALT, "S6_SMOKE")] or scenes != [("S6_SMOKE", "OPEN")]
                or len(segments) != 1 or segments[0][0] != 1 or not segments[0][1]
                or policy != [(7_000_000, 6_372_864, 4_096)]
                or db.execute("SELECT 1 FROM live_budget_carry").fetchone() is not None):
            raise SmokeRetryError("s6_retry_parent_state_mismatch")
        db.row_factory = sqlite3.Row
        return db.execute("""SELECT i.call_id,i.turn_id,i.kind,i.node,i.state,i.error_code,
            a.number,c.cost_micros,c.reserved_micros
            FROM live_budget_invocations i
            LEFT JOIN live_budget_attempts a ON a.invocation_id=i.invocation_id
            LEFT JOIN live_budget_attempt_costs c ON c.attempt_id=a.attempt_id""").fetchall()


def read_retry_parent(work: Path) -> dict:
    """对固定首跑执行无写入核验，并分别报告结算与未知费用。"""
    work = Path(work).absolute()
    run = work / PARENT_RUN
    try:
        claim = json.loads(_read_file(work / "c49-c50.claim.json"))
        if claim != _PARENT_CLAIM:
            raise SmokeRetryError("s6_retry_parent_claim_mismatch")
        rows = _ledger_evidence(run / "budget.sqlite")
        counts = Counter(row["kind"] for row in rows)
        if (counts != {"AGENT_CHAT": 1, "INDEX_EMBEDDING": 2}
                or len({row["call_id"] for row in rows}) != 3
                or any(row["state"] != "FINISHED" or row["number"] != 1 for row in rows)):
            raise SmokeRetryError("s6_retry_parent_attempts_mismatch")
        calls = {row["call_id"]: row for row in rows}
        settled = sum(row["cost_micros"] for row in rows if row["cost_micros"] is not None)
        unsettled = sum(row["reserved_micros"] for row in rows if row["cost_micros"] is None)
        if (settled, unsettled) != (161, 6_372_864):
            raise SmokeRetryError("s6_retry_parent_cost_mismatch")

        snapshot = json.loads(_read_file(run / "stopped-snapshot.json", _PARENT_SQL_SHA256))
        records = snapshot["ai_llm_call_log"]
        if (any(snapshot[table] != [] for table in _ZERO_BUSINESS_TABLES)
                or len(records) != 3 or set(calls) != {record["call_id"] for record in records}
                or len(snapshot["faq_document"]) != 2
                or any(row["sync_state"] != "READY" for row in snapshot["faq_document"])):
            raise SmokeRetryError("s6_retry_parent_business_mismatch")
        for record in records:
            row = calls[record["call_id"]]
            expected = ("FAILED", "AUTH_FAILED") if row["kind"] == "AGENT_CHAT" else ("SUCCESS", None)
            if ((record["status"], record["error_code"]) != expected
                    or (record["turn_id"], record["call_type"], record["node_name"])
                    != (row["turn_id"], row["kind"], row["node"])):
                raise SmokeRetryError("s6_retry_parent_log_mismatch")
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError):
        raise SmokeRetryError("s6_retry_parent_evidence_invalid") from None

    per_kind = {kind: counts[kind] for kind in _KINDS}
    return {"run_id": PARENT_RUN, "ledger_sha256": PARENT_LEDGER_SHA256, "halt_code": _PARENT_HALT,
            "adapter_reserved": per_kind.copy(), "http_attempts": per_kind, "total_http_attempts": len(rows),
            "settled_micros": settled, "unsettled_reserved_micros": unsettled,
            "committed_upper_micros": settled + unsettled}
