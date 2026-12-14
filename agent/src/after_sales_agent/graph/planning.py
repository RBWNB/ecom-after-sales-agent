"""计划生成、校验与有限重规划。"""
from __future__ import annotations

import json
import os
import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from after_sales_agent.graph.ticket_matters import (
    has_unselected_ticket_reference,
)
from after_sales_agent.memory import (
    build_model_context,
    safe_value,
)
from after_sales_agent.rag.documents.routing import (
    knowledge_precheck_without_extra_policy,
)
from after_sales_agent.tools.business_routing import (
    asks_logistics_elapsed_days,
    followup_policy_scope,
    is_demo_policy_with_current_logistics_lookup,
    is_direct_fact_lookup,
    is_original_refund_receipt_lookup,
    requested_ticket_kind,
    resolve_business_plan,
)
from after_sales_agent.tools.execution import (
    bounded,
    remaining_seconds,
    storefront_chat,
)
from after_sales_agent.tools.planning import (
    PlanStep,
    TaskPlan,
    deterministic_plan,
    validate_plan,
)
from after_sales_agent.tools.tool_registry import REGISTRY

from .events import _event
from .state import AgentState
from .turn import (
    _current_turn_messages,
    _current_turn_tool_results,
    _original_refund_answer,
    _owned_case_operations,
    _planning_query,
    _unselected_ticket_question,
)


def build_planning_nodes(adapter, session_store):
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
                from after_sales_agent.evaluation.knowledge_paid_transport import (
                    stop_paid_model,
                )
                stop_paid_model(adapter,'C112_PLAN_GUARD_FAILED')
                if adjustments >= 1 or remaining_seconds() <= 0:
                    plan = TaskPlan(goal=query[:500], intent="clarify", question="当前无法可靠规划这次操作，请稍后重新描述诉求。")
                    events.append(_event("plan_validated", reason_code="plan_unavailable", summary="计划未通过校验，未执行新操作"))
                    return plan, adjustments, events
                adjustments += 1
                feedback = type(error).__name__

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

    return route_plan_node, replan_node
