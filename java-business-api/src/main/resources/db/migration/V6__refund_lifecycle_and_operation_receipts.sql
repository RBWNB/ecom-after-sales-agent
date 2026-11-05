-- Add the order constraint before other DDL. Existing conflicting PENDING rows
-- must surface as a migration failure rather than being edited or deleted.
ALTER TABLE refund_application
    ADD COLUMN pending_order_id VARCHAR(40)
        GENERATED ALWAYS AS (CASE WHEN application_status = 'PENDING' THEN order_id ELSE NULL END) STORED,
    ADD UNIQUE KEY uk_refund_application_pending_order (pending_order_id);

ALTER TABLE refund_preview
    MODIFY COLUMN amount_snapshot DECIMAL(12, 2) NULL,
    MODIFY COLUMN token_hash CHAR(64) NULL,
    MODIFY COLUMN expires_at DATETIME(6) NULL,
    ADD COLUMN decision_code VARCHAR(40) NULL,
    ADD COLUMN decision_snapshot JSON NULL,
    ADD COLUMN confirmation_snapshot JSON NULL,
    ADD COLUMN terminal_code VARCHAR(40) NULL,
    ADD COLUMN ended_at DATETIME(6) NULL,
    ADD KEY idx_refund_preview_expiry (preview_status, expires_at, preview_id);

CREATE TABLE business_operation_receipt (
    receipt_id CHAR(36) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    operation_type VARCHAR(40) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    result_json JSON NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (receipt_id),
    UNIQUE KEY uk_business_operation_receipt (customer_id, operation_type, idempotency_key),
    CONSTRAINT fk_business_operation_receipt_customer
        FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
