"""在新 MySQL 和 Agent SQLite 中验证买家按订单咨询；--serve 保留本机预览至 Ctrl-C。"""
from concurrent.futures import ThreadPoolExecutor
import json
import shutil
import argparse
import asyncio
from contextlib import ExitStack, closing, suppress
import os
import secrets
import re
import sqlite3
import subprocess
import time
from uuid import UUID, uuid4
from pathlib import Path

import httpx

from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, child_environment, docker, mysql, wait_until
from s6_eval_fixtures import WORK, check_target, provision_mysql, target as run_target
from after_sales_agent.memory.session_store import SessionStore


def verify_address_book(lin, zhou, admin, client, login, sql):
    """验证隔离账号的地址快照、归属、编辑、默认值和坐席审核。"""
    assets = "/api/customer/assets"
    path = assets + "/addresses"
    book = lin.get(assets).raise_for_status().json()["book"]
    assert len(book) == 2 and book[0]["is_default"]
    assert not zhou.get(assets).raise_for_status().json()["book"]
    first, second = book
    assert first["recipient"] == "杭州测试" and second["recipient"] == "南京测试"
    assert "phone" not in second and second["masked_phone"] == "138****0000"
    assert zhou.post(f"{path}/{first['id']}/1/delete").status_code == 409
    order = sql("SELECT order_id FROM order_destination WHERE request_id=0")
    address = f"/api/customer/orders/{order}/address"
    assert zhou.get(address).status_code == 404
    previous = lin.get(address).raise_for_status().json()
    assert previous["street"] == second["street"] and "phone" not in previous and "detail" not in previous
    if os.environ.get("CHECK_ADDRESS_MAP") == "1":
        assert previous["lng"] and previous["lat"]
    edit = dict(id=second["id"],revision=1,recipient="测试",street="变更后测试路",detail="102")
    assert zhou.post(path,json=edit).status_code == 409
    lin.post(path,json=edit).raise_for_status()
    assert lin.post(path,json=edit).status_code == 409
    lin.post(f"{path}/{second['id']}/2/delete").raise_for_status()
    assert lin.get(address).raise_for_status().json()["street"] == previous["street"]
    thread = lin.post("/api/agent/sessions",headers={"X-After-Sales-Order":order}).raise_for_status().json()["thread_id"]
    lin.post(address,json={"threadId":thread,"addressId":first["id"],"addressRevision":1}).raise_for_status()
    assert lin.get(address).raise_for_status().json()["street"] == previous["street"]
    pwd = secrets.token_urlsafe(16)
    admin.post("/api/admin/accounts",json={"username":"review-test","display_name":"测试坐席",
        "role":"AGENT","shop_id":"muchuan","password":pwd}).raise_for_status()
    reviewer = client()
    login(reviewer,"review-test",pwd)
    queue = "/api/staff/address-requests"
    row = reviewer.get(queue).raise_for_status().json()[0]
    assert "new_street" not in row and "phone" not in row
    item = queue+"/"+str(row["id"])
    reviewer.post(item+"/claim",json=dict(request_id=str(uuid4()),version=row["version"])).raise_for_status()
    detail = reviewer.get(item).raise_for_status().json()
    assert detail["new_street"].startswith(first["street"]) and detail["old_street"].startswith(previous["street"])
    decision = dict(request_id=str(uuid4()),version=detail["version"],action="approve",
                    opinion="已核对新收货点",fingerprint=detail["checks"]["fingerprint"])
    sql("ALTER TABLE review_notice ADD CONSTRAINT test_rollback CHECK (body='blocked')")
    try:
        assert reviewer.post(item+"/decisions",json=decision).status_code >= 400
        assert lin.get(address).json()["street"] == previous["street"]
        assert len(reviewer.get(item+"/history").json()) == 2
    finally:
        sql("ALTER TABLE review_notice DROP CHECK test_rollback")
    reviewer.post(item+"/decisions",json=decision).raise_for_status()
    reviewer.post(item+"/decisions",json=decision).raise_for_status()
    assert sql("SELECT COUNT(*) FROM review_notice") == "1"
    assert lin.get(address).raise_for_status().json()["street"] == first["street"]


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


def verify_shop_documents(staff, lin, zhou, live=False, *, publish_only=False):
    """Publish conflicting local fixtures and exercise both shop boundaries through the public API."""
    base = "/api/staff/knowledge/"
    def publish(actor, shop, text):
        path = base + shop
        metadata = dict(request_id=str(uuid4()), title="维护说明", category="演示",
                        product_refs=[], material_refs=[], aliases=[], synthetic=True)
        row = actor.post(path+"/documents", files={
            "metadata":(None,json.dumps(metadata),"application/json"),
            "file":("guide.txt",text.encode(),"text/plain")}).raise_for_status().json()
        detail = path+"/versions/"+row["version_id"]
        def state(expected):
            item = actor.get(detail).raise_for_status().json()
            assert item["state"] != "FAILED", item.get("safe_error_code")
            return item["state"] == expected
        wait_until(lambda:state("AWAITING_CONFIRMATION"),"文档解析",60,[])
        item = actor.get(detail).raise_for_status().json()
        actor.post(detail+"/confirm",json={"confirmed":True,"snapshot_hash":item["snapshot_hash"]}).raise_for_status()
        wait_until(lambda:state("READY"),"文档发布",75,[])
        page = actor.get(path+"/documents").raise_for_status().json()
        version = next(v for v in page["items"] if v["version_id"] == row["version_id"])
        assert version["category"] == "演示" and version["block_count"] == len(item["snapshot"]["blocks"])
        assert version["published_at"] and version["confirmed_by"] and version["updated_at"]
        assert set(page["capabilities"]) == {"search", "answer"}
        return row
    seat, peer, other = [a for a,_ in staff]
    a = publish(seat,"qinghe","维护政策：青禾演示商品请使用蓝色清洁布。")
    b = publish(other,"muchuan","维护政策：木川演示商品请使用绿色清洁布。")
    assert peer.get(base+"qinghe/versions/"+a["version_id"]).is_success
    assert other.get(base+"qinghe/documents").status_code == 403
    assert other.get(base+"muchuan/versions/"+a["version_id"]).status_code == 404
    assert seat.delete(base+"qinghe/documents/"+b["document_id"]).status_code == 404
    if publish_only:
        return a,b
    if live:
        for buyer, order, color in ((lin, "QH12020826", "蓝色"), (zhou, "MC12010999", "绿色")):
            headers = {"X-After-Sales-Order":order}
            thread = buyer.post("/api/agent/sessions", headers=headers).raise_for_status().json()["thread_id"]
            prompts = [("按本店维护政策，清洁商品该用什么颜色的清洁布？",color)]
            if buyer is lin:
                prompts.append(("太空望远镜的轨道周期是几分钟？",None))
            for question, expected in prompts:
                reply = buyer.post("/api/agent/chat", headers=headers, timeout=90,
                                   json={"thread_id":thread, "message":question}).raise_for_status()
                events = [json.loads(line[5:]) for line in reply.text.splitlines() if line.startswith("data:")]
                answer = next(event for event in events if event.get("type")=="assistant_message")
                if expected:
                    assert expected in answer["content"]
                    assert any(expected in cite["quote"] for cite in answer["citations"])
                else:
                    assert "不知道" in answer["content"] and not answer.get("citations")
        return
    def search(actor, order):
        return actor.post("/api/customer/orders/"+order+"/documents/search",json={"message":"维护政策"})
    version_path = base+"qinghe/versions/"+a["version_id"]
    def control(actor, action, revision):
        return actor.post(version_path+"/control",json={"action":action,"revision":revision})
    assert control(other,"STOP",0).status_code == 403
    assert control(peer,"STOP",0).raise_for_status().json()["stopped"]
    assert not search(lin,"QH12050318").raise_for_status().json()["sources"]
    assert search(zhou,"MC12010999").raise_for_status().json()["sources"]
    assert control(peer,"REINDEX",1).status_code == 409
    assert not control(seat,"START",1).raise_for_status().json()["stopped"]
    assert search(lin,"QH12050318").raise_for_status().json()["sources"]
    assert not control(peer,"QA_OFF",2).raise_for_status().json()["qa_enabled"]
    assert not search(lin,"QH12050318").raise_for_status().json()["sources"]
    assert control(seat,"QA_ON",3).raise_for_status().json()["qa_enabled"]
    rebuilt=control(peer,"REINDEX",4).raise_for_status().json()
    assert rebuilt["state"]=="INDEX_PENDING" and rebuilt["index_generation"]==1
    wait_until(lambda:seat.get(version_path).raise_for_status().json()["state"]=="READY","主动重建索引",75,[])
    assert control(seat,"REINDEX",4).status_code == 409
    assert seat.get(version_path).raise_for_status().json()["control_revision"]==5
    print("版本启停、问答来源隔离、重建代次与重复提交验证通过。",flush=True)
    for buyer, order, row, expected in ((lin,"QH12050318",a,"蓝色"),(zhou,"MC12010999",b,"绿色")):
        cards = search(buyer,order).raise_for_status().json()["sources"]
        assert cards and all(c["version_id"]==row["version_id"] and expected in c["quote"] for c in cards), cards
        headers = {"X-After-Sales-Order": order}
        thread = buyer.post("/api/agent/sessions", headers=headers).raise_for_status().json()["thread_id"]
        reply = buyer.post("/api/agent/chat", headers=headers, timeout=30,
                           json={"thread_id":thread, "message":"本店的维护政策是什么？"}).raise_for_status()
        events = [json.loads(line[5:]) for line in reply.text.splitlines() if line.startswith("data:")]
        citations = next(e for e in events if e.get("type") == "assistant_message")["citations"]
        assert citations and all(expected in c["quote"] for c in citations)
        unrelated = buyer.post("/api/customer/orders/"+order+"/documents/search", json={"message":"天文望远镜"})
        assert not unrelated.raise_for_status().json()["sources"]
    assert search(zhou,"QH12050318").status_code == 404
    peer.delete(base+"qinghe/documents/"+a["document_id"]).raise_for_status()
    assert not search(lin,"QH12050318").raise_for_status().json()["sources"]
    assert control(peer,"START",5).status_code==409
    print("两店上传、发布、隔离检索、引用及删除复核通过。",flush=True)


