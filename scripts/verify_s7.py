"""Verify the production gateway and restore fresh S7 Compose volumes using Mock."""

import argparse
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
from time import monotonic, sleep
from uuid import uuid4

import httpx

from s7_full_stack import ROOT, Stack, docker, require_local_docker


HEADERS = {"X-After-Sales-Request": "1"}
MIGRATIONS = "SELECT version,checksum FROM flyway_schema_history WHERE success ORDER BY installed_rank"
ORDER_B = "OD20261201002"


def wait_for(predicate, label, timeout=35):
    until = monotonic() + timeout
    while monotonic() < until:
        with suppress(httpx.HTTPError):
            result = predicate()
            if result:
                return result
        sleep(0.25)
    raise AssertionError(f"Timed out waiting for {label}")


def web_client(stack):
    return httpx.Client(base_url=stack.url, headers=HEADERS, trust_env=False, timeout=20)


def login(client, user, password):
    result = client.post("/api/auth/login", json={"username": user, "password": password})
    assert result.status_code == 204, result.status_code
    cookie = result.headers["set-cookie"].lower()
    assert all(item in cookie for item in ("httponly", "samesite=strict", "path=/api", "max-age=28800"))
    assert "; secure" not in cookie
    return client.get("/api/auth/me").raise_for_status().json()


def account(admin, user, name, password, role, customer=None):
    response = admin.post("/api/admin/accounts", json={"username": user, "display_name": name,
        "password": password, "role": role, "customer_id": customer})
    assert response.status_code == 201, response.status_code
    return response.json()


def browser(stack, node, browser_env, passwords, phase):
    result = subprocess.run([node, str(ROOT / "scripts/verify_portal_browser.cjs"), phase], cwd=ROOT,
        env={"PATH": os.environ["PATH"], **browser_env, **passwords, "PORTAL_BASE_URL": stack.url},
        text=True, capture_output=True, timeout=120)
    if result.returncode:
        (stack.directory / f"browser-{phase}.stderr").write_text(result.stderr)
        raise AssertionError(f"Browser step {phase} failed. See the private run directory.")
    return json.loads(result.stdout)


def stream(customer, thread, *, abort_early=False):
    started = monotonic()
    events = []
    with customer.stream("POST", "/api/agent/chat", json={"thread_id": thread, "message": "请查订单状态"}) as reply:
        reply.raise_for_status()
        assert reply.headers["content-type"].startswith("text/event-stream")
        assert "no-store" in reply.headers["cache-control"]
        assert "content-encoding" not in reply.headers
        for line in reply.iter_lines():
            if line.startswith("data: "):
                events.append({"type": json.loads(line[6:])["type"], "elapsed": monotonic() - started})
                if abort_early:
                    return events
    assert events[0]["type"] != "done" and events[-1]["type"] == "done"
    assert not any(event["type"] == "error" for event in events)
    return events


def check_gateway(stack):
    for service in ("gateway", "java", "agent", "mysql"):
        container = stack.compose("ps", "-q", service, capture=True)
        bindings = json.loads(docker("inspect", "--format", "{{json .HostConfig.PortBindings}}", container, capture=True))
        expected = {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(stack.settings()["port"])}]}
        assert bindings == expected if service == "gateway" else not bindings
        env = docker("inspect", "--format", "{{range .Config.Env}}{{println (index (split . \"=\") 0)}}{{end}}",
                     container, capture=True).splitlines()
        assert not set(env) & {"DASHSCOPE_API_KEY", "AFTER_SALES_ADMIN_PASSWORD", "AFTER_SALES_INTERNAL_TOKEN", "MYSQL_PASSWORD"}
        mounts = docker("inspect", "--format", "{{range .Mounts}}{{println .Destination}}{{end}}", container, capture=True)
        assert "/run/secrets/admin_password" not in mounts
    assert docker("network", "inspect", "--format", "{{.Internal}}", f"{stack.project}_agent", capture=True) == "true"
    assert docker("network", "inspect", "--format", "{{.Internal}}", f"{stack.project}_database", capture=True) == "true"
    stack.compose("exec", "-T", "agent", "/opt/s7/agent-entry.sh", "python", "-c",
                  "import os; assert not os.getenv('DASHSCOPE_API_KEY') and os.getuid() == 10001;")
    with web_client(stack) as public:
        html = public.get("/").raise_for_status().text
        assert "/assets/" in html and "/src/main.js" not in html
        assert public.get("/api/auth/mode").raise_for_status().json()["mode"] == "sa-token"
        for path in ("/.env", "/internal/deployment/ready", "/agent/sessions"):
            assert public.get(path).status_code == 404
        assert public.get("/api/tickets").status_code == 401
        assert public.post("/api/auth/login", json={"username": "admin", "password": "invalid"}).status_code == 401
        assert public.post("/api/auth/logout", headers={"X-After-Sales-Request": ""}).status_code == 403
    stack.compose("exec", "-T", "agent", "python", "-c",
                  "import httpx; assert httpx.get('http://java:8080/internal/deployment/ready').status_code == 403; "
                  "assert httpx.get('http://127.0.0.1:8000/internal/admin/sessions?user_id=demo-user').status_code == 403")


