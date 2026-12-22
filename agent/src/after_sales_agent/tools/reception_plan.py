"""第五版只合并兼容的业务效果，拒绝不能推导出其他分支获准。"""
from .action_plan import validate_goals, compile_reads, merge


def check_conditions(goals, blocked):
    for index, goal in enumerate(goals):
        ref = goal.depends_on
        if goal.condition in ("always", "unsupported"):
            if ref is not None:
                blocked[str(index)] = "unexpected_dependency"
            continue
        if (ref is None or goals[ref].action != "LOGISTICS" or goals[ref].condition != "always"
                or goal.action not in ("HANDOFF_NOW", "HANDOFF_DECLINE")
                or goal.condition == "lookup_succeeded" and goal.action != "HANDOFF_DECLINE"):
            blocked[str(index)] = "invalid_condition"


def complementary(request, refusal):
    """成功时拒绝与失败时允许必须指向同一原始查询。"""
    return (request.action == "HANDOFF_NOW" and request.condition == "lookup_failed"
            and refusal.action == "HANDOFF_DECLINE" and refusal.condition == "lookup_succeeded"
            and request.depends_on is not None and refusal.depends_on == request.depends_on)


def compile_reception(intent, text, *, lookup_only, live, continuation, bound_order):
    prior = continuation or {}
    blocked = validate_goals(intent, text, prior)
    check_conditions(intent.goals, blocked)
    flags = dict(approved={}, blocked=blocked, goal_tools={})
    compile_reads(intent, blocked, flags, bound_order, lookup_only, live)
    for i, g in enumerate(intent.goals):
        if g.act == "request" or g.action == "REFUND_ELIGIBILITY":
            blocked.setdefault(str(i), "authorization_required")
    return merge(intent, text, flags)
