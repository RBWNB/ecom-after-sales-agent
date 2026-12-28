"""本轮消息、操作身份、业务回执与回答摘要。"""
from __future__ import annotations
from after_sales_agent.tools.protocols import GRANT_VERSIONS

import json
from decimal import Decimal
from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage

from after_sales_agent.graph.ticket_matters import (
    matter_choice,
    names_new_matter,
    select_matter,
)
from after_sales_agent.rag.faq.publication import (
    has_current_ticket_receipt,
)
from after_sales_agent.tools.business_routing import (
    REFUND_RECEIPT_ID,
    requested_ticket_kind,
)

from .state import AgentState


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
    semantic = state.get("semantic_version") in GRANT_VERSIONS
    if (state.get("intent_flags", {}).get("matter_relation") == "new" if semantic else names_new_matter(user_request)):
        refund, submitted_refund = {}, {}
    if ((any(g.get("source") == "bound_reply" for g in state["turn_intent"]["goals"])
         if semantic else matter_choice(user_request)) and state.get("task_goal")):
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
            and (state.get("intent_flags", {}).get("ticket_kind") if state.get("intent_version") == 2
                 else requested_ticket_kind(_planning_query(state))) == "投诉")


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


def goal_outcomes(state, result):
    """把直接步骤与核验过的本轮业务回执、最终摘要分别对照。无可靠证据时不推断成功。"""
    flags = state.get("intent_flags", {})
    facts = state.get("business_facts", {})
    answer = result["final_answer"]
    records = []
    for i, route in enumerate(flags.get("goal_routes", [])):
        record = dict(index=i, route=route, receipt=None, answered=None)
        records.append(record)
        if route == "clarify":
            record["answered"] = bool(result.get("pending_question"))
        elif route == "service_chat":
            record["answered"] = bool(answer)
        elif route == "guide":
            record["answered"] = bool(flags.get("reply") and flags["reply"] in answer)
        elif route == "faq":
            record["receipt"] = result.get("faq_support_status", state.get("faq_support_status"))
        elif route in flags.get("goal_tools", {}).values():
            fact = facts.get(route, {})
            if route == "create_ticket" and flags.get("depends_on") and facts.get("query_logistics", {}).get("ok"):
                record["receipt"] = "not_triggered"
                continue
            ok = fact.get("ok") is True and not fact.get("outcome_unknown")
            if route == "query_order":
                ok = ok and bool(verified_payment(state, fact))
            if route == "create_ticket":
                ok = ok and has_current_ticket_receipt(state)
            record["receipt"] = "verified" if ok else "unverified"
            record["answered"] = False
            if ok:
                summary = verified_payment(state, fact) if route == "query_order" else _result_summary(route, fact)
                record["answered"] = bool(summary and summary in answer)
    return records


def verified_payment(state, order):
    """只认可绑定订单的已核验实付字段。"""
    amount = order.get("paid_amount")
    if (not state.get("order_id") or order.get("order_id") != state["order_id"]
            or order.get("ok") is not True or order.get("outcome_unknown")
            or type(amount) not in (int, float) or not Decimal(str(amount)).is_finite()):
        return ""
    return f"实付金额 ¥{Decimal(str(amount)):.2f}"


def deterministic_answer(state: AgentState) -> str:
    facts = _current_turn_tool_results(state.get("messages", []))
    if any(item.get("outcome_unknown") for item in facts.values()):
        return "该操作结果尚未确认，需要核查；不会自动重复提交。"
    routes = state.get("intent_flags", {}).get("goal_routes", [])
    if state.get("semantic_version") == 5 and routes and "query_order" in facts and "create_ticket" in facts:
        direct = "query_order" in routes
        order = state.get("business_facts", {}).get("query_order", {})
        if not direct:
            # 仅用于建单核验时，不把前置订单读取当成实付查询答复。
            facts.pop("query_order")
        elif not verified_payment(state, order):
            facts["query_order"] = {"ok": False, "message": "未能核实本单实付金额。"}
        else:
            facts["query_order"] = order
    if has_current_ticket_receipt(state):
        failed_labels = {"query_order": "订单核验未能完成", "query_logistics": "物流核验未能完成",
                         "refund_preview": "退款核验未能完成"}
        separator = "\n" if facts.get("submit_refund", {}).get("ok") else "；"
        lines = []
        for name, item in facts.items():
            if name in failed_labels and not item.get("ok", True):
                lines.append(f"{failed_labels[name]}：{_result_summary(name, item)}")
            elif name == "query_order" and routes and state.get("semantic_version") == 5:
                lines.append(verified_payment(state, item))
            else:
                lines.append(_result_summary(name, item))
        return separator.join(lines)
    for name in ("submit_refund", "cancel_refund"):
        if name in facts:
            from after_sales_agent.tools.tool_registry import READ_NAMES
            return "；".join([*[_result_summary(k, v) for k, v in facts.items() if k in READ_NAMES],
                             _result_summary(name, facts[name])])
    lines = [_result_summary(name, item) for name, item in facts.items()]
    return "；".join(lines) if lines else "本次处理未取得完整结果，请稍后重新描述诉求。"


def logistics_sentence(status: str, summary: str) -> str:
    """合并本轮回执的状态和事件，保留模拟标识与后续详情。"""
    status = {"STALLED": "运输中断", "DELIVERED": "已签收", "IN_TRANSIT": "运输中"}.get(status, status)
    summary = summary.strip().rstrip("。")
    # Java 把派送和送达待确认都投影为运输中，此时直接展示更具体的模拟事件。
    if status == "运输中" and summary in ("模拟包裹已到达配送站，正在派送", "模拟包裹已送达，请确认收货"):
        return f"你的{summary}。"
    first, _, tail = summary.partition("，")
    subject = "包裹"
    if first == "模拟包裹" + status:
        subject = "你的模拟包裹"
        summary = tail
    elif first in (status, "包裹" + status):
        summary = tail
    progress = "正在运输中" if status == "运输中" else status
    detail = f"，{summary}" if summary else ""
    return f"{subject}{progress}{detail}。"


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
        answer += logistics_sentence(status, summary)
    return answer


def _result_summary(name: str, result: dict[str, Any]) -> str:
    if not result.get("ok", True):
        return result.get("message", "业务工具调用失败")
    from after_sales_agent.tools.tool_registry import READ_NAMES
    if name in READ_NAMES:
        return result["summary"]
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
        content += {"WAITING": "已申请人工服务，正在排队。", "ACTIVE": "坐席已接入。",
                    "UNVERIFIED": "接待状态待核实。"}.get(result.get("reception_status"), "")
        return content
    return "工具执行完成"