def verify_joint_shop(staff, lin, zhou, sql, run, ledger_path, browser_command, browser_env, passwords, *, resume=False):
    """Assert the same order/thread connects real sources to an explicitly confirmed refund."""
    with closing(sqlite3.connect(ledger_path)) as db:
        initial = db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        assert db.execute("SELECT COUNT(*) FROM calls WHERE state<>'settled'").fetchone()[0] == 0
    if resume:
        qh = sql("SELECT current_version_id FROM knowledge_document WHERE scope_id='shop:qinghe'")
        mc = sql("SELECT current_version_id FROM knowledge_document WHERE scope_id='shop:muchuan'")
        faq_id = sql("SELECT faq_id FROM faq_shop WHERE shop_id='muchuan' AND NOT deleted")
        for identifier in (qh,mc,faq_id):
            UUID(identifier)
    else:
        qh, mc = (row["version_id"] for row in verify_shop_documents(staff, lin, zhou, publish_only=True))
        faq_id = str(uuid4())
        faq = {"revision":0, "question":"购买台灯时附送什么清洁工具？", "answer":"随台灯附送一把软毛刷。"}
        staff[2][0].put("/api/staff/shop-faqs/muchuan/" + faq_id,json=faq).raise_for_status()
        sql("UPDATE order_main SET order_status='WAITING_FOR_DELIVERY' WHERE order_id='MC12010999'")
        sql("UPDATE order_logistics SET logistics_status='STALLED',last_event_at=UTC_TIMESTAMP()-INTERVAL 80 HOUR WHERE order_id='MC12010999'")
    env = {**browser_env,"STORE_ZHOU_PASSWORD":passwords["buyer-zhou"],
           "STORE_STAFF_PASSWORD":passwords["muchuan-one"],"STORE_OTHER_STAFF_PASSWORD":passwords["qinghe-one"],
           "JOINT_QINGHE_VERSION":qh,"JOINT_MUCHUAN_VERSION":mc,"JOINT_FAQ_ID":faq_id}
    if resume:
        env["JOINT_FROM_HISTORY"] = "1"
    assert sql("SELECT COUNT(*) FROM ticket_main") == "0"
    assert sql("SELECT COUNT(*) FROM refund_application") == "0"
    try:
        subprocess.run([*browser_command,"joint"],check=True,cwd=run,env=env)
    finally:
        with closing(sqlite3.connect(ledger_path)) as db:
            rows = db.execute("""
                SELECT c.id,c.kind,c.amount,c.state,r.model,r.input_tokens,r.output_tokens,r.provider_id
                FROM calls c LEFT JOIN joint_receipts r ON r.call_id=c.id ORDER BY c.id
                """).fetchall()
            decisions = db.execute("SELECT reason FROM joint_generation_checks ORDER BY rowid").fetchall()
        (run/"joint-usage.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
        (run/"joint-generation-checks.json").write_text(json.dumps(decisions,ensure_ascii=False,indent=2))
        print(f"本轮实发 {len(rows)-initial} 次，累计 {len(rows)} 次，账本占用 {sum(row[2] for row in rows)} 微元",flush=True)
    assert 3 <= len(rows) <= 12 and all(row[3] == "settled" and row[7] for row in rows)
    assert sum(row[1] == "generation" for row in rows[initial:]) == (0 if resume else 3)
    assert decisions[-3:] == [("accepted",)] * 3
    assert sum(row[2] for row in rows) <= 2_000_000
    assert sql("SELECT COUNT(*) FROM refund_application") == "1"
    assert sql("SELECT COUNT(*) FROM refund_preview") == "1"
    assert sql("SELECT COUNT(*) FROM ticket_main") == "1"
    assert sql("""
        SELECT COUNT(*) FROM refund_application a
        JOIN refund_staff_form f USING(refund_id) JOIN handoff_session h ON h.id=f.handoff_id
        JOIN handoff_ticket ht ON ht.handoff_id=h.id
        JOIN ticket_main t ON t.ticket_id=ht.ticket_id
        WHERE a.order_id='MC12010999' AND a.customer_id='store-customer-b' AND a.amount=219.00
          AND a.agent_thread_id=f.thread_id AND f.thread_id=h.thread_id AND t.order_id=a.order_id
          AND h.shop_id='muchuan' AND f.status='SUBMITTED' AND a.review_source='STAFF' AND a.review_status='APPROVED'
        """) == "1"
    print("同单 RAG 引用、转人工、确认前无申请、退款审核和刷新回显通过。",flush=True)


def recover_joint_target(previous, passwords, node, *, flash=False):
    """Reopen the existing synthetic fixture, using fresh local login passwords."""
    container, database = run_target(previous)
    assert docker("start",container) == container
    def available():
        with suppress(subprocess.CalledProcessError):
            return mysql(container,database,"SELECT 1") == "1"
        return False
    wait_until(available,"联合验收独立 MySQL",90)
    _, _, port = check_target(previous,allow_loopback_rebind=True)
    settings = dict(line.split("=",1) for line in (previous/"docker.env").read_text().splitlines())
    assert settings["MYSQL_DATABASE"] == database
    for username in (("buyer-lin",) if flash else ("buyer-lin","buyer-zhou","qinghe-one","muchuan-one")):
        password = passwords.setdefault(username,secrets.token_urlsafe(16))
        encoded = subprocess.check_output([node, "-e", """
            const crypto = require('node:crypto')
            const password = require('node:fs').readFileSync(0)
            const salt = crypto.randomBytes(16)
            const digest = crypto.pbkdf2Sync(password,salt,600000,32,'sha256')
            process.stdout.write(salt.toString('base64')+'$'+digest.toString('base64'))
        """],input=password,text=True)
        assert mysql(container,database,f"UPDATE user_account SET password_hash='{encoded}' WHERE username='{username}'; SELECT ROW_COUNT()") == "1"
    return container, database, port, {"user":settings["MYSQL_USER"],"password":settings["MYSQL_PASSWORD"]}


def oss_only_settings(path):
    """Read only OSS keys from a private dotenv file, without shell expansion."""
    allowed = {"OSS_ACCESS_KEY_ID","OSS_ACCESS_KEY_SECRET","OSS_SESSION_TOKEN"}
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().removeprefix("export ").partition("=")
        key = key.strip()
        if not separator or key not in allowed:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key in result or not re.fullmatch(r"[A-Za-z0-9+/=_.~-]{8,4096}",value):
            raise ValueError("OSS 凭证字段重复或格式无效")
        result[key] = value
    if not allowed.difference({"OSS_SESSION_TOKEN"}).issubset(result):
        raise ValueError("缺少必需的 OSS 凭证环境变量")
    return result


def verify_product_media(node, run, sql, browser_env, passwords, live):
    env = {**browser_env, "STORE_ZHOU_PASSWORD": passwords["buyer-zhou"],
           "STORE_STAFF_PASSWORD": passwords["qinghe-one"], "STORE_OTHER_STAFF_PASSWORD": passwords["muchuan-one"],
           "STORE_LIVE_MEDIA": "1" if live else "0"}
    # 浏览器异常时仍按原范围回收，避免二次超时覆盖最初的断言。
    def cleanup():
        if live:
            # 清理可能在浏览器异常后残留的本次专用前缀，先解除绑定以满足外键。
            scope = (f"object_key LIKE 'product-images/smoke/{run.name}/%' OR "
                     f"object_key LIKE 'user-avatars/smoke/{run.name}/%'")
            sql(f"""START TRANSACTION;
                    UPDATE shop_product p JOIN media_asset m ON p.image_asset_id=m.asset_id
                    SET p.image_asset_id=NULL WHERE {scope};
                    UPDATE user_account a JOIN media_asset m ON a.avatar_asset_id=m.asset_id
                    SET a.avatar_asset_id=NULL WHERE {scope};
                    UPDATE media_asset SET state='DELETE',retry_at=UTC_TIMESTAMP(6) WHERE {scope};
                    COMMIT;""")
        wait_until(lambda: sql("SELECT COUNT(*) FROM media_asset") == "0", "等待媒体对象删除回执", 35)
        if not live:
            assert not any(path.is_file() for path in (run / "media").rglob("*"))

    try:
        subprocess.run([node, str(ROOT / "scripts/verify_product_media.cjs")], check=True, cwd=run, env=env)
    except BaseException as original:
        try:
            cleanup()
        except Exception as secondary:
            original.add_note(f"媒体清理也失败，请核查独立运行目录：{type(secondary).__name__}")
        raise
    cleanup()
    print("商品图与头像的上传、读取、权限及对象清理通过。", flush=True)


def verify_cart(buyer, other, staff, sql, browser_command, browser_env, run, *, unified=False):
    """只在独立验收库检查顾客隔离、事务回滚、重复提交及售后入口。"""
    path = "/api/customer/cart"
    checkout = path + "/checkout"
    assert staff.get(path).status_code == 403
    state = buyer.get(path).raise_for_status().json()
    assert state["balance"] == "5000.00"
    item = next(row for row in state["products"] if row["listed"] and row["shop_id"] == "qinghe")
    product = item["product_id"]
    change = {"revision": state["revision"], "product": product, "quantity": 2}
    cart = buyer.post(path, json=change).raise_for_status().json()
    assert buyer.post(path, json=change).status_code == 409
    assert not any(p["quantity"] for p in other.get(path).json()["products"])
    payment = {"revision": cart["revision"], "versions": {product: item["version"]}}
    assert other.post(checkout, json={**payment, "revision": 0}).status_code == 409
    before = buyer.get("/api/customer/orders").json()
    sql("UPDATE user_customer SET simulated_balance=0 WHERE customer_id='store-customer-a'")
    assert buyer.post(checkout, json=payment).status_code == 422
    assert buyer.get("/api/customer/orders").json() == before
    sql("UPDATE user_customer SET simulated_balance=5000 WHERE customer_id='store-customer-a'")
    sql(f"UPDATE shop_product SET listed=false WHERE product_id='{product}'")
    assert buyer.post(checkout, json=payment).status_code == 409
    sql(f"UPDATE shop_product SET listed=true WHERE product_id='{product}'")
    result = buyer.post(checkout, json=payment).raise_for_status().json()
    assert buyer.post(checkout, json=payment).status_code == 409
    assert not any(p["quantity"] for p in result["products"])
    from decimal import Decimal
    expected = Decimal(item["price"]) * 2
    assert Decimal(result["balance"]) == 5000 - expected
    new, = [row for row in buyer.get("/api/customer/orders").json() if row not in before]
    assert new["quantity"] == 2 and Decimal(new["amount"]) == expected
    assert new["shop_id"] == item["shop_id"]
    headers = {"X-After-Sales-Order": new["order_id"]}
    assert buyer.post("/api/agent/sessions", headers=headers).is_success
    assert other.post("/api/agent/sessions", headers=headers).status_code == 404
    def advance(order, target):
        # 只在独立库提前触发调度，让 Java 完成实际状态转换。
        sql(f"UPDATE order_main SET shipment_due_at=UTC_TIMESTAMP() WHERE order_id='{order}'")
        wait_until(lambda: sql(f"SELECT logistics_status FROM order_logistics WHERE order_id='{order}'") == target,
                   target, 12)

    order = new["order_id"]
    shipping = f"/api/customer/orders/{order}/shipping/"
    assert new["logistics_status"] == "NOT_SHIPPED" and new["simulated"]
    assert buyer.post(shipping+"receive").status_code == 409
    for stage in ("IN_TRANSIT", "OUT_FOR_DELIVERY", "ARRIVED"):
        advance(order, stage)
    assert other.post(shipping+"receive").status_code == 404
    subprocess.run([*browser_command, "shipping", order], check=True, cwd=run, env=browser_env)
    assert buyer.post(shipping+"receive").status_code == 409
    assert sql(f"SELECT order_status FROM order_main WHERE order_id='{order}'") == "DELIVERED"

    cart = buyer.post(path, json={**change,"revision":result["revision"]}).raise_for_status().json()
    paid = buyer.post(checkout, json={**payment,"revision":cart["revision"]}).raise_for_status().json()
    order = next(o["order_id"] for o in buyer.get("/api/customer/orders").json()
                 if o["logistics_status"] == "NOT_SHIPPED" and o["simulated"])
    shipping = f"/api/customer/orders/{order}/shipping/"
    advance(order, "IN_TRANSIT")
    assert buyer.post(shipping+"stall").status_code == 204
    assert buyer.post(shipping+"resume").status_code == 204
    assert buyer.post(shipping+"stall").status_code == 204
    sql(f"UPDATE order_logistics SET last_event_at=UTC_TIMESTAMP()-INTERVAL 73 HOUR WHERE order_id='{order}'")
    scope = {"X-After-Sales-Order": order}
    thread = buyer.post("/api/agent/sessions", headers=scope).raise_for_status().json()["thread_id"]
    assert "approval_required" in buyer.post("/api/agent/chat", headers=scope,
            json={"thread_id":thread, "message":"我要申请退款" if unified else "帮我退款"}).raise_for_status().text
    assert sql(f"SELECT COUNT(*) FROM refund_application WHERE order_id='{order}'") == "0"
    if unified:
        # 只读核对本次审批的真实检查点，防止旧协议也能回答同一句而造成假通过。
        from langgraph.checkpoint.sqlite import SqliteSaver
        with closing(sqlite3.connect((run / "store.sqlite").as_uri() + "?mode=ro", uri=True)) as connection:
            saver = SqliteSaver(connection)
            state = saver.get({"configurable":{"thread_id":thread}})["channel_values"]
            assert (state["intent_version"], state["graph_version"], state["semantic_version"]) == (2, 2, 5)
    detail = buyer.get("/api/agent/sessions/"+thread, headers=scope).raise_for_status().json()
    buyer.post("/api/agent/resume", headers=scope, json={"thread_id":thread, "action":"confirm",
               "approval_id":detail["approval"]["approval_id"],
               "state_version":detail["session"]["state_version"]}).raise_for_status()
    assert buyer.post(shipping+"resume").status_code == 409
    assert buyer.get(path).json()["balance"] == paid["balance"]
    review = "/api/staff/refund-reviews/" + sql(f"SELECT refund_id FROM refund_application WHERE order_id='{order}'")
    version = next(r["version"] for r in staff.get("/api/staff/refund-reviews").raise_for_status().json()
                   if review.endswith("/"+r["refund_id"]))
    staff.post(review+"/claim", json={"version":version,"request_id":str(uuid4())}).raise_for_status()
    row = staff.get(review).raise_for_status().json()
    decision = {"version":row["version"],"request_id":str(uuid4()),"action":"approve",
                "opinion":"模拟停滞核验通过","fingerprint":row["checks"]["fingerprint"]}
    sql("UPDATE user_customer SET simulated_balance=9999999999.99 WHERE customer_id='store-customer-a'")
    assert staff.post(review+"/decisions", json=decision).status_code == 409
    assert sql(f"SELECT review_status FROM refund_application WHERE order_id='{order}'") == "PENDING_REVIEW"
    sql(f"UPDATE user_customer SET simulated_balance={Decimal(paid['balance'])} WHERE customer_id='store-customer-a'")
    for _ in range(2):
        staff.post(review+"/decisions", json=decision).raise_for_status()
        assert buyer.get(path).json()["balance"] == result["balance"]
    assert buyer.post(shipping+"receive").status_code == 409
    assert sql(f"SELECT order_status FROM order_main WHERE order_id='{order}'") == "REFUNDED"
    assert sql(f"SELECT COUNT(*) FROM refund_application WHERE order_id='{order}' AND review_status='APPROVED'") == "1"
    print("购物车、自动发货、本人签收、停滞、显式确认与审核重复提交只返还一次通过。", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shop-model", choices=("qwen4-max","qwen3.8-flash"), help="仅限 --shop-rehearsal 的内存模型")
    parser.add_argument("--shop-rehearsal", action="store_true", help="全新独立库 47 轮纯离线验收演练")
    parser.add_argument("--new-shop", action="store_true", help="独立新店、主图、购物、接待、退款和离线商品资料")
    parser.add_argument("--live-shop-rag",action="store_true",help="使用已授权的分店真实 RAG 五元账本")
    parser.add_argument("--documents", action="store_true", help="启用容器解析及本地 Fake 文档向量验收")
    parser.add_argument("--joint-shop-rag", type=UUID, metavar="NEW_RUN", help="独立两元额度的真实 RAG 与售后联合验收")
    parser.add_argument("--resume-joint-shop-rag", type=UUID, metavar="FIXTURE_RUN", help="用已保存的模型答案继续售后，无出站")
    parser.add_argument("--joint-ledger-run", type=UUID, metavar="ORIGINAL_RUN", help="续测继承同一联合验收账本")
    parser.add_argument("--attachments", action="store_true", help="使用独立本地存储验收聊天照片")
    parser.add_argument("--oss-attachment-env", type=Path, metavar="PRIVATE_ENV",
                        help="用专用前缀及一张合成照片验证实际 OSS")
    parser.add_argument("--product-media", action="store_true", help="验证商品主图及本人头像")
    parser.add_argument("--oss-media-env", type=Path, metavar="PRIVATE_ENV",
                        help="用独立前缀验证商品图和头像的 OSS 读写及清理")
    parser.add_argument("--unified-intent", action="store_true", help="独立库 Mock 文字接待回归")
    parser.add_argument("--inbox", action="store_true", help="独立环境验证店铺未读和已读回执")
    parser.add_argument("--reviews", action="store_true", help="从 V31 升级审核队列并重启复核")
    parser.add_argument("--assets", action="store_true", help="独立前端连接隔离个人中心后端")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--base-port", type=int, default=18260)
    parser.add_argument("--flash-pilot", action="store_true", help="须单独授权，三题最多六次真实 Flash，¥5 封顶")
    parser.add_argument("--flash-live", action="store_true", help="须逐批授权，47 轮真实 Flash 与 Embedding 共用 ¥5")
    parser.add_argument("--flash-continue", type=UUID, help="须另行授权，仅限已核准的封账快照")
    parser.add_argument("--shop-replay", type=UUID, help="仅限离线 Flash 演练，复用封账合成批次的观测")
    args = parser.parse_args()
    if args.shop_replay and (not args.shop_rehearsal or args.shop_model != "qwen3.8-flash"
                             or args.flash_live or args.flash_continue or args.flash_pilot):
        parser.error("证据回放仅限显式 Flash Mock 演练")
    if args.flash_continue:
        if any(v for k, v in vars(args).items() if k not in {"flash_continue", "base_port"}):
            parser.error("续测须单独执行")
        args.flash_live = True
    if args.flash_live:
        if any(v for k, v in vars(args).items() if k not in {"flash_live", "flash_continue", "base_port"}):
            parser.error("真实全量验收不能与其他模式组合")
        args.shop_rehearsal = True
        args.shop_model = "qwen3.8-flash"
    if args.flash_pilot:
        if any(v for k, v in vars(args).items() if k not in {"flash_pilot", "base_port"}):
            parser.error("三题真实试测不能与其他模式组合")
        args.shop_rehearsal = True
        args.shop_model = "qwen3.8-flash"
    if args.shop_model and not args.shop_rehearsal:
        parser.error("--shop-model 仅用于离线演练")
    if args.reviews and any(v for k,v in vars(args).items() if k not in {"reviews","base_port"}):
        parser.error("审核验收只允许指定 --base-port")
    if args.assets and any(v for k,v in vars(args).items() if k not in {"assets","base_port"}):
        parser.error("个人中心验收只允许指定 --base-port")
    if args.inbox and any(v for k,v in vars(args).items() if k not in {"inbox","base_port"}):
        parser.error("未读验收只允许指定 --base-port")
    if args.shop_rehearsal:
        if any(v for k, v in vars(args).items() if k not in {"shop_rehearsal", "base_port", "shop_model", "flash_pilot", "flash_live", "flash_continue", "shop_replay"}):
            parser.error("离线演练不能与其他模式组合")
        from check_shop_acceptance import check
        check(args.shop_model or "qwen4-max")
        args.documents = True
    if args.new_shop:
        if any(value for key, value in vars(args).items() if key not in {"new_shop", "base_port"}):
            parser.error("新店验收仅允许指定 --base-port，使用本地图片和离线知识库")
        args.documents = True
    live_modes = (args.serve, args.documents, args.live_shop_rag, args.joint_shop_rag, args.resume_joint_shop_rag)
    if args.unified_intent and (any(live_modes) or args.product_media or args.attachments):
        parser.error("统一意图验收单独运行")
    if args.product_media and any(live_modes):
        parser.error("商品图与头像验收使用独立演示环境")
    if args.oss_media_env and (not args.product_media or args.attachments or args.oss_attachment_env):
        parser.error("商品图与头像的 OSS 验收须单独使用 --product-media")
    if args.oss_attachment_env and (not args.attachments or args.serve or args.documents
                                    or args.live_shop_rag or args.joint_shop_rag or args.resume_joint_shop_rag):
        parser.error("真实 OSS 验收须单独使用 --attachments，测试结束后清理照片")
    resume = args.resume_joint_shop_rag is not None
    if args.resume_joint_shop_rag and (args.joint_shop_rag or args.live_shop_rag or args.documents or args.serve or not args.joint_ledger_run):
        parser.error("续跑同一环境不启用文档发布或真实出站")
    if args.joint_ledger_run and (not (args.joint_shop_rag or resume) or not (WORK/str(args.joint_ledger_run)/"joint-usage.sqlite").is_file()):
        parser.error("续测须指定已存在的联合验收账本")
    if args.joint_shop_rag and (args.live_shop_rag or args.serve):
        parser.error("联合验收单独运行，结束后停止服务")
    if not __debug__:
        raise RuntimeError("验证需要启用断言")
    ports = tuple(range(args.base_port, args.base_port + 3))
    base, node = child_environment(ports)
    api, agent, web = [f"http://127.0.0.1:{p}" for p in ports]
    jar, = (ROOT / "java-business-api/target").glob("after-sales-business-api-*.jar")
    guard = {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": secrets.token_hex(24),
             "AFTER_SALES_AUTH_CAPTCHA_ENABLED": "false"}
    run = WORK / str(args.joint_shop_rag or uuid4())
    run.mkdir(mode=0o700, parents=True)
    print(f"独立运行目录 {run}", flush=True)
    if args.shop_replay:
        from shop_evidence_replay import extract
        extract(WORK / str(args.shop_replay), run)
    if args.live_shop_rag or args.joint_shop_rag: args.documents = True
    if args.documents:
        base.update(KNOWLEDGE_ENABLED="true", KNOWLEDGE_SEARCH_ENABLED="true", KNOWLEDGE_QUERY_MODE="fake",
                    KNOWLEDGE_INDEX_ENABLED="true", KNOWLEDGE_INDEX_MODE="fake",
                    KNOWLEDGE_INDEX_COLLECTION="knowledge_k2_verify_stores", KNOWLEDGE_INDEX_PATH=str(run/"index"),
                    KNOWLEDGE_STORAGE_PATH=str(run/"originals"), KNOWLEDGE_TOKENIZER_PATH=str(ROOT/"agent/runtime/dev/tokenizers/cl100k_base.tiktoken"),
                    FAQ_COLLECTION_NAME="knowledge_k3_verify_faq_stores",FAQ_EMBEDDING_MODEL="fake-knowledge-v1",
                    AFTER_SALES_CUSTOMER_ORDERS_ENABLED="true")
        base["PATH"] += os.pathsep + str(Path(shutil.which("docker")).parent)
    if args.live_shop_rag or args.joint_shop_rag or args.shop_rehearsal:
        base.update(KNOWLEDGE_INDEX_MODE="store-live",KNOWLEDGE_QUERY_MODE="store-live",KNOWLEDGE_INDEX_COLLECTION="shop_rag_live_v1")
    if args.joint_shop_rag:
        ledger_run = args.joint_ledger_run or args.joint_shop_rag
        base["STOREFRONT_JOINT_RUN"] = str(ledger_run)
    admin_password = secrets.token_hex(16)
    passwords = {name: secrets.token_urlsafe(16) for name in ("buyer-lin", "buyer-zhou")}

    def ready(url, proc):
        def available():
            with suppress(httpx.HTTPError):
                return httpx.get(url, timeout=2, trust_env=False).is_success
            return False
        wait_until(available, url, 75, [proc])

    target_run = WORK/str(args.resume_joint_shop_rag) if resume else run
    if args.flash_continue:
        from shop_flash_pilot import prepare_continuation
        target_run = WORK / str(args.flash_continue)
        inherited_calls = prepare_continuation(target_run, run)
        base["FLASH_PARENT"] = target_run.name
    try:
        if args.flash_continue:
            container,database,port,target = recover_joint_target(target_run,passwords,node,flash=True)
        elif resume:
            container,database,port,target = recover_joint_target(target_run,passwords,node)
        else:
            target = provision_mysql(run)
            container, database, port = check_target(run)
        def sql(statement):
            return mysql(container, database, statement)
        with ExitStack() as stack:
            attachment_env = {"CHAT_ATTACHMENTS_ENABLED":"true", "CHAT_ATTACHMENTS_STORAGE":"local",
                              "CHAT_ATTACHMENTS_LOCAL_ROOT":str(run/"photos"),
                              "AFTER_SALES_CHAT_ATTACHMENTS_CLEANUP_MS":"1000"} if args.attachments or args.assets else {}
            if args.oss_attachment_env:
                attachment_env.update(oss_only_settings(args.oss_attachment_env))
                attachment_env.update(CHAT_ATTACHMENTS_STORAGE="oss",
                                      AFTER_SALES_CHAT_ATTACHMENTS_OBJECT_PREFIX=f"chat-attachments/smoke/{run.name}/")
            if args.product_media or args.new_shop or args.shop_rehearsal:
                attachment_env.update(PORTAL_MEDIA_ENABLED="true", PORTAL_MEDIA_STORAGE="local",
                                      PORTAL_MEDIA_LOCAL_ROOT=str(run/"media"), AFTER_SALES_PORTAL_MEDIA_CLEANUP_MS="1000")
            if args.oss_media_env:
                attachment_env.update(oss_only_settings(args.oss_media_env))
                attachment_env.update(PORTAL_MEDIA_STORAGE="oss", PORTAL_MEDIA_SMOKE_RUN=run.name)
            # 店铺文档节点读取 Java 目录的回答能力，Agent 同名环境变量用于非店铺的旧图。
            document_settings = {"KNOWLEDGE_ANSWER_ENABLED":"true"} if args.documents and not (
                args.live_shop_rag or args.joint_shop_rag or args.resume_joint_shop_rag) else {}
            java_env = {
                **base, **guard, **attachment_env, **document_settings, "AFTER_SALES_ADMIN_PASSWORD": admin_password, "AFTER_SALES_CUSTOMER_ORDERS_ENABLED": "true",
                "SPRING_PROFILES_ACTIVE": "business-mysql", "SERVER_PORT": str(ports[0]), "PYTHON_AGENT_URL": agent,
                "MYSQL_USER": target["user"], "MYSQL_PASSWORD": target["password"],
                "MYSQL_JDBC_URL": f"jdbc:mysql://127.0.0.1:{port}/{database}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
            }
            if args.reviews:
                with launch(run/"v31.log", ["java","-jar",str(jar)], {**java_env,"SPRING_FLYWAY_TARGET":"31"},run) as prior:
                    ready(api+"/api/auth/mode",prior)
                assert sql("SELECT MAX(version+0) FROM flyway_schema_history")=="31"
                sql((ROOT/"scripts/fixtures/customer-orders/orders.sql").read_text())
                sql("""INSERT INTO order_address_request(order_id,previous_stop,requested_stop,created_at)
                       VALUES('MC12010462',100,100,UTC_TIMESTAMP(6));
                       INSERT INTO order_destination(order_id,request_id,recipient,phone,street,detail)
                       VALUES('MC12010462',0,'测试','13800000000','旧街道','一号'),
                             ('MC12010462',1,'测试','13800000000','新街道','二号');""")
                with launch(run/"upgrade.log",["java","-jar",str(jar)],java_env,run) as upgraded:
                    ready(api+"/api/auth/mode",upgraded)
                    assert sql("SELECT street FROM order_destination WHERE request_id=-1")=="旧街道"
                    with httpx.Client(base_url=api,headers={"X-After-Sales-Request":"1"},trust_env=False) as actor:
                        def sign(name,password):
                            actor.post("/api/auth/login",json=dict(username=name,password=password)).raise_for_status()
                        sign("admin",admin_password)
                        pwd = secrets.token_urlsafe(16)
                        profile = actor.post("/api/admin/accounts",json=dict(username="review-upgrade",display_name="测试",
                                         role="AGENT",shop_id="muchuan",password=pwd)).raise_for_status().json()
                        sign("review-upgrade",pwd)
                        queue = "/api/staff/address-requests"
                        item = queue+"/1"
                        actor.post(item+"/claim",json=dict(request_id=str(uuid4()),version=1)).raise_for_status()
                        basis = actor.get(item).raise_for_status().json()["checks"]["fingerprint"]
                        sql(f"""INSERT INTO order_address_request(order_id,previous_stop,requested_stop,status,
                            reviewer,created_at,reviewed_at)
                            WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<52)
                            SELECT 'MC12010462',100,82,'REJECTED','{profile["id"]}',UTC_TIMESTAMP(),UTC_TIMESTAMP()
                            FROM seq""")
                        first = actor.get(queue,params=dict(status="history")).raise_for_status().json()
                        second = actor.get(queue,params=dict(status="history",before=first[-1]["id"])).raise_for_status().json()
                        assert len(first)==50 and len({r["id"] for r in first+second})==52
                        assert actor.get(queue+"/summary").json()["history"]==52
            if args.inbox:
                from verify_inbox import seed_v27
                with launch(run / "v27.log", ["java", "-jar", str(jar)],
                            {**java_env,"SPRING_FLYWAY_TARGET":"27"}, run) as prior:
                    ready(api + "/api/auth/mode", prior)
                assert sql("SELECT MAX(version+0) FROM flyway_schema_history") == "27"
                sql((ROOT / "scripts/fixtures/customer-orders/orders.sql").read_text())
                asyncio.run(seed_v27(run/"store.sqlite", sql))
            if args.assets:
                with launch(run / "v29.log", ["java", "-jar", str(jar)],
                            {**java_env,"SPRING_FLYWAY_TARGET":"29"}, run) as prior:
                    ready(api + "/api/auth/mode", prior)
                sql((ROOT / "scripts/fixtures/customer-orders/orders.sql").read_text())
            proc = stack.enter_context(launch(run / "java.log", ["java", "-jar", str(jar)], java_env, run))
            ready(api + "/api/auth/mode", proc)
            assert sql("SELECT MAX(version+0) FROM flyway_schema_history") == "33"
            if args.reviews:
                with httpx.Client(base_url=api,headers={"X-After-Sales-Request":"1"},trust_env=False) as actor:
                    sign("review-upgrade",pwd)
                    assert actor.get(item).raise_for_status().json()["version"]==2
                    command = dict(request_id=str(uuid4()),version=2,action="approve",fingerprint=basis)
                    sql("UPDATE order_destination SET detail='变更' WHERE request_id=0")
                    assert actor.post(item+"/decisions",json=command).status_code==409
                    sign("admin",admin_password)
                    actor.patch("/api/admin/accounts/"+profile["id"]+"/shop",json=dict(shop_id="qinghe")).raise_for_status()
                    assert sql("SELECT GROUP_CONCAT(action ORDER BY event_id) FROM address_review_history WHERE request_id=1")=="SUBMIT,CLAIM,RELEASE"
                    assert sql("SELECT COUNT(*) FROM order_address_request WHERE reviewer IS NULL AND review_version=3")=="1"
                    assert sql("SELECT COUNT(*) FROM review_notice")=="0"
                print("V31 升级、快照回填、重启、旧地址冲突与调店释放通过")
                return
            if not resume and not args.flash_continue and not args.inbox and not args.assets:
                sql((ROOT / "scripts/fixtures/customer-orders/orders.sql").read_text())
            entry = ["after_sales_agent.api:app"]
            if args.shop_rehearsal:
                entry = ["--app-dir", str(ROOT / "scripts"), "--factory", "shop_rehearsal_agent:create"]
                if args.flash_live:
                    entry[-1] = "shop_flash_pilot:create_live"
                if args.flash_pilot:
                    entry[-1] = "shop_flash_pilot:create"
                base["SHOP_ACCEPTANCE_RUN_ID"] = run.name
                base["SHOP_REHEARSAL_MODEL"] = args.shop_model or "qwen4-max"
            proc = stack.enter_context(launch(run / "agent.log", [str(ROOT / "agent/.venv/bin/python"), "-m", "uvicorn",
                *entry, "--port", str(ports[1]), "--no-access-log"], {
                **base, **guard, "PYTHONPATH": str(ROOT / "agent/src"), "JAVA_BUSINESS_API": api,
                "UNIFIED_INTENT_ENABLED": "true" if args.unified_intent else "false",
                "AGENT_MODEL_PROVIDER": "mock", "AGENT_CHECKPOINT_DB": str((run if args.flash_continue else target_run) / "store.sqlite"),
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
            if args.flash_continue:
                from shop_rehearsal import run_browser
                assert check_target(target_run, allow_loopback_rebind=True) == (container, database, port)
                assert sql("SELECT COUNT(*) FROM log_llm_call") == str(inherited_calls)
                run_browser(run, node, base, web, sql, passwords, live=True, continuation=True)
                return
            if resume:
                browser_env = {**base,"STORE_WEB":web,"STORE_PASSWORD":passwords["buyer-lin"],
                               "S6_PLAYWRIGHT_MODULE":os.environ["S6_PLAYWRIGHT_MODULE"],
                               "S6_CHROMIUM_EXECUTABLE":os.environ["S6_CHROMIUM_EXECUTABLE"]}
                verify_joint_shop(None,None,None,sql,run,WORK/str(args.joint_ledger_run)/"joint-usage.sqlite",
                                  [node,str(ROOT/"scripts/verify_customer_orders.cjs")],browser_env,passwords,resume=True)
                return
            admin, lin, zhou = client(), client(), client()
            login(admin, "admin", admin_password)
            for name, display, owner in [("buyer-lin","小林","store-customer-a"),("buyer-zhou","小周","store-customer-b")]:
                admin.post("/api/admin/accounts", json={"username":name, "display_name":display, "role":"CUSTOMER",
                           "customer_id":owner, "password":passwords[name]}).raise_for_status()
            login(lin, "buyer-lin", passwords["buyer-lin"])
            login(zhou, "buyer-zhou", passwords["buyer-zhou"])
            if args.assets:
                assert check_target(run) == (container, database, port)
                path = "/api/customer/assets"
                assert len(lin.get(path).raise_for_status().json()["addresses"]) == 3
                assert zhou.post(path+"/QH12050318/invoice").status_code == 404
                assert lin.post(path+"/MC12010462/coupon").status_code == 409
                for state in ("PROCESSING", "PENDING", "RESOLVED"):
                    sql(f"""INSERT INTO ticket_main(ticket_id,customer_id,order_id,issue_type,priority,status,
                        customer_goal,context_snapshot,idempotency_key,request_hash,created_at,updated_at)
                        VALUES('test-{state}','store-customer-a','MC12010462','人工协助','NORMAL','{state}',
                        'fixture',JSON_OBJECT('schema_version',1,'facts',JSON_ARRAY()),UUID(),SHA2(UUID(),256),UTC_TIMESTAMP(),UTC_TIMESTAMP())""")
                sql("""INSERT INTO refund_preview(preview_id,customer_id,order_id,eligible,amount_snapshot,rule_version,
                        reason,notes,token_hash,preview_status,created_at,expires_at)
                        VALUES('test-preview','store-customer-a','MC12010462',1,219,'test','fixture','',SHA2(UUID(),256),
                        'CONSUMED',UTC_TIMESTAMP(),UTC_TIMESTAMP());
                        INSERT INTO refund_application(refund_id,preview_id,customer_id,order_id,reason,notes,amount,
                        application_status,idempotency_key,request_hash,created_at,updated_at)
                        VALUES('test-refund','test-preview','store-customer-a','MC12010462','fixture','',219,'PENDING',
                        UUID(),SHA2(UUID(),256),UTC_TIMESTAMP(),UTC_TIMESTAMP());
                        UPDATE refund_application SET review_status='PENDING_REVIEW',review_source='AI',review_version=1,
                        revision=1,review_created_at=UTC_TIMESTAMP() WHERE refund_id='test-refund';
                        INSERT INTO refund_revision VALUES('test-refund',1,'test-preview',219,'fixture','',1,UTC_TIMESTAMP())""")
                assert not zhou.get(path).raise_for_status().json()["cases"]
                assert len(lin.get(path).raise_for_status().json()["cases"]) == 4
                seats = {}
                for shop in ("muchuan","qinghe"):
                    name, pwd = shop+"-cases", secrets.token_urlsafe(16)
                    passwords[name] = pwd
                    admin.post("/api/admin/accounts",json={"username":name,"display_name":name,
                        "role":"AGENT","shop_id":shop,"password":pwd}).raise_for_status()
                    seats[shop] = client()
                    login(seats[shop],name,pwd)
                review = "/api/staff/refund-reviews/test-refund"
                assigned = seats["muchuan"]
                assigned.post(review+"/claim",json=dict(request_id=str(uuid4()),version=1)).raise_for_status()
                stale = dict(action="withdraw",version=1,request=str(uuid4()))
                assert lin.post(path+"/cases/test-refund",json=stale).status_code == 409
                assert zhou.post(path+"/cases/test-refund",json=stale).status_code == 404
                subprocess.run([node,str(ROOT/"scripts/verify_customer_assets.cjs")],cwd=run,check=True,
                    env={**base,"STORE_WEB":web,"STORE_PASSWORD":passwords["buyer-lin"],
                         "REVIEW_PASSWORD":passwords["muchuan-cases"],"TICKET_PASSWORD":passwords["qinghe-cases"],
                         "CHECK_ADDRESS_MAP":os.environ.get("CHECK_ADDRESS_MAP",""),
                         "S6_PLAYWRIGHT_MODULE":os.environ["S6_PLAYWRIGHT_MODULE"],
                         "S6_CHROMIUM_EXECUTABLE":os.environ["S6_CHROMIUM_EXECUTABLE"]})
                result = lin.get(path).raise_for_status().json()["cases"]
                assert {row["service_kind"] for row in result if row.get("service_kind")} == {"repair","exchange"}
                assert sql("SELECT application_status FROM refund_application WHERE refund_id='test-refund'") == "CANCELLED"
                assert sql("SELECT COUNT(*) FROM refund_application WHERE pending_order_id IS NOT NULL") == "0"
                assert sql("SELECT COUNT(*) FROM case_evidence") == "2"
                assert assigned.get(review).raise_for_status().json()["status"] == "CANCELLED"
                assert assigned.post(review+"/decisions",json=dict(version=2,request_id=str(uuid4()),
                        action="reject",opinion="迟到的审核")).status_code == 409
                evidence = "/api/tickets/evidence/refund/test-refund"
                photo = assigned.get(evidence).raise_for_status().json()[0]["photo"]
                assert assigned.get(evidence+"/"+photo).raise_for_status().headers["content-type"].startswith("image/")
                assert seats["qinghe"].get(evidence+"/"+photo).status_code == 404
                assert zhou.get(path+"/evidence/refund/test-refund/"+photo).status_code == 404
                assert len(seats["qinghe"].get("/api/tickets").raise_for_status().json()) == 2
                assert len(assigned.get("/api/tickets").raise_for_status().json()) == 3
                action = dict(action="repair",note="测试",request=str(uuid4()))
                assert lin.post(path+"/cases/QH12050318",json=action).status_code==409
                assert zhou.post(path+"/cases/QH12050318",json=action).status_code==404
                assert lin.post(path+"/cases/MC12010462",json=action).status_code==409
                case = path+"/cases/test-PENDING"
                extra = dict(action="ticket",note="追加凭证",request=str(uuid4()))
                for _ in range(2):
                    lin.post(case,json=extra).raise_for_status()
                assert sql("SELECT COUNT(*) FROM case_evidence") == "3"
                assert assigned.get("/api/tickets/evidence/ticket/test-PENDING").json()[0]["note"]=="追加凭证"
                assert lin.post(path+"/cases/test-RESOLVED",json={**extra,"request":str(uuid4())}).status_code==409
                repair = next(row["id"] for row in result if row.get("service_kind")=="repair")
                for status in ("PROCESSING","RESOLVED"):
                    seats["qinghe"].patch("/api/tickets/"+repair+"/status",
                        json=dict(status=status,conclusion="已完成演示维修")).raise_for_status()
                finished = next(row for row in lin.get(path).json()["cases"] if row["id"]==repair)
                assert finished["status"]=="RESOLVED" and finished["conclusion"]=="已完成演示维修"
                print("隔离前端退款撤销、照片与文字补证、维修换货工单、跨店访问及重复写入验证通过",flush=True)
                assert sql("SELECT COUNT(*) FROM customer_service_asset WHERE redeemed_at IS NOT NULL") == "1"
                assert sql("""SELECT COUNT(*) FROM order_main WHERE customer_id='store-customer-a'
                    AND wallet_debit=209 AND paid_amount=209 AND coupon_discount=10
                    AND route_key IS NULL AND delivery_stop=100""") == "1"
                verify_address_book(lin,zhou,admin,client,login,sql)
                for kind in ("invoice","coupon"):
                    lin.post(path+"/QH12050318/"+kind).raise_for_status()
                assert sql("SELECT COUNT(*) FROM customer_service_asset") == "2"
                cart_path = "/api/customer/cart"

                def basket(actor, keys):
                    cart = actor.get(cart_path).raise_for_status().json()
                    versions = {}
                    for item in cart["products"]:
                        if item["photo_key"] in keys:
                            versions[item["product_id"]] = item["version"]
                            cart = actor.post(cart_path,json={"product":item["product_id"],"quantity":1,
                                "revision":cart["revision"]}).raise_for_status().json()
                    assert len(versions) == len(keys)
                    return {"revision":cart["revision"],"versions":versions}

                checkout = cart_path+"/checkout"
                data = lin.get(path).raise_for_status().json()
                used = next(o["coupon"] for o in data["orders"] if o["used_coupon"])
                other = basket(zhou,["lamp"])
                assert zhou.post(checkout,json={**other,"addressId":data["addresses"][0]["id"]}).status_code == 409
                payment = basket(lin,["lamp","earbuds"])
                assert lin.post(checkout,json={**payment,"coupon":used}).status_code == 409
                lin.post(path+"/QH12020826/coupon").raise_for_status()
                serial = sql("SELECT serial FROM customer_service_asset WHERE order_id='QH12020826'")
                assert zhou.post(checkout,json={**other,"coupon":serial}).status_code == 409
                payment["coupon"] = serial
                sql("UPDATE customer_service_asset SET expires_at=UTC_TIMESTAMP()-INTERVAL 1 DAY WHERE kind='coupon'")
                assert lin.post(checkout,json=payment).status_code == 409
                sql("UPDATE customer_service_asset SET expires_at=UTC_TIMESTAMP()+INTERVAL 1 DAY WHERE order_id='QH12020826'")
                assert lin.post(checkout,json=payment).raise_for_status().json()["balance"] == "4253.00"
                assert lin.post(checkout,json=payment).status_code == 409
                assert sql("""SELECT COUNT(*) FROM order_main WHERE coupon_serial IS NOT NULL
                    AND paid_amount=wallet_debit AND coupon_discount>0""") == "3"
                assert sql("SELECT SUM(coupon_discount) FROM order_main") == "20.00"
                sql("UPDATE customer_service_asset SET expires_at=UTC_TIMESTAMP()-INTERVAL 1 DAY WHERE kind='coupon'")
                sql("UPDATE order_logistics SET last_event_at=UTC_TIMESTAMP()-INTERVAL 2 YEAR WHERE order_id='QH12050318'")
                expired = next(o for o in lin.get(path).raise_for_status().json()["orders"] if o["order_id"] == "QH12050318")
                assert not expired["covered"] and not expired["valid_coupon"]
                assert not any(o.get("invoice") or o.get("coupon") for o in zhou.get(path).raise_for_status().json()["orders"])
                # 在独立库内验证门槛和余额不足回滚，同一张券仅最后一笔可成交。
                zhou.post(path+"/MC12010999/coupon").raise_for_status()
                voucher = sql("SELECT serial FROM customer_service_asset WHERE order_id='MC12010999'")
                for price, balance, status in (("99.99",5000,409), ("100.00",89,422), ("100.00",90,200)):
                    sql(f"""UPDATE shop_product SET price={price},version=version+1 WHERE photo_key='lamp';
                        UPDATE user_customer SET simulated_balance={balance} WHERE customer_id='store-customer-b'""")
                    body = {**basket(zhou,["lamp"]),"coupon":voucher}
                    result = zhou.post(checkout,json=body)
                    assert result.status_code == status
                    if status != 200:
                        assert zhou.get(cart_path).raise_for_status().json()["revision"] == body["revision"]
                        assert zhou.get(path).raise_for_status().json()["orders"][0]["valid_coupon"]
                    else:
                        assert result.json()["balance"] == "0.00"
                print("隔离前端地址、用券、金额分摊、门槛、事务回滚、跨账号拦截及凭证幂等通过",flush=True)
                return
            if args.inbox:
                from verify_inbox import verify_inbox
                assert httpx.get(agent + "/health", trust_env=False).json()["model_provider"] == "mock"
                assert check_target(run) == (container, database, port)
                verify_inbox(lin, zhou, admin, sql, run, node, {
                    **base,"STORE_WEB":web,"STORE_PASSWORD":passwords["buyer-lin"],
                    "S6_PLAYWRIGHT_MODULE":os.environ["S6_PLAYWRIGHT_MODULE"],
                    "S6_CHROMIUM_EXECUTABLE":os.environ["S6_CHROMIUM_EXECUTABLE"]})
                return
            if args.shop_rehearsal:
                from shop_rehearsal import rehearse
                assert check_target(run) == (container, database, port)
                rehearse(run, node, base, web, sql, client, login, admin, lin, passwords, pilot=args.flash_pilot, live=args.flash_live)
                return
            if args.new_shop:
                from verify_new_shop import verify_new_shop
                assert httpx.get(agent + "/health", trust_env=False).json()["model_provider"] == "mock"
                assert check_target(run) == (container, database, port)
                verify_new_shop(run, node, base, web, sql, client, login, admin, admin_password, lin, zhou, passwords,
                                {**base, **guard, "JAVA_BUSINESS_API": api, "AGENT_MODEL_PROVIDER": "mock",
                                 "PYTHONPATH": str(ROOT / "agent/src"), "ANONYMIZED_TELEMETRY": "False"})
                # 普通 Mock 已核对零日志，单独验证 SDK + HTTP 替身与 Java 的逐笔对账。
                subprocess.run([str(ROOT / "agent/.venv/bin/python"), str(ROOT / "scripts/verify_shop_budget.py")],
                               cwd=run, check=True, env={**base, **guard, "JAVA_BUSINESS_API": api,
                               "AGENT_MODEL_PROVIDER": "mock", "PYTHONPATH": str(ROOT / "agent/src")})
                assert sql("SELECT COUNT(*) FROM log_llm_call WHERE agent_thread_id='offline-budget-fixture'") == "5"
                return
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
            assert lin.post("/api/agent/resume", headers=scope("MC12010999"), json={}).status_code == 404
            assert lin.post("/api/handoffs", headers=order, json={}).status_code == 400
            assert zhou.post("/api/agent/chat", headers=order, json={"thread_id":thread,"message":"帮我提交退款"}).status_code == 404
            assert not zhou.get("/api/customer/recent").raise_for_status().json()
            if args.unified_intent:
                def ask(text, headers=order, thread_id=thread):
                    return lin.post("/api/agent/chat", headers=headers, timeout=30,
                                    json={"thread_id": thread_id, "message": text}).raise_for_status().text

                def current():
                    return lin.get("/api/handoffs/current", headers=order, params={"thread_id": thread}).raise_for_status().json()

                # 无资料库时仍需验证实际 SSE 路由，不能用订单件数或售价代替文档。
                for question, expected in [("这单买了几件？", "query_order_items"),
                                           ("当前在售价格是多少？", "query_product_info"),
                                           ("帮我查下单购买的配件数量", "query_order_items"),
                                           ("随盒配件数量是多少？", None),
                                           ("随盒送几个备用密封圈？", None), ("杯身材质是什么？", None)]:
                    events = [json.loads(line[5:]) for line in ask(question).splitlines() if line.startswith("data:")]
                    route = next(e for e in events if e["type"] == "route_plan")
                    assert route["faq_query_required"] == (expected is None)
                    calls = [e["tool"] for e in events if e["type"] == "tool_result" and e.get("ok")]
                    if expected:
                        assert calls.count(expected) == 1 and set(calls) <= {"query_order", expected}, calls
                    else:
                        assert not calls and not route["required_business_tools"]
                    assert events[-1]["type"] == "done" and not any(e["type"] == "error" for e in events)
                print("第五版商品读取与说明书分流 6/6 通过", flush=True)
                assert "done" in ask("怎么转人工") and not current()
                assert "done" in ask("不要转人工") and not current()
                assert sql("SELECT COUNT(*) FROM ticket_main") == "0"
                old = lin.post("/api/handoffs", headers=order,
                    json={"thread_id": thread, "request_id": str(uuid4())}).raise_for_status().json()["id"]
                lin.post("/api/handoffs/" + old + "/cancel", headers=order).raise_for_status()
                assert not current()
                assert "正在排队" in ask("我想要转人工")
                room = current()
                assert room["status"] == "WAITING" and room["id"] != old
                assert lin.post("/api/agent/chat", headers=order,
                    json={"thread_id": thread, "message": "我想要转人工"}).status_code == 409
                assert sql("SELECT COUNT(*) FROM handoff_session WHERE status='WAITING'") == "1"
                other = scope("QH12020826")
                other_thread = lin.post("/api/agent/sessions", headers=other).raise_for_status().json()["thread_id"]
                assert "工单" in ask("不要转人工，我要投诉", other, other_thread)
                assert sql("SELECT COUNT(*) FROM handoff_session") == "2"
                assert sql("SELECT COUNT(*) FROM ticket_main") == "3"
                assert sql("SELECT COUNT(*) FROM log_llm_call") == "0"
                browser_env = {**base, "STORE_WEB": web, "STORE_PASSWORD": passwords["buyer-lin"],
                               "S6_PLAYWRIGHT_MODULE": os.environ["S6_PLAYWRIGHT_MODULE"],
                               "S6_CHROMIUM_EXECUTABLE": os.environ["S6_CHROMIUM_EXECUTABLE"]}
                subprocess.run([node, str(ROOT / "scripts/verify_customer_orders.cjs"), "intent"],
                               check=True, cwd=run, env=browser_env)
                assert sql("SELECT COUNT(*) FROM handoff_session WHERE status='WAITING'") == "1"
                assert sql("SELECT COUNT(*) FROM handoff_session") == "3"
                password = secrets.token_urlsafe(16)
                admin.post("/api/admin/accounts", json={"username":"v5-review", "display_name":"验收坐席",
                    "role":"AGENT", "shop_id":"qinghe", "password":password}).raise_for_status()
                reviewer = client()
                login(reviewer, "v5-review", password)
                verify_cart(lin, zhou, reviewer, sql, [node, str(ROOT / "scripts/verify_customer_orders.cjs")],
                            browser_env, run, unified=True)
                assert sql("SELECT COUNT(*) FROM log_llm_call") == "0"
                print("第五版 Mock 接待、取消后重排、仅登记投诉、结算和退款审核通过")
                return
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
            for table in ("ticket_main", "refund_application", "refund_preview", "log_llm_call"):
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
            if args.product_media:
                verify_product_media(node, run, sql, browser_env, passwords, bool(args.oss_media_env))
                if not args.attachments:
                    return
            if args.joint_shop_rag:
                verify_joint_shop(staff, lin, zhou, sql, run, WORK/str(ledger_run)/"joint-usage.sqlite",
                                  browser_command, browser_env, passwords)
                return
            address = "/api/customer/orders/MC12010462/address"
            queue = "/api/staff/address-requests"
            assert zhou.get(address).status_code == 404
            assert lin.post("/api/customer/orders/QH12050318/address",json={"stop":82,"threadId":thread}).status_code == 409
            assert lin.post(address,json={"stop":82,"threadId":thread}).status_code == 404
            assert zhou.get(address,params={"thread_id":historical}).status_code == 404
            assert lin.post(address,json={"stop":82,"threadId":historical}).status_code == 204
            assert lin.post(address,json={"stop":91,"threadId":historical}).status_code == 409
            assert not staff[0][0].get(queue).raise_for_status().json()
            review = queue + "/" + str(staff[2][0].get(queue).raise_for_status().json()[0]["id"])
            reviewer = staff[2][0]
            assert reviewer.post(review,json={"approve":True,"reason":""}).status_code == 405
            assert reviewer.get(review).status_code == 404
            claim = dict(version=1,request_id=str(uuid4()))
            assert staff[0][0].post(review+"/claim",json=claim).status_code == 404
            pwd = secrets.token_urlsafe(16)
            admin.post("/api/admin/accounts",json=dict(username="review-two",display_name="测试坐席",
                       role="AGENT",shop_id="muchuan",password=pwd)).raise_for_status()
            peer = client()
            login(peer,"review-two",pwd)
            with ThreadPoolExecutor(2) as pool:
                outcomes = list(pool.map(lambda c:c.post(review+"/claim",json=claim).status_code,[reviewer,peer]))
            assert sorted(outcomes) == [200,409], outcomes
            winner, loser = (reviewer,peer) if outcomes[0]==200 else (peer,reviewer)
            assert loser.get(review).status_code == 404
            winner.post(review+"/claim",json=claim).raise_for_status()
            winner.post(review+"/release",json=dict(version=2,request_id=str(uuid4()))).raise_for_status()
            reviewer.post(review+"/claim",json=dict(version=3,request_id=str(uuid4()))).raise_for_status()
            advice = reviewer.post(review+"/assistance",json={}).raise_for_status().json()
            assert advice["provider"] == "mock" and advice["version"] == 4
            decision = dict(version=4,request_id=str(uuid4()),action="approve",fingerprint=advice["fingerprint"])
            assert reviewer.post(review+"/decisions",json={**decision,"action":"reject"}).status_code == 400
            sql("UPDATE order_logistics SET logistics_status='OUT_FOR_DELIVERY' WHERE order_id='MC12010462'")
            assert reviewer.post(review+"/decisions",json=decision).status_code == 409
            rejection = {**decision,"action":"reject","opinion":"包裹已进入派送阶段"}
            reviewer.post(review+"/decisions",json=rejection).raise_for_status()
            reviewer.post(review+"/decisions",json=rejection).raise_for_status()
            assert reviewer.get(queue+"/summary").json()["history"] == 1
            assert len(reviewer.get(review+"/history").json()) == 5
            assert lin.get(address).json()["stop"] == 100
            assert sql("SELECT COUNT(*) FROM review_notice") == "1"
            inbox = lin.get("/api/customer/inbox").raise_for_status().json()
            shop = next(x for x in inbox["items"] if x["shop_id"]=="muchuan")
            pos = next(x for x in shop["read_snapshot"] if x["source_type"]=="REVIEW")
            lin.post("/api/customer/inbox/read",json=dict(shop_id="muchuan",read_snapshot=[pos])).raise_for_status()
            assert sql("SELECT COUNT(*) FROM customer_message_read WHERE source_type='REVIEW'")=="1"
            sql("UPDATE order_logistics SET logistics_status='IN_TRANSIT' WHERE order_id='MC12010462'")
            assert reviewer.post(review+"/decisions",json=decision).status_code == 409
            subprocess.run([*browser_command,"address"],check=True,cwd=run,
                           env={**browser_env,"STORE_STAFF_PASSWORD":passwords["muchuan-one"]})
            assert lin.get(address).json()["stop"] == 82
            # 同买家、同订单的另一条会话只能读订单现状，无法读取原会话卡片和通知。
            async def new_thread():
                store = SessionStore(run / "store.sqlite")
                await store.initialize()
                try:
                    row = await store.create_session(owner_id="store-customer-a",order_id="MC12010462")
                    return row["thread_id"]
                finally:
                    await store.close()
            other_thread = asyncio.run(new_thread())
            other_chat = lin.get(address,params={"thread_id":other_thread}).raise_for_status().json()
            assert other_chat["stop"] == 82 and not other_chat["requests"] and "shipment" not in other_chat
            history = lin.get(address,params={"thread_id":historical}).raise_for_status().json()
            assert history["shipment"]["order_id"] == "MC12010462"
            assert [r["status"] for r in history["requests"]] == ["APPROVED","REJECTED"]
            shipment_path = "/api/customer/orders/MC12010462/shipment-card"
            assert lin.post(shipment_path,params={"thread_id":thread}).status_code == 404
            assert zhou.post(shipment_path,params={"thread_id":historical}).status_code == 404
            products = "/api/staff/products"
            qinghe, muchuan = staff[0][0], staff[2][0]
            assert admin.get(products).status_code == lin.get(products).status_code == 403
            qinghe_rows = qinghe.get(products).raise_for_status().json()
            muchuan_rows = muchuan.get(products).raise_for_status().json()
            assert len(qinghe_rows) == 2 and len(muchuan_rows) == 1
            product = muchuan_rows[0]
            payload = {"listed":False,"version":product["version"]}
            product_path = products + "/" + product["product_id"]
            assert qinghe.patch(product_path,json=payload).status_code == 404
            assert muchuan.patch(product_path,json=payload).status_code == 204
            assert muchuan.patch(product_path,json=payload).status_code == 409
            subprocess.run([*browser_command,"products"],check=True,cwd=run,
                           env={**browser_env,"CHECK_DOCUMENTS_VITE":os.environ.get("CHECK_DOCUMENTS_VITE",""),
                                "CHECK_LOCAL_DOCUMENTS":"1" if args.documents and not (args.live_shop_rag or args.joint_shop_rag or args.resume_joint_shop_rag) else "0",
                                "STORE_STAFF_PASSWORD":passwords["muchuan-one"]})
            if args.documents:
                verify_shop_documents(staff,lin,zhou,args.live_shop_rag)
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
            assert sql("SELECT COUNT(*) FROM log_llm_call") == "0"
            assert sql("SELECT COUNT(*) FROM refund_staff_form") == "0"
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
            if not args.live_shop_rag and not args.attachments:
                sql("UPDATE order_main SET order_status='WAITING_FOR_DELIVERY' WHERE order_id='MC12010999'")
                sql("UPDATE order_logistics SET logistics_status='STALLED',last_event_at=UTC_TIMESTAMP()-INTERVAL 80 HOUR WHERE order_id='MC12010999'")
                subprocess.run([*browser_command,"refund"],check=True,cwd=run,
                               env={**browser_env,"STORE_PASSWORD":passwords["buyer-zhou"],"STORE_STAFF_PASSWORD":passwords["muchuan-one"]})
                assert sql("SELECT COUNT(*) FROM refund_application WHERE order_id='MC12010999'") == "2"
                assert sql("SELECT COUNT(*) FROM review_notice WHERE order_id='MC12010999'") == "3"
                assert sql("SELECT COUNT(*) FROM review_notice WHERE order_id='MC12010462'") == "2"
                assert sql("SELECT COUNT(*) FROM refund_application WHERE order_id='MC12010999' AND refund_id REGEXP '^RF[0-9]{8}-[0-9A-F]{16}$'") == "2"
            if args.attachments:
                env = {**browser_env,"STORE_ZHOU_PASSWORD":passwords["buyer-zhou"],
                       "STORE_STAFF_PASSWORD":passwords["qinghe-one"],
                       "STORE_OTHER_STAFF_PASSWORD":passwords["muchuan-one"]}
                if args.oss_attachment_env:
                    env["LIVE_ATTACHMENT_SMOKE"] = "1"
                try:
                    subprocess.run([*browser_command,"attachments"],check=True,cwd=run,env=env)
                    records = sql("SELECT attachment_id,object_key FROM media_chat_attachment WHERE state='READY' ORDER BY published_at").splitlines()
                    if args.oss_attachment_env:
                        assert len(records) == 1 and records[0].split("\t")[1].startswith(
                            f"chat-attachments/smoke/{run.name}/")
                    else:
                        assert len(records) == 2
                        assert all((run/"photos"/row.split("\t")[1]).is_file() for row in records)
                        sql("UPDATE media_chat_attachment SET state='DELETE',retry_at=utc_timestamp(6) WHERE attachment_id='"
                            + records[0].split("\t")[0] + "'")
                        wait_until(lambda: sql("SELECT COUNT(*) FROM media_chat_attachment") == "1","过期附件清理",10)
                        assert not (run/"photos"/records[0].split("\t")[1]).exists()
                finally:
                    if args.oss_attachment_env:
                        sql("UPDATE media_chat_attachment SET state='DELETE',retry_at=utc_timestamp(6) WHERE object_key LIKE "
                            + f"'chat-attachments/smoke/{run.name}/%'")
                        wait_until(lambda: sql("SELECT COUNT(*) FROM media_chat_attachment") == "0","独立前缀 OSS 删除回执",30)
                print("两端照片、跨店隔离、重试与清理验收通过。",flush=True)
            if not any(live_modes) and not args.attachments:
                verify_cart(lin, zhou, qinghe, sql, browser_command, browser_env, run)
            print("V33、两名顾客归属、同店换单、Chrome 查询与会话恢复通过。", flush=True)
            if args.serve and not args.live_shop_rag:
                # 给实际预览保留一笔可从头操作的订单，已验收的申请和历史继续可查。
                sql("""SET @demo_order=concat('O',date_format(utc_timestamp()+interval 8 hour,'%Y%m%d'),'-',upper(left(replace(uuid(),'-',''),16)));
                       INSERT INTO order_main(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at)
                       VALUES (@demo_order,'store-customer-a','林间阅读灯（退款演示）',219,'WAITING_FOR_DELIVERY',
                               UTC_TIMESTAMP()-INTERVAL 5 DAY,UTC_TIMESTAMP(),UTC_TIMESTAMP());
                       UPDATE order_main SET shop_id='muchuan',variant='模拟物流停滞',photo_key='lamp',
                              quantity=1,delivery_stop=100 WHERE order_id=@demo_order;
                       INSERT INTO order_logistics(order_id,logistics_status,last_event_at,last_event_summary,updated_at)
                       VALUES (@demo_order,'STALLED',UTC_TIMESTAMP()-INTERVAL 80 HOUR,'模拟包裹停滞超过72小时',UTC_TIMESTAMP());""")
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
        if (target_run / "target.json").exists():
            docker("stop", run_target(target_run)[0])
        if args.flash_live and (run / "budget.sqlite").exists():
            from shop_flash_report import summarize
            summarize(run)
        elif args.flash_pilot and (run / "budget.sqlite").exists():
            from shop_flash_pilot import summarize
            summarize(run)
        elif args.shop_rehearsal and (run / "budget.sqlite").exists():
            from shop_rehearsal_report import generate
            summary = generate(run)
            print("离线报告", run / "report.md", "通过题数", summary["passed"])
            if not summary["complete"]:
                raise RuntimeError("演练未完成，保留部分报告")


if __name__ == "__main__":
    main()
