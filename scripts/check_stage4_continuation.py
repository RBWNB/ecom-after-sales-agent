"""只读核对第四阶段 B12–B16 本地浏览器证据、回执与业务增量，不输出真实编号。"""
import argparse
import json
from pathlib import Path


def records(turn, kind, snapshot="after"):
    return sorted(line.split("\t")[1:] for line in turn[snapshot].splitlines() if line.startswith(kind + "\t"))


def answer(turn):
    if turn.get("channel") == "ws":
        page = turn["page"]
        if (page["handoff"]["status"] != "WAITING"
                or [event["sender_role"] for event in page["events"]] != ["CUSTOMER", "SYSTEM"]):
            raise ValueError("人工通道缺少预期的原文或系统回执")
        return page["events"][1]["content"]
    return "\n".join(event["content"] for event in turn["events"] if event["type"] == "assistant_message")


def verify(folder):
    """按原题检查每段增量，不允许重建另一张单代替补充。"""
    expected = {"B12": ["K", "N", ""], "B13": ["P", "RK", ""], "B14": ["P", "K", ""],
                "B15": ["", ""], "B16": ["", "", "N"]}
    for key, changes in expected.items():
        turns = json.loads((folder / (key + ".json")).read_text())

        def check(condition, detail):
            if not condition:
                raise ValueError(f"{key} {detail}")

        check(len(turns) == len(changes), "段数不符")
        for index, (turn, change) in enumerate(zip(turns, changes)):
            ws = (key == "B12" and index > 0) or (key in ("B13", "B14") and index == 2)
            check(turn["code"] == 200 and (turn.get("channel") == "ws") == ws, "通道或响应错误")
            if not ws:
                check(any(e["type"] == "done" for e in turn["events"]), "缺少完成事件")
            for kind in "PRKN":
                prior = records(turn, kind, "before")
                current = records(turn, kind)
                check(len(current) - len(prior) == change.count(kind), "逐段增量不符")
                check({r[0] for r in prior} <= {r[0] for r in current}, "原记录被替换")
                if index:
                    check(prior == records(turns[index - 1], kind), "段间快照不连续")
        final = turns[-1]
        tickets, refunds = records(final, "K"), records(final, "R")
        check(all(row[1] == "PENDING" for row in tickets + refunds), "待处理状态不符")
        check(len(tickets) == {"B15": 0, "B16": 2}.get(key, 1), "工单数不符")
        check(len(refunds) == int(key in ("B13", "B15")), "退款申请数不符")
        if key in ("B12", "B13", "B14"):
            ref = tickets[0][0]
            check(ref in answer(final) and "待处理" in answer(final), "工单回查不符")
            check(ref in answer(turns[0 if key == "B12" else 1]), "建单回执不符")
        if key == "B12":
            check(ref in answer(turns[1]), "缺少补充回执")
        if key == "B13":
            check(records(final, "P")[0][1] == "CONSUMED" and refunds[0][1:3] == ["PENDING", "239.80"],
                  "预检或金额不符")
            check(all(refunds[0][0] in answer(t) for t in turns[1:]) and answer(final).count("待处理") == 2,
                  "双回执不完整")
        if key == "B14":
            check(records(final, "P")[0][1] == "CANCELLED" and "已取消" in answer(turns[1]), "取消不符")
        if key == "B15":
            check(all(refunds[0][0] in answer(t) and "待处理" in answer(t) for t in turns), "原申请不符")
        if key == "B16":
            ref, = [row[0] for row in tickets if row[-1] == "配送"]
            other, = [row[0] for row in tickets if row[-1] == "外观"]
            check(all(x in answer(turns[0]) for x in (ref, other)) and "编号" in answer(turns[0]), "没有列出候选")
            check(all(ref in answer(t) and other not in answer(t) for t in turns[1:]), "选定范围不符")
        if key in ("B12", "B16"):
            note, = records(final, "N")
            check(note[0] == ref and ("外箱角有压痕" if key == "B12" else "外箱封条开了") in note[1],
                  "补充目标或内容错误")
            check(sum(row[:2] == ["REUSE_TICKET", "SUCCESS"] for row in records(final, "L")) == 1,
                  "工单复用审计不符")
        print(key, len(turns), "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="本地 evidence 目录")
    verify(parser.parse_args().folder)
