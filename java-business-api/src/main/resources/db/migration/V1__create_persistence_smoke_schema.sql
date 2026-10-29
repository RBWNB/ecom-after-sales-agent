CREATE TABLE customer_account (
    customer_id VARCHAR(64) NOT NULL,
    display_name VARCHAR(120) NOT NULL,
    status VARCHAR(24) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (customer_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE sales_order (
    order_id VARCHAR(40) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    item_name VARCHAR(160) NOT NULL,
    paid_amount DECIMAL(12, 2) NOT NULL,
    order_status VARCHAR(32) NOT NULL,
    paid_at DATETIME(6) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (order_id),
    KEY idx_sales_order_customer_order (customer_id, order_id),
    CONSTRAINT fk_sales_order_customer
        FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE refund_preview (
    preview_id CHAR(36) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    order_id VARCHAR(40) NOT NULL,
    eligible BOOLEAN NOT NULL,
    amount_snapshot DECIMAL(12, 2) NOT NULL,
    rule_version VARCHAR(40) NOT NULL,
    reason VARCHAR(60) NOT NULL,
    notes VARCHAR(200) NOT NULL,
    token_hash CHAR(64) NOT NULL,
    preview_status VARCHAR(24) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    consumed_at DATETIME(6) NULL,
    agent_thread_id VARCHAR(80) NULL,
    PRIMARY KEY (preview_id),
    UNIQUE KEY uk_refund_preview_token_hash (token_hash),
    KEY idx_refund_preview_customer_created (customer_id, created_at),
    CONSTRAINT fk_refund_preview_customer
        FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id),
    CONSTRAINT fk_refund_preview_order
        FOREIGN KEY (order_id) REFERENCES sales_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE refund_application (
    refund_id CHAR(36) NOT NULL,
    preview_id CHAR(36) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    order_id VARCHAR(40) NOT NULL,
    reason VARCHAR(60) NOT NULL,
    notes VARCHAR(200) NOT NULL,
    amount DECIMAL(12, 2) NOT NULL,
    application_status VARCHAR(24) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    agent_thread_id VARCHAR(80) NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (refund_id),
    UNIQUE KEY uk_refund_application_preview (preview_id),
    UNIQUE KEY uk_refund_application_idempotency (idempotency_key),
    KEY idx_refund_application_customer_created (customer_id, created_at),
    CONSTRAINT fk_refund_application_preview
        FOREIGN KEY (preview_id) REFERENCES refund_preview (preview_id),
    CONSTRAINT fk_refund_application_customer
        FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id),
    CONSTRAINT fk_refund_application_order
        FOREIGN KEY (order_id) REFERENCES sales_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE sys_operation_log (
    id CHAR(36) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    operation_type VARCHAR(40) NOT NULL,
    biz_type VARCHAR(32) NOT NULL,
    biz_id VARCHAR(80) NULL,
    result VARCHAR(16) NOT NULL,
    request_id VARCHAR(128) NULL,
    agent_thread_id VARCHAR(80) NULL,
    fail_code VARCHAR(64) NULL,
    fail_reason VARCHAR(300) NULL,
    ip_address VARCHAR(45) NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_sys_operation_type_request (operation_type, request_id),
    KEY idx_sys_operation_customer_created (customer_id, created_at),
    KEY idx_sys_operation_biz (biz_type, biz_id),
    KEY idx_sys_operation_thread (agent_thread_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
