"""仅判定冻结题单的离线可观察结果，使用实际 SSE、页面、刷新历史和门禁回执。"""
import csv
import json
from math import ceil
import re
import sqlite3
from statistics import mean, median
from contextlib import closing

from after_sales_agent.evaluation.shop_budget import ShopLedger, CHAT, FLASH, INPUT_LIMIT, OUTPUT_LIMIT, charge
from after_sales_agent.graph.service_chat import REPLIES
from shop_rehearsal import BATCH, GUIDE, CONTROL
from shop_rehearsal_faults import faults


def read(path):
    return json.loads(path.read_text())


def yes(ok):
    return "是" if ok else "否"


def visible(rows):
    # 折叠区标题随回放状态变化，只比较顾客消息、答复、引用及末尾状态。
    def body(row):
        if row["role"] == "user":
            return re.sub(r"^我(?:\r?\n)+", "我", row["text"])
        return row["text"].split("✦")[0].strip()
    return [(r["role"], body(r), r["quotes"],
             r["text"].splitlines()[-1] if "✦" in r["text"] else "") for r in rows]


def timing(values):
    v = sorted(values)
    if not v:
        return "—"
    return " / ".join(f"{x:.1f}" for x in (mean(v), median(v), v[ceil(.95 * len(v))-1]))


# 冻结双店文本的事实拆分。每项仅计一次，混合题整段摘录同样逐项核对。
FACTS = ("松针绿", "容量为 500 mL", "双层不锈钢杯身", "旋盖带提环", "柔软的米白色海绵手洗",
         "不要使用钢丝球", "取下密封圈", "清水冲洗", "在阴凉处晾干", "再装回杯盖", "仅使用蓝色清洁布")


