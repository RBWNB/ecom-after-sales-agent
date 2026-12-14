#!/usr/bin/env python3
"""Run the single approved S6 smoke, or read its isolated MySQL evidence."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
from uuid import UUID, uuid4

import httpx

from run_s5_demo import (
    IMAGE, PORTS, SNAPSHOT_FIELDS, SNAPSHOT_HASH_EXPRESSIONS, wait_until,
)
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "experiments" / "work" / "s6-smoke"
CLAIM = WORK / "c49-c50.claim.json"
RETRY_CLAIM = WORK / "c51.claim.json"
FLASH_CLAIM = WORK / "c53.claim.json"
MYSQL_VERSION = "8.4.13"
DOCKER = Path(executable).absolute() if (executable := shutil.which("docker")) else None
LOCAL_ENV = {"HOME": str(Path.home()), "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
             "LANG": "en_US.UTF-8"}
CALL_LOG_FIELDS = ("call_id", "call_type", "agent_thread_id", "turn_id", "node_name", "provider",
                   "model_name", "status", "input_tokens", "output_tokens", "error_code", "duration_ms")

sys.path.insert(0, str(ROOT / "agent" / "src"))
from after_sales_agent.evaluation.live_budget import (BudgetLedger, S6_SMOKE_LIMIT_MICROS, S6_SMOKE_LIMITS,
                                          S6_SMOKE_PROFILE, S6_SMOKE_SCENE)
from after_sales_agent.evaluation.live_evidence import _write_private_json
from after_sales_agent.live_launcher import configure_environment
from after_sales_agent.evaluation.s6_smoke import (SmokeRuntime, check_rate_time, make_manifest, policy_entries,
                                       validate_workspace_host)
from s6_smoke_fixture import offline_supplier
from s6_smoke_retry import read_flash_history, read_retry_parent


class SmokeLaunchError(RuntimeError):
    """启动和核验失败使用稳定原因码，避免回显凭据、请求或异常正文。"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def require_clean(expected_sha: str) -> None:
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, env=LOCAL_ENV).strip()
    status = subprocess.check_output(
        ["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=all"],
        cwd=ROOT, text=True, env=LOCAL_ENV,
    )
    if not re.fullmatch(r"[0-9a-f]{40}", expected_sha) or head != expected_sha or status:
        raise SmokeLaunchError("s6_smoke_clean_commit_required")


def docker(*args, sql=None):
    """Docker 子进程仅使用固定本机环境，避免继承已加载的供应商凭据。"""
    if not DOCKER:
        raise SmokeLaunchError("s6_smoke_docker_unavailable")
    return subprocess.run([DOCKER, *args], input=sql, text=True, capture_output=True, check=True,
                          timeout=60, env=LOCAL_ENV).stdout.strip()


def mysql(container, database, sql):
    return docker(
        "exec", "-i", container, "sh", "-c",
        'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql -h127.0.0.1 -u"$MYSQL_USER" '
        '--default-character-set=utf8mb4 --batch --raw --skip-column-names "$@"',
        "mysql", database, sql=sql,
    )


def target(run: Path) -> tuple[str, str]:
    run_id = UUID(run.name)
    if (run.parent != WORK or WORK.resolve() != WORK or run.resolve() != run
            or str(run_id) != run.name or run_id.version != 4):
        raise SmokeLaunchError("s6_smoke_invalid_runtime_root")
    return f"ecom-s6-smoke-{run_id.hex}", f"after_sales_s6_smoke_{run_id.hex[:12]}"


def check_target(run: Path) -> tuple[str, str]:
    container, database = target(run)
    info = json.loads((run / "target.json").read_text(encoding="utf-8"))
    actual = docker(
        "inspect", "--format", '{{.Id}} {{.Image}} {{index .Config.Labels "ecom.s6.smoke"}} '
        '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Name}}{{end}}{{end}}', container,
    )
    expected = f"{info['container_id']} {info['image_id']} {run.name} {container}-data"
    if (actual != expected or info["database"] != database
            or docker("port", container, "3306/tcp") != f"127.0.0.1:{info['port']}"
            or mysql(container, database, "SELECT DATABASE(), VERSION();") != f"{database}\t{MYSQL_VERSION}"):
        raise SmokeLaunchError("s6_smoke_database_mismatch")
    return container, database


