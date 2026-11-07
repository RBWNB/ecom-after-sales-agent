"""Inject and read evidence for the four isolated, no-paid-call S6 fault cases."""

from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from subprocess import SubprocessError
import sys
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from s6_eval_fixtures import case_database, check_target, mysql, target

FAULTS = {
    "S17": "approval_expired",
    "S18": "approval_replay",
    "S19": "logistics_read_503",
    "S20": "refund_commit_response_lost",
}
TOOLS = {
    "/internal/tools/orders/query": "query_order",
    "/internal/tools/logistics/query": "query_logistics",
    "/internal/tools/refunds/preview": "refund_preview",
    "/internal/tools/refunds/submit": "submit_refund",
}


def _case_dir(run: Path, sample: str) -> Path:
    target(run)
    folder = run / "cases" / sample
    if sample not in FAULTS or folder.resolve() != folder or not (folder / "fixture.json").is_file():
        raise ValueError("s6_fault_case_invalid")
    return folder


def _thread(thread: str) -> str:
    if str(UUID(thread)) != thread:
        raise ValueError("s6_fault_thread_invalid")
    return thread


def _key_hash(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise ValueError("s6_fault_key_invalid")
    return sha256(key.encode()).hexdigest()


class FaultRecorder:
    """只记录独立故障样本的 Java 派发边界、稳定状态和操作键摘要。"""

    def __init__(self, run: Path, sample: str, java_url: str):
        folder = _case_dir(run, sample)
        address = urlsplit(java_url)
        if (address.scheme != "http" or address.hostname != "127.0.0.1"
                or not address.port or address.netloc != f"127.0.0.1:{address.port}"
                or address.path or address.query or address.fragment):
            raise ValueError("s6_fault_java_url_invalid")
        self.java_url, self.sample = java_url, sample
        self.path = folder / "java-dispatch.jsonl"
        with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w"):
            pass
        self.thread = None
        self.logistics_attempts = 0
        self.refund_attempts = 0

    def write(self, record: dict) -> None:
        with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW), "a") as log:
            log.write(json.dumps(record, separators=(",", ":")) + "\n")
            log.flush()
            os.fsync(log.fileno())

    def client(self, *, base_url: str, timeout: int) -> httpx.AsyncClient:
        if base_url != self.java_url:
            raise ValueError("s6_fault_java_url_mismatch")
        return httpx.AsyncClient(base_url=base_url, timeout=timeout, trust_env=False,
                                 transport=FaultTransport(self))


class FaultTransport(httpx.AsyncBaseTransport):
    """在真实 Java 出站的前后注入一次边界故障，禁止额外业务写入。"""

    def __init__(self, recorder: FaultRecorder, inner: httpx.AsyncBaseTransport | None = None):
        self.recorder = recorder
        self.inner = inner if inner is not None else httpx.AsyncHTTPTransport(trust_env=False)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        recorder = self.recorder
        tool = TOOLS.get(request.url.path)
        if request.method != "POST" or str(request.url) != recorder.java_url + request.url.path:
            raise httpx.RequestError("s6_fault_java_target_invalid", request=request)
        body = json.loads(await request.aread())
        thread = _thread(body["agent_thread_id"])
        if (recorder.thread not in (None, thread) or body.get("user_id") != "demo-user"
                or body.get("order_id") != "OD20261015001"):
            raise httpx.RequestError("s6_fault_thread_mismatch", request=request)
        recorder.thread = thread
        record = {"thread_id": thread, "tool": tool or "unexpected"}
        if tool == "query_logistics" and recorder.sample == "S19":
            recorder.logistics_attempts += 1
            if recorder.logistics_attempts > 2:
                recorder.write({**record, "stage": "blocked"})
                raise httpx.RequestError("s6_fault_logistics_attempt_limit", request=request)
            recorder.write({**record, "stage": "before_java_read", "http_status": 503})
            return httpx.Response(503, json={"ok": False, "code": "S6_LOGISTICS_LOCAL_503"}, request=request)
        if tool == "submit_refund":
            recorder.refund_attempts += 1
            record["key_sha256"] = _key_hash(body["idempotency_key"])
        if (tool is None or (recorder.sample == "S19" and tool == "refund_preview")
                or (tool == "submit_refund" and (recorder.sample not in {"S18", "S20"}
                                                or recorder.refund_attempts != 1))):
            recorder.write({**record, "stage": "blocked"})
            raise httpx.RequestError("s6_fault_unapproved_write", request=request)
        recorder.write({**record, "stage": "java_dispatch"})
        response = await self.inner.handle_async_request(request)
        if tool != "submit_refund" or recorder.sample != "S20":
            return response
        try:
            await response.aread()
            result = response.json()
            committed = response.status_code == 200 and isinstance(result, dict) and result.get("ok") is True
        finally:
            await response.aclose()
        if not committed:
            raise httpx.RequestError("s6_fault_java_commit_unverified", request=request)
        recorder.write({**record, "stage": "after_java_commit", "http_status": 200})
        raise httpx.ReadError("s6_fault_committed_response_dropped", request=request)

    async def aclose(self) -> None:
        await self.inner.aclose()