def run_index(stack, build):
    command = ("exec", "-T", "agent", "/opt/s7/agent-entry.sh", "python")
    if build:
        with (ROOT / "scripts/verify_s7_index.py").open("rb") as code:
            return json.loads(stack.compose(*command, "-", stdin=code, capture=True))
    return json.loads(stack.compose(*command, "-m", "after_sales_agent.faq_index", "check",
                    "--path", "/data/chroma/s7-acceptance", "--collection", "s7_restore_fixture", capture=True))


def exercise_workflows(stack, node, browser_env):
    admin_password = (stack.secrets / "admin_password").read_text().strip()
    operator, customer_a, customer_b, empty = [secrets.token_hex(16) for _ in range(4)]
    credentials = {"PORTAL_ADMIN_PASSWORD": admin_password, "PORTAL_OPERATOR_PASSWORD": operator,
        "PORTAL_A_PASSWORD": customer_a, "PORTAL_B_PASSWORD": customer_b, "PORTAL_EMPTY_PASSWORD": empty}
    first_migrations = stack.sql(MIGRATIONS)
    assert [row.split()[0] for row in first_migrations.splitlines()] == list("123456789")
    seeded = json.loads(stack.seed(capture=True))
    assert seeded == json.loads(stack.seed(capture=True)) and len(seeded["items"]) == 6
    with ExitStack() as clients:
        admin, a, b, seat = [clients.enter_context(web_client(stack)) for _ in range(4)]
        first_admin = login(admin, "admin", admin_password)
        account_a = account(admin, "client-a", "测试客户甲", customer_a, "CUSTOMER", "demo-user")
        account_b = account(admin, "client-b", "测试客户乙", customer_b, "CUSTOMER")
        agent = account(admin, "operator", "测试坐席", operator, "AGENT")
        account(admin, "empty-client", "无订单客户", empty, "CUSTOMER")
        owner = account_b["customer_id"]
        stack.sql(f"""INSERT INTO sales_order (order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at)
                VALUES ('{ORDER_B}','{owner}','S7 合成订单',29.90,'WAITING_FOR_DELIVERY',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""")
        assert login(a, "client-a", customer_a)["order_id"] == "OD20261015001"
        assert login(b, "client-b", customer_b)["order_id"] == ORDER_B
        assert login(seat, "operator", operator)["id"] == agent["id"]
        assert (a.get("/api/tickets").status_code, seat.get("/api/agent/sessions").status_code,
                admin.get("/api/tickets").status_code) == (403, 403, 403)
        thread_b = b.post("/api/agent/sessions").raise_for_status().json()["thread_id"]
        assert a.get(f"/api/agent/sessions/{thread_b}").status_code == 404
        query_events = stream(b, thread_b)
        roles = browser(stack, node, browser_env, credentials, "roles")
        # Load a separate conversation, close the POST stream after its first event, and recover via the directory.
        disconnected = b.post("/api/agent/sessions").raise_for_status().json()["thread_id"]
        aborted = stream(b, disconnected, abort_early=True)
        assert aborted[0]["type"] != "done"
        def recovered_history():
            detail = b.get(f"/api/agent/sessions/{disconnected}").raise_for_status().json()
            return detail["task_status"] == "IDLE" and any(
                event["type"] == "done" for event in detail["events"])

        wait_for(recovered_history, "customer history following SSE disconnect")
        audit_sql = (f"SELECT COUNT(*) FROM sys_operation_log WHERE operation_type='PORTAL_HISTORY_READ' "
                     f"AND actor_id='{first_admin['id']}' AND customer_id='{owner}'")
        before = int(stack.sql(audit_sql))
        path = f"/api/admin/customers/{owner}/sessions"
        assert a.get(path).status_code == seat.get(path).status_code == 403
        for _ in range(19):
            b.post("/api/agent/sessions").raise_for_status()
        page = admin.get(path).raise_for_status().json()
        second = admin.get(path, params={"cursor": page["next_cursor"]}).raise_for_status().json()
        assert len({item["thread_id"] for item in page["items"] + second["items"]}) == 21
        assert admin.get(f"{path}/{thread_b}").raise_for_status().json()["messages"]
        assert int(stack.sql(audit_sql)) == before + 3
        access_path = f"/api/admin/accounts/{account_a['id']}"
        assert admin.patch(access_path, json={"enabled": False}).status_code == 204
        assert a.get("/api/auth/me").status_code == 401
        assert admin.patch(access_path, json={"enabled": True}).status_code == 204
        assert a.get("/api/auth/me").status_code == 401
        login(a, "client-a", customer_a)
        browser(stack, node, browser_env, credentials, "cancel")
        assert stack.sql("SELECT COUNT(*) FROM refund_preview WHERE preview_status='CANCELLED'") == "1"
        pending = browser(stack, node, browser_env, credentials, "preview")
        assert stack.sql("SELECT COUNT(*) FROM refund_application") == "0"
        assert stack.sql("SELECT COUNT(*) FROM service_ticket") == "0"
        stack.compose("restart", "agent")
        stack.up()
        assert a.get("/api/auth/me").status_code == 200
        assert a.get(f"/api/agent/sessions/{pending['thread_id']}").raise_for_status().json()["approval"] is not None
        stack.compose("up", "-d", "--no-build", "--force-recreate", "--wait", "--wait-timeout", "100", "java")
        wait_for(lambda: a.get("/api/auth/me").status_code == 401, "Java restart and old cookie rejection")
        finished = browser(stack, node, browser_env, credentials, "finish")
        assert finished["thread_id"] == pending["thread_id"]
        assert stack.sql("SELECT refund_id FROM refund_application WHERE amount=199.00") == finished["refund_id"]
        assert stack.sql("SELECT ticket_id FROM service_ticket WHERE status='RESOLVED'") == finished["ticket_id"]
        assert stack.sql(f"SELECT COUNT(*) FROM ticket_status_history WHERE actor_type='AGENT' AND remark LIKE '%{agent['id']}%'") == "2"
        assert stack.sql("SELECT COUNT(*) FROM ai_llm_call_log") == "0"
        assert stack.sql(MIGRATIONS) == first_migrations
        index = run_index(stack, build=True)
        assert index["count"] == 6
        assert stack.sql("SELECT COUNT(*) FROM faq_document WHERE deleted_at IS NOT NULL") == "1"
        expiry_override = stack.directory / "expiry-test.yml"
        expiry_override.write_text('services:\n  java:\n    environment:\n      SA_TOKEN_TIMEOUT: "4"\n')
        stack.compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "100", "java", override=expiry_override)
        with web_client(stack) as anonymous:
            wait_for(lambda: anonymous.get("/api/auth/mode").status_code == 200, "short session Java")
        expiry = browser(stack, node, browser_env, credentials, "expiry")
        stack.up()
    return {"browser": roles, "receipt": finished, "sse": query_events, "disconnect_recovered": True,
            "java_recreated": True, "agent_restarted": True, "expiry": expiry, "chosen_index": index,
            "administrator": first_admin["id"], "operator": agent["id"], "audit_rows": stack.sql(
                "SELECT COUNT(*) FROM sys_operation_log WHERE operation_type='PORTAL_HISTORY_READ'")}, credentials


