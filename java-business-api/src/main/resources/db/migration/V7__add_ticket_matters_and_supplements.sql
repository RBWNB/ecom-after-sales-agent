CREATE TABLE ticket_matter (
    matter_id CHAR(36) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    agent_thread_id VARCHAR(80) NOT NULL,
    order_id VARCHAR(40) NULL,
    original_goal VARCHAR(500) NOT NULL,
    current_ticket_id VARCHAR(40) NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (matter_id),
    KEY idx_ticket_matter_owner_thread (customer_id, agent_thread_id),
    CONSTRAINT fk_ticket_matter_customer FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id),
    CONSTRAINT fk_ticket_matter_order FOREIGN KEY (order_id) REFERENCES sales_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE service_ticket
    ADD COLUMN matter_id CHAR(36) NULL,
    ADD COLUMN previous_ticket_id VARCHAR(40) NULL,
    ADD COLUMN open_matter_id CHAR(36) GENERATED ALWAYS AS (
        CASE WHEN status IN ('PENDING', 'PROCESSING') THEN matter_id ELSE NULL END
    ) STORED,
    ADD UNIQUE KEY uk_service_ticket_open_matter (open_matter_id),
    ADD CONSTRAINT fk_service_ticket_matter FOREIGN KEY (matter_id) REFERENCES ticket_matter (matter_id),
    ADD CONSTRAINT fk_service_ticket_previous FOREIGN KEY (previous_ticket_id) REFERENCES service_ticket (ticket_id);

CREATE TABLE ticket_supplement (
    supplement_id CHAR(36) NOT NULL,
    ticket_id VARCHAR(40) NOT NULL,
    turn_id VARCHAR(80) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    customer_goal VARCHAR(500) NOT NULL,
    issue_type VARCHAR(32) NOT NULL,
    context_snapshot JSON NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (supplement_id),
    UNIQUE KEY uk_ticket_supplement_operation (ticket_id, idempotency_key),
    KEY idx_ticket_supplement_created (ticket_id, created_at),
    CONSTRAINT fk_ticket_supplement_ticket FOREIGN KEY (ticket_id) REFERENCES service_ticket (ticket_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
