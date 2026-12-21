"""第四版编译器，独立读取不能由未获许可的写操作派生。"""
from .planning import PlanStep, TaskPlan
from .tool_registry import READ_GOALS, REGISTRY

GUIDES = {
    "HANDOFF_GUIDE": "可点击「转人工」申请本店坐席接待。本次未排队。",
    "COMPLAINT_GUIDE": "可在本单会话说明投诉对象和问题，并明确要求登记投诉。本次未登记。",
}


def validate_goals(intent, text, prior):
    """只校验目标适用的字段。对无关的提示词不做授权判断。"""
    blocked = {}
    for i, g in enumerate(intent.goals):
        key = str(i)
        if g.act in ("decline", "mention"):
            continue
        if g.act == "unclear":
            blocked[key] = "unclear"
        elif g.source == "bound_reply":
            if not (g.act == "request" and prior.get("kind") in ("human_authorization", "ticket_matter")):
                blocked[key] = "unbound_reply"
        elif g.source != "self":
            blocked[key] = "source_invalid"
        if key in blocked:
            continue
        if g.condition == "unsupported":
            blocked[key] = "condition_unsupported"
        elif g.target == "other":
            blocked[key] = "target_out_of_scope"
        elif g.action not in (*GUIDES, "KNOWLEDGE", "GENERAL"):
            if g.target == "unknown":
                blocked[key] = "target_unknown"
            elif g.target == "visible_ticket" and g.kind not in ("ticket", "complaint", "handoff"):
                blocked[key] = "target_out_of_scope"
            elif g.target == "previous_selection" and g.action not in ("TICKET_STATUS", "PRODUCT_INFO") and g.act != "request":
                blocked[key] = "target_unbound"
            elif g.target_hint and g.target_hint not in text and g.action in ("PRODUCT_INFO", "TICKET_STATUS"):
                blocked[key] = "target_hint_mismatch"
    return blocked


def compile_reads(intent, blocked, flags, bound_order, lookup_only, live):
    guides = []
    for i, g in enumerate(intent.goals):
        key = str(i)
        if key in blocked or g.act != "query" or g.action == "REFUND_ELIGIBILITY":
            continue
        if g.action in GUIDES:
            guides.append(GUIDES[g.action])
        elif g.action == "KNOWLEDGE":
            flags["knowledge"] = True
        elif g.action == "GENERAL":
            continue
        elif not bound_order:
            blocked[key] = "order_unbound"
        elif g.action in ("ORDER", "LOGISTICS", "STALLED_DAYS"):
            flags["goal_tools"][key] = "query_" + g.kind
            if g.action == "STALLED_DAYS":
                flags["elapsed"] = True
        elif lookup_only:
            blocked[key] = "lookup_only"
        elif g.action == "REFUND_RECEIPT":
            flags["receipt"] = True
        elif (g.kind, g.detail) in READ_GOALS and live:
            tool = READ_GOALS[g.kind, g.detail][0]
            flags["goal_tools"][key] = tool
            flags["domain_read"] = True
            flags[tool + "_hint"] = g.target_hint
        else:
            blocked[key] = "unsupported_read"
    if guides:
        flags["reply"] = " ".join(dict.fromkeys(guides))


def merge(intent, text, flags):
    blocked, tools = flags["blocked"], flags["goal_tools"]
    reads = [name for name in tools.values() if name not in flags["approved"]]
    names = REGISTRY.expand([*reads, *(n for n in ("refund_preview", "create_ticket") if n in flags["approved"])])
    knowledge = flags.get("knowledge", False)
    if len(names) > 6:
        return TaskPlan(goal=text[:500], intent="clarify", question="请先选择希望优先处理的事项。"), {
            "blocked": {str(i): "step_budget" for i in range(len(intent.goals))}}
    if flags.get("receipt") and (names or knowledge):
        del flags["receipt"]
        blocked[str(next(i for i,g in enumerate(intent.goals) if g.action == "REFUND_RECEIPT"))] = "separate_receipt"
    if blocked:
        ask_human = flags.get("ask_human") and not flags.get("depends_on")
        prompt = "需要我现在为你申请人工接待吗？" if ask_human else "请补充说明尚需办理的具体事项和对象。"
        if not names and not knowledge and not flags.get("receipt"):
            return TaskPlan(goal=text[:500], intent="clarify", question=prompt,
                            missing_fields=["human_authorization"] if ask_human else []), flags
        if not flags.get("ask_on_failure"):
            flags["deferred_question"] = prompt
    if all(g.act in ("mention", "decline") for g in intent.goals):
        flags["reply"] = "好的，本次未办理新操作。"
    label = ("refund" if "refund_preview" in names else "human" if "create_ticket" in names
             else "logistics" if "query_logistics" in names else "order" if names
             else "policy" if knowledge else "general")
    return TaskPlan(goal=text[:500], intent=label, needs_faq=knowledge,
                    steps=[PlanStep(tool=n) for n in names]), flags


def compile_actions(intent, text, *, lookup_only, live, continuation, bound_order):
    prior = continuation or {}
    blocked = validate_goals(intent, text, prior)
    flags = dict(approved={}, blocked=blocked, goal_tools={})
    compile_reads(intent, blocked, flags, bound_order, lookup_only, live)
    for i, g in enumerate(intent.goals):
        if g.act == "request" or g.action == "REFUND_ELIGIBILITY":
            blocked.setdefault(str(i), "authorization_required")
    return merge(intent, text, flags)
