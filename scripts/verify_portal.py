"""Run the local Sa-Token acceptance against fresh MySQL and Agent state."""
from datetime import datetime, timezone
from contextlib import ExitStack, suppress
import json
import os
from pathlib import Path
import secrets
import subprocess
from uuid import uuid4

import httpx

from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, child_environment, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql



def main():
    if not __debug__:
        raise RuntimeError("Acceptance assertions require Python without -O")
    browser_env = {key: os.environ[key] for key in ("S6_CHROMIUM_EXECUTABLE", "S6_PLAYWRIGHT_MODULE")}
    for path in browser_env.values():
        if not Path(path).is_absolute() or not Path(path).exists():
            raise ValueError("Set the local Chromium executable and Playwright module paths")
    WORK.mkdir(parents=True, exist_ok=True)
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700)
    print(json.dumps({"portal_validation": run.name}), flush=True)
    java_port = int(os.getenv("PORTAL_JAVA_PORT", "8080"))
    agent_port = int(os.getenv("PORTAL_AGENT_PORT", "8000"))
    vue_port = int(os.getenv("PORTAL_VUE_PORT", "5173"))
    env, node = child_environment((java_port, agent_port, vue_port))
    guard = {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": secrets.token_hex(24)}
    admin_password, operator_password, customer_a_password, customer_b_password = [secrets.token_hex(15) for _ in range(4)]
    json_headers = {"X-After-Sales-Request": "1"}
    java_url, agent_url = f"http://127.0.0.1:{java_port}", f"http://127.0.0.1:{agent_port}"
    vue_url = f"http://127.0.0.1:{vue_port}"
    try:
        target = provision_mysql(run)
        with ExitStack() as stack:
            java_env = {**env, **guard, "AFTER_SALES_ADMIN_PASSWORD": admin_password,
                        "SPRING_PROFILES_ACTIVE": "business-mysql",
                        "MYSQL_USER": target["user"], "MYSQL_PASSWORD": target["password"],
                        "MYSQL_JDBC_URL": f"jdbc:mysql://127.0.0.1:{target['port']}/{target['database']}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
                        "PYTHON_AGENT_URL": agent_url, "SERVER_PORT": str(java_port), "SERVER_ADDRESS": "127.0.0.1", "FAQ_INDEX_SYNC_ENABLED": "false"}
            java_stack = stack.enter_context(ExitStack())
            agent_stack = stack.enter_context(ExitStack())

            def start_java(log, settings):
                jar, = (ROOT / "java-business-api/target").glob("after-sales-business-api-*.jar")
                command = ["java", "-jar", str(jar)]
                return java_stack.enter_context(launch(run / log, command, settings, run))

            def start_agent(log):
                command = [str(ROOT / "agent/.venv/bin/python"), "-m", "uvicorn", "after_sales_agent.api:app",
                           "--host", "127.0.0.1", "--port", str(agent_port), "--no-access-log"]
                settings = {**env, **guard, "PYTHONPATH": str(ROOT / "agent/src"), "AGENT_MODEL_PROVIDER": "mock", "UNIFIED_INTENT_ENABLED": "false",
                            "JAVA_BUSINESS_API": java_url, "AGENT_CHECKPOINT_DB": str(run / "portal.sqlite"),
                            "ANONYMIZED_TELEMETRY": "False", "FAQ_CHROMA_PATH": str(run / "chroma"),
                            "AI_CALL_LOG_ENABLED": "false"}
                return agent_stack.enter_context(launch(run / log, command, settings, run))

            java = start_java("java.log", java_env)
            agent = start_agent("agent.log")
            vue = stack.enter_context(launch(run / "vue.log",
                [node, "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", str(vue_port), "--strictPort"],
                {**env, "S5_VITE_DISABLE_DOTENV": "1", "VITE_JAVA_PROXY": java_url}, ROOT / "web"))

            def ready(url, process, label):
                def healthy():
                    with suppress(httpx.HTTPError):
                        return httpx.get(url, timeout=2, trust_env=False).status_code == 200
                    return False
                wait_until(healthy, label, 100, [process])

            ready(agent_url + "/health", agent, "portal agent")
            ready(java_url + "/api/auth/mode", java, "portal Java")
            ready(vue_url + "/", vue, "portal Vite")

            def client():
                return stack.enter_context(httpx.Client(base_url=java_url, trust_env=False, timeout=25, headers=json_headers))

            def sign_in(client, name, password):
                response = client.post("/api/auth/login", json={"username": name, "password": password})
                assert response.status_code == 204, response.status_code
                cookie = response.headers["set-cookie"].lower()
                assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
                return client.get("/api/auth/me").raise_for_status().json()

            def create_account(username, name, password, role, customer=None):
                response = admin.post("/api/admin/accounts", json={"username": username, "display_name": name,
                        "password": password, "role": role, "customer_id": customer})
                assert response.status_code == 201, response.status_code
                return response.json()

            def sql(statement):
                return mysql(target["container"], target["database"], statement)

            anonymous = client()
            assert anonymous.get("/api/tickets").status_code == 401
            assert anonymous.post("/internal/tools/orders/query", json={}).status_code == 403
            assert httpx.get(agent_url + "/internal/admin/sessions?user_id=demo-user", trust_env=False).status_code == 403
            assert anonymous.post("/api/auth/login", json={"username": "admin", "password": secrets.token_hex(16)}).status_code == 401
            admin = client()
            admin_actor = sign_in(admin, "admin", admin_password)
            account_a = create_account("client-a", "测试客户甲", customer_a_password, "CUSTOMER", "demo-user")
            account_b = create_account("client-b", "测试客户乙", customer_b_password, "CUSTOMER")
            operator = create_account("operator", "测试坐席", operator_password, "AGENT")
            empty_password = secrets.token_hex(16)
            create_account("empty-client", "无订单客户", empty_password, "CUSTOMER")
            empty = client()
            assert sign_in(empty, "empty-client", empty_password)["order_id"] is None
            assert empty.post("/api/agent/sessions").status_code == 404
            for name, owner in [("client-b", None), ("duplicate-binding", "demo-user")]:
                response = admin.post("/api/admin/accounts", json={"username": name, "display_name": "重复测试",
                                      "password": secrets.token_hex(16), "role": "CUSTOMER", "customer_id": owner})
                assert response.status_code == 409
            assert sql("SELECT COUNT(*) FROM user_customer") == "3"
            customer_b = account_b["customer_id"]
            assert sql("SELECT max(version+0) FROM flyway_schema_history WHERE success") == "32"
            sql(f"""INSERT INTO order_main
                (order_id, customer_id, item_name, paid_amount, order_status, paid_at, created_at, updated_at)
                VALUES ('OD20261201002','{customer_b}','验证订单乙',29.90,'WAITING_FOR_DELIVERY',
                        UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6));""")
            a, b, seat = client(), client(), client()
            assert sign_in(a, "client-a", customer_a_password)["order_id"] == "OD20261015001"
            assert sign_in(b, "client-b", customer_b_password)["order_id"] == "OD20261201002"
            assert sign_in(seat, "operator", operator_password)["role"] == "AGENT"

            for actor, paths in [(a, ["/api/tickets", "/api/faqs", "/api/admin/accounts"]),
                                 (seat, ["/api/agent/sessions", "/api/faqs", "/api/admin/accounts"]),
                                 (admin, ["/api/agent/sessions", "/api/tickets"])]:
                for protected in paths:
                    assert actor.get(protected).status_code == 403
            thread_a = a.post("/api/agent/sessions").raise_for_status().json()["thread_id"]
            thread_b = b.post("/api/agent/sessions").raise_for_status().json()["thread_id"]
            query = b.post("/api/agent/chat", json={"thread_id": thread_b, "message": "请查订单状态",
                         "user_id": "demo-user", "order_id": "OD20261015001"}).raise_for_status().text
            assert "OD20261201002" in query and "OD20261015001" not in query
            assert a.get("/api/agent/sessions/" + thread_b).status_code == 404
            assert b.get("/api/agent/sessions/" + thread_a).status_code == 404
            path = "/api/admin/customers/" + customer_b + "/sessions"
            assert a.get(path).status_code == 403 and seat.get(path).status_code == 403
            assert admin.get(path + "/" + thread_a).status_code == 404
            list_result = admin.get(path).raise_for_status().json()
            assert [item["thread_id"] for item in list_result["items"]] == [thread_b]
            history = admin.get(path + "/" + thread_b).raise_for_status().json()
            assert set(history) == {"session", "messages", "next_sequence", "has_more"}
            assert any(message["text"] == "请查订单状态" for message in history["messages"])
            assert sql(f"""SELECT COUNT(*) FROM log_operation
                WHERE operation_type='PORTAL_HISTORY_READ' AND actor_id='{admin_actor["id"]}'
                AND customer_id='{customer_b}' AND agent_thread_id='{thread_b}';""") == "1"
            assert sql(f"""SELECT COUNT(*) FROM log_operation
                WHERE operation_type='QUERY_ORDER' AND customer_id='{customer_b}' AND biz_id='OD20261201002';""") == "1"

            log_path = "/api/admin/logs/"
            for kind in ("logins", "operations", "agent-runs", "model-calls"):
                for suffix in ("", "/summary", "/" + admin_actor["id"]):
                    for visitor, expected in ((anonymous, 401), (a, 403), (seat, 403)):
                        assert visitor.get(log_path + kind + suffix).status_code == expected
            for status in ("SUCCESS", "FAILED"):
                login_rows = admin.get(log_path + "logins", params={"username": "admin", "result": status}).raise_for_status().json()
                assert login_rows["items"] and all(row["result"] == status for row in login_rows["items"])
                assert all("password" not in row for row in login_rows["items"])
            assert anonymous.post("/api/auth/login", headers={"User-Agent": "Mozilla/5.0 (Android; UA_CANARY) Chrome/125.0 Mobile"},
                                  json={"username": "missing-account", "password": secrets.token_hex(16)}).status_code == 401
            missing = admin.get(log_path + "logins", params={"username": "missing-account"}).raise_for_status().json()["items"]
            assert len(missing) == 1 and missing[0]["account_id"] is None
            assert missing[0]["user_agent"] == "Chrome · Android · 移动端"
            assert sql("SELECT user_agent FROM log_login WHERE username='missing-account'") == missing[0]["user_agent"]
            assert admin.get(log_path + "logins", params={"limit": 101}).status_code == 400
            assert admin.get(log_path + "operations", params={"sort": "invalid"}).status_code == 400

            def completed_run():
                nonlocal run_entry
                page = admin.get(log_path + "agent-runs", params={"thread_id": thread_b}).raise_for_status().json()
                run_rows = page["items"]
                if run_rows and run_rows[0]["log_state"] == "NO_CALLS":
                    run_entry = run_rows[0]
                    assert page["traces"][run_entry["id"]]["tool_count"] >= 0
                    return True
                return False

            run_entry = None
            wait_until(completed_run, "Mock Agent run metadata", 10, [java, agent])
            assert run_entry["username"] == "client-b" and run_entry["customer_id"] == customer_b
            assert run_entry["call_count"] == 0 and run_entry["input_tokens"] is None
            assert run_entry["duration_ms"] >= 0 and run_entry["proxy_ms"] >= 0
            run_path = log_path + "agent-runs/" + run_entry["id"]
            assert admin.get(run_path).raise_for_status().json()["turn_id"] == run_entry["turn_id"]
            run_events = admin.get(run_path + "/events").raise_for_status().json()["items"]
            assert run_events[-1]["degraded"] is False and not run_events[-1]["degradation_reasons"]
            assert any("订单号" in event.get("input_summary", "") for event in run_events)
            assert "OD20261201002" not in str(run_events)
            assert run_events[-1]["type"] == "done" and all("content" not in row for row in run_events)
            assert admin.get(run_path + "/calls").raise_for_status().json()["items"] == []
            assert anonymous.post("/internal/telemetry/agent-runs/" + run_entry["id"], json={}).status_code == 403
            sql("RENAME TABLE log_login TO sys_login_log_fault_fixture")
            try:
                denied = client()
                assert denied.post("/api/auth/login", json={"username": "admin", "password": admin_password}).status_code == 503
                assert not denied.cookies and denied.get("/api/auth/me").status_code == 401
                assert denied.post("/api/auth/login", json={"username": "admin", "password": "invalid"}).status_code == 401
            finally:
                sql("RENAME TABLE sys_login_log_fault_fixture TO log_login")

            assert a.get("/api/tickets").status_code == 403
            outcome = b.post("/api/agent/chat", json={"thread_id": thread_b, "message": "我要投诉配送通知显示过早，请建一张投诉工单。"}).raise_for_status().text
            queue = seat.get("/api/tickets").raise_for_status().json()
            assert queue and queue[0]["ticket_id"] in outcome, "Shared queue missing second customer's ticket"
            ticket_path = "/api/tickets/" + queue[0]["ticket_id"] + "/status"
            assert a.patch(ticket_path, json={"status": "PROCESSING"}).status_code == 403
            handoff = next(row["id"] for row in seat.get("/api/handoffs/queue").raise_for_status().json()
                           if row["ticket_id"] == queue[0]["ticket_id"])
            seat.post(f"/api/handoffs/{handoff}/claim").raise_for_status()
            seat.post(f"/api/handoffs/{handoff}/end").raise_for_status()
            assert seat.patch(ticket_path, json={"status": "RESOLVED", "conclusion": "已核对配送通知"}).status_code == 200
            assert sql(f"""SELECT COUNT(*) FROM ticket_status_history
                 WHERE actor_type='AGENT' AND remark LIKE '%{operator["id"]}%';""") == "2"
            print(json.dumps({"java_sessions": "passed", "order_owner": "passed", "server_role_checks": "passed",
                              "cross_customer_read_audit": "passed", "shared_ticket": "resolved"}), flush=True)

            status_path = "/api/admin/accounts/" + account_a["id"]
            assert admin.patch(status_path, json={"enabled": False}).status_code == 204
            assert a.get("/api/auth/me").status_code == 401
            assert anonymous.post("/api/auth/login", json={"username": "client-a", "password": customer_a_password}).status_code == 401
            assert admin.patch(status_path, json={"enabled": True}).status_code == 204
            assert a.get("/api/auth/me").status_code == 401
            assert sign_in(a, "client-a", customer_a_password)["id"] == account_a["id"]
            assert a.post("/api/auth/logout").status_code == 204
            assert a.get("/api/auth/me").status_code == 401
            print(json.dumps({"disable_reenable_and_logout": "passed"}), flush=True)

            def browser(phase):
                result = subprocess.run([node, str(ROOT / "scripts/verify_portal_browser.cjs"), phase],
                    env={**env, **browser_env, "PORTAL_BASE_URL": vue_url, "PORTAL_ADMIN_PASSWORD": admin_password,
                         "PORTAL_OPERATOR_PASSWORD": operator_password, "PORTAL_EMPTY_PASSWORD": empty_password,
                         "PORTAL_A_PASSWORD": customer_a_password, "PORTAL_B_PASSWORD": customer_b_password},
                    cwd=ROOT, text=True, capture_output=True, timeout=120)
                if result.returncode:
                    (run / f"{phase}.stderr").write_text(result.stderr)
                    raise RuntimeError(f"portal_browser_{phase}_failed")
                return json.loads(result.stdout)

            basic = browser("roles")
            cancelled = browser("cancel")
            assert sql("SELECT COUNT(*) FROM refund_preview WHERE customer_id='demo-user' AND preview_status='CANCELLED'") == "1"
            assert sql("SELECT COUNT(*) FROM refund_application") == "0"
            assert sql("SELECT COUNT(*) FROM ticket_main WHERE customer_id='demo-user'") == "0"
            pending = browser("preview")
            assert sql("SELECT COUNT(*) FROM refund_preview WHERE customer_id='demo-user' AND preview_status='ELIGIBLE'") == "1"
            assert sql("SELECT COUNT(*) FROM refund_application") == "0"
            assert sql("SELECT COUNT(*) FROM ticket_main WHERE customer_id='demo-user'") == "0"
            java_stack.close()
            agent_stack.close()
            agent = start_agent("agent-restart.log")
            ready(agent_url + "/health", agent, "restarted Agent")
            java_env.pop("AFTER_SALES_ADMIN_PASSWORD")
            java = start_java("java-restart.log", java_env)
            ready(java_url + "/api/auth/mode", java, "restarted Java")
            for actor in (admin, seat, b):
                assert actor.get("/api/auth/me").status_code == 401
            sign_in(admin, "admin", admin_password)
            assert sql("SELECT COUNT(*) FROM user_account WHERE role='ADMIN'") == "1"
            assert sign_in(seat, "operator", operator_password)["id"] == operator["id"]
            finished = browser("finish")
            assert finished["thread_id"] == pending["thread_id"]
            assert finished["thread_id"] != cancelled["thread_id"]
            assert finished["refund_id"] == sql("SELECT refund_id FROM refund_application WHERE customer_id='demo-user' "
                                                "AND order_id='OD20261015001' AND amount=199.00")
            assert finished["ticket_id"] == sql("SELECT ticket_id FROM ticket_main WHERE customer_id='demo-user' AND status='RESOLVED'")
            assert sql("SELECT COUNT(*) FROM refund_application") == "1"
            assert sql("SELECT COUNT(*) FROM ticket_main WHERE status='RESOLVED'") == "2"
            assert sql(f"SELECT COUNT(*) FROM ticket_status_history WHERE ticket_id='{finished['ticket_id']}' "
                       f"AND actor_type='AGENT' AND remark LIKE '%{operator['id']}%'") == "2"
            assert sql("SELECT COUNT(*) FROM faq_global WHERE deleted_at IS NOT NULL") == "1"
            assert sql("SELECT COUNT(*) FROM log_llm_call") == "0"

            # Exercise real page boundaries and compare each successful read with its audit row.
            for index in range(18):
                create_account(f"page-{index:02d}", "分页坐席", operator_password, "AGENT")
            first = admin.get("/api/admin/accounts").raise_for_status().json()
            last = admin.get("/api/admin/accounts?offset=20").raise_for_status().json()
            assert first["has_more"] and not last["has_more"] and len(first["items"]) == 20
            ids = [item["id"] for item in first["items"] + last["items"]]
            assert len(ids) == len(set(ids)) == int(sql("SELECT COUNT(*) FROM user_account WHERE role<>'ADMIN'"))
            sign_in(b, "client-b", customer_b_password)
            for _ in range(20):
                b.post("/api/agent/sessions").raise_for_status()
            audit_sql = (f"SELECT COUNT(*) FROM log_operation WHERE operation_type='PORTAL_HISTORY_READ' "
                         f"AND actor_id='{admin_actor['id']}' AND customer_id='{customer_b}'")
            before = int(sql(audit_sql))
            first = admin.get(path).raise_for_status().json()
            last = admin.get(path, params={"cursor": first["next_cursor"]}).raise_for_status().json()
            threads = [session["thread_id"] for session in first["items"] + last["items"]]
            assert len(first["items"]) == 20 and last["next_cursor"] is None and len(set(threads)) == len(threads)
            assert len(threads) == 21 and thread_b in threads
            assert int(sql(audit_sql)) == before + 2
            sequence, message_ids, pages, system_messages = 0, [], 0, 0
            # Generate sufficient observable events through the normal chat entry point.
            for _ in range(12):
                b.post("/api/agent/chat", json={"thread_id": thread_b, "message": "请查订单状态"}).raise_for_status()
            while True:
                detail = admin.get(path + "/" + thread_b, params={"after_sequence": sequence}).raise_for_status().json()
                assert set(detail) == {"session", "messages", "next_sequence", "has_more"}
                for message in detail["messages"]:
                    fields = {"id", "role", "text", "citations", "turn_id", "timestamp", "sequence", "faq_status"}
                    if message["id"].startswith("handoff:"):
                        assert message["role"] == "system" and message["sender_name"]
                        fields.add("sender_name")
                        system_messages += 1
                    else:
                        assert message["role"] in {"user", "assistant"}
                    assert set(message) == fields
                    message_ids.append(message["id"])
                pages += 1
                if not detail["has_more"]:
                    break
                assert detail["next_sequence"] > sequence
                sequence = detail["next_sequence"]
            assert pages >= 2 and len(message_ids) == len(set(message_ids)) == 28 + system_messages
            assert system_messages == 3
            assert int(sql(audit_sql)) == before + 2 + pages
            # These labeled fixture calls exercise the existing ingestion endpoint without a supplier request.
            now = datetime.now(timezone.utc).isoformat()
            fixture_turn = str(uuid4())
            fixture_thread = "log-fixture-thread"
            fixture_calls = [
                {"call_id": str(uuid4()), "turn_id": fixture_turn,
                 "agent_thread_id": fixture_thread, "provider": "integration_test",
                 "model_name": "log-center-fixture", "call_type": kind, "input_tokens": count,
                 "output_tokens": output, "duration_ms": 9, "status": status,
                 "error_code": "TIMEOUT" if status == "FAILED" else None, "started_at": now, "finished_at": now}
                for kind, status, count, output in [
                    ("AGENT_CHAT", "SUCCESS", 12, 5), ("QUERY_EMBEDDING", "SUCCESS", 3, None),
                    ("AGENT_CHAT", "FAILED", None, None), ("INDEX_EMBEDDING", "SUCCESS", 7, None)]]
            batch = java_url + "/internal/telemetry/llm-calls/batch"
            kwargs = {"headers": {"X-After-Sales-Internal": guard["AFTER_SALES_INTERNAL_TOKEN"]}, "trust_env": False}
            assert httpx.post(batch, json={"calls": fixture_calls}, **kwargs).raise_for_status().json()["accepted"] == 4
            assert httpx.post(batch, json={"calls": fixture_calls}, **kwargs).raise_for_status().json()["duplicates"] == 4
            model_filter = {"model_name": "log-center-fixture"}
            model_summary = admin.get(log_path + "model-calls/summary", params=model_filter).raise_for_status().json()
            assert model_summary["call_count"] == 4 and model_summary["successful_calls"] == 3
            assert model_summary["input_tokens"] == 22 and model_summary["output_tokens"] == 5
            assert model_summary["unknown_usage"] == 1
            models = admin.get(log_path + "model-calls", params=model_filter).raise_for_status().json()["items"]
            assert {row["source"] for row in models} == {"UNLINKED", "SYSTEM"}
            assert all(row["provider"] == "integration_test" for row in models)
            fixture_run = str(uuid4())
            sql(f"""INSERT INTO log_agent_run (id, account_id, username, customer_id, kind, status, created_at)
                VALUES ('{fixture_run}', '{account_b["id"]}', 'client-b', '{customer_b}', 'CHAT', 'PENDING', UTC_TIMESTAMP(6))""")
            report = {"customer_id": customer_b, "thread_id": fixture_thread, "turn_id": fixture_turn,
                      "task_id": fixture_turn, "provider": "integration_test", "started_at": now,
                      "finished_at": now, "duration_ms": 9, "expected_calls": 3, "status": "IDLE"}
            outcome_url = java_url + "/internal/telemetry/agent-runs/" + fixture_run
            assert httpx.post(outcome_url, json={**report, "customer_id": "demo-user"}, **kwargs).status_code == 409
            for _ in range(2):
                assert httpx.post(outcome_url, json=report, **kwargs).status_code == 204
            assert httpx.post(outcome_url, json={**report, "expected_calls": 4}, **kwargs).status_code == 409
            linked = admin.get(log_path + "agent-runs/" + fixture_run).raise_for_status().json()
            assert linked["log_state"] == "MATCHED" and linked["call_count"] == 3
            assert linked["input_tokens"] == 15 and linked["output_tokens"] == 5
            assert linked["unknown_usage"] == 1 and linked["username"] == "client-b"
            java_stack.close()
            java = start_java("java-expiry.log", {**java_env, "SA_TOKEN_TIMEOUT": "4"})
            ready(java_url + "/api/auth/mode", java, "short session Java")
            expiry = browser("expiry")
            evidence = {"run_id": run.name, "status": "passed", "roles": basic, "expiry": expiry, "cancel": cancelled,
                        "pending_before_restart": pending, "completed_after_login": finished,
                        "history_session_pages": 2, "history_message_pages": pages,
                        "history_reads_audited": 2 + pages, "refund_applications": 1, "resolved_tickets": 2,
                        "log_center": {"login_fault": "passed", "fixture_calls": 4, "run_linked_calls": 3,
                                       "mock_call_count": 0, "supplier_requests": 0}}
            (run / "portal-result.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
            print(json.dumps(evidence, ensure_ascii=False), flush=True)
    finally:
        if (run / "target.json").is_file():
            container, _, _ = check_target(run)
            docker("stop", container)


if __name__ == "__main__":
    main()