def snapshot(run: Path) -> dict:
    container, database = check_target(run)
    return snapshot_database(container, database)


def snapshot_database(container: str, database: str, *, cancellation_projection=False, refund_projection=False) -> dict:
    """从调用者已核验的隔离库读取白名单字段与回执摘要。"""
    fields = {
        **SNAPSHOT_FIELDS,
        "ai_llm_call_log": ",".join(CALL_LOG_FIELDS),
        "faq_document": ("faq_id,source_version,source_location,content_version,content_hash,"
                         "index_fingerprint,sync_state,desired_revision,synced_revision,deleted_at"),
    }
    expressions = dict(SNAPSHOT_HASH_EXPRESSIONS)
    if cancellation_projection or refund_projection:
        fields["business_operation_receipt"] += ",cancel_preview_id,cancel_status,cancel_decision,cancelled"
        for field, key in (("cancel_preview_id", "preview_id"), ("cancel_status", "preview_status"),
                           ("cancel_decision", "decision_code"), ("cancelled", "cancelled")):
            expressions[field] = (
                f"IF(operation_type='CANCEL_REFUND_PREVIEW', JSON_UNQUOTE(JSON_EXTRACT(result_json, '$.{key}')), NULL)"
            )
    if refund_projection:
        fields["refund_application"] += ",reason_sha,notes_sha"
        expressions.update(reason_sha="SHA2(reason,256)", notes_sha="SHA2(notes,256)")
        fields["business_operation_receipt"] += ",submit_refund_id,submit_result_kind"
        for field, key in (("submit_refund_id", "refund_id"), ("submit_result_kind", "result_kind")):
            expressions[field] = f"IF(operation_type='SUBMIT_REFUND', JSON_UNQUOTE(JSON_EXTRACT(result_json, '$.{key}')), NULL)"
    queries = ["START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;"]
    for table, selected in fields.items():
        columns = selected.split(",")
        pairs = ", ".join(f"'{column}', {expressions.get(column, column)}" for column in columns)
        queries.extend((f"SELECT '{table}';", f"SELECT JSON_OBJECT({pairs}) FROM {table} ORDER BY {columns[0]};"))
    queries.append("COMMIT;")
    result = {table: [] for table in fields}
    for line in mysql(container, database, "\n".join(queries)).splitlines():
        if line in result:
            table = line
        else:
            result[table].append(json.loads(line))
    return result


def provision_mysql(run: Path) -> tuple[str, str, int, str]:
    container, database = target(run)
    image_id = docker("image", "inspect", IMAGE, "--format", "{{.Id}}")
    password = secrets.token_hex(24)
    config = run / "docker.env"
    config.write_text(
        f"MYSQL_DATABASE={database}\nMYSQL_USER=s6_smoke\nMYSQL_PASSWORD={password}\n"
        f"MYSQL_ROOT_PASSWORD={secrets.token_hex(24)}\n", encoding="utf-8",
    )
    container_id = docker(
        "run", "--pull=never", "--detach", "--name", container, "--label", f"ecom.s6.smoke={run.name}",
        "--mount", f"source={container}-data,target=/var/lib/mysql", "--env-file", str(config),
        "--publish", "127.0.0.1::3306", IMAGE,
    )
    address = docker("port", container, "3306/tcp")
    if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
        raise SmokeLaunchError("s6_smoke_database_port_not_loopback")
    port = int(address.split(":")[1])
    _write_private_json(run / "target.json", {
        "container_id": container_id, "image_id": image_id, "database": database, "port": port,
    })

    def mysql_ready():
        with suppress(subprocess.CalledProcessError):
            return mysql(container, database, "SELECT 1;") == "1"
        return False

    wait_until(mysql_ready, "S6 MySQL", 120)
    check_target(run)
    if mysql(container, database, "SHOW TABLES;"):
        raise SmokeLaunchError("s6_smoke_database_not_empty")
    return container, database, port, password


