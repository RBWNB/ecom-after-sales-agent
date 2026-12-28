"""在独立库、端口和浏览器身份下验收实时坐席。只使用本地 Mock。"""
import json
import os
import secrets
import shutil
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from pathlib import Path
from uuid import uuid4

import httpx

from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql


def main():
    if not __debug__:
        raise RuntimeError("验证需要启用断言")
    node = shutil.which("node")
    chrome = os.environ["S6_CHROMIUM_EXECUTABLE"]
    playwright = os.environ["S6_PLAYWRIGHT_MODULE"]
    java = shutil.which("java")
    jar = next((ROOT / "java-business-api/target").glob("after-sales-business-api-*.jar"))
    assert all(Path(path).exists() for path in (node, chrome, playwright, java))
    first_port = int(os.environ.get("HANDOFF_TEST_PORT", "18170"))
    ports = range(first_port, first_port + 3)
    for port in ports:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    api, agent, vue = [f"http://127.0.0.1:{port}" for port in ports]
    run = WORK / str(uuid4())
    run.mkdir(parents=True, mode=0o700)
    print("验证目录", run, flush=True)
    base = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "LANG": "en_US.UTF-8", "TZ": "UTC"}
    guard = {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": secrets.token_hex(24),
             "AFTER_SALES_AUTH_CAPTCHA_ENABLED": "false", "LIVE_ASSIST_ENABLED": "true"}
    password = secrets.token_hex(18)
    def ready(url, proc):
        def available():
            with suppress(httpx.HTTPError):
                return httpx.get(url, timeout=2, trust_env=False).status_code == 200
            return False
        wait_until(available, url, 65, [proc])
    try:
        target = provision_mysql(run)
        jdbc = f"jdbc:mysql://127.0.0.1:{target['port']}/{target['database']}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true"
        settings = {**base, **guard, "AFTER_SALES_ADMIN_PASSWORD": password, "MYSQL_USER": target["user"],
                    "MYSQL_PASSWORD": target["password"], "MYSQL_JDBC_URL": jdbc, "SERVER_PORT": str(ports[0]),
                    "SERVER_ADDRESS": "127.0.0.1", "SPRING_PROFILES_ACTIVE": "business-mysql", "PYTHON_AGENT_URL": agent}
        def start(stack, label, env):
            proc = stack.enter_context(launch(run / (label+".log"), [java, "-jar", str(jar)], env, run))
            ready(api+"/api/auth/mode", proc)
        def sql(statement):
            return mysql(target["container"], target["database"], statement)
        with ExitStack() as old:
            start(old, "v9", {**settings, "SPRING_MAIN_LAZY_INITIALIZATION": "true", "SPRING_FLYWAY_TARGET": "9"})
            assert sql("SELECT max(version+0) FROM flyway_schema_history") == "9"
            sql("""
                INSERT INTO customer_account(customer_id,display_name,status,created_at) VALUES('legacy-fixture','历史夹具','ACTIVE',UTC_TIMESTAMP());
                INSERT INTO sales_order(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at)
                VALUES('OD-LEGACY','legacy-fixture','历史商品',20,'WAITING_FOR_DELIVERY',UTC_TIMESTAMP(),UTC_TIMESTAMP(),UTC_TIMESTAMP());
                INSERT INTO order_logistics(order_id,logistics_status,last_event_at,updated_at)
                VALUES('OD-LEGACY','STALLED',UTC_TIMESTAMP()-INTERVAL 5 DAY,UTC_TIMESTAMP());
                INSERT INTO refund_preview(preview_id,customer_id,order_id,eligible,amount_snapshot,rule_version,
                    reason,notes,preview_status,created_at,consumed_at)
                VALUES('00000000-0000-0000-0000-000000000001','legacy-fixture','OD-LEGACY',true,20,
                    'PERSISTENCE-SMOKE-1','历史原因','','CONSUMED',UTC_TIMESTAMP(),UTC_TIMESTAMP());
                INSERT INTO refund_application(refund_id,preview_id,customer_id,order_id,reason,notes,amount,
                    application_status,idempotency_key,request_hash,created_at,updated_at)
                VALUES('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000001',
                    'legacy-fixture','OD-LEGACY','历史原因','',20,'PENDING','legacy-upgrade-fixture',
                    repeat('0',64),UTC_TIMESTAMP(),UTC_TIMESTAMP());
                """)
        with ExitStack() as v10:
            start(v10, "v10", {**settings, "SPRING_MAIN_LAZY_INITIALIZATION": "true", "SPRING_FLYWAY_TARGET": "10"})
            assert sql("SELECT max(version+0) FROM flyway_schema_history") == "10"
        # 补齐旧版四张扩展表和引用，避免只验证空表升级。
        with ExitStack() as v21:
            start(v21, "v21", {**settings, "SPRING_MAIN_LAZY_INITIALIZATION": "true", "SPRING_FLYWAY_TARGET": "21"})
            sql("""
                INSERT INTO service_shop(shop_id,display_name) VALUES('legacy-shop','旧店');
                INSERT INTO store_order_detail(order_id,shop_id,variant,delivery_stop,quantity)
                    VALUES('OD-LEGACY','legacy-shop','旧规格',222,3);
                INSERT INTO storefront_shipment_card VALUES('OD-LEGACY','old-thread',UTC_TIMESTAMP());
                INSERT INTO delivery_address_request(order_id,previous_stop,requested_stop,created_at)
                    VALUES('OD-LEGACY',222,333,UTC_TIMESTAMP());
                INSERT INTO service_ticket(ticket_id,customer_id,order_id,issue_type,priority,status,customer_goal,
                    context_snapshot,idempotency_key,request_hash,created_at,updated_at)
                    VALUES('old-ticket','legacy-fixture','OD-LEGACY','OTHER','NORMAL','RESOLVED','历史问题',
                           JSON_OBJECT('schema_version',1),'old-ticket',REPEAT('1',64),UTC_TIMESTAMP(),UTC_TIMESTAMP());
                INSERT INTO ticket_resolution(ticket_id,actor_id,conclusion,internal_note,created_at)
                    VALUES('old-ticket','old-agent','历史结论','内部记录','2026-12-01 12:34:56.123456');
                INSERT INTO refund_review_preview SELECT preview_id,NULL,refund_id,7 FROM refund_application;
                UPDATE refund_review SET version=7,created_at='2026-12-01 01:02:03.123456';
            """)
        with ExitStack() as stack:
            servers = stack.enter_context(ExitStack())
            start(servers, "java", settings)
            assert sql("SELECT max(version+0) FROM flyway_schema_history") == "33"
            assert sql("SELECT concat(review_source,':',review_status) FROM refund_application") == "LEGACY:NEEDS_INFO"
            tables = sql("SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE()")
            assert set(tables.split()) == {
                "user_customer", "user_account", "shop_info", "shop_product",
                "shop_cart_item", "order_main", "order_logistics", "order_address_request",
                "order_shipment_card", "refund_application", "refund_preview", "refund_staff_form",
                "refund_revision", "refund_review_history", "refund_ticket", "ticket_main",
                "ticket_matter", "ticket_status_history", "ticket_supplement", "sys_operation_receipt",
                "handoff_session", "handoff_event", "handoff_request", "handoff_ticket",
                "faq_global", "faq_shop", "knowledge_document", "knowledge_version",
                "knowledge_chunk", "knowledge_task", "media_chat_attachment", "media_asset",
                "log_login", "log_operation", "log_agent_run", "log_llm_call",
                "order_logistics_event", "customer_message_read", "customer_service_asset", "customer_delivery_point", "order_destination", "review_notice", "address_review_history", "case_evidence", "flyway_schema_history",
            }
            assert sql("""SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()
                          AND table_name <> 'flyway_schema_history' AND table_comment REGEXP '[一-龥]'""") == "43"
            assert sql("""
                SELECT COUNT(*) FROM order_main o JOIN order_address_request d USING(order_id)
                JOIN order_shipment_card c USING(order_id) JOIN ticket_main t USING(order_id)
                JOIN refund_application a USING(order_id) JOIN refund_preview p ON p.review_id=a.review_id
                WHERE o.order_id='OD-LEGACY' AND o.shop_id='legacy-shop' AND o.variant='旧规格'
                  AND o.delivery_stop=222 AND o.quantity=3 AND t.resolved_by='old-agent'
                  AND t.conclusion='历史结论' AND t.internal_note='内部记录'
                  AND t.resolved_at='2026-12-01 12:34:56.123456' AND p.binding_version=7
                  AND a.review_version=7 AND a.review_created_at='2026-12-01 01:02:03.123456'
            """) == "1"
            proc = stack.enter_context(launch(run/"agent.log", [str(ROOT/"agent/.venv/bin/python"), "-m", "uvicorn",
                "after_sales_agent.api:app", "--port", str(ports[1]), "--no-access-log"], {**base, **guard,
                "PYTHONPATH": str(ROOT/"agent/src"), "JAVA_BUSINESS_API": api, "AGENT_MODEL_PROVIDER": "mock", "UNIFIED_INTENT_ENABLED": "false",
                "AGENT_CHECKPOINT_DB": str(run/"checkpoints.sqlite"), "FAQ_CHROMA_PATH": str(run/"chroma"),
                "ANONYMIZED_TELEMETRY": "False", "FAQ_INDEX_SYNC_ENABLED": "false"}, run))
            ready(agent+"/health", proc)
            proc = stack.enter_context(launch(run/"vite.log", [node, "node_modules/vite/bin/vite.js", "--host",
                "127.0.0.1", "--port", str(ports[2]), "--strictPort"], {**base, "VITE_JAVA_PROXY": api,
                "S5_VITE_DISABLE_DOTENV": "1"}, ROOT/"web"))
            ready(vue, proc)
            with httpx.Client(base_url=api, headers={"X-After-Sales-Request":"1"}, trust_env=False) as admin:
                admin.post("/api/auth/login", json={"username":"admin","password":password}).raise_for_status()
                for name, role, owner in [("customer","CUSTOMER","demo-user"),("other","CUSTOMER",None),
                                          ("operator","AGENT",None),("second","AGENT",None),("reviewer","AGENT",None),
                                          ("legacy","CUSTOMER","legacy-fixture")]:
                    admin.post("/api/admin/accounts", json={"username":name,"display_name":name,"role":role,
                               "customer_id":owner,"password":password}).raise_for_status()
            sql("""INSERT INTO order_main(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at)
                   SELECT 'OD-LIVE-OTHER',customer_id,'测试商品',10,'WAITING_FOR_DELIVERY',UTC_TIMESTAMP(),UTC_TIMESTAMP(),UTC_TIMESTAMP()
                   FROM user_account WHERE username='other'""")
            sql("""INSERT INTO order_logistics(order_id,logistics_status,last_event_at,last_event_summary,updated_at)
                   VALUES('OD-LIVE-OTHER','STALLED',UTC_TIMESTAMP()-INTERVAL 5 DAY,'合成物流停滞',UTC_TIMESTAMP())""")
            def browser(phase):
                subprocess.run([node, str(ROOT/"scripts/verify_live_handoff.cjs"), phase], cwd=run, check=True,
                    env={**base,"HANDOFF_URL":vue,"HANDOFF_PASSWORD":password,"S6_CHROMIUM_EXECUTABLE":chrome,
                         "S6_PLAYWRIGHT_MODULE":playwright})
            browser("chat")
            servers.close()
            start(servers, "restarted", settings)
            browser("recover")
            browser("refund-review")
            assert sql("SELECT COUNT(*) FROM refund_application WHERE application_status='APPROVED'") == "1"
            assert sql("SELECT COUNT(*) FROM refund_revision WHERE revision=2 AND confirmed=true") == "2"
            assert sql("SELECT COUNT(*) FROM refund_review_history WHERE action='REJECT'") == "1"
            assert sql("SELECT COUNT(*) FROM ticket_main WHERE conclusion='已告知驳回结果'") == "1"
            with httpx.Client(base_url=api, headers={"X-After-Sales-Request": "1"}, timeout=20) as customer, \
                    httpx.Client(base_url=api, headers={"X-After-Sales-Request": "1"}) as seat:
                def session():
                    return customer.post("/api/agent/sessions").raise_for_status().json()["thread_id"]
                def count(table):
                    return int(sql("SELECT COUNT(*) FROM " + table))
                customer.post("/api/auth/login", json={"username": "customer", "password": password}).raise_for_status()
                seat.post("/api/auth/login", json={"username": "second", "password": password}).raise_for_status()
                # 驳回后新预检。金额变动让旧确认失效，再次按最新金额确认才允许创建新申请。
                thread = session()
                assert "approval_required" in customer.post("/api/agent/chat",
                    json={"thread_id": thread, "message": "帮我退款"}).raise_for_status().text
                def refund_decision(action="confirm"):
                    state = customer.get(f"/api/agent/sessions/{thread}").raise_for_status().json()
                    return customer.post("/api/agent/resume", json={"thread_id": thread, "action": action,
                        "approval_id": state["approval"]["approval_id"],
                        "state_version": state["session"]["state_version"]})
                application_count = count("refund_application")
                sql("UPDATE order_main SET paid_amount=paid_amount+1 WHERE order_id='OD20261015001'")
                assert "AMOUNT_CHANGED" in refund_decision().raise_for_status().text
                assert count("refund_application") == application_count
                thread = session()
                assert "approval_required" in customer.post("/api/agent/chat",
                    json={"thread_id": thread, "message": "帮我退款"}).raise_for_status().text
                sql(f"UPDATE refund_preview SET expires_at=UTC_TIMESTAMP(6) WHERE agent_thread_id='{thread}'")
                assert refund_decision().status_code == 409
                assert count("refund_application") == application_count
                assert "cancel_refund" in refund_decision("cancel").raise_for_status().text
                assert sql(f"SELECT preview_status FROM refund_preview WHERE agent_thread_id='{thread}'") == "EXPIRED"

                thread = session()
                assert "approval_required" in customer.post("/api/agent/chat",
                    json={"thread_id": thread, "message": "帮我退款"}).raise_for_status().text
                counts_before_failure = {table: count(table) for table in
                    ("refund_application", "refund_revision", "sys_operation_receipt")}
                existing = sql("SELECT refund_id FROM refund_application").splitlines()
                allowlist = ",".join(f"'{value}'" for value in existing)
                sql(f"ALTER TABLE refund_application ADD CONSTRAINT fail_new_review CHECK (review_status IS NULL OR refund_id IN ({allowlist}))")
                try:
                    receipt = refund_decision().raise_for_status().text
                    assert "write_outcome_unknown" in receipt
                    assert all(count(table) == expected for table, expected in counts_before_failure.items())
                    assert sql(f"SELECT preview_status FROM refund_preview WHERE agent_thread_id='{thread}'") == "ELIGIBLE"
                finally:
                    sql("ALTER TABLE refund_application DROP CHECK fail_new_review")
                thread = session()
                assert "approval_required" in customer.post("/api/agent/chat",
                    json={"thread_id": thread, "message": "帮我退款"}).raise_for_status().text
                assert "submit_refund" in refund_decision().raise_for_status().text
                assert count("refund_application") == application_count + 1
                with httpx.Client(base_url=api, headers={"X-After-Sales-Request": "1"}, trust_env=False) as admin:
                    admin.post("/api/auth/login", json={"username": "admin", "password": password}).raise_for_status()
                    candidate = next(row for row in seat.get("/api/staff/refund-reviews").raise_for_status().json()
                                     if row["source"] == "AI" and row["status"] == "PENDING_REVIEW")
                    review_path = "/api/staff/refund-reviews/" + candidate["refund_id"]
                    seat.post(review_path + "/claim", json={"version": candidate["version"],
                        "request_id": str(uuid4())}).raise_for_status()
                    seat_id = seat.get("/api/auth/me").raise_for_status().json()["id"]
                    assert admin.patch(f"/api/admin/accounts/{seat_id}", json={"enabled": False}).status_code == 204
                    assert seat.get(review_path).status_code == 401
                    assert sql("SELECT COUNT(*) FROM refund_application WHERE review_source='AI' AND review_status='PENDING_REVIEW' AND reviewer_id IS NULL") == "1"
                    assert admin.patch(f"/api/admin/accounts/{seat_id}", json={"enabled": True}).status_code == 204
                    seat.post("/api/auth/login", json={"username": "second", "password": password}).raise_for_status()
                tickets = count("ticket_main")
                before = count("handoff_session")
                for message in ["怎么投诉", "客服建议我转人工", "不要转人工", "登记投诉，但不要转人工"]:
                    customer.post("/api/agent/chat", json={"thread_id": session(), "message": message}).raise_for_status()
                    assert count("handoff_session") == before
                assert count("ticket_main") == tickets + 1

                thread = session()
                request = {"thread_id": thread, "request_id": str(uuid4())}
                counts = {table: count(table) for table in ("handoff_session", "handoff_event", "ticket_main",
                                                            "ticket_status_history", "handoff_ticket")}
                # 在工单和首次排队事件均已执行后制造最后一条写入失败，只作用于本次独立库。
                sql("ALTER TABLE handoff_request ADD CONSTRAINT reject_test_request CHECK (request_id <> '"
                    + request["request_id"] + "')")
                assert customer.post("/api/handoffs", json=request).status_code >= 400
                assert all(count(table) == expected for table, expected in counts.items())
                sql("ALTER TABLE handoff_request DROP CHECK reject_test_request")
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(lambda _: customer.post("/api/handoffs", json=request).raise_for_status().json(),
                                            range(2)))
                    room = results[0]["id"]
                    assert results[1]["id"] == room and count("handoff_session") == before + 1
                    conflict = customer.post("/api/handoffs", json={**request, "thread_id": session()})
                    assert conflict.status_code == 409
                    claim = pool.submit(seat.post, f"/api/handoffs/{room}/claim")
                    cancel = pool.submit(customer.post, f"/api/handoffs/{room}/cancel")
                    assert sorted([claim.result().status_code, cancel.result().status_code]) == [200, 409]
                    if claim.result().is_success:
                        seat.post(f"/api/handoffs/{room}/end").raise_for_status()
            assert sql("SELECT COUNT(*) FROM handoff_event WHERE content='重试同一条消息'") == "1"
            assert sql("SELECT COUNT(*) FROM handoff_session WHERE status='ACTIVE'") == "0"
            assert sql("SELECT COUNT(*) FROM log_llm_call") == "0"
            summary = {"migration":"V9->V10->V21->V33","browser":"passed","messages":int(sql("SELECT COUNT(*) FROM handoff_event")),
                       "review_states":sql("SELECT review_source,review_status,count(*) FROM refund_application GROUP BY review_source,review_status"),
                       "handoffs":int(sql("SELECT COUNT(*) FROM handoff_session")),"provider":"mock","run":run.name}
            (run/"handoff-result.json").write_text(json.dumps(summary,ensure_ascii=False)+"\n")
            print(summary, flush=True)
    finally:
        if (run/"target.json").exists():
            container, _, _ = check_target(run)
            docker("stop",container)


if __name__ == "__main__":
    main()
