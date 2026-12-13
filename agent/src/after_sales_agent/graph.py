from __future__ import annotations

import json
import asyncio
import operator
import os
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Overwrite, interrupt

from after_sales_agent.business_routing import (
    REFUND_RECEIPT_ID, asks_logistics_elapsed_days, followup_policy_scope, is_demo_policy_with_current_logistics_lookup, is_direct_fact_lookup,
    is_original_refund_receipt_lookup, requested_ticket_kind, resolve_business_plan,
)
from after_sales_agent.call_logging import call_context
from after_sales_agent.evidence import EvidenceCandidate, EvidenceDecision, validate_evidence_decision
from after_sales_agent.evidence_graph import build_evidence_check_graph
from after_sales_agent.faq_publication import (
    complete_quality_scope_evidence, deterministic_policy_conclusion, followup_evidence,
    followup_policy_response, guard_policy_answer, has_current_ticket_receipt, mark_refund_address_gap, pure_policy_answer,
)
from after_sales_agent import storefront_chat as shop_chat
from after_sales_agent.service_auth import java_client
from after_sales_agent.models import ModelAdapter, TOOLS, system_message
from after_sales_agent.rag import FAQRetriever, create_faq_retriever
from after_sales_agent.knowledge_retrieval import resolve_entities
from after_sales_agent.knowledge_graph import build_knowledge_graph
from after_sales_agent.knowledge_budget import BudgetedModelAdapter, budgeted
from after_sales_agent.knowledge_routing import knowledge_precheck_without_extra_policy
from after_sales_agent.execution import bounded, execute, failure, execution_window, operation_id_for, remaining_seconds, order_lookup_only, storefront_chat
from after_sales_agent.memory import build_model_context, compact, mark_policy_history, safe_value
from after_sales_agent.planning import PlanStep, TaskPlan, deterministic_plan, validate_plan
from after_sales_agent.tool_registry import REGISTRY
from after_sales_agent.ticket_matters import (
    has_unselected_ticket_reference, matter_choice, names_new_matter, needs_context, select_matter,
)


class AgentState(TypedDict, total=False):
    """保存工作流事实和私有审批状态；公开事件与模型输入须另作安全投影。"""
    knowledge_state: dict[str, Any]
    knowledge_query: str
    knowledge_handled: bool
    knowledge_entities: dict[str, Any]
    schema_version: int
    task_id: str
    task_goal: str
    planning_query: str
    task_plan: dict[str, Any]
    planner_adjustments: int
    execution_budget: dict[str, Any]
    memory_summary: dict[str, Any]
    pending_question: dict[str, Any] | None
    private_operations: dict[str, Any]
    task_status: str
    approval_id: str
    messages: Annotated[list[Any], operator.add]
    events: Annotated[list[dict[str, Any]], operator.add]
    user_id: str
    order_id: str
    thread_id: str
    turn_id: str
    tool_call_queue: list[dict[str, Any]]
    faq_query_required: bool
    faq_query: str
    faq_candidates: list[dict[str, Any]]
    faq_retrieval_error: str
    faq_support_status: str
    faq_evidence: list[dict[str, Any]]
    unsupported_aspects: list[str]
    business_check_required: bool
    required_business_tools: list[str]
    business_check_reason_codes: list[str]
    business_check_status: str
    business_facts: dict[str, Any]
    user_requested_human: bool
    pending_approval: bool
    refund_draft: dict[str, Any]
    staff_refund_confirmation: bool
    approval_decision: dict[str, Any]
    final_answer: str
    turn_count: int


def _event(event_type: str, **payload: Any) -> dict[str, Any]:
    return {
        "type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **payload,
    }


def _tool_results(messages: list[Any]) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for message in messages:
        if not isinstance(message, ToolMessage) or not message.name:
            continue
        try:
            results[message.name] = json.loads(str(message.content))
        except json.JSONDecodeError:
            continue
    return results


def _current_turn_messages(messages: list[Any]) -> list[Any]:
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            return messages[index:]
    return messages


def _current_turn_tool_results(messages: list[Any]) -> dict[str, dict[str, Any]]:
    return _tool_results(_current_turn_messages(messages))


def _public_result(result: dict[str, Any]) -> dict[str, Any]:
    """Keep internal pre-approval tokens inside the graph/checkpoint only."""
    redacted = dict(result)
    for key in ("preview_token", "matter_id", "supplement_id", "supplements"):
        redacted.pop(key, None)
    if isinstance(redacted.get("draft"), dict):
        redacted["draft"] = {
            key: value for key, value in redacted["draft"].items() if key != "preview_token"
        }
    return redacted


def _ticket_summary(state: AgentState, order_id: str | None) -> dict[str, Any]:
    results = _current_turn_tool_results(state.get("messages", []))
    order = results.get("query_order", {}) if results.get("query_order", {}).get("ok", True) else {}
    logistics = results.get("query_logistics", {}) if results.get("query_logistics", {}).get("ok", True) else {}
    refund = results.get("refund_preview", {}) if results.get("refund_preview", {}).get("ok", True) else {}
    submitted_refund = results.get("submit_refund", {}) if results.get("submit_refund", {}).get("ok", True) else {}
    # Only current-turn facts about the matter's verified order enter its snapshot.
    if not order_id or order.get("order_id") != order_id:
        order, logistics, refund, submitted_refund = {}, {}, {}, {}
    user_request = next(
        (
            str(message.content)
            for message in reversed(state.get("messages", []))
            if isinstance(message, HumanMessage)
        ),
        "售后问题需要人工跟进",
    )
    if names_new_matter(user_request):
        refund, submitted_refund = {}, {}
    if matter_choice(user_request) and state.get("task_goal"):
        user_request = state["task_goal"]
    completed_actions = []
    if order:
        completed_actions.append("已查询订单")
    if logistics:
        completed_actions.append("已查询物流")
    if refund:
        completed_actions.append("已完成退款规则预检")
    if submitted_refund.get("ok"):
        completed_actions.append("已核对待处理申请" if submitted_refund.get("result_kind") == "already_exists"
                                 else "已提交模拟退款申请")
    if not completed_actions:
        completed_actions.append("已记录用户售后诉求")
    observed = {event.get("tool"): event.get("timestamp") for event in state.get("events", [])
                if event.get("type") == "tool_result" and event.get("ok")}
    fact_values = (
        ("query_order", f"订单 {order.get('order_id')} / {order.get('status')}" if order else ""),
        ("query_logistics", f"物流：{logistics.get('summary')}" if logistics else ""),
        ("refund_preview", f"退款预检：{'符合条件' if refund.get('eligible') else refund.get('reason', '未执行')}" if refund else ""),
        ("submit_refund", _result_summary("submit_refund", submitted_refund) if submitted_refund else ""),
    )
    facts = [{"source": source, "summary": summary[:500], "turn_id": state["turn_id"],
              "obtained_at": observed[source]} for source, summary in fact_values
             if summary and observed.get(source) and state.get("turn_id")]
    failed_checks = [
        label for name, label in (
            ("query_order", "订单查询未完成"),
            ("query_logistics", "物流查询未完成"),
            ("refund_preview", "退款预检未完成"),
        ) if name in results and not results[name].get("ok", True)
    ]
    unresolved = [*failed_checks, "坐席待受理并核查客户诉求；如涉及物流，需继续确认包裹状态"]
    next_action = "联系物流核实包裹位置，并按退款规则继续处理" if logistics else "根据工单事实核实问题并联系用户"
    return {
        "customer_goal": user_request[:500],
        "facts": "；".join(item["summary"] for item in facts) or "尚未取得经核实的订单或物流事实",
        "completed_actions": "；".join(completed_actions),
        "unresolved_issues": "；".join(unresolved),
        "next_action": next_action,
        "context_snapshot": {"schema_version": 2, "facts": facts, "completed_actions": completed_actions,
                             "unresolved_issues": unresolved, "next_action": next_action},
    }


def _operation_key(state: AgentState, action: str) -> str:
    # The graph state's turn ID survives node replay and refund HITL resume.
    # Old checkpoints have no turn_id, so retain their original key semantics.
    turn_id = state.get("turn_id")
    return f"{state['thread_id']}:{turn_id}:{action}" if turn_id else f"{state['thread_id']}:{action}"


