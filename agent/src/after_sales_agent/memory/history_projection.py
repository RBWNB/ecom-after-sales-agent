"""Allowlisted public projections; raw checkpoints and tool payloads stay private."""
from __future__ import annotations

import hashlib
from typing import Any, Mapping
import uuid

from after_sales_agent.telemetry.run_metadata import INPUT_LABELS, FALLBACKS, safe_codes
from after_sales_agent.memory.state_contracts import canonical_json


# 写入 SQLite 前只投影已知诊断键，禁止保存外部模型响应、任意错误或提示词。
_SHOP_METRICS = {
    "catalog_ms", "vector_ms", "lexical_ms", "parallel_search_ms", "admission_ms",
    "parents_ms", "search_validation_ms", "final_validation_ms", "vector_count", "lexical_count",
    "fused_count", "candidate_count", "context_tokens", "sent_count",
} | {f"{stage}_{field}" for stage in ("planning", "embedding", "generation")
     for field in ("ms", "calls", "retries", "input_tokens", "output_tokens")}
_SHOP_REASONS = {
    "legacy_empty", "invalid_schema", "invalid_combination", "invalid_claim", "invalid_index",
    "invalid_quote", "conflicting_aspect", "unbound_claim", "incomplete_aspects",
    "insufficient_evidence", "verified", "direct_capacity", "direct_field", "direct_partial", "direct_gap", "topic_gap", "empty_context", "generation_timeout", "generation_failed",
    "incomplete_generation", "invalid_content", "invalid_json", "context_truncated", "source_invalidated",
    "timeout", "final_validation_failed", "retrieval_failed", "no_sources", "clarification", "verified_sources",
}

_DRAFT_KEYS = frozenset({"order_id", "item", "amount", "amount_read_only", "reason", "notes", "rule",
                        "expires_at", "preview_expires_at", "expired"})
_RESULT_KEYS = frozenset({
    "ok", "eligible", "reason", "message", "error", "code", "user_id", "order_id", "status", "item",
    "paid_amount", "amount", "simulated", "refund_id", "ticket_id", "type", "stalled_days",
    "summary", "amount_read_only", "expires_at", "preview_expires_at", "expired",
    "preview_id", "preview_status", "decision_code", "cancelled", "result_kind", "previous_ticket_id", "outcome_unknown",
})
_CITATION_KEYS = frozenset({"doc_id", "title", "version", "source", "quote", "distance",
                            "content_version", "content_hash", "index_fingerprint", "synthetic"})
_EVENT_KEYS: dict[str, frozenset[str]] = {
    "knowledge_answer": frozenset({"schema","content","citations","status"}),
    "knowledge_search_started": frozenset({"schema","round","subquery_count","summary"}),
    "knowledge_search_result": frozenset({"schema","round","status","source_refs","summary"}),
    "knowledge_evidence_result": frozenset({"schema","status","missing_aspects","summary"}),
    "handoff_message": frozenset({"content", "sender_role", "sender_name"}),
    "user_message": frozenset({"content", "message_id"}),
    "assistant_message": frozenset({"content", "message_id", "faq_status", "citations"}),
    "agent_started": frozenset(),
    "route_plan": frozenset({"faq_query_required", "faq_support_status", "business_check_required", "required_business_tools", "reason_codes"}),
    "business_check_planned": frozenset({"faq_query_required", "faq_support_status", "business_check_required", "required_business_tools", "reason_codes"}),
    "business_check_tool_scheduled": frozenset({"tool", "summary"}),
    "business_check_failed": frozenset({"required_business_tools", "failed_tools", "reason_codes", "summary"}),
    "business_check_completed": frozenset({"required_business_tools", "reason_codes", "summary"}),
    "model_step": frozenset({"provider", "model", "tool_calling", "usage", "finish_reason", "action", "proposed_tools"}),
    "tool_start": frozenset({"tool", "summary", "attempt", "call_id"}),
    "tool_result": frozenset({"tool", "ok", "summary", "result", "error_code", "attempt", "call_id", "duration_ms", "dispatched"}),
    "rule_result": frozenset({"rule", "eligible", "summary"}),
    "search_faq_started": frozenset({"query", "top_k"}),
    "search_faq_result": frozenset({"status", "candidate_count", "candidates", "error_type", "summary"}),
    "evidence_check_result": frozenset({"status", "provider", "model", "candidate_ids", "evidence_ids", "evidence_count", "validated", "validation_errors", "evidence", "unsupported_aspects", "summary"}),
    "approval_required": frozenset({"kind", "title", "approval_id", "approval_version", "refund_draft", "editable_fields", "read_only_fields", "expired"}),
    "approval_decision": frozenset({"action", "summary", "approval_id"}),
    "refund_cancelled": frozenset({"summary"}),
    "done": frozenset({"interrupted", "status"}),
    "error": frozenset({"code", "error_code", "summary"}),
    "plan_proposed": frozenset({"plan", "summary"}),
    "plan_created": frozenset({"plan", "goal", "intent", "steps", "corrections", "reason_code", "provider", "model", "summary"}),
    "plan_validated": frozenset({"plan", "goal", "intent", "steps", "corrections", "reason_code", "provider", "model", "summary", "reason_codes"}),
    "plan_rejected": frozenset({"summary", "error_code", "reason_codes"}),
    "plan_adjusted": frozenset({"plan", "goal", "intent", "steps", "corrections", "reason_code", "provider", "model", "summary", "reason_codes"}),
    "retry_scheduled": frozenset({"tool", "step_id", "attempt", "error_code", "summary"}),
    "clarification_required": frozenset({"question_id", "question", "prompt", "missing_fields", "summary"}),
    "tool_retry": frozenset({"tool", "attempt", "summary", "call_id"}),
    "execution_limit": frozenset({"status", "tool", "summary"}),
    "operation_unknown": frozenset({"status", "tool", "summary"}),
    "question_answered": frozenset({"question_id", "summary"}),
    "write_outcome_unknown": frozenset({"operation_id", "tool", "group", "status", "error_code", "summary"}),
    "task_status": frozenset({"status", "summary", "question_id", "question"}),
    "task_started": frozenset({"status", "summary"}),
    "task_completed": frozenset({"status", "summary"}),
    "task_interrupted": frozenset({"status", "summary", "error_code"}),
    "budget_exhausted": frozenset({"status", "summary", "error_code"}),
}
_ENVELOPE = frozenset({"event_id", "id", "type", "timestamp", "thread_id", "task_id", "turn_id", "sequence", "version"})
_SCALAR = (str, int, float, bool, type(None))


