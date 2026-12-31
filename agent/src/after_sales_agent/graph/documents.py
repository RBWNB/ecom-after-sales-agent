"""单轮文档检索与来源核验。"""
from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from after_sales_agent.rag.documents.retrieval import resolve_entities, shop_connection
from after_sales_agent.rag.documents.shop_evidence import ERROR, gap_message, retrieval_question, topics
from after_sales_agent.telemetry.shop_timing import current_metrics, measure
from after_sales_agent.telemetry.call_logging import call_context
from after_sales_agent.tools.business_routing import (
    resolve_business_plan,
)
from after_sales_agent.tools.execution import (
    remaining_seconds,
)

from .events import _event, publish_progress
from .state import AgentState
from .turn import (
    _current_turn_messages,
    _planning_query,
)


def build_document_node(adapter, knowledge_retriever, shop_documents):
    async def knowledge_node(state: AgentState, *, library=knowledge_retriever) -> dict[str, Any]:
        query = state.get("knowledge_query") if state.get("intent_version") == 2 else _planning_query(state)
        unified = state.get("intent_version") == 2
        business = None if unified else resolve_business_plan(query)
        mixed = bool(state.get("required_business_tools")) if unified else bool(
            business.required_business_tools or business.user_requested_human)
        base={"knowledge_handled":False,"knowledge_entities":{}}
        events=[]
        live_docs = (library is shop_documents and shop_documents is not None
                     and getattr(getattr(library, "target", None), "development", False) is True)
        # 只有显式启用结构化资料替身的隔离测试才复用生成与复核路径。
        offline_docs = (library is shop_documents and shop_documents is not None
                        and getattr(library, "target", None) is None
                        and getattr(adapter, "provider", None) == "mock"
                        and getattr(adapter, "offline_shop_evidence", False) is True)
        metrics = dict(generation_attempted=False, sent_count=0, truncated=False)
        search_status = None

        async def retrieve():
            nonlocal search_status
            with measure("catalog"):
                catalog = await library.authority.catalog()
            # 澄清后只用本轮回复重新确定商品，保留原问题用于检索。
            entity_query = query
            if 'shop_products' in catalog and (state.get("prior_question") or {}).get("kind") == "knowledge_entity":
                turn = _current_turn_messages(state.get("messages", []))
                if turn and query.startswith("原诉求：") and query.endswith("用户补充：" + str(turn[0].content)):
                    entity_query = str(turn[0].content)
            entities=resolve_entities(entity_query,catalog,state.get("knowledge_entities"))
            intended = unified or entities['intended'] or (shop_documents is not None and library is shop_documents and business.faq_query_required)
            if not intended and not (live_docs and catalog['items'] and not mixed):
                return None,entities
            events.append(_event('knowledge_search_started',schema=1,round=1,subquery_count=1,summary='正在检索已发布资料'))
            if entities['question']: return {'status':'clarification','sources':[],'tokens':0},entities
            # 探测性检索可能回退到普通对话，只有确定走资料路径才提前显示。
            if intended:
                publish_progress(events[-1])
            if live_docs or offline_docs:
                from after_sales_agent.rag.shop_rag import development_answer
                with call_context(node_name="shop_document_search"):
                    search_query = query
                    if not mixed and not entities.get("question") and len(entities["products"]) == 1:
                        recent = [m for m in state.get("messages", []) if isinstance(m, HumanMessage)]
                        if len(recent) >= 2 and recent[-1].content == query:
                            search_query = retrieval_question(query, str(recent[-2].content))
                    result = await library.search(search_query, catalog, entities, include_context=True)
                metrics.update(candidate_count=result.get("candidate_count", len(result["sources"])),
                               context_tokens=result.get("tokens", 0), truncated=result["omitted"])
                search_status = ("sources_found" if result["sources"] else
                                 "budget_limited" if result["omitted"] else "no_sources")
                if not intended and search_status == "no_sources":
                    return None, entities
                missing = topics(query)
                if (not mixed and search_status == "no_sources" and missing != ["所问事项"]
                        and catalog.get("capabilities", {}).get("answer")):
                    return dict(status="no_sources", reason_code="topic_gap", sources=[],
                                missing_aspects=missing, answer=gap_message(query, missing)), entities
                if (not mixed or offline_docs) and result["sources"] and catalog.get("capabilities", {}).get("answer"):
                    generated = await development_answer(adapter, library, query, result, entities, catalog=catalog)
                    if not intended and generated["status"] == "unsupported":
                        return None, entities
                    return generated, entities
                if result["omitted"]:
                    return dict(status="budget_limited", reason_code="context_truncated",
                                sources=[], answer=ERROR), entities
            else:
                result=await library.search(query,catalog,entities)
            result['status']='budget_limited' if result['omitted'] else 'verified_sources' if result['sources'] else 'no_sources'
            return result,entities
        scope = current_metrics.set(metrics if live_docs else None)
        try:
            async with shop_connection(library.authority):
                result,entities=await asyncio.wait_for(retrieve(),timeout=min(60,remaining_seconds()))
            if result is None: return base
        except Exception as error:
            # Preserve independent business execution even if knowledge authority/retrieval fails.
            terms=os.getenv('KNOWLEDGE_INTENT_TERMS','资料,说明,材料,规格,参数,政策,保养,材质,成分,洗护,尺寸').split(',')
            if not unified and not events and not any(term and term in query for term in terms): return base
            if not events: events.append(_event('knowledge_search_started',schema=1,round=1,subquery_count=1))
            reason = ("timeout" if isinstance(error, TimeoutError) else
                      "source_invalidated" if str(error) == "KNOWLEDGE_FINAL_VALIDATION_FAILED" else
                      "final_validation_failed" if search_status else "retrieval_failed")
            result = dict(status="verification_error" if search_status else "unavailable",
                          reason_code=reason, sources=[], answer=ERROR)
            entities = {"products": [], "materials": [], "question": ""}
        finally:
            current_metrics.reset(scope)

        status, sources, question = result["status"], result["sources"], entities.get("question", "")
        message = result.get("answer") or question or (
            "以下是本轮核验到的资料摘录，请查看来源卡。" if sources else
            "我在本次检索范围内暂时没查到能回答这个问题的资料。" if live_docs else
            "本轮未取得可展示的资料来源，请补充商品编号或问题细节。")
        summary = {
            "supported": "已逐项复核原文引用", "partial": "资料仅覆盖部分问题",
            "unsupported": "未找到充分依据", "verification_error": "本次未能完成核验",
            "unavailable": "资料检索未完成", "budget_limited": "资料超出核验范围",
            "clarification": "需要确认查询对象", "no_sources": "没有可展示的资料来源",
        }.get(status, "仅核验资料来源，尚未生成知识结论")
        diagnostic = dict(metrics=metrics, reason_code=result.get("reason_code", status)) if live_docs else {}
        events.extend([
            _event("knowledge_search_result", schema=1, round=1, status=search_status or status,
                   source_refs=sources, summary="单轮检索完成" if status != "unavailable" else summary),
            _event("knowledge_evidence_result", schema=1, status=status, summary=summary,
                   missing_aspects=result.get("missing_aspects", ["source_context_budget"]
                                              if status == "budget_limited" else []), **diagnostic),
            _event("assistant_message", content=message, citations=sources)])
        updates={**base,'knowledge_handled':not mixed,'knowledge_entities':{'products':entities['products'],'materials':entities['materials']},'events':events}
        # Public citations never enter business model context, including mixed messages.
        if unified and mixed:
            updates.update(faq_query_required=False, faq_support_status="not_checked")
        if not mixed:
            updates.update(final_answer=message,messages=[AIMessage(content=message)],task_status='WAITING_USER' if question else 'COMPLETED')
            if question:
                updates['pending_question']={'question_id':str(uuid.uuid4()),'prompt':question,'goal':state.get('task_goal') or query,'kind':'knowledge_entity'}
                events.append(_event('clarification_required',question_id=updates['pending_question']['question_id'],prompt=question,missing_fields=['product_or_material']))
        return updates

    return knowledge_node