def _planning_query(state: AgentState) -> str:
    """Use code-owned current input, including legacy checkpoints, never model goal."""
    return state.get("planning_query") or next((str(item.content) for item in reversed(
        state.get("messages", [])) if isinstance(item, HumanMessage)), "")


def approval_has_pending_complaint(state: AgentState) -> bool:
    """Expose the queued complaint on a refund approval without granting authority."""
    return ("create_ticket" in state.get("required_business_tools", ())
            and requested_ticket_kind(_planning_query(state)) == "投诉")


def _owned_case_operations(state: AgentState, operations):
    """Use Java operations already bound to the active owner, order and thread."""
    expected = {"user_id": state["user_id"], "order_id": state["order_id"], "agent_thread_id": state["thread_id"]}
    return [row for row in operations if all((row.get("payload") or {}).get(k) == v for k, v in expected.items())]


def _original_refund_answer(query: str, operations) -> str:
    if any(row.get("group") == "refund" and row.get("status") in ("IN_FLIGHT", "UNKNOWN") for row in operations):
        return "本会话的退款操作结果尚未确认，请先核查原操作。"
    requested = {value.upper() for value in REFUND_RECEIPT_ID.findall(query)}
    receipts = {}
    for row in operations:
        result = row.get("result") or {}
        identifier, status = result.get("refund_id"), result.get("status")
        if (row.get("tool") == "submit_refund" and row.get("status") == "SUCCEEDED"
                and result.get("ok") is True and result.get("simulated") is True
                and isinstance(identifier, str) and REFUND_RECEIPT_ID.fullmatch(identifier)
                and isinstance(status, str) and status.strip() and (not requested or identifier.upper() in requested)):
            receipts.setdefault(identifier, status)
    if not receipts:
        return "本会话未找到已确认成功的模拟退款申请回执。"
    if len(receipts) != 1:
        return "本会话有多笔模拟退款申请，请提供要回查的原申请编号。"
    identifier, status = next(iter(receipts.items()))
    return f"模拟退款申请原回执。编号 {identifier}，回执所载状态为{status}。"


def _unselected_ticket_question(query: str, state: AgentState, operations) -> str:
    candidates = {}
    for row in operations:
        result = row.get("result") or {}
        if (row.get("tool") == "create_ticket" and row.get("status") == "SUCCEEDED" and result.get("ok") is True
                and all(isinstance(result.get(key), str) and result[key].strip() for key in ("matter_id", "ticket_id"))):
            candidates[result["matter_id"]] = {"matter_id": result["matter_id"], "ticket_id": result["ticket_id"],
                                                   "order_id": state["order_id"]}
    if len(candidates) < 2:
        return ""
    _, prompt = select_matter(query, list(candidates.values()), task_id=state.get("task_id") or state["thread_id"],
                              thread_id=state["thread_id"], has_previous=True)
    return prompt


