"""仅由 verify_customer_orders.py 的独立 Mock 环境调用，验证收件箱端到端契约。"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import subprocess
from contextlib import closing
from uuid import uuid4

from after_sales_agent.memory.session_store import SessionStore


async def seed_v27(path, sql):
    """模拟升级之前的公开事件，不运行付费服务，也不使用开发库数据。"""
    store = SessionStore(path)
    await store.initialize()
    try:
        await store.create_session(owner_id="store-customer-a", order_id="QH12050318", thread_id="prior")
    finally:
        await store.close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE app_inbox_ai")  # 测试专用空表，还原升级前的结构。
        db.execute("""INSERT INTO app_public_events VALUES('prior','old',1,
            '{"event_id":"old","type":"assistant_message","content":"历史AI答复","sequence":1}')""")
        db.execute("UPDATE app_sessions SET last_event_sequence=1 WHERE thread_id='prior'")
    sql("""INSERT INTO handoff_session(id,customer_id,thread_id,shop_id,status,last_seq)
        VALUES('prior-room','store-customer-a','prior','qinghe','ENDED',1);
        INSERT INTO handoff_event(handoff_id,seq,sender_role,sender_id,sender_name,content)
        VALUES('prior-room',1,'AGENT','seat','坐席','历史人工答复');""")


async def seed(path, thread=None):
    """在本次临时 SQLite 中追加可识别的公开事件，不依赖模型回答。"""
    store = SessionStore(path)
    await store.initialize()
    try:
        async def reply(key, text):
            await store.append_events(key, [{"type": "assistant_message", "event_id": str(uuid4()), "content": text}])
        if thread:
            await reply(thread, "后到的新消息")
            return
        keys = []
        for order in ("QH12050318", "QH12050318", "QH12020826", "MC12010462"):
            key = (await store.create_session(owner_id="store-customer-a", order_id=order))["thread_id"]
            await reply(key, "模拟订单答复")
            keys.append(key)
        await reply(keys[0], "旧会话的新答复")
        return keys
    finally:
        await store.close()


def verify_inbox(lin, zhou, admin, sql, run, node, browser_env):
    from run_s6_smoke import ROOT
    path = "/api/customer/inbox"
    def get():
        return lin.get(path).raise_for_status().json()
    def row(data, shop):
        return next(r for r in data["items"] if r["shop_id"] == shop)
    def read(body):
        return lin.post(path+"/read", json=body).raise_for_status().json()

    assert not get()["has_unread"]
    assert sql("SELECT read_sequence FROM customer_message_read WHERE source_id='prior-room'") == "1"
    assert admin.get(path).status_code == 403
    old, new, keyboard, lamp = asyncio.run(seed(run/"store.sqlite"))
    data = get()
    assert data["unread_shop_count"] == 2
    shop = row(data, "qinghe")
    assert shop["thread_id"] == old and len(shop["read_snapshot"]) == 3
    receipt = dict(shop_id="qinghe", read_snapshot=shop["read_snapshot"])
    assert not zhou.get(path).raise_for_status().json()["items"]
    assert zhou.post(path+"/read", json=receipt).status_code == 409
    assert lin.post(path+"/read", json={**receipt, "shop_id":"muchuan"}).status_code == 409
    invalid = [*shop["read_snapshot"], {**shop["read_snapshot"][0], "sequence":9999}]
    assert lin.post(path+"/read", json={**receipt, "read_snapshot":invalid}).status_code == 409
    assert sql("SELECT COUNT(*) FROM customer_message_read") == "1"
    asyncio.run(seed(run/"store.sqlite", old))
    later = row(read(receipt), "qinghe")
    assert len(later["read_snapshot"]) == 1 and later["last_message"] == "后到的新消息"
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(read, (receipt,dict(shop_id="qinghe", read_snapshot=later["read_snapshot"]))))
    assert not row(read(receipt), "qinghe")["unread"]
    assert row(get(), "muchuan")["unread"]

    # 仅写本批容器。模拟已结束接待，人工投影同步到 Python 后仍只计一次。
    room = str(uuid4())
    sql(f"""INSERT INTO handoff_session(id,customer_id,thread_id,shop_id,status,last_seq)
        VALUES('{room}','store-customer-a','{keyboard}','qinghe','ENDED',3);
        INSERT INTO handoff_event(handoff_id,seq,sender_role,sender_id,sender_name,content,event_type) VALUES
        ('{room}',1,'AGENT','seat','坐席','人工回复测试','MESSAGE'),
        ('{room}',2,'CUSTOMER','buyer','顾客','顾客发言','MESSAGE'),
        ('{room}',3,'SYSTEM','','系统','表单','REFUND_FORM');""")
    summary = row(get(), "qinghe")
    assert summary["thread_id"] == keyboard and summary["last_message"] == "人工回复测试"
    assert len(summary["read_snapshot"]) == 1 and summary["read_snapshot"][0]["sequence"] == 1
    lin.get("/api/agent/sessions/"+keyboard,headers={"X-After-Sales-Order":"QH12020826"}).raise_for_status()
    assert row(get(),"qinghe")["read_snapshot"] == summary["read_snapshot"]
    # 进店前另一订单也有新回复。打开最近未读会话后两单一并清除。
    asyncio.run(seed(run/"store.sqlite", new))
    assert len(row(get(),"qinghe")["read_snapshot"]) == 2
    subprocess.run([node, str(ROOT/"scripts/verify_customer_orders.cjs"),"inbox"],check=True,cwd=run,env=browser_env)
    assert not get()["has_unread"]
    print("收件箱验证通过：两店多单、旧会话、跨用户、乱序读回执、人工去重和 Chrome 进店消点。",flush=True)