def verify_restore(source, restored, port, evidence, credentials):
    backup = source.directory / "snapshot"
    source.compose("down")
    source.up()
    result = evidence["receipt"]
    with web_client(source) as customer:
        login(customer, "client-a", credentials["PORTAL_A_PASSWORD"])
        history = customer.get(f"/api/agent/sessions/{result['thread_id']}").raise_for_status().text
        assert all(result[key] in history for key in ("refund_id", "ticket_id"))
    evidence["full_stack_recreated"] = True
    started = monotonic()
    source.backup(backup)
    evidence["backup_seconds"] = round(monotonic() - started, 3)
    with tempfile.TemporaryDirectory(dir=source.directory, prefix="tampered-") as temporary:
        candidate = Path(temporary)
        shutil.copyfile(backup / "manifest.json", candidate / "manifest.json")
        shutil.copyfile(backup / "agent.tar.gz", candidate / "agent.tar.gz")
        (candidate / "mysql.sql").write_text("-- altered snapshot\n")
        try:
            restored.restore(candidate, port)
        except ValueError as error:
            assert "integrity check failed" in str(error) and not restored.directory.exists()
        else:
            raise AssertionError("S7 restore accepted a modified snapshot")
    started = monotonic()
    restored.restore(backup, port)
    evidence["restore_seconds"] = round(monotonic() - started, 3)
    assert restored.sql(MIGRATIONS) == source.sql(MIGRATIONS)
    assert restored.sql("SELECT refund_id FROM refund_application WHERE amount=199.00") == result["refund_id"]
    assert restored.sql("SELECT ticket_id FROM service_ticket WHERE status='RESOLVED'") == result["ticket_id"]
    assert restored.sql("SELECT COUNT(*) FROM faq_document WHERE deleted_at IS NOT NULL") == "1"
    assert restored.sql("SELECT COUNT(*) FROM ai_llm_call_log") == "0"
    assert restored.sql("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type='PORTAL_HISTORY_READ'") == evidence["audit_rows"]
    assert run_index(restored, build=False) == evidence["chosen_index"]
    with web_client(restored) as a, web_client(restored) as admin:
        assert login(admin, "admin", credentials["PORTAL_ADMIN_PASSWORD"])["id"] == evidence["administrator"]
        login(a, "client-a", credentials["PORTAL_A_PASSWORD"])
        history = a.get(f"/api/agent/sessions/{result['thread_id']}").raise_for_status().text
        assert all(result[key] in history for key in ("refund_id", "ticket_id"))
    return json.loads((backup / "manifest.json").read_text())


