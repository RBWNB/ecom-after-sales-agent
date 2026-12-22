"""店铺只读对话与通用回复生成。"""
from __future__ import annotations

import uuid
from typing import Any

from langchain_core.messages import AIMessage

from after_sales_agent.memory import (
    build_model_context,
    safe_value,
)
from after_sales_agent.models import TOOLS, system_message
from after_sales_agent.rag.faq.publication import (
    deterministic_policy_conclusion,
    followup_policy_response,
    has_current_ticket_receipt,
    pure_policy_answer,
)
from after_sales_agent.tools.business_routing import (
    asks_logistics_elapsed_days,
    is_direct_fact_lookup,
)
from after_sales_agent.tools.execution import (
    bounded,
    storefront_chat,
)
from after_sales_agent.tools.tool_registry import REGISTRY

from . import storefront_chat as shop_chat
from .events import _event
from .state import AgentState
from .turn import (
    _current_turn_tool_results,
    _direct_fact_answer,
    _planning_query,
    deterministic_answer,
)


def build_responses_nodes(adapter):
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
        events = [event]
        text = shop_chat.safe_text(result)
        if not text or shop_chat.CLAIM.search(text) or not greeting and not text.endswith(("？", "?")):
            if result is not None:
                events.append(_event("plan_validated", reason_code="safe_prompt", summary="使用预设引导语"))
            text = "你好呀，有什么我能帮忙的？" if greeting else "方便说说这笔订单遇到了什么问题吗？"
        return {"messages": [AIMessage(content=text)], "final_answer": text, "task_status": "COMPLETED",
                "pending_question": None, "events": [*events, _event("assistant_message", content=text, citations=[])]}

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
        unified = state.get("intent_version") == 2
        conclusion = None if unified else followup_policy_response(state, citations, faq_status)
        if not conclusion and current_status == "not_required":
            conclusion = (deterministic_policy_conclusion(state, citations, faq_status)
                          or pure_policy_answer(state, citations, faq_status))
        if (current_status == "completed" and not state.get("faq_query_required")
                and (state["intent_flags"].get("elapsed") if unified else asks_logistics_elapsed_days(_planning_query(state)))):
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
                and (unified or is_direct_fact_lookup(_planning_query(state)))):
            conclusion = _direct_fact_answer(state.get("order_id"), current_results)
        if unified and not conclusion and current_status == "completed" and not state.get("faq_query_required"):
            conclusion = deterministic_answer(state)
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
                    "events": [_event("plan_validated", reason_code="local_answer", summary="使用本地答复"),
                               _event("assistant_message", content=content, citations=state.get("faq_evidence", []),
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

    async def respond(state):
        result = await agent_node(state)
        if state.get("semantic_version") == 5:
            return result
        return append_deferred(state, result)

    return store_chat_node, respond


def append_deferred(state, result):
    """第五版在发布核验后附加服务端问题，防止工单回执覆盖追问。"""
    prompt = state.get("intent_flags", {}).get("deferred_question")
    if (prompt and result.get("final_answer") and not result.get("tool_call_queue")
            and not result.get("pending_question") and not state.get("pending_approval")
            and result.get("task_status") != "WRITE_OUTCOME_UNKNOWN"):
        kind = "complaint_reception" if state["intent_flags"].get("reception_choice") else "clarification"
        question = dict(kind=kind, prompt=prompt, question_id=str(uuid.uuid4()),
                        goal=_planning_query(state)[:500])
        if state["intent_flags"].get("ticket_choice"):
            question.update(kind="ticket_matter", action="TICKET_CREATE", ticket_kind="人工协助", reception="QUEUE")
        result.update(pending_question=question, task_status="WAITING_USER",
                      final_answer=result["final_answer"] + "\n" + prompt)
        result["messages"].append(AIMessage(content=prompt))
        result["events"].extend([_event("clarification_required", **question),
                                 _event("assistant_message", content=prompt, citations=[])])
    return result
