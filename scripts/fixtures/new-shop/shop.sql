-- 只在新店验收的独立库加载。订单、主图和退款由实际业务流程生成。
START TRANSACTION;
INSERT INTO shop_info(shop_id,display_name) VALUES ('lanyu','岚屿户外');
INSERT INTO shop_product(product_id,shop_id,name,variant,description,price,listed,updated_at)
VALUES (concat('P',date_format(utc_timestamp()+interval 8 hour,'%Y%m%d'),'-',upper(left(replace(uuid(),'-',''),16))),
        'lanyu','雾岭随行保温杯','松针绿 · 500 mL','双层不锈钢杯身，旋盖带提环，适合日常通勤。',129.90,false,utc_timestamp(6));
COMMIT;
