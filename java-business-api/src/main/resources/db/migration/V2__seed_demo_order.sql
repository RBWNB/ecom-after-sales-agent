INSERT INTO customer_account (customer_id, display_name, status, created_at)
VALUES ('demo-user', '演示用户', 'ACTIVE', UTC_TIMESTAMP(6));

INSERT INTO sales_order (
    order_id, customer_id, item_name, paid_amount, order_status, paid_at, created_at, updated_at
)
VALUES (
    'OD20261015001', 'demo-user', '无线耳机', 199.00, 'WAITING_FOR_DELIVERY',
    '2026-10-10 02:20:00.000000', UTC_TIMESTAMP(6), UTC_TIMESTAMP(6)
);
