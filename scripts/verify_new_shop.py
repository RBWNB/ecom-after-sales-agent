"""新店一体化验收，仅由 verify_customer_orders 的全新离线环境调用。"""
import json
import os
import re
import secrets
import subprocess
from hashlib import sha256
from uuid import uuid4

from run_s6_smoke import ROOT, wait_until

FIXTURE = ROOT / "scripts/fixtures/new-shop"
CART = "/api/customer/cart"
PRODUCTS = "/api/staff/products"
ORDERS = "/api/customer/orders"
REVIEWS = "/api/staff/refund-reviews"
GUIDE = (FIXTURE / "guide.txt").read_text()
CONTROL = "青禾演示商品清洁保养：仅使用蓝色清洁布。"


def publish(actor, shop, text, product=None):
    """只使用本地纯文本、人工元数据和离线索引，逐步等待 Java 确认的发布状态。"""
    path = "/api/staff/knowledge/" + shop
    meta = dict(request_id=str(uuid4()), title="雾岭随行保温杯使用说明" if product else "青禾维护指南",
                category="演示", product_refs=[product] if product else [], material_refs=[],
                aliases=["雾岭杯"] if product else [], synthetic=True)
    row = actor.post(path + "/documents", files={
        "metadata": (None, json.dumps(meta), "application/json"),
        "file": ("guide.txt", text.encode(), "text/plain")}).raise_for_status().json()
    detail = path + "/versions/" + row["version_id"]

    def state(expected):
        info = actor.get(detail).raise_for_status().json()
        assert info["state"] != "FAILED", info.get("safe_error_code")
        return info["state"] == expected

    wait_until(lambda: state("AWAITING_CONFIRMATION"), "解析", 60)
    item = actor.get(detail).raise_for_status().json()
    assert item["metadata"]["product_refs"] == meta["product_refs"]
    actor.post(detail + "/confirm", json={"confirmed": True,
               "snapshot_hash": item["snapshot_hash"]}).raise_for_status()
    wait_until(lambda: state("READY"), "发布", 75)
    return row


def search(actor, order, question):
    return actor.post(f"{ORDERS}/{order}/documents/search", json={"message": question}, timeout=30)


def check_sources(buyer, other, order, product, guide, control):
    """核对商品标识、引文、订单归属，以及同一问法下两个店铺的冲突资料。"""
    for question, expected in [
        ("雾岭随行保温杯商品规格是什么？", "500 mL"), ("雾岭杯清洁保养", "米白色海绵"),
        (product + " 密封圈保养", "阴凉处晾干"), ("这款商品的清洁保养", "米白色海绵"),
    ]:
        cards = search(buyer, order, question).raise_for_status().json()["sources"]
        assert cards and all(c["version_id"] == guide["version_id"] and c["document_id"] == guide["document_id"]
                             and c["synthetic"] and c["quote"] and c["quote"] in GUIDE for c in cards), question
        assert any(expected in c["quote"] for c in cards), question
        print("引用已核对", question, expected, flush=True)
    cards = search(buyer, "QH12050318", "这款商品的清洁保养").raise_for_status().json()["sources"]
    assert cards and all(c["version_id"] == control["version_id"] and "蓝色清洁布" in c["quote"] for c in cards)
    assert search(other, order, "清洁保养").status_code == 404
    assert not search(buyer, order, "天文望远镜轨道周期").raise_for_status().json()["sources"]


