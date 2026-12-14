"""受控真实联调的同进程日志核对；此模块不会创建模型或发起供应商调用。"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
import json
import os
from pathlib import Path
import re
from typing import Any
import uuid

from after_sales_agent.telemetry.call_logging import AICallLogSink
from after_sales_agent.evaluation.live_budget import MONEY_BUDGET_EXHAUSTED


_KINDS = frozenset({"AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"})
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}\Z")
_TIME = re.compile(r"[0-9TZ:+.\-]{1,40}\Z")


class EvidenceError(RuntimeError):
    """验收证据不完整时携带稳定原因码，原始异常与外部文本不进入报告。"""

    def __init__(self, code: str, report: dict[str, Any] | None = None):
        self.code = code
        self.report = report
        super().__init__(code)


def _uuid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def _identifier(value: Any) -> str | None:
    return value if isinstance(value, str) and _IDENTIFIER.fullmatch(value) else None


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _safe_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """只保留受约束元数据；尤其不复制自由错误文本、提示词或扩展payload。"""
    result = {"call_id": _uuid(record.get("call_id")), "turn_id": _uuid(record.get("turn_id"))}
    for key in ("agent_thread_id", "node_name", "provider", "model_name", "error_code"):
        result[key] = _identifier(record.get(key))
    result["call_type"] = record.get("call_type") if record.get("call_type") in _KINDS else None
    result["status"] = record.get("status") if record.get("status") in ("SUCCESS", "FAILED") else None
    for key in ("input_tokens", "output_tokens", "duration_ms"):
        result[key] = _count(record.get(key))
    for key in ("started_at", "finished_at"):
        value = record.get(key)
        result[key] = value if isinstance(value, str) and _TIME.fullmatch(value) else None
    return result


def _write_private_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


class EvidenceCollector:
    """观察真实Web进程的同一sink，并以独立出站账本逐笔验证日志与数据库计数。"""

    def __init__(self, ledger, segment: str):
        if _uuid(segment) is None:
            raise EvidenceError("evidence_invalid_segment")
        self.ledger = ledger
        self.segment = str(uuid.UUID(segment))
        self._sink: AICallLogSink | None = None
        self._original_publish = None
        self._publish_wrapper = None
        self._records: list[dict[str, Any]] = []
        self._errors: set[str] = set()

    def _fail(self, code: str) -> None:
        self._errors.add(code)
        self.ledger.halt(code)

    def attach(self, sink: AICallLogSink, *, app=None) -> None:
        """只能在服务开始调用之前观察真实sink，不能另建空sink证明旧进程日志完整。"""
        if self._sink is not None:
            if sink is self._sink:
                return
            raise EvidenceError("evidence_sink_already_attached")
        if not isinstance(sink, AICallLogSink) or not sink.enabled:
            self._fail("evidence_sink_disabled")
            raise EvidenceError("evidence_sink_disabled")
        if app is not None and getattr(getattr(app, "state", None), "call_log_sink", None) is not sink:
            self._fail("evidence_wrong_web_sink")
            raise EvidenceError("evidence_wrong_web_sink")
        if sink.snapshot()["expected"] != 0:
            self._fail("evidence_attached_after_calls")
            raise EvidenceError("evidence_attached_after_calls")
        self._sink = sink
        self._original_publish = sink.publish

        def publish(record: dict[str, Any]) -> None:
            clean = _safe_record(record)
            self._records.append(clean)
            receipts = {item["call_id"]: item for item in self.ledger.records(segment=self.segment)}
            receipt = receipts.get(clean["call_id"])
            if receipt is None or not receipt.get("entered"):
                self._fail("evidence_unregistered_call")
            elif (receipt.get("kind") != clean["call_type"] or receipt.get("turn_id") != clean["turn_id"]
                    or (receipt.get("node") is not None and receipt["node"] != clean["node_name"])):
                self._fail("evidence_call_metadata_mismatch")
            if clean["call_id"] is None or clean["turn_id"] is None or clean["call_type"] is None or clean["status"] is None:
                self._fail("evidence_invalid_call_metadata")
            # Forward only the same metadata allowlist. Delivery retries remain
            # the original sink's responsibility and retain the original call ID.
            self._original_publish(clean)

        self._publish_wrapper = publish
        sink.publish = publish

    def detach(self) -> None:
        """在日志排空后解除观察；不会关闭或替换应用持有的sink。"""
        if self._sink is not None and self._sink.publish is self._publish_wrapper:
            self._sink.publish = self._original_publish
        self._sink = None
        self._original_publish = None
        self._publish_wrapper = None

    async def checkpoint(self, *, scene: str | None = None, turn_ids: Iterable[str] = (),
                         allow_zero: bool = False, required_types: Iterable[str] = (),
                         min_nodes: Mapping[str, int] | None = None,
                         destination: str | Path | None = None) -> dict[str, Any]:
        """停止新工作后调用；任何缺口都会持久停止后续派发并导出安全失败报告。"""
        if self._sink is None:
            raise EvidenceError("evidence_sink_not_attached")
        required_types = set(required_types)
        min_nodes = dict(min_nodes or {})
        if (not required_types.issubset(_KINDS) or any(_identifier(node) is None or _count(count) is None
                                                       for node, count in min_nodes.items())):
            raise EvidenceError("evidence_invalid_requirements")
        requested_turns = {_uuid(value) for value in turn_ids}
        if None in requested_turns:
            raise EvidenceError("evidence_invalid_turn")
        all_receipts = self.ledger.records(segment=self.segment)
        observed_count = len(self._records)
        before_ledger = [(item["invocation_id"], item.get("entered"), item.get("finished"), item.get("http_attempts"))
                         for item in all_receipts]
        receipts = [item for item in all_receipts if scene is None or item.get("scene") == scene]
        blocked_ids = {item["call_id"] for item in all_receipts
                       if item.get("finished") and item.get("http_attempts") == 0
                       and item.get("error_code") == MONEY_BUDGET_EXHAUSTED}
        all_entered = [item for item in all_receipts if item.get("entered") and item["call_id"] not in blocked_ids]
        entered = [item for item in all_entered if scene is None or item.get("scene") == scene]
        ids = {item["call_id"] for item in entered}
        records = [item for item in self._records if item["call_id"] in ids]
        errors = set(self._errors)
        if not entered and not allow_zero:
            errors.add("evidence_zero_call_not_allowed")
        if any(not item.get("finished") for item in entered):
            errors.add("evidence_adapter_inflight")
        actual_ids = Counter(item["call_id"] for item in records)
        if set(actual_ids) != ids:
            errors.add("evidence_missing_call_log")
        if any(item["call_id"] in blocked_ids for item in self._records):
            errors.add("evidence_unregistered_call")
        if any(count != 1 for count in actual_ids.values()):
            errors.add("evidence_duplicate_call_log")
        observed_types = Counter(item["call_type"] for item in records)
        observed_nodes = Counter(item["node_name"] for item in records)
        if required_types - observed_types.keys():
            errors.add("evidence_required_type_missing")
        if any(observed_nodes[node] < minimum for node, minimum in min_nodes.items()):
            errors.add("evidence_required_node_missing")
        turns = sorted(requested_turns | {item["turn_id"] for item in entered})
        try:
            snapshot = await self._sink.flush(30)
        except Exception:
            snapshot = {"enabled": self._sink.enabled, "reconciled": False}
            errors.add("evidence_log_flush_failed")
        drained = (snapshot.get("reconciled") and all(snapshot.get(key, 0) == 0
                   for key in ("pending", "dropped", "undelivered"))
                   and snapshot.get("expected") == len(self._records))
        if not drained:
            errors.add("evidence_log_not_drained")
        reconciliations = []
        for turn in turns:
            if not drained:
                # The single 30-second drain budget already failed. Do not
                # repeat that wait once per turn and prolong a failed run.
                result = {"turn_id": turn, "reconciled": False}
            else:
                try:
                    result = await self._sink.reconcile_turn(turn, 0)
                except Exception:
                    result = {"turn_id": turn, "reconciled": False}
            expected = sum(item["turn_id"] == turn for item in all_entered)
            if (not result.get("reconciled") or any(result.get(key) != expected
                for key in ("expected", "delivered", "database_count"))):
                errors.add("evidence_database_mismatch")
            reconciliations.append({key: result.get(key) for key in (
                "turn_id", "expected", "delivered", "dropped", "undelivered", "database_count", "reconciled")})
        after_ledger = [(item["invocation_id"], item.get("entered"), item.get("finished"), item.get("http_attempts"))
                        for item in self.ledger.records(segment=self.segment)]
        if before_ledger != after_ledger or observed_count != len(self._records):
            errors.add("evidence_activity_during_checkpoint")
        report = {"schema_version": 1, "segment": self.segment, "scene": scene,
                  "status": "passed" if not errors else "failed", "nonzero_adapter_evidence": bool(entered) and not errors,
                  "zero_call_only": not entered, "expected_invocations": len(entered),
                  "reserved_not_entered": sum(not item.get("entered") for item in receipts),
                  "records": records,
                  "unmatched_records": [item for item in self._records
                                        if item["call_id"] not in {entry["call_id"] for entry in all_entered}],
                  "snapshot": {key: snapshot.get(key) for key in (
                      "enabled", "expected", "delivered", "accepted", "duplicates", "dropped", "undelivered", "failed", "pending", "reconciled")},
                  "turns": reconciliations, "required_types": sorted(required_types), "min_nodes": min_nodes,
                  "errors": sorted(errors)}
        if errors:
            self._fail(sorted(errors)[0])
        if destination is not None:
            try:
                _write_private_json(Path(destination), report)
            except Exception:
                self._fail("evidence_export_failed")
                raise EvidenceError("evidence_export_failed") from None
        if errors:
            raise EvidenceError(sorted(errors)[0], report)
        return report
