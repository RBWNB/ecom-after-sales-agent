"""第五版只合并兼容的业务效果，拒绝不能推导出其他分支获准。"""
import re

from .action_plan import validate_goals, compile_reads, merge, bind_actions, authorization_error
from .reception import COMPLAINTS, CHOICE
from .read_scope import allowed_after_decline, SUBJECTS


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


def separate_evidence(text, first, second):
    """两项在本轮各有唯一、非重叠的摘录时才允许同时处理政策和个案。"""
    a, b = first.strip(), second.strip()
    if not a or not b or text.count(a) != 1 or text.count(b) != 1:
        return False
    return text.index(a) + len(a) <= text.index(b) or text.index(b) + len(b) <= text.index(a)


def goal_routes(goals, flags):
    """只从直接目标取路由，注册表补出的依赖不能证明覆盖。"""
    special = {"KNOWLEDGE": "faq", "REFUND_RECEIPT": "receipt", "HANDOFF_GUIDE": "guide",
               "COMPLAINT_GUIDE": "guide", "GENERAL": "general"}
    for i, goal in enumerate(goals):
        key = str(i)
        if key in flags["blocked"]:
            yield "clarify"
        elif key in flags["goal_tools"]:
            yield flags["goal_tools"][key]
        else:
            yield special.get(goal.action, goal.act)


DOCUMENT_PROPERTY = re.compile(
    r"材质|成分|净重|空杯.{0,4}克|多重|重量|钢号|保温(?!杯)|保修|洗碗机|机洗|手洗|清洗|清洁|保养|"
    r"使用限制|注意事项|随盒|随箱|附送|赠送|配件|包装(?:内|里|清单)|备用密封圈|送几[个件只]"
)
CAPACITY = re.compile(r"容量|多少毫升|能装多少")
# “配件数量”也含“件数”，只有明确的购买语境才能据此保留订单查询。
PURCHASE = re.compile(
    r"(?:买|购买|下单|拍|订)(?:了|的|过)?(?:几|多少)|订单明细|"
    r"(?:购买|下单|买的|买了|订单|这单)(?:的)?(?:配件|商品)?(?:件数|数量)"
)
PRICE = re.compile(r"售价|现价|单价|价格|多少钱|实付|付款金额")


def document_reads(intent, text, blocked):
    """只收窄已校验的商品读取。保持下标，不派生新的业务工具或写入授权。"""
    goals = list(intent.goals)
    for i, goal in enumerate(goals):
        if (str(i) in blocked or goal.action not in ("ORDER_ITEMS", "PRODUCT_INFO")
                or goal.target not in ("current_order", "order_product") or goal.condition != "always"
                or goal.source != "self"):
            continue
        # 单目标使用整句，避免模型只摘“几个”丢失随盒语境。多目标只判断本项原话。
        phrase = text if len(goals) == 1 else goal.evidence.strip()
        if not phrase or phrase not in text or PRICE.search(phrase) or PURCHASE.search(phrase):
            continue
        capacity = CAPACITY.search(phrase) and (
            "说明书" in phrase or not re.search(r"下单|买的|买了|购买|所选|选的|在售|订单规格", phrase))
        if DOCUMENT_PROPERTY.search(phrase) or capacity:
            goals[i] = goal.model_copy(update={"action": "KNOWLEDGE"})
    return intent.model_copy(update={"goals": goals})


