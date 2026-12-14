"""Versioned workflow records shared by storage and graph integration.

These records describe application state, not Java business permission. Private
operation records must only cross a public boundary through a safe projection.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


LEGACY_STATE_SCHEMA_VERSION = 1
STATE_SCHEMA_VERSION = 2
APP_SCHEMA_VERSION = 1


class SessionStatus(StrEnum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    UNKNOWN = "UNKNOWN"
    INTERRUPTED = "INTERRUPTED"
    QUARANTINED = "QUARANTINED"
    DELETING = "DELETING"


class OperationStatus(StrEnum):
    IN_FLIGHT = "IN_FLIGHT"
    UNKNOWN = "UNKNOWN"
    SUCCEEDED = "SUCCEEDED"
    REJECTED = "REJECTED"


class StoreError(RuntimeError):
    code = "session_store_error"

    def __init__(self, message: str | None = None) -> None:
        # Stable descriptions only: no SQL, request payload, or raw exception.
        super().__init__(message or self.code)


class SessionNotFound(StoreError):
    code = "session_not_found"


class OwnershipDenied(StoreError):
    code = "session_access_denied"


class VersionConflict(StoreError):
    code = "session_version_conflict"


class SessionBusy(StoreError):
    code = "session_busy"


class OperationConflict(StoreError):
    code = "operation_payload_conflict"


class OperationBlocked(StoreError):
    code = "write_outcome_unknown"


class InvalidCursor(StoreError):
    code = "invalid_cursor"


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = Field(default=STATE_SCHEMA_VERSION, ge=1)


class ContextState(ContractModel):
    summary: str = ""
    recent_turn_ids: list[str] = Field(default_factory=list)
    user_provided: dict[str, str] = Field(default_factory=dict)


class TrustedFact(ContractModel):
    source: str = "java"
    tool: str
    owner_id: str
    order_id: str
    turn_id: str
    obtained_at: datetime
    result: dict[str, Any]


class TaskBudget(ContractModel):
    tool_calls_used: int = Field(default=0, ge=0)
    tool_calls_limit: int = Field(default=8, ge=1)
    replans_used: int = Field(default=0, ge=0)
    replans_limit: int = Field(default=1, ge=0)
    step_attempts: dict[str, int] = Field(default_factory=dict)


class TaskProgress(ContractModel):
    task_id: str
    goal: str
    status: str = "PENDING"
    turn_id: str | None = None
    question_id: str | None = None
    question: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    completed_step_ids: list[str] = Field(default_factory=list)
    budget: TaskBudget = Field(default_factory=TaskBudget)


class PrivateOperation(ContractModel):
    operation_id: str
    thread_id: str
    task_id: str
    tool: str
    group: str
    idempotency_key: str | None = None
    payload: dict[str, Any]
    request_digest: str
    status: OperationStatus = OperationStatus.IN_FLIGHT
    result: dict[str, Any] | None = None


def utc_datetime(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone_required")
    return value.astimezone(timezone.utc)


def utc_text(value: datetime | str) -> str:
    return utc_datetime(value).isoformat(timespec="microseconds")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def request_digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def legacy_operation_key(thread_id: str, action: str, turn_id: str | None = None) -> str:
    """Preserve the pre-S2 key exactly, including checkpoints without turn_id."""
    return f"{thread_id}:{turn_id}:{action}" if turn_id else f"{thread_id}:{action}"
