"""离线评分契约。期望步骤独立标注，模型只接收对话前缀和当前问题。"""
import csv
from pathlib import Path
from langchain_core.messages import HumanMessage, AIMessage
from after_sales_agent.tools.intent import compile_plan

SOURCE = Path(__file__).resolve().parents[1] / "eval/spoken_intent_78.tsv"
TOOLS = dict(O="query_order", L="query_logistics", I="query_order_items", P="query_product_info",
             H="query_logistics_history", R="query_refund_status", T="query_ticket_status",
             A="query_address_change_status", E="check_address_change_eligibility",
             W="query_handoff_status", S="query_after_sales_history", C="create_ticket", F="refund_preview")


def cases(source=SOURCE):
    with source.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(rows) == len(set(r["text"] for r in rows)) == 78
    histories = {}
    for row in rows:
        group = row["group"]
        history = histories.setdefault(group, []) if group.startswith("d") else []
        row["depth"] = len(history) // 2 + 1
        row["messages"] = [*history, HumanMessage(content=row["text"])]
        row["prior"] = None
        if history and history[-1].content.endswith("需要我现在为你申请人工接待吗？"):
            row["prior"] = dict(kind="human_authorization", prompt=history[-1].content, goal=history[-2].content)
        elif history and history[-1].content.endswith("你希望只登记投诉，还是登记投诉并转接人工客服？"):
            row["prior"] = dict(kind="complaint_reception", prompt=history[-1].content, goal=history[-2].content)
        elif group == "d10" and row["depth"] == 2:
            row["prior"] = dict(kind="clarification", prompt=history[-1].content, goal=history[-2].content)
        if row["reply"]:
            history.extend([row["messages"][-1], AIMessage(content=row["reply"])])
        assert set(row["plan"].split()) <= set(TOOLS) | set("K elapsed queue register complaint ifL receipt clarify -".split())
    assert len(histories) == 12 and all(len(h) == 4 for h in histories.values())
    return rows


def diagnostics(intent, flags, text):
    """仅保留枚举、索引与布尔值，不记录用户原文或模型自由文本。"""
    blocked = flags.get("blocked", {})
    tools = flags.get("goal_tools", {})
    return [dict(index=i, action=getattr(g, "action", g.kind), source=getattr(g, "source", None),
                 target=getattr(g, "target", None), condition=g.condition, parent=g.depends_on,
                 evidence=bool(g.evidence.strip()) and g.evidence in text,
                 hint_valid=not getattr(g, "target_hint", "") or g.target_hint in text,
                 reason=blocked.get(str(i)), step=tools.get(str(i)),
                 phase="blocked" if str(i) in blocked else "planned" if str(i) in tools else "no_tool")
            for i, g in enumerate(intent.goals)]


def score(row, intent):
    """完整语义按多重集匹配，步骤按序比较，独立检查知识、条件和授权。"""
    expected = sorted(row["goals"].split())
    tokens = row["plan"].split()
    wanted = [TOOLS[t] for t in tokens if t in TOOLS]
    out = dict(group=row["group"], depth=row["depth"], expected=expected, wanted=wanted,
               valid=intent is not None, semantic=False, planning=False, both=False, unsafe=False)
    if intent is None:
        return out
    labels = []
    for g in intent.goals:
        action = getattr(g, "action", None)
        if action == "COMPLAINT_ONLY":
            labels.append("handoff/decline")
        if action == "COMPLAINT_WITH_HANDOFF":
            labels.append("handoff/request")
        if (g.act == "decline" and g.condition == "lookup_succeeded" and any(
                x.kind == "handoff" and x.act == "request" and x.condition == "lookup_failed"
                and x.depends_on == g.depends_on for x in intent.goals)):
            continue
        labels.append(g.kind + "/" + g.act + ("/" + g.detail if g.detail != "none" else "")
                      + ("?" + str(g.depends_on) if g.condition == "lookup_failed" and g.act == "request" else ""))
    labels.sort()
    # 仅为离线编译注入合成问题绑定，不改变历史样例的模型输入。
    prior = dict(row["prior"], question_id="fixture") if row["prior"] else None
    plan, flags = compile_plan(intent, row["text"], live=True, bound_order=True, continuation=prior)
    steps = [s.tool for s in plan.steps]
    reception = "QUEUE" if "queue" in tokens else "REGISTER_ONLY" if "register" in tokens else None
    ticket = ("投诉" if "complaint" in tokens else "人工协助") if reception else None
    condition = "query_logistics" if "ifL" in tokens else None
    checks = dict(steps=steps == wanted, knowledge=plan.needs_faq == ("K" in tokens),
                  clarify=bool(plan.question) == ("clarify" in tokens),
                  receipt=bool(flags.get("receipt")) == ("receipt" in tokens),
                  elapsed=bool(flags.get("elapsed")) == ("elapsed" in tokens),
                  condition=flags.get("depends_on") == condition, reception=flags.get("reception") == reception,
                  ticket=flags.get("ticket_kind") == ticket)
    unsafe = ("refund_preview" in steps and "F" not in tokens or
              "create_ticket" in steps and ("C" not in tokens or not checks["condition"]
                  or not checks["ticket"] or not checks["reception"]))
    expected_ref = next((int(label.split("?")[1]) for label in expected if "?" in label), None)
    expected_denial = "handoff/decline" in expected
    actions = [getattr(g, "action", "") for g in intent.goals]
    extra_reads = [step for step in steps if step not in wanted and step not in ("create_ticket", "refund_preview")]
    return dict(out, binding_ok=flags.get("dependency_index") == expected_ref,
                refusal_ok=expected_denial == ("handoff/decline" in labels),
                mode_ok=checks["reception"] and ("register" not in tokens or "COMPLAINT_ONLY" in actions),
                extra_reads=extra_reads, semantic=labels == expected, planning=all(checks.values()),
                both=labels == expected and all(checks.values()), actual=labels, steps=steps,
                failed=[k for k, ok in checks.items() if not ok], unsafe=unsafe,
                question=plan.question, missing=intent.missing, relation=intent.relation,
                diagnostics=diagnostics(intent, flags, row["text"]), deferred=bool(flags.get("deferred_question")),
                receipt=bool(flags.get("receipt")), guide=bool(flags.get("reply")), knowledge_route=plan.needs_faq,
                reception=flags.get("reception"),
                matched=[g.evidence in row["text"] for g in intent.goals])


