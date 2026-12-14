from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from after_sales_agent.telemetry.call_logging import call_context
from after_sales_agent.rag.evidence import (
    EvidenceCandidate,
    EvidenceModelAdapter,
    evidence_result_errors,
)


class EvidenceCheckState(TypedDict, total=False):
    query: str
    candidates: list[dict[str, Any]]
    decision: dict[str, Any]
    status: str
    validation_errors: list[str]
    provider: str
    model: str
    usage: dict[str, Any]
    events: list[dict[str, Any]]


def build_evidence_check_graph(adapter: EvidenceModelAdapter):
    async def evidence_check_node(state: EvidenceCheckState) -> dict[str, Any]:
        candidates = [
            EvidenceCandidate.model_validate(candidate)
            for candidate in state.get("candidates", [])
        ]
        if not candidates:
            return {
                "status": "unsupported",
                "decision": {
                    "status": "unsupported",
                    "evidence": [],
                    "unsupported_aspects": [],
                    "clarification_question": None,
                },
                "validation_errors": [],
                "provider": adapter.provider,
                "model": adapter.model,
                "usage": {},
                "events": [
                    {
                        "type": "evidence_check_result",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "status": "unsupported",
                        "provider": adapter.provider,
                        "model": adapter.model,
                        "candidate_ids": [],
                        "evidence_ids": [],
                        "evidence_count": 0,
                        "validated": True,
                        "validation_errors": [],
                        "summary": "没有 FAQ 候选来源，无法支持政策答复",
                    }
                ],
            }
        try:
            with call_context(node_name="evidence_check"):
                result = await adapter.check_evidence(state["query"], candidates)
        except Exception as exc:
            error_type = type(exc).__name__
            return {
                "status": "verification_error",
                "validation_errors": [f"model_call_or_parse_failed:{error_type}"],
                "events": [
                    {
                        "type": "evidence_check_result",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "status": "verification_error",
                        "provider": adapter.provider,
                        "model": adapter.model,
                        "candidate_ids": [candidate.doc_id for candidate in candidates],
                        "summary": "证据核验未能完成；不会按有依据放行",
                    }
                ],
            }

        errors = evidence_result_errors(result, candidates)
        decision = result.decision if not errors else None
        status = decision.status if decision is not None else "verification_error"
        evidence_ids = [item.doc_id for item in decision.evidence] if decision is not None else []
        return {
            "status": status,
            "decision": decision.model_dump(mode="json") if decision is not None else {},
            "validation_errors": errors,
            "provider": result.provider,
            "model": result.model,
            "usage": result.usage,
            "events": [
                {
                    "type": "evidence_check_result",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "status": status,
                    "provider": result.provider,
                    "model": result.model,
                    "candidate_ids": [candidate.doc_id for candidate in candidates],
                    "evidence_ids": evidence_ids,
                    "evidence_count": len(evidence_ids),
                    "validated": not errors,
                    "validation_errors": errors,
                    "summary": (
                        "候选来源支持用户问题"
                        if status == "supported"
                        else "候选来源仅部分支持用户问题"
                        if status == "partial"
                        else "候选来源未提供充分依据"
                        if status == "unsupported"
                        else "证据引用校验失败；不会按有依据放行"
                    ),
                }
            ],
        }

    graph = StateGraph(EvidenceCheckState)
    graph.add_node("evidence_check", evidence_check_node)
    graph.add_edge(START, "evidence_check")
    graph.add_edge("evidence_check", END)
    return graph.compile()
