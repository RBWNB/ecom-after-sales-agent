"""业务前置核验与工具执行。"""
from __future__ import annotations
from after_sales_agent.tools.protocols import GRANT_VERSIONS

import json
import os
import re
import uuid
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from after_sales_agent.graph.ticket_matters import (
    names_new_matter,
    needs_context,
    select_matter,
)
from after_sales_agent.services.handoffs import HandoffClient
from after_sales_agent.tools.business_routing import (
    requested_ticket_kind,
)
from after_sales_agent.tools.execution import (
    failure,
    operation_id_for,
)
from after_sales_agent.tools.tool_registry import REGISTRY, READ_NAMES

from .events import _event, publish_progress, traced_execute
from .state import AgentState
from .turn import (
    _current_turn_tool_results,
    _operation_key,
    _planning_query,
    _public_result,
    _result_summary,
    _ticket_summary,
    _tool_results,
)


def build_operations_nodes(call_java, session_store, shop_documents=None):
    async def business_guard_node(state: AgentState) -> dict[str, Any]:
        if state.get("task_status") == "WRITE_OUTCOME_UNKNOWN":
            return {"business_check_status": "not_required", "tool_call_queue": []}
        required = list(state.get("required_business_tools", []))
        if not required:
            return {"business_check_status": "not_required"}

        results = _current_turn_tool_results(state.get("messages", []))
        if state.get("graph_version") == 2:
            # 只有本轮已编译步骤的回执能满足依赖，旧消息和同名历史调用均不可复用。
            by_step = {m.tool_call_id: m for m in state.get("messages", []) if isinstance(m, ToolMessage)}
            results = {}
            for step in state["task_plan"]["steps"]:
                receipt = by_step.get(step.get("step_id"))
                if receipt and receipt.name == step["tool"]:
                    results[receipt.name] = json.loads(receipt.content)
        if any(result.get("outcome_unknown") for result in results.values()):
            return {"business_check_status": "failed", "business_facts": results, "tool_call_queue": []}
        query = state.get("planning_query") or next((str(item.content) for item in reversed(
            state.get("messages", [])) if isinstance(item, HumanMessage)), "")
        conditional_human = state.get("intent_flags", {}).get("depends_on")
        if state.get("intent_version") != 2:
            conditional_human = re.search(r"(?:查不到|查不了|查询失败|查询不成功).{0,8}(?:转人工|人工客服|创建工单|提交工单)", query)
        reads = [name for name in required if REGISTRY.get(name).effect.value == "read"]
        human_not_triggered = ("create_ticket" in required and conditional_human and reads
                               and (results.get(conditional_human, {}).get("ok") if state.get("intent_version") == 2
                                    else all(name in results and results[name].get("ok", True) for name in reads)))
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
        if state.get("intent_version") == 2 and "query_order" in failed_tools:
            human_ticket_pending = False
        if (state.get("intent_version") == 2 and failed_tools and human_ticket_pending
                and "refund_preview" in required and "refund_preview" not in results):
            # 读取失败不能越过预检依赖，独立授权的投诉仍可继续。
            required.remove("refund_preview")
        # 扩展查询互不依赖，单项失败保留其错误并继续其余已授权步骤。
        if state.get("graph_version") == 2:
            failed_tools = [name for name in failed_tools if name not in READ_NAMES]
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
                "id": (operation_id_for(state, next_name) if state.get("graph_version") == 2
                       else proposed.get(next_name) or f"guard-{uuid.uuid4().hex}"),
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
                "required_business_tools": required,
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
        # 投诉失败或结果未知时仍须如实展示已完成的退款动作，避免顾客重复申请。
        facts = _current_turn_tool_results(state.get("messages", []))
        refund_receipt = ""
        if "create_ticket" in state.get("required_business_tools", ()):
            for name in ("submit_refund", "cancel_refund"):
                result = facts.get(name, {})
                if result.get("ok") is True:
                    refund_receipt = _result_summary(name, result)
                    break
        if any(result.get("outcome_unknown") for result in state.get("business_facts", {}).values()):
            content = (refund_receipt + "工单" if refund_receipt else "该操作") + "结果尚未确认，需要核查；不会自动重复提交。"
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
        facts = state.get("business_facts", {})
        if (state.get("intent_flags", {}).get("ask_on_failure")
                and facts.get("query_order", {}).get("ok") is True
                and facts["query_order"].get("order_id") == state["order_id"]
                and facts.get("query_logistics", {}).get("error") == "service_unavailable"):
            prompt = "暂时查不到物流。需要我现在为你申请人工接待吗？"
            question = dict(kind="human_authorization", question_id=str(uuid.uuid4()),
                            prompt=prompt, goal=_planning_query(state)[:500])
            return dict(pending_question=question, task_status="WAITING_USER", final_answer=prompt,
                        messages=[AIMessage(content=prompt)], events=[_event("clarification_required", **question),
                        _event("assistant_message", content=prompt, citations=[])])
        if ticket.get("ok") and ticket.get("ticket_id"):
            content += (
                _result_summary("create_ticket", ticket)
                + "当前订单、物流或退款核验未能完成，坐席需继续核实。"
            )
        elif "create_ticket" in failed_tools:
            content += refund_receipt + "人工工单暂时未能提交成功，因此没有生成工单编号。你可以稍后重试，或使用人工客服入口继续处理。"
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
        preview_only = name == "refund_preview" and state.get("intent_flags", {}).get("preview_only")
        args = dict(call.get("args") or {})
        # The authenticated demo context is authoritative; model arguments cannot switch identity/order.
        args["user_id"] = state["user_id"]
        args["order_id"] = state["order_id"]
        args["agent_thread_id"] = state["thread_id"]
        page = state.get("intent_flags", {}).get("page", {})
        if name in ("query_after_sales_history", "query_logistics_history") and page.get("name") == name:
            args["cursor"] = page["cursor"]
        event_list = []
        timing = {"dispatched": False}

        execution_updates: dict[str, Any] = {}
        registered_names = {item["function"]["name"] for item in REGISTRY.model_tools()}
        if state.get("graph_version") == 2:
            registered_names.update(READ_NAMES)
        if name not in registered_names or name not in state.get("required_business_tools", []):
            result = {"ok": False, "error": "tool_not_registered", "message": "该工具未注册"}
        else:
            if name == "create_ticket":
                current = _current_turn_tool_results(state.get("messages", []))
                order = current.get("query_order", {})
                verified_order = order.get("order_id") if order.get("ok") and order.get("order_id") == state["order_id"] else None
                args["order_id"] = verified_order
                unified = state.get("intent_version") == 2
                flags = state.get("intent_flags", {})
                ticket_kind = flags.get("ticket_kind") if unified else requested_ticket_kind(_planning_query(state))
                prior_ticket = _tool_results(state.get("messages", [])).get("create_ticket", {})
                has_previous = bool(prior_ticket.get("ticket_id")) or any(
                    item.get("tool") == "create_ticket" and item.get("status") == "SUCCEEDED"
                    for item in state.get("private_operations", {}).values())
                current_text = next((str(item.content) for item in reversed(state.get("messages", []))
                                     if isinstance(item, HumanMessage)), "")
                context = {"ok": True, "matters": []}
                semantic = state.get("semantic_version") in GRANT_VERSIONS
                if ticket_kind and ((has_previous or flags["matter_relation"] == "same")
                                    if semantic else needs_context(current_text, has_previous)):
                    context, execution_updates, context_timing = await traced_execute(
                        REGISTRY.get("ticket_context"), {"user_id": state["user_id"],
                        "agent_thread_id": state["thread_id"]}, state=state, call=call_java, store=session_store)
                    event_list.append(_event("tool_result", tool="ticket_context",
                                             ok=context.get("ok", False), **context_timing))
                    publish_progress(event_list[-1])
                if unified and not verified_order:
                    result = failure("order_not_verified")
                elif not ticket_kind:
                    result = failure("human_request_not_authorized")
                elif not context.get("ok"):
                    result = {"ok": False, "error": "ticket_context_unavailable", "message": "暂时无法核对已有工单，请稍后重试。"}
                else:
                    if semantic:
                        from .ticket_matters import semantic_selection
                        selection, prompt = semantic_selection(state, context["matters"])
                    else:
                        selection, prompt = select_matter(current_text, context["matters"],
                            task_id=state.get("task_id") or state.get("turn_id") or state["thread_id"],
                            thread_id=state["thread_id"], has_previous=has_previous)
                        if (unified and flags.get("handoff") and flags.get("ticket_kind") == "人工协助"
                                and not flags.get("depends_on") and not needs_context(current_text, False)
                                and state.get("turn_intent", {}).get("relation") != "continue"):
                            # 单独申请接待无需强行把新请求合并到已结束的旧事项。
                            selection, prompt = select_matter(current_text, [], task_id=state["task_id"],
                                thread_id=state["thread_id"], has_previous=False)
                    if selection is None:
                        question = {"question_id": str(uuid.uuid4()), "prompt": prompt,
                                    "goal": (state.get("task_goal") if state.get("semantic_version") == 5
                                             and (state.get("prior_question") or {}).get("kind") == "complaint_reception"
                                             else _planning_query(state)), "kind": "ticket_matter",
                                    "ticket_kind": ticket_kind}
                        if unified:
                            question["reception"] = flags["reception"]
                            if flags.get("ticket_action"):
                                question["action"] = flags["ticket_action"]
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
                            and (flags["matter_relation"] != "new" if semantic else not names_new_matter(args.get("customer_goal", "")))):
                        args["refund_id"] = refund["refund_id"]
                    if unified:
                        args.update(intent_version=2, reception=flags["reception"])
                    args["issue_type"] = ticket_kind
                    args["turn_id"] = state.get("turn_id")
                    args["idempotency_key"] = _operation_key(state, "ticket")
                    result, write_updates, timing = await traced_execute(
                        REGISTRY.get(name), args, state={**state, **execution_updates, "matter_binding": selection}, call=call_java, store=session_store)
                    execution_updates.update(write_updates)
                    if unified and flags.get("live") and result.get("ok") and flags["reception"] == "QUEUE":
                        try:
                            client = HandoffClient(os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080").rstrip("/"))
                            active = await client.request("GET", "current", state["user_id"], state["thread_id"])
                            status = (active or {}).get("status")
                        except Exception:
                            status = None
                        result = dict(result, reception_status=status if status in ("WAITING", "ACTIVE") else "UNVERIFIED")
            else:
                if name == "refund_preview":
                    default_reason = "顾客申请模拟退款" if state.get("intent_version") == 2 else "物流长时间未更新"
                    args["reason"] = ("顾客仅查询模拟退款资格" if preview_only else
                                      str((call.get("args") or {}).get("reason", default_reason))[:60])
                    args["notes"] = str((call.get("args") or {}).get("notes", ""))[:200]
                result, execution_updates, timing = await traced_execute(
                    REGISTRY.get(name), args, state=state, call=call_java, store=session_store)

        if preview_only:
            # Java 预检按原协议到期，不公开草稿，也不自动发起取消或提交。
            result = {k: v for k, v in result.items() if k != "draft"}
        if name in READ_NAMES and result.get("ok"):
            if state.get("semantic_version") in GRANT_VERSIONS:
                from .ticket_matters import product_hint, resolve_read
                hint = state["intent_flags"].get(name + "_hint", "")
                if name == "query_product_info" and hint and shop_documents is not None and state.get("order_id"):
                    hint = await product_hint(shop_documents, state, result, hint)
                result = resolve_read(name, result, hint)
            if name == "query_ticket_status" and state.get("semantic_version") == 5:
                order = _current_turn_tool_results(state["messages"]).get("query_order", {})
                if (order.get("ok") is True and order.get("order_id") == state["order_id"]
                        and not order.get("outcome_unknown") and not result.get("outcome_unknown")):
                    execution_updates["ticket_read_scope"] = [
                        state[k] for k in ("user_id", "thread_id", "order_id", "turn_id")]
            cursor = result.get("next_cursor")
            if cursor:
                execution_updates["read_page"] = dict(name=name, cursor=cursor, owner=state["user_id"], order=state["order_id"])
            result = {"ok": True, "summary": result["summary"]}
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
                **timing, summary=_result_summary(name, result),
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
            if result.get("eligible") and not preview_only:
                update["refund_draft"] = result.get("draft", {})
                update["pending_approval"] = True
        return update

    return business_guard_node, business_check_failure_node, tools_node
