"""专用独立库准备与浏览器演练。由 verify_customer_orders 校验新库后调用。"""
import csv
import json
import os
import secrets
import sqlite3
import subprocess
from contextlib import closing
from uuid import uuid4
from datetime import datetime, timezone

from verify_new_shop import ROOT, FIXTURE, GUIDE, CONTROL, ORDERS, publish

BATCH = FIXTURE.parent / "shop-acceptance"


def rehearse(run, node, base, web, sql, client, login, admin, buyer, passwords, *, pilot=False, live=False):
    with (BATCH / "cases.tsv").open() as src:
        cases = list(csv.DictReader(src, delimiter="\t"))
    if pilot:
        cases = cases[:3]
        assert [c["编号"] for c in cases] == ["R-A01", "R-N01", "R-A02"]
    assert sql("SELECT COUNT(*) FROM shop_info") == "2"
    sql((FIXTURE / "shop.sql").read_text())
    sql("UPDATE shop_product SET listed=1 WHERE shop_id='lanyu'")
    versions = {}
    for shop, title, text in [("lanyu", "岚屿", GUIDE), ("qinghe", "青禾", CONTROL)]:
        pwd = secrets.token_urlsafe(18)
        admin.post("/api/admin/accounts", json=dict(username=shop+"-one", display_name=title+"演练",
                   role="AGENT", shop_id=shop, password=pwd)).raise_for_status()
        actor = client()
        login(actor, shop+"-one", pwd)
        product = sql(f"SELECT product_id FROM shop_product WHERE shop_id='{shop}' ORDER BY price LIMIT 1")
        doc = publish(actor, shop, text, product if shop == "lanyu" else None)
        versions[title] = doc["version_id"]
        manifest = json.loads((run / "index/lexical" / (doc["version_id"] + ".json")).read_text())
        assert manifest["index"]["document_count"] == 1 and len(manifest["index"]["sources"]) == 1
        print("发布", title, flush=True)
    (run / "versions.json").write_text(json.dumps(versions))
    orders = {}
    steps = []
    for case in cases:
        session = case["会话"]
        shop = "lanyu" if case["店铺"] == "岚屿" else "qinghe"
        if session not in orders:
            order = datetime.now(timezone.utc).strftime("O%Y%m%d-") + uuid4().hex[:16].upper()
            orders[session] = order
            qty = 2 if session in {"X07", "X08", "X09", "X10", "X11"} else 1
            sql(f"""INSERT INTO order_main(order_id,customer_id,item_name,paid_amount,order_status,paid_at,
                    created_at,updated_at,shop_id,product_id,variant,photo_key,quantity,delivery_stop)
                    SELECT '{order}','store-customer-a',name,price*{qty},'DELIVERED',UTC_TIMESTAMP(),
                    UTC_TIMESTAMP(),UTC_TIMESTAMP(),shop_id,product_id,variant,photo_key,{qty},100
                    FROM shop_product WHERE shop_id='{shop}' ORDER BY price LIMIT 1;
                    INSERT INTO order_logistics(order_id,logistics_status,last_event_at,last_event_summary,updated_at)
                    VALUES('{order}','DELIVERED',UTC_TIMESTAMP(),'模拟包裹已签收',UTC_TIMESTAMP());""")
        steps.append(dict(order=orders[session], text=case["顾客原话"], shop=shop))
    rows = buyer.get(ORDERS).raise_for_status().json()
    assert len(set(orders.values())) == (3 if pilot else 30)
    for step in steps:
        row, = [r for r in rows if r["order_id"] == step["order"]]
        assert row["shop_id"] == step["shop"]
        assert row["quantity"] == (2 if step["order"] in {orders.get("X"+str(x).zfill(2)) for x in range(7, 12)} else 1)
        if step["shop"] == "lanyu":
            assert row["variant"] == "松针绿 · 500 mL" and float(row["amount"]) == 129.9 * row["quantity"]
    (run / "steps.json").write_text(json.dumps(steps, ensure_ascii=False))
    run_browser(run, node, base, web, sql, passwords, pilot=pilot, live=live)


def run_browser(run, node, base, web, sql, passwords, *, pilot=False, live=False, continuation=False):
    def audit():
        return sql("""SELECT (SELECT COUNT(*) FROM refund_application),(SELECT COUNT(*) FROM ticket_main),
                   (SELECT COUNT(*) FROM refund_preview),(SELECT COUNT(*) FROM handoff_session),
                   (SELECT COUNT(*) FROM order_address_request),(SELECT COUNT(*) FROM order_main),(SELECT simulated_balance FROM user_customer
                   WHERE customer_id='store-customer-a')""")
    before = audit()
    env = {**base, "STORE_WEB": web, "STORE_PASSWORD": passwords["buyer-lin"],
           "S6_PLAYWRIGHT_MODULE": os.environ["S6_PLAYWRIGHT_MODULE"],
           "S6_CHROMIUM_EXECUTABLE": os.environ["S6_CHROMIUM_EXECUTABLE"]}
    if pilot:
        env["FLASH_PILOT"] = "1"
    if live:
        env["FLASH_LIVE"] = "1"
        (run / "source-texts.json").write_text(json.dumps({"lanyu": GUIDE, "qinghe": CONTROL}))
    if continuation:
        env["FLASH_OFFSET"] = str(json.loads((run / "parent.json").read_text())["offset"])
    subprocess.run([node, str(ROOT / "scripts/shop_rehearsal.cjs")], env=env, cwd=run, check=True, timeout=1800 if live else 600)
    assert audit() == before
    with closing(sqlite3.connect(run / "budget.sqlite")) as db:
        count, settled = db.execute("SELECT count(*),sum(settled) FROM dispatch").fetchone()
        assert count == settled == int(sql("SELECT COUNT(*) FROM log_llm_call"))
        assert db.execute("SELECT stop FROM batch").fetchone() == (None,)
    (run / "audit.json").write_text(json.dumps(dict(count=count, unchanged=True)))