def compile_reception(intent, text, *, lookup_only, live, continuation, bound_order, recent_ticket_read=False):
    prior = continuation or {}
    blocked = validate_goals(intent, text, prior)
    allowed = allowed_after_decline(text)
    if allowed is not None:
        for i, goal in enumerate(intent.goals):
            if goal.action in SUBJECTS and goal.action not in allowed:
                blocked[str(i)] = "read_declined"
    check_conditions(intent.goals, blocked)
    flags = dict(approved={}, blocked=blocked, goal_tools={})
    if live and bound_order and not lookup_only and allowed is None:
        intent = document_reads(intent, text, blocked)
    compile_reads(intent, blocked, flags, bound_order, lookup_only, live)
    policy = [g for g in intent.goals if g.action == "KNOWLEDGE"]
    for i, goal in enumerate(intent.goals):
        if (goal.action == "REFUND_ELIGIBILITY" and str(i) not in blocked
                and any(not separate_evidence(text, p.evidence, goal.evidence) for p in policy)):
            blocked[str(i)] = "eligibility_scope_unclear"
    bind_actions(intent, text, flags, prior, live, bound_order, lookup_only, refunds_only=True)
    # 资格预检与拒绝申请可以并存，后者禁止把合格回执变成待确认申请。
    if flags.get("refund_detail") == "eligibility" and any(g.action == "REFUND_DECLINE" for g in intent.goals):
        flags["preview_only"] = True
    bind_ticket(intent.goals, flags, text, prior, live, bound_order, lookup_only)
    # 在展开依赖、签发授权之前移除尚待选择的普通建单，保留独立读取。
    if (recent_ticket_read and flags.get("ticket_action") == "TICKET_CREATE"
            and not (prior.get("kind") == "ticket_matter" and prior.get("action") == "TICKET_CREATE")):
        for index in flags["approved"].pop("create_ticket"):
            blocked[str(index)] = "ticket_choice_required"
            flags["goal_tools"].pop(str(index), None)
        for key in ("ticket_action", "ticket_kind", "reception", "handoff", "matter_relation", "matter_hint"):
            flags.pop(key, None)
        flags["ticket_choice"] = True
    # 被顾客排除的读取已从工具计划移除，无需就它再向顾客追问。
    refused = {i for i, reason in blocked.items() if reason == "read_declined"}
    for i in refused:
        del blocked[i]
    routes = list(goal_routes(intent.goals, flags))
    plan, flags = merge(intent, text, flags)
    # 冗余问候不改变拒绝的语义，也不声称已经撤销此前的操作。
    substantive = [g for g in intent.goals if g.action != "GENERAL"]
    refusal = substantive[0] if len(substantive) == 1 else None
    if (refusal and refusal.action == "HANDOFF_DECLINE" and not blocked
            and refusal.source == "self" and refusal.target == "current_order"
            and refusal.condition == "always" and refusal.evidence.strip() and refusal.evidence in text):
        flags["reply"] = "好的，这次不为你转接人工。有需要随时告诉我。"
    elif (len(substantive) != len(intent.goals) and any(g.act == "decline" for g in substantive)
            and all(g.act in ("mention", "decline") for g in substantive)):
        flags["reply"] = "好的，本次未办理新操作。"
    flags["goal_routes"] = ["decline" if str(i) in refused else "clarify" if str(i) in flags["blocked"] else route
                            for i, route in enumerate(routes)]
    prompt = None
    if flags.get("ticket_choice"):
        prompt = "要继续处理原工单、另开一张，还是不办理？"
    elif flags.get("reception_choice"):
        prompt = CHOICE
    elif set(blocked.values()) == {"eligibility_scope_unclear"} and not plan.question:
        prompt = "还需要核对这笔订单的模拟退款资格吗？"
    elif blocked and not flags.get("ask_on_failure") and "step_budget" not in blocked.values():
        labels = {"ORDER": "订单信息", "REFUND_STATUS": "退款进度", "TICKET_STATUS": "工单进度",
                  "HANDOFF_NOW": "人工接待", "TICKET_CREATE": "工单办理",
                  "REFUND_ELIGIBILITY": "退款资格", "REFUND_APPLY": "退款申请"}
        unresolved = list(dict.fromkeys(labels.get(intent.goals[int(i)].action) for i in blocked))
        if all(unresolved):
            prompt = "请补充说明" + "、".join(unresolved) + "对应的具体事项和对象。"
    if prompt:
        if plan.question:
            plan.question = prompt
        else:
            flags["deferred_question"] = prompt
    return plan, flags


def ticket_error(g, text, prior, live, bound_order, lookup_only):
    if (prior.get("kind") == "ticket_matter" and prior.get("action") == "TICKET_CREATE"
            and g.action == "TICKET_CREATE" and g.source != "bound_reply"):
        return "choice_required"
    if prior.get("kind") == "complaint_reception" and g.kind == "complaint":
        if (not prior.get("question_id") or g.condition != "always" or g.source != "bound_reply"
                or g.action not in ("COMPLAINT_ONLY", "COMPLAINT_WITH_HANDOFF")):
            return "choice_required"
        # 只在已绑定的接待方式追问中接受明示选项，仍须通过原文和对象校验。
        return authorization_error(g.model_copy(update={"source": "self"}), text, {}, live, bound_order, lookup_only)
    if prior.get("kind") == "ticket_matter" and prior.get("reception") == "REGISTER_ONLY":
        if g.action != "COMPLAINT_ONLY":
            return "reception_conflict"
    return authorization_error(g, text, prior, live, bound_order, lookup_only)