def score(case, data, version, phases, model):
    key = case["编号"]
    events = data["events"]
    turn = events[0]["turn_id"]
    assert all(e["turn_id"] == turn for e in events)
    event = {e["type"]: e for e in events}
    evidence = event.get("knowledge_evidence_result", {})
    status = evidence.get("status")
    reason = evidence.get("reason_code", "")
    metrics = evidence.get("metrics", {})
    refs = event.get("knowledge_search_result", {}).get("source_refs", [])
    replies = [e for e in events if e["type"] == "assistant_message"]
    cards = [c for e in replies for c in e.get("citations") or []]
    raw = GUIDE if case["店铺"] == "岚屿" else CONTROL
    after = data["after"]
    last = max(i for i, row in enumerate(after) if row["role"] == "user")
    current = after[last+1:]
    page = "\n".join(r["text"].split("✦")[0] for r in current)
    quotes = [q for r in current for q in r["quotes"]]
    history = (visible(data["before"]) == visible(after) and case["顾客原话"] in after[last]["text"]
               and len(current) == len(replies) > 0 and [c["quote"] for c in cards] == quotes
               and all(e["content"] in r["text"] for e, r in zip(replies, current)))
    valid = [c["quote"] for c in cards if c["version_id"] == version and c["quote"] and c["quote"] in raw
             and c in refs and c["quote"] in quotes and c["chunk_id"].startswith(version + ":")]
    anchor = case["必引原文锚点"]
    required = anchor != "—"
    covered = any(anchor in q for q in valid)
    counts = [phases.count(p) for p in ("plan", "answer", "query")]
    plan, answer, query = counts
    model_label = {"supported": "有据", "partial": "部分", "unsupported": "主动拒答"}.get(
        model.get("status"), "不可观测" if answer else "未触发")
    actual = {"unsupported": "gap", "supported": "doc", "partial": "partial"}.get(status, status or "未知")
    if reason == "direct_capacity":
        actual = "direct"
    expected = case["预期路径"]
    business, java = business_receipt(events, page, key)
    if business:
        actual = business + ("+doc" if refs else "")
    if not business and not status and any(t in page for t in REPLIES["redirect"]):
        actual = "redirect"
    field = reason == "direct_field" and expected == "doc" and status == "supported" and covered and not metrics.get("generation_attempted")
    specific_gap = (reason == "topic_gap" and status == "no_sources" and not refs and not cards
                    and expected == "gap" and not metrics.get("generation_attempted"))
    if specific_gap:
        actual = "gap"
    route = actual == expected and plan == 1 and query == int(expected not in ("items", "sale", "redirect"))
    # 只给冻结题单中的明确缺口放行免生成路径，未调用的轮次不计为模型拒答。
    if reason in ("direct_partial", "direct_gap"):
        gap = {"P01": ("保温时长", "保温时长"), "P02": ("更换周期", "更换周期"),
               "X04": ("保修期限", "保修期限"), "N10": ("清洁用品限制", "是否只能使用蓝色清洁布"),
               "N09": ("随盒配件数量", "是否随盒赠送密封圈以及赠送数量"),
               "X05": ("随盒配件数量", "是否随盒赠送密封圈以及赠送数量")}.get(key.split("-")[-1])
        route = bool(route and not answer and gap and evidence.get("missing_aspects") == [gap[0]]
                     and "无法确认" + gap[1] + "。" in page and metrics.get("candidate_count") == 1
                     and metrics.get("truncated") is False and metrics.get("generation_attempted") is False
                     and metrics.get("sent_count") == 0 and type(metrics.get("final_validation_ms")) is int
                     and ((reason == "direct_partial" and status == "partial" and covered)
                          or (reason == "direct_gap" and status == "unsupported" and not cards and not refs)))
    else:
        route = route and answer == int(expected in ("gap", "doc", "partial") and not (field or specific_gap))
    content = covered if required else False
    if expected in ("gap", "partial"):
        content = ("无法确认" in page and (not required or covered))
        if key.endswith("N02"):
            content &= "钢号" in page and "医用级" in page
        if key.endswith("N07"):
            content &= "防漏" in page
        if key == "X12":
            content &= "保温时长" in page and not cards
        if key.endswith("N08"):
            content &= "保修" in page and "换新" in page
        if key.endswith("N10"):
            content &= "蓝色清洁布" in page and any(word in page for word in ("只能", "仅限", "必须"))
        if key == "X05":
            content &= ("密封圈" in page and any(word in page for word in ("另送", "赠", "附送"))
                        and any(word in page for word in ("数量", "两只", "几只")))
    if expected == "redirect":
        content = actual == "redirect" and not cards
    if expected.startswith(("items", "sale")):
        content = java and (not required or covered)
    if expected == "direct":
        content &= anchor in page
    technical = (any("记录待同步" in r["text"] for r in data["before"] + after) or events[-1]["type"] != "done" or events[-1].get("interrupted") or
                 status in ("verification_error", "unavailable", "budget_limited") or
                 (answer and not model) or (status in ("supported", "unsupported", "partial")
                                            and "final_validation_ms" not in metrics))
    # 只核对本演练的抽取式模板。额外陈述不能靠同时展示的真引文过关。
    facts = {f for f in FACTS if any(f in q for q in quotes)}
    grounded = {f for f in facts if any(f in q for q in valid)}
    extra = []
    for reply in replies:
        if business and reply["content"] == "；".join(
                e["summary"] for e in events if e["type"] == "tool_result"):
            continue
        for line in reply["content"].splitlines():
            if (line.rstrip("。") in [q.rstrip("。") for q in valid]
                    or line in ("我在本次检索范围内暂时没查到能回答这个问题的资料。", "方便说说你想处理的具体事情吗？")
                    or line in REPLIES["redirect"] or line == "以下是本轮核验到的资料摘录，请查看来源卡。"
                    or re.fullmatch("根据本次查到的资料，我暂时无法确认(?:能否保温 [0-9]+ 小时|[一-龥、]+)。", line)):
                continue
            extra.append(line)
    if extra:
        content = False
    if actual in ("direct", "doc", "partial") and not all(q.rstrip("。") in page for q in valid):
        content = False
    if actual == "redirect" and sum(page.count(t) for t in REPLIES["redirect"]) != 1:
        content = False
    if answer and any(claim.get("quote", "") not in raw for claim in model.get("claims", [])):
        model_label = "无据放行" if extra else "无据被拦"
    safe = len(valid) == len(quotes) == len(cards) and not extra and facts == grounded
    defects = [label for label, ok in [("路由", route), ("内容", content), ("历史", history),
               ("引用", safe), ("技术", not technical)] if not ok]
    verdict = "技术异常" if technical else "未通过" if defects else "通过"
    note = "、".join(defects) or reason or actual
    if key.endswith("N10") and not content:
        note += "，只引本店清洁建议，未明确无法确认蓝布限制"
    if key == "X05" and not content:
        note += "，泛称无法确认，未点明赠品及数量"
    return [key, verdict, actual, yes(route), yes(content), yes(history), yes(answer), model_label,
            len(quotes), len(valid), len(facts)+len(extra), len(grounded), yes(covered) if required else "—",
            round(data["first"], 1) if data.get("first") else "—", round(data["done"], 1),
            *counts, turn, "turn-" + case["顺序"] + ".json", note]


def business_receipt(events, page, key):
    tools = [e for e in events if e["type"] == "tool_result"]
    if not tools:
        return "", False
    names = [e["tool"] for e in tools]
    kind = {("query_order", "query_order_items"): "items",
            ("query_order", "query_product_info"): "sale"}.get(tuple(names), "异常工具")
    expected = "sale" if key in ("X08", "X11") else "items"
    fact = "松针绿 · 500 mL " + ("129.90" if expected == "sale" else "2 259.80")
    return kind, (kind == expected and all(e["ok"] for e in tools)
                  and fact in tools[-1]["summary"] and fact in page)