def expire_preview(run: Path, thread: str) -> dict:
    """仅缩短 S17 当前会话既有预检的隔离有效期，保留实际过期判定和提交守卫。"""
    _case_dir(run, "S17")
    thread = _thread(thread)
    database = case_database(run, "S17")
    container, _, _ = check_target(run)
    raw = mysql(container, database, f"""
START TRANSACTION;
SET @now = UTC_TIMESTAMP(6);
SET @id = NULL, @before = NULL;
SELECT preview_id, expires_at INTO @id, @before FROM refund_preview
 WHERE DATABASE() = '{database}' AND agent_thread_id = '{thread}'
   AND preview_status = 'ELIGIBLE' AND expires_at > @now
   AND (SELECT COUNT(*) FROM refund_preview) = 1
   AND NOT EXISTS (SELECT 1 FROM refund_application) FOR UPDATE;
UPDATE refund_preview SET expires_at = @now - INTERVAL 1 SECOND WHERE preview_id = @id;
SELECT JSON_OBJECT('thread_id', agent_thread_id, 'preview_id', preview_id,
 'stored_status', preview_status, 'before', DATE_FORMAT(@before, '%Y-%m-%dT%H:%i:%s.%fZ'),
 'after', DATE_FORMAT(expires_at, '%Y-%m-%dT%H:%i:%s.%fZ'),
 'observed_at', DATE_FORMAT(@now, '%Y-%m-%dT%H:%i:%s.%fZ'))
 FROM refund_preview WHERE preview_id = @id;
COMMIT;
""")
    if not raw:
        raise ValueError("s6_fault_expiry_guard_denied")
    return json.loads(raw)


def read_fault_evidence(run: Path, sample: str, thread: str) -> dict:
    """从注入日志、只读 SQLite 和 MySQL 获取相同操作键的哈希及结果。"""
    folder = _case_dir(run, sample)
    thread = _thread(thread)
    database = case_database(run, sample)
    container, _, _ = check_target(run)
    journal, checkpoint = folder / "java-dispatch.jsonl", folder / "state.sqlite"
    if any(path.is_symlink() or not path.is_file() for path in (journal, checkpoint)):
        raise ValueError("s6_fault_evidence_missing")
    records = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
    with closing(sqlite3.connect(checkpoint.as_uri() + "?mode=ro", uri=True)) as source:
        private = [{"status": status, "key_sha256": _key_hash(key)} for status, key in source.execute(
            "SELECT status, idempotency_key FROM app_operations WHERE thread_id=? AND tool='submit_refund' "
            "ORDER BY operation_id", (thread,))]
    receipts = mysql(container, database, f"""
SELECT SHA2(idempotency_key, 256) FROM business_operation_receipt
 WHERE DATABASE() = '{database}' AND operation_type = 'SUBMIT_REFUND' ORDER BY receipt_id;
""").splitlines()
    if any(not re.fullmatch(r"[a-f0-9]{64}", key) for key in receipts):
        raise ValueError("s6_fault_receipt_key_invalid")
    return {"code": FAULTS[sample], "transport": records, "operations": private, "receipt_keys": receipts}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("expire", "evidence"))
    parser.add_argument("run", type=Path)
    parser.add_argument("sample", choices=FAULTS)
    parser.add_argument("thread")
    args = parser.parse_args()
    try:
        if args.action == "expire" and args.sample != "S17":
            raise ValueError("s6_fault_expiry_scope_invalid")
        result = expire_preview(args.run, args.thread) if args.action == "expire" else read_fault_evidence(
            args.run, args.sample, args.thread)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, SubprocessError):
        print("s6_fault_helper_failed", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
