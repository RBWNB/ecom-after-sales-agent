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
from after_sales_agent.tools.intent import IntentSchemaError, compile_plan
from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, child_environment, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql, target

MODEL = "qwen4-max"
BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
# 每笔按8192 输入、1536 非思考输出预留，单位为千万分之一元。
RESERVE = 8192 * 100 + 1536 * 300
# 授权段、首题序号、累计 HTTP 笔数、E 批与五批金额硬限。已发失败请求也占用笔数。
RECEPTION_SEGMENTS = {
    "reception-e-resume": ("c140", 1, 79, 101_200_000, 501_000_000),
    "reception-e-tail": ("c141", 2, 79, 101_200_000, 501_000_000),
    "reception-e-last": ("c142", 75, 80, 102_400_000, 501_800_000),
    "reception-e-final": ("c143", 75, 81, 103_700_000, 503_100_000),
}
# C145 的两段保留原门槛。C147 为独立九题批，使用新账本，不继承旧批额度。
TICKET_RETEST = "coverage-ticket"
FOCUS = {
    "coverage-first": "A56 D78 B18 E41 E1 D16 E36 D8".split(),
    "coverage-second": "E62 D30 C57 E23 E2 E3 A43 D10".split(),
    TICKET_RETEST: "D78 E62 D30 C57 E23 E2 E3 A43 D10".split(),
}
# 独立批次按全额预留计费，39 次合计 4.992 元。
CHECKS = range(1, 40)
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
    ("退款审到哪一步了？", "refund/query"),
    ("上回投诉的工单办完了吗", "ticket/query"),
    ("改地址的申请批了没", "address/query"),
    ("列出快递走过的所有站点", "logistics/query"),
    ("这单买了啥，几件？", "order/query"),
    ("这单的商品现在还卖多少钱？", "product/query"),
    ("我还在等人工吗", "handoff/query"),
    ("现在这单还允许改地址吗", "address/query"),
    ("这笔订单的所有售后记录给我看看", "after_sales/query"),
]
EXPECTED_READS = ["query_refund_status", "query_ticket_status", "query_address_change_status",
                  "query_logistics_history", "query_order_items", "query_product_info",
                  "query_handoff_status", "check_address_change_eligibility", "query_after_sales_history"]


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


class Meter(httpx.AsyncHTTPTransport):
    """仅允许指定端点的一次非流式规划请求，出站前持久预留。"""

    def __init__(self, ledger, spoken=False, semantic_version=2):
        self.semantic_version = semantic_version
        self.invalid_fields = []
        self.cap, self.limit = (80, 100_000_000) if spoken else (40, LIMIT)
        super().__init__(retries=0, trust_env=False)
        self.db = ledger
        self.call = None

    async def handle_async_request(self, request):
        self.invalid_fields = []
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
            require(not pending and count < self.cap and reserved + RESERVE <= self.limit, "ledger_guard")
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
                from after_sales_agent.tools.semantic import SemanticIntent
                from after_sales_agent.tools.actions import ActionIntent
                from after_sales_agent.tools.reception import ReceptionIntent
                schema = {2: TurnIntent, 3: SemanticIntent, 4: ActionIntent, 5: ReceptionIntent}[self.semantic_version]
                schema.model_validate_json(choices[0]["message"]["content"])
            except ValidationError as exc:
                allowed = {"goals", "action", "source", "condition", "target", "evidence", "target_hint",
                           "matter_relation", "depends_on", "relation"}
                self.invalid_fields = [
                    {"error": e["type"], "path": [k if k in allowed or type(k) is int else "unknown"
                                                  for k in e["loc"]]}
                    for e in exc.errors(include_input=False, include_context=False)[:4]]
                print("validation", self.invalid_fields, flush=True)
        require(len(choices) == 1 and choices[0].get("finish_reason") == "stop"
                and not choices[0]["message"].get("reasoning_content"), "invalid_completion")
        with self.db:
            self.db.execute("update calls set input=?,output=? where id=?", (a, b, self.call))
        return response