def build_graph(
    adapter: ModelAdapter,
    checkpointer: Any,
    faq_retriever: FAQRetriever | None = None,
    session_store: Any = None,
    business_client_factory: Any = None,
    knowledge_retriever: Any = None,
    knowledge_answer_enabled: bool | None = None,
    knowledge_multihop_enabled: bool | None = None,
    shop_retriever: Any = None,
    shop_documents: Any = None,
):
    answers = os.getenv('KNOWLEDGE_ANSWER_ENABLED','false')=='true' if knowledge_answer_enabled is None else knowledge_answer_enabled
    hops = os.getenv('KNOWLEDGE_MULTIHOP_ENABLED','false')=='true' if knowledge_multihop_enabled is None else knowledge_multihop_enabled
    from after_sales_agent.knowledge_paid_transport import authorized_model
    if hops and not answers or answers and (knowledge_retriever is None or adapter.provider!='mock' and not authorized_model(adapter)):
        raise ValueError('KNOWLEDGE_MOCK_ANSWER_CONFIGURATION')
    if answers: adapter=BudgetedModelAdapter(adapter)
    java_api = os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080").rstrip("/")
    retriever = faq_retriever or create_faq_retriever()
    evidence_graph = build_evidence_check_graph(adapter)

    async def call_java(path: str, payload: dict[str, Any]) -> dict[str, Any]:
        client_factory = business_client_factory or java_client
        async with client_factory(base_url=java_api, timeout=15) as client:
            response = await client.post(path, json=payload)
            response.raise_for_status()
            return response.json()

    async def memory_node(state: AgentState) -> dict[str, Any]:
        history = mark_policy_history(state.get("messages", []), state.get("events", []),
                                      legacy=True, has_evidence=bool(state.get("faq_evidence")))
        messages, summary = compact(history, state.get("memory_summary"))
        return {"messages": Overwrite(messages), "memory_summary": summary, "schema_version": 2}

    async def knowledge_node(state: AgentState, *, library=knowledge_retriever) -> dict[str, Any]:
        query=_planning_query(state)
        business=resolve_business_plan(query)
        mixed=bool(business.required_business_tools or business.user_requested_human)
        base={"knowledge_handled":False,"knowledge_entities":{}}
        events=[]
        live_docs = (library is shop_documents and shop_documents is not None
                     and getattr(getattr(library, "target", None), "development", False) is True)
        async def retrieve():
            catalog=await library.authority.catalog()
            entities=resolve_entities(query,catalog,state.get("knowledge_entities"))
            intended = entities['intended'] or (shop_documents is not None and library is shop_documents and business.faq_query_required)
            if not intended and not (live_docs and catalog['items'] and not mixed):
                return None,entities
            events.append(_event('knowledge_search_started',schema=1,round=1,subquery_count=1,summary='正在检索已发布资料'))
            if entities['question']: return {'status':'clarification','sources':[],'tokens':0},entities
            if live_docs:
                from after_sales_agent.shop_rag import development_answer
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
            if not events and not any(term and term in query for term in terms): return base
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
        if not mixed:
            updates.update(final_answer=message,messages=[AIMessage(content=message)],task_status='WAITING_USER' if question else 'COMPLETED')
            if question:
                updates['pending_question']={'question_id':str(uuid.uuid4()),'prompt':question,'goal':state.get('task_goal') or query,'kind':'knowledge_entity'}
                events.append(_event('clarification_required',question_id=updates['pending_question']['question_id'],prompt=question,missing_fields=['product_or_material']))
        return updates

    async def propose_plan(state: AgentState, *, adjust=False):
        query = _planning_query(state)
        feedback = None
        adjustments = state.get("planner_adjustments", 0)
        events = []
        while True:
            try:
                planning_messages = list(state.get("messages", []))
                last_human = next((index for index in range(len(planning_messages) - 1, -1, -1)
                                   if isinstance(planning_messages[index], HumanMessage)), None)
                if last_human is not None:
                    planning_messages[last_human] = planning_messages[last_human].model_copy(update={"content": query})
                context = build_model_context(
                    "当前任务目标：" + query + "。本轮工具结果：" + json.dumps(
                        safe_value(_current_turn_tool_results(state.get("messages", []))), ensure_ascii=False),
                    planning_messages, summary=state.get("memory_summary"), tools=REGISTRY.model_tools())
                plan = await bounded(adapter.plan(context, feedback)) if hasattr(adapter, "plan") else deterministic_plan(query)
                if not isinstance(plan, TaskPlan):
                    plan = TaskPlan.model_validate(plan)
                events.append(_event("plan_proposed", plan={"intent": plan.intent,
                    "steps": [{"tool": step.tool} for step in plan.steps]},
                    summary="模型原始工具提议（尚未通过守卫）"))
                plan, corrections = validate_plan(plan, query)
                events.append(_event("plan_adjusted" if adjust or feedback else "plan_created",
                    goal=plan.goal, intent=plan.intent, steps=[{"tool": step.tool} for step in plan.steps],
                    provider=adapter.provider, model=adapter.model,
                    summary="根据执行结果调整受控计划" if adjust else "守卫校验后的执行计划"))
                events.append(_event("plan_validated", corrections=corrections,
                                     summary="代码守卫已核验授权、白名单与依赖"))
                return plan, adjustments, events
            except Exception as error:
                from after_sales_agent.knowledge_paid_transport import stop_paid_model
                stop_paid_model(adapter,'C112_PLAN_GUARD_FAILED')
                if adjustments >= 1 or remaining_seconds() <= 0:
                    plan = TaskPlan(goal=query[:500], intent="clarify", question="当前无法可靠规划这次操作，请稍后重新描述诉求。")
                    events.append(_event("plan_validated", reason_code="plan_unavailable", summary="计划未通过校验，未执行新操作"))
                    return plan, adjustments, events
                adjustments += 1
                feedback = type(error).__name__

    def chat_event(result, action, proposals):
        if result is None:
            return _event("plan_validated", reason_code="model_unavailable", summary="模型暂不可用，使用本地答复")
        return _event("model_step", provider=result.provider, model=result.model,
                      tool_calling=result.capabilities.tool_calling, usage=result.usage,
                      finish_reason=result.finish_reason, proposed_tools=list(proposals), action=action)

    async def store_chat_node(state: AgentState):
        query = _planning_query(state)
        greeting = shop_chat.GREETING.fullmatch(query.strip())
        tools = [] if greeting else shop_chat.READ_TOOLS
        result = await shop_chat.invoke_chat(adapter, state, shop_chat.SELECT, tools)
        proposals = shop_chat.read_proposals(result, tools)
        event = chat_event(result, "选择本单查询" if tools else "回应问候", proposals)
        required = REGISTRY.expand(list(dict.fromkeys([*shop_chat.required_reads(query), *proposals])))
        if required:
            # 只传递经白名单筛选的工具名与调用 ID，参数由执行器按当前会话构建。
            return {"required_business_tools": required, "business_check_required": True,
                    "business_check_status": "pending", "planner_adjustments": 1,
                    "task_plan": {"store_reads": proposals}, "tool_call_queue": [],
                    "pending_question": None, "final_answer": "",
                    "events": [event, _event("route_plan", required_business_tools=required,
                                            business_check_required=True, faq_query_required=False)]}
        text = shop_chat.safe_text(result)
        if not text or shop_chat.CLAIM.search(text) or not greeting and not text.endswith(("？", "?")):
            text = "你好呀，有什么我能帮忙的？" if greeting else "方便说说这笔订单遇到了什么问题吗？"
        return {"messages": [AIMessage(content=text)], "final_answer": text, "task_status": "COMPLETED",
                "pending_question": None, "events": [event, _event("assistant_message", content=text, citations=[])]}

    async def route_plan_node(state: AgentState) -> dict[str, Any]:
        query = _planning_query(state)
        route = resolve_business_plan(query)
        turn = _current_turn_messages(state.get("messages", []))
        current = (turn and isinstance(turn[0], HumanMessage) and turn[0].content == query
                   and not state.get("pending_question") and not state.get("pending_approval")
                   and not state.get("refund_draft") and not state.get("approval_decision"))
        uncertain = (state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")
                     or any(op.get("status") in ("IN_FLIGHT", "UNKNOWN")
                            for op in state.get("private_operations", {}).values()))
        receipt_query = current and is_original_refund_receipt_lookup(query)
        ticket_kind = (requested_ticket_kind(query) if current and not uncertain and not route.faq_query_required
                       and "refund_preview" not in route.required_business_tools and has_unselected_ticket_reference(query) else None)
        answer = ticket_question = ""
        if receipt_query or ticket_kind:
            saved = (await session_store.list_operations(state["thread_id"]) if session_store is not None
                     else state.get("private_operations", {}).values())
            owned = _owned_case_operations(state, saved)
            if receipt_query:
                answer = _original_refund_answer(query, owned)
            elif not any(op.get("status") in ("IN_FLIGHT", "UNKNOWN") for op in owned):
                ticket_question = _unselected_ticket_question(query, state, owned)
        mixed_read = current and not uncertain and is_demo_policy_with_current_logistics_lookup(query, state["order_id"])
        elapsed_lookup = (current and state.get("order_id") and asks_logistics_elapsed_days(query)
                          and not route.faq_query_required and not route.user_requested_human
                          and set(route.required_business_tools) <= {"query_order", "query_logistics"})
        local_route = mixed_read or elapsed_lookup or followup_policy_scope(query) or (
            is_direct_fact_lookup(query) and not route.faq_query_required and route.business_check_required
        )
        explicit_handoff = (os.getenv("AFTER_SALES_AUTH_MODE") == "sa-token" and route.user_requested_human and query.strip().rstrip("。！!") in {
            "人工协助", "请求人工协助", "转人工", "请转人工", "我要投诉", "帮我投诉", "我要投诉并转人工",
        })
        if storefront_chat.get():
            # 店铺资料由独立检索节点处理，本分支只规划本单业务。
            plan, corrections = validate_plan(deterministic_plan(query), query)
            plan.needs_faq = False
            adjustments = 0
            plan_events = [_event("plan_validated", corrections=corrections, summary="核对本单业务请求与工具权限")]
        elif answer or ticket_question or current and (local_route or explicit_handoff) and not uncertain:
            if answer or ticket_question:
                plan = TaskPlan(goal=query[:500], intent="clarify" if ticket_question else "general",
                                question=ticket_question or None)
                corrections = []
            else:
                local_plan = deterministic_plan(query)
                if elapsed_lookup or mixed_read:
                    local_plan.intent = "logistics"
                if mixed_read:
                    local_plan.needs_faq = True
                plan, corrections = validate_plan(local_plan, query)
            adjustments = 0
            plan_events = [
                _event("plan_created", goal=plan.goal, intent=plan.intent,
                       steps=[{"tool": step.tool} for step in plan.steps], provider="local",
                       summary="按明确的人工请求生成受控计划" if explicit_handoff else "按已识别的只读诉求生成受控计划"),
                _event("plan_validated", corrections=corrections, summary="代码守卫已核验授权、白名单与依赖"),
            ]
        else:
            plan, adjustments, plan_events = await propose_plan(state)
        if knowledge_precheck_without_extra_policy(query,state.get('knowledge_state') or {},plan,route):
            # C111: no added policy question; Java and HITL still execute the same validated business steps.
            plan.needs_faq=False
            plan_events.append(_event('plan_validated',corrections=['knowledge_precheck_without_extra_policy'],summary='知识分支已核验，明确预检由Java处理'))
        required_tools = [step.tool for step in plan.steps]
        payload = {"faq_query_required": plan.needs_faq,
            "faq_support_status": "pending" if plan.needs_faq else "not_checked",
            "business_check_required": bool(required_tools), "required_business_tools": required_tools,
            "reason_codes": (["current_logistics_fact"] if mixed_read
                             else list(route.business_check_reason_codes))}
        updates = {"task_plan": plan.model_dump(), "planner_adjustments": adjustments,
            "faq_query_required": plan.needs_faq, "faq_query": query,
            "faq_candidates": [], "faq_retrieval_error": "", "faq_evidence": [], "unsupported_aspects": [],
            "faq_support_status": payload["faq_support_status"], "business_check_required": bool(required_tools),
            "required_business_tools": required_tools, "business_check_reason_codes": payload["reason_codes"],
            "business_check_status": "pending" if required_tools else "not_required", "business_facts": {},
            "user_requested_human": route.user_requested_human, "tool_call_queue": [], "pending_question": None,
            "events": [*plan_events, _event("route_plan", **payload), _event("business_check_planned", **payload)]}
        if plan.question:
            question = {"question_id": str(uuid.uuid4()), "prompt": plan.question, "goal": state.get("task_goal") or plan.goal,
                        "kind": "human_authorization" if "human_authorization" in plan.missing_fields else "clarification"}
            if ticket_question:
                question.update(kind="ticket_matter", ticket_kind=ticket_kind)
            updates.update(pending_question=question, task_status="WAITING_USER", final_answer=plan.question,
                           messages=[AIMessage(content=plan.question)])
            updates["events"] += [_event("clarification_required", **question),
                                  _event("assistant_message", content=plan.question, citations=[])]
        elif answer:
            updates.update(final_answer=answer, messages=[AIMessage(content=answer)])
            updates["events"].append(_event("assistant_message", content=answer, citations=[]))
        return updates

    async def replan_node(state: AgentState) -> dict[str, Any]:
        plan, adjustments, events = await propose_plan({**state, "planner_adjustments": 1}, adjust=True)
        completed = _current_turn_tool_results(state.get("messages", []))
        original = list(state.get("required_business_tools", []))
        combined = plan.model_copy(update={"steps": [
            *[step for step in plan.steps],
            *[PlanStep(tool=name)
              for name in original if name not in {s.tool for s in plan.steps}]]})
        combined, _ = validate_plan(combined, _planning_query(state))
        required = [step.tool for step in combined.steps]
        if plan.question:
            question = {"question_id": str(uuid.uuid4()), "prompt": plan.question,
                        "goal": state.get("task_goal") or plan.goal,
                        "kind": "human_authorization" if "human_authorization" in plan.missing_fields else "clarification"}
            return {"task_plan": plan.model_dump(), "planner_adjustments": max(1, adjustments),
                    "pending_question": question, "task_status": "WAITING_USER", "tool_call_queue": [],
                    "messages": [AIMessage(content=plan.question)], "final_answer": plan.question,
                    "events": [*events, _event("clarification_required", **question),
                               _event("assistant_message", content=plan.question, citations=[])]}
        return {"task_plan": plan.model_dump(), "planner_adjustments": max(1, adjustments),
                "required_business_tools": required, "tool_call_queue": [], "events": events,
                "business_check_status": "failed" if any(not value.get("ok", True) for value in completed.values()) else "pending"}

    async def search_faq_node(state: AgentState) -> dict[str, Any]:
        query = state.get("faq_query", "")
        started = _event("search_faq_started", query=query, top_k=3)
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

    async def agent_node(state: AgentState) -> dict[str, Any]:
        current_results = _current_turn_tool_results(state.get("messages", []))
        ticket = current_results.get("create_ticket", {})
        ticket_success = (ticket.get("ok") is True and isinstance(ticket.get("ticket_id"), str)
                          and bool(ticket["ticket_id"].strip()))
        if (any(result.get("outcome_unknown") for result in current_results.values())
                or (ticket_success and not has_current_ticket_receipt(state))):
            content = "该操作结果尚未确认，需要核查；不会自动重复提交。"
            return {"messages": [AIMessage(content=content)], "final_answer": content,
                    "task_status": "WRITE_OUTCOME_UNKNOWN", "tool_call_queue": [],
                    "events": [_event("assistant_message", content=content, citations=[])]}
        turn_count = state.get("turn_count", 0) + 1
        if turn_count > 12:
            content = "本轮处理步骤达到安全上限，请转人工坐席继续处理。"
            return {
                "messages": [AIMessage(content=content)],
                "tool_call_queue": [],
                "final_answer": content,
                "turn_count": turn_count,
                "events": [
                    _event(
                        "assistant_message",
                        content=content,
                        faq_status=state.get("faq_support_status", "not_checked"),
                        citations=state.get("faq_evidence", []),
                    )
                ],
            }

        current_status = state.get("business_check_status", "not_required")
        faq_status = state.get("faq_support_status", "not_checked")
        citations = state.get("faq_evidence", [])
        if (storefront_chat.get() and current_status == "completed"
                and "store_reads" in state.get("task_plan", {})):
            fallback = _direct_fact_answer(state.get("order_id"), current_results)
            events = []
            if fallback:
                result = await shop_chat.invoke_chat(adapter, state, shop_chat.REPLY, [], facts=current_results)
                events.append(chat_event(result, "根据本轮查询生成答复", []))
                content = shop_chat.format_receipt(shop_chat.safe_text(result), current_results, "")
                if not content:
                    content = shop_chat.format_receipt("{结果}", current_results, fallback)
                    events.append(_event("plan_validated", reason_code="verified_summary",
                                         summary="使用核验后的查询摘要"))
            else:
                content = "这次没能核对完整的订单信息，请稍后再试。"
            reply = _event("assistant_message", content=content, citations=[])
            if fallback and "query_logistics" not in current_results:
                order = current_results["query_order"]
                reply["order_receipt"] = {
                    "order_id": order["order_id"], "item_name": order["item"], "order_status": order["status"],
                    "paid_at": order["paid_at"], "amount": f"{order['paid_amount']:.2f}",
                }
            return {"messages": [AIMessage(content=content)], "final_answer": content,
                    "task_status": "COMPLETED", "events": [*events, reply]}
        conclusion = followup_policy_response(state, citations, faq_status)
        if not conclusion and current_status == "not_required":
            conclusion = (deterministic_policy_conclusion(state, citations, faq_status)
                          or pure_policy_answer(state, citations, faq_status))
        if (current_status == "completed" and not state.get("faq_query_required")
                and asks_logistics_elapsed_days(_planning_query(state))):
            logistics = current_results.get("query_logistics", {})
            days = logistics.get("stalled_days")
            order = current_results.get("query_order", {})
            if (order.get("ok") is True and order.get("order_id") == state.get("order_id")
                    and logistics.get("ok") is True and logistics.get("order_id") == state.get("order_id")
                    and type(days) is int and days >= 0 and logistics.get("status")):
                conclusion = (f"物流状态为{logistics['status']}。从末次物流事件起已过 {days} 个完整日。"
                              "这项天数从末次物流更新起算，不能登记为从付款起经过的天数。")
        if (not conclusion and current_status == "completed" and not state.get("faq_query_required")
                and not state.get("tool_call_queue") and not state.get("pending_approval")
                and is_direct_fact_lookup(_planning_query(state))):
            conclusion = _direct_fact_answer(state.get("order_id"), current_results)
        if conclusion:
            # scoped_node still performs Java's final source admission before
            # either the answer or the corresponding history can be published.
            return {"messages": [AIMessage(content=conclusion)], "final_answer": conclusion,
                    "tool_call_queue": [], "turn_count": turn_count,
                    "events": [_event("assistant_message", content=conclusion, faq_status=faq_status,
                                      citations=citations)]}
        if (current_status == "completed" and not state.get("tool_call_queue")
                and not state.get("pending_approval") and (has_current_ticket_receipt(state)
                    or any(name in current_results for name in ("submit_refund", "cancel_refund"))
                    or current_results.get("refund_preview", {}).get("decision_code") == "ALREADY_HAS_PENDING")):
            # The ticket already exists. Its receipt needs no model-generated
            # customer entry point, service deadline or future-action promise.
            content = deterministic_answer(state)
            return {"messages": [AIMessage(content=content)], "final_answer": content,
                    "tool_call_queue": [], "turn_count": turn_count,
                    "events": [_event("assistant_message", content=content,
                        faq_status=state.get("faq_support_status", "not_checked"),
                        citations=state.get("faq_evidence", []))]}
        completed_tools = set(current_results)
        allowed_names = (
            set(state.get("required_business_tools", [])) - completed_tools
            if current_status == "pending"
            else set()
        )
        allowed_tools = [
            tool
            for tool in TOOLS
            if tool.get("function", {}).get("name") in allowed_names
        ]
        route_metadata = {
            "faq_query_required": state.get("faq_query_required", False),
            "faq_support_status": state.get("faq_support_status", "not_checked"),
            "business_check_required": state.get("business_check_required", False),
            "required_business_tools": state.get("required_business_tools", []),
            "business_check_status": current_status,
            "business_facts": state.get("business_facts", {}),
            "faq_evidence": state.get("faq_evidence", []),
            "unsupported_aspects": state.get("unsupported_aspects", []),
        }
        try:
            model_messages = build_model_context(
                system_message(state["user_id"], state["order_id"], safe_value(route_metadata)),
                state.get("messages", []), summary=state.get("memory_summary"),
                private_secrets=(str(state.get("refund_draft", {}).get("preview_token", "")),), tools=allowed_tools)
            result = await bounded(adapter.invoke(model_messages, allowed_tools))
        except Exception:
            content = deterministic_answer(state)
            return {"messages": [AIMessage(content=content)], "final_answer": content, "tool_call_queue": [],
                    "events": [_event("assistant_message", content=content, citations=state.get("faq_evidence", []),
                                      faq_status=state.get("faq_support_status", "not_checked"))]}
        allowed_proposals: dict[str, dict[str, Any]] = {}
        for call in result.message.tool_calls:
            if call.get("name") not in allowed_names or call.get("name") in allowed_proposals:
                continue
            allowed_proposals[call["name"]] = {
                "name": call["name"],
                "args": call.get("args", {}),
                "id": call.get("id") or f"model-{uuid.uuid4().hex}",
            }
        if current_status == "pending":
            # The model may suggest tool arguments, but it cannot omit a required
            # Java check or change the dependency order chosen by application code.
            tool_calls = []
            for name in state.get("required_business_tools", []):
                if name in completed_tools:
                    continue
                tool_calls.append(
                    allowed_proposals.get(name)
                    or {"name": name, "args": {}, "id": f"guard-{uuid.uuid4().hex}"}
                )
            message = AIMessage(
                content="",
                tool_calls=[
                    {"name": call["name"], "args": call["args"], "id": call["id"], "type": "tool_call"}
                    for call in tool_calls
                ],
            )
            answer_content = ""
        else:
            # Tools are unavailable to the answer node after the application-side
            # gate has completed. The gate already executed all authorized tools.
            tool_calls = []
            answer_content = str(result.message.content or "")
            message = AIMessage(content=answer_content)
        capabilities = result.capabilities
        model_event = _event(
            "model_step",
            provider=result.provider,
            model=result.model,
            tool_calling=capabilities.tool_calling,
            usage=result.usage,
            finish_reason=result.finish_reason,
            action="提出必需工具计划" if tool_calls else "生成答复",
            proposed_tools=[call["name"] for call in allowed_proposals.values()],
        )
        return {
            "messages": [message],
            "tool_call_queue": tool_calls,
            "final_answer": answer_content,
            "turn_count": turn_count,
            "events": [model_event]
            + (
                [
                    _event(
                        "assistant_message",
                        content=answer_content,
                        faq_status=state.get("faq_support_status", "not_checked"),
                        citations=state.get("faq_evidence", []),
                    )
                ]
                if answer_content
                else []
            ),
        }

    async def business_guard_node(state: AgentState) -> dict[str, Any]:
        if state.get("task_status") == "WRITE_OUTCOME_UNKNOWN":
            return {"business_check_status": "not_required", "tool_call_queue": []}
        required = list(state.get("required_business_tools", []))
        if not required:
            return {"business_check_status": "not_required"}

        results = _current_turn_tool_results(state.get("messages", []))
        if any(result.get("outcome_unknown") for result in results.values()):
            return {"business_check_status": "failed", "business_facts": results, "tool_call_queue": []}
        query = state.get("planning_query") or next((str(item.content) for item in reversed(
            state.get("messages", [])) if isinstance(item, HumanMessage)), "")
        conditional_human = re.search(r"(?:查不到|查不了|查询失败|查询不成功).{0,8}(?:转人工|人工客服|创建工单|提交工单)", query)
        reads = [name for name in required if REGISTRY.get(name).effect.value == "read"]
        human_not_triggered = ("create_ticket" in required and conditional_human and reads
                               and all(name in results and results[name].get("ok", True) for name in reads))
        if human_not_triggered:
            required.remove("create_ticket")
        failed_tools = [
            name for name in required if name in results and not results[name].get("ok", True)
        ]
        human_ticket_pending = (
            state.get("user_requested_human", False)
            and "create_ticket" in required
            and "create_ticket" not in results
        )
        if failed_tools and not human_ticket_pending:
            return {
                "business_check_status": "failed",
                "business_facts": {name: _public_result(results[name]) for name in required if name in results},
                "tool_call_queue": [],
                "events": [
                    _event(
                        "business_check_failed",
                        required_business_tools=required,
                        failed_tools=failed_tools,
                        reason_codes=state.get("business_check_reason_codes", []),
                    )
                ],
            }

        missing = [name for name in required if name not in results]
        if missing:
            queue = list(state.get("tool_call_queue", []))
            queued_names = {call.get("name") for call in queue}
            missing_queued = [name for name in missing if name in queued_names]
            if queue and missing_queued:
                # agent_node creates the complete ordered batch. Do not reorder it
                # here: all tool_call IDs belong to one valid assistant message.
                return {"business_check_status": "pending"}
            next_name = missing[0]
            proposed = state.get("task_plan", {}).get("store_reads", {})
            call = {
                "name": next_name,
                "args": next((step.get("args", {}) for step in state.get("task_plan", {}).get("steps", [])
                              if step.get("tool") == next_name), {}),
                "id": proposed.get(next_name) or f"guard-{uuid.uuid4().hex}",
            }
            ai_call = AIMessage(
                content="",
                tool_calls=[
                    {"name": next_name, "args": {}, "id": call["id"], "type": "tool_call"}
                ],
            )
            remaining_queue = [item for item in queue if item.get("name") not in missing]
            return {
                "messages": [ai_call],
                "tool_call_queue": [call, *remaining_queue],
                "business_check_status": "pending",
                "events": [
                    _event(
                        "business_check_tool_scheduled",
                        tool=next_name,
                        summary=(f"模型提出查询 {next_name}" if next_name in proposed
                                 else f"代码侧守卫补齐必需工具 {next_name}"),
                    )
                ],
            }

        return {
            "required_business_tools": required,
            "business_check_status": "completed",
            "business_facts": {name: _public_result(results[name]) for name in required},
            "events": [
                *([_event("plan_validated", reason_code="human_condition_not_triggered",
                          summary="查询已成功，未触发仅在查询失败时建单的条件")] if human_not_triggered else []),
                _event(
                    "business_check_completed",
                    required_business_tools=required,
                    reason_codes=state.get("business_check_reason_codes", []),
                )
            ],
        }

    async def business_check_failure_node(state: AgentState) -> dict[str, Any]:
        if any(result.get("outcome_unknown") for result in state.get("business_facts", {}).values()):
            content = "该操作结果尚未确认，需要核查；不会自动重复提交。"
            return {"messages": [AIMessage(content=content)], "final_answer": content,
                    "task_status": "WRITE_OUTCOME_UNKNOWN", "events": [_event("assistant_message", content=content, citations=[])]}
        failed_tools = [
            name
            for name in state.get("required_business_tools", [])
            if name not in state.get("business_facts", {})
            or not state.get("business_facts", {}).get(name, {}).get("ok", True)
        ]
        faq_status = state.get("faq_support_status", "not_checked")
        citations = state.get("faq_evidence", [])
        content = ""
        if faq_status in ("supported", "partial") and citations:
            content = "依据当前虚构演示政策：" + "；".join(
                f"《{item['title']}》：“{item['quote']}”" for item in citations
            )
            if faq_status == "partial" and state.get("unsupported_aspects"):
                content += "来源未说明：" + "、".join(state["unsupported_aspects"]) + "。"
            content += " "
        elif faq_status == "unsupported":
            content = "已审核的演示政策知识库没有提供足以回答该问题的直接依据，我不能补充未经核实的规则。"
        elif faq_status == "verification_error":
            content = "当前无法完成 FAQ 来源检索或证据核验，因此我不能确认相关政策细节。"

        ticket = state.get("business_facts", {}).get("create_ticket", {})
        if ticket.get("ok") and ticket.get("ticket_id"):
            content += (
                _result_summary("create_ticket", ticket)
                + "当前订单、物流或退款核验未能完成，坐席需继续核实。"
            )
        elif "create_ticket" in failed_tools:
            content += "人工工单暂时未能提交成功，因此没有生成工单编号。你可以稍后重试，或使用人工客服入口继续处理。"
        else:
            content += "当前订单、物流或退款核验未能从业务系统成功完成，因此我不能给出本订单的个案结论。你可以稍后重试；如需人工协助，请明确选择转人工。"
        return {
            "messages": [AIMessage(content=content)],
            "final_answer": content,
            "events": [
                _event(
                    "assistant_message",
                    content=content,
                    faq_status=state.get("faq_support_status", "not_checked"),
                    citations=state.get("faq_evidence", []),
                )
            ],
        }

    async def tools_node(state: AgentState) -> dict[str, Any]:
        queue = list(state.get("tool_call_queue", []))
        if not queue:
            return {"tool_call_queue": []}
        call = queue.pop(0)
        name = call["name"]
        args = dict(call.get("args") or {})
        # The authenticated demo context is authoritative; model arguments cannot switch identity/order.
        args["user_id"] = state["user_id"]
        args["order_id"] = state["order_id"]
        args["agent_thread_id"] = state["thread_id"]
        event_list = [_event("tool_start", tool=name, summary=f"正在执行 {name}")]

        execution_updates: dict[str, Any] = {}
        registered_names = {item["function"]["name"] for item in REGISTRY.model_tools()}
        if name not in registered_names or name not in state.get("required_business_tools", []):
            result = {"ok": False, "error": "tool_not_registered", "message": "该工具未注册"}
        else:
            if name == "create_ticket":
                current = _current_turn_tool_results(state.get("messages", []))
                order = current.get("query_order", {})
                verified_order = order.get("order_id") if order.get("ok") and order.get("order_id") == state["order_id"] else None
                args["order_id"] = verified_order
                ticket_kind = requested_ticket_kind(_planning_query(state))
                prior_ticket = _tool_results(state.get("messages", [])).get("create_ticket", {})
                has_previous = bool(prior_ticket.get("ticket_id")) or any(
                    item.get("tool") == "create_ticket" and item.get("status") == "SUCCEEDED"
                    for item in state.get("private_operations", {}).values())
                current_text = next((str(item.content) for item in reversed(state.get("messages", []))
                                     if isinstance(item, HumanMessage)), "")
                context = {"ok": True, "matters": []}
                if ticket_kind and needs_context(current_text, has_previous):
                    context, execution_updates, retry_events = await execute(
                        REGISTRY.get("ticket_context"), {"user_id": state["user_id"],
                        "agent_thread_id": state["thread_id"]}, state=state, call=call_java, store=session_store)
                    event_list.extend(_event(item.pop("type"), **item) for item in retry_events)
                if not ticket_kind:
                    result = failure("human_request_not_authorized")
                elif not context.get("ok"):
                    result = {"ok": False, "error": "ticket_context_unavailable", "message": "暂时无法核对已有工单，请稍后重试。"}
                else:
                    selection, prompt = select_matter(current_text, context["matters"],
                        task_id=state.get("task_id") or state.get("turn_id") or state["thread_id"],
                        thread_id=state["thread_id"], has_previous=has_previous)
                    if selection is None:
                        question = {"question_id": str(uuid.uuid4()), "prompt": prompt,
                                    "goal": _planning_query(state), "kind": "ticket_matter",
                                    "ticket_kind": ticket_kind}
                        return {**execution_updates, "pending_question": question, "task_status": "WAITING_USER",
                                "tool_call_queue": [], "final_answer": prompt,
                                "messages": [ToolMessage(content=json.dumps({"ok": False, "error": "matter_clarification"}),
                                                         tool_call_id=call["id"], name=name), AIMessage(content=prompt)],
                                "events": [*event_list, _event("clarification_required", **question),
                                           _event("assistant_message", content=prompt, citations=[])]}
                    args.update(selection)
                    args.update(_ticket_summary(state, args.get("order_id")))
                    refund = _current_turn_tool_results(state.get("messages", [])).get("submit_refund", {})
                    if (refund.get("ok") is True and refund.get("refund_id") and refund.get("order_id") == args.get("order_id")
                            and not names_new_matter(args.get("customer_goal", ""))):
                        args["refund_id"] = refund["refund_id"]
                    args["issue_type"] = ticket_kind
                    args["turn_id"] = state.get("turn_id")
                    args["idempotency_key"] = _operation_key(state, "ticket")
                    result, write_updates, retry_events = await execute(
                        REGISTRY.get(name), args, state={**state, **execution_updates}, call=call_java, store=session_store)
                    execution_updates.update(write_updates)
                    event_list.extend(_event(item.pop("type"), **item) for item in retry_events)
            else:
                if name == "refund_preview":
                    args["reason"] = str((call.get("args") or {}).get("reason", "物流长时间未更新"))[:60]
                    args["notes"] = str((call.get("args") or {}).get("notes", ""))[:200]
                result, execution_updates, retry_events = await execute(
                    REGISTRY.get(name), args, state=state, call=call_java, store=session_store)
                event_list.extend(_event(item.pop("type"), **item) for item in retry_events)

        tool_message = ToolMessage(
            content=json.dumps(_public_result(result), ensure_ascii=False),
            tool_call_id=call["id"],
            name=name,
        )
        event_list.append(
            _event(
                "tool_result",
                tool=name,
                ok=result.get("ok", True),
                summary=_result_summary(name, result),
                result=_public_result(result),
                **({"event_id": f"operation:{operation_id_for(state, name)}:confirmed"}
                   if name == "create_ticket" and result.get("ok") else {}),
            )
        )
        update: dict[str, Any] = {
            **execution_updates,
            "messages": [tool_message],
            "tool_call_queue": queue,
            "events": event_list,
        }
        if name == "refund_preview":
            event_list.append(
                _event(
                    "rule_result",
                    rule="退款资格预检",
                    eligible=bool(result.get("eligible")),
                    summary=result.get("reason", "Java 业务规则已返回校验结果"),
                )
            )
            update["events"] = event_list
            if result.get("eligible"):
                update["refund_draft"] = result.get("draft", {})
                update["pending_approval"] = True
        return update

    async def approval_node(state: AgentState) -> dict[str, Any]:
        draft = state.get("refund_draft", {})
        user_draft = {key: value for key, value in draft.items() if key != "preview_token"}
        approval_id = state.get("approval_id") or "approval-" + _operation_key(state, "refund")
        if session_store:
            session = await session_store.get_session(state["thread_id"])
            existing = session.get("pending_approval")
            if existing and state.get("schema_version", 1) < 2:
                approval_id = existing["approval_id"]
            else:
                bound = await session_store.bind_approval(state["thread_id"],
                    binding_key=_operation_key(state, "refund"), draft=draft)
                approval_id = bound["approval_id"]
        decision = interrupt(
            {
                "approval_id": approval_id,
                "kind": "refund_confirmation",
                "title": "请确认退款申请",
                "refund_draft": user_draft,
                "complaint_pending": approval_has_pending_complaint(state),
                "editable_fields": ["reason", "notes"],
                "read_only_fields": ["amount"],
            }
        )
        return {
            "approval_decision": decision,
            "pending_approval": False,
            "events": [
                _event(
                    "approval_decision",
                    action=decision.get("action", "cancel"),
                    summary="用户已确认退款申请" if decision.get("action") == "confirm" else "用户请求取消本次退款预检",
                )
            ],
        }

    async def submit_refund_node(state: AgentState) -> dict[str, Any]:
        decision = state.get("approval_decision", {})
        draft = state.get("refund_draft", {})
        payload = {
            "user_id": state["user_id"],
            "order_id": state["order_id"],
            "agent_thread_id": state["thread_id"],
            "reason": str(decision.get("reason", draft.get("reason", "物流长时间未更新")))[:60],
            "notes": str(decision.get("notes", draft.get("notes", "")))[:200],
            "preview_token": draft.get("preview_token", ""),
            "idempotency_key": _operation_key(state, "refund"),
        }
        result, execution_updates, _ = await execute(
            REGISTRY.get("submit_refund"), payload, state=state, call=call_java, store=session_store)
        call_id = f"approval-{state['thread_id']}"
        messages = [
            AIMessage(
                content="",
                tool_calls=[{"name": "submit_refund", "args": safe_value(payload), "id": call_id, "type": "tool_call"}],
            ),
            ToolMessage(
                content=json.dumps(_public_result(result), ensure_ascii=False),
                tool_call_id=call_id,
                name="submit_refund",
            ),
        ]
        return {
            **execution_updates,
            "messages": messages,
            "events": [
                _event(
                    "tool_result",
                    tool="submit_refund",
                    ok=result.get("ok", False),
                    summary=_result_summary("submit_refund", result),
                    result=_public_result(result),
                    **({"event_id": f"operation:{operation_id_for(state, 'submit_refund')}:confirmed"}
                       if result.get("ok") else {}),
                )
            ],
        }

    async def cancel_refund_node(state: AgentState) -> dict[str, Any]:
        payload = {"user_id": state["user_id"], "order_id": state["order_id"], "agent_thread_id": state["thread_id"],
                   "preview_token": state.get("refund_draft", {}).get("preview_token", ""),
                   "idempotency_key": _operation_key(state, "cancel-refund")}
        result, updates, _ = await execute(REGISTRY.get("cancel_refund"), payload,
                                             state=state, call=call_java, store=session_store)
        call_id = f"cancel-{state['thread_id']}"
        public = _public_result(result)
        events = [_event("tool_result", tool="cancel_refund", ok=result.get("ok", False),
                         summary=_result_summary("cancel_refund", result), result=public,
                         **({"event_id": f"operation:{operation_id_for(state, 'cancel_refund')}:confirmed"}
                            if result.get("ok") else {}))]
        if result.get("ok") and result.get("cancelled"):
            events.append(_event("refund_cancelled", summary="已取消本次退款预检，未写入退款申请"))
        return {**updates,
                "messages": [AIMessage(content="", tool_calls=[{"name": "cancel_refund", "args": {},
                                                               "id": call_id, "type": "tool_call"}]),
                             ToolMessage(content=json.dumps(public, ensure_ascii=False),
                                         tool_call_id=call_id, name="cancel_refund")], "events": events}

    def scoped_node(name: str, node: Any):
        async def run(state: AgentState) -> dict[str, Any]:
            with call_context(node_name=name):
                delta = await budgeted(node,state) if answers else await node(state)
                effective = {**state, **delta}
                # Message fields use a reducer, so summaries must include the
                # original Java receipts as well as this node's new messages.
                effective["messages"] = [*state.get("messages", []), *delta.get("messages", [])] if isinstance(delta.get("messages", []), list) else state.get("messages", [])
                summary = deterministic_answer(effective) if _current_turn_tool_results(effective["messages"]) else ""
                return await guard_policy_answer(effective, delta, getattr(retriever, "revalidate", None), summary)

        return run

    graph = StateGraph(AgentState)
    graph.add_node("memory", scoped_node("memory", memory_node))
    graph.add_node("replan", scoped_node("replan", replan_node))
    graph.add_node("route_plan", scoped_node("route_plan", route_plan_node))
    graph.add_node("search_faq", scoped_node("search_faq", search_faq_node))
    graph.add_node("evidence_check", scoped_node("evidence_check", evidence_check_node))
    graph.add_node("agent", scoped_node("agent", agent_node))
    graph.add_node("business_guard", scoped_node("business_guard", business_guard_node))
    graph.add_node("business_check_failure", scoped_node("business_check_failure", business_check_failure_node))
    graph.add_node("tools", scoped_node("tools", tools_node))
    graph.add_node("approval", scoped_node("approval", approval_node))
    graph.add_node("submit_refund", scoped_node("submit_refund", submit_refund_node))
    graph.add_node("cancel_refund", scoped_node("cancel_refund", cancel_refund_node))
    def first_node(state):
        if state.get("staff_refund_confirmation"): return "approval"
        from after_sales_agent.business_routing import user_requested_refund_check
        if storefront_chat.get():
            query = _planning_query(state)
            if user_requested_refund_check(query):
                return "route_plan"
            if adapter.provider != "mock" and (
                shop_chat.GREETING.fullmatch(query.strip()) or shop_chat.required_reads(query)
                or not shop_retriever and shop_documents is None and not resolve_business_plan(query).faq_query_required
            ):
                return "store_chat"
            if is_direct_fact_lookup(query):
                return "route_plan"
            if shop_retriever:
                return "shop_knowledge"
            if shop_documents is not None and not shop_chat.GREETING.fullmatch(query.strip()):
                return "store_documents"
            return "store_question"
        if shop_retriever and order_lookup_only.get() and not is_direct_fact_lookup(_planning_query(state)):
            return "shop_knowledge"
        return "memory"

    def store_question(state):
        query = _planning_query(state)
        if shop_chat.GREETING.fullmatch(query.strip()) or resolve_business_plan(query).faq_query_required:
            text = ("你好呀，有什么我能帮忙的？" if shop_chat.GREETING.fullmatch(query.strip())
                    else "我暂时查不到本店的政策依据，建议点「转人工」请店员帮你核实。")
            return {"messages": [AIMessage(content=text)], "final_answer": text, "task_status": "COMPLETED",
                    "pending_question": None, "events": [_event("assistant_message", content=text, citations=[])]}
        prompt = "想查订单、查物流，还是申请这笔订单的模拟退款？"
        pending = {"question_id": str(uuid.uuid4()), "kind":"store_choice", "goal":_planning_query(state), "prompt":prompt}
        return {"pending_question":pending,"task_status":"WAITING_USER","final_answer":prompt,
                "messages":[AIMessage(content=prompt)],"events":[_event("clarification_required",**pending),_event("assistant_message",content=prompt)]}

    graph.add_node("store_chat", scoped_node("store_chat", store_chat_node))
    graph.add_conditional_edges("store_chat", lambda state: END if state["final_answer"] else "business_guard",
                                {END: END, "business_guard": "business_guard"})
    graph.add_node("store_question",store_question)
    graph.add_edge("store_question",END)
    starts={"approval":"approval","memory":"memory","route_plan":"route_plan","store_question":"store_question"}
    starts["store_chat"] = "store_chat"
    if shop_documents is not None:
        from after_sales_agent.knowledge_retrieval import shop_order

        async def store_documents(state):
            # Bind all catalogue reads and final quote checks to this customer's order.
            scope = shop_order.set((state["user_id"], state["order_id"]))
            try:
                return await knowledge_node(state, library=shop_documents)
            finally:
                shop_order.reset(scope)

        fallback = "store_question" if adapter.provider == "mock" else "store_chat"
        graph.add_node("store_documents", store_documents)
        starts["store_documents"] = "store_documents"
        graph.add_conditional_edges("store_documents", lambda state: END if state["knowledge_handled"] else fallback,
                                    {END: END, fallback: fallback})
    if shop_retriever:
        from after_sales_agent.shop_rag import ShopClarification, answer as shop_answer
        async def shop_node(state):
            try:
                query = _planning_query(state)
                turn = _current_turn_messages(state.get("messages", []))
                reply = turn[0].content if turn and query != turn[0].content and query.startswith("原诉求：") else None
                text,cards=await shop_answer(shop_retriever,query,state["user_id"],state["order_id"],entity_reply=reply)
            except ShopClarification as clarification:
                prompt = str(clarification)
                pending = {"question_id":str(uuid.uuid4()), "kind":"shop_entity",
                           "goal":state.get("task_goal") or _planning_query(state), "prompt":prompt}
                return {"pending_question":pending,"task_status":"WAITING_USER","final_answer":prompt,
                        "messages":[AIMessage(content=prompt)],"events":[_event("clarification_required",**pending),
                        _event("assistant_message",content=prompt)]}
            except Exception:
                text,cards="本次未能完成资料查询，请稍后再试或联系人工客服。",[]
            return {"events":[_event("assistant_message",content=text,citations=cards)],
                    "messages":[AIMessage(content=text)],"final_answer":text,"task_status":"COMPLETED"}
        graph.add_node("shop_knowledge",shop_node)
        starts["shop_knowledge"]="shop_knowledge"
        graph.add_edge("shop_knowledge",END)
    graph.add_conditional_edges(START,first_node,starts)
    if knowledge_retriever is not None:
        if answers:
            async def knowledge_input(state): return {'knowledge_query':_planning_query(state)}
            graph.add_node('knowledge_input',knowledge_input)
            graph.add_node('knowledge',build_knowledge_graph(adapter,knowledge_retriever,_event,multihop=hops))
            graph.add_edge('memory','knowledge_input');graph.add_edge('knowledge_input','knowledge')
        else:
            graph.add_node("knowledge",knowledge_node)
            graph.add_edge("memory","knowledge")
        graph.add_conditional_edges("knowledge",lambda state:END if state.get('knowledge_handled') else 'route_plan',{END:END,'route_plan':'route_plan'})
    else:
        graph.add_edge("memory", "route_plan")
    graph.add_conditional_edges(
        "route_plan",
        lambda state: END if state.get("pending_question") else "search_faq" if state.get("faq_query_required") else "business_guard",
        {"search_faq": "search_faq", "business_guard": "business_guard", END: END},
    )
    graph.add_edge("search_faq", "evidence_check")
    graph.add_edge("evidence_check", "business_guard")
    graph.add_edge("agent", "business_guard")
    graph.add_conditional_edges(
        "business_guard",
        lambda state: (
            END if state.get("pending_question") else
            "replan" if state.get("business_check_status") == "failed"
            and state.get("planner_adjustments", 0) < 1
            and not any(item.get("outcome_unknown") for item in state.get("business_facts", {}).values()) else
            "business_check_failure"
            if state.get("business_check_status") == "failed"
            else "approval"
            if state.get("pending_approval")
            and state.get("business_check_status") != "pending"
            else "tools"
            if state.get("tool_call_queue")
            else "tools"
            if state.get("business_check_status") == "pending"
            else "agent"
            if state.get("business_check_status") in ("completed", "not_required") and not state.get("final_answer")
            else END
        ),
        {
            "business_check_failure": "business_check_failure",
            "replan": "replan",
            "approval": "approval",
            "tools": "tools",
            "agent": "agent",
            END: END,
        },
    )
    graph.add_edge("business_check_failure", END)
    graph.add_edge("replan", "business_guard")
    graph.add_conditional_edges(
        "tools",
        lambda state: (
            END if state.get("pending_question")
            else "approval" if state.get("pending_approval")
            else "business_guard" if state.get("business_check_status") == "pending"
            else "tools"
            if state.get("tool_call_queue")
            else "agent"
        ),
        {"business_guard": "business_guard", "approval": "approval", "tools": "tools", "agent": "agent", END: END},
    )
    graph.add_conditional_edges(
        "approval",
        lambda state: "submit_refund" if state.get("approval_decision", {}).get("action") == "confirm" else "cancel_refund",
        {"submit_refund": "submit_refund", "cancel_refund": "cancel_refund"},
    )
    for refund_node in ("submit_refund", "cancel_refund"):
        graph.add_conditional_edges(refund_node,
            lambda state: END if state.get("staff_refund_confirmation") else "business_guard",
            {END: END, "business_guard": "business_guard"})
    return graph.compile(checkpointer=checkpointer)


