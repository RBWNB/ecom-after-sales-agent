"""Application-owned SQLite directory, public history, and write-safety journal.

The journal never dispatches or retries a business request. The caller holds the
same ``thread_lock`` around chat/resume/cleanup and invokes the LangGraph saver
to remove its own records before ``finalize_delete``. All database transactions
here are short; no model or business HTTP call runs inside them.
"""
from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from typing import Any
import uuid
from zoneinfo import ZoneInfo

import aiosqlite

from after_sales_agent.memory.history_projection import (
    legacy_public_events,
    project_approval,
    project_public_event,
    project_task_state,
)
from after_sales_agent.memory.state_contracts import (
    APP_SCHEMA_VERSION,
    LEGACY_STATE_SCHEMA_VERSION,
    STATE_SCHEMA_VERSION,
    InvalidCursor,
    OperationBlocked,
    OperationConflict,
    OperationStatus,
    OwnershipDenied,
    SessionBusy,
    SessionNotFound,
    SessionStatus,
    StoreError,
    VersionConflict,
    canonical_json,
    legacy_operation_key,
    request_digest,
    utc_datetime,
    utc_text,
)


_UNSET = object()
_UNRESOLVED = (OperationStatus.IN_FLIGHT, OperationStatus.UNKNOWN)
_TERMINAL = (OperationStatus.SUCCEEDED, OperationStatus.REJECTED)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_schema_version (singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS app_sessions (
    thread_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, order_id TEXT,
    title TEXT NOT NULL, created_at TEXT NOT NULL, last_activity_at TEXT NOT NULL,
    status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
    schema_version INTEGER NOT NULL, task_state_json TEXT NOT NULL DEFAULT '{}',
    pending_approval_json TEXT, lease_until TEXT,
    migration_protected INTEGER NOT NULL DEFAULT 0,
    last_event_sequence INTEGER NOT NULL DEFAULT 0, projection_cursor TEXT
);
CREATE INDEX IF NOT EXISTS app_sessions_owner_activity ON app_sessions(owner_id, last_activity_at DESC, thread_id DESC);
CREATE INDEX IF NOT EXISTS app_sessions_order_activity ON app_sessions(owner_id, order_id, last_activity_at DESC, thread_id DESC);
CREATE INDEX IF NOT EXISTS app_sessions_retention ON app_sessions(last_activity_at, status);
CREATE TABLE IF NOT EXISTS app_public_events (
    thread_id TEXT NOT NULL REFERENCES app_sessions(thread_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL, sequence INTEGER NOT NULL, event_json TEXT NOT NULL,
    PRIMARY KEY(thread_id, event_id), UNIQUE(thread_id, sequence)
);
-- Only newly committed AI replies advance this pointer. No first-login backfill.
CREATE TABLE IF NOT EXISTS app_inbox_ai (
    thread_id TEXT PRIMARY KEY REFERENCES app_sessions(thread_id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL, received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_operations (
    thread_id TEXT NOT NULL REFERENCES app_sessions(thread_id) ON DELETE CASCADE,
    operation_id TEXT NOT NULL, task_id TEXT NOT NULL, tool TEXT NOT NULL,
    operation_group TEXT NOT NULL, idempotency_key TEXT, payload_json TEXT NOT NULL,
    request_digest TEXT NOT NULL, status TEXT NOT NULL, result_json TEXT,
    error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY(thread_id, operation_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS app_operation_key ON app_operations(thread_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS app_unresolved_operations ON app_operations(thread_id, operation_group, status);
CREATE TABLE IF NOT EXISTS app_approval_bindings (
    thread_id TEXT NOT NULL REFERENCES app_sessions(thread_id) ON DELETE CASCADE,
    binding_key TEXT NOT NULL, approval_id TEXT NOT NULL,
    approval_version INTEGER NOT NULL, draft_json TEXT NOT NULL,
    PRIMARY KEY(thread_id, binding_key), UNIQUE(thread_id, approval_id)
);
CREATE TABLE IF NOT EXISTS app_deleted_sessions (thread_id TEXT PRIMARY KEY, deleted_at TEXT NOT NULL);
"""


class SessionStore:
    def __init__(self, path: str | Path, *, clock: Callable[[], datetime] | None = None) -> None:
        self.path = Path(path) if str(path) != ":memory:" else ":memory:"
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._db: aiosqlite.Connection | None = None
        self._db_lock = asyncio.Lock()
        self._thread_locks: dict[str, asyncio.Lock] = {}

    async def initialize(self) -> None:
        async with self._db_lock:
            if self._db is not None:
                return
            if isinstance(self.path, Path):
                self.path.parent.mkdir(parents=True, exist_ok=True)
            db = await aiosqlite.connect(str(self.path))
            db.row_factory = aiosqlite.Row
            try:
                await db.execute("PRAGMA foreign_keys=ON")
                await db.execute("PRAGMA busy_timeout=5000")
                await db.execute("PRAGMA journal_mode=WAL")
                async with db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_schema_version'") as cursor:
                    version_table = await cursor.fetchone()
                if version_table:
                    async with db.execute("SELECT version FROM app_schema_version WHERE singleton=1") as cursor:
                        old_version = await cursor.fetchone()
                    if old_version is not None and old_version["version"] != APP_SCHEMA_VERSION:
                        raise StoreError("unsupported_app_schema_version")
                await db.executescript(_SCHEMA)
                async with db.execute("SELECT version FROM app_schema_version WHERE singleton=1") as cursor:
                    row = await cursor.fetchone()
                if row is not None and row["version"] != APP_SCHEMA_VERSION:
                    raise StoreError("unsupported_app_schema_version")
                await db.execute("INSERT OR IGNORE INTO app_schema_version(singleton,version) VALUES(1,?)", (APP_SCHEMA_VERSION,))
                await db.commit()
            except BaseException:
                await db.close()
                raise
            self._db = db

    async def close(self) -> None:
        async with self._db_lock:
            if self._db is not None:
                await self._db.close()
                self._db = None

    @asynccontextmanager
    async def thread_lock(self, thread_id: str):
        lock = self._thread_locks.setdefault(thread_id, asyncio.Lock())
        async with lock:
            yield

    def _connection(self) -> aiosqlite.Connection:
        if self._db is None:
            raise StoreError("session_store_not_initialized")
        return self._db

    @asynccontextmanager
    async def _transaction(self):
        async with self._db_lock:
            db = self._connection()
            try:
                await db.execute("BEGIN IMMEDIATE")
                yield db
                await db.commit()
            except BaseException:
                await db.rollback()
                raise

    async def _one(self, sql: str, args: tuple[Any, ...] = ()) -> aiosqlite.Row | None:
        async with self._connection().execute(sql, args) as cursor:
            return await cursor.fetchone()

    async def _all(self, sql: str, args: tuple[Any, ...] = ()) -> list[aiosqlite.Row]:
        async with self._connection().execute(sql, args) as cursor:
            return list(await cursor.fetchall())

    def _now(self) -> str:
        return utc_text(self.clock())

    async def _session(self, thread_id: str, owner_id: str | None = None, *, include_deleting: bool = False) -> aiosqlite.Row:
        row = await self._one("SELECT * FROM app_sessions WHERE thread_id=?", (thread_id,))
        if row is None:
            raise SessionNotFound()
        if owner_id is not None and row["owner_id"] != owner_id:
            raise OwnershipDenied()
        if not include_deleting and row["status"] == SessionStatus.DELETING:
            raise SessionNotFound()
        return row

    @staticmethod
    def _session_dict(row: Mapping[str, Any]) -> dict[str, Any]:
        result = dict(row)
        result["id"] = result["thread_id"]
        result["task_state"] = json.loads(result.pop("task_state_json"))
        approval = result.pop("pending_approval_json")
        result["pending_approval"] = json.loads(approval) if approval else None
        result["migration_protected"] = bool(result["migration_protected"])
        return result

    @staticmethod
    def _operation_dict(row: Mapping[str, Any], *, created: bool = False) -> dict[str, Any]:
        result = dict(row)
        result["group"] = result.pop("operation_group")
        result["payload"] = json.loads(result.pop("payload_json"))
        encoded = result.pop("result_json")
        result["result"] = json.loads(encoded) if encoded else None
        result["created"] = created
        return result

    @staticmethod
    def _check_version(row: Mapping[str, Any], expected_version: int | None) -> None:
        if expected_version is not None and row["version"] != expected_version:
            raise VersionConflict()

    @staticmethod
    def _writable(row: Mapping[str, Any]) -> None:
        if row["status"] in {SessionStatus.DELETING, SessionStatus.QUARANTINED} or row["migration_protected"]:
            raise SessionBusy()

    async def create_session(self, *, owner_id: str, order_id: str, title: str = "新会话", thread_id: str | None = None, reopen: bool = False) -> dict[str, Any]:
        if not owner_id or not order_id:
            raise OwnershipDenied()
        if thread_id is None:
            day = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d")
            thread_id = f"C{day}-{uuid.uuid4().hex[-16:].upper()}"
        now = self._now()
        async with self._transaction() as db:
            if reopen:
                # 同一事务中查找与插入，刷新、双击或双标签页均复用本单最近的会话。
                existing = await self._one(
                    "SELECT * FROM app_sessions WHERE owner_id=? AND order_id=? AND status!=? "
                    "ORDER BY last_activity_at DESC,thread_id DESC LIMIT 1", (owner_id, order_id, SessionStatus.DELETING))
                if existing:
                    return self._session_dict(existing)
            if await self._one("SELECT 1 FROM app_deleted_sessions WHERE thread_id=?", (thread_id,)):
                raise SessionNotFound()
            if await self._one("SELECT 1 FROM app_sessions WHERE thread_id=?", (thread_id,)):
                raise VersionConflict()
            await db.execute("INSERT INTO app_sessions(thread_id,owner_id,order_id,title,created_at,last_activity_at,status,schema_version) VALUES(?,?,?,?,?,?,?,?)", (thread_id, owner_id, order_id, title[:120], now, now, SessionStatus.IDLE, STATE_SCHEMA_VERSION))
            return self._session_dict(await self._session(thread_id))

    async def get_session(self, thread_id: str, owner_id: str | None = None, *, include_deleting: bool = False) -> dict[str, Any]:
        async with self._db_lock:
            return self._session_dict(await self._session(thread_id, owner_id, include_deleting=include_deleting))

    async def previous_issue(self, *, user_id: str, order_id: str, agent_thread_id: str) -> str | None:
        """一次快照读取同人同单最多五段有效历史，不续期，不跨会话拼接操作。"""
        from .episodes import recall_issue
        async with self._db_lock:
            rows = await self._all("""
                WITH previous AS (
                    SELECT thread_id,last_activity_at FROM app_sessions
                    WHERE owner_id=? AND order_id=? AND thread_id<>? AND last_activity_at>?
                      AND migration_protected=0 AND status IN ('IDLE','WAITING_USER')
                      AND last_event_sequence>0
                    ORDER BY last_activity_at DESC,thread_id DESC LIMIT 5
                )
                SELECT p.thread_id,json_extract(e.event_json,'$.content') AS content
                FROM previous p JOIN app_public_events e ON e.rowid IN (
                    SELECT rowid FROM app_public_events WHERE thread_id=p.thread_id
                    AND json_extract(event_json,'$.type')='user_message'
                    ORDER BY sequence DESC LIMIT 8
                )
                ORDER BY p.last_activity_at DESC,p.thread_id DESC,e.sequence
            """, (user_id, order_id, agent_thread_id, utc_text(utc_datetime(self.clock()) - timedelta(days=30))))
        sessions: dict[str, list[str]] = {}
        for row in rows:
            sessions.setdefault(row["thread_id"], []).append(row["content"] or "")
        return recall_issue(sessions.values())

    async def inbox_sessions(self, owner_id: str) -> list[dict]:
        """Return every live order thread, including old ones that can still receive staff replies."""
        async with self._db_lock:
            rows = await self._all("""
                SELECT s.thread_id,s.order_id,s.title,s.last_activity_at,
                       COALESCE(a.sequence,0) AS sequence,a.received_at,
                       substr(json_extract(e.event_json,'$.content'),1,100) AS preview
                FROM app_sessions s
                LEFT JOIN app_inbox_ai a ON a.thread_id=s.thread_id
                LEFT JOIN app_public_events e ON e.thread_id=a.thread_id AND e.sequence=a.sequence
                WHERE s.owner_id=? AND s.order_id IS NOT NULL AND s.status NOT IN (?,?)
                """, (owner_id, SessionStatus.DELETING, SessionStatus.QUARANTINED))
            return [dict(row) for row in rows]

    async def recent_order_sessions(self, owner_id: str) -> list[dict]:
        async with self._db_lock:
            rows = await self._all("""
                SELECT order_id,thread_id,title,last_activity_at FROM (
                    SELECT order_id,thread_id,title,last_activity_at,
                           ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY last_activity_at DESC,thread_id DESC) AS rank
                    FROM app_sessions WHERE owner_id=? AND status!=?
                ) WHERE rank=1 ORDER BY last_activity_at DESC,thread_id DESC""", (owner_id, SessionStatus.DELETING))
            return [dict(row) for row in rows]

    async def list_sessions(self, owner_id: str, *, order_id: str | None = None, cursor: str | None = None, limit: int = 20) -> dict[str, Any]:
        limit = max(1, min(limit, 100))
        args: tuple[Any, ...] = (owner_id, SessionStatus.DELETING)
        condition = ""
        if order_id is not None:
            condition = " AND order_id=?"
            args += (order_id,)
        if cursor:
            try:
                decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
                if not isinstance(decoded, list) or len(decoded) != 2 or not all(isinstance(value, str) for value in decoded):
                    raise ValueError
                activity, thread = decoded
                utc_datetime(activity)
            except (ValueError, TypeError, UnicodeError):
                raise InvalidCursor() from None
            condition += " AND (last_activity_at<? OR (last_activity_at=? AND thread_id<?))"
            args += (activity, activity, thread)
        async with self._db_lock:
            rows = await self._all("SELECT * FROM app_sessions WHERE owner_id=? AND status!=?" + condition + " ORDER BY last_activity_at DESC,thread_id DESC LIMIT ?", (*args, limit + 1))
            items = [self._session_dict(row) for row in rows[:limit]]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = base64.urlsafe_b64encode(canonical_json([last["last_activity_at"], last["thread_id"]]).encode()).decode()
        return {"items": items, "next_cursor": next_cursor}

    async def update_session(self, thread_id: str, *, owner_id: str | None = None, expected_version: int | None = None, status: str | None = None, title: str | None = None, task_state: Mapping[str, Any] | None = None, pending_approval: Any = _UNSET, touch: bool = False, lease_until: Any = _UNSET) -> dict[str, Any]:
        async with self._transaction() as db:
            row = await self._session(thread_id, owner_id)
            self._writable(row)
            self._check_version(row, expected_version)
            changes: dict[str, Any] = {}
            if status is not None:
                selected = SessionStatus(status)
                if selected == SessionStatus.DELETING:
                    raise SessionBusy()
                changes["status"] = selected
            if title is not None:
                changes["title"] = title[:120]
            if task_state is not None:
                changes["task_state_json"] = canonical_json(project_task_state(task_state))
            if pending_approval is not _UNSET:
                changes["pending_approval_json"] = canonical_json(project_approval(pending_approval)) if pending_approval is not None else None
            if touch:
                changes["last_activity_at"] = max(row["last_activity_at"], self._now())
            if lease_until is not _UNSET:
                changes["lease_until"] = utc_text(lease_until) if lease_until is not None else None
            if changes:
                changes["version"] = row["version"] + 1
                await db.execute("UPDATE app_sessions SET " + ",".join(f"{key}=?" for key in changes) + " WHERE thread_id=?", (*changes.values(), thread_id))
            return self._session_dict(await self._session(thread_id))

    async def bind_approval(self, thread_id: str, *, binding_key: str, draft: Mapping[str, Any], version: int | None = None) -> dict[str, Any]:
        if not binding_key or (version is not None and (not isinstance(version, int) or version < 1)):
            raise VersionConflict()
        async with self._transaction():
            row = await self._session(thread_id)
            self._writable(row)
            return await self._bind_approval(thread_id, binding_key, draft, version or row["version"])

    async def _bind_approval(self, thread_id: str, binding_key: str, draft: Mapping[str, Any], version: int) -> dict[str, Any]:
        safe = project_approval(draft) or {}
        # IDs and versions belong to the binding, not untrusted draft data.
        for key in ("approval_id", "approval_version", "version"):
            safe.pop(key, None)
        encoded = canonical_json(safe)
        existing = await self._one("SELECT * FROM app_approval_bindings WHERE thread_id=? AND binding_key=?", (thread_id, binding_key))
        if existing:
            if existing["draft_json"] != encoded:
                raise OperationConflict()
            approval_id, approval_version = existing["approval_id"], existing["approval_version"]
        else:
            approval_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{thread_id}:approval:{binding_key}"))
            approval_version = version
            await self._connection().execute("INSERT INTO app_approval_bindings VALUES(?,?,?,?,?)", (thread_id, binding_key, approval_id, approval_version, encoded))
        return {**safe, "approval_id": approval_id, "approval_version": approval_version, "version": approval_version}

    async def append_events(self, thread_id: str, events: list[Mapping[str, Any]], *, owner_id: str | None = None, projection_cursor: str | None = None) -> list[dict[str, Any]]:
        async with self._transaction():
            row = await self._session(thread_id, owner_id)
            return await self._append_events(row, events, projection_cursor)

    async def _append_events(self, row: Mapping[str, Any], events: list[Mapping[str, Any]], projection_cursor: str | None,
                             *, importing: bool = False) -> list[dict[str, Any]]:
        if row["status"] == SessionStatus.DELETING:
            raise SessionNotFound()
        thread_id, sequence = row["thread_id"], row["last_event_sequence"]
        saved: list[dict[str, Any]] = []
        inserted = False
        for event in events:
            safe = project_public_event(event)
            if safe is None:
                continue
            event_id = event.get("event_id") or event.get("id")
            if not isinstance(event_id, str) or not event_id:
                raise StoreError("stable_event_id_required")
            safe.pop("sequence", None)
            safe.pop("version", None)
            safe.update({"event_id": event_id, "id": event_id, "thread_id": thread_id})
            existing = await self._one("SELECT event_json FROM app_public_events WHERE thread_id=? AND event_id=?", (thread_id, event_id))
            if existing:
                previous = json.loads(existing["event_json"])
                comparable = {key: value for key, value in previous.items() if key not in {"sequence", "version"}}
                if canonical_json(comparable) != canonical_json(safe):
                    raise OperationConflict("event_payload_conflict")
                saved.append(previous)
                continue
            sequence += 1
            safe.update({"sequence": sequence, "version": row["version"]})
            await self._connection().execute("INSERT INTO app_public_events VALUES(?,?,?,?)", (thread_id, event_id, sequence, canonical_json(safe)))
            # Replayed ids, imported checkpoints and handoff projections never create new AI mail.
            if not importing and safe["type"] == "assistant_message" and safe.get("content"):
                await self._connection().execute("""
                    INSERT INTO app_inbox_ai(thread_id,sequence,received_at) VALUES(?,?,?)
                    ON CONFLICT(thread_id) DO UPDATE SET sequence=excluded.sequence,received_at=excluded.received_at
                    """, (thread_id, sequence, self._now()))
            saved.append(safe)
            inserted = True
        if inserted or projection_cursor is not None:
            await self._connection().execute("UPDATE app_sessions SET last_event_sequence=?,projection_cursor=COALESCE(?,projection_cursor) WHERE thread_id=?", (sequence, projection_cursor, thread_id))
        return saved

    async def admin_run_summaries(self, runs: list[dict[str, str]]) -> dict:
        """按 Java 已筛选的一页运行批量取公开摘要，已清理或归属不符的会话不返回。"""
        async with self._db_lock:
            rows = await self._all("""
                SELECT json_extract(r.value,'$.id') AS run_id, s.order_id, e.sequence,
                       json_extract(e.event_json,'$.type') AS kind,
                       json_extract(e.event_json,'$.intent') AS intent,
                       json_extract(e.event_json,'$.call_id') AS call_id,
                       json_extract(e.event_json,'$.dispatched') AS dispatched
                FROM json_each(?) r
                JOIN app_sessions s ON s.thread_id=json_extract(r.value,'$.thread_id')
                    AND s.owner_id=json_extract(r.value,'$.customer_id') AND s.status!='DELETING'
                JOIN app_public_events e ON e.thread_id=s.thread_id
                    AND json_extract(e.event_json,'$.turn_id')=json_extract(r.value,'$.turn_id')
                ORDER BY e.sequence""", (json.dumps(runs),))
        summaries, calls = {}, {}
        for row in rows:
            key = row["run_id"]
            summary = summaries.setdefault(key, {"order_id": row["order_id"], "tool_count": 0})
            if row["kind"] in ("plan_validated", "plan_adjusted") and row["intent"] in (
                    "order", "logistics", "refund", "human", "policy", "general", "clarify"):
                summary["intent"] = row["intent"]
            if row["kind"] == "tool_result" and row["dispatched"] != 0:
                calls.setdefault(key, set()).add(row["call_id"] or row["sequence"])
                summary["tool_count"] = len(calls[key])
        return summaries

    async def ticket_messages(self, thread_id: str, owner: str, ticket_id: str) -> list[dict]:
        """仅投影创建或续接指定工单的轮次，不向坐席展开整段客户历史。"""
        async with self._db_lock:
            await self._session(thread_id, owner)
            rows = await self._all("""
                WITH linked AS (
                    SELECT DISTINCT json_extract(event_json,'$.turn_id') AS turn FROM app_public_events
                    WHERE thread_id=? AND json_extract(event_json,'$.type')='tool_result'
                    AND json_extract(event_json,'$.tool')='create_ticket'
                    AND json_extract(event_json,'$.result.ticket_id')=?
                )
                SELECT event_json FROM app_public_events WHERE thread_id=?
                AND json_extract(event_json,'$.turn_id') IN (SELECT turn FROM linked)
                AND json_extract(event_json,'$.type') IN ('user_message','assistant_message','tool_result',
                    'knowledge_search_result','search_faq_result')
                ORDER BY sequence DESC LIMIT 120""", (thread_id, ticket_id, thread_id))
        # 仅交接本工单相关轮次的公开结果，排除参数、原始返回值和未派发操作。
        messages, steps = [], {}
        for row in reversed(rows):
            event = json.loads(row["event_json"])
            kind = event["type"]
            turn = steps.setdefault(event["turn_id"], [])
            if kind in ("user_message", "assistant_message"):
                line = {"role": "客户" if kind == "user_message" else "售后助手", "content": event.get("content")}
                if kind == "assistant_message" and turn:
                    line["steps"] = turn.copy()
                    turn.clear()
                messages.append(line)
            elif kind == "tool_result" and event.get("dispatched") is not False:
                step = {key: event[key] for key in ("tool", "ok", "duration_ms") if key in event}
                if (event.get("result") or {}).get("outcome_unknown"):
                    step.pop("ok", None)
                turn.append(step)
            elif kind.endswith("search_result") or kind == "search_faq_result":
                turn.append({"tool": "knowledge_search", "status": event.get("status")})
        return messages[-12:]

    async def handoff_cursor(self, thread_id: str, namespace: str = "handoff") -> int:
        async with self._db_lock:
            row = await self._one("SELECT event_id FROM app_public_events WHERE thread_id=? AND event_id LIKE ? "
                                  "ORDER BY sequence DESC LIMIT 1", (thread_id, namespace + ":%"))
        return int(row["event_id"].split(":")[1]) if row else 0

    async def list_events(self, thread_id: str, *, owner_id: str | None = None, after_sequence: int = 0, limit: int = 100, turn_id: str | None = None) -> dict[str, Any]:
        if after_sequence < 0:
            raise InvalidCursor()
        limit = max(1, min(limit, 200))
        async with self._db_lock:
            await self._session(thread_id, owner_id)
            turn_filter = " AND json_extract(event_json,'$.turn_id')=?" if turn_id is not None else ""
            params = (thread_id, after_sequence) if turn_id is None else (thread_id, after_sequence, turn_id)
            rows = await self._all("SELECT event_json FROM app_public_events WHERE thread_id=? AND sequence>?"
                                   + turn_filter + " ORDER BY sequence LIMIT ?", (*params, limit + 1))
        items = [json.loads(row["event_json"]) for row in rows[:limit]]
        next_sequence = items[-1]["sequence"] if items else after_sequence
        has_more = len(rows) > limit
        return {"items": items, "events": items, "next_sequence": next_sequence, "has_more": has_more, "next_cursor": next_sequence if has_more else None}

    async def begin_operation(self, thread_id: str, *, operation_id: str, task_id: str, tool: str, group: str, payload: dict[str, Any], idempotency_key: str | None = None) -> dict[str, Any]:
        canonical_group = {"refund_preview": "refund", "submit_refund": "refund", "create_ticket": "ticket"}.get(tool, group)
        if canonical_group != group:
            raise OperationConflict("invalid_operation_group")
        payload_key = payload.get("idempotency_key")
        if idempotency_key is None:
            idempotency_key = payload_key
        elif payload_key is not None and payload_key != idempotency_key:
            raise OperationConflict()
        encoded, digest = canonical_json(payload), request_digest(payload)
        async with self._transaction() as db:
            session = await self._session(thread_id)
            self._writable(session)
            existing = await self._one("SELECT * FROM app_operations WHERE thread_id=? AND operation_id=?", (thread_id, operation_id))
            if existing is None and idempotency_key is not None:
                existing = await self._one("SELECT * FROM app_operations WHERE thread_id=? AND idempotency_key=?", (thread_id, idempotency_key))
            if existing:
                if any((existing["request_digest"] != digest, existing["payload_json"] != encoded, existing["task_id"] != task_id, existing["tool"] != tool, existing["operation_group"] != group, existing["idempotency_key"] != idempotency_key)):
                    raise OperationConflict()
                return self._operation_dict(existing)
            if await self._one("SELECT 1 FROM app_operations WHERE thread_id=? AND operation_group=? AND status IN (?,?)", (thread_id, group, *_UNRESOLVED)):
                raise OperationBlocked()
            now = self._now()
            await db.execute("INSERT INTO app_operations(thread_id,operation_id,task_id,tool,operation_group,idempotency_key,payload_json,request_digest,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (thread_id, operation_id, task_id, tool, group, idempotency_key, encoded, digest, OperationStatus.IN_FLIGHT, now, now))
            return self._operation_dict(await self._operation(thread_id, operation_id), created=True)

    async def _operation(self, thread_id: str, operation_id: str) -> aiosqlite.Row:
        row = await self._one("SELECT * FROM app_operations WHERE thread_id=? AND operation_id=?", (thread_id, operation_id))
        if row is None:
            raise StoreError("operation_not_found")
        return row

    async def get_operation(self, thread_id: str, operation_id: str) -> dict[str, Any]:
        async with self._db_lock:
            await self._session(thread_id)
            return self._operation_dict(await self._operation(thread_id, operation_id))

    async def list_operations(self, thread_id: str) -> list[dict[str, Any]]:
        """Read private receipts for local projection repair, never for replay."""
        async with self._db_lock:
            await self._session(thread_id)
            rows = await self._all("SELECT * FROM app_operations WHERE thread_id=? ORDER BY created_at,operation_id", (thread_id,))
            return [self._operation_dict(row) for row in rows]

    async def get_unresolved(self, thread_id: str, group: str | None = None) -> list[dict[str, Any]]:
        async with self._db_lock:
            await self._session(thread_id)
            condition, args = (" AND operation_group=?", (group,)) if group is not None else ("", ())
            rows = await self._all("SELECT * FROM app_operations WHERE thread_id=? AND status IN (?,?)" + condition + " ORDER BY created_at,operation_id", (thread_id, *_UNRESOLVED, *args))
            return [self._operation_dict(row) for row in rows]

    async def finish_operation(self, thread_id: str, operation_id: str, *, status: str, result: dict[str, Any] | None = None) -> dict[str, Any]:
        selected = OperationStatus(status)
        if selected not in _TERMINAL:
            raise OperationConflict("terminal_operation_status_required")
        encoded = canonical_json(result) if result is not None else None
        async with self._transaction() as db:
            row = await self._operation(thread_id, operation_id)
            if row["status"] == OperationStatus.UNKNOWN:
                raise OperationBlocked()
            if row["status"] in _TERMINAL:
                if row["status"] != selected or row["result_json"] != encoded:
                    raise OperationConflict()
                return self._operation_dict(row)
            await db.execute("UPDATE app_operations SET status=?,result_json=?,updated_at=? WHERE thread_id=? AND operation_id=?", (selected, encoded, self._now(), thread_id, operation_id))
            return self._operation_dict(await self._operation(thread_id, operation_id))

    async def mark_unknown(self, thread_id: str, operation_id: str, *, error_code: str = "write_outcome_unknown") -> dict[str, Any]:
        # Arbitrary exception strings are never kept in the public error code.
        if not error_code or not all(character.isalnum() or character in "_-." for character in error_code) or len(error_code) > 80:
            error_code = "write_outcome_unknown"
        async with self._transaction() as db:
            row = await self._operation(thread_id, operation_id)
            if row["status"] in _TERMINAL:
                return self._operation_dict(row)
            await db.execute("UPDATE app_operations SET status=?,error_code=?,updated_at=? WHERE thread_id=? AND operation_id=?", (OperationStatus.UNKNOWN, error_code, self._now(), thread_id, operation_id))
            await db.execute("UPDATE app_sessions SET status=?,version=version+1 WHERE thread_id=? AND status!=?", (SessionStatus.UNKNOWN, thread_id, SessionStatus.DELETING))
            return self._operation_dict(await self._operation(thread_id, operation_id))

    async def recover_inflight(self) -> int:
        """Startup-only local reconciliation; never performs a business call."""
        async with self._transaction() as db:
            rows = await self._all("SELECT DISTINCT thread_id FROM app_operations WHERE status=?", (OperationStatus.IN_FLIGHT,))
            cursor = await db.execute("UPDATE app_operations SET status=?,error_code=?,updated_at=? WHERE status=?", (OperationStatus.UNKNOWN, "interrupted_write", self._now(), OperationStatus.IN_FLIGHT))
            count = cursor.rowcount
            for row in rows:
                await db.execute("UPDATE app_sessions SET status=?,lease_until=NULL,version=version+1 WHERE thread_id=? AND status!=?", (SessionStatus.UNKNOWN, row["thread_id"], SessionStatus.DELETING))
            # A stale in-memory RUNNING flag is not a perpetual cleanup exemption.
            await db.execute("UPDATE app_sessions SET status=CASE WHEN pending_approval_json IS NOT NULL THEN ? ELSE ? END,lease_until=NULL,version=version+1 WHERE status=? AND NOT EXISTS(SELECT 1 FROM app_operations o WHERE o.thread_id=app_sessions.thread_id AND o.status IN (?,?))", (SessionStatus.WAITING_APPROVAL, SessionStatus.INTERRUPTED, SessionStatus.RUNNING, *_UNRESOLVED))
            return count

    async def register_legacy(self, thread_id: str, snapshot: dict[str, Any], *, checkpoint_id: str = "", interrupt_id: str | None = None, activity_at: datetime | str | None = None) -> dict[str, Any]:
        owner_id = snapshot.get("owner_id") or snapshot.get("user_id")
        if not isinstance(owner_id, str) or not owner_id:
            raise OwnershipDenied()
        async with self._transaction() as db:
            if await self._one("SELECT 1 FROM app_deleted_sessions WHERE thread_id=?", (thread_id,)):
                raise SessionNotFound()
            existing = await self._one("SELECT * FROM app_sessions WHERE thread_id=?", (thread_id,))
            if existing is not None:
                return self._session_dict(await self._session(thread_id, owner_id))
            now = self._now()
            activity = utc_text(activity_at) if activity_at is not None else now
            raw_order = snapshot.get("order_id")
            order_id = raw_order if isinstance(raw_order, str) and raw_order else None
            raw_version = snapshot.get("schema_version", LEGACY_STATE_SCHEMA_VERSION)
            known_version = isinstance(raw_version, int) and not isinstance(raw_version, bool) and 1 <= raw_version <= STATE_SCHEMA_VERSION
            protected = not order_id or not known_version
            schema_version = raw_version if known_version else LEGACY_STATE_SCHEMA_VERSION
            pending = bool(snapshot.get("pending_approval") or interrupt_id)
            status = SessionStatus.QUARANTINED if protected else SessionStatus.WAITING_APPROVAL if pending else SessionStatus.IDLE
            task_state = project_task_state(snapshot.get("task_state") or {})
            if snapshot.get("turn_id"):
                task_state.setdefault("turn_id", snapshot["turn_id"])
            await db.execute("INSERT INTO app_sessions(thread_id,owner_id,order_id,title,created_at,last_activity_at,status,schema_version,task_state_json,migration_protected,projection_cursor) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (thread_id, owner_id, order_id, "历史会话", now, activity, status, schema_version, canonical_json(task_state), int(protected), checkpoint_id or None))
            if pending:
                draft = {"kind": "refund_confirmation", "title": "请确认退款申请", "refund_draft": snapshot.get("refund_draft") or {}, "editable_fields": ["reason", "notes"], "read_only_fields": ["amount"]}
                approval = await self._bind_approval(thread_id, f"legacy:{checkpoint_id}:{interrupt_id or 'pending'}", draft, 1)
                await db.execute("UPDATE app_sessions SET pending_approval_json=? WHERE thread_id=?", (canonical_json(approval), thread_id))
            await self._import_legacy_unknown(thread_id, snapshot, now)
            await self._append_events(await self._session(thread_id), legacy_public_events(thread_id, snapshot), checkpoint_id or None, importing=True)
            return self._session_dict(await self._session(thread_id))

    async def _import_legacy_unknown(self, thread_id: str, snapshot: Mapping[str, Any], now: str) -> None:
        messages = snapshot.get("messages") or []
        calls: dict[str, Mapping[str, Any]] = {}
        results: dict[str, Any] = {}
        for message in messages:
            if isinstance(message, Mapping):
                tool_calls = message.get("tool_calls") or []
                call_id = message.get("tool_call_id")
                content = message.get("content")
            else:
                tool_calls = getattr(message, "tool_calls", [])
                call_id = getattr(message, "tool_call_id", None)
                content = getattr(message, "content", None)
            for call in tool_calls:
                if isinstance(call, Mapping) and call.get("name") in {"refund_preview", "submit_refund", "create_ticket"}:
                    calls[str(call.get("id") or uuid.uuid5(uuid.NAMESPACE_URL, canonical_json(dict(call))))] = call
            if call_id:
                try:
                    results[str(call_id)] = json.loads(content) if isinstance(content, str) else content
                except (ValueError, TypeError):
                    results[str(call_id)] = None
        for call_id, call in calls.items():
            result = results.get(call_id)
            if isinstance(result, Mapping) and isinstance(result.get("ok"), bool) and result.get("error") != "business_service_error":
                continue
            tool = str(call["name"])
            group = "ticket" if tool == "create_ticket" else "refund"
            raw_payload = call.get("args")
            payload = dict(raw_payload) if isinstance(raw_payload, Mapping) else {}
            key = payload.get("idempotency_key")
            if key is None and tool in {"submit_refund", "create_ticket"}:
                key = legacy_operation_key(thread_id, "ticket" if group == "ticket" else "refund", snapshot.get("turn_id"))
            operation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{thread_id}:legacy-operation:{call_id}"))
            # Old checkpoints may contain repeated messages for the same key.
            if key is not None and await self._one("SELECT 1 FROM app_operations WHERE thread_id=? AND idempotency_key=?", (thread_id, key)):
                continue
            await self._connection().execute("INSERT INTO app_operations(thread_id,operation_id,task_id,tool,operation_group,idempotency_key,payload_json,request_digest,status,error_code,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (thread_id, operation_id, snapshot.get("task_id") or snapshot.get("turn_id") or f"legacy:{thread_id}", tool, group, key, canonical_json(payload), request_digest(payload), OperationStatus.UNKNOWN, "legacy_write_incomplete", now, now))
            await self._connection().execute("UPDATE app_sessions SET status=? WHERE thread_id=? AND status!=?", (SessionStatus.UNKNOWN, thread_id, SessionStatus.QUARANTINED))

    async def _can_delete(self, row: Mapping[str, Any], retention_days: int) -> bool:
        if retention_days < 1:
            raise ValueError("retention_days_must_be_positive")
        if row["status"] in {SessionStatus.RUNNING, SessionStatus.WAITING_APPROVAL, SessionStatus.UNKNOWN, SessionStatus.QUARANTINED} or row["migration_protected"] or row["pending_approval_json"]:
            return False
        now = utc_datetime(self.clock())
        if row["lease_until"] and utc_datetime(row["lease_until"]) > now:
            return False
        if utc_datetime(row["last_activity_at"]) > now - timedelta(days=retention_days):
            return False
        return not await self._one("SELECT 1 FROM app_operations WHERE thread_id=? AND status IN (?,?)", (row["thread_id"], *_UNRESOLVED))

    async def cleanup_candidates(self, *, retention_days: int = 30, limit: int = 100) -> list[dict[str, Any]]:
        if retention_days < 1:
            raise ValueError("retention_days_must_be_positive")
        cutoff = utc_text(utc_datetime(self.clock()) - timedelta(days=retention_days))
        async with self._db_lock:
            rows = await self._all("SELECT * FROM app_sessions WHERE last_activity_at<=? AND status NOT IN (?,?,?,?,?) AND pending_approval_json IS NULL AND migration_protected=0 AND (lease_until IS NULL OR lease_until<=?) AND NOT EXISTS(SELECT 1 FROM app_operations o WHERE o.thread_id=app_sessions.thread_id AND o.status IN (?,?)) ORDER BY last_activity_at,thread_id LIMIT ?", (cutoff, SessionStatus.RUNNING, SessionStatus.WAITING_APPROVAL, SessionStatus.UNKNOWN, SessionStatus.QUARANTINED, SessionStatus.DELETING, self._now(), *_UNRESOLVED, max(1, min(limit, 1000))))
            candidates = []
            for row in rows:
                if await self._can_delete(row, retention_days):
                    candidates.append(self._session_dict(row))
                    if len(candidates) >= max(1, min(limit, 1000)):
                        break
            return candidates

    async def mark_deleting(self, thread_id: str, *, retention_days: int = 30, expected_version: int | None = None) -> bool:
        async with self._transaction() as db:
            row = await self._session(thread_id, include_deleting=True)
            if row["status"] == SessionStatus.DELETING:
                return await self._can_delete(row, retention_days)
            self._check_version(row, expected_version)
            if not await self._can_delete(row, retention_days):
                return False
            await db.execute("UPDATE app_sessions SET status=?,version=version+1 WHERE thread_id=?", (SessionStatus.DELETING, thread_id))
            return True

    async def list_deleting(self, *, limit: int = 100) -> list[dict[str, Any]]:
        async with self._db_lock:
            rows = await self._all("SELECT * FROM app_sessions WHERE status=? ORDER BY thread_id LIMIT ?", (SessionStatus.DELETING, max(1, min(limit, 1000))))
            return [self._session_dict(row) for row in rows]

    async def finalize_delete(self, thread_id: str) -> bool:
        """Delete only app data after the caller successfully deletes saver data."""
        async with self._transaction() as db:
            if await self._one("SELECT 1 FROM app_deleted_sessions WHERE thread_id=?", (thread_id,)):
                return True
            row = await self._session(thread_id, include_deleting=True)
            if row["status"] != SessionStatus.DELETING:
                raise SessionBusy()
            if await self._one("SELECT 1 FROM app_operations WHERE thread_id=? AND status IN (?,?)", (thread_id, *_UNRESOLVED)):
                raise OperationBlocked()
            await db.execute("INSERT INTO app_deleted_sessions VALUES(?,?)", (thread_id, self._now()))
            await db.execute("DELETE FROM app_sessions WHERE thread_id=?", (thread_id,))
            return True