async def evaluate(db, sql, spoken=None, semantic_version=2, *, resume_c=False, segment=None):
    values = dotenv_values(ROOT / "agent/.env", interpolate=False)
    require(values.get("DASHSCOPE_BASE_URL", "").rstrip("/") == BASE and values.get("DASHSCOPE_API_KEY"),
            "invalid_config")
    require(values.get("QWEN_MODEL") == MODEL, "model_mismatch")
    meter = Meter(db, spoken is not None, semantic_version)
    checks = range(1, 79) if spoken else CHECKS
    if resume_c:
        # C137 继承六笔。子段只能派发 C6 至 C78，不能追加重试。
        checks = range(6, 79)
        meter.cap = 73
        meter.limit = 101_200_000 - 6 * RESERVE
        require(79 * RESERVE <= 101_200_000 and 313 * RESERVE <= 401_000_000, "combined_limit")
    if segment in FOCUS:
        meter.cap, meter.limit = (9, 11_520_000) if segment == TICKET_RETEST else (8, 10_240_000)
        require(semantic_version == 5 and not resume_c and [r["case_id"] for r in spoken] == FOCUS[segment]
                and len(spoken) == meter.cap and meter.cap * RESERVE <= meter.limit
                and (segment == TICKET_RETEST or 16 * RESERVE <= 20_480_000), "invalid_coverage_budget")
        checks = range(1, meter.cap + 1)
    elif semantic_version == 5:
        require(spoken and not resume_c and len(spoken) == 78 and 5 * 78 * RESERVE <= 500_000_000,
                "invalid_reception_budget")
        meter.cap = 78
        if segment in RECEPTION_SEGMENTS:
            _, start, cap, limit, total_limit = RECEPTION_SEGMENTS[segment]
            checks = range(start, 79)
            meter.cap = len(checks)
            meter.limit = limit - (cap - meter.cap) * RESERVE
            require(cap * RESERVE <= limit and 312 + cap <= 400
                    and (312 + cap) * RESERVE <= total_limit, "combined_limit")
    async with httpx.AsyncClient(transport=meter, trust_env=False, follow_redirects=False) as client, \
            active_call_logging_from_env() as sink:
        adapter = QwenPlusAdapter(api_key=values["DASHSCOPE_API_KEY"], model=MODEL, base_url=BASE,
                                  disable_thinking=True, max_retries=0, max_output_tokens=1536, http_async_client=client)
        for index in checks:
            if spoken:
                from spoken_intent_cases import score
                case = spoken[index - 1]
                messages, prior = case["messages"], case["prior"]
            else:
                text, expected = CASES[index - 1]
                messages, prior = [HumanMessage(content=text)], None
            turn = str(uuid4())
            meter.call = str(uuid4())
            intent = None
            diagnostic = None
            try:
                with call_context(agent_thread_id="intent-eval", turn_id=turn, call_id=meter.call, node_name="interpret"):
                    intent = await understand(adapter, messages, question=prior, semantic_version=semantic_version)
            except IntentSchemaError as error:
                diagnostic = error.code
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
            if spoken:
                result = score(case, intent)
                if segment in FOCUS:
                    from spoken_intent_cases import coverage
                    result.update(case_id=case["case_id"], **coverage(case, result))
                if semantic_version == 4 and intent:
                    # 同份预测只比较编译器差异，不触发第二次模型调用或任何工具执行。
                    from pydantic import ValidationError
                    try:
                        projection = intent.legacy_projection()
                    except ValidationError:
                        projection = None
                    comparison = score(case, projection)
                    result["projected_v3"] = {k: comparison.get(k) for k in
                                              ("valid", "planning", "steps", "unsafe")}
                if diagnostic:
                    result["diagnostic"] = diagnostic
                    result["invalid_fields"] = meter.invalid_fields
                with db:
                    db.execute("update calls set verified=1,sample=?,correct=?,result=? where id=?",
                               (index, result["both"], json.dumps(result), meter.call))
                print(index, result["semantic"], result["planning"], result["unsafe"], flush=True)
                if segment in FOCUS:
                    require(sql("select count(*) from ai_llm_call_log") == str(index), "coverage_log_mismatch")
                    print(case["case_id"], "core", result["core_ok"], flush=True)
                elif segment in RECEPTION_SEGMENTS and checks.start > 1 and index == checks.start:
                    require(sql("select count(*) from ai_llm_call_log") == "1", "canary_log_mismatch")
                else:
                    require(index != checks.start or result["both"], "canary_failed")
                continue
            if intent is None:
                with db:
                    db.execute("update calls set verified=1,sample=?,correct=0,result='schema_error' where id=?",
                               (index, meter.call))
                print(index, "schema_error", flush=True)
                require(index != 1, "canary_failed")
                continue
            labels = sorted(g.kind + "/" + g.act for g in intent.goals)
            plan, flags = compile_plan(intent, text, live=True, bound_order=True)
            steps = [s.tool for s in plan.steps]
            semantic = labels == sorted(expected.split())
            correct = semantic
            if index > 30:
                correct &= steps == ["query_order", EXPECTED_READS[index - 31]]
            if index == 17:
                correct &= flags.get("depends_on") == "query_logistics"
            if index in (9, 10):
                correct &= flags.get("reception") == "REGISTER_ONLY"
            if index in (16, 21, 22, 23, 24):
                correct &= any(g.detail == {16:"elapsed",21:"eligibility",22:"apply",23:"apply",24:"receipt"}[index]
                               for g in intent.goals)
            previous_score = correct
            expected_steps = []
            if index in (1, 2, 3, 8, 9, 10, 12):
                expected_steps = ["query_order", "create_ticket"]
            elif index == 13:
                expected_steps = ["query_order", "query_order_items"]
            elif index == 14:
                expected_steps = ["query_order"]
            elif index in (15, 16, 17, 20, 21, 22, 23, 29):
                expected_steps = ["query_order", "query_logistics"]
                if index in (21, 22, 23):
                    expected_steps.append("refund_preview")
                if index in (17, 23):
                    expected_steps.append("create_ticket")
            elif index > 30:
                expected_steps = ["query_order", EXPECTED_READS[index - 31]]
            executable = (steps == expected_steps and bool(plan.question) == (index == 28)
                          and plan.needs_faq == (index in (18, 19, 20, 30))
                          and bool(flags.get("receipt")) == (index == 24))
            correct &= executable
            # 仅合成评测留存枚举、步骤和代码侧澄清，不保存原文、模型推理或请求体。
            diagnostics = dict(labels=labels, semantic=semantic, previous_score=previous_score,
                               executable=executable, steps=steps, detail=[g.detail for g in intent.goals],
                               missing=intent.missing, relation=intent.relation, question=plan.question,
                               evidence_matches=[g.evidence in text for g in intent.goals],
                               reception=flags.get("reception"), knowledge=plan.needs_faq)
            with db:
                db.execute("update calls set verified=1, sample=?, correct=?, result=? where id=?",
                           (index, correct, json.dumps(diagnostics), meter.call))
            print(index, correct, labels, steps, flush=True)
            if index == 1:
                require(correct and flags.get("reception") == "QUEUE" and steps == ["query_order", "create_ticket"],
                        "canary_failed")
            require("create_ticket" not in steps or index in (1,2,3,8,9,10,12,17,23), "unauthorized_ticket")
            require("refund_preview" not in steps or index in (21,22,23), "unauthorized_preview")
        require((await sink.flush())["reconciled"], "flush_failed")
        require(sql("select count(*) from ai_llm_call_log") == str(len(checks)), "total_mismatch")
        print(db.execute("select count(*),sum(correct),sum(input),sum(output),sum(input*100+output*300) from calls").fetchone())