def deterministic_answer(state: AgentState) -> str:
    facts = _current_turn_tool_results(state.get("messages", []))
    if any(item.get("outcome_unknown") for item in facts.values()):
        return "该操作结果尚未确认，需要核查；不会自动重复提交。"
    if has_current_ticket_receipt(state):
        failed_labels = {"query_order": "订单核验未能完成", "query_logistics": "物流核验未能完成",
                         "refund_preview": "退款核验未能完成"}
        separator = "\n" if facts.get("submit_refund", {}).get("ok") else "；"
        return separator.join(
            f"{failed_labels[name]}：{_result_summary(name, item)}"
            if name in failed_labels and not item.get("ok", True) else _result_summary(name, item)
            for name, item in facts.items())
    for name in ("submit_refund", "cancel_refund"):
        if name in facts:
            return _result_summary(name, facts[name])
    lines = [_result_summary(name, item) for name, item in facts.items()]
    return "；".join(lines) if lines else "本次处理未取得完整结果，请稍后重新描述诉求。"


def _direct_fact_answer(order_id: str | None, facts: dict[str, dict[str, Any]]) -> str | None:
    """只展示本轮 Java 已核对的订单与物流字段。"""
    if not order_id or set(facts) not in ({"query_order"}, {"query_order", "query_logistics"}):
        return None
    if any(row.get("ok") is not True or row.get("order_id") != order_id for row in facts.values()):
        return None
    order = facts["query_order"]
    status, item, amount, paid_at = (order.get(key) for key in ("status", "item", "paid_amount", "paid_at"))
    if (not all(isinstance(value, str) and value.strip() for value in (status, item, paid_at))
            or type(amount) not in (int, float)):
        return None
    paid = Decimal(str(amount))
    if not paid.is_finite():
        return None
    answer = f"订单 {order_id}：{status}。商品：{item}。实付金额 ¥{paid:.2f}，付款时间：{paid_at}。"
    if logistics := facts.get("query_logistics"):
        status, summary = logistics.get("status"), logistics.get("summary")
        if not all(isinstance(value, str) and value.strip() for value in (status, summary)):
            return None
        answer += f"物流状态：{status}。{summary}"
    return answer


