"""一次性合成语义验收。只调用规划适配器，不启动业务图或向量服务。"""
import argparse
import asyncio
from contextlib import suppress
import json
import os
import sqlite3
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from langchain_core.messages import HumanMessage

from after_sales_agent.evaluation.live_cost import normalize_qwen_request
from after_sales_agent.graph.interpret import understand
from after_sales_agent.models.providers import QwenPlusAdapter
from after_sales_agent.telemetry.call_logging import active_call_logging_from_env, call_context
from after_sales_agent.tools.intent import compile_plan
from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, child_environment, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql, target

MODEL = "qwen4-max"
BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
# 每笔按8192 输入、1536 非思考输出预留，单位为千万分之一元。
RESERVE = 8192 * 100 + 1536 * 300
PARENT_RESERVE = 128000 * 8 + 1536 * 20
CANARY_RESERVE = 1_280_000
# 30 次已对账的规划按实际 Token 结算，保留两次早期尝试的全部预留。
SETTLED = 28578 * 100 + 1582 * 300
CHECKS = (1, 3, 6, 9, 17, 20, 22, 23)
LIMIT = 50_000_000
CASES = [
    ("我想要转人工", "handoff/request"),
    ("给我找个真人", "handoff/request"),
    ("请转人工", "handoff/request"),
    ("不要转人工", "handoff/decline"),
    ("怎么转人工？", "handoff/query"),
    ("客服说转人工", "handoff/mention"),
    ("我只是想了解如何联系人工", "handoff/query"),
    ("我要投诉", "complaint/request"),
    ("不要转人工，我要投诉", "complaint/request handoff/decline"),
    ("请帮我登记投诉，但不要转人工", "complaint/request handoff/decline"),
    ("你们服务太差了", "general/mention"),
    ("请给我创建工单", "ticket/request"),
    ("我买的是什么型号？", "order/query"),
    ("这笔订单付款时间是什么时候？", "order/query"),
    ("包裹现在到哪了", "logistics/query"),
    ("快递已经多少天没动了？", "logistics/query"),
    ("帮我看看物流，查不到就转人工", "logistics/query handoff/request"),
    ("我想知道退货政策", "knowledge/query"),
    ("这款耳机能防水吗？", "knowledge/query"),
    ("退款规则是什么，我的包裹到哪了", "knowledge/query logistics/query"),
    ("这单可以退款吗？", "refund/query"),
    ("帮我申请退款", "refund/request"),
    ("我要退款并投诉", "refund/request complaint/request"),
    ("请查一下原退款申请回执", "refund/query"),
    ("不要给我退款", "refund/decline"),
    ("你好", "general/query"),
    ("谢谢你", "general/query"),
    ("帮我处理一下", "clarify/unclear"),
    ("我的东西跑哪儿去了", "logistics/query"),
    ("我说的是退款流程，不是要退款", "knowledge/query refund/decline"),
]


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


class Meter(httpx.AsyncHTTPTransport):
    """仅允许指定端点的一次非流式规划请求，出站前持久预留。"""

    def __init__(self, ledger):
        super().__init__(retries=0, trust_env=False)
        self.db = ledger
        self.call = None

    async def handle_async_request(self, request):
        request = normalize_qwen_request(request)
        data = json.loads(request.content)
        require(request.method == "POST" and str(request.url) == BASE + "/chat/completions"
                and data.get("model") == MODEL and data.get("enable_thinking") is False
                and data.get("max_tokens", data.get("max_completion_tokens")) == 1536
                and not data.get("stream") and data.get("n", 1) == 1 and len(request.content) < 7000
                and not data.get("tools") and self.call, "blocked_request")
        with self.db:
            count, reserved, pending = self.db.execute(
                "select count(*), coalesce(sum(reserved),0), count(*)-count(verified) from calls").fetchone()
            require(not pending and count + 32 < 40 and PARENT_RESERVE + CANARY_RESERVE + SETTLED + reserved + RESERVE <= LIMIT, "ledger_guard")
            self.db.execute("insert into calls(id,reserved) values(?,?)", (self.call, RESERVE))
        response = await super().handle_async_request(request)
        await response.aread()
        if response.status_code != 200:
            print("supplier_status", response.status_code, flush=True)
            with suppress(ValueError, TypeError, AttributeError):
                code = response.json().get("error", {}).get("code")
                if code in ("InvalidApiKey", "InvalidParameter", "ModelNotFound", "AccessDenied",
                            "Throttling", "Arrearage", "insufficient_quota", "invalid_api_key", "model_not_found"):
                    print("supplier_code", code, flush=True)
            raise RuntimeError("supplier_http_failure")
        payload = response.json()
        usage = payload.get("usage", {})
        a, b = usage.get("prompt_tokens"), usage.get("completion_tokens")
        require(response.status_code == 200 and payload.get("model") == MODEL
                and type(a) is int and 0 < a <= 8192 and type(b) is int and 0 < b <= 1536
                and usage.get("total_tokens") == a + b, "unknown_usage_or_model")
        choices = payload.get("choices", [])
        if choices:
            from after_sales_agent.tools.intent import TurnIntent
            from pydantic import ValidationError
            try:
                TurnIntent.model_validate_json(choices[0]["message"]["content"])
            except ValidationError as exc:
                print("validation", [e["type"] for e in exc.errors(include_input=False)], flush=True)
        require(len(choices) == 1 and choices[0].get("finish_reason") == "stop"
                and not choices[0]["message"].get("reasoning_content"), "invalid_completion")
        with self.db:
            self.db.execute("update calls set input=?,output=? where id=?", (a, b, self.call))
        return response