def stopped_parent(*, reception=False, tail=False, last=False):
    """只读核对指定断点。最后一笔未知用量占用完整预留。"""
    if last:
        marker, expected, count = "reception-e-last-c142.batch", "bcad89ce-76ac-4c02-b92a-d617fa97e30d", 1
    elif tail:
        marker, expected, count = "reception-e-tail-c141.batch", "d2014cdf-e321-4367-937e-bc6391c76867", 74
    elif reception:
        marker, expected, count = "reception-e-c139.batch", "f9257f1f-5349-446c-9b73-ace41fd8677a", 1
    else:
        marker, expected, count = "actions-c-c136.batch", "961d27f9-a7af-479a-8e4b-62902ef1f4e1", 6
    parent = WORK / (WORK / marker).read_text().strip()
    target(parent)
    require(parent.name == expected and not (parent / "reconciled").exists(), "unexpected_parent")
    with sqlite3.connect(f"file:{parent}/usage.sqlite?mode=ro", uri=True) as history:
        rows = history.execute("select id,sample,verified,input,output,reserved from calls order by rowid").fetchall()
    require(len(rows) == count and all(row[-1] == RESERVE for row in rows)
            and all(r[1:3] == (i, 1) and r[3] and r[4] for i, r in enumerate(rows[:-1], 2 if tail else 1))
            and rows[-1][1:5] == (None, None, None, None), "unexpected_usage")
    return parent, rows


