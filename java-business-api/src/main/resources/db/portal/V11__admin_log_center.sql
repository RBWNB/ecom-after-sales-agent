CREATE TABLE sys_login_log (
    id CHAR(36) PRIMARY KEY,
    account_id CHAR(36),
    username VARCHAR(64),
    role VARCHAR(24),
    action VARCHAR(16) NOT NULL,
    result VARCHAR(16) NOT NULL,
    fail_code VARCHAR(64),
    ip_address VARCHAR(45),
    browser VARCHAR(32),
    created_at DATETIME(6) NOT NULL,
    KEY idx_login_time (created_at, id),
    KEY idx_login_user_time (username, created_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE sys_operation_log
    MODIFY customer_id VARCHAR(64) NULL,
    ADD KEY idx_operation_time (created_at, id),
    ADD KEY idx_operation_actor_time (actor_id, created_at, id);

CREATE TABLE agent_run_log (
    id CHAR(36) PRIMARY KEY,
    account_id CHAR(36) NOT NULL,
    username VARCHAR(64) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    kind VARCHAR(24) NOT NULL,
    thread_id VARCHAR(80),
    turn_id CHAR(36),
    task_id VARCHAR(80),
    provider VARCHAR(48),
    status VARCHAR(24) NOT NULL,
    transport VARCHAR(24),
    error_code VARCHAR(64),
    created_at DATETIME(6) NOT NULL,
    started_at DATETIME(6),
    finished_at DATETIME(6),
    duration_ms BIGINT UNSIGNED,
    proxy_ms BIGINT UNSIGNED,
    expected_calls INT UNSIGNED,
    KEY idx_run_time (created_at, id),
    KEY idx_run_user_time (account_id, created_at, id),
    KEY idx_run_thread (thread_id, created_at),
    UNIQUE KEY uk_run_turn (turn_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE ai_llm_call_log ADD KEY idx_call_time (started_at, id);
