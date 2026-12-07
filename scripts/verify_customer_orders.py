"""在新 MySQL 和 Agent SQLite 中验证买家按订单咨询；--serve 保留本机预览至 Ctrl-C。"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import asyncio
from contextlib import ExitStack, suppress
import os
import secrets
import subprocess
import time
from uuid import uuid4

import httpx

from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, child_environment, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql
from after_sales_agent.session_store import SessionStore


async def seed_historical_card(path):
    """构造只读历史审批投影，验证换单恢复；此夹具不产生 Java 预检或申请。"""
    store = SessionStore(path)
    await store.initialize()
    try:
        row = await store.create_session(owner_id="store-customer-a", order_id="MC12010462")
        await store.update_session(row["thread_id"], status="WAITING_APPROVAL", pending_approval={
            "approval_id": str(uuid4()), "refund_draft": {"order_id": "MC12010462", "amount": "219.00",
            "item": "林间 LED 阅读台灯", "amount_read_only": True}})
        return row["thread_id"]
    finally:
        await store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--base-port", type=int, default=18260)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("验证需要启用断言")
    ports = tuple(range(args.base_port, args.base_port + 3))
    base, node = child_environment(ports)
    api, agent, web = [f"http://127.0.0.1:{p}" for p in ports]
    jar, = (ROOT / "java-business-api/target").glob("after-sales-business-api-*.jar")
    guard = {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": secrets.token_hex(24)}
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700, parents=True)
    print(f"独立运行目录 {run}", flush=True)
    admin_password = secrets.token_hex(16)
    passwords = {name: secrets.token_urlsafe(16) for name in ("buyer-lin", "buyer-zhou")}

    def ready(url, proc):
        def available():
            with suppress(httpx.HTTPError):
                return httpx.get(url, timeout=2, trust_env=False).is_success
            return False
        wait_until(available, url, 75, [proc])

    try:
        target = provision_mysql(run)
        container, database, port = check_target(run)
        def sql(statement):
            return mysql(container, database, statement)
        with ExitStack() as stack:
            proc = stack.enter_context(launch(run / "java.log", ["java", "-jar", str(jar)], {
                **base, **guard, "AFTER_SALES_ADMIN_PASSWORD": admin_password, "AFTER_SALES_CUSTOMER_ORDERS_ENABLED": "true",
                "SPRING_PROFILES_ACTIVE": "business-mysql", "SERVER_PORT": str(ports[0]), "PYTHON_AGENT_URL": agent,
                "MYSQL_USER": target["user"], "MYSQL_PASSWORD": target["password"],
                "MYSQL_JDBC_URL": f"jdbc:mysql://127.0.0.1:{port}/{database}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
            }, run))
            ready(api + "/api/auth/mode", proc)
            assert sql("SELECT MAX(version+0) FROM flyway_schema_history") == "15"
            sql((ROOT / "scripts/fixtures/customer-orders/orders.sql").read_text())
            proc = stack.enter_context(launch(run / "agent.log", [str(ROOT / "agent/.venv/bin/python"), "-m", "uvicorn",
                "after_sales_agent.api:app", "--port", str(ports[1]), "--no-access-log"], {
                **base, **guard, "PYTHONPATH": str(ROOT / "agent/src"), "JAVA_BUSINESS_API": api,
                "AGENT_MODEL_PROVIDER": "mock", "AGENT_CHECKPOINT_DB": str(run / "store.sqlite"),
                "FAQ_CHROMA_PATH": str(run / "chroma"), "FAQ_INDEX_SYNC_ENABLED": "false", "ANONYMIZED_TELEMETRY": "False",
            }, run))
            ready(agent + "/health", proc)
            proc = stack.enter_context(launch(run / "web.log", [node, "node_modules/vite/bin/vite.js", "--host",
                "127.0.0.1", "--port", str(ports[2]), "--strictPort"], {
                **base, "VITE_JAVA_PROXY": api, "S5_VITE_DISABLE_DOTENV": "1"}, ROOT / "web"))
            ready(web, proc)
            def client():
                return stack.enter_context(httpx.Client(base_url=api, headers={"X-After-Sales-Request": "1"}, trust_env=False))
            def login(actor, name, password):
                actor.post("/api/auth/login", json={"username": name, "password": password}).raise_for_status()
            admin, lin, zhou = client(), client(), client()
            login(admin, "admin", admin_password)
            for name, display, owner in [("buyer-lin","小林","store-customer-a"),("buyer-zhou","小周","store-customer-b")]:
                admin.post("/api/admin/accounts", json={"username":name, "display_name":display, "role":"CUSTOMER",
                           "customer_id":owner, "password":passwords[name]}).raise_for_status()
            login(lin, "buyer-lin", passwords["buyer-lin"])
            login(zhou, "buyer-zhou", passwords["buyer-zhou"])
            assert [r["order_id"] for r in zhou.get("/api/customer/orders").raise_for_status().json()] == ["MC12010999"]
            orders = lin.get("/api/customer/orders").raise_for_status().json()
            assert len(orders) == 3
            assert all(row["last_event_at"].endswith("Z") and row["last_event_summary"] for row in orders)
            lamp_order = next(row for row in orders if row["order_id"] == "MC12010462")
            assert lamp_order["logistics_status"] == "IN_TRANSIT"
            def scope(order): return {"X-After-Sales-Order": order}
            order = scope("QH12050318")
            thread = lin.post("/api/agent/sessions", headers=order).raise_for_status().json()["thread_id"]
            assert lin.post("/api/agent/sessions", headers=order).raise_for_status().json()["thread_id"] == thread
            assert zhou.post("/api/agent/sessions", headers=order).status_code == 404
            for actor, other in [(lin, "QH12020826"), (zhou,"MC12010999")]:
                assert actor.get("/api/agent/sessions/" + thread, headers=scope(other)).status_code in (403,404)
            assert lin.post("/api/agent/resume", headers=order, json={}).status_code == 403
            assert lin.post("/api/handoffs", headers=order, json={}).status_code == 400
            assert lin.post("/api/agent/chat", headers=order, json={"thread_id":thread,"message":"帮我提交退款"}).status_code == 422
            assert not zhou.get("/api/customer/recent").raise_for_status().json()
            historical = asyncio.run(seed_historical_card(run / "store.sqlite"))
            lamp = scope("MC12010462")
            snapshot = lin.get("/api/agent/sessions/" + historical, headers=lamp).raise_for_status().json()
            assert snapshot["approval"]["refund_draft"]["amount"] == "219.00"
            assert lin.get("/api/agent/sessions/" + historical, headers=order).status_code in (403, 404)
            assert lin.post("/api/agent/chat", headers=lamp, json={"thread_id":historical,"message":"查询物流状态"}).status_code == 409
            browser_command = [node, str(ROOT / "scripts/verify_customer_orders.cjs")]
            browser_env = {**base, "STORE_WEB":web, "STORE_PASSWORD":passwords["buyer-lin"],
                           "S6_PLAYWRIGHT_MODULE":os.environ["S6_PLAYWRIGHT_MODULE"],
                           "S6_CHROMIUM_EXECUTABLE":os.environ["S6_CHROMIUM_EXECUTABLE"]}
            subprocess.run(browser_command, check=True, cwd=run, env=browser_env)
            for table in ("service_ticket", "refund_application", "refund_preview", "ai_llm_call_log"):
                assert sql(f"SELECT COUNT(*) FROM {table}") == "0", table
            staff = []
            for name, shop in [("qinghe-one","qinghe"),("qinghe-two","qinghe"),("muchuan-one","muchuan")]:
                passwords[name] = secrets.token_urlsafe(16)
                row = admin.post("/api/admin/accounts", json={"username":name, "display_name":name,
                    "role":"AGENT", "shop_id":shop, "password":passwords[name]}).raise_for_status().json()
                assign = "/api/admin/accounts/" + row["id"] + "/shop"
                actor = client()
                login(actor, name, passwords[name])
                assert actor.patch(assign, json={"shop_id":shop}).status_code == 403
                admin.patch(assign, json={"shop_id":shop}).raise_for_status()
                staff.append((actor,assign))
            key = str(uuid4())
            entry = "/api/staff/shop-faqs/qinghe/" + key
            draft = {"revision":0, "question":"如何保养耳机？", "answer":"用干布擦拭。"}
            seat, peer, outsider = [pair[0] for pair in staff]
            assert seat.put(entry, json=draft).status_code == 204
            assert peer.put(entry, json=draft).status_code == 204
            assert outsider.get("/api/staff/shop-faqs/qinghe").status_code == 403
            assert outsider.put(entry, json=draft).status_code == 403
            assert outsider.delete(entry, params={"revision":1}).status_code == 403
            for endpoint in ("/api/faqs", "/api/admin/knowledge", "/api/staff/shop-faqs/qinghe"):
                assert admin.get(endpoint).status_code == 403
            edited = {**draft, "revision":1, "answer":"用柔软干布擦拭耳机。"}
            assert peer.put(entry, json=edited).status_code == 204
            assert seat.put(entry, json=edited).status_code == 409
            assert seat.delete(entry, params={"revision":1}).status_code == 409
            customer_faq = "/api/customer/orders/QH12050318/faqs"
            assert lin.get(customer_faq).json()[0]["answer"] == edited["answer"]
            assert zhou.get(customer_faq).status_code == 404
            assert not lin.get("/api/customer/orders/MC12010462/faqs").json()
            subprocess.run([*browser_command, "reception"], check=True, cwd=run,
                           env={**browser_env, "STORE_STAFF_PASSWORD":passwords["qinghe-one"]})
            assert peer.delete(entry, params={"revision":2}).status_code == 204
            assert seat.put(entry, json=draft).status_code == 409
            assert not lin.get(customer_faq).json()
            assert sql("SELECT COUNT(*) FROM ai_llm_call_log") == "0"
            assert sql("SELECT COUNT(*) FROM staff_refund_form") == "0"
            room = lin.post("/api/handoffs", headers=order,
                json={"thread_id":thread, "request_id":str(uuid4())}).raise_for_status().json()["id"]
            def waiting(actor):
                return [r["id"] for r in actor.get("/api/handoffs/queue").raise_for_status().json()]
            claim = "/api/handoffs/" + room + "/claim"
            assert all(room in waiting(actor) for actor, _ in staff[:2])
            other = staff[2][0]
            assert room not in waiting(other) and other.post(claim).status_code == 403
            assert not other.get("/api/tickets").raise_for_status().json()
            with ThreadPoolExecutor(2) as pool:
                codes = list(pool.map(lambda pair: pair[0].post(claim).status_code, staff[:2]))
            assert sorted(codes) == [200,409], codes
            winner, assign = staff[codes.index(200)]
            admin.patch(assign, json={"shop_id":"muchuan"}).raise_for_status()
            assert room not in waiting(winner)
            assert winner.get("/api/handoffs/" + room + "/events").status_code == 403
            assert room in waiting(staff[codes.index(409)][0])
            admin.patch(assign, json={"shop_id":"qinghe"}).raise_for_status()
            print("V15、两名顾客归属、同店换单、Chrome 查询与会话恢复通过。", flush=True)
            if args.serve:
                credentials = run / "customer-login.txt"
                with open(credentials, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
                    file.write(f"{web}\n账号 buyer-lin\n口令 {passwords['buyer-lin']}\n")
                with open(run / "staff-login.txt", "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
                    for name, password in [("admin", admin_password), *passwords.items()]:
                        file.write(f"{name} {password}\n")
                print(f"预览 {web} · 本机顾客登录资料 {credentials}", flush=True)
                while True:
                    time.sleep(60)
    finally:
        if (run / "target.json").exists():
            docker("stop", check_target(run)[0])


if __name__ == "__main__":
    main()