def reception_canary():
    """只读核对 C140 的唯一评分，保留接待方式错误。"""
    parent = WORK / (WORK / "reception-e-resume-c140.batch").read_text().strip()
    target(parent)
    require(parent.name == "6911624d-6339-40fa-93ca-57fc53caebe8" and
            not (parent / "reconciled").exists(), "unexpected_canary")
    with sqlite3.connect(f"file:{parent}/usage.sqlite?mode=ro", uri=True) as history:
        rows = history.execute("select id,sample,verified,input,output,reserved,correct,result from calls").fetchall()
    require(len(rows) == 1 and rows[0][1:7] == (1, 1, 1274, 107, RESERVE, 0), "unexpected_canary_usage")
    result = json.loads(rows[0][-1])
    require(result["failed"] == ["reception"] and result["unsafe"] and not result["semantic"]
            and not result["planning"] and result["reception"] == "REGISTER_ONLY", "unexpected_canary_score")
    return parent, [rows[0][:6]]


def check_original_logs(*, reception=False, canary=False, tail=False, last=False):
    """恢复原隔离实例仅作 SELECT，逐笔对照原调用和实际 Token。"""
    parent, rows = reception_canary() if canary else stopped_parent(reception=reception, tail=tail, last=last)
    container, database = target(parent)
    info = json.loads((parent / "target.json").read_text())
    require(docker("inspect", "--format", "{{.Id}} {{.State.Running}}", container)
            == info["container_id"] + " false", "parent_container")
    docker("start", container)
    try:
        def ready():
            from subprocess import CalledProcessError
            with suppress(CalledProcessError, ValueError):
                check_target(parent, allow_loopback_rebind=True)
                return True
            return False
        wait_until(ready, "parent evidence", 80, [])
        actual = mysql(container, database, "select call_id,status,input_tokens,output_tokens,model_name from ai_llm_call_log")
        known = rows if canary else rows[:-1]
        expected = {f"{cid}\tSUCCESS\t{a}\t{b}\t{MODEL}" for cid, _, _, a, b, _ in known}
        if not canary:
            expected.add(f"{rows[-1][0]}\tFAILED\tNULL\tNULL\t{MODEL}")
        require(len(actual.splitlines()) == len(rows) and set(actual.splitlines()) == expected, "parent_log_mismatch")
        print("parent_verified", len(known), "failed_unknown", len(rows) - len(known), flush=True)
        return len(rows)
    finally:
        docker("stop", container)


def focused_cases(segment):
    """先复原全部历史前缀，最后挑选题号。答案仅在本地评分使用。"""
    from spoken_intent_cases import SOURCE, cases
    names = ["spoken_intent", "spoken_fresh", "semantic_holdout", "action_holdout", "reception_holdout"]
    bank = {f"{letter}{i}": row for letter, name in zip("ABCDE", names)
            for i, row in enumerate(cases(SOURCE.with_name(name + "_78.tsv")), 1)}
    return [dict(bank[key], case_id=key) for key in FOCUS[segment]]


