"""只读核对真实批次，使用冻结评分表，保留未完成题和未结预留。"""
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from after_sales_agent.evaluation.shop_budget import FLASH, VECTOR, LIMIT, ShopLedger
from shop_rehearsal_report import BATCH, read, score, business_receipt


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def summarize(run):
    run = Path(run)
    path = run / "budget.sqlite"
    batch = ShopLedger.snapshot(path)
    print("Flash 全量账本", batch, flush=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute("SELECT * FROM dispatch ORDER BY rowid")]
    logs = lines(run / "live.jsonl")
    records = {r["call"]: r for r in logs}
    peak = spent = 0
    for r in rows:
        peak = max(peak, spent + r["held"])
        chat = r["phase"] in ("plan", "answer")
        assert (r["model"], r["bound"], r["held"]) == ((FLASH, 991808, 7975936) if chat else (VECTOR, 8192, 40960))
        assert r["bound_basis"] == "provider_max" and len(r["request_digest"]) == 64
        if r["settled"]:
            record = records[r["call_id"]]
            assert record["http"] == 200 and record["phase"] == "shop_" + r["phase"]
            assert chat or record["dimension"] == 1024
            assert r["actual"] == (r["inputs"]*8 + r["outputs"]*27 if chat else r["inputs"]*5)
            spent += r["actual"]
    assert peak <= LIMIT and spent == batch["settled_units"]
    with (BATCH / "cases.tsv").open() as src:
        cases = list(csv.DictReader(src, delimiter="\t"))
    with (BATCH / "scores.tsv").open() as src:
        header, *scores = list(csv.reader(src, delimiter="\t"))
    versions = read(run / "versions.json") if (run / "versions.json").exists() else {}
    steps = read(run / "steps.json") if (run / "steps.json").exists() else []
    threads, turns = {}, set()
    java = 0
    for i, case in enumerate(cases):
        file = run / f"turn-{i+1}.json"
        if not file.exists():
            scores[i][1] = "未完成"
            continue
        data = read(file)
        event = data["events"][0]
        turn, thread = event["turn_id"], event["thread_id"]
        assert steps[i]["text"] == case["顾客原话"] and turn not in turns
        turns.add(turn)
        assert threads.setdefault(case["会话"], thread) == thread
        calls = [r for r in rows if r["turn_id"] == turn and r["settled"]]
        model = next((records[r["call_id"]].get("answer", {}) for r in calls if r["phase"] == "answer"), {})
        scores[i] = score(case, data, versions[case["店铺"]], [r["phase"] for r in calls], model)
        if 24 <= i <= 28:
            page = "\n".join(r["text"] for r in data["after"] if r["role"] == "assistant")
            java += int(steps[i]["order"] in page and business_receipt(data["events"], page, case["编号"])[1])
    with (run / "live-scores.tsv").open("w", newline="") as out:
        csv.writer(out, delimiter="\t").writerows([header, *scores])
    audit = read(run / "audit.json") if (run / "audit.json").exists() else {}
    complete = bool(batch["closed"] and not batch["stop"] and not batch["pending"]
                    and len(turns) == 47 and len(set(threads.values())) == 30
                    and batch["by_phase"]["plan"] == 47 and batch["by_phase"]["document"] == 2
                    and len(rows) == len(logs) == len(records) == len({r["supplier_id"] for r in rows})
                    and audit == dict(count=len(rows), unchanged=True))
    result = dict(batch=batch, complete=complete, peak_units=peak, java_ok=java, finished=len(turns),
                  passed=sum(r[1] == "通过" for r in scores))
    (run / "live-summary.json").write_text(json.dumps(result, indent=2))
    print("全量核对", complete, "完成", len(turns), "自动评分通过", result["passed"])
    if not complete:
        raise RuntimeError("FLASH_LIVE_INCOMPLETE")
    recall_table(run)
    return result


def recall_table(run):
    """独立核实候选与回答输入的摘要。只适用于冻结的两店各单篇单段语料。"""
    from hashlib import sha256
    from shop_rehearsal_report import GUIDE, CONTROL

    with (BATCH / "cases.tsv").open() as src:
        cases = list(csv.DictReader(src, delimiter="\t"))
    versions = read(run / "versions.json")
    traces = lines(run / "retrieval.jsonl")
    retrievals = {t["turn"]: t["refs"] for t in traces}
    assert len(traces) == len(retrievals)
    calls = {o["call"]: o for o in lines(run / "live.jsonl")}
    with closing(sqlite3.connect((run / "budget.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        answers = {t: calls[c] for t, c in db.execute("SELECT turn_id,call_id FROM dispatch WHERE phase='answer'")}
        queries = {t for t, in db.execute("SELECT turn_id FROM dispatch WHERE phase='query'")}
    rows = []
    for i, case in enumerate(cases, 1):
        data = read(run / f"turn-{i}.json")
        turn = data["events"][0]["turn_id"]
        metrics = next((e["metrics"] for e in data["events"] if e["type"] == "knowledge_evidence_result"), {})
        raw = (GUIDE if case["店铺"] == "岚屿" else CONTROL).strip()
        digest = sha256(raw.encode()).hexdigest()
        version = versions[case["店铺"]]
        refs = retrievals.get(turn, [])
        assert all(r["digest"] == digest and r["version"] == version and
                   r["chunk"].startswith(version+":") for r in refs)
        sent = answers.get(turn, {}).get("sent", [])
        assert all(h == digest for h in sent) and (not sent or refs)
        assert len(refs) == metrics.get("candidate_count", 0) and len(sent) == metrics.get("sent_count", 0)
        anchor = case["必引原文锚点"]
        required = anchor != "—"
        hit = int(bool(refs) and anchor in raw) if required else "—"
        rows.append([case["编号"], int(turn in queries), metrics.get("vector_count", 0),
                     metrics.get("lexical_count", 0), metrics.get("fused_count", 0), len(refs),
                     len(sent), hit, metrics.get("parallel_search_ms", "—"),
                     metrics.get("embedding_ms", "—"), metrics.get("generation_ms", "—")])
    with (run / "recall.tsv").open("w", newline="") as out:
        csv.writer(out, delimiter="\t").writerows([["编号", "查询调用", "向量候选", "关键词候选", "融合候选",
              "核验后候选", "送回答模型", "必引召回", "并行检索毫秒", "向量请求毫秒", "生成毫秒"], *rows])
    return rows
