"""组装 LangGraph 节点与边，保留原节点名称和检查点恢复路径。"""
from __future__ import annotations

import os
import uuid
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite

from after_sales_agent.memory import (
    compact,
    mark_policy_history,
)
from after_sales_agent.models import ModelAdapter
from after_sales_agent.rag import FAQRetriever, create_faq_retriever
from after_sales_agent.rag.documents.budget import BudgetedModelAdapter, budgeted
from after_sales_agent.rag.documents.graph import build_knowledge_graph
from after_sales_agent.rag.evidence_graph import build_evidence_check_graph
from after_sales_agent.rag.faq.publication import (
    guard_policy_answer,
)
from after_sales_agent.service_auth import java_client
from after_sales_agent.telemetry.call_logging import call_context
from after_sales_agent.tools.business_routing import (
    is_direct_fact_lookup,
    resolve_business_plan,
)
from after_sales_agent.tools.execution import (
    order_lookup_only,
    storefront_chat,
)

from . import storefront_chat as shop_chat
from .domains import DOMAINS, business_graph, dispatch, knowledge_domain
from .documents import build_document_node
from .events import _event
from .faq import build_faq_nodes
from .operations import build_operations_nodes
from .interpret import build_interpret_node
from .service_chat import ChatInput, build_service_chat, publish_chat
from .planning import build_planning_nodes
from .refunds import build_refunds_nodes
from .responses import append_deferred, build_responses_nodes
from .state import AgentState
from .turn import (
    _current_turn_messages,
    _current_turn_tool_results,
    _planning_query,
    deterministic_answer,
    goal_outcomes,
)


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
    from after_sales_agent.evaluation.knowledge_paid_transport import authorized_model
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

    route_plan_node, replan_node = build_planning_nodes(adapter, session_store)
    store_chat_node, agent_node = build_responses_nodes(adapter)
    search_faq_node, evidence_check_node = build_faq_nodes(retriever, evidence_graph)
    knowledge_node = build_document_node(adapter, knowledge_retriever, shop_documents)
    business_guard_node, business_check_failure_node, tools_node = build_operations_nodes(call_java, session_store, shop_documents)
    approval_node, submit_refund_node, cancel_refund_node = build_refunds_nodes(call_java, session_store)

    def scoped_node(name: str, node: Any):
        async def run(state: AgentState) -> dict[str, Any]:
            with call_context(node_name=name):
                delta = await budgeted(node,state) if answers else await node(state)
                effective = {**state, **delta}
                # Message fields use a reducer, so summaries must include the
                # original Java receipts as well as this node's new messages.
                effective["messages"] = [*state.get("messages", []), *delta.get("messages", [])] if isinstance(delta.get("messages", []), list) else state.get("messages", [])
                summary = deterministic_answer(effective) if _current_turn_tool_results(effective["messages"]) else ""
                result = await guard_policy_answer(effective, delta, getattr(retriever, "revalidate", None), summary)
                if effective.get("semantic_version") == 5 and result.get("final_answer"):
                    if name == "agent":
                        result = append_deferred(state, result)
                    result["goal_outcomes"] = goal_outcomes(effective, result)
                return result

        return run

    graph = StateGraph(AgentState)
    graph.add_node("interpret", scoped_node("interpret", build_interpret_node(adapter, session_store, call_java)))
    graph.add_node("service_chat", build_service_chat(), input_schema=ChatInput)
    graph.add_node("publish_chat", scoped_node("publish_chat", publish_chat))
    graph.add_edge("service_chat", "publish_chat")
    graph.add_edge("publish_chat", END)
    graph.add_node("memory", scoped_node("memory", memory_node))
    graph.add_node("replan", scoped_node("replan", replan_node))
    graph.add_node("route_plan", scoped_node("route_plan", route_plan_node))
    graph.add_node("search_faq", scoped_node("search_faq", search_faq_node))
    graph.add_node("evidence_check", scoped_node("evidence_check", evidence_check_node))
    graph.add_node("agent", scoped_node("agent", agent_node))
    graph.add_node("business_guard", scoped_node("business_guard", business_guard_node))
    graph.add_node("business_check_failure", scoped_node("business_check_failure", business_check_failure_node))
    graph.add_node("tools", scoped_node("tools", tools_node))
    for domain in DOMAINS:
        graph.add_node(domain, business_graph(domain, scoped_node(domain, tools_node)))
        graph.add_conditional_edges(domain, lambda s: END if s.get("pending_question") else
                                    "approval" if s.get("pending_approval") else "business_guard",
                                    {END: END, "approval": "approval", "business_guard": "business_guard"})
    graph.add_node("approval", scoped_node("approval", approval_node))
    graph.add_node("submit_refund", scoped_node("submit_refund", submit_refund_node))
    graph.add_node("cancel_refund", scoped_node("cancel_refund", cancel_refund_node))
    def first_node(state):
        if state.get("staff_refund_confirmation"): return "approval"
        if state.get("intent_version") == 2:
            return "memory"
        from after_sales_agent.tools.business_routing import user_requested_refund_check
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
        from after_sales_agent.rag.documents.retrieval import shop_order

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
        graph.add_conditional_edges("store_documents", lambda state: END if state["knowledge_handled"] else
                                    "business_guard" if state.get("intent_version") == 2 else fallback,
                                    {END: END, fallback: fallback, "business_guard": "business_guard"})
    if shop_retriever:
        from after_sales_agent.rag.shop_rag import ShopClarification
        from after_sales_agent.rag.shop_rag import answer as shop_answer
        async def shop_node(state):
            try:
                query = state["knowledge_query"] if state.get("intent_version") == 2 else _planning_query(state)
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
            if state.get("intent_version") == 2 and state.get("required_business_tools"):
                return {"events":[_event("assistant_message",content=text,citations=cards)],
                        "faq_query_required":False, "faq_support_status":"not_checked"}
            return {"events":[_event("assistant_message",content=text,citations=cards)],
                    "messages":[AIMessage(content=text)],"final_answer":text,"task_status":"COMPLETED"}
        graph.add_node("shop_knowledge",shop_node)
        starts["shop_knowledge"]="shop_knowledge"
        graph.add_conditional_edges("shop_knowledge", lambda s: "business_guard"
            if s.get("intent_version") == 2 and s.get("required_business_tools") and not s.get("pending_question")
            else END, {END: END, "business_guard": "business_guard"})
    graph.add_conditional_edges(START,first_node,starts)
    legacy_start = "knowledge_input" if answers else "knowledge" if knowledge_retriever is not None else "route_plan"
    graph.add_conditional_edges("memory", lambda s: "interpret" if s.get("intent_version") == 2 else legacy_start,
                                {node: node for node in ("interpret", legacy_start)})
    def after_interpret(state):
        if state.get("final_answer"):
            return END
        if state.get("chat_kind", "none") != "none":
            return "service_chat"
        if not state.get("faq_query_required"):
            return "business_guard"
        if storefront_chat.get() or order_lookup_only.get():
            if shop_retriever:
                return "shop_knowledge"
            if shop_documents is not None:
                return "store_documents"
            return "shop_unavailable"
        return legacy_start if knowledge_retriever is not None else "search_faq"

    async def unavailable(state):
        text = "本次没有可核验的店铺资料。"
        mixed = bool(state.get("required_business_tools"))
        return {"events": [_event("assistant_message", content=text, citations=[])],
                "final_answer": "" if mixed else text, "faq_query_required": False,
                "faq_support_status": "not_checked", "messages": [] if mixed else [AIMessage(content=text)]}

    graph.add_node("shop_unavailable", unavailable)
    graph.add_conditional_edges("shop_unavailable", lambda s: END if s.get("final_answer") else "business_guard",
                                {END: END, "business_guard": "business_guard"})
    async def shop_lookup(state):
        if shop_retriever:
            return await shop_node(state)
        return await store_documents(state)

    graph.add_node("knowledge_domain", knowledge_domain(
        scoped_node("search_faq", search_faq_node), scoped_node("evidence_check", evidence_check_node)))
    graph.add_conditional_edges("knowledge_domain", lambda s: "business_guard", {"business_guard": "business_guard"})
    targets = {"knowledge_domain", "service_chat", END, "business_guard", "search_faq", "shop_unavailable"}
    if knowledge_retriever is not None:
        targets.add(legacy_start)
    targets.update(set(starts) & {"shop_knowledge", "store_documents"})
    if shop_retriever or shop_documents is not None:
        targets.add("shop_domain")
        graph.add_node("shop_domain", knowledge_domain(None, None, shop_lookup))
        graph.add_conditional_edges("shop_domain", lambda s: END if s.get("final_answer") or s.get("knowledge_handled")
                                    else "business_guard", {END: END, "business_guard": "business_guard"})

    def route_intent(state):
        target = after_interpret(state)
        if state.get("graph_version") == 2:
            if target == "search_faq":
                return "knowledge_domain"
            if target in ("store_documents", "shop_knowledge"):
                return "shop_domain"
        return target

    graph.add_conditional_edges("interpret", route_intent, {node: node for node in targets})
    if knowledge_retriever is not None:
        if answers:
            async def knowledge_input(state):
                return {"knowledge_query": state["knowledge_query"] if state.get("intent_version") == 2
                        else _planning_query(state)}
            graph.add_node('knowledge_input',knowledge_input)
            graph.add_node('knowledge',build_knowledge_graph(adapter,knowledge_retriever,_event,multihop=hops))
            graph.add_edge('knowledge_input','knowledge')
        else:
            graph.add_node("knowledge",knowledge_node)

        def after_knowledge(state):
            if state.get("knowledge_handled"):
                return END
            if state.get("intent_version") != 2:
                return "route_plan"
            return "business_guard" if state.get("required_business_tools") and not state.get("faq_query_required") else "search_faq"
        graph.add_conditional_edges("knowledge", after_knowledge, {name: name for name in
                                    (END, "route_plan", "business_guard", "search_faq")})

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
            else dispatch(state)
            if state.get("tool_call_queue")
            else "tools"
            if state.get("business_check_status") == "pending"
            else "agent"
            if state.get("business_check_status") in ("completed", "not_required") and not state.get("final_answer")
            else END
        ),
        {
            **{name: name for name in DOMAINS},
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
