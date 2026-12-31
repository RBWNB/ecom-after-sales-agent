"""仅在私有检查点保存一次理解产生的步骤绑定。"""
from after_sales_agent.tools.protocols import ACTION_VERSIONS
import hashlib
import json

from langchain_core.messages import HumanMessage, ToolMessage

from .execution import operation_id_for


def binding(state, name):
    flags = state["intent_flags"]
    record = dict(scope=[state[k] for k in ("user_id", "thread_id", "order_id", "task_id", "turn_id")],
                question=(state.get("prior_question") or {}).get("question_id"),
                action=name, step=operation_id_for(state, name),
                goals=list(flags["approved"][name]), kind=flags.get("ticket_kind"), reception=flags.get("reception"),
                matter=flags.get("matter_relation"), hint=flags.get("matter_hint"), detail=flags.get("refund_detail"),
                requires=flags.get("depends_on"), order_step=operation_id_for(state, "query_order"),
                logistics_step=operation_id_for(state, "query_logistics"),
                digest=hashlib.sha256(state["planning_query"].encode()).hexdigest())

    if state.get("semantic_version") == 5:
        goals = state["turn_intent"]["goals"]
        record.update(version=5, dependency=flags.get("dependency_index"),
                      contributors=[[goals[i][k] for k in ("action", "source", "target", "condition", "depends_on",
                                                           "matter_relation", "target_hint")] for i in record["goals"]])
    return record


def issue(state, intent):
    result = {}
    for name, indices in state["intent_flags"]["approved"].items():
        grant = binding(state, name)
        spans = []
        for index in indices:
            evidence = intent.goals[index].evidence
            start = state["planning_query"].index(evidence)
            spans.append([start, start + len(evidence), hashlib.sha256(evidence.encode()).hexdigest()])
        result[grant["step"]] = dict(grant, spans=spans)
    return result


def permits(state, tool, payload):
    """仅接受本轮、原步骤、原对象和指定读取的最终回执。"""
    name = "create_ticket" if tool == "ticket_context" else tool
    try:
        expected = binding(state, name)
        if state.get("semantic_version") in ACTION_VERSIONS and expected["requires"]:
            flags = state["intent_flags"]
            index = flags["dependency_index"]
            if (flags["goal_tools"][str(index)] != "query_logistics"
                    or state["turn_intent"]["goals"][expected["goals"][0]]["depends_on"] != index):
                return False
        step = expected["step"]
        grant = state["semantic_grants"][step]
        call = state["tool_call_queue"][0]
        if (grant != dict(expected, spans=grant["spans"]) or not grant["spans"]
                or not all(expected["scope"]) or call["id"] != step or call["name"] != name
                or state["intent_version"] != 2 or state["graph_version"] != 2
                or name not in state["required_business_tools"]
                or payload["user_id"] != state["user_id"] or payload["agent_thread_id"] != state["thread_id"]
                or tool != "ticket_context" and payload["order_id"] != state["order_id"]
                or step in state.get("private_operations", {})
                or any(op.get("status") in ("IN_FLIGHT", "UNKNOWN")
                       for op in state.get("private_operations", {}).values())):
            return False
        raw = state["planning_query"]
        if len(grant["spans"]) != len(grant["goals"]):
            return False
        for start, end, digest in grant["spans"]:
            if not 0 <= start < end <= len(raw) or hashlib.sha256(raw[start:end].encode()).hexdigest() != digest:
                return False
        receipts = {}
        for msg in reversed(state["messages"]):
            if isinstance(msg, HumanMessage):
                if msg.content != state["planning_query"]:
                    return False
                break
            if isinstance(msg, ToolMessage) and msg.tool_call_id == operation_id_for(state, msg.name):
                receipts.setdefault(msg.name, json.loads(msg.content))
        else:
            return False
        order = receipts["query_order"]
        if order["ok"] is not True or order["order_id"] != state["order_id"] or order.get("outcome_unknown"):
            return False
        if name == "refund_preview":
            logistics = receipts["query_logistics"]
            return (logistics["ok"] is True and logistics["order_id"] == state["order_id"]
                    and not logistics.get("outcome_unknown"))
        if grant["requires"]:
            parent = receipts[grant["requires"]]
            if (parent["ok"] is not False or parent.get("outcome_unknown")
                    or parent.get("error") != "service_unavailable"):
                return False
        if tool == "ticket_context":
            return True
        return (payload["issue_type"] == grant["kind"] and payload["reception"] == grant["reception"]
                and payload["turn_id"] == state["turn_id"] and payload["intent_version"] == 2
                and payload["idempotency_key"] == f"{state['thread_id']}:{state['turn_id']}:ticket"
                and payload.get("expected_ticket_id") == state["matter_binding"].get("expected_ticket_id")
                and all(payload[k] == state["matter_binding"][k] for k in ("matter_id", "matter_action")))
    except (TypeError, ValueError, IndexError, KeyError, AttributeError):
        return False
