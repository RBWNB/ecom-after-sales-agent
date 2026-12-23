"""单轮文档检索与来源核验。"""
from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any

from langchain_core.messages import AIMessage

from after_sales_agent.rag.documents.retrieval import resolve_entities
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
        async def retrieve():
            catalog=await library.authority.catalog()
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
            if live_docs:
                from after_sales_agent.rag.shop_rag import development_answer
                with call_context(node_name="shop_document_search"):
                    result = await library.search(query, catalog, entities, include_context=True)
                if not intended and not result["sources"]:
                    return None, entities
                if not mixed and result["sources"] and catalog.get("capabilities", {}).get("answer"):
                    generated = await development_answer(adapter, library, query, result, entities)
                    if generated:
                        result["answer"], result["sources"] = generated
                    elif not intended:
                        return None, entities
                    else:
                        result["sources"] = []
            else:
                result=await library.search(query,catalog,entities)
            result['status']='budget_limited' if result['omitted'] else 'verified_sources' if result['sources'] else 'no_sources'
            return result,entities
        try:
            result,entities=await asyncio.wait_for(retrieve(),timeout=min(60,remaining_seconds()))
            if result is None: return base
        except Exception:
            # Preserve independent business execution even if knowledge authority/retrieval fails.
            terms=os.getenv('KNOWLEDGE_INTENT_TERMS','资料,说明,材料,规格,参数,政策,保养,材质,成分,洗护,尺寸').split(',')
            if not unified and not events and not any(term and term in query for term in terms): return base
            if not events: events.append(_event('knowledge_search_started',schema=1,round=1,subquery_count=1))
            result={'status':'unavailable','sources':[],'tokens':0};entities={'products':[],'materials':[],'question':''}
        status=result['status'];sources=result['sources'];question=entities.get('question','')
        message=(question if status=='clarification' else '以下是本轮核验到的资料摘录，请查看来源卡。' if sources
                 else '本轮检索暂未完成来源核验。' if status=='unavailable' else '本轮未取得可展示的资料来源，请补充商品编号或问题细节。')
        if result.get("answer"):
            message = result["answer"]
        events.extend([_event('knowledge_search_result',schema=1,round=1,status=status,source_refs=sources,summary='单轮检索完成'),
            _event('knowledge_evidence_result',schema=1,status=status,missing_aspects=['source_context_budget'] if result.get('omitted') else [],summary='已生成回答并复核原文引用' if result.get('answer') else '仅核验资料来源，尚未生成知识结论'),
            _event('assistant_message',content=message,citations=sources)])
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