def same_registration(first, second):
    """仅合并同一证据、同一对象、未要求另开的登记动作。"""
    return (first.source == second.source == "self" and first.evidence == second.evidence
            and first.target == second.target and first.target_hint == second.target_hint
            and first.matter_relation == second.matter_relation == "unspecified"
            and first.condition == second.condition == "always")


def bind_ticket(goals, flags, text, prior, live, bound_order, lookup_only):
    blocked, tools = flags["blocked"], flags["goal_tools"]
    writes = [i for i,g in enumerate(goals) if g.act == "request" and g.kind != "refund"]
    actions = {g.action for g in goals}
    unsure = [g for g in goals if g.action == "COMPLAINT_RECEPTION_UNCLEAR"]
    if (len(unsure) == 1 and not writes and not lookup_only and live and bound_order
            and unsure[0].source == "self" and unsure[0].condition == "always"
            and unsure[0].target == "current_order" and unsure[0].depends_on is None
            and unsure[0].matter_relation == "unspecified"
            and not actions.intersection({"HANDOFF_DECLINE", "COMPLAINT_DECLINE", "TICKET_DECLINE"})
            and not authorization_error(unsure[0], text, prior, live, bound_order, lookup_only)):
        flags["reception_choice"] = True
    if not writes:
        return

    def reject(code):
        for j in writes:
            blocked.setdefault(str(j), code)

    for j in writes:
        g = goals[j]
        if g.source == "bound_reply" and prior.get("kind") == "complaint_reception":
            if blocked.get(str(j)) == "unbound_reply":
                del blocked[str(j)]
        reason = blocked.get(str(j)) or ticket_error(g, text, prior, live, bound_order, lookup_only)
        if reason:
            if (reason in ("evidence_missing", "evidence_mismatch") and len(writes) == 1
                    and g.condition == "lookup_failed" and tools.get(str(g.depends_on)) == "query_logistics"
                    and actions <= {"ORDER", "LOGISTICS", "HANDOFF_NOW"} and live and g.source == "self"
                    and g.target == "current_order"):
                flags["ask_on_failure"] = True
            blocked[str(j)] = reason
            return reject("related_action_blocked")

    # 工单只有一个写键。先选择业务目的，再决定是否允许共用。
    index = next((j for j in writes if goals[j].action in COMPLAINTS), writes[0])
    request = goals[index]
    complaint = request.action in COMPLAINTS
    if len(writes) > 1:
        if not complaint or len(writes) != 2:
            return reject("multiple_writes")
        second = goals[next(j for j in writes if j != index)]
        if (second.action not in ("TICKET_CREATE", "HANDOFF_NOW") or not same_registration(request, second)
                or second.action == "HANDOFF_NOW" and request.action == "COMPLAINT_ONLY"):
            return reject("matter_conflict")

    if (unsure or "TICKET_DECLINE" in actions or "HANDOFF_UNCLEAR" in actions
            or complaint and actions.intersection({"COMPLAINT_DECLINE", "COMPLAINT_GUIDE"})
            or not complaint and "HANDOFF_GUIDE" in actions):
        return reject("action_conflict")
    if request.condition == "lookup_failed":
        if tools.get(str(request.depends_on)) != "query_logistics":
            return reject("dependency_blocked")
    contributors = [index] + [j for j in writes if j != index]
    for j, refusal in enumerate(goals):
        if refusal.action != "HANDOFF_DECLINE":
            continue
        if (str(j) in blocked or refusal.source != "self" or refusal.target != "current_order"
                or not refusal.evidence.strip() or refusal.evidence not in text):
            return reject("decline_scope")
        if not (request.action == "COMPLAINT_ONLY" and refusal.condition == "always"
                or complementary(request, refusal)):
            return reject("reception_conflict")
        contributors.append(j)

    reception = COMPLAINTS[request.action] if complaint else "QUEUE"
    if (request.source == "bound_reply" and prior.get("kind") == "ticket_matter"
            and prior.get("reception") != reception):
        return reject("reception_conflict")
    flags.update(ticket_kind="投诉" if complaint else "人工协助", reception=reception, live=live,
                 handoff=request.action == "HANDOFF_NOW", matter_relation=request.matter_relation,
                 matter_hint=request.target_hint, ticket_action=request.action)
    if request.condition == "lookup_failed":
        flags.update(depends_on="query_logistics", dependency_index=request.depends_on)
    flags["approved"]["create_ticket"] = contributors
    for j in writes:
        tools[str(j)] = "create_ticket"