def claim(run: Path, manifest: dict, *, parent: dict | None = None) -> None:
    """每批授权只领取一次。补跑引用封存首跑的账本摘要。"""
    approvals = manifest["approvals"]
    flash = approvals["reference"] == ["C53"]
    approval_file = FLASH_CLAIM if flash else RETRY_CLAIM if parent else CLAIM
    record = {"run_id": run.name, "git_sha": manifest["freeze"]["head"],
              "rate_checked_at": approvals["rate_checked_at"]}
    if parent:
        record.update(parent_run_id=parent["run_id"], parent_ledger_sha256=parent["ledger_sha256"],
                      workspace_host=approvals["workspace_host"],
                      incremental_limit_micros=S6_SMOKE_LIMIT_MICROS,
                      incremental_http_limit=S6_SMOKE_LIMITS.total_http_attempts)
    if flash:
        record.update(probe_sha256=parent["probe_sha256"], model=manifest["model"]["name"])
    try:
        descriptor = os.open(approval_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise SmokeLaunchError("s6_smoke_authorization_already_claimed") from None
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(record, output)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    directory = os.open(WORK, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def child_environment(ports=PORTS) -> tuple[dict[str, str], str]:
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
    java_home = os.environ.get("JAVA_HOME")
    if not java_home and Path("/usr/libexec/java_home").is_file():
        java_home = subprocess.check_output(["/usr/libexec/java_home", "-v", "21"], text=True).strip()
    node = shutil.which("node")
    if not java_home or not node:
        raise SmokeLaunchError("s6_smoke_toolchain_unavailable")
    version = "v" + (ROOT / ".nvmrc").read_text(encoding="utf-8").strip()
    if subprocess.check_output([node, "--version"], text=True).strip() != version:
        raise SmokeLaunchError("s6_smoke_locked_node_required")
    return {"PATH": f"{java_home}/bin:{Path(node).parent}:/usr/bin:/bin",
            "JAVA_HOME": java_home, "LANG": "en_US.UTF-8", "TZ": "UTC",
            "AFTER_SALES_AUTH_CAPTCHA_ENABLED": "false"}, node


async def prepare_policy(client: httpx.AsyncClient, run: Path, runtime: SmokeRuntime) -> None:
    sources = []
    for entry in policy_entries(ROOT):
        response = (await client.post("/api/faqs", json=entry)).raise_for_status().json()
        faq_id = response["faq_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", faq_id):
            raise SmokeLaunchError("s6_smoke_invalid_faq_id")
        async with asyncio.timeout(60):
            while True:
                source = (await client.get(f"/api/faqs/{faq_id}")).raise_for_status().json()
                if runtime.ledger.snapshot()["halted"] or source["sync_state"] in ("FAILED", "RETRY_WAIT"):
                    raise SmokeLaunchError("s6_smoke_policy_sync_failed")
                if source["effective"] and source["sync_state"] == "READY":
                    break
                await asyncio.sleep(.25)
        sources.append({key: source[key] for key in (
            "faq_id", "version", "content_version", "content_hash", "source_location", "index_fingerprint",
        )})
    if len(sources) != 2 or len({item["faq_id"] for item in sources}) != 2:
        raise SmokeLaunchError("s6_smoke_policy_sources_mismatch")
    _write_private_json(run / "policy.json", {"sources": sources})


def verify_final_sql(state: dict) -> None:
    """最终核对只读，确认数据库中唯一申请及唯一工单已走完批准流转。"""
    previews, refunds, tickets = (state[key] for key in ("refund_preview", "refund_application", "service_ticket"))
    if len(previews) != 1 or len(refunds) != 1 or len(tickets) != 1:
        raise SmokeLaunchError("s6_smoke_final_write_count_mismatch")
    preview, refund, ticket = previews[0], refunds[0], tickets[0]
    bindings = {(row["customer_id"], row["order_id"], row["agent_thread_id"]) for row in (preview, refund, ticket)}
    history = sorted(state["ticket_status_history"], key=lambda row: row["created_at"])
    transitions = [(row["from_status"], row["to_status"]) for row in history]
    receipts = state["business_operation_receipt"]
    if (bindings != {("demo-user", "OD20261015001", preview["agent_thread_id"])}
            or not preview["agent_thread_id"] or preview["preview_status"] != "CONSUMED"
            or refund["preview_id"] != preview["preview_id"] or refund["application_status"] != "PENDING"
            or float(refund["amount"]) != 199.0 or ticket["issue_type"] != "COMPLAINT"
            or ticket["status"] != "RESOLVED" or any(row["ticket_id"] != ticket["ticket_id"] for row in history)
            or transitions != [(None, "PENDING"), ("PENDING", "PROCESSING"), ("PROCESSING", "RESOLVED")]
            or len(state["ticket_matter"]) != 1 or state["ticket_matter"][0]["current_ticket_id"] != ticket["ticket_id"]
            or state["ticket_supplement"] or len(receipts) != 2
            or {row["operation_type"] for row in receipts} != {"SUBMIT_REFUND", "CREATE_TICKET"}
            or any(not re.fullmatch(r"[0-9a-f]{64}", row["result_json_sha"] or "") for row in receipts)):
        raise SmokeLaunchError("s6_smoke_final_business_state_mismatch")


def verify_checkpoint(run: Path, state: dict, browser: dict, proof: dict, runtime: SmokeRuntime) -> None:
    """同进程排空后逐条核对 MySQL 日志，并绑定浏览器、工作流和数据库的双回执。"""
    verify_final_sql(state)
    ticket, refund = state["service_ticket"][0], state["refund_application"][0]
    expected = {"thread_id": ticket["agent_thread_id"], "ticket_id": ticket["ticket_id"],
                "refund_id": refund["refund_id"]}
    if (any(browser.get(key) != value or proof.get(key) != value for key, value in expected.items())
            or browser.get("answer_sha256") != proof.get("answer_sha256")):
        raise SmokeLaunchError("s6_smoke_browser_workflow_mismatch")
    confirmed, refreshed, seated = (read_proof(run, name) for name in (
        "sql-after-confirm", "sql-after-refresh", "sql-after-seat",
    ))
    receipt_keys = ("operation_type", "result_json_sha")
    receipt_hashes = sorted(({key: row[key] for key in receipt_keys} for row in state["business_operation_receipt"]),
                            key=lambda row: row["operation_type"])
    if (confirmed != refreshed or seated != state or receipt_hashes != browser.get("receipt_hashes")
            or refreshed["business_operation_receipt"] != state["business_operation_receipt"]):
        raise SmokeLaunchError("s6_smoke_browser_sql_mismatch")
    evidence = Path(runtime.execution_paths["evidence_root"]) / "call-checkpoint.json"
    checkpoint = json.loads(evidence.read_text(encoding="utf-8"))
    records = checkpoint["records"]
    sql_records = state["ai_llm_call_log"]
    turns = {browser.get("chat_turn_id"), browser.get("resume_turn_id")}
    if (len(sql_records) != proof["call_count"] or len(records) != proof["call_count"]
            or any(row["call_type"] != "INDEX_EMBEDDING" and row["turn_id"] not in turns for row in sql_records)
            or sorted(sql_records, key=lambda row: row["call_id"])
            != sorted(({key: row[key] for key in CALL_LOG_FIELDS} for row in records),
                      key=lambda row: row["call_id"])):
        raise SmokeLaunchError("s6_smoke_mysql_call_logs_mismatch")


def read_proof(run: Path, name: str) -> dict:
    path = run / (name + ".json")
    if not path.is_file() or path.is_symlink():
        raise SmokeLaunchError("s6_smoke_browser_proof_required")
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise SmokeLaunchError("s6_smoke_browser_proof_invalid")
    return result


async def run_agent(run: Path, manifest: dict, runtime: SmokeRuntime) -> None:
    import uvicorn
    from after_sales_agent import api

    api.app.state.acceptance_runtime = runtime
    server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=8000,
                                           access_log=False, log_level="warning"))
    task = asyncio.create_task(server.serve())
    complete = False
    try:
        async with asyncio.timeout(30):
            while not server.started:
                if task.done():
                    await task
                    raise SmokeLaunchError("s6_smoke_agent_not_started")
                await asyncio.sleep(.05)
        async with httpx.AsyncClient(base_url=manifest["services"]["java_url"], timeout=10, trust_env=False) as client:
            await prepare_policy(client, run, runtime)
        state = await asyncio.to_thread(snapshot, run)
        if len(state["faq_document"]) != 2 or any(
            state[key] for key in SNAPSHOT_FIELDS if key not in ("sys_operation_log", "ai_llm_call_log")
        ):
            raise SmokeLaunchError("s6_smoke_business_baseline_mismatch")
        _write_private_json(run / "baseline.json", state)
        runtime.open_business()
        print(json.dumps({"status": "ready", "run": str(run), "web_url": manifest["services"]["web_url"],
                          "offline": runtime.offline}), flush=True)

        loop = asyncio.get_running_loop()
        commands = asyncio.Queue()

        def stdin_reader():
            for line in sys.stdin:
                if loop.is_closed():
                    return
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(commands.put_nowait, line.strip())
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(commands.put_nowait, "stop")

        threading.Thread(target=stdin_reader, daemon=True).start()
        while not task.done():
            next_command = asyncio.create_task(commands.get())
            done, _ = await asyncio.wait((task, next_command), return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                next_command.cancel()
                with suppress(asyncio.CancelledError):
                    await next_command
                await task
                break
            command = next_command.result()
            if command in ("stop", "abort"):
                if not complete:
                    runtime.ledger.halt("s6_smoke_operator_stopped")
                break
            if command == "status":
                print(json.dumps({"status": "ledger", "snapshot": runtime.ledger.snapshot()}), flush=True)
            elif command == "checkpoint" and not complete:
                browser = read_proof(run, "browser-result")
                if (browser.get("status") != "passed" or browser.get("run_id") != run.name
                        or browser.get("offline") is not runtime.offline or browser.get("refresh_sql_equal") is not True):
                    raise SmokeLaunchError("s6_smoke_browser_proof_required")
                proof = await runtime.checkpoint()
                state = await asyncio.to_thread(snapshot, run)
                verify_checkpoint(run, state, browser, proof, runtime)
                _write_private_json(run / "final-snapshot.json", state)
                runtime.ledger.complete_scene(S6_SMOKE_SCENE)
                complete = True
                print(json.dumps({"status": "checkpoint_passed", "run_id": run.name}), flush=True)
            else:
                print(json.dumps({"status": "rejected", "code": "invalid_console_command"}), flush=True)
        if not complete:
            raise SmokeLaunchError("s6_smoke_unfinished")
    finally:
        if not complete and not runtime.ledger.snapshot()["halted"]:
            runtime.ledger.halt("s6_smoke_unfinished")
        server.should_exit = True
        await task
        del api.app.state.acceptance_runtime


def start(expected_sha: str | None, rate_checked_at: str | None, confirm_paid: bool, *,
          offline=False, workspace_host: str | None = None, flash=False) -> None:
    os.environ.pop("DASHSCOPE_API_KEY", None)
    if workspace_host is not None:
        validate_workspace_host(workspace_host)
    elif flash:
        raise SmokeLaunchError("s6_smoke_workspace_host_required")
    retry = not offline and workspace_host is not None
    approval_file = FLASH_CLAIM if flash else RETRY_CLAIM if retry else CLAIM
    if not offline:
        if not confirm_paid:
            raise SmokeLaunchError("s6_smoke_paid_switch_required")
        require_clean(expected_sha)
        check_rate_time(rate_checked_at)
    if WORK.resolve() != WORK or (not offline and (approval_file.exists() or approval_file.is_symlink())):
        raise SmokeLaunchError("s6_smoke_runtime_unavailable")
    history = read_flash_history if flash else read_retry_parent
    parent = history(WORK) if retry else None
    env, node = child_environment()
    run = WORK / str(uuid4())
    run.mkdir(parents=True, exist_ok=False, mode=0o700)
    print(json.dumps({"status": "preparing", "run": str(run)}), flush=True)
    container, database, database_port, password = provision_mysql(run)
    manifest = make_manifest(ROOT, run.name, database_port, rate_checked_at=rate_checked_at,
                             workspace_host=workspace_host, flash=flash)
    if Path(manifest["runtime_root"]) != run or manifest["database"]["schema"] != database:
        raise SmokeLaunchError("s6_smoke_manifest_target_mismatch")
    _write_private_json(run / "execution-manifest.json", manifest)
    java_env = {
        **env, "MAVEN_USER_HOME": str(ROOT / "work/cache/maven-home"),
        "SPRING_PROFILES_ACTIVE": "business-mysql", "MYSQL_USER": "s6_smoke", "MYSQL_PASSWORD": password,
        "MYSQL_JDBC_URL": manifest["database"]["jdbc_url"], "PYTHON_AGENT_URL": manifest["services"]["python_url"],
        "SERVER_ADDRESS": "127.0.0.1", "SERVER_PORT": "8080", "FAQ_INDEX_SYNC_ENABLED": "true",
        "FAQ_COLLECTION_NAME": manifest["index"]["collection"], "FAQ_EMBEDDING_MODEL": manifest["index"]["model"],
        "FAQ_EMBEDDING_DIMENSION": str(manifest["index"]["dimension"]),
    }
    children = []

    def launch(name, command, settings, cwd):
        with (run / f"{name}.log").open("w", encoding="utf-8") as log:
            children.append(subprocess.Popen(command, env=settings, cwd=cwd, stdin=subprocess.DEVNULL,
                                             stdout=log, stderr=subprocess.STDOUT, start_new_session=True))

    try:
        launch("java", [str(ROOT / "java-business-api/mvnw"), "-o", "-f",
                        str(ROOT / "java-business-api/pom.xml"),
                        f"-Dmaven.repo.local={ROOT / 'work/cache/m2'}", "-Dmaven.test.skip=true",
                        "spring-boot:run"], java_env, run)
        launch("vue", [node, "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "5173",
                       "--strictPort"], {**env, "S5_VITE_DISABLE_DOTENV": "1"}, ROOT / "web")
        with httpx.Client(trust_env=False, timeout=2) as probe:
            def healthy():
                if "Netty started on port 8080" not in (run / "java.log").read_text(encoding="utf-8"):
                    return False
                with suppress(httpx.HTTPError):
                    return (probe.get(manifest["services"]["java_url"] + "/api/tickets").raise_for_status().json() == []
                            and probe.get(manifest["services"]["web_url"]).is_success)
                return False

            wait_until(healthy, "S6 Java and Vue", 120, children)
            check_target(run)
            migrations = mysql(container, database,
                               "SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank;")
            if migrations.splitlines() != list("1234567") or any(snapshot(run).values()):
                raise SmokeLaunchError("s6_smoke_migrations_or_baseline_mismatch")
            turn = str(uuid4())
            count = probe.get(manifest["services"]["java_url"] + "/internal/telemetry/llm-calls/count",
                              params={"turn_id": turn}).raise_for_status().json()
            if count != {"turn_id": turn, "count": 0}:
                raise SmokeLaunchError("s6_smoke_log_zero_probe_failed")

        if not offline:
            require_clean(expected_sha)
            check_rate_time(rate_checked_at)
            if parent:
                if history(WORK) != parent:
                    raise SmokeLaunchError("s6_smoke_parent_changed")
                _write_private_json(run / "retry-budget.json", {
                    ("previous" if flash else "first_run"): parent, "retry_run_id": run.name,
                    "cumulative_limit_micros": parent["committed_upper_micros"] + S6_SMOKE_LIMIT_MICROS,
                    "cumulative_http_limit": parent["total_http_attempts"] + S6_SMOKE_LIMITS.total_http_attempts,
                })
            claim(run, manifest, parent=parent)
        ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=S6_SMOKE_PROFILE)
        try:
            os.environ.clear()
            os.environ.update({**env, "MYSQL_JDBC_URL": manifest["database"]["jdbc_url"], "MYSQL_DATABASE": database})
            transport = offline_supplier(manifest["model"]["name"]) if offline else None
            runtime = SmokeRuntime(manifest, ledger, transport=transport)
            if offline:
                os.environ["DASHSCOPE_API_KEY"] = "offline-unusable-key"
                configure_environment({**manifest, "approvals": {**manifest["approvals"],
                    "key_source": "environment:DASHSCOPE_API_KEY"}})
            else:
                configure_environment(manifest)
            asyncio.run(run_agent(run, manifest, runtime))
        except BaseException:
            if not ledger.snapshot()["halted"]:
                ledger.halt("s6_smoke_failed")
            raise
        finally:
            os.environ.pop("DASHSCOPE_API_KEY", None)
            ledger.close()
    finally:
        for process in children:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        for process in children:
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()