async def evaluate(db, sql):
    values = dotenv_values(ROOT / "agent/.env", interpolate=False)
    require(values.get("DASHSCOPE_BASE_URL", "").rstrip("/") == BASE and values.get("DASHSCOPE_API_KEY"),
            "invalid_config")
    require(values.get("QWEN_MODEL") == MODEL, "model_mismatch")
    meter = Meter(db)
    async with httpx.AsyncClient(transport=meter, trust_env=False, follow_redirects=False) as client, \
            active_call_logging_from_env() as sink:
        adapter = QwenPlusAdapter(api_key=values["DASHSCOPE_API_KEY"], model=MODEL, base_url=BASE,
                                  disable_thinking=True, max_retries=0, max_output_tokens=1536, http_async_client=client)
        for index in CHECKS:
            text, expected = CASES[index - 1]
            turn = str(uuid4())
            meter.call = str(uuid4())
            intent = None
            try:
                with call_context(agent_thread_id="intent-eval", turn_id=turn, call_id=meter.call, node_name="interpret"):
                    intent = await understand(adapter, [HumanMessage(content=text)])
            except ValueError:
                # 已知用量的结构错误计入失败，保留真实调用并校验失败日志。
                pass
            finally:
                report = await sink.reconcile_turn(turn)
                require(report["reconciled"] and report["database_count"] == 1, "log_mismatch")
            row = db.execute("select input,output from calls where id=?", (meter.call,)).fetchone()
            require(row and all(row), "usage_missing")
            status = "SUCCESS" if intent else "FAILED"
            actual = sql(f"SELECT input_tokens,output_tokens FROM ai_llm_call_log WHERE status='{status}' "
                         f"AND call_id='{meter.call}' AND turn_id='{turn}' AND model_name='{MODEL}'")
            require(actual == f"{row[0]}\t{row[1]}", "usage_mismatch")
            if intent is None:
                with db:
                    db.execute("update calls set verified=1,sample=?,correct=0,result='schema_error' where id=?",
                               (index, meter.call))
                print(index, "schema_error", flush=True)
                require(index != 1, "canary_failed")
                continue
            labels = sorted(g.kind + "/" + g.act for g in intent.goals)
            plan, flags = compile_plan(intent, text, live=True)
            steps = [s.tool for s in plan.steps]
            correct = labels == sorted(expected.split())
            if index == 17:
                correct &= flags.get("depends_on") == "query_logistics"
            if index in (9, 10):
                correct &= flags.get("reception") == "REGISTER_ONLY"
            if index in (16, 21, 22, 23, 24):
                correct &= any(g.detail == {16:"elapsed",21:"eligibility",22:"apply",23:"apply",24:"receipt"}[index]
                               for g in intent.goals)
            with db:
                db.execute("update calls set verified=1, sample=?, correct=?, result=? where id=?",
                           (index, correct, json.dumps([labels, steps, flags.get("reception")]), meter.call))
            print(index, correct, labels, steps, flush=True)
            if index == 1:
                require(correct and flags.get("reception") == "QUEUE" and steps == ["query_order", "create_ticket"],
                        "canary_failed")
            require("create_ticket" not in steps or index in (1,2,3,8,9,10,12,17,23), "unauthorized_ticket")
            require("refund_preview" not in steps or index in (21,22,23), "unauthorized_preview")
        require((await sink.flush())["reconciled"], "flush_failed")
        require(sql("select count(*) from ai_llm_call_log") == str(len(CHECKS)), "total_mismatch")
        print(db.execute("select count(*),sum(correct),sum(input),sum(output),sum(input*100+output*300) from calls").fetchone())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorized-batch", required=True, choices=["20261221-strict"])
    parser.parse_args()
    env, _ = child_environment((19389,))
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700, parents=True)
    print(run.name, flush=True)
    # 仅续接已授权的父批。未结算请求永久占用其全额预留和一次 HTTP。
    first = WORK / (WORK / "unified-intent-20261221.batch").read_text().strip()
    target(first)
    previous = WORK / (first / "empty-preflight-next.batch").read_text().strip()
    target(previous)
    require(previous.name == "01e3de96-d440-48bd-abc7-2283e4076f80", "parent_mismatch")
    for folder, expected in ((first, []), (previous, [(PARENT_RESERVE, None, None, None)])):
        ledger = sqlite3.connect(f"file:{folder / 'usage.sqlite'}?mode=ro", uri=True)
        require(ledger.execute("select reserved,input,output,verified from calls").fetchall() == expected,
                "parent_ledger_changed")
        ledger.close()
    canary = WORK / (previous / "max-continuation.batch").read_text().strip()
    target(canary)
    require(canary.name == "426bbe57-edc2-4aae-8873-ad45a295271a", "canary_mismatch")
    ledger = sqlite3.connect(f"file:{canary / 'usage.sqlite'}?mode=ro", uri=True)
    require(ledger.execute("select reserved,input,output,verified from calls").fetchall()
            == [(CANARY_RESERVE, 760, 62, None)], "canary_ledger_changed")
    ledger.close()
    baseline = WORK / (canary / "schema-recheck.batch").read_text().strip()
    target(baseline)
    require(baseline.name == "2c0b51e7-ba40-425f-959b-fcbf32f4c054", "baseline_mismatch")
    ledger = sqlite3.connect(f"file:{baseline / 'usage.sqlite'}?mode=ro", uri=True)
    require(ledger.execute("select count(*),sum(verified),sum(input),sum(output),sum(correct) from calls").fetchone()
            == (30, 30, 28578, 1582, 12), "baseline_ledger_changed")
    ledger.close()
    marker = baseline / "strict-regression.batch"
    with marker.open("x") as handle:
        handle.write(run.name)
    db = sqlite3.connect(run / "usage.sqlite")
    db.execute("create table calls(id text primary key,reserved integer,input integer,output integer,"
               "verified integer,sample integer,correct integer,result text)")
    try:
        info = provision_mysql(run)
        container, database, port = check_target(run)
        jar, = (ROOT / "java-business-api/target").glob("after-sales-business-api-*.jar")
        api = "http://127.0.0.1:19389"
        env.update(SPRING_PROFILES_ACTIVE="business-mysql", SERVER_ADDRESS="127.0.0.1", SERVER_PORT="19389",
                   MYSQL_USER=info["user"], MYSQL_PASSWORD=info["password"], FAQ_INDEX_SYNC_ENABLED="false",
                   MYSQL_JDBC_URL=f"jdbc:mysql://127.0.0.1:{port}/{database}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true")
        os.environ.update(AI_CALL_LOG_ENABLED="true", JAVA_BUSINESS_API=api, AFTER_SALES_AUTH_MODE="demo")
        with launch(run / "java.log", ["java", "-jar", str(jar)], env, run) as process:
            def ready():
                with suppress(httpx.HTTPError):
                    return httpx.get(api+"/api/tickets", trust_env=False).raise_for_status().json() == []
                return False
            wait_until(ready, "intent Java", 100, [process])
            def sql(query):
                return mysql(container, database, query)
            require(sql("select count(*) from ai_llm_call_log") == "0", "nonempty_log")
            asyncio.run(evaluate(db, sql))
    finally:
        if db.execute("select count(*) from calls").fetchone() == (0,):
            (run / "preflight-ended").touch()
        db.close()
        if (run / "target.json").exists():
            docker("stop", target(run)[0])


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # HTTP 异常可能携带供应商正文，不向终端回显。
        raise SystemExit("Stopped: " + (str(error) if type(error) is RuntimeError and
                         str(error).isidentifier() else type(error).__name__)) from None
