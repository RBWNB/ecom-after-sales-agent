"""仅用于另行授权的Flash 试测与全量验收。密钥仅在独立 Agent 子进程中读取。"""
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

    async def drained(self):
        expected = await super().drained()
        if self.inherited and not getattr(self, "_verified_parent", False):
            logs = {t: await self.records(t) for t in self.ledger.turns()}
            with self.ledger.transaction() as db:
                for t, records in logs.items():
                    self.ledger.match(db.execute("SELECT * FROM dispatch WHERE turn_id=? ORDER BY call_id",
                                                 (t,)).fetchall(), records)
            # 首次派发前独占本次续测，禁止并行或重复消费父批余额。
            claim = self.ledger.path.parent.parent / (os.environ["FLASH_PARENT"] + ".continuation")
            with claim.open("x") as stream:
                stream.write(self.ledger.run_id)
            self._verified_parent = True
        return expected

    def observe_search(self, search):
        """仅记录检索时已准入的合成文档标识与原文摘要，避免按最终引文反推召回。"""
        from hashlib import sha256

        async def observed(*args, **kwargs):
            result = await search(*args, **kwargs)
            refs = [{"version": s["card"]["version_id"], "chunk": s["card"]["chunk_id"],
                     "digest": sha256(s["context"]["text"].encode()).hexdigest()}
                    for s in result.get("contexts", [])]
            with Path("retrieval.jsonl").open("a") as stream:
                print(json.dumps(dict(turn=get_call_context().turn_id, refs=refs)), file=stream)
            return result
        return observed

    async def handle_async_request(self, request):
        start = perf_counter()
        ctx = get_call_context()
        record = dict(call=ctx.call_id, phase=ctx.node_name)
        try:
            response = await super().handle_async_request(request)
            record["http"] = response.status_code
            if ctx.node_name in ("shop_document", "shop_query"):
                record["dimension"] = len(response.json()["output"]["embeddings"][0]["embedding"])
                return response
            if self.ledger.flash_live and ctx.node_name == "shop_answer":
                from hashlib import sha256
                payload = json.loads(json.loads(request.content)["messages"][-1]["content"])
                record["sent"] = [sha256(s["text"].encode()).hexdigest() for s in payload["sources"]]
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
            with Path("live.jsonl" if self.ledger.flash_live else "pilot.jsonl").open("a") as stream:
                print(json.dumps(record, ensure_ascii=False), file=stream)


def create_live():
    return create(live=True)


def create(*, live=False):
    from s6_eval_fixtures import WORK
    run = Path.cwd()
    parent = os.environ.get("FLASH_PARENT") if live else None
    target = WORK / parent if parent else run
    if (run.parent != WORK.resolve() or os.environ.get("SHOP_ACCEPTANCE_RUN_ID") != run.name
            or os.environ.get("SHOP_REHEARSAL_MODEL") != FLASH or not (target / "target.json").is_file()
            or os.environ.get("AGENT_MODEL_PROVIDER") != "mock"
            or not re.fullmatch(r"http://127\.0\.0\.1:\d+", os.environ["JAVA_BUSINESS_API"])
            or Path(os.environ["AGENT_CHECKPOINT_DB"]) != run / "store.sqlite"
            or Path(os.environ["KNOWLEDGE_INDEX_PATH"]) != run / "index"):
        raise RuntimeError("ISOLATED_FLASH_PILOT_REQUIRED")
    from after_sales_agent.api import app
    ledger = ShopLedger(run / "budget.sqlite", run.name, chat_model=FLASH, flash_pilot=not live, flash_live=live)
    key = parse_knowledge_key((Path(__file__).resolve().parents[1] / "agent/.env").read_text())
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
    app.state.shop_budget = PilotGate(ledger, transport, None, key)
    if parent:
        app.state.shop_budget.inherited = inherit(target, ledger)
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


# 只允许单独授权的固定快照。按哈希、已结金额、分阶段笔数和原停测事件共同校验。
CONTINUATIONS = {
    "0b5ebcfb-524c-48d3-87dd-3f7d5d75791b": (
        "72906e91195ccfdd9eb6f19a8386e570639fe98af80e5749543ad23cf4a23941",
        65801, dict(document=2, plan=4, answer=2, query=4), "UNVERIFIED_STATEMENT"),
    "c814c472-e3fd-47f2-966a-02e2b55ca99d": (
        "fd65c7577ebd2dfbc70c481a2162fe684387b0ca989568951989f809e9b41f52",
        505386, dict(document=2, plan=29, answer=18, query=25), "invalid_combination"),
}


def verify_parent(parent):
    """限定本次授权的封账快照，不开放任意停测账本的重启。"""
    from hashlib import sha256
    from s6_eval_fixtures import WORK
    assert parent.name in CONTINUATIONS and parent.parent == WORK and parent.resolve() == parent
    digest, spent, phases, reason = CONTINUATIONS[parent.name]
    path = parent / "budget.sqlite"
    assert sha256(path.read_bytes()).hexdigest() == digest
    state = ShopLedger.snapshot(path)
    assert state["closed"] and not state["pending"] and not state["stop"] and state["chat_model"] == FLASH
    assert state["calls"] == sum(phases.values()) and state["settled_units"] == spent and state["run_id"] == parent.name
    assert state["by_phase"] == phases
    if reason == "invalid_combination":
        last = json.loads((parent / f"turn-{phases['plan']}.json").read_text())
        assert any(e["type"] == "knowledge_evidence_result" and e["status"] == "verification_error"
                   and e["reason_code"] == reason for e in last["events"])
    return path


def prepare_continuation(parent, run):
    """仅复制本批的索引、合成试题、状态及已完成轮次证据，原报告和原账本不覆盖。"""
    import shutil
    from check_shop_acceptance import read_table
    verify_parent(parent)
    _, _, phases, reason = CONTINUATIONS[parent.name]
    offset = phases["plan"]
    steps = json.loads((parent / "steps.json").read_text())
    assert [s["text"] for s in steps] == [c["顾客原话"] for c in read_table("cases.tsv")]
    assert steps[offset]["order"] not in {s["order"] for s in steps[:offset]}
    assert len(list(parent.glob("turn-*.json"))) == offset
    for name in ("index", "originals"):
        shutil.copytree(parent / name, run / name)
    with closing(sqlite3.connect((parent / "store.sqlite").as_uri()+"?mode=ro", uri=True)) as old:
        with closing(sqlite3.connect(run / "store.sqlite")) as new:
            old.backup(new)
    for name in ("steps.json", "versions.json", "retrieval.jsonl", "live.jsonl"):
        shutil.copyfile(parent / name, run / name)
    for i in range(1, offset + 1):
        for kind in ("turn", "sse"):
            name = f"{kind}-{i}.json"
            shutil.copyfile(parent / name, run / name)
    (run / "parent.json").write_text(json.dumps(dict(parent=parent.name, reason=reason, offset=offset)))
    return sum(phases.values())


def inherit(parent, ledger):
    path = verify_parent(parent)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as old, ledger.transaction() as db:
        rows = old.execute("SELECT * FROM dispatch ORDER BY rowid").fetchall()
        assert ledger.flash_live and len(rows) == sum(CONTINUATIONS[parent.name][2].values()) and not db.execute("SELECT 1 FROM dispatch").fetchone()
        db.executemany("INSERT INTO dispatch VALUES (" + ",".join("?" for _ in rows[0]) + ")", rows)
    return len(rows)
