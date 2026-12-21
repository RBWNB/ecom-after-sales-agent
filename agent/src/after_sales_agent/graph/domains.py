"""每次调用只返回本步增量，消息和事件仅由父图合并一次。"""
from langgraph.graph import StateGraph, START, END

DOMAINS = {
    "order_domain": ("query_order", "query_logistics", "query_logistics_history"),
    "ticket_domain": ("query_ticket_status",),
    "address_domain": ("query_address_change_status",),
    "refund_domain": ("query_refund_status",),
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
        return {k: v for k, v in state.items() if k not in ("events", "refund_draft", "approval_decision")}

    async def run(state):
        return await execute(state)

    child = StateGraph(dict)
    child.add_node("validate", validate)
    child.add_node("execute", run)
    child.add_edge(START, "validate")
    child.add_edge("validate", "execute")
    child.add_edge("execute", END)
    return child.compile(name=domain, checkpointer=False)
