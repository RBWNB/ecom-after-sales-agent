"""仅用于另行授权的三题 Flash 试测。密钥仅在独立 Agent 子进程中读取。"""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
from time import perf_counter

import httpx

from after_sales_agent.evaluation.shop_budget import FLASH, ShopLedger
from after_sales_agent.evaluation.shop_gate import ShopGate
from after_sales_agent.evaluation.knowledge_live import parse_knowledge_key
from after_sales_agent.telemetry.call_logging import get_call_context


class PilotGate(ShopGate):
    """沿用统一预算和回执校验，仅保存耗时、返回状态与合成题结构化结果。"""

    async def handle_async_request(self, request):
        start = perf_counter()
        ctx = get_call_context()
        record = dict(call=ctx.call_id, phase=ctx.node_name)
        try:
            response = await super().handle_async_request(request)
            record["http"] = response.status_code
            choice, = response.json()["choices"]
            record["finish"] = choice["finish_reason"]
            try:
                parsed = json.loads(choice["message"]["content"])
                record["object"] = isinstance(parsed, dict)
                if record["object"] and ctx.node_name == "shop_answer":
                    record["answer"] = parsed
            except (ValueError, TypeError):
                record["object"] = False
            return response
        finally:
            record["ms"] = round(1000 * (perf_counter() - start), 1)
            with Path("pilot.jsonl").open("a") as stream:
                print(json.dumps(record, ensure_ascii=False), file=stream)


def create():
    from s6_eval_fixtures import WORK
    run = Path.cwd()
    if (run.parent != WORK.resolve() or os.environ.get("SHOP_ACCEPTANCE_RUN_ID") != run.name
            or os.environ.get("SHOP_REHEARSAL_MODEL") != FLASH or not (run / "target.json").is_file()
            or os.environ.get("AGENT_MODEL_PROVIDER") != "mock"
            or not re.fullmatch(r"http://127\.0\.0\.1:\d+", os.environ["JAVA_BUSINESS_API"])
            or Path(os.environ["AGENT_CHECKPOINT_DB"]) != run / "store.sqlite"
            or Path(os.environ["KNOWLEDGE_INDEX_PATH"]) != run / "index"):
        raise RuntimeError("ISOLATED_FLASH_PILOT_REQUIRED")
    from after_sales_agent.api import app
    ledger = ShopLedger(run / "budget.sqlite", run.name, chat_model=FLASH, flash_pilot=True)
    key = parse_knowledge_key((Path(__file__).resolve().parents[1] / "agent/.env").read_text())
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
    app.state.shop_budget = PilotGate(ledger, transport, None, key)
    os.environ.update(AGENT_MODEL_PROVIDER="qwen", STOREFRONT_CHAT_MODE="true", STOREFRONT_DOCUMENT_RAG="true",
                      AI_CALL_LOG_ENABLED="true", UNIFIED_INTENT_ENABLED="true")
    return app


def summarize(run):
    """仅读取已结束的账本和浏览器记录，失败批次仍保留未结预留。"""
    path = run / "budget.sqlite"
    batch = ShopLedger.snapshot(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute(
            "SELECT call_id,turn_id,phase,inputs,outputs,held,actual,settled FROM dispatch ORDER BY rowid")]
    turns = [json.loads(p.read_text())["done"] for p in sorted(run.glob("turn-*.json"))]
    audit = run / "audit.json"
    complete = bool(batch["closed"] and not batch["stop"] and not batch["pending"] and len(turns) == 3
                    and batch["by_phase"]["plan"] == 3 and audit.exists()
                    and json.loads(audit.read_text()) == dict(count=len(rows), unchanged=True))
    summary = dict(batch=batch, calls=rows, browser_ms=turns, complete=complete)
    (run / "pilot-summary.json").write_text(json.dumps(summary, indent=2))
    print("Flash 试测", batch, "浏览器整轮毫秒", turns)
    if not complete:
        raise RuntimeError("FLASH_PILOT_INCOMPLETE")
    score_pilot(run, rows)


def score_pilot(run, rows):
    """按冻结评分标准回放，检索次数来自 SSE，不计入供应商调用。"""
    import csv
    from shop_rehearsal_report import BATCH, read, score

    with (BATCH / "cases.tsv").open() as src:
        cases = list(csv.DictReader(src, delimiter="\t"))[:3]
    with (BATCH / "scores.tsv").open() as src:
        header = next(csv.reader(src, delimiter="\t"))
    header[17] = "本地检索次数"
    observations = [json.loads(line) for line in (run / "pilot.jsonl").read_text().splitlines()]
    records = {r["call"]: r for r in observations}
    assert len(records) == len(observations) == len(rows)
    for r in rows:
        observed = records[r["call_id"]]
        assert observed["phase"] == "shop_" + r["phase"] and observed["http"] == 200
        assert r["held"] == 7975936 and r["actual"] == 8*r["inputs"] + 27*r["outputs"] and r["settled"]
    steps = read(run / "steps.json")
    versions = read(run / "versions.json")
    scores = []
    seen = set()
    for i, case in enumerate(cases):
        assert len(steps) == 3 and steps[i]["text"] == case["顾客原话"]
        data = read(run / f"turn-{i+1}.json")
        turn = data["events"][0]["turn_id"]
        calls = [r for r in rows if r["turn_id"] == turn]
        assert turn not in seen and calls
        seen.add(turn)
        phases = [r["phase"] for r in calls]
        phases.extend("query" for e in data["events"] if e["type"] == "knowledge_search_result")
        model = next((records[r["call_id"]].get("answer", {}) for r in calls if r["phase"] == "answer"), {})
        scores.append(score(case, data, versions[case["店铺"]], phases, model))
    assert seen == {r["turn_id"] for r in rows}
    with (run / "pilot-scores.tsv").open("w", newline="") as out:
        csv.writer(out, delimiter="\t").writerows([header, *scores])
