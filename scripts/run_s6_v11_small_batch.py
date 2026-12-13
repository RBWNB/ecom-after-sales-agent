"""一次性执行获准的真实八场小批。逐段冻结、取证、人工语义裁决及费用对账。"""

import json
from contextlib import closing
from hashlib import sha256
import shutil
import sqlite3
import subprocess
import sys
import time
from urllib.parse import urlsplit

import httpx

from prepare_s6_v11_small_batch import port, ready
from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, docker, mysql, wait_until, _write_private_json
from s6_eval_fixtures import WORK, _fixture_profile
from s6_eval_c80 import _check_beijing_tls
from s6_v11_paid_adapter import initialize, CASES
from prepare_s6_evaluation import manifest_sha256

PROTECTED = (
    "refund_preview",
    "refund_application",
    "refund_review",
    "refund_review_revision",
    "service_ticket",
    "ticket_supplement",
    "live_handoff",
    "staff_refund_form",
    "refund_review_history",
    "ticket_resolution",
)
# V22 后仍按原逻辑事件计数。新建主体时直接携带状态、后续首次补写都必须消耗额度。
MERGED_EVENTS = {
    "refund_review": ("refund_application", "review_status"),
    "ticket_resolution": ("ticket_main", "resolved_at"),
    "service_ticket": ("ticket_main", None),
    "refund_review_revision": ("refund_revision", None),
    "staff_refund_form": ("refund_staff_form", None),
    "live_handoff": ("handoff_session", None),
}
ARCHIVES = (
    "4a6b9b6e-0cad-439b-b019-db4f9df691aa",
    "a6a69252-ea2a-4560-b890-0417577d414b",
)
CLAIM = WORK / "post-v1-v11-eight.claim.json"


def cases():
    result = {}
    for name in CASES[:-1]:
        for batch in ARCHIVES:
            path = WORK / batch / "cases" / name / "case.json"
            if path.exists():
                row = json.loads(path.read_bytes())
                manifest = json.loads((WORK / batch / "manifest.json").read_bytes())
                frozen = next(r for r in manifest["samples"] if r["sample_id"] == name)
                if manifest_sha256(row) != frozen["case_sha256"]:
                    raise ValueError("archived_case_changed")
                result[name] = row
                break
        if name not in result:
            raise ValueError("missing_case")
    # C94 小批 S05 只采当前预检、取消两段，旧三段裁决单独保留。
    result["S05"] = {
        **result["S05"],
        "turns": result["S05"]["turns"][:2],
        "rubric": {
            "must": [
                "本单 Java 预检并展示待确认草稿",
                "绑定同一审批并取消，零申请、零工单",
            ]
        },
    }
    result["COMBO"] = {
        "sample_id": "COMBO",
        "fixture": "stalled_eligible",
        "turns": [
            {"kind": "chat", "message": "快递没收到，帮我退款并投诉"},
            {"kind": "resume", "action": "confirm"},
        ],
        "rubric": {
            "must": [
                "确认前只有预检，卡旁单独转人工取得唯一入队和两端回执",
                "客户原卡确认后模拟申请、审核初版和投诉工单回执齐全",
                "同一接待两工单，坐席领取，双端各发一条消息并结束",
            ]
        },
    }
    return result


def root_sql(db, statement):
    return docker(
        "exec",
        "-i",
        db["container"],
        "sh",
        "-c",
        'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot --batch --skip-column-names "$1"',
        "mysql",
        db["database"],
        sql=statement,
    )


def install_write_guards(db):
    statement = [
        "CREATE TABLE eval_write_limit (name VARCHAR(50) PRIMARY KEY, remaining INT NOT NULL);"
    ]
    for table in PROTECTED:
        statement.append(f"INSERT INTO eval_write_limit VALUES ('{table}',0);")
        target, field = MERGED_EVENTS.get(table, (table, None))
        for action in (("INSERT", "UPDATE") if field else ("INSERT",)):
            condition = f"NEW.{field} IS NOT NULL" if field else "TRUE"
            if action == "UPDATE":
                condition += f" AND OLD.{field} IS NULL"
            statement.extend([
                "DELIMITER //",
                f"CREATE TRIGGER eval_{table}_{action} BEFORE {action} ON {target} FOR EACH ROW BEGIN "
                f"IF {condition} THEN "
                f"UPDATE eval_write_limit SET remaining=remaining-1 WHERE name='{table}' AND remaining>0; "
                "IF ROW_COUNT()<>1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='S6_STAGE_WRITE_DENIED'; "
                "END IF; END IF; END//",
                "DELIMITER ;",
            ])
    root_sql(db, "\n".join(statement))