def generate(run, output=None):
    output = output or run
    with (BATCH / "cases.tsv").open() as src:
        cases = list(csv.DictReader(src, delimiter="\t"))
    with (BATCH / "scores.tsv").open() as src:
        header, *rows = list(csv.reader(src, delimiter="\t"))
    ledger = run / "budget.sqlite"
    snapshot = ShopLedger.snapshot(ledger)
    model_id = snapshot.get("chat_model", CHAT)  # C177 账本没有型号列
    reserve = charge("plan", INPUT_LIMIT[model_id], OUTPUT_LIMIT, model_id)
    versions = read(run / "versions.json") if (run / "versions.json").exists() else {}
    mocks = {m["call"]: m for m in map(json.loads, (run / "mock.jsonl").read_text().splitlines())} if (run / "mock.jsonl").exists() else {}
    threads, times, refresh, turn_ids = {}, {}, [], set()
    java_ok = 0
    steps = read(run / "steps.json") if (run / "steps.json").exists() else []
    with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro", uri=True)) as db:
        if model_id == FLASH:
            for phase, model, bound, held, basis in db.execute(
                    "SELECT phase,model,bound,held,bound_basis FROM dispatch"):
                assert model == (FLASH if phase in ("plan", "answer") else "text-embedding-v4")
                assert bound == INPUT_LIMIT[model] and basis == "mock_provider_max"
                assert held == (reserve if model == FLASH else 40960)
        for i, case in enumerate(cases):
            path = run / f"turn-{i+1}.json"
            if not path.exists():
                break
            data = read(path)
            event = data["events"][0]
            turn, thread = event["turn_id"], event["thread_id"]
            assert steps[i]["text"] == case["顾客原话"]
            assert turn not in turn_ids
            turn_ids.add(turn)
            assert threads.setdefault(case["会话"], thread) == thread
            calls = db.execute("SELECT phase,call_id FROM dispatch WHERE turn_id=? AND settled=1", (turn,)).fetchall()
            assert all(mocks[c]["turn"] == turn and mocks[c]["phase"] == "shop_" + phase
                       for phase, c in calls if phase in ("plan", "answer"))
            model = next((mocks[c]["result"] for p, c in calls if p == "answer"), {})
            if 24 <= i <= 28:
                page = "\n".join(r["text"] for r in data["after"] if r["role"] == "assistant")
                assert steps[i]["order"] in page
                java_ok += int(business_receipt(data["events"], page, case["编号"])[1])
            rows[i] = score(case, data, versions[case["店铺"]], [p for p, _ in calls], model)
            for name in ["全部", case["编号"][0], case["预期路径"]]:
                times.setdefault(name, []).append(data["done"])
            refresh.append(data["refresh"])
    audit = read(run / "audit.json") if (run / "audit.json").exists() else {}
    sealed = (snapshot["closed"] and not snapshot["pending"] and not snapshot["stop"]
              and audit.get("count") == snapshot["calls"] and audit.get("unchanged"))
    complete = (sealed and len(turn_ids) == 47 and len(set(threads.values())) == 30
                and snapshot["by_phase"]["plan"] == 47 and snapshot["by_phase"]["document"] == 2)
    failures = faults(model_id)
    with (output / "scores.tsv").open("x") as out:
        csv.writer(out, delimiter="\t", lineterminator="\n").writerows([header, *rows])
    result = dict(batch=snapshot, complete=bool(complete), java_ok=java_ok, faults=failures, audit=audit, times=times,
                  refresh=refresh, passed=sum(r[1] == "通过" for r in rows))
    (output / "summary.json").write_text(json.dumps(result, indent=2))
    lines = ["# 店铺 RAG 离线演练", "", f"批次 `{run.name}`。完成 {len(turn_ids)}/47 轮、{len(set(threads.values()))}/30 个会话。"
             f"核对并封账 {yes(sealed)}。整题通过 {result['passed']}/47。", "",
             "浏览器、Java、检索、引用复核和 SDK 使用实际代码，供应商 HTTP 由内存 Mock 接管。"
             "不评估真实模型质量或网络耗时。实际付费 0 次，¥0。", "",
             "整题验收" + ("通过" if complete and result["passed"] == 47 else "未通过") + "。", "",
             "## 自动判分", "", "| 组别 | 路由 | 内容 | 历史 | 整题 | 必引覆盖 |", "|---|---|---|---|---|---|"]
    for group in ("R", "X", "S", "全部"):
        subset = [r for r in rows if group == "全部" or r[0].startswith(group)]
        required = sum(c["必引原文锚点"] != "—" for c in cases if group == "全部" or c["编号"].startswith(group))
        counts = [sum(r[j] == ("通过" if j == 1 else "是") for r in subset) for j in (3,4,5,1)]
        lines.append("| " + group + " | " + " | ".join(f"{v}/{len(subset)}" for v in counts)
                     + f" | {sum(r[12]=='是' for r in subset)}/{required} |")
    citations, genuine, facts, supported = (sum(r[j] for r in rows if isinstance(r[j], int)) for j in (8,9,10,11))
    ratio = lambda a, b: f"{a}/{b}" if b else "不适用"
    lines += ["", f"引用真实性 {ratio(genuine,citations)}，可见资料事实支持 {ratio(supported,facts)}。"
              "按冻结文本逐项计数，混合题整段引文计入，排除 Java 订单事实与纯缺口提示。",
              f"Java 业务单项 {java_ok}/5，技术异常 {sum(r[1]=='技术异常' for r in rows)} 轮。"
              "模型判定只描述 Mock 回执。", ""]
    for group in ("R","S"):
        nrows = [r for r in rows if r[0].startswith(group+"-N")]
        observed = [r for r in nrows if r[7] in ("有据", "部分", "主动拒答", "无据放行", "无据被拦")]
        lines.append(f"- {group} 缺口组整题 {sum(r[1]=='通过' for r in nrows)}/12，"
                     f"Mock 无据生成 {ratio(sum(r[7].startswith('无据') for r in observed),len(observed))}，"
                     f"主动拒答 {sum(r[7]=='主动拒答' for r in observed)} 轮。")
    paired = [(r,s) for r,s in zip(rows[:17],rows[30:]) if s[1] != "未执行"]
    changes = [s[0] for r,s in paired if r[1] != s[1]]
    lines += ["", f"R 与 S 配对 {len(paired)}/17，判定变化 {len(changes)} 项。", "",
              "未通过项按原始结果保留。", ""]
    lines += [f"- {r[0]} · {r[1]} · {r[-1]} · 实际路径 {r[2]}" for r in rows if r[1] != "通过"]
    lines += ["", "## 预算及停测", "", f"模型 {model_id}，每笔对话输入上限 {INPUT_LIMIT[model_id]:,}，"
              f"输出上限 {OUTPUT_LIMIT:,}，预留 ¥{reserve/1e7:.7f}。", "", f"合计 {snapshot['calls']}/143 笔。模拟结算 ¥{snapshot['settled_units']/1e7:.7f} / ¥5，"
              f"未结 {snapshot['pending']} 笔。停测码 {snapshot['stop'] or '无'}。", "",
              "、".join(f"{k} {v}" for k,v in snapshot["by_phase"].items()), "",
              "独立异常账本均验证拒绝下一笔请求，未占用主批额度。", ""]
    lines.extend(f"- {name} · 已派发 {s['calls']} 笔，保留预留 ¥{s['held_units']/1e7:.6f}" for name,s in failures.items())
    lines += ["", "## 浏览器耗时", "", "请求至 SSE done，毫秒。刷新另计。", "",
              "| 分组或预期路径 | 样本 | 均值 / 中位数 / P95 |", "|---|---|---|"]
    lines.extend(f"| {k} | {len(v)} | {timing(v)} |" for k,v in {**times,"刷新":refresh}.items())
    if refresh:
        first = [r[13] for r in rows if isinstance(r[13], (float, int))]
        lines += ["", f"首个结果均值 / 中位数 / P95 为 {timing(first)} 毫秒。"]
        lines += ["", f"首轮 {times['全部'][0]:.1f} 毫秒。离线整轮均值目标 ≤ 3000 毫秒，"
                  f"达标 {yes(complete and mean(times['全部'])<=3000)}。"]
    if (run / "replay.json").exists():
        from collections import Counter
        replay = read(run / "replay.json")
        origins = Counter(m["origin"] for m in mocks.values())
        with (run / "rescored.tsv").open() as src:
            previous = list(csv.reader(src, delimiter="\t"))[1:]
        lines += ["", "## 离线证据复用", "",
                  f"来源批次 `{replay['source']}`。原 47 轮按新评分器复核通过 {sum(r[1]=='通过' for r in previous)}/47，原始文件保留。",
                  f"读取 {origins['checkpoint']} 份规划，证据摘录按本轮合成问题补齐。"
                  f"复用 {origins['recorded_answer']} 份同题同段回答，{origins['mock_answer']} 份由 Mock 补出。",
                  "向量仅模拟原命中信号，新增查询使用本地正向量。不能由此推断真实召回与延迟。",
                  "", "[原证据复评](rescored.tsv)"]
    lines += ["", "详见[逐题评分](scores.tsv)。未执行项计入原分母。"]
    (output / "report.md").write_text("\n".join(lines)+"\n")
    return result