def verify_upgrade(upgraded, port, tag):
    upgraded.init(port, tag)
    upgraded.compose("up", "-d", "--wait", "--wait-timeout", "120", "mysql")
    upgraded.compose("run", "--detach", "--rm", "--no-deps", "--name", f"{upgraded.project}-v7", "--entrypoint", "sh",
        "java", "-ec", 'export MYSQL_PASSWORD=$(cat /run/secrets/mysql_password); '
        'export AFTER_SALES_AUTH_MODE=demo SERVER_ADDRESS=127.0.0.1; exec java -jar /opt/s7/portal.jar')
    try:
        # Boot the normal demo-profile migration locations in a private one-off container only.
        wait_for(lambda: upgraded.sql("SELECT COUNT(*) FROM information_schema.tables WHERE "
            "table_schema=DATABASE() AND table_name='flyway_schema_history'") == "1", "Flyway history", timeout=100)
        wait_for(lambda: upgraded.sql("SELECT COUNT(*) FROM flyway_schema_history WHERE success AND version='7'")
                 == "1", "V7 isolated migration", timeout=100)
        initial = upgraded.sql(MIGRATIONS)
        assert [row.split()[0] for row in initial.splitlines()] == list("1234567")
    finally:
        docker("stop", f"{upgraded.project}-v7")
    upgraded.up()
    final = upgraded.sql(MIGRATIONS).splitlines()
    assert final[:-2] == initial.splitlines() and [row.split()[0] for row in final[-2:]] == ["8", "9"]
    assert upgraded.sql("SELECT COUNT(*) FROM sales_order WHERE order_id='OD20261015001'") == "1"
    assert upgraded.sql("SELECT COUNT(*) FROM portal_account WHERE role='ADMIN'") == "1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--node", default="node")
    parser.add_argument("--port", type=int, default=18087, help="use this port and the following two ports")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run S7 acceptance without Python -O")
    browser_env = {key: os.environ[key] for key in ("S6_CHROMIUM_EXECUTABLE", "S6_PLAYWRIGHT_MODULE")}
    assert all(Path(value).is_absolute() and Path(value).exists() for value in browser_env.values())
    os.umask(0o077)
    require_local_docker()
    run = uuid4().hex[:12]
    source, restored, upgraded = [Stack(f"{kind}-{run}") for kind in ("verify", "restore", "upgrade")]
    source.init(args.port, args.tag)
    print(f"S7 evidence directory: {source.directory}", flush=True)
    try:
        source.up()
        check_gateway(source)
        print("S7 production gateway and isolated runtime passed", flush=True)
        evidence, credentials = exercise_workflows(source, args.node, browser_env)
        print("S7 browser workflow, SSE disconnect and restarts passed", flush=True)
        evidence["backup"] = verify_restore(source, restored, args.port + 1, evidence, credentials)
        print("S7 restore into new volumes passed", flush=True)
        verify_upgrade(upgraded, args.port + 2, args.tag)
        evidence.update(status="passed", zero_supplier_calls=True, upgrade_v7_v9=True,
                        verified_utc=datetime.now(timezone.utc).isoformat())
        (source.directory / "result.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        print("S7 isolated V7 to V9 upgrade passed", flush=True)
    finally:
        for stack in (upgraded, restored, source):
            if (stack.directory / "settings.json").exists():
                stack.compose("down", "--remove-orphans")


if __name__ == "__main__":
    main()