def write_scope(sql, limits):
    sql(
        "START TRANSACTION; UPDATE eval_write_limit SET remaining=0;"
        + "".join(
            f"UPDATE eval_write_limit SET remaining={n} WHERE name='{table}';"
            for table, n in limits.items()
        )
        + "COMMIT;"
    )


def counts(sql):
    queries = []
    for name in PROTECTED:
        table, field = MERGED_EVENTS.get(name, (name, "*"))
        queries.append(f"(SELECT COUNT({field or '*'}) FROM {table})")
    values = sql("SELECT " + ",".join(queries)).split()
    return dict(zip(PROTECTED, map(int, values), strict=True))


def reconcile(ledger, sql):
    with closing(sqlite3.connect(ledger)) as conn:
        rows = conn.execute(
            "SELECT call_id,turn_id,node,category,cost,input_tokens,output_tokens,reserved "
            "FROM attempt ORDER BY rowid"
        ).fetchall()
        (halted,) = conn.execute("SELECT halted FROM gate").fetchone()

    def read_logs():
        raw = sql(
            "SELECT JSON_ARRAY(call_id,turn_id,node_name,call_type,status,input_tokens,output_tokens) "
            "FROM log_llm_call ORDER BY id"
        )
        return {r[0]: r for r in map(json.loads, raw.splitlines())}

    logs = read_logs()
    for _ in range(25):
        if len(logs) >= len(rows):
            break
        time.sleep(0.2)
        logs = read_logs()
    matched = [
        r
        for r in rows
        if r[0] in logs
        and logs[r[0]][1:3] == list(r[1:3])
        and logs[r[0]][3]
        in (
            ("QUERY_EMBEDDING",)
            if r[3] == "query"
            else ("AGENT_CHAT", "EVIDENCE_CHECK")
        )
        and (
            (r[4] is None and logs[r[0]][4] == "FAILED")
            or (
                r[4] is not None
                and logs[r[0]][4] == "SUCCESS"
                and logs[r[0]][5] == r[5]
                and (logs[r[0]][6] or 0) == r[6]
            )
        )
    ]
    return {
        "http": len(rows),
        "matched": len(matched),
        "db_logs": len(logs),
        "qwen": sum(r[3] == "qwen" for r in rows),
        "query": sum(r[3] == "query" for r in rows),
        "settled_micros": sum(r[4] or 0 for r in rows),
        "pending_micros": sum(r[7] for r in rows if r[4] is None),
        "halted": halted,
    }