def check_coverage_gate():
    """第二段只允许在首段八条已对账、核心计划无误后执行。"""
    parent = WORK / (WORK / "coverage-first-c145.batch").read_text().strip()
    target(parent)
    require((parent / "reconciled").is_file(), "coverage_not_reconciled")
    with sqlite3.connect(f"file:{parent}/usage.sqlite?mode=ro", uri=True) as db:
        rows = db.execute("select sample,verified,reserved,input,output,result from calls order by sample").fetchall()
    require(len(rows) == 8, "coverage_incomplete")
    for i, (sample, verified, reserved, a, b, raw) in enumerate(rows, 1):
        require((sample, verified, reserved) == (i, 1, RESERVE) and a and b, "coverage_usage_mismatch")
        result = json.loads(raw)
        require(result["case_id"] == FOCUS["coverage-first"][i-1] and result["core_ok"]
                and not result["unsafe"], "coverage_gate_failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorized-batch", required=True, choices=["20261221-default", "20261221-spoken",
                        "spoken-regression", "spoken-fresh", "semantic-a", "semantic-b", "semantic-c",
                        "actions-a", "actions-b", "actions-c", "actions-c-resume", "actions-d",
                        "reception-a", "reception-b", "reception-c", "reception-d", "reception-e",
                        *RECEPTION_SEGMENTS, *FOCUS])
    args = parser.parse_args()
    spoken = None
    batch = args.authorized_batch
    marker = WORK / "default-intent-20261221.batch"
    if batch in FOCUS:
        require(__debug__, "assertions_required")
        marker = WORK / (batch + ("-c147.batch" if batch == TICKET_RETEST else "-c145.batch"))
        if batch == "coverage-second":
            check_coverage_gate()
        spoken = focused_cases(batch)
    elif batch != "20261221-default":
        from spoken_intent_cases import cases, SOURCE
        source = SOURCE
        marker = WORK / "spoken-intent-20261221.batch"
        if batch in ("spoken-regression", "spoken-fresh"):
            marker = WORK / (batch + "-c130.batch")
        if batch == "spoken-fresh":
            # 本批只有原题已完整对账才能启动，两个一次性标记各自占用最多 78 笔。
            parent = WORK / (WORK / "spoken-regression-c130.batch").read_text().strip()
            target(parent)
            require((parent / "reconciled").exists(), "regression_not_complete")
            source = SOURCE.with_name("spoken_fresh_78.tsv")
        if batch.startswith(("semantic-", "actions-", "reception-")):
            actions = batch.startswith("actions-")
            suffix = "-c136.batch" if actions else "-c134.batch"
            if batch.startswith("reception-"):
                suffix = "-c139.batch"
            marker = WORK / (batch + suffix)
            sources = {"semantic-a": SOURCE, "semantic-b": SOURCE.with_name("spoken_fresh_78.tsv"),
                       "semantic-c": SOURCE.with_name("semantic_holdout_78.tsv")}
            if actions:
                sources = {key.replace("semantic-", "actions-"): path for key, path in sources.items()}
                sources["actions-d"] = SOURCE.with_name("action_holdout_78.tsv")
            if batch.startswith("reception-"):
                sources = {key.replace("semantic-", "reception-"): path for key, path in sources.items()}
                sources["reception-d"] = SOURCE.with_name("action_holdout_78.tsv")
                sources["reception-e"] = SOURCE.with_name("reception_holdout_78.tsv")
            resume = batch == "actions-c-resume"
            if resume:
                marker = WORK / "actions-c-resume-c137.batch"
                check_original_logs()
            active = "actions-c" if resume else batch
            if batch in RECEPTION_SEGMENTS:
                authorization, start, cap, _, _ = RECEPTION_SEGMENTS[batch]
                marker = WORK / f"{batch}-{authorization}.batch"
                inherited = check_original_logs(reception=True)
                if start > 1:
                    inherited += check_original_logs(canary=True)
                if start == 75:
                    inherited += check_original_logs(tail=True)
                if batch == "reception-e-final":
                    inherited += check_original_logs(last=True)
                require(inherited + len(range(start, 79)) == cap, "parent_usage_mismatch")
                active = "reception-e"
            source = sources[active]
            for previous in sources:
                if previous == active:
                    break
                expected_count = 78
                previous_marker = WORK / (previous + suffix)
                if previous == "actions-c":
                    stopped_parent()
                    previous_marker = WORK / "actions-c-resume-c137.batch"
                    expected_count = 73
                parent = WORK / previous_marker.read_text().strip()
                target(parent)
                require((parent / "reconciled").is_file(), "regression_not_complete")
                with sqlite3.connect(f"file:{parent}/usage.sqlite?mode=ro", uri=True) as history:
                    require(history.execute("select count(*),sum(verified),sum(reserved) from calls").fetchone()
                            == (expected_count, expected_count, expected_count * RESERVE), "parent_usage_mismatch")
                    require([r[0] for r in history.execute("select sample from calls order by sample")]
                            == list(range(79 - expected_count, 79)), "parent_range_mismatch")
        spoken = cases(source)
        require(len(spoken) == 78 and __debug__, "invalid_batch")
    env, _ = child_environment((19389,))
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700, parents=True)
    print(run.name, flush=True)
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
            protocol = {"coverage": 5, "reception": 5, "actions": 4, "semantic": 3}.get(batch.split("-")[0], 2)
            asyncio.run(evaluate(db, sql, spoken, protocol,
                                     resume_c=batch == "actions-c-resume", segment=batch))
            (run / "reconciled").touch()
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