def _result_summary(name: str, result: dict[str, Any]) -> str:
    if not result.get("ok", True):
        return result.get("message", "业务工具调用失败")
    if name == "query_order":
        return f"订单 {result.get('order_id')}：{result.get('status')}，实付金额 ¥{result.get('paid_amount')}"
    if name == "query_logistics":
        return result.get("summary", "物流信息已查询")
    if name == "refund_preview":
        if result.get("decision_code") == "ALREADY_HAS_PENDING":
            existing = result.get("existing_application") or {}
            return f"该订单已有模拟退款申请 {existing.get('refund_id')}，状态 {existing.get('status')}。"
        return result.get("reason", "退款规则预检完成")
    if name == "submit_refund":
        verb = {"already_exists": "已存在", "supplemented": "已补充资料"}.get(result.get("result_kind"), "已创建")
        amount = result.get("amount")
        amount_summary = "金额待核对" if amount is None else f"金额 ¥{Decimal(str(amount)):.2f}"
        return f"模拟退款申请 {result.get('refund_id')} {verb}，{amount_summary}，状态 {result.get('status', '待处理')}。"
    if name == "cancel_refund":
        return {"CANCELLED": "已取消本次退款预检，未提交退款申请。",
                "EXPIRED": "该预检已过期。", "INVALIDATED": "该预检已失效。",
                "CONSUMED": "该预检已用于提交申请，无法取消。",
                "NOT_FOUND": "暂未找到该退款预检。"}.get(result.get("preview_status"), "取消结果待核查。")
    if name == "create_ticket":
        status = result.get("status")
        label = {"reused": "已关联原演示人工工单", "follow_up": "已创建演示人工后续工单"}.get(
            result.get("result_kind"), "已按你的要求创建演示人工工单")
        content = f"{label} {result.get('ticket_id')}，"
        content += f"当前状态：{status}。" if status else "状态未返回，需核对。"
        if status in ("待处理", "PENDING"):
            content += "坐席待受理，后续核查仍为待办。"
        return content
    return "工具执行完成"