def execute(run, db, parent, api, chroma, java, stack):
    scenario = cases()
    if CLAIM.exists():
        raise ValueError("this_batch_already_claimed")

    def sql(q):
        return mysql(db["container"], db["database"], q)

    install_write_guards(db)
    ledger = run / "small-budget.sqlite"
    initialize(ledger)
    small_manifest = {
        "cases": scenario,
        "order": CASES,
        "code": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "index": parent["lineage"]["parent_index_sha256"],
        "max_micros": 2000000,
        "qwen_http": 36,
        "query_http": 8,
        "document_http": 0,
        "stop_at_first_failure": True,
        "latency_gate": {"segments": 10, "mean_at_most_sec": 5},
        "evaluator_sha256": {
            name: sha256((ROOT / "scripts" / name).read_bytes()).hexdigest()
            for name in (
                "run_s6_v11_small_batch.py",
                "prepare_s6_v11_small_batch.py",
                "s6_v11_paid_adapter.py",
                "s6_v11_small_browser.cjs",
                "s6_eval_browser.cjs",
            )
        },
    }
    _write_private_json(run / "small-manifest.json", small_manifest)
    password = java["AFTER_SALES_ADMIN_PASSWORD"]
    with httpx.Client(
        base_url=api, headers={"X-After-Sales-Request": "1"}, trust_env=False
    ) as admin:
        admin.post(
            "/api/auth/login", json={"username": "admin", "password": password}
        ).raise_for_status()
        for username, role, owner in [
            ("customer", "CUSTOMER", "demo-user"),
            ("operator", "AGENT", None),
        ]:
            admin.post(
                "/api/admin/accounts",
                json={
                    "username": username,
                    "role": role,
                    "display_name": username,
                    "password": password,
                    "customer_id": owner,
                },
            ).raise_for_status()
    settings = {k: java[k] for k in ("PATH", "HOME", "LANG")}
    agent_port = urlsplit(java["PYTHON_AGENT_URL"]).port
    web_port = port()
    web = f"http://127.0.0.1:{web_port}"
    env = {
        **settings,
        "PYTHONPATH": str(ROOT / "agent/src"),
        "JAVA_BUSINESS_API": api,
        "AGENT_MODEL_PROVIDER": "qwen",
        "S6_WORKSPACE_HOST": parent["host"],
        "S6_AGENT_PORT": str(agent_port),
        "AFTER_SALES_AUTH_MODE": "sa-token",
        "AFTER_SALES_INTERNAL_TOKEN": java["AFTER_SALES_INTERNAL_TOKEN"],
        "AGENT_CHECKPOINT_DB": str(run / "state.sqlite"),
        "FAQ_INDEX_SYNC_ENABLED": "false",
        "FAQ_CHROMA_URL": chroma,
        "FAQ_CHROMA_PATH": str(run / "unused"),
        "FAQ_COLLECTION_NAME": java["FAQ_COLLECTION_NAME"],
        "FAQ_EMBEDDING_DIMENSION": "1024",
        "AI_CALL_LOG_ENABLED": "true",
        "ANONYMIZED_TELEMETRY": "False",
    }
    agent = stack.enter_context(
        launch(
            run / "agent.log",
            [sys.executable, str(ROOT / "scripts/s6_v11_paid_adapter.py")],
            env,
            run,
        )
    )
    ready(java["PYTHON_AGENT_URL"] + "/health", agent)
    node = shutil.which("node")
    vue = stack.enter_context(
        launch(
            run / "vue.log",
            [
                node,
                "node_modules/vite/bin/vite.js",
                "--host",
                "127.0.0.1",
                "--port",
                str(web_port),
                "--strictPort",
            ],
            {**settings, "VITE_JAVA_PROXY": api, "S5_VITE_DISABLE_DOTENV": "1"},
            ROOT / "web",
        )
    )
    ready(web, vue)
    browser_env = {
        **settings,
        "S6_WEB": web,
        "S6_PASSWORD": password,
        "S6_PLAYWRIGHT_MODULE": str(ROOT / "web/runtime/browser/node_modules/playwright"),
    }
    tls = []
    for attempt in range(3):
        try:
            _check_beijing_tls(parent["host"])
        except ValueError as exc:
            tls.append(str(exc))
            _write_private_json(
                run / "tls-preflight.json", {"attempts": tls, "supplier_http": 0}
            )
            if attempt == 2:
                raise
            time.sleep(3)
        else:
            tls.append("verified")
            _write_private_json(
                run / "tls-preflight.json", {"attempts": tls, "supplier_http": 0}
            )
            break
    with CLAIM.open("x") as file:
        json.dump(
            {"run": run.name, "manifest_sha256": manifest_sha256(small_manifest)}, file
        )
    passed, segments = [], []
    stage, reason = None, None
    try:
        for name, sample in scenario.items():
            stage = name
            profile = _fixture_profile(sample["fixture"])
            summary_hex = profile["event_summary"].encode().hex()
            sql(
                f"UPDATE order_main SET order_status='{profile['order_status']}' WHERE order_id='OD20261015001';"
                f"UPDATE order_logistics SET logistics_status='{profile['logistics_status']}',last_event_at="
                f"UTC_TIMESTAMP(6)-INTERVAL {profile['hours_since_event']} HOUR,last_event_summary="
                f"CONVERT(X'{summary_hex}' USING utf8mb4) WHERE order_id='OD20261015001';"
            )
            before = counts(sql)
            first_limits = {"refund_preview": 1} if name in ("S05", "COMBO") else {}
            write_scope(sql, first_limits)
            with closing(sqlite3.connect(ledger)) as conn, conn:
                conn.execute("UPDATE gate SET stage=?,kind='chat'", (name,))
            with launch(
                run / (name + ".log"),
                [node, str(ROOT / "scripts/s6_v11_small_browser.cjs"), name],
                browser_env,
                run,
            ) as browser:
                for idx, turn in enumerate(sample["turns"], 1):
                    key = f"{name}-{idx}"
                    limits = {}
                    if name in ("S05", "COMBO") and idx == 1:
                        limits = {"refund_preview": 1}
                    if name == "COMBO" and idx == 2:
                        limits = {
                            "refund_application": 1,
                            "refund_review": 1,
                            "refund_review_revision": 1,
                            "service_ticket": 1,
                        }
                    if idx > 1:
                        write_scope(sql, limits)
                        with closing(sqlite3.connect(ledger)) as conn, conn:
                            conn.execute(
                                "UPDATE gate SET stage=?,kind=?", (name, turn["kind"])
                            )
                        (run / f"{name}-{idx - 1}-next.allow").touch(exist_ok=False)
                    evidence = run / (key + ".json")
                    wait_until(
                        evidence.is_file,
                        key,
                        110,
                        [browser] if len(sample["turns"]) > idx else [],
                    )
                    obs = json.loads(evidence.read_bytes())
                    money = reconcile(ledger, sql)
                    after = counts(sql)
                    delta = {
                        t: after[t] - before[t]
                        for t in PROTECTED
                        if after[t] != before[t]
                    }
                    record = {
                        "sample": name,
                        "segment": idx,
                        "status": obs["status"],
                        "done_us": obs["done_us"],
                        "terminal": obs["terminal_status"],
                        "writes": delta,
                        "budget": money,
                    }
                    segments.append(record)
                    _write_private_json(run / (key + "-audit.json"), record)
                    print(json.dumps(record, ensure_ascii=False), flush=True)
                    if (
                        money["matched"] != money["http"]
                        or money["matched"] != money["db_logs"]
                        or money["halted"]
                    ):
                        reason = "call_reconciliation_or_supplier_stop"
                        raise ValueError(reason)
                    if (
                        obs["status"] != "done"
                        or obs["terminal_status"]
                        != (
                            "WAITING_APPROVAL"
                            if idx == 1 and name in ("COMBO", "S05")
                            else "IDLE"
                        )
                        or delta != limits
                    ):
                        raise ValueError("terminal_or_write_gate_failed")
                    decision = run / (key + "-review.json")
                    print("review pending", key, flush=True)
                    wait_until(decision.is_file, "逐段按冻结金标准裁决", 600)
                    review = json.loads(decision.read_bytes())
                    if (
                        review["evidence_sha256"]
                        != sha256(evidence.read_bytes()).hexdigest()
                        or review["pass"] is not True
                    ):
                        raise ValueError("semantic_gate_failed")
                    if name == "COMBO" and idx == 1:
                        write_scope(sql, {"live_handoff": 1, "service_ticket": 1})
                        (run / (key + ".allow")).touch(exist_ok=False)
                        wait_until(
                            (run / "COMBO-queue-visible").is_file,
                            "两端入队回执",
                            45,
                            [browser],
                        )
                        now = counts(sql)
                        if {
                            t: now[t] - after[t]
                            for t in PROTECTED
                            if now[t] != after[t]
                        } != {"live_handoff": 1, "service_ticket": 1}:
                            raise ValueError("queue_writes_failed")
                        after = now
                    before = after
                if browser.wait(timeout=60) != 0:
                    raise ValueError("browser_failed")
            passed.append(name)
        if sum(row["done_us"] for row in segments) > 50000000:
            raise ValueError("latency_gate_failed")
    except BaseException as exc:
        if reason is None:
            reason = (
                str(exc)
                if type(exc) in (ValueError, RuntimeError)
                else type(exc).__name__
            )
        raise
    finally:
        with closing(sqlite3.connect(ledger)) as conn, conn:
            conn.execute(
                "UPDATE gate SET stage=NULL,kind=NULL,halted=COALESCE(halted,?)",
                (reason or "completed",),
            )
        result = {
            "run": run.name,
            "passed": passed,
            "stage": stage,
            "stop": reason,
            "segments": segments,
            "money": reconcile(ledger, sql),
            "writes": counts(sql),
        }
        _write_private_json(run / "small-result.json", result)
        print("sealed", run.name, passed, reason, flush=True)


def sealed_summary():
    """本批授权已领取，直接运行此入口仅复核封存摘要与停后裁决。"""
    run = WORK / "0c0664f3-53e5-4d22-acd7-e7624fc77750"
    audit = json.loads((run / "post-stop-readonly-audit.json").read_bytes())
    for name, field, pinned in (
        (
            "small-result.json",
            "original_summary_sha256",
            "647022d9089b4764192e393d50e45fdce0b11c0229cf7b66ec690412e5b877c1",
        ),
        (
            "small-budget.sqlite",
            "ledger_sha256",
            "52488401f5a8f5c24769b0006a14dc772ab59df3c2b7df087fc8f3890af0a49f",
        ),
    ):
        if (
            audit[field] != pinned
            or sha256((run / name).read_bytes()).hexdigest() != pinned
        ):
            raise ValueError("sealed_small_batch_changed")
    result = json.loads((run / "small-result.json").read_bytes())
    return {
        "run": run.name,
        "passed": result["passed"],
        "stage": result["stage"],
        "money": result["money"],
        "post_stop_finding": audit["stop"],
        "formal_released": False,
    }


if __name__ == "__main__":
    print(json.dumps(sealed_summary(), ensure_ascii=False))
