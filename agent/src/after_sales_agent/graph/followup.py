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
    if match := PROGRESS.fullmatch(query):
        subject = match[1]
        kinds = {"退款": "refunds", "退款申请": "refunds", "工单": "tickets", "投诉": "complaint"}
        return (kinds.get(subject, "all"), "")
    if REPEAT.fullmatch(query) and sum(isinstance(m, HumanMessage) for m in messages) == 1:
        return ("episode", "")
    if len(messages) >= 2 and isinstance(messages[-2], AIMessage) and str(messages[-2].content).startswith(SELECT):
        if query in ("退款", "工单"):
            return ("refunds" if query == "退款" else "tickets", "")
        if re.fullmatch(r"[a-zA-Z0-9_:-]{2,80}", query):
            return ("all", query)
    return None


def semantic_scope(intent, text, messages):
    """模型仅建议语义类型，按本轮完整证据限制到单个只读目标。"""
    kind = getattr(intent, "followup", "none")
    goals = intent.goals
    allowed = allowed_after_decline(text)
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
    if len(goals) != 1 or getattr(intent, "chat_kind", "none") != "none":
        return None
    goal = goals[0]
    exact = goal.evidence == text
    if allowed is not None and goal.evidence in text:
        # 分句摘录允许保留相邻标点，仍需完整覆盖独立查询，不接受仅摘“工单”等关键词。
        exact |= re.sub(r"[ \t]", "", goal.evidence.strip("，,。；;！!？?…\n")) == evidence
    if (goal.source != "self" or goal.condition != "always" or goal.depends_on is not None
            or goal.target not in ("current_order", "order_product", "visible_ticket")
            or not exact or goal.matter_relation == "new" or (goal.target_hint and goal.target_hint not in evidence)
            or re.search(r"不要|不用|不必|无需|不想", evidence)
            or re.search(r"别的单|别的订单|另[一外]|其他订单|他人|别人|如果|假如|[“”「」]|他说|她说"
                         r"|转人工|找客服|帮我投诉|我要投诉|申请退款|我要退款|帮我退|开工单|建单|取消|撤销|确认提交", text)):
        return None
    if kind == "episode" and goal.action == "GENERAL" and goal.target != "visible_ticket":
        if sum(isinstance(m, HumanMessage) for m in messages) == 1:
            return ("episode", "")
    # 模型可能只给出工单进度动作。仅明确指向旧单时补足范围，不把普通查询变为跨会话查询。
    if goal.action == "TICKET_STATUS":
        if re.search(r"当前会话|这次对话|本次咨询|刚刚|刚才|本会话|这个会话|这次聊天|刚开", text):
            return None
        if kind == "none" and HISTORIC_TICKET.search(text):
            kind = "progress"
    if kind == "progress":
        scope = {"AFTER_HISTORY": "all", "REFUND_STATUS": "refunds", "TICKET_STATUS": "tickets"}.get(goal.action)
        if scope and (goal.target != "visible_ticket" or scope == "tickets"):
            return ("complaint" if scope == "tickets" and "投诉" in evidence else scope, "")
    return None


def progress_answer(result, scope, ref):
    rows = [(kind, row) for kind in LABELS for row in result[kind][:10]
            if (scope in ("all", kind) or scope == "complaint" and row.get("category") == "complaint")
            and (not ref or row["ref"] == ref)]
    if not rows:
        return "本单近期记录中没有匹配的事项。请核对订单，或在售后进度查看完整记录。"
    if len(rows) > 1:
        options = "、".join(LABELS[k] + " " + row["ref"] for k, row in rows)
        return SELECT + "要查的编号（每类最多展示最近十条）。\n" + options
    kind, row = rows[0]
    status = STATUS.get(row["status"], "状态暂无法确认，请查看售后进度")
    return f"本单的{LABELS[kind]} {row['ref']}，当前{status}。"


async def recall(state, scope, call_java, store, updates):
    """Java 每次重查订单归属。即使顾客仅回复编号，也不沿用上次状态。"""
    name = "query_order_followup"
    payload = dict(user_id=state["user_id"], order_id=state["order_id"], agent_thread_id=state["thread_id"])
    if scope[0] in ("tickets", "complaint", "refunds"):
        payload["scope"] = "refunds" if scope[0] == "refunds" else "tickets"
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
    return progress_answer(result, *scope)