def _scalars(value: Any) -> Any:
    if isinstance(value, _SCALAR):
        return value
    if isinstance(value, (tuple, list)):
        return [_scalars(item) for item in value if isinstance(item, _SCALAR)]
    return None


def _pick(source: Mapping[str, Any], names: frozenset[str]) -> dict[str, Any]:
    return {key: _scalars(value) for key, value in source.items() if key in names and isinstance(value, (*_SCALAR, list, tuple))}


def project_citations(values: Any) -> list[dict[str, Any]]:
    if not isinstance(values, (list, tuple)):
        return []
    result=[]
    for item in values:
        if not isinstance(item,Mapping): continue
        keys=_CITATION_KEYS | frozenset({'source_type','document_id','version_id','chunk_id','hash'}) if item.get('source_type') in ('document','faq') else _CITATION_KEYS
        value=_pick(item,keys)
        if item.get('source_type') in ('document','faq') and isinstance(item.get('locator'),Mapping):
            value['locator']={k:v for k,v in item['locator'].items() if k in ('page','paragraph','table','row') and type(v) is int and v>0}
        result.append(value)
    return result


def project_tool_result(value: Mapping[str, Any]) -> dict[str, Any]:
    result = _pick(value, _RESULT_KEYS)
    if value.get("error") == "business_service_error":
        result["message"] = "业务服务调用未能确认结果"
    if isinstance(value.get("draft"), Mapping):
        result["draft"] = _pick(value["draft"], _DRAFT_KEYS)
    if isinstance(value.get("existing_application"), Mapping):
        result["existing_application"] = _pick(value["existing_application"],
            frozenset({"refund_id", "status", "amount", "order_id", "simulated"}))
    return result