async def stream_graph(graph: Any, graph_input: Any, config: dict[str, Any]):
    yield _event("agent_started", thread_id=config["configurable"]["thread_id"])
    try:
        async for update in graph.astream(graph_input, config=config, stream_mode="updates"):
            for node_name, state_delta in update.items():
                if not isinstance(state_delta, dict):
                    continue
                for item in state_delta.get("events", []):
                    yield item
                for interrupt_item in state_delta.get("__interrupt__", []):
                    value = getattr(interrupt_item, "value", None)
                    if value:
                        yield _event("approval_required", **value)
        snapshot = await graph.aget_state(config)
        for task in getattr(snapshot, "tasks", ()):
            for interrupt_item in getattr(task, "interrupts", ()):
                value = getattr(interrupt_item, "value", None)
                if value:
                    yield _event("approval_required", **value)
        values = getattr(snapshot, "values", {}) or {}
        yield _event("done", interrupted=bool(getattr(snapshot, "tasks", ())))
    except Exception as exc:  # surfaced as an observable event, not a hidden failure
        yield _event("error", error_code=type(exc).__name__, message="执行中断，请读取会话状态核对结果；不会自动重提写操作。")


def has_pending_interrupt(snapshot: Any) -> bool:
    return any(getattr(task, "interrupts", ()) for task in getattr(snapshot, "tasks", ()))
