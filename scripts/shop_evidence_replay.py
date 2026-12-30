"""从已封账的合成验收只读提取规划、命中信号与回答，禁止写回原始运行目录。"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

import ormsgpack

from after_sales_agent.evaluation.shop_budget import FLASH, ShopLedger
from after_sales_agent.tools.reception import ServiceChatIntent
from shop_flash_report import lines, read
from shop_rehearsal import BATCH
from shop_rehearsal_report import score


def database(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def extract(run, out):
    """检查点没有保留规划摘录。仅用本轮合成原话补齐，扩展对象一律丢弃。"""
    import csv
    assert run != out and not out.is_relative_to(run)
    batch = ShopLedger.snapshot(run / "budget.sqlite")
    assert batch["run_id"] == run.name and batch["closed"] and batch["chat_model"] == FLASH
    assert not batch["stop"] and not batch["pending"] and read(run / "live-summary.json")["complete"]
    logs = {x["call"]: x for x in lines(run / "live.jsonl")}
    steps = read(run / "steps.json")
    versions = read(run / "versions.json")
    with (BATCH / "cases.tsv").open() as src:
        cases = list(csv.DictReader(src, delimiter="\t"))
    with (BATCH / "scores.tsv").open() as src:
        header = next(csv.reader(src, delimiter="\t"))
    fixtures, scores = [], []
    with database(run / "store.sqlite") as db, database(run / "budget.sqlite") as ledger:
        assert len(cases) == len(steps) == 47 and len(logs) == batch["calls"]
        for i, (case, step) in enumerate(zip(cases, steps), 1):
            data = read(run / f"turn-{i}.json")
            events = data["events"]
            turn, thread = events[0]["turn_id"], events[0]["thread_id"]
            text = step["text"]
            assert case["顾客原话"] == text
            for raw, in db.execute("SELECT checkpoint FROM checkpoints WHERE thread_id=? ORDER BY checkpoint_id DESC",
                                   (thread,)):
                state = ormsgpack.unpackb(raw, ext_hook=lambda *_: None,
                                          option=ormsgpack.OPT_NON_STR_KEYS)["channel_values"]
                if state.get("turn_id") == turn and state.get("turn_intent"):
                    break
            else:
                raise ValueError("MISSING_INTENT")
            intent = state["turn_intent"]
            goals = intent["goals"]
            parts = [s for s in re.split("(?<=？)", text) if s] if len(goals) > 1 else [text]
            assert len(parts) == len(goals)
            for goal, part in zip(goals, parts):
                assert goal["action"] in ("PRODUCT_INFO", "ORDER_ITEMS", "KNOWLEDGE", "CLARIFY", "GENERAL")
                # 混合问题的商品目标按整句回放，覆盖分句会掩盖的资料误分流。
                goal["evidence"] = text if goal["action"] == "PRODUCT_INFO" else part
            ServiceChatIntent.model_validate(intent)
            calls = dict(ledger.execute("SELECT phase,call_id FROM dispatch WHERE turn_id=? AND settled=1", (turn,)))
            assert "plan" in calls and all(logs[k]["phase"] == "shop_" + p for p,k in calls.items())
            metrics = next((e["metrics"] for e in events if e["type"] == "knowledge_evidence_result"), {})
            answer = logs.get(calls.get("answer"), {})
            fixtures.append(dict(text=text, intent=intent, vector=metrics.get("vector_count"),
                                 sent=answer.get("sent"), answer=answer.get("answer")))
            scores.append(score(case, data, versions[case["店铺"]], list(calls), answer.get("answer", {})))
    with (out / "rescored.tsv").open("x") as stream:
        csv.writer(stream, delimiter="\t").writerows([header, *scores])
    with (out / "replay.json").open("x") as stream:
        json.dump(dict(source=run.name, turns=fixtures), stream, ensure_ascii=False)


class Replay:
    """仅用于串行 Mock。未保存原始向量，以正负余弦模拟单段的命中结果。"""

    def __init__(self, path):
        self.rows = iter(read(path)["turns"])
        self.current = {}

    def respond(self, turn, payload, fallback):
        if "response_format" in payload:
            row = next(self.rows)
            assert payload["messages"][-1]["content"] == row["text"]
            self.current[turn] = row
            return row["intent"], "checkpoint"
        row = self.current[turn]
        data = json.loads(payload["messages"][-1]["content"])
        digests = [sha256(s["text"].encode()).hexdigest() for s in data["sources"]]
        if row["answer"] is not None and row["sent"] == digests and row["text"] == data["question"]:
            return row["answer"], "recorded_answer"
        return fallback(data), "mock_answer"
