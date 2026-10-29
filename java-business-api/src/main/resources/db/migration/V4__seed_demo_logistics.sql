INSERT INTO order_logistics (
    order_id, carrier_name, tracking_no, logistics_status,
    last_event_at, last_event_summary, updated_at
)
VALUES (
    'OD20261015001', '演示快递', 'DEMO-LOGISTICS-001', 'STALLED',
    UTC_TIMESTAMP(6) - INTERVAL 5 DAY,
    '包裹运输中断，物流轨迹暂无后续更新', UTC_TIMESTAMP(6)
);
