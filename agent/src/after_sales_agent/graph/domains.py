"""每次调用只返回本步增量，消息和事件仅由父图合并一次。"""
from langgraph.graph import StateGraph, START, END

DOMAINS = {
    "order_domain": ("query_order", "query_logistics", "query_logistics_history", "query_order_items", "query_product_info"),
    "ticket_domain": ("create_ticket", "query_ticket_status", "query_handoff_status"),
    "address_domain": ("query_address_change_status", "check_address_change_eligibility"),
    "refund_domain": ("query_refund_status", "refund_preview"),
}


def dispatch(state):
    if state.get("graph_version") == 2 and state.get("tool_call_queue"):
        name = state["tool_call_queue"][0]["name"]
        for domain, names in DOMAINS.items():
            if name in names:
                return domain
    return "tools"


def business_graph(domain, execute):
    """只允许执行父图当前已授权的一步，拒绝跨域或过期队列。"""
    def validate(state):
        call = state["tool_call_queue"][0]
        if dispatch(state) != domain or call["name"] not in state["required_business_tools"]:
            raise ValueError("invalid_domain_step")
        if not any(step.get("step_id") == call["id"] and step["tool"] == call["name"]
                   for step in state["task_plan"]["steps"]):
            raise ValueError("unbound_domain_step")
        fields = {"messages", "thread_id", "turn_id", "task_id", "user_id", "order_id", "task_goal",
                  "planning_query", "execution_budget", "private_operations", "intent_version", "graph_version",
                  "semantic_version", "semantic_grants", "intent_flags", "turn_intent", "prior_question", "required_business_tools", "tool_call_queue",
                  "business_check_status", "faq_support_status", "faq_evidence", "memory_summary"}
        return {k: v for k, v in state.items() if k in fields}

    async def run(state):
        return await execute(state)

    child = StateGraph(dict)
    child.add_node("validate", validate)
    child.add_node("execute", run)
    child.add_edge(START, "validate")
    child.add_edge("validate", "execute")
    child.add_edge("execute", END)
    return child.compile(name=domain)


def knowledge_domain(search, verify, shop=None):
    """店铺资料按订单隔离，通用 FAQ 先检索后核验并合并公开事件。"""
    async def retrieve(state):
        return {"context": state, "delta": await search(state)}

    async def check(frame):
        first = frame["delta"]
        second = await verify({**frame["context"], **first})
        return {**first, **second, "events": first.get("events", []) + second.get("events", [])}

    child = StateGraph(dict)
    if shop:
        child.add_node("shop", shop)
        child.add_edge(START, "shop")
        child.add_edge("shop", END)
    else:
        child.add_node("retrieve", retrieve)
        child.add_node("verify", check)
        child.add_edge(START, "retrieve")
        child.add_edge("retrieve", "verify")
        child.add_edge("verify", END)
    return child.compile(name="knowledge_domain")
