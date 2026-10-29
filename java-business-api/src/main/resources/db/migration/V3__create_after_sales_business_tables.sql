CREATE TABLE order_logistics (
    order_id VARCHAR(40) NOT NULL,
    carrier_name VARCHAR(80) NULL,
    tracking_no VARCHAR(80) NULL,
    logistics_status VARCHAR(32) NOT NULL,
    last_event_at DATETIME(6) NULL,
    last_event_summary VARCHAR(300) NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (order_id),
    CONSTRAINT fk_order_logistics_order
        FOREIGN KEY (order_id) REFERENCES sales_order (order_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE service_ticket (
    ticket_id VARCHAR(40) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    order_id VARCHAR(40) NULL,
    issue_type VARCHAR(32) NOT NULL,
    priority VARCHAR(16) NOT NULL,
    status VARCHAR(24) NOT NULL,
    customer_goal VARCHAR(500) NOT NULL,
    context_snapshot JSON NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    agent_thread_id VARCHAR(80) NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (ticket_id),
    UNIQUE KEY uk_service_ticket_customer_request (customer_id, idempotency_key),
    KEY idx_service_ticket_status_created (status, created_at),
    KEY idx_service_ticket_customer_created (customer_id, created_at),
    KEY idx_service_ticket_thread (agent_thread_id),
    KEY idx_service_ticket_order (order_id),
    CONSTRAINT fk_service_ticket_customer
        FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id) ON DELETE RESTRICT,
    CONSTRAINT fk_service_ticket_order
        FOREIGN KEY (order_id) REFERENCES sales_order (order_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE ticket_status_history (
    history_id CHAR(36) NOT NULL,
    ticket_id VARCHAR(40) NOT NULL,
    from_status VARCHAR(24) NULL,
    to_status VARCHAR(24) NOT NULL,
    actor_type VARCHAR(24) NOT NULL,
    actor_id VARCHAR(64) NULL,
    remark VARCHAR(300) NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (history_id),
    KEY idx_ticket_status_history_ticket_created (ticket_id, created_at),
    CONSTRAINT fk_ticket_status_history_ticket
        FOREIGN KEY (ticket_id) REFERENCES service_ticket (ticket_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE ai_llm_call_log (
    id CHAR(36) NOT NULL,
    call_id CHAR(36) NOT NULL,
    agent_thread_id VARCHAR(80) NULL,
    turn_id CHAR(36) NULL,
    node_name VARCHAR(64) NULL,
    provider VARCHAR(48) NOT NULL,
    model_name VARCHAR(100) NOT NULL,
    call_type VARCHAR(32) NOT NULL,
    input_tokens BIGINT UNSIGNED NULL,
    output_tokens BIGINT UNSIGNED NULL,
    duration_ms INT UNSIGNED NOT NULL,
    status VARCHAR(16) NOT NULL,
    error_code VARCHAR(64) NULL,
    error_message VARCHAR(500) NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_ai_llm_call_id (call_id),
    KEY idx_ai_llm_call_turn (turn_id),
    KEY idx_ai_llm_call_thread_started (agent_thread_id, started_at),
    KEY idx_ai_llm_call_model_started (model_name, started_at),
    KEY idx_ai_llm_call_status_started (status, started_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
