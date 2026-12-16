"""FAQ 召回及证据支持度校验。"""
from __future__ import annotations

from typing import Any

from after_sales_agent.rag.evidence import (
    EvidenceCandidate,
    EvidenceDecision,
    validate_evidence_decision,
)
from after_sales_agent.rag.faq.publication import (
    complete_quality_scope_evidence,
    followup_evidence,
    mark_refund_address_gap,
)
from after_sales_agent.tools.execution import (
    bounded,
)

from .events import _event, publish_progress
from .state import AgentState


def build_faq_nodes(retriever, evidence_graph):
    async def search_faq_node(state: AgentState) -> dict[str, Any]:
        query = state.get("faq_query", "")
        started = _event("search_faq_started", query=query, top_k=3)
        publish_progress(started)
        try:
            candidates = await bounded(retriever.search(query, top_k=3))
            candidate_payloads = [item.model_dump(mode="json") for item in candidates]
            result_event = _event(
                "search_faq_result",
                status="retrieved" if candidates else "empty",
                candidate_count=len(candidates),
                candidates=[
                    {
                        "doc_id": item.doc_id,
                        "title": item.title,
                        "version": item.version,
                        "source": item.source,
                        "distance": round(item.distance, 4),
                    }
                    for item in candidates
                ],
                summary=(
                    f"检索到 {len(candidates)} 条已审核候选 FAQ"
                    if candidates
                    else "没有检索到已审核的 FAQ 候选"
                ),
            )
            return {
                "faq_candidates": candidate_payloads,
                "faq_retrieval_error": "",
                "events": [started, result_event],
            }
        except Exception as exc:
            error_type = type(exc).__name__
            return {
                "faq_candidates": [],
                "faq_retrieval_error": error_type,
                "events": [
                    started,
                    _event(
                        "search_faq_result",
                        status="error",
                        candidate_count=0,
                        candidates=[],
                        error_type=error_type,
                        summary="FAQ 检索暂不可用；不会使用未经检索的政策来源",
                    ),
                ],
            }

    async def evidence_check_node(state: AgentState) -> dict[str, Any]:
        candidates = [
            EvidenceCandidate.model_validate(candidate)
            for candidate in state.get("faq_candidates", [])
        ]
        if state.get("faq_retrieval_error"):
            return {
                "faq_support_status": "verification_error",
                "faq_evidence": [],
                "unsupported_aspects": [],
                "events": [
                    _event(
                        "evidence_check_result",
                        status="verification_error",
                        validated=False,
                        candidate_ids=[],
                        evidence_ids=[],
                        evidence=[],
                        unsupported_aspects=[],
                        summary="FAQ 检索失败，未执行证据放行",
                    )
                ],
            }

        local, has_policy_sources = followup_evidence(state, candidates)
        if local is not None and has_policy_sources and not validate_evidence_decision(local, candidates):
            result = {"status": local.status, "decision": local.model_dump(mode="json")}
        else:
            result = await bounded(evidence_graph.ainvoke(
                {
                    "query": state.get("faq_query", ""),
                    "candidates": [item.model_dump(mode="json") for item in candidates],
                }
            ))
        status = result.get("status", "verification_error")
        decision = result.get("decision") or {}
        evidence_completed = False
        if status in ("supported", "partial", "unsupported"):
            selected = EvidenceDecision.model_validate(decision)
            complete = local if local is not None else selected
            if complete is selected and status == "supported":
                complete = complete_quality_scope_evidence(state, candidates, selected)
                complete = mark_refund_address_gap(state, candidates, complete)
            evidence_completed = complete is not selected and complete.status == "supported"
            status, decision = complete.status, complete.model_dump(mode="json")
        candidate_by_id = {item.doc_id: item for item in candidates}
        verified: list[dict[str, Any]] = []
        if status in ("supported", "partial"):
            for item in decision.get("evidence", []):
                candidate = candidate_by_id.get(str(item.get("doc_id", "")))
                quote = str(item.get("quote", ""))
                if candidate is None or not quote or quote not in candidate.text:
                    continue
                verified.append(
                    {
                        "doc_id": candidate.doc_id,
                        "title": candidate.title,
                        "version": candidate.version,
                        "source": candidate.source,
                        "quote": quote,
                        "content_version": candidate.content_version,
                        "content_hash": candidate.content_hash,
                        "index_fingerprint": candidate.index_fingerprint,
                        "synthetic": candidate.synthetic,
                    }
                )
        if status in ("supported", "partial") and not verified:
            status = "verification_error"

        unsupported = list(decision.get("unsupported_aspects") or [])
        child_events = list(result.get("events") or [])
        if child_events:
            event = dict(child_events[-1])
            event.update(
                {
                    "status": status,
                    "validated": status != "verification_error",
                    "evidence_ids": [item["doc_id"] for item in verified],
                    "evidence_count": len(verified),
                    "evidence": verified,
                    "unsupported_aspects": unsupported,
                    "summary": (
                        "来源已核对当前问法所需的具体原文"
                        if evidence_completed and status == "supported"
                        else "候选来源支持用户询问的政策点"
                        if status == "supported"
                        else "来源提供了直接有用的政策事实，但仍有未覆盖点"
                        if status == "partial"
                        else "候选来源未提供充分依据"
                        if status == "unsupported"
                        else "证据引用校验失败或模型核验不可用；不会按有依据放行"
                    ),
                }
            )
        else:
            event = _event(
                "evidence_check_result",
                status=status,
                validated=status != "verification_error",
                candidate_ids=[item.doc_id for item in candidates],
                evidence_ids=[item["doc_id"] for item in verified],
                evidence=verified,
                unsupported_aspects=unsupported,
                summary="证据核验完成",
            )
        return {
            "faq_support_status": status,
            "faq_evidence": verified,
            "unsupported_aspects": unsupported,
            "events": [event],
        }

    return search_faq_node, evidence_check_node
