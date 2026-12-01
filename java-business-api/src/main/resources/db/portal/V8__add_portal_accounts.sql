CREATE TABLE portal_account (
    account_id CHAR(36) NOT NULL,
    username VARCHAR(64) NOT NULL,
    display_name VARCHAR(120) NOT NULL,
    password_hash VARCHAR(160) NOT NULL,
    role VARCHAR(24) NOT NULL,
    customer_id VARCHAR(64) NULL,
    enabled BOOLEAN NOT NULL,
    session_generation CHAR(36) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (account_id),
    UNIQUE KEY uk_portal_username (username),
    UNIQUE KEY uk_portal_customer (customer_id),
    CONSTRAINT fk_portal_customer FOREIGN KEY (customer_id) REFERENCES customer_account (customer_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE sys_operation_log ADD COLUMN actor_id CHAR(36) NULL;
