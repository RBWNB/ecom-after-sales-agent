-- 仅由独立演示启动器在新库执行，测试账号随后绑定到这两名顾客。
START TRANSACTION;
INSERT INTO customer_account(customer_id,display_name,status,created_at) VALUES
('store-customer-a','小林','ACTIVE',UTC_TIMESTAMP()),('store-customer-b','小周','ACTIVE',UTC_TIMESTAMP());
INSERT INTO service_shop(shop_id,display_name) VALUES ('qinghe','青禾数码'),('muchuan','木川家居');
INSERT INTO sales_order(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at) VALUES
('QH12050318','store-customer-a','云听 Air 无线降噪耳机',329,'DELIVERED','2026-12-05',UTC_TIMESTAMP(),UTC_TIMESTAMP()),
('QH12020826','store-customer-a','原野 68 无线机械键盘',459,'DELIVERED','2026-12-02',UTC_TIMESTAMP(),UTC_TIMESTAMP()),
('MC12010462','store-customer-a','林间 LED 阅读台灯',219,'WAITING_FOR_DELIVERY','2026-12-01',UTC_TIMESTAMP(),UTC_TIMESTAMP()),
('MC12010999','store-customer-b','林间 LED 阅读台灯',219,'DELIVERED','2026-12-01',UTC_TIMESTAMP(),UTC_TIMESTAMP());
INSERT INTO order_logistics(order_id,logistics_status,last_event_at,last_event_summary,updated_at)
SELECT order_id, IF(order_status='DELIVERED','DELIVERED','IN_TRANSIT'), UTC_TIMESTAMP(),
       IF(order_status='DELIVERED','模拟包裹已签收','模拟包裹运输中'), UTC_TIMESTAMP()
FROM sales_order WHERE customer_id IN ('store-customer-a','store-customer-b');
INSERT INTO shop_product(product_id,shop_id,name,variant,description,photo_key,price,updated_at)
SELECT concat('P',date_format(utc_timestamp()+interval 8 hour,'%Y%m%d'),'-',upper(left(replace(uuid(),'-',''),16))),
       s.shop_id,p.name,p.variant,p.description,p.photo,p.price,utc_timestamp(6)
FROM service_shop s JOIN (
    SELECT 'qinghe' AS shop_id, '云听 Air 无线降噪耳机' AS name, '云雾白 · 标准版' AS variant,
           '无线降噪耳机，配充电盒。' AS description, 'earbuds' AS photo, 329.00 AS price
    UNION ALL SELECT 'qinghe','原野 68 无线机械键盘','燕麦色 · 线性轴','68 键紧凑布局，支持无线连接。','keyboard',459.00
    UNION ALL SELECT 'muchuan','林间 LED 阅读台灯','鼠尾草绿 · 可调光','桌面阅读灯，支持亮度调节。','lamp',219.00
) p ON p.shop_id=s.shop_id;
UPDATE sales_order o JOIN (
    SELECT 'QH12050318' AS order_id, 'qinghe' AS shop_id, 'earbuds' AS photo_key
    UNION ALL SELECT 'QH12020826','qinghe','keyboard'
    UNION ALL SELECT 'MC12010462','muchuan','lamp'
    UNION ALL SELECT 'MC12010999','muchuan','lamp'
) f ON f.order_id=o.order_id
JOIN shop_product p ON p.shop_id=f.shop_id AND p.photo_key=f.photo_key
SET o.shop_id=p.shop_id,o.variant=p.variant,o.photo_key=p.photo_key,o.product_id=p.product_id,
    o.quantity=1,o.delivery_stop=100;
COMMIT;
