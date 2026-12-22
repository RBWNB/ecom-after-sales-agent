"""在一次性登录库验证九个内部查询。仅写入合成测试夹具。"""
from contextlib import suppress
from uuid import uuid4
import secrets
import httpx

from after_sales_agent.tools.tool_registry import READ_NAMES
from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, child_environment, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql, target


def verify_reception(client, headers, sql):
    """仅在临时库验证登记、排队、已有等待和同键重放。"""
    def counts():
        return sql("select (select count(*) from ticket_main),"
                   "(select count(*) from handoff_session where status='WAITING'),"
                   "(select count(*) from handoff_ticket)")
    assert counts() == "0\t0\t0"
    for mode, expected in (("REGISTER_ONLY", "1\t0\t0"), ("QUEUE", "2\t1\t1"),
                           ("REGISTER_ONLY", "3\t1\t1")):
        body = dict(user_id="demo-user", order_id="OD20261015001", agent_thread_id="fixture",
                    issue_type="投诉", customer_goal="合成投诉", turn_id=str(uuid4()),
                    matter_id=str(uuid4()), matter_action="create", idempotency_key=str(uuid4()),
                    intent_version=2, reception=mode, context_snapshot=dict(
                        schema_version=2, facts=[], completed_actions=["核对订单"],
                        unresolved_issues=["合成投诉"], next_action="核实"))
        for _ in range(2):
            response = client.post("/internal/tools/tickets", json=body, headers=headers)
            assert response.status_code == 200 and response.json()["ok"], response.status_code
            assert counts() == expected, counts()
    print("reception and replay ok")


def main():
    if not __debug__:
        raise RuntimeError("assertions_required")
    env, _ = child_environment((19388,))
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700, parents=True)
    print(run.name, flush=True)
    try:
        info = provision_mysql(run)
        container, database, port = check_target(run)
        jar, = (ROOT / "java-business-api/target").glob("after-sales-business-api-*.jar")
        token = secrets.token_hex(24)
        env.update(SPRING_PROFILES_ACTIVE="business-mysql", SERVER_ADDRESS="127.0.0.1", SERVER_PORT="19388",
                   AFTER_SALES_AUTH_MODE="sa-token", AFTER_SALES_INTERNAL_TOKEN=token,
                   AFTER_SALES_ADMIN_PASSWORD=secrets.token_hex(18), FAQ_INDEX_SYNC_ENABLED="false",
                   MYSQL_USER=info["user"], MYSQL_PASSWORD=info["password"],
                   MYSQL_JDBC_URL=f"jdbc:mysql://127.0.0.1:{port}/{database}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true")
        with launch(run / "java.log", ["java", "-jar", str(jar)], env, run) as process, \
                httpx.Client(base_url="http://127.0.0.1:19388", trust_env=False) as client:
            def ready():
                with suppress(httpx.HTTPError):
                    return client.get("/api/auth/mode").status_code == 200
                return False
            wait_until(ready, "domain Java", 100, [process])
            mysql(container, database, """
                insert into shop_info values ('fixture','演示');
                update order_main set shop_id='fixture',variant='标准版',delivery_stop=100,quantity=1
                where order_id='OD20261015001';
                insert into order_logistics_event(order_id,event_at,status,summary)
                select 'OD20261015001',utc_timestamp(6)-interval n hour,'IN_TRANSIT','测试轨迹'
                from json_table('[1,2,3,4,5,6,7,8,9,10,11]', '$[*]' columns(n int path '$')) x;
                """)
            for name in sorted(READ_NAMES):
                path = "/internal/tools/read/" + name
                body = dict(user_id="demo-user", order_id="OD20261015001", agent_thread_id="fixture")
                assert client.post(path, json=body).status_code == 403
                headers = {"X-After-Sales-Internal": token}
                response = client.post(path, json=body, headers=headers)
                assert response.status_code == 200 and response.json()["ok"] and response.json()["summary"], name
                if name == "query_logistics_history":
                    page = response.json()
                    assert len(page["records"]) == 10
                    body["cursor"] = page["next_cursor"]
                    last = client.post(path, json=body, headers=headers).raise_for_status().json()
                    assert len(last["records"]) == 1 and last["records"][0] not in page["records"]
                body["user_id"] = "other"
                assert client.post(path, json=body, headers=headers).json()["ok"] is False
                print(name, "ok")
            verify_reception(client, headers, lambda query: mysql(container, database, query))
    finally:
        if (run / "target.json").exists():
            docker("stop", target(run)[0])


if __name__ == "__main__":
    main()
