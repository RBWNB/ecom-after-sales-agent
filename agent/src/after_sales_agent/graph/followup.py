"""登录店铺回访只走只读分支。历史线索不进入写入规划，也不生成工单选择授权。"""
import os
import re

from langchain_core.messages import AIMessage, HumanMessage

from after_sales_agent.tools.execution import order_lookup_only, storefront_chat, storefront_resume
from after_sales_agent.tools.tool_registry import REGISTRY
from after_sales_agent.tools.read_scope import allowed_after_decline
from .events import _event, traced_execute

PROGRESS = re.compile(
    r"(?:请问|帮我查(?:一下|下)?|看看)?(?:我)?(?:上次|之前|前几天|昨天|上回|以前)(?:我)?(?:申请|提交|提|办|说|反馈)?的?"
    r"(?:那(?:个|笔|件|张))?(退款申请|退款|工单|投诉|售后|事情|事儿?|问题|申请)"
    r"(?:现在)?(?:处理得?|办得?)?(?:怎么样了?|如何了?|进度(?:如何|怎么样)?|到哪(?:里|儿|一步)?了|有结果了吗|解决了吗|呢|好了吗)")
REPEAT = re.compile(r"(?:我(?:的)?)?(?:耳机|手机|设备|这个|它)?(?:还是|依然|仍然)(?:不行|没解决|没好|没声音|用不了)(?:了)?(?:怎么办)?")
HISTORIC_TICKET = re.compile(
    r"(?:之前|以前|上回|上次|上周|上个月|前几天|前两天|前些天|昨天|前天|先前|早先|当时|原来|早前|那天|上礼拜).{0,24}(?:工单|投诉单)"
    r"|(?:老|旧|原来的|原先的)(?:售后)?(?:工单|投诉单)"
)
REFERENCE = re.compile(r"(?<![A-Za-z0-9])(?:TK|RF)[0-9]{8}-[A-F0-9]{16}(?![A-Za-z0-9])", re.I)
CURRENT = re.compile(r"当前会话|这次对话|本次咨询|刚刚|刚才|本会话|这个会话|这次聊天|刚开")
UNSAFE = re.compile(
    r"别的单|别的订单|另[一外]|其他订单|他人|别人|如果|假如|[“”「」]|他说|她说"
    r"|转人工|找客服|帮我投诉|我要投诉|申请退款|我要退款|帮我退|开工单|建单|取消|撤销|确认提交")
SELECT = "本单有多项售后记录，请回复"
LABELS = {"refunds": "模拟退款", "tickets": "工单"}
STATUS = {
    "PENDING": "待处理，请留意后续进度", "PROCESSING": "处理中，请留意后续进度",
    "RESOLVED": "已解决，如问题仍在请说明情况", "PENDING_REVIEW": "待审核，请等待审核结果",
    "NEEDS_INFO": "待补充资料，请到售后进度查看要求", "APPROVED": "已批准，不代表真实到账",
    "REJECTED": "已驳回，可在售后进度查看详情", "CANCELLED": "已取消",
}


def request_scope(state, text, intent=None):
    """规则与语义共用同一回访边界，待答、审批和结果未知保留原路径。"""
    if (state.get("semantic_version") != 5 or state.get("graph_version") != 2
            or not storefront_chat.get() or order_lookup_only.get() or storefront_resume.get()
            or os.getenv("AFTER_SALES_AUTH_MODE") != "sa-token" or not state.get("order_id")
            or state.get("prior_question") or state.get("pending_approval")
            or any(op.get("status") in ("UNKNOWN", "IN_FLIGHT")
                   for op in state.get("private_operations", {}).values())):
        return None
    messages = state["messages"]
    if not messages or not isinstance(messages[-1], HumanMessage) or messages[-1].content != text:
        return None
    query = re.sub(r"[，,。？！!?\s]", "", text)
    if intent is not None:
        return semantic_scope(intent, text, messages)
    if re.fullmatch(r"(?:请问|查一下)?(?:这笔|本单的?)退款申请(?:进度|状态|处理到哪(?:一步)?了|怎么样了)", query):
        return ("refunds", "")
    if re.fullmatch(r"(?:同一笔|刚才那笔)(?:别重复申请|不要再申请)?(?:给我|查一下|只查)原?编号和状态", query):
        previous = state.get("followup_choices") or {}
        if (previous.get("binding") == binding(state) and previous.get("refund")
                and len(messages) >= 2 and isinstance(messages[-2], AIMessage)
                and str(messages[-2].content).startswith(f"本单的模拟退款 {previous['refund']}，")):
            return ("refunds", previous["refund"])
        return ("expired", "")
    if match := PROGRESS.fullmatch(query):
        subject = match[1]
        kinds = {"退款": "refunds", "退款申请": "refunds", "工单": "tickets", "投诉": "complaint"}
        return (kinds.get(subject, "all"), "")
    if REPEAT.fullmatch(query) and sum(isinstance(m, HumanMessage) for m in messages) == 1:
        return ("episode", "")
    if len(messages) >= 2 and isinstance(messages[-2], AIMessage) and str(messages[-2].content).startswith(SELECT):
        choices = state.get("followup_choices") or {}
        category = {"退款": "refunds", "工单": "tickets"}.get(query)
        selected = re.fullmatch(r"(?:选择|查)?工单(TK[0-9]{8}-[A-F0-9]{16})", query, re.I)
        if selected:
            query = selected[1].upper()
        if category or re.fullmatch(r"[a-zA-Z0-9_:-]{2,80}", query):
            if choices.get("binding") != binding(state):
                return ("expired", "")
            refs = choices.get("refs", {})
            if category and category in refs.values():
                return ("narrow_" + category, "")
            if query in refs:
                return (refs[query], query)
            return ("retry", "")
    return None