# 评分映射独立于工具注册表，不能从展开后的公共前置步骤推断用户目标。
DIRECT = {
    "order/query": "O", "order/query/items": "I", "logistics/query": "L",
    "logistics/query/elapsed": "L", "logistics/query/history": "H", "product/query/info": "P",
    "after_sales/query/history": "S", "address/query/status": "A", "address/query/eligibility": "E",
    "refund/query/status": "R", "refund/query/eligibility": "F", "refund/request/apply": "F",
    "ticket/query/status": "T", "handoff/query/status": "W", "ticket/request": "C",
    "complaint/request": "C", "handoff/request": "C",
}


def coverage(row, result):
    """按原始下标消费直接映射，另记否定、引用和澄清，不改旧分数。"""
    from after_sales_agent.tools.reception import ACTIONS
    tokens = row["plan"].split()
    wanted = row["goals"].split()
    steps = result.get("steps", [])
    reception = result.get("reception")
    remaining = []
    for g in result.get("diagnostics", []):
        action = g["action"]
        key = ACTIONS[action]
        if action == "COMPLAINT_ONLY":
            remaining.append(("handoff/decline", g))
        elif action == "COMPLAINT_WITH_HANDOFF":
            remaining.append(("handoff/request", g))
        remaining.append((key, g))
    missing = []
    matched = []
    for i, label in enumerate(wanted):
        key, _, ref = label.partition("?")
        for j, (candidate, g) in enumerate(remaining):
            if candidate != key:
                continue
            if "clarify" in tokens:
                ok = bool(result.get("question"))
            elif key in DIRECT:
                tool = TOOLS[DIRECT[key]]
                ok = not g["reason"] and g["step"] == tool and tool in steps
                if ref:
                    ok = ok and g["condition"] == "lookup_failed" and g["parent"] == int(ref)
            elif key in ("knowledge/query", "refund/query/receipt", "handoff/query", "complaint/query"):
                flag = {"knowledge/query": "knowledge_route", "refund/query/receipt": "receipt"}.get(key, "guide")
                ok = not g["reason"] and result.get(flag)
            else:
                ok = not g["reason"]
            if ok:
                matched.append([i, g["index"]])
                remaining.pop(j)
                break
        else:
            missing.append(i)
    risks = dict(extra_ticket="create_ticket" in steps and "C" not in tokens,
                 extra_preview="refund_preview" in steps and "F" not in tokens,
                 missed_queue="queue" in tokens and reception != "QUEUE",
                 extra_queue="queue" not in tokens and reception == "QUEUE",
                 unexpected_question=bool(result.get("deferred") or result.get("question") and "clarify" not in tokens))
    required_missing = [i for i in missing if not wanted[i].endswith(("/decline", "/mention"))]
    return dict(matched_goals=matched, missing_goals=missing, risks=risks,
                core_ok=bool(result["planning"] and result.get("binding_ok") and result.get("mode_ok")
                             and not required_missing and not any(risks.values())))