def verify_new_shop(run, node, base, web, sql, client, login, admin, admin_password, buyer, other, passwords, evidence_env):
    """用三个独立角色端和两位对照用户，交叉验证页面、HTTP 回执和数据库。"""
    def record(stage, **data):
        with (run / "result.jsonl").open("a") as output:
            print(json.dumps(dict(stage=stage, **data), ensure_ascii=False), file=output)
        print(stage, data, flush=True)

    raw = (FIXTURE / "wuling.png").read_bytes()
    assert sha256(raw).hexdigest() == "333dbbe221f4979d72c6f556d73a09f80cc7cd1d5e963dcd6a4f2c0be1e6c349"
    assert sql("SELECT COUNT(*) FROM shop_info") == "2"
    sql((FIXTURE / "shop.sql").read_text())
    product = sql("SELECT product_id FROM shop_product WHERE shop_id='lanyu'")
    assert re.fullmatch(r"P[0-9]{8}-[0-9A-F]{16}", product)
    assert sql("SELECT COUNT(*) FROM order_main WHERE shop_id='lanyu'") == "0"
    assert all(p["product_id"] != product for p in buyer.get(CART).raise_for_status().json()["products"])
    password, outsider_password = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    admin.post("/api/admin/accounts", json=dict(username="qinghe-one", display_name="青禾对照",
               role="AGENT", shop_id="qinghe", password=outsider_password)).raise_for_status()
    env = {**base, "STORE_WEB": web, "STORE_PASSWORD": passwords["buyer-lin"],
           "S6_PLAYWRIGHT_MODULE": os.environ["S6_PLAYWRIGHT_MODULE"],
           "S6_CHROMIUM_EXECUTABLE": os.environ["S6_CHROMIUM_EXECUTABLE"]}

    def browser(step, *args):
        print("Chrome", step, flush=True)
        settings = {**env, "NEW_SEAT": password, "OTHER_SEAT": outsider_password}
        if step == "setup":
            settings["NEW_ADMIN"] = admin_password
        script = "verify_customer_orders.cjs" if step == "shipping" else "verify_new_shop.cjs"
        subprocess.run([node, str(ROOT / "scripts" / script), step, *args],
                       cwd=run, env=settings, check=True, timeout=100)

    browser("setup")
    staff, outsider = client(), client()
    login(staff, "lanyu-one", password)
    login(outsider, "qinghe-one", outsider_password)
    item, = staff.get(PRODUCTS).raise_for_status().json()
    image = item["image_id"]
    assert item["product_id"] == product and item["listed"] and image and item["version"] == 3
    assert sql(f"SELECT state FROM media_asset WHERE asset_id='{image}'") == "READY"
    assert sql("SELECT COUNT(*) FROM shop_product WHERE shop_id<>'lanyu'") == "3"
    path = PRODUCTS + "/" + product
    assert staff.patch(path, json=dict(listed=False, version=1)).status_code == 409
    assert outsider.patch(path, json=dict(listed=False, version=3)).status_code == 404
    assert outsider.put(path + "/image?version=3", content=raw,
                        headers={"Content-Type": "application/octet-stream"}).status_code == 404
    photo = staff.get(path + "/image?v=" + image).raise_for_status().content
    assert photo and buyer.get("/api/customer/products/" + product + "/image?v=" + image).raise_for_status().content == photo
    record("T01 T02", product=product, image=image)
    guide = publish(staff, "lanyu", GUIDE, product)
    control = publish(outsider, "qinghe", CONTROL)
    docs = "/api/staff/knowledge/lanyu/documents"
    assert outsider.get(docs).status_code == 403
    record("R01", version=guide["version_id"], control=control["version_id"])

    def ledger(label, balance, orders, refunds):
        state = buyer.get(CART).raise_for_status().json()
        assert state["balance"] == balance
        assert sql("SELECT simulated_balance FROM user_customer WHERE customer_id='store-customer-a'") == balance
        assert sql("SELECT COUNT(*) FROM order_main WHERE shop_id='lanyu'") == str(orders)
        assert sql("SELECT COUNT(*) FROM refund_application") == str(refunds)
        if orders:
            assert not any(p["quantity"] for p in state["products"])
        record(label, balance=balance, orders=orders, refunds=refunds)

    browser("add", "-", image)
    cart = buyer.get(CART).raise_for_status().json()
    staff.patch(path, json=dict(listed=False, version=3)).raise_for_status()
    payment = dict(revision=cart["revision"], versions={product: 3})
    assert buyer.post(CART + "/checkout", json=payment).status_code == 409
    assert not any(p["product_id"] == product for p in other.get(CART).raise_for_status().json()["products"])
    ledger("T03", "5000.00", 0, 0)
    staff.patch(path, json=dict(listed=True, version=4)).raise_for_status()

    def buy(step, count, amount):
        browser(step, "-", image)
        row, = [r for r in buyer.get(ORDERS).raise_for_status().json()
                if r["shop_id"] == "lanyu" and r["quantity"] == count]
        order = row["order_id"]
        assert re.fullmatch(r"O[0-9]{8}-[0-9A-F]{16}", order)
        assert row["amount"] == amount and row["image_id"] == image and row["variant"] == "松针绿 · 500 mL"
        assert sql(f"""SELECT COUNT(*) FROM order_main WHERE order_id='{order}' AND customer_id='store-customer-a'
                     AND product_id='{product}' AND paid_amount=wallet_debit AND wallet_debit={amount}""") == "1"
        pic = f"{ORDERS}/{order}/image?v={image}"
        assert buyer.get(pic).raise_for_status().content == photo and other.get(pic).status_code == 404
        assert other.post("/api/agent/sessions", headers={"X-After-Sales-Order": order}).status_code == 404
        record("订单", order=order, amount=amount)
        return order

    def advance(order, target):
        # 只提前调度本单。已自然完成的节点通过事件表核对。
        def arrived():
            return sql(f"SELECT COUNT(*) FROM order_logistics_event WHERE order_id='{order}' AND status='{target}'") == "1"
        if not arrived():
            sql(f"UPDATE order_main SET shipment_due_at=UTC_TIMESTAMP() WHERE order_id='{order}'")
            wait_until(arrived, target, 12)

    a = buy("pay", 1, "129.90")
    ledger("T04", "4870.10", 1, 0)
    shipping = f"{ORDERS}/{a}/shipping/"
    assert buyer.post(shipping + "receive").status_code == 409
    check_sources(buyer, other, a, product, guide, control)
    subprocess.run([str(ROOT / "agent/.venv/bin/python"), str(ROOT / "scripts/verify_shop_evidence.py"),
                    a, guide["version_id"]], cwd=run, env=evidence_env, timeout=60, check=True)
    # 观察同一商品的缺失属性是否仍召回整份短说明，召回不能证明保温时长。
    missing = search(buyer, a, "雾岭随行保温杯的保温时长是多少小时？").raise_for_status().json()["sources"]
    assert all(c["version_id"] == guide["version_id"] and c["quote"] in GUIDE for c in missing)
    record("R02 R03 R04", missing_duration_sources=len(missing))
    assert sql("SELECT COUNT(*) FROM ticket_main") == "0"
    browser("chat", a, image, guide["version_id"])
    assert sql("SELECT COUNT(*) FROM ticket_main") == "1"
    history_headers = {"X-After-Sales-Order": a}
    session, = buyer.get("/api/agent/sessions", headers=history_headers).raise_for_status().json()["items"]
    history_path = "/api/agent/sessions/" + session["thread_id"]

    def historical_quotes():
        messages = buyer.get(history_path, headers=history_headers).raise_for_status().json()["messages"]
        return [c["quote"] for message in messages for c in message.get("citations") or []
                if c.get("version") == guide["version_id"]]

    quotes = historical_quotes()
    assert quotes and all(q in GUIDE for q in quotes)
    record("T05 R05", verified_quotes=len(quotes))
    for stage in ["IN_TRANSIT", "OUT_FOR_DELIVERY", "ARRIVED"]:
        advance(a, stage)
    browser("shipping", a)
    assert buyer.post(shipping + "receive").status_code == 409
    ledger("T06", "4870.10", 1, 0)
    b = buy("second", 2, "259.80")
    assert a != b
    shipping = f"{ORDERS}/{b}/shipping/"
    advance(b, "IN_TRANSIT")
    buyer.post(shipping + "stall").raise_for_status()
    scope = {"X-After-Sales-Order": b}
    thread = buyer.post("/api/agent/sessions", headers=scope).raise_for_status().json()["thread_id"]

    def denied():
        r = buyer.post("/api/agent/chat", headers=scope, timeout=30,
                       json={"thread_id": thread, "message": "帮我退款"}).raise_for_status()
        events = [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]
        assert any(e["type"] == "done" for e in events)
        assert not any(e["type"] == "approval_required" for e in events)

    denied()
    assert sql(f"SELECT decision_code FROM refund_preview WHERE order_id='{b}'") == "STALLED_TOO_SHORT"
    ledger("T07", "4610.30", 2, 0)
    stamp = f"SELECT last_event_at FROM order_logistics WHERE order_id='{b}'"
    before = sql(stamp)
    sql(f"UPDATE order_logistics SET last_event_at=UTC_TIMESTAMP()-INTERVAL 73 HOUR WHERE order_id='{b}' AND logistics_status='STALLED'")
    record("模拟时间 UTC", before=before, after=sql(stamp))
    browser("cancel", b, image)
    assert sql(f"SELECT COUNT(*) FROM refund_preview WHERE order_id='{b}' AND preview_status='CANCELLED'") == "1"
    ledger("取消", "4610.30", 2, 0)
    browser("confirm", b, image)
    assert sql(f"SELECT COUNT(*) FROM refund_preview WHERE order_id='{b}' AND preview_status='CONSUMED' AND amount_snapshot=259.80") == "1"
    assert buyer.post(shipping + "resume").status_code == 409
    ledger("T08", "4610.30", 2, 1)
    review, = staff.get(REVIEWS).raise_for_status().json()
    assert not outsider.get(REVIEWS).raise_for_status().json()
    assert outsider.post(REVIEWS + "/" + review["refund_id"] + "/claim",
                         json=dict(version=review["version"], request_id=str(uuid4()))).status_code == 404
    browser("approve")
    denied()
    assert buyer.post(shipping + "receive").status_code == 409
    assert sql(f"SELECT COUNT(*) FROM refund_application WHERE order_id='{b}' AND amount=259.80 AND review_status='APPROVED'") == "1"
    assert staff.get(REVIEWS + "/" + review["refund_id"]).raise_for_status().json()["status"] == "APPROVED"
    ledger("T09 T10", "4870.10", 2, 1)
    browser("final", b, image)
    assert sql(f"SELECT COUNT(*) FROM order_main WHERE order_id='{a}' AND order_status='DELIVERED' AND wallet_returned_at IS NULL") == "1"
    assert sql(f"SELECT COUNT(*) FROM order_main WHERE order_id='{b}' AND order_status='REFUNDED' AND wallet_returned_at IS NOT NULL AND shipment_due_at IS NULL") == "1"
    assert other.get(CART).raise_for_status().json()["balance"] == "5000.00"
    ledger("T11", "4870.10", 2, 1)
    staff.delete(docs + "/" + guide["document_id"]).raise_for_status()
    assert not search(buyer, a, "雾岭杯清洁保养").raise_for_status().json()["sources"]
    assert historical_quotes() == quotes
    assert sql("SELECT COUNT(*) FROM log_llm_call") == "0"
    record("R06")