def supplement_target(state, text, flags):
    """仅将紧邻的明确补充指令绑定到刚选中的编号，返回空串要求重新确认。"""
    previous = state.get("followup_choices") or {}
    ref = previous.get("ticket")
    messages = state.get("messages", [])
    if (not ref or previous.get("binding") != binding(state) or len(messages) < 2
            or not isinstance(messages[-2], AIMessage)
            or not str(messages[-2].content).startswith(f"本单的工单 {ref}，")
            or not isinstance(messages[-1], HumanMessage) or messages[-1].content != text
            or flags.get("matter_relation") != "same" or flags.get("matter_hint") not in ("", ref)
            or not re.fullmatch(r"(?:请)?(?:给|为)(?:这张|刚才那张)(?:工单)?补充[：:]\s*[^？?\n]{1,440}", text.strip())
            or re.search(r"别再|假如|如果|不要|不用|取消|[「」“”]|TK|RF", text, re.I)):
        return ""
    return ref


def binding(state):
    return [state.get(key) for key in ("user_id", "order_id", "thread_id")]


def trusted(goal, evidence):
    return (goal.source == "self" and goal.condition == "always" and goal.depends_on is None
            and goal.target in ("current_order", "order_product", "visible_ticket")
            and (goal.target != "visible_ticket" or goal.action == "TICKET_STATUS")
            and goal.matter_relation != "new" and (not goal.target_hint or goal.target_hint in evidence))


def combined_history(goals, text, kind):
    """仅合并本轮明确同时询问的两类历史进度，不能从一个动作推导出另一个。"""
    subjects = {"TICKET_STATUS": r"工单", "REFUND_STATUS": r"退款|退钱"}
    if (len(goals) != 2 or {g.action for g in goals} != subjects.keys()
            or kind not in ("progress", "none") or CURRENT.search(text)
            or re.search(r"不想|不要|不用|不必|无需|别查|只查|只看|改成|算了|或者|还是|不是|投诉|先不", text)
            or REFERENCE.search(text) or not re.search(r"之前|以前|上次|上回|老工单|旧工单|前几天|昨天", text)
            or not re.search(r"和|跟|还有|以及|一起|都|一块|分别|、|也查", text)):
        return None
    for goal in goals:
        if (not trusted(goal, text) or goal.evidence not in text
                or not re.search(subjects[goal.action], goal.evidence)):
            return None
    return ("both", "")


def semantic_scope(intent, text, messages):
    """模型仅建议语义类型，按本轮完整证据限制到单个只读目标。"""
    kind = getattr(intent, "followup", "none")
    goals = intent.goals
    allowed = allowed_after_decline(text)
    if getattr(intent, "chat_kind", "none") != "none" or UNSAFE.search(text):
        return None
    if allowed is None and len(goals) > 1:
        return combined_history(goals, text, kind)
    evidence = text
    if allowed is not None:
        # 混合意图仅接受明确回指旧事项的一条肯定分句，拒查部分不能贡献历史线索。
        compatible = {"TICKET_STATUS", "REFUND_STATUS", "TICKET_DECLINE", "REFUND_DECLINE"}
        if len(allowed) != 1 or any(g.action not in compatible for g in goals):
            return None
        goals = [g for g in goals if g.action in allowed]
        if len(goals) != 1:
            return None
        evidence = allowed[goals[0].action]
        if goals[0].action == "TICKET_STATUS" and HISTORIC_TICKET.search(evidence):
            kind = "progress"
        elif goals[0].action == "REFUND_STATUS" and re.search(r"(?:上次|上回|之前|以前|昨天|前几天).{0,20}(?:退款|退钱)", evidence):
            kind = "progress"
        else:
            return None
    if len(goals) != 1:
        return None
    goal = goals[0]
    exact = goal.evidence == text
    if allowed is not None and goal.evidence in text:
        # 分句摘录允许保留相邻标点，仍需完整覆盖独立查询，不接受仅摘“工单”等关键词。
        exact |= re.sub(r"[ \t]", "", goal.evidence.strip("，,。；;！!？?…\n")) == evidence
    if not exact or not trusted(goal, evidence) or re.search(r"不要|不用|不必|无需|不想", evidence):
        return None
    refs = REFERENCE.findall(evidence)
    if not refs and re.search(r"(?i)(?:TK|RF)[0-9]", evidence):
        return ("invalid_ref", "")
    if refs:
        scope = {"TICKET_STATUS": "tickets", "REFUND_STATUS": "refunds"}.get(goal.action)
        if (not scope or len(refs) != 1 or CURRENT.search(text)
                or refs[0][:2].upper() != ("TK" if scope == "tickets" else "RF")
                or goal.target_hint and goal.target_hint != refs[0]):
            return ("invalid_ref", "")
        return (scope, refs[0].upper())
    if kind == "episode" and goal.action == "GENERAL" and goal.target != "visible_ticket":
        if sum(isinstance(m, HumanMessage) for m in messages) == 1:
            return ("episode", "")
    # 模型可能只给出工单进度动作。仅明确指向旧单时补足范围，不把普通查询变为跨会话查询。
    if goal.action == "TICKET_STATUS":
        if CURRENT.search(text):
            return None
        if kind == "none" and HISTORIC_TICKET.search(text):
            kind = "progress"
    if kind == "progress":
        scope = {"AFTER_HISTORY": "all", "REFUND_STATUS": "refunds", "TICKET_STATUS": "tickets"}.get(goal.action)
        if scope and (goal.target != "visible_ticket" or scope == "tickets"):
            return ("complaint" if scope == "tickets" and "投诉" in evidence else scope, "")
    return None