def stop(_signal, _frame):
    raise KeyboardInterrupt


def main(argv=None) -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    paid = actions.add_parser("start", help="Run C49/C50 once, with a clean SHA and a fresh rate check.")
    paid.add_argument("--expected-sha", required=True)
    paid.add_argument("--rates-checked-at", required=True)
    paid.add_argument("--confirm-paid-s6-smoke", action="store_true")
    retry = actions.add_parser("retry", help="Run the separately approved C51 retry once.")
    retry.add_argument("--expected-sha", required=True)
    retry.add_argument("--rates-checked-at", required=True)
    retry.add_argument("--workspace-host", required=True)
    retry.add_argument("--confirm-paid-s6-retry", action="store_true")
    flash = actions.add_parser("flash", help="Run the approved C53 Qwen3.8 Flash smoke once.")
    flash.add_argument("--expected-sha", required=True)
    flash.add_argument("--rates-checked-at", required=True)
    flash.add_argument("--workspace-host", required=True)
    flash.add_argument("--confirm-paid-s6-flash", action="store_true")
    offline = actions.add_parser("offline", help="Run the isolated browser rehearsal with a local supplier transport.")
    offline.add_argument("--workspace-host")
    offline.add_argument("--flash", action="store_true")
    proof = actions.add_parser("snapshot", help="Read a new S6 run database without loading the Key.")
    proof.add_argument("run", type=Path)
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, stop)
    try:
        if args.action == "start":
            start(args.expected_sha, args.rates_checked_at, args.confirm_paid_s6_smoke)
        elif args.action == "retry":
            start(args.expected_sha, args.rates_checked_at, args.confirm_paid_s6_retry,
                  workspace_host=args.workspace_host)
        elif args.action == "flash":
            start(args.expected_sha, args.rates_checked_at, args.confirm_paid_s6_flash,
                  workspace_host=args.workspace_host, flash=True)
        elif args.action == "offline":
            start(None, None, False, offline=True, workspace_host=args.workspace_host, flash=args.flash)
        else:
            print(json.dumps(snapshot(args.run.absolute()), ensure_ascii=False, indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(json.dumps({"status": "rejected", "code": getattr(error, "code", type(error).__name__)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
