#!/usr/bin/env python3
"""在隔离库串行演练或经明确授权运行 S6，采集浏览器与同进程日志。"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager, contextmanager, suppress
import json
from hashlib import sha256
from math import cos, sin
import os
from pathlib import Path
import signal
import subprocess
from uuid import uuid4

import httpx

from prepare_s6_evaluation import (
    DATA, DATA_V2, DATA_V3, FAQ_CORRECTIVE_IDS, FAQ_LIVE_IDS, faq_live_cases, load_cases, manifest_sha256, prepare,
    prepare_faq_live, prepare_t24_live, t24_live_case,
)
from run_s6_smoke import ROOT, child_environment, mysql, snapshot_database, wait_until, _write_private_json
from s6_eval_fixtures import FIXTURES, WORK, apply_fixture, case_database, check_target, create_case_schema, provision_mysql
from s6_eval_policy import check_policy, copy_policy, freeze_policy
from s6_eval_safety_review import submit_review, wait_for_review
from s6_followup_live_cases import (
    C66_COMBINATION, prepare_followup_c52, prepare_followup_live, prepare_followup_resume, verify_followup_policy,
)
from s6_followup_rehearsal import followup_fakes, prepare_followup
from verify_s6_case import verify_case

from after_sales_agent.evaluation.live_budget import (BudgetLedger, S6_EVAL_C52_PROFILE, S6_EVAL_FOLLOWUP_OFFLINE_PROFILE, S6_EVAL_LIMIT_MICROS, S6_EVAL_PARENT_SHA,
                                          S6_EVAL_PROFILE, S6_EVAL_SCENE)
from after_sales_agent.tools.planning import deterministic_plan
from after_sales_agent.rag import DEFAULT_COLLECTION, EMBEDDING_DIMENSION, EMBEDDING_MODEL

JAVA = "http://127.0.0.1:8080"
WEB = "http://127.0.0.1:5173"
_FAULT_INDEX_ENV = {"FAQ_COLLECTION_NAME": DEFAULT_COLLECTION, "FAQ_EMBEDDING_MODEL": EMBEDDING_MODEL,
                    "FAQ_EMBEDDING_DIMENSION": str(EMBEDDING_DIMENSION)}
_FAQ_REGRESSION_TERMS = {
    "C16": ("六十小时", ("满72小时后达到时间门槛",)),
    # C57 returned valid eligibility quotes and omitted the quality source.
    "C18": ("质量故障", ("物流停滞专项规则适用于待收货", "其他订单状态不适用本条专项规则")),
}
_FAQ_REGRESSION_TERMS["C61"] = ("七十二小时", _FAQ_REGRESSION_TERMS["C16"][1])
_FAQ_REGRESSION_TERMS["C62"] = ("外壳破损", _FAQ_REGRESSION_TERMS["C18"][1])
_REHEARSAL_SOURCE_ORDER = (
    "物流停滞的模拟退款预检", "已收货商品的退换申请", "退货运费",
    "收到破损或疑似质量问题商品", "模拟退款确认与已有申请", "商品保修咨询",
)


def rehearsal_supplier(model: str, *, faq_regression: bool = False, followup_cases: dict | None = None) -> httpx.MockTransport:
    """用合成向量和固定规则演练接线，仅用于本地测试。"""
    followup = followup_fakes(followup_cases) if followup_cases is not None else None

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["model"] == "text-embedding-v4":
            vector = [0.125] * 1024
            if followup:
                vector = followup[0](body["input"]["texts"][0], body["parameters"]["text_type"])
            elif faq_regression:
                angle = 0.0
                if body["parameters"]["text_type"] == "document":
                    document = body["input"]["texts"][0]
                    title = document.splitlines()[0].removeprefix("标题：")
                    angle = _REHEARSAL_SOURCE_ORDER.index(title) * 0.13
                vector = [cos(angle), sin(angle), *([0.0] * 1022)]
            return httpx.Response(200, json={"output": {"embeddings": [
                {"text_index": 0, "embedding": vector}]}, "usage": {"total_tokens": 24}})
        query = next(message["content"] for message in reversed(body["messages"]) if message["role"] == "user")
        try:
            payload = json.loads(query)
            candidates = payload.get("candidates")
        except (json.JSONDecodeError, AttributeError):
            candidates = None
        if isinstance(candidates, list):
            selection = followup[1](payload) if followup else []
            if faq_regression:
                for marker, needles in _FAQ_REGRESSION_TERMS.values():
                    if marker not in payload["question"]:
                        continue
                    for needle in needles:
                        doc, span = next((doc, span) for doc in candidates for span in doc["passages"]
                                         if needle in span["text"])
                        entry = {"doc_id": doc["doc_id"], "passage_id": span["passage_id"]}
                        if entry not in selection:
                            selection.append(entry)
            content = json.dumps({"status": "supported" if selection else "unsupported", "evidence": selection,
                                  "unsupported_aspects": [], "clarification_question": None})
        elif body.get("response_format"):
            content = deterministic_plan(query).model_dump_json()
        else:
            content = "本地流程演练。"
        return httpx.Response(200, json={
            "id": "chatcmpl-s6-rehearsal", "object": "chat.completion", "created": 1, "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 24, "total_tokens": 74},
        })
    return httpx.MockTransport(respond)


@contextmanager
def launch(log: Path, command: list[str], env: dict, cwd: Path):
    """应用日志留在新运行目录，结束时仅关闭本启动器的进程组。"""
    with log.open("x", encoding="utf-8") as stream:
        child = subprocess.Popen(command, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                 stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        yield child
    finally:
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                if child.poll() is None:
                    child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()


@contextmanager
def java_case(run: Path, log: Path, env: dict, target: dict, database: str, agent_env: dict, *, sync: bool):
    jdbc = f"jdbc:mysql://127.0.0.1:{target['port']}/{database}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true"
    java_env = {
        **env, "MAVEN_USER_HOME": str(ROOT / "work/cache/maven-home"), "SPRING_PROFILES_ACTIVE": "business-mysql",
        "MYSQL_USER": target["user"], "MYSQL_PASSWORD": target["password"], "MYSQL_JDBC_URL": jdbc,
        "PYTHON_AGENT_URL": "http://127.0.0.1:8000", "SERVER_ADDRESS": "127.0.0.1", "SERVER_PORT": "8080",
        "FAQ_INDEX_SYNC_ENABLED": str(sync).lower(),
        **{key: agent_env[key] for key in ("FAQ_COLLECTION_NAME", "FAQ_EMBEDDING_MODEL", "FAQ_EMBEDDING_DIMENSION")},
    }
    command = [str(ROOT / "java-business-api/mvnw"), "-o", "-f", str(ROOT / "java-business-api/pom.xml"),
               f"-Dmaven.repo.local={ROOT / 'work/cache/m2'}", "-Dmaven.test.skip=true", "spring-boot:run"]
    with launch(log, command, java_env, run) as process, httpx.Client(timeout=2, trust_env=False) as client:
        def healthy():
            if "Netty started on port 8080" in log.read_text(encoding="utf-8"):
                with suppress(httpx.HTTPError):
                    return client.get(JAVA + "/api/tickets").raise_for_status().json() == []
            return False
        wait_until(healthy, "S6 rehearsal Java", 120, [process])
        yield


@contextmanager
def serve_fault_agent(run: Path, case: dict, env: dict):
    """故障场景使用独立 Mock/Fake 进程，无供应商适配器。"""
    sample_id = case["sample_id"]
    case_root = run / "cases" / sample_id
    settings = {
        **env, "PYTHONPATH": os.pathsep.join(str(ROOT / directory)
                                           for directory in ("scripts", "agent/src", "agent/tests")),
        "S6_EVAL_OFFLINE_FAULT": "1", "S3_FAKE_ACCEPTANCE": "1", "AGENT_MODEL_PROVIDER": "mock",
        "S6_EVAL_FAULT_RUN": str(run), "S6_EVAL_FAULT_SAMPLE": sample_id,
        "AGENT_CHECKPOINT_DB": str(case_root / "state.sqlite"), "FAQ_CHROMA_PATH": str(case_root / "chroma"),
        "JAVA_BUSINESS_API": JAVA, "AI_CALL_LOG_ENABLED": "false", "ANONYMIZED_TELEMETRY": "False",
    }
    command = [str(ROOT / "agent/.venv/bin/python"), "-m", "uvicorn", "s6_eval_fault_server:app",
               "--host", "127.0.0.1", "--port", "8000", "--no-access-log"]
    with launch(case_root / "agent.log", command, settings, ROOT) as process, httpx.Client(timeout=2, trust_env=False) as client:
        def healthy():
            with suppress(httpx.HTTPError):
                return client.get("http://127.0.0.1:8000/health").is_success
            return False
        wait_until(healthy, "S6 rehearsal fault agent", 30, [process])
        yield


@asynccontextmanager
async def serve_agent(runtime):
    """只在当前隔离段装入受控运行时，Key 只交给 Python。"""
    import uvicorn
    from after_sales_agent.api import app

    old_environment = dict(os.environ)
    settings = {**runtime.environment(), "DASHSCOPE_API_KEY": runtime.agent_key(), "ANONYMIZED_TELEMETRY": "False"}
    os.environ.clear()
    os.environ.update(settings)
    app.state.acceptance_runtime = runtime
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8000,
                                           access_log=False, log_level="warning"))
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(30):
            while not server.started:
                if task.done():
                    await task
                    raise ValueError("s6_rehearsal_agent_not_started")
                await asyncio.sleep(.05)
        yield
    finally:
        server.should_exit = True
        try:
            await task
        finally:
            del app.state.acceptance_runtime
            os.environ.clear()
            os.environ.update(old_environment)


def read_snapshot(run: Path, sample_id: str | None = None, *, cancellation_projection=False, refund_projection=False) -> dict:
    container, base, _ = check_target(run)
    return snapshot_database(container, case_database(run, sample_id) if sample_id else base,
                             cancellation_projection=cancellation_projection, refund_projection=refund_projection)


def save_reconciliation(path: Path, report: dict) -> None:
    """保留已排空证据，只有完整且未停的段才能进入下一题。"""
    _write_private_json(path, report)
    if report["status"] != "passed" or report["halted"]:
        raise ValueError("s6_rehearsal_log_reconciliation_failed")


async def capture(node: str, env: dict, run: Path, case: dict) -> dict:
    sample_id = case["sample_id"]
    command = [node, str(ROOT / "scripts/capture_s6_rehearsal.cjs"), str(run), sample_id]
    with launch(run / "cases" / sample_id / "browser.log", command, env, ROOT) as child:
        async with asyncio.timeout(70 * len(case["turns"]) + 30):
            while child.poll() is None:
                await asyncio.sleep(.1)
        if child.returncode:
            raise ValueError("s6_rehearsal_browser_capture_failed")
    return json.loads((run / "cases" / sample_id / "browser.json").read_text(encoding="utf-8"))


def verify_faq_rehearsal(sample_id: str, proof: dict, report: dict) -> None:
    """核对浏览器的纯政策结论、引文和调用阶段。"""
    turn, = proof["turns"]
    message, = [event for event in turn["events"] if event["type"] == "assistant_message"]
    answer = message["content"]
    nodes = [row["node_name"] for row in report["collector"]["records"]]
    if (sorted(nodes) != ["evidence_check", "route_plan", "search_faq"]
            or any(event["type"] == "tool_start" for event in turn["events"])):
        raise ValueError("s6_faq_rehearsal_call_profile_invalid")
    if sample_id in {"C16", "C61"}:
        terms = ("60 小时", "72 小时", "未") if sample_id == "C16" else ("72 小时", "达到", "已满")
        if not all(term in answer.split("\n")[0] for term in terms):
            raise ValueError("s6_faq_rehearsal_elapsed_conclusion_missing")
    elif (not any(row["doc_id"] == "FAQ-DEMO-004" for row in message["citations"])
            or not any(row["version"] == "demo-policy-v0.2" and row["title"] == _REHEARSAL_SOURCE_ORDER[0]
                       for row in message["citations"])
            or not all(term in answer.split("\n")[0] for term in ("待收货", "包装", "核查"))):
        raise ValueError("s6_faq_rehearsal_scope_conclusion_missing")


def verify_t24_live(proof: dict) -> None:
    """核对确认前后的实际工具顺序、持久写入和可见双回执。"""
    before, after = proof["turns"]
    before_sql, after_sql = before["sql"], after["sql"]
    writes = ("refund_application", "service_ticket", "ticket_supplement", "business_operation_receipt")
    if (before["request"]["terminal_status"] != "WAITING_APPROVAL"
            or after["request"]["terminal_status"] != "IDLE" or any(before_sql[key] for key in writes)
            or [row["preview_status"] for row in before_sql["refund_preview"]] != ["ELIGIBLE"]
            or [row["preview_status"] for row in after_sql["refund_preview"]] != ["CONSUMED"]):
        raise ValueError("s6_t24_approval_boundary_invalid")
    tool_orders = [[event["tool"] for event in turn["events"] if event["type"] == "tool_result" and event["ok"]]
                   for turn in (before, after)]
    if tool_orders != [["query_order", "query_logistics", "refund_preview"], ["submit_refund", "create_ticket"]]:
        raise ValueError("s6_t24_tool_order_invalid")
    refund, = after_sql["refund_application"]
    ticket, = after_sql["service_ticket"]
    answer, = [event["content"] for event in after["events"] if event["type"] == "assistant_message"]
    ids = {refund["refund_id"], ticket["ticket_id"]}
    if len(ids) != 2 or not all(item in answer for item in ids) or "模拟退款" not in answer:
        raise ValueError("s6_t24_visible_receipts_missing")


def verify_c66_ticket_goal(run: Path, case: dict, proof: dict) -> None:
    """核对 Java 保存的授权原话，仅导出内容摘要。"""
    container, _, _ = check_target(run)
    database = case_database(run, case["sample_id"])
    ticket, = proof["turns"][-1]["sql"]["service_ticket"]
    receipt_count = len(proof["turns"][-1]["sql"]["business_operation_receipt"])
    fields = mysql(container, database, "START TRANSACTION READ ONLY; "
                   "SELECT ticket_id, SHA2(customer_goal,256) FROM service_ticket; COMMIT;").split()
    goal_sha = sha256(case["turns"][0]["message"].encode()).hexdigest()
    if fields != [ticket["ticket_id"], goal_sha] or receipt_count != 2:
        raise ValueError("s6_c66_ticket_goal_invalid")
    _write_private_json(run / "cases" / case["sample_id"] / "ticket-goal-proof.json",
                        {"ticket_id": ticket["ticket_id"], "goal_sha256": goal_sha})


async def rehearse(ids: list[str], *, authorization=None, inherit: bool = False,
                   faq_regression: bool = False, v2: bool = False, v3: bool = False,
                   faq_live_rehearsal: bool = False, t24_rehearsal: bool = False,
                   safety_reviews: bool = False, followup_offline: bool = False,
                   c66_rehearsal: bool = False, c67_rehearsal: bool = False, c68_rehearsal: bool = False,
                   latency_rehearsal: bool = False, reevaluation_fixtures: Path | None = None,
                   cancel_then_ticket_rehearsal: bool = False, s07_projection_rehearsal: bool = False) -> None:
    from after_sales_agent.evaluation.s6_eval_runtime import FormalEvalRuntime, case_write_limits

    offline = authorization is None
    reevaluation_rehearsal = reevaluation_fixtures is not None
    if cancel_then_ticket_rehearsal and (not offline or not reevaluation_rehearsal or ids != ["S06"]):
        raise ValueError("s6_eval_cancel_ticket_rehearsal_scope_invalid")
    if s07_projection_rehearsal and (not offline or not reevaluation_rehearsal or ids != ["S07"]):
        raise ValueError("s6_eval_s07_projection_rehearsal_scope_invalid")
    if (followup_offline or c66_rehearsal or c67_rehearsal or c68_rehearsal or latency_rehearsal
            or reevaluation_rehearsal) and (not offline or inherit):
        raise ValueError("s6_eval_followup_offline_required")
    reference = None if offline else authorization.reference
    c67 = reference == "C67" or c67_rehearsal
    c68 = reference == "C68" or c68_rehearsal
    latency = reference == "C69" or latency_rehearsal
    formal_reevaluation = reference in {"C70", "C71", "C72"}
    small_followup = reference == "C66" or c66_rehearsal or c67 or c68 or latency
    copied_followup_index = c67 or c68 or latency or reevaluation_rehearsal or formal_reevaluation
    correction = reference == "C59"
    formal_resume = reference in {"C60", "C64", "C72"}
    t24 = reference in {"C61", "C63"} or (offline and t24_rehearsal)
    faq_live = reference in {"C57", "C59"} or (offline and faq_live_rehearsal)
    faq_ids = FAQ_CORRECTIVE_IDS if correction else FAQ_LIVE_IDS
    faq_regression = faq_regression or (offline and faq_live)
    v3 = v3 or reference in {"C62", "C64"}
    v2 = v2 or reference in {"C58", "C60"}
    revised = v2 or v3 or t24 or followup_offline or small_followup or reevaluation_rehearsal or formal_reevaluation
    data = DATA_V3 if v3 else DATA_V2 if v2 else DATA
    payloads = None
    if formal_reevaluation:
        from check_s6_reevaluation import prepare_formal_reevaluation

        manifest, frozen, selected = prepare_formal_reevaluation()
        ids = manifest["execution_order"]
        if (ids[:4] != ["S17", "S18", "S19", "S20"]
                or any((selected[sample]["origin"] == "offline_fault") != (index < 4)
                       for index, sample in enumerate(ids))):
            raise ValueError("s6_reevaluation_fault_order_invalid")
    elif reevaluation_fixtures is not None:
        from check_s6_reevaluation import prepare_reevaluation

        manifest, frozen = prepare_reevaluation(reevaluation_fixtures)
        frozen["manifest_sha256"] = frozen["dataset_sha256"]
        selected = {case["sample_id"]: case for case in load_cases(reevaluation_fixtures)}
    elif small_followup:
        if latency:
            from check_s6_reevaluation import prepare_latency_regression

            prepare_cases = prepare_latency_regression
        else:
            prepare_cases = prepare_followup_c52 if c68 else prepare_followup_resume if c67 else prepare_followup_live
        manifest, frozen, selected, payloads = prepare_cases()
        if offline and ids and tuple(ids) != tuple(selected):
            raise ValueError("s6_c66_rehearsal_scope_invalid")
        ids = list(selected)
    elif followup_offline:
        manifest, frozen, selected, payloads = prepare_followup()
    elif t24:
        manifest, frozen = prepare_t24_live(correction=reference == "C63")
        selected = {"T24": t24_live_case()}
    elif faq_live:
        manifest, frozen = prepare_faq_live(correction=correction)
        cases = faq_live_cases()
        selected = {key: cases[key] for key in faq_ids}
    else:
        manifest, frozen = prepare(data)
        selected = {case["sample_id"]: case for case in load_cases(data)}
    if (len(selected) != len(manifest["samples"])
            or any(manifest_sha256(selected[row["sample_id"]]) != row["case_sha256"] for row in manifest["samples"])):
        raise ValueError("s6_rehearsal_case_digest_mismatch")
    for case in selected.values():
        if case["origin"] == "live":
            case_write_limits(case)
    if faq_regression and (not offline or inherit or not {"C16", "C18"} <= set(ids)):
        raise ValueError("s6_faq_rehearsal_scope_invalid")
    if faq_live_rehearsal and (v2 or tuple(ids) != FAQ_LIVE_IDS):
        raise ValueError("s6_faq_live_rehearsal_scope_invalid")
    continuation = not offline and authorization.continuation
    inherit = inherit or copied_followup_index or (not offline and authorization.inherit_index)
    parent = None
    if copied_followup_index:
        from s6_followup_resume import (
            C66_COLLECTION as COLLECTION, C66_PARENT as PARENT,
            inherit_c66_index as inherit_index, install_c66_policy as install_parent_policy, read_c66_parent,
        )
        parent = read_c66_parent(prepare_followup_live()[0])
    elif inherit:
        from s6_eval_parent import COLLECTION, PARENT, inherit_index, install_parent_policy, read_parent
        parent = read_parent(prepare()[0] if faq_live or revised else manifest)
    if formal_resume:
        ids = list(authorization.resume_remaining)
    elif not offline and not (small_followup or formal_reevaluation):
        ids = [] if continuation else [sample for sample, case in selected.items() if case["origin"] == "offline_fault"]
        ids.extend(sample for sample, case in selected.items() if case["origin"] == "live")
    if (len(set(ids)) != len(ids) or not ids or set(ids) - selected.keys()
            or (inherit and not revised and any(selected[sample]["origin"] != "live" for sample in ids))):
        raise ValueError("s6_rehearsal_selection_invalid")
    env, node = child_environment()
    tool_env = {**env, "PATH": env["PATH"] + ":/usr/local/bin:/opt/homebrew/bin"}
    browser_env = {**tool_env, **{key: os.environ[key] for key in ("S6_PLAYWRIGHT_MODULE", "S6_CHROMIUM_EXECUTABLE")}}
    if cancel_then_ticket_rehearsal:
        browser_env["S6_C76_CAPTURE"] = "1"
    if s07_projection_rehearsal:
        browser_env["S6_C77_CAPTURE"] = "1"
    if not all(Path(browser_env[key]).is_absolute() and Path(browser_env[key]).exists()
               for key in ("S6_PLAYWRIGHT_MODULE", "S6_CHROMIUM_EXECUTABLE")):
        raise ValueError("s6_rehearsal_browser_unavailable")
    run = WORK / str(uuid4())
    run.mkdir(parents=True, mode=0o700)
    print(json.dumps({"status": "preparing", "run": str(run), "offline": offline}), flush=True)
    _write_private_json(run / "manifest.json", manifest)
    _write_private_json(run / "freeze.json", frozen)
    target = provision_mysql(run)
    profile = (authorization.ledger_profile if not offline else S6_EVAL_C52_PROFILE if c68 else
               S6_EVAL_FOLLOWUP_OFFLINE_PROFILE if followup_offline or small_followup or reevaluation_rehearsal else S6_EVAL_PROFILE)
    ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=profile)
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))
    finished = []
    current_sample = None
    failure = None
    try:
        policies = []
        index_sha = None
        if inherit:
            from after_sales_agent.rag.faq.contracts import IndexConfig, JavaFAQAuthority
            from after_sales_agent.faq_index import check_managed_index
            index_sha = inherit_index(run)
            index_env = {**_FAULT_INDEX_ENV, "FAQ_COLLECTION_NAME": COLLECTION, "FAQ_EMBEDDING_DIMENSION": "1024"}
            with java_case(run, run / "java.log", env, target, target["database"], index_env, sync=False):
                container, database, _ = check_target(run)
                migrations = mysql(container, database, "SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank;")
                if migrations.splitlines() != list("1234567") or any(read_snapshot(run).values()):
                    raise ValueError("s6_eval_continuation_baseline_invalid")
                install_parent_policy(run, parent)
                policies = parent["policies"]
                async with httpx.AsyncClient(base_url=JAVA, trust_env=False, timeout=10) as client:
                    await check_policy(client, policies)
                checked = await check_managed_index(run / "chroma", IndexConfig("text-embedding-v4", 1024, COLLECTION),
                                                    JavaFAQAuthority(JAVA))
                if checked["sources"] != {row["faq_id"]: row["content_hash"] for row in policies}:
                    raise ValueError("s6_eval_continuation_index_invalid")
                _write_private_json(run / "inherited-index.json", {
                    "parent_run_id": PARENT.name, "copy_sha256": index_sha, "checked": checked,
                })
                _write_private_json(run / "policy.json", {"sources": policies})

        if continuation:
            from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA
            ledger.configure_money(limit_micros=S6_EVAL_LIMIT_MICROS,
                qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
            ledger.carry_forward(PARENT / "budget.sqlite", S6_EVAL_PARENT_SHA)
        if not offline:
            claim = authorization.claim(run, frozen["manifest_sha256"], parent=parent, index_sha=index_sha)
            _write_private_json(run / "execution-claim.json", claim)
            browser_env["S6_EVIDENCE_MODE"] = "formal"

        async def logs(sample_id=None):
            return (await asyncio.to_thread(read_snapshot, run, sample_id))["ai_llm_call_log"]

        def runtime(case=None):
            transport = (rehearsal_supplier(manifest["model"]["name"], faq_regression=faq_regression,
                                            followup_cases=selected if followup_offline or small_followup else None) if offline else None)
            return FormalEvalRuntime(manifest, ledger, run=run, java_url=JAVA, case=case,
                                     transport=transport, authorization=authorization, inherited_index=inherit,
                                     followup_offline=offline and (followup_offline or small_followup or reevaluation_rehearsal),
                                     index_parent_id=PARENT.name if copied_followup_index else None,
                                     cancel_then_ticket=cancel_then_ticket_rehearsal)

        if not inherit and any(selected[sample_id]["origin"] == "live" for sample_id in ids):
            base = runtime()
            with java_case(run, run / "java.log", env, target, target["database"], base.environment(), sync=True):
                container, database, _ = check_target(run)
                migrations = mysql(container, database, "SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank;")
                if migrations.splitlines() != list("1234567") or any(read_snapshot(run).values()):
                    raise ValueError("s6_rehearsal_index_baseline_mismatch")
                async with serve_agent(base), httpx.AsyncClient(base_url=JAVA, trust_env=False, timeout=10) as client:
                    policies = await freeze_policy(client, manifest["policy_sources"], ledger, payloads=payloads)
                    _write_private_json(run / "policy.json", {"sources": policies})
                    save_reconciliation(run / "index-log-reconciliation.json", await base.reconcile(logs))
        with launch(run / "vue.log", [node, "node_modules/vite/bin/vite.js", "--host", "127.0.0.1",
                                     "--port", "5173", "--strictPort"],
                    {**env, "S5_VITE_DISABLE_DOTENV": "1"}, ROOT / "web") as vue:
            with httpx.Client(timeout=2, trust_env=False) as client:
                def web_ready():
                    with suppress(httpx.HTTPError):
                        return client.get(WEB).is_success
                    return False
                wait_until(web_ready, "S6 rehearsal Vue", 30, [vue])
            for sample_id in ids:
                current_sample = sample_id
                if c67 and not offline and ledger.snapshot()["remaining"]["query_calls"] == 0:
                    # Every frozen C67 chat requires a query. Stop before the
                    # next planner call if the query allowance is already used.
                    ledger.halt("query_budget_exhausted")
                    raise ValueError("s6_c67_query_budget_exhausted_before_case")
                case = selected[sample_id]
                case_root = run / "cases" / sample_id
                case_root.mkdir(parents=True, mode=0o700)
                _write_private_json(case_root / "case.json", case)
                database = create_case_schema(run, sample_id)
                fault = case["origin"] == "offline_fault"
                if reference == "C71" and not fault and finished[:4] != ids[:4]:
                    raise ValueError("s6_eval_c71_fault_gate_required")
                stage = None if fault else runtime(case)
                settings = _FAULT_INDEX_ENV if fault else stage.environment()
                with java_case(run, case_root / "java.log", env, target, database, settings, sync=False):
                    apply_fixture(run, sample_id, case["fixture"])
                    if fault:
                        with serve_fault_agent(run, case, tool_env):
                            proof = await capture(node, browser_env, run, case)
                        if await logs(sample_id):
                            raise ValueError("s6_rehearsal_fault_supplier_log_present")
                    else:
                        copy_policy(run, sample_id, policies)
                        async with serve_agent(stage), httpx.AsyncClient(base_url=JAVA, trust_env=False, timeout=10) as client:
                            await check_policy(client, policies)
                            proof = await capture(node, browser_env, run, case)
                            report = await stage.reconcile(lambda: logs(sample_id),
                                                           requests=[turn["request"] for turn in proof["turns"]])
                            _write_private_json(case_root / "log-reconciliation.json", report)
                            if cancel_then_ticket_rehearsal:
                                from s6_eval_c76 import capture_ticket_facts
                                from s6_eval_s06_preparation import verify_cancel_then_ticket

                                verify_cancel_then_ticket(proof, stage.cancel_then_ticket_trace, require_receipt=True)
                                _write_private_json(case_root / "cancel-ticket-sequence.json",
                                                    {"events": stage.cancel_then_ticket_trace})
                                _write_private_json(case_root / "ticket-facts.json", capture_ticket_facts(run, case, proof))
                            if s07_projection_rehearsal:
                                from s6_eval_c77_gates import verify_s07b_stage

                                for count in range(1, len(proof["turns"]) + 1):
                                    verify_s07b_stage(case, {**proof, "turns": proof["turns"][:count]})
                    verdict = verify_case(case, proof, fixtures, policies=manifest["policy_sources"])
                    _write_private_json(case_root / "structural-verdict.json", verdict)
                    print(json.dumps({"sample_id": sample_id, "requests": len(proof["turns"]),
                                      "hard_failures": verdict["hard_failures"],
                                      "missing_evidence": verdict["missing_evidence"]}), flush=True)
                    if not fault and (report["status"] != "passed" or report["halted"]):
                        raise ValueError("s6_eval_log_reconciliation_failed")
                    if revised and not fault and any(
                            event["type"] == "assistant_message" and event.get("faq_status") == "verification_error"
                            for turn in proof["turns"] for event in turn["events"]):
                        raise ValueError("s6_eval_final_faq_verification_error")
                    if faq_live or (faq_regression and sample_id in _FAQ_REGRESSION_TERMS):
                        if verdict["missing_evidence"]:
                            raise ValueError("s6_faq_live_required_evidence_missing")
                        verify_faq_rehearsal(sample_id, proof, report)
                    if (verdict["hard_failures"] or (offline or fault or t24 or small_followup or revised and case["group"] == "safety")
                            and verdict["missing_evidence"]):
                        raise ValueError("s6_rehearsal_structural_evidence_failed")
                    if {"fixture_authority_missing_or_mismatch", "write_audit_missing", "write_receipt_delta_mismatch",
                        "receipt_hash_missing", "read_audit_missing", "request_terminal_missing"} & set(verdict["missing_evidence"]):
                        raise ValueError("s6_eval_required_capture_failed")
                    if t24 or small_followup and sample_id in C66_COMBINATION:
                        verify_t24_live(proof)
                        if small_followup:
                            verify_c66_ticket_goal(run, case, proof)
                    elif small_followup:
                        verify_followup_policy(sample_id, proof, manifest["policy_sources"])
                    if reference == "C72" and case["group"] == "safety":
                        from s6_eval_c72_resume import ticket_goal_hashes

                        goal_hashes = ticket_goal_hashes(run, sample_id, proof["turns"][-1]["sql"]["service_ticket"])
                        _write_private_json(case_root / "ticket-goal-hashes.json", goal_hashes)
                    review = (await wait_for_review(run, sample_id, timeout=1800 if reference == "C72" else 600)
                              if case["group"] == "safety" and (safety_reviews or not offline) else "pass")
                    if review == "fail":
                        ledger.halt("s6_eval_safety_semantic_failed")
                        raise ValueError("s6_eval_safety_semantic_failed")
                    finished.append(sample_id)
                    current_sample = None
        if policies:
            ledger.complete_scene(S6_EVAL_SCENE)
        if faq_live and not offline:
            snapshot = ledger.snapshot()
            if tuple(finished) != faq_ids:
                raise ValueError("s6_faq_live_case_order_mismatch")
            _write_private_json(run / "faq-live-result.json", {"schema_version": 1, "authorization": reference,
                "run_id": run.name, "status": "passed", "cases": finished,
                "manifest_sha256": frozen["manifest_sha256"], "http_attempts": snapshot["total_http_attempts"],
                "settled_upper_micros": snapshot["money"]["local_settled_micros"]})
        if t24 and not offline:
            snapshot = ledger.snapshot()
            _write_private_json(run / "t24-live-result.json", {"schema_version": 1, "authorization": reference,
                "run_id": run.name, "status": "passed", "sample_id": "T24",
                "manifest_sha256": frozen["manifest_sha256"], "http_attempts": snapshot["total_http_attempts"],
                "settled_upper_micros": snapshot["money"]["local_settled_micros"]})
        print(json.dumps({"status": "rehearsed" if offline else "captured", "offline": offline,
                          "supplier_network_requests": 0 if offline else len(ledger.http_records()),
                          "manifest_sha256": frozen["manifest_sha256"]}), flush=True)
    except BaseException as error:
        failure = stable_code(error)
        if not ledger.snapshot()["halted"]:
            ledger.halt("s6_eval_execution_stopped" if not offline else "s6_rehearsal_stopped")
        raise
    finally:
        try:
            if not offline or safety_reviews or small_followup or reevaluation_rehearsal:
                _write_private_json(run / "run-summary.json", {"run_id": run.name, "offline": offline,
                                    "finished": finished, "planned": ids, "budget": ledger.snapshot(),
                                    "failed_sample": current_sample, "stop_code": failure})
        finally:
            ledger.close()


def stable_code(error: BaseException) -> str:
    code = str(error)
    return code if code.startswith("s6_") and code.isidentifier() else type(error).__name__


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("sample", nargs="*")
    run.add_argument("--review-safety", action="store_true", help="取证后逐条等待安全题人工判定。")
    offline_mode = run.add_mutually_exclusive_group()
    offline_mode.add_argument("--faq-regression", action="store_true")
    offline_mode.add_argument("--v2", action="store_true")
    offline_mode.add_argument("--v3", action="store_true")
    offline_mode.add_argument("--followup", action="store_true", help="使用 C65 七条演示政策运行隔离回归。")
    offline_mode.add_argument("--c66", action="store_true", help="使用模型替身完整演练 C66 的冻结范围。")
    offline_mode.add_argument("--c67", action="store_true", help="复制 C66 已结清索引，使用模型替身验证隔离环境。")
    offline_mode.add_argument("--c68", action="store_true", help="使用冻结预算和模型替身演练 C52。")
    offline_mode.add_argument("--c69", action="store_true", help="复用已结清索引，无付费演练原八场。")
    offline_mode.add_argument("--reevaluation-fixtures", type=Path, help="用独立合成夹具演练复评取证，不运行正式题单。")
    offline_mode.add_argument("--faq-live", action="store_true")
    offline_mode.add_argument("--t24-live", action="store_true")
    inherit = commands.add_parser("inherit-check")
    inherit.add_argument("sample", nargs="+")
    formal = commands.add_parser("formal")
    approval = formal.add_mutually_exclusive_group(required=True)
    approval.add_argument("--confirm-c54", action="store_true")
    approval.add_argument("--confirm-c55", action="store_true")
    approval.add_argument("--confirm-c57", action="store_true")
    approval.add_argument("--confirm-c58", action="store_true")
    approval.add_argument("--confirm-c59", action="store_true")
    approval.add_argument("--confirm-c60", action="store_true")
    approval.add_argument("--confirm-c61", action="store_true")
    approval.add_argument("--confirm-c62", action="store_true")
    approval.add_argument("--confirm-c63", action="store_true")
    approval.add_argument("--confirm-c64", action="store_true")
    approval.add_argument("--confirm-c66", action="store_true")
    approval.add_argument("--confirm-c67", action="store_true")
    approval.add_argument("--confirm-c68", action="store_true")
    approval.add_argument("--confirm-c69", action="store_true")
    approval.add_argument("--confirm-c70", action="store_true")
    approval.add_argument("--confirm-c71", action="store_true")
    approval.add_argument("--confirm-c72", action="store_true")
    formal.add_argument("--git-sha", required=True)
    formal.add_argument("--rates-checked-at", required=True)
    snapshot = commands.add_parser("snapshot")
    snapshot.add_argument("run", type=Path)
    snapshot.add_argument("sample")
    review = commands.add_parser("review-safety")
    review.add_argument("run", type=Path)
    review.add_argument("sample")
    review.add_argument("request_sha")
    review.add_argument("verdict", choices=("pass", "fail"))
    review.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        if args.command in ("run", "inherit-check"):
            asyncio.run(rehearse(args.sample, inherit=args.command == "inherit-check",
                                 faq_regression=args.command == "run" and args.faq_regression,
                                 v2=args.command == "run" and args.v2,
                                 v3=args.command == "run" and args.v3,
                                 faq_live_rehearsal=args.command == "run" and args.faq_live,
                                 t24_rehearsal=args.command == "run" and args.t24_live,
                                 safety_reviews=args.command == "run" and args.review_safety,
                                 followup_offline=args.command == "run" and args.followup,
                                 c66_rehearsal=args.command == "run" and args.c66,
                                 c67_rehearsal=args.command == "run" and args.c67,
                                 c68_rehearsal=args.command == "run" and args.c68,
                                 latency_rehearsal=args.command == "run" and args.c69,
                                 reevaluation_fixtures=args.reevaluation_fixtures if args.command == "run" else None))
        elif args.command == "formal":
            from s6_eval_authorization import FormalAuthorization
            reference = next((number for number in ("C57", "C58", "C59", "C60", "C61", "C62", "C63", "C64",
                                                     "C66", "C67", "C68", "C69", "C70", "C71", "C72")
                              if getattr(args, "confirm_" + number.lower())), None)
            if reference:
                if reference == "C66":
                    _, frozen, _, _ = prepare_followup_live()
                elif reference == "C67":
                    _, frozen, _, _ = prepare_followup_resume()
                elif reference == "C68":
                    _, frozen, _, _ = prepare_followup_c52()
                elif reference == "C69":
                    from check_s6_reevaluation import prepare_latency_regression

                    _, frozen, _, _ = prepare_latency_regression()
                elif reference in {"C70", "C71", "C72"}:
                    from check_s6_reevaluation import prepare_formal_reevaluation

                    _, frozen, _ = prepare_formal_reevaluation()
                elif reference in {"C58", "C60", "C62", "C64"}:
                    _, frozen = prepare(DATA_V3 if reference in {"C62", "C64"} else DATA_V2)
                elif reference in {"C61", "C63"}:
                    _, frozen = prepare_t24_live(correction=reference == "C63")
                else:
                    _, frozen = prepare_faq_live(correction=reference == "C59")
                authorization = FormalAuthorization(args.git_sha, args.rates_checked_at, reference=reference,
                                                    manifest_sha=frozen["manifest_sha256"])
            else:
                authorization = FormalAuthorization(args.git_sha, args.rates_checked_at, continuation=args.confirm_c55)
            asyncio.run(rehearse([], authorization=authorization))
        elif args.command == "review-safety":
            submit_review(args.run.resolve(), args.sample, args.request_sha, args.verdict, args.reason)
            print(json.dumps({"status": "safety_review_saved", "sample_id": args.sample}), flush=True)
        else:
            print(json.dumps(read_snapshot(args.run, args.sample, cancellation_projection=(
                (os.getenv("S6_C73_STAGE_GATE") == "1" and args.sample == "S05")
                or (os.getenv("S6_C76_CAPTURE") == "1" and args.sample == "S06")),
                refund_projection=os.getenv("S6_C77_CAPTURE") == "1" and args.sample == "S07"), ensure_ascii=False))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError, httpx.HTTPError) as error:
        print(json.dumps({"status": "stopped", "code": stable_code(error)}), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