def describe(kind, row):
    status = STATUS.get(row["status"], "状态暂无法确认，请查看售后进度")
    return f"本单的{LABELS[kind]} {row['ref']}，当前{status}。"


def progress_answer(result, scope, ref, state, updates):
    if scope == "both":
        lines = []
        for kind, label in LABELS.items():
            rows = result[kind]
            lines.extend(describe(kind, row) for row in rows[:10])
            if not rows:
                lines.append(f"本单暂无{label}记录。")
            if len(rows) > 10:
                lines.append(f"{label}仅展示最近十条。")
        return "\n".join(lines)
    rows = [(kind, row) for kind in LABELS for row in result[kind][:10]
            if (scope in ("all", kind) or scope == "complaint" and row.get("category") == "complaint")
            and (not ref or row["ref"] == ref)]
    if not rows:
        return "本单近期记录中没有匹配的事项。请核对订单，或在售后进度查看完整记录。"
    if len(rows) > 1:
        updates["followup_choices"] = dict(binding=binding(state), refs={row["ref"]: k for k, row in rows})
        options = "、".join(LABELS[k] + " " + row["ref"] for k, row in rows)
        return SELECT + "要查的编号（每类最多展示最近十条）。\n" + options
    kind, item = rows[0]
    # 只保存下一轮定位线索，不继承写权限或已读取的状态。
    if kind == "refunds" and REFERENCE.fullmatch(item["ref"]) and item["ref"].startswith("RF"):
        updates["followup_choices"] = dict(binding=binding(state), refund=item["ref"])
    if (kind == "tickets" and ref and (state.get("followup_choices") or {}).get("refs", {}).get(ref) == kind
            and item["status"] in ("PENDING", "PROCESSING") and REFERENCE.fullmatch(ref)):
        updates["followup_choices"] = dict(binding=binding(state), ticket=ref)
    return describe(*rows[0])


async def recall(state, scope, call_java, store, updates):
    """Java 每次重查订单归属。即使顾客仅回复编号，也不沿用上次状态。"""
    narrowing = scope[0].startswith("narrow_")
    if narrowing:
        scope = (scope[0].removeprefix("narrow_"), "")
    if scope[0] == "retry":
        updates["followup_choices"] = state["followup_choices"]
        return state["messages"][-2].content
    if scope[0] in ("expired", "invalid_ref"):
        return "请核对本单售后类别和编号，再告诉我要查的那一项。"
    name = "query_order_followup"
    payload = dict(user_id=state["user_id"], order_id=state["order_id"], agent_thread_id=state["thread_id"])
    if scope[0] in ("tickets", "complaint", "refunds"):
        payload["scope"] = "refunds" if scope[0] == "refunds" else "tickets"
    if scope[1]:
        payload["ref"] = scope[1]
    read_state = dict(state, required_business_tools=[name], intent_flags={"domain_read": True})
    result, delta, timing = await traced_execute(REGISTRY.get(name), payload, state=read_state, call=call_java, store=store)
    updates.update(delta)
    ok = result.get("ok") is True
    updates["events"].append(_event("tool_result", tool=name, ok=ok, **timing,
                                    summary="已核对本单售后记录" if ok else "本单售后记录核验失败"))
    if not ok:
        return "暂时无法核实这笔订单的历史记录，请稍后再试。"
    if scope[0] == "episode":
        clue = await store.previous_issue(**payload) if store else None
        if clue:
            return f"之前咨询中你提到{clue}。这次还是同一个问题吗？"
        return "这次具体遇到了什么问题？请说说目前的现象和已经尝试过的办法。"
    if narrowing:
        # 翻选类别时仍重查当前状态，但不把候选之外的新增事项纳入选择。
        refs = state["followup_choices"]["refs"]
        category = scope[0]
        result = {**result, category: [row for row in result[category] if refs.get(row["ref"]) == category]}
    return progress_answer(result, *scope, state, updates)
