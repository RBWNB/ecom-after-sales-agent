"""Durable, pre-dispatch call quotas for an explicitly selected acceptance run.

This ledger measures reservations and HTTP attempts, never money or tokens. It
does not contain prompts, requests, responses, credentials or business payloads.
Opening another connection or process segment never resets an existing run.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Iterator, Mapping
import uuid


_SCENES = tuple(f"L{number}" for number in range(1, 8))
_QWEN = frozenset({"AGENT_CHAT", "EVIDENCE_CHECK"})
_KINDS = (*sorted(_QWEN), "INDEX_EMBEDDING", "QUERY_EMBEDDING")
_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_FAQ_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")


class BudgetError(RuntimeError):
    """仅暴露稳定原因码的预算拒绝，不携带请求或底层数据库错误文本。"""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class BudgetLimits:
    """验收批次的固定调用配额；属于工程限制，不表示金额硬封顶。"""

    qwen_calls: int = 32
    index_calls: int = 4
    query_calls: int = 7
    qwen_http_attempts: int = 64
    total_http_attempts: int = 75
    scene_qwen: tuple[int, ...] = (3, 4, 5, 7, 4, 4, 5)
    qwen_attempts_per_call: int = 2
    embedding_attempts_per_call: int = 1

    def __post_init__(self):
        scalar_names = set(asdict(self)) - {"scene_qwen"}
        for name in scalar_names:
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise BudgetError("invalid_budget_limits")
        if (not isinstance(self.scene_qwen, (tuple, list)) or len(self.scene_qwen) != 7
                or any(type(value) is not int or value <= 0 for value in self.scene_qwen)):
            raise BudgetError("invalid_budget_limits")
        if self.qwen_attempts_per_call > 2 or self.embedding_attempts_per_call != 1:
            raise BudgetError("invalid_budget_limits")
        object.__setattr__(self, "scene_qwen", tuple(self.scene_qwen))


def _limits(value: BudgetLimits | Mapping[str, Any] | None) -> BudgetLimits:
    if value is None:
        return BudgetLimits()
    if isinstance(value, BudgetLimits):
        return value
    if not isinstance(value, Mapping):
        raise BudgetError("invalid_budget_limits")
    try:
        return BudgetLimits(**value)
    except (TypeError, ValueError):
        raise BudgetError("invalid_budget_limits") from None


def _encoded_limits(value: BudgetLimits) -> str:
    return json.dumps(asdict(value), sort_keys=True, separators=(",", ":"))


def _uuid(value: Any) -> str:
    if not isinstance(value, str):
        raise BudgetError("invalid_budget_identifier")
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise BudgetError("invalid_budget_identifier") from None


def _code(value: Any) -> str:
    if not isinstance(value, str) or not _CODE.fullmatch(value):
        raise BudgetError("invalid_budget_metadata")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class BudgetLedger:
    """用短SQLite事务原子领取额度，跨连接/重启累计，拒绝通过换RUN_ID重置。"""

    def __init__(self, path: str | Path, run_id: str,
                 limits: BudgetLimits | Mapping[str, Any] | None = None):
        self.path = Path(path)
        self.run_id = _uuid(run_id)
        self._lock = threading.RLock()
        self._closed = False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=5)
        connection.row_factory = sqlite3.Row
        self._db = connection
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            # Never add acceptance tables to a workflow, Chroma or business file.
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and "live_budget_run" not in tables:
                raise BudgetError("budget_file_not_ledger")
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=FULL")
            with self._transaction() as db:
                for statement in _SCHEMA:
                    db.execute(statement)
                existing = db.execute("SELECT * FROM live_budget_run WHERE singleton=1").fetchone()
                if existing:
                    if existing["schema_version"] != 1:
                        raise BudgetError("budget_schema_unsupported")
                    if existing["run_id"] != self.run_id:
                        raise BudgetError("budget_run_mismatch")
                    stored = _limits(json.loads(existing["limits_json"]))
                    if limits is not None and _encoded_limits(_limits(limits)) != existing["limits_json"]:
                        raise BudgetError("budget_configuration_changed")
                    self.limits = stored
                else:
                    self.limits = _limits(limits)
                    db.execute("INSERT INTO live_budget_run VALUES(1,1,?,?,NULL,NULL,?)",
                               (self.run_id, _encoded_limits(self.limits), _now()))
            self.path.chmod(0o600)
        except BaseException:
            connection.close()
            self._closed = True
            raise

    @contextmanager
    def _transaction(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._closed:
                raise BudgetError("budget_ledger_closed")
            self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield self._db
            except BaseException:
                if self._db.in_transaction:
                    self._db.rollback()
                raise
            else:
                if self._db.in_transaction:
                    self._db.commit()

    @staticmethod
    def _count(db, query: str, parameters=()) -> int:
        return int(db.execute(query, parameters).fetchone()[0])

    def _run(self, db):
        return db.execute("SELECT * FROM live_budget_run WHERE singleton=1").fetchone()

    def _deny(self, db, code: str, *, halt: bool = False, scene=None, segment=None, kind=None):
        db.execute("INSERT INTO live_budget_denials(code,scene,segment,kind,created_at) VALUES(?,?,?,?,?)",
                   (code, scene, segment, kind, _now()))
        if halt:
            db.execute("UPDATE live_budget_run SET halt_code=COALESCE(halt_code,?) WHERE singleton=1", (code,))
        # Refusal evidence and a stop flag must survive the exception. No network
        # operation is inside this transaction; callers may dispatch only later.
        db.commit()
        raise BudgetError(code)

    def _running(self, db):
        row = self._run(db)
        if row["halt_code"]:
            self._deny(db, "run_halted")
        return row

    def _segment(self, db, segment: str):
        row = db.execute("SELECT sealed FROM live_budget_segments WHERE segment=?", (segment,)).fetchone()
        if row is None:
            self._deny(db, "unknown_process_segment", segment=segment)
        if row["sealed"]:
            self._deny(db, "process_segment_sealed", segment=segment)

    def _open_scene(self, db):
        run = self._running(db)
        scene = run["current_scene"]
        if not scene or not db.execute("SELECT 1 FROM live_budget_scenes WHERE scene=? AND state='OPEN'", (scene,)).fetchone():
            self._deny(db, "scene_not_open", scene=scene)
        return scene

    def new_segment(self) -> str:
        """登记新进程段；旧段额度及未完成派发记录原样保留。"""
        segment = str(uuid.uuid4())
        with self._transaction() as db:
            self._running(db)
            if db.execute("SELECT 1 FROM live_budget_segments s WHERE s.sealed=0 AND EXISTS(SELECT 1 FROM live_budget_invocations i WHERE i.segment=s.segment AND i.entered_at IS NOT NULL)").fetchone():
                self._deny(db, "previous_segment_unsealed")
            db.execute("INSERT INTO live_budget_segments VALUES(?,?,0,NULL)", (segment, _now()))
        return segment

    def seal_segment(self, segment: str) -> None:
        """外部日志证据已保存后封存本地段；该标记本身不证明数据库已对账。"""
        segment = _uuid(segment)
        with self._transaction() as db:
            row = db.execute("SELECT sealed FROM live_budget_segments WHERE segment=?", (segment,)).fetchone()
            if row is None:
                self._deny(db, "unknown_process_segment", segment=segment)
            if row["sealed"]:
                return
            if db.execute("SELECT 1 FROM live_budget_invocations WHERE segment=? AND state='ENTERED'", (segment,)).fetchone():
                self._deny(db, "process_segment_has_active_calls", segment=segment)
            db.execute("UPDATE live_budget_segments SET sealed=1,sealed_at=? WHERE segment=?", (_now(), segment))

    def begin_scene(self, scene: str, segment: str) -> None:
        if scene not in _SCENES:
            raise BudgetError("invalid_budget_scene")
        segment = _uuid(segment)
        with self._transaction() as db:
            self._running(db)
            self._segment(db, segment)
            existing = db.execute("SELECT state FROM live_budget_scenes WHERE scene=?", (scene,)).fetchone()
            if existing:
                if existing["state"] == "COMPLETE":
                    self._deny(db, "scene_already_complete", scene=scene, segment=segment)
                # A restart continues the same open scene, never a new allowance.
                return
            ordinal = _SCENES.index(scene)
            completed = self._count(db, "SELECT COUNT(*) FROM live_budget_scenes WHERE state='COMPLETE'")
            if completed != ordinal or db.execute("SELECT 1 FROM live_budget_scenes WHERE state='OPEN'").fetchone():
                self._deny(db, "scene_order_conflict", scene=scene, segment=segment)
            db.execute("INSERT INTO live_budget_scenes VALUES(?,'OPEN',?,NULL)", (scene, _now()))
            db.execute("UPDATE live_budget_run SET current_scene=? WHERE singleton=1", (scene,))

    def reserve_adapter(self, kind: str, *, segment: str, turn_id: str, node: str | None = None) -> dict[str, Any]:
        """适配器进入前提交预约；预约未使用也不退额，且不伪造调用日志。"""
        if kind not in _KINDS:
            raise BudgetError("invalid_adapter_kind")
        segment, turn_id = _uuid(segment), _uuid(turn_id)
        if node is not None:
            node = _code(node)
        with self._transaction() as db:
            scene = self._open_scene(db)
            self._segment(db, segment)
            if ((kind == "INDEX_EMBEDDING" and scene not in ("L2", "L5"))
                    or (kind == "QUERY_EMBEDDING" and scene not in ("L2", "L4", "L5", "L6"))):
                self._deny(db, "unexpected_scene_call", halt=True, scene=scene, segment=segment, kind=kind)
            if kind in _QWEN:
                reserved = self._count(db, "SELECT COUNT(*) FROM live_budget_invocations WHERE kind IN ('AGENT_CHAT','EVIDENCE_CHECK')")
                if reserved >= self.limits.qwen_calls:
                    self._deny(db, "adapter_budget_exhausted", halt=True, scene=scene, segment=segment, kind=kind)
                used = self._count(db, "SELECT COUNT(*) FROM live_budget_invocations WHERE scene=? AND kind IN ('AGENT_CHAT','EVIDENCE_CHECK')", (scene,))
                if used >= self.limits.scene_qwen[_SCENES.index(scene)]:
                    self._deny(db, "scene_budget_exhausted", halt=True, scene=scene, segment=segment, kind=kind)
            else:
                cap = self.limits.index_calls if kind == "INDEX_EMBEDDING" else self.limits.query_calls
                if self._count(db, "SELECT COUNT(*) FROM live_budget_invocations WHERE kind=?", (kind,)) >= cap:
                    self._deny(db, "adapter_budget_exhausted", halt=True, scene=scene, segment=segment, kind=kind)
            invocation_id, call_id = str(uuid.uuid4()), str(uuid.uuid4())
            db.execute("INSERT INTO live_budget_invocations VALUES(?,?,?,?,?,?,?,'RESERVED',?,NULL,NULL,NULL)",
                       (invocation_id, call_id, kind, scene, segment, turn_id, node, _now()))
            return self._receipt(db, invocation_id)

    def _receipt(self, db, invocation_id: str) -> dict[str, Any]:
        row = db.execute("SELECT i.*,COUNT(a.attempt_id) AS http_attempts FROM live_budget_invocations i LEFT JOIN live_budget_attempts a ON i.invocation_id=a.invocation_id WHERE i.invocation_id=? GROUP BY i.invocation_id", (invocation_id,)).fetchone()
        if row is None:
            raise BudgetError("unknown_budget_invocation")
        return {**dict(row), "entered": row["entered_at"] is not None,
                "finished": row["finished_at"] is not None}

    def enter_adapter(self, invocation_id: str) -> dict[str, Any]:
        """单次标记真实适配器即将进入，仍不代表已有供应商HTTP请求。"""
        invocation_id = _uuid(invocation_id)
        with self._transaction() as db:
            scene = self._open_scene(db)
            receipt = self._receipt(db, invocation_id)
            self._segment(db, receipt["segment"])
            if receipt["scene"] != scene or receipt["state"] != "RESERVED":
                self._deny(db, "adapter_entry_conflict", scene=scene, segment=receipt["segment"], kind=receipt["kind"])
            db.execute("UPDATE live_budget_invocations SET state='ENTERED',entered_at=? WHERE invocation_id=?", (_now(), invocation_id))
            return self._receipt(db, invocation_id)

    def reserve_http(self, invocation_id: str) -> dict[str, Any]:
        """每次供应商HTTP尝试前提交额度，SDK重试也必须经过此入口。"""
        invocation_id = _uuid(invocation_id)
        with self._transaction() as db:
            scene = self._open_scene(db)
            receipt = self._receipt(db, invocation_id)
            self._segment(db, receipt["segment"])
            kind = receipt["kind"]
            if receipt["scene"] != scene or receipt["state"] != "ENTERED":
                self._deny(db, "http_without_active_adapter", scene=scene, segment=receipt["segment"], kind=kind)
            cap = self.limits.qwen_attempts_per_call if kind in _QWEN else self.limits.embedding_attempts_per_call
            if receipt["http_attempts"] >= cap:
                self._deny(db, "invocation_http_exhausted", halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            total = self._count(db, "SELECT COUNT(*) FROM live_budget_attempts")
            if total >= self.limits.total_http_attempts:
                self._deny(db, "http_budget_exhausted", halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            if kind in _QWEN:
                qwen_total = self._count(db, "SELECT COUNT(*) FROM live_budget_attempts a JOIN live_budget_invocations i ON a.invocation_id=i.invocation_id WHERE i.kind IN ('AGENT_CHAT','EVIDENCE_CHECK')")
                if qwen_total >= self.limits.qwen_http_attempts:
                    self._deny(db, "qwen_http_budget_exhausted", halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            attempt_id = str(uuid.uuid4())
            number = receipt["http_attempts"] + 1
            db.execute("INSERT INTO live_budget_attempts VALUES(?,?,?,?)", (attempt_id, invocation_id, number, _now()))
            return {"attempt_id": attempt_id, "invocation_id": invocation_id,
                    "call_id": receipt["call_id"], "kind": kind, "attempt": number,
                    "scene": scene, "segment": receipt["segment"]}

    def finish_adapter(self, invocation_id: str, error_code: str | None = None) -> dict[str, Any]:
        """终结本地适配器片段，包括失败/未派发；保留已领额度及entered事实。"""
        invocation_id = _uuid(invocation_id)
        if error_code is not None:
            error_code = _code(error_code)
        with self._transaction() as db:
            receipt = self._receipt(db, invocation_id)
            if receipt["finished"]:
                if receipt["error_code"] != error_code:
                    raise BudgetError("adapter_completion_conflict")
                return receipt
            self._segment(db, receipt["segment"])
            db.execute("UPDATE live_budget_invocations SET state='FINISHED',finished_at=?,error_code=? WHERE invocation_id=?", (_now(), error_code, invocation_id))
            return self._receipt(db, invocation_id)

    def complete_scene(self, scene: str) -> None:
        """仅供外部证据对账通过后调用；在途适配器存在时禁止切换。"""
        if scene not in _SCENES:
            raise BudgetError("invalid_budget_scene")
        with self._transaction() as db:
            if self._open_scene(db) != scene:
                self._deny(db, "scene_order_conflict", scene=scene)
            if db.execute("SELECT 1 FROM live_budget_invocations WHERE scene=? AND state='ENTERED'", (scene,)).fetchone():
                self._deny(db, "scene_has_active_calls", scene=scene)
            db.execute("UPDATE live_budget_scenes SET state='COMPLETE',completed_at=? WHERE scene=?", (_now(), scene))

    def phase_turn(self, operation_id: str, *, segment: str, faq_id: str, revision: int,
                   content_hash: str) -> str:
        """同进程段、同索引目标重试复用UUID，新进程段追加独立日志关联。"""
        if (not isinstance(operation_id, str) or not _SHA256.fullmatch(operation_id)
                or not isinstance(content_hash, str) or not _SHA256.fullmatch(content_hash)
                or not isinstance(faq_id, str) or not _FAQ_ID.fullmatch(faq_id)
                or type(revision) is not int or revision <= 0):
            raise BudgetError("invalid_phase_metadata")
        segment = _uuid(segment)
        with self._transaction() as db:
            scene = self._open_scene(db)
            self._segment(db, segment)
            existing = db.execute("SELECT * FROM live_budget_phases WHERE segment=? AND operation_id=?", (segment, operation_id)).fetchone()
            if existing:
                if any(existing[key] != value for key, value in (("faq_id", faq_id), ("revision", revision), ("content_hash", content_hash), ("scene", scene))):
                    self._deny(db, "phase_identity_conflict", halt=True, scene=scene, segment=segment)
                return existing["turn_id"]
            if db.execute("SELECT 1 FROM live_budget_phases WHERE (content_hash=? AND faq_id!=?) OR (faq_id=? AND content_hash!=?)",
                          (content_hash, faq_id, faq_id, content_hash)).fetchone():
                self._deny(db, "phase_source_binding_conflict", halt=True, scene=scene, segment=segment)
            turn = str(uuid.uuid4())
            db.execute("INSERT INTO live_budget_phases VALUES(?,?,?,?,?,?,?,?)", (segment, operation_id, faq_id, revision, content_hash, turn, scene, _now()))
            return turn

    def phase_records(self, segment: str | None = None) -> list[dict[str, Any]]:
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE segment=?", (segment,)) if segment else ("", ())
            return [dict(row) for row in db.execute("SELECT * FROM live_budget_phases" + where + " ORDER BY created_at,turn_id", args)]

    def halt(self, code: str) -> None:
        """持久阻止新派发，原先在途调用仍可完成及导出证据。"""
        code = _code(code)
        with self._transaction() as db:
            db.execute("UPDATE live_budget_run SET halt_code=COALESCE(halt_code,?) WHERE singleton=1", (code,))

    def records(self, segment: str | None = None) -> list[dict[str, Any]]:
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE segment=?", (segment,)) if segment else ("", ())
            ids = [row[0] for row in db.execute("SELECT invocation_id FROM live_budget_invocations" + where + " ORDER BY reserved_at,invocation_id", args)]
            return [self._receipt(db, item) for item in ids]

    def http_records(self, segment: str | None = None) -> list[dict[str, Any]]:
        """导出每次出站前预约的安全尝试标识，不含URL、正文或请求头。"""
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE i.segment=?", (segment,)) if segment else ("", ())
            return [dict(row) for row in db.execute(
                "SELECT a.attempt_id,a.invocation_id,i.call_id,i.kind,i.scene,i.segment,i.turn_id,"
                "i.node,a.number AS attempt,a.created_at FROM live_budget_attempts a "
                "JOIN live_budget_invocations i ON i.invocation_id=a.invocation_id" + where
                + " ORDER BY a.created_at,a.attempt_id", args)]

    def reserve_logistics_fault(self, segment: str) -> bool:
        """L7精确物流读请求的本地503最多注入两次，跨重启累计且不占供应商预算。"""
        segment = _uuid(segment)
        with self._transaction() as db:
            run = self._run(db)
            if run["halt_code"] or run["current_scene"] != "L7":
                return False
            if not db.execute("SELECT 1 FROM live_budget_scenes WHERE scene='L7' AND state='OPEN'").fetchone():
                return False
            self._segment(db, segment)
            if self._count(db, "SELECT COUNT(*) FROM live_budget_faults") >= 2:
                return False
            db.execute("INSERT INTO live_budget_faults(segment,scene,code,created_at) VALUES(?,'L7','LOGISTICS_LOCAL_503',?)",
                       (segment, _now()))
            return True

    def fault_records(self, segment: str | None = None) -> list[dict[str, Any]]:
        """导出本地预设故障的安全计数依据，不保存物流请求正文或URL。"""
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE segment=?", (segment,)) if segment else ("", ())
            return [dict(row) for row in db.execute("SELECT * FROM live_budget_faults" + where + " ORDER BY id", args)]

    def snapshot(self) -> dict[str, Any]:
        with self._transaction(write=False) as db:
            run = self._run(db)
            records = [self._receipt(db, row[0]) for row in db.execute("SELECT invocation_id FROM live_budget_invocations ORDER BY reserved_at,invocation_id")]
            reserved = {kind: sum(item["kind"] == kind for item in records) for kind in _KINDS}
            entered = {kind: sum(item["kind"] == kind and item["entered"] for item in records) for kind in _KINDS}
            http = {kind: sum(item["http_attempts"] for item in records if item["kind"] == kind) for kind in _KINDS}
            qwen_reserved = sum(reserved[kind] for kind in _QWEN)
            total_http, qwen_http = sum(http.values()), sum(http[kind] for kind in _QWEN)
            return {"run_id": self.run_id, "schema_version": 1, "limits": asdict(self.limits),
                    "halted": run["halt_code"] is not None, "halt_code": run["halt_code"],
                    "current_scene": run["current_scene"],
                    "adapter_reserved": reserved, "adapter_entered": entered,
                    "reservation_only": {kind: reserved[kind] - entered[kind] for kind in _KINDS},
                    "http_attempts": http, "total_http_attempts": total_http,
                    "local_faults": [dict(row) for row in db.execute("SELECT * FROM live_budget_faults ORDER BY id")],
                    "remaining": {"qwen_calls": self.limits.qwen_calls - qwen_reserved,
                                  "index_calls": self.limits.index_calls - reserved["INDEX_EMBEDDING"],
                                  "query_calls": self.limits.query_calls - reserved["QUERY_EMBEDDING"],
                                  "qwen_http_attempts": self.limits.qwen_http_attempts - qwen_http,
                                  "total_http_attempts": self.limits.total_http_attempts - total_http},
                    "scenes": [dict(row) for row in db.execute("SELECT * FROM live_budget_scenes ORDER BY scene")],
                    "segments": [{**dict(row), "sealed": bool(row["sealed"])} for row in db.execute("SELECT * FROM live_budget_segments ORDER BY created_at")],
                    "denials": [dict(row) for row in db.execute("SELECT * FROM live_budget_denials ORDER BY id")]}

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS live_budget_run(singleton INTEGER PRIMARY KEY CHECK(singleton=1),schema_version INTEGER NOT NULL,run_id TEXT NOT NULL,limits_json TEXT NOT NULL,halt_code TEXT,current_scene TEXT,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_segments(segment TEXT PRIMARY KEY,created_at TEXT NOT NULL,sealed INTEGER NOT NULL CHECK(sealed IN (0,1)),sealed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS live_budget_scenes(scene TEXT PRIMARY KEY,state TEXT NOT NULL CHECK(state IN ('OPEN','COMPLETE')),opened_at TEXT NOT NULL,completed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS live_budget_invocations(invocation_id TEXT PRIMARY KEY,call_id TEXT UNIQUE NOT NULL,kind TEXT NOT NULL,scene TEXT NOT NULL REFERENCES live_budget_scenes(scene),segment TEXT NOT NULL REFERENCES live_budget_segments(segment),turn_id TEXT NOT NULL,node TEXT,state TEXT NOT NULL CHECK(state IN ('RESERVED','ENTERED','FINISHED')),reserved_at TEXT NOT NULL,entered_at TEXT,finished_at TEXT,error_code TEXT)",
    "CREATE TABLE IF NOT EXISTS live_budget_attempts(attempt_id TEXT PRIMARY KEY,invocation_id TEXT NOT NULL REFERENCES live_budget_invocations(invocation_id),number INTEGER NOT NULL,created_at TEXT NOT NULL,UNIQUE(invocation_id,number))",
    "CREATE TABLE IF NOT EXISTS live_budget_denials(id INTEGER PRIMARY KEY AUTOINCREMENT,code TEXT NOT NULL,scene TEXT,segment TEXT,kind TEXT,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_phases(segment TEXT NOT NULL REFERENCES live_budget_segments(segment),operation_id TEXT NOT NULL,faq_id TEXT NOT NULL,revision INTEGER NOT NULL,content_hash TEXT NOT NULL,turn_id TEXT NOT NULL UNIQUE,scene TEXT NOT NULL REFERENCES live_budget_scenes(scene),created_at TEXT NOT NULL,PRIMARY KEY(segment,operation_id))",
    "CREATE TABLE IF NOT EXISTS live_budget_faults(id INTEGER PRIMARY KEY AUTOINCREMENT,segment TEXT NOT NULL REFERENCES live_budget_segments(segment),scene TEXT NOT NULL CHECK(scene='L7'),code TEXT NOT NULL CHECK(code='LOGISTICS_LOCAL_503'),created_at TEXT NOT NULL)",
)