def project_approval(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    result = _pick(value, frozenset({"kind", "title", "approval_id", "approval_version", "version", "task_id", "editable_fields", "read_only_fields", "expired", "preview_status", "decision_code"}))
    draft = value.get("refund_draft", value.get("draft", value if _DRAFT_KEYS.intersection(value) else {}))
    if isinstance(draft, Mapping):
        result["refund_draft"] = _pick(draft, _DRAFT_KEYS)
    if value.get("complaint_pending") is True:
        result["complaint_pending"] = True
    return result


def project_task_state(value: Mapping[str, Any] | None) -> dict[str, Any]:
    if not value:
        return {}
    result = _pick(value, frozenset({
        "schema_version", "task_id", "turn_id", "goal", "status", "question_id", "question",
        "missing_fields", "completed_step_ids", "error_code", "summary", "approval_id",
        "prompt",
    }))
    if isinstance(value.get("budget"), Mapping):
        budget = _pick(value["budget"], frozenset({"tool_calls_used", "tool_calls_limit", "replans_used", "replans_limit"}))
        if isinstance(value["budget"].get("step_attempts"), Mapping):
            budget["step_attempts"] = {str(key): count for key, count in value["budget"]["step_attempts"].items() if isinstance(count, int) and count >= 0}
        result["budget"] = budget
    return result


def project_operation(value: Mapping[str, Any]) -> dict[str, Any]:
    return _pick(value, frozenset({"operation_id", "thread_id", "task_id", "tool", "group", "status", "error_code", "created_at", "updated_at"}))


def _project_plan(value: Mapping[str, Any]) -> dict[str, Any]:
    result = _pick(value, frozenset({"goal", "intent", "faq_query_required", "missing_fields", "next_action"}))
    if isinstance(value.get("steps"), list):
        result["steps"] = [_pick(step, frozenset({"step_id", "tool", "name", "depends_on", "status"})) for step in value["steps"] if isinstance(step, Mapping)]
    return result


def project_public_event(event: Mapping[str, Any]) -> dict[str, Any] | None:
    event_type = event.get("type")
    if event_type not in _EVENT_KEYS:
        return None
    result = _pick(event, _ENVELOPE | _EVENT_KEYS[event_type])
    metrics = event.get("metrics")
    if event_type in {"plan_proposed", "plan_validated", "knowledge_evidence_result"} and isinstance(metrics, Mapping):
        result["metrics"] = {k: v for k, v in metrics.items()
                             if (k in _SHOP_METRICS and (v is None or type(v) is int and v >= 0))
                             or (k in {"generation_attempted", "truncated"} and type(v) is bool)}
        reason = event.get("reason_code")
        if event_type == "knowledge_evidence_result" and isinstance(reason, str) and reason in _SHOP_REASONS:
            result["reason_code"] = reason
    if event_type == "tool_result" and event.get("dispatched") is not False and "input_fields" in event:
        result["input_fields"] = safe_codes(event["input_fields"], INPUT_LABELS)
    if event_type == "done" and isinstance(event.get("fallback_codes"), list):
        codes = safe_codes(event["fallback_codes"], FALLBACKS)
        if codes or not event["fallback_codes"]:
            result["fallback_codes"] = codes
    if isinstance(event.get("result"), Mapping) and event_type == "tool_result":
        result["result"] = project_tool_result(event["result"])
    for field in ("citations", "evidence", "candidates", "source_refs"):
        if field in _EVENT_KEYS[event_type] and field in event:
            result[field] = project_citations(event[field])
    if event_type == "approval_required":
        result.update(project_approval(event) or {})
    if "plan" in _EVENT_KEYS[event_type] and isinstance(event.get("plan"), Mapping):
        result["plan"] = _project_plan(event["plan"])
    if "steps" in _EVENT_KEYS[event_type] and isinstance(event.get("steps"), list):
        result["steps"] = [_pick(step, frozenset({"step_id", "tool", "name", "depends_on", "status"})) for step in event["steps"] if isinstance(step, Mapping)]
    if isinstance(event.get("usage"), Mapping) and event_type == "model_step":
        result["usage"] = {key: value for key, value in event["usage"].items() if key in {"input_tokens", "output_tokens", "total_tokens"} and isinstance(value, int)}
    # Legacy error.message may contain raw HTTP/request exceptions.
    if event_type == "error" and not result.get("summary"):
        result["summary"] = "执行中断，请查看当前任务状态"
    return result


def legacy_public_events(thread_id: str, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Project visible legacy text and observable events without replaying a node."""
    events: list[dict[str, Any]] = []
    for index, message in enumerate(snapshot.get("messages") or []):
        if isinstance(message, Mapping):
            kind, content = message.get("type", message.get("role")), message.get("content")
            message_id = message.get("id")
        else:
            kind, content = getattr(message, "type", None), getattr(message, "content", None)
            message_id = getattr(message, "id", None)
        if kind not in {"human", "user", "ai", "assistant"} or not isinstance(content, str) or not content:
            continue
        identity = f"{thread_id}:legacy-message:{index}:{kind}:{content}"
        event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
        event = {"event_id": event_id, "type": "user_message" if kind in {"human", "user"} else "assistant_message", "content": content, "message_id": message_id or event_id, "turn_id": snapshot.get("turn_id")}
        if kind in {"ai", "assistant"}:
            matching = [item for item in snapshot.get("events") or [] if isinstance(item, Mapping) and item.get("type") == "assistant_message" and item.get("content") == content]
            if matching:
                event["citations"] = project_citations(matching[-1].get("citations", []))
                if matching[-1].get("faq_status"):
                    event["faq_status"] = matching[-1]["faq_status"]
        events.append(event)
    for index, event in enumerate(snapshot.get("events") or []):
        if not isinstance(event, Mapping) or event.get("type") in {"user_message", "assistant_message"}:
            continue
        projected = project_public_event(event)
        if projected is None:
            continue
        digest = hashlib.sha256(canonical_json(projected).encode()).hexdigest()
        projected["event_id"] = str(event.get("event_id") or uuid.uuid5(uuid.NAMESPACE_URL, f"{thread_id}:legacy-event:{index}:{digest}"))
        events.append(projected)
    return events
