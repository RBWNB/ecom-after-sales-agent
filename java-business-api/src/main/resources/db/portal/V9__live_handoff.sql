CREATE TABLE live_handoff (
    id CHAR(36) PRIMARY KEY,
    customer_id VARCHAR(64) NOT NULL,
    thread_id VARCHAR(80) NOT NULL,
    status ENUM('WAITING','ACTIVE','CANCELLED','ENDED') NOT NULL,
    operator_id CHAR(36) NULL,
    active_thread VARCHAR(80) GENERATED ALWAYS AS
        (CASE WHEN status IN ('WAITING','ACTIVE') THEN thread_id ELSE NULL END) STORED,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    last_seq BIGINT NOT NULL DEFAULT 0,
    UNIQUE KEY uk_handoff_active(customer_id,active_thread),
    KEY idx_handoff_queue(status,created_at),
    KEY idx_handoff_history(customer_id,thread_id,created_at),
    FOREIGN KEY(customer_id) REFERENCES customer_account(customer_id),
    FOREIGN KEY(operator_id) REFERENCES portal_account(account_id)
) ENGINE=InnoDB;

CREATE TABLE live_handoff_ticket (
    handoff_id CHAR(36) NOT NULL,
    ticket_id VARCHAR(40) NOT NULL,
    PRIMARY KEY(handoff_id,ticket_id),
    FOREIGN KEY(handoff_id) REFERENCES live_handoff(id),
    FOREIGN KEY(ticket_id) REFERENCES service_ticket(ticket_id)
) ENGINE=InnoDB;

CREATE TABLE live_handoff_event (
    event_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    handoff_id CHAR(36) NOT NULL,
    seq BIGINT NOT NULL,
    sender_role VARCHAR(16) NOT NULL,
    sender_id VARCHAR(64) NOT NULL,
    sender_name VARCHAR(120) NOT NULL,
    client_id CHAR(36) NULL,
    content VARCHAR(2000) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uk_handoff_event(handoff_id,seq),
    UNIQUE KEY uk_handoff_send(handoff_id,sender_role,sender_id,client_id),
    FOREIGN KEY(handoff_id) REFERENCES live_handoff(id)
) ENGINE=InnoDB;

CREATE TABLE live_handoff_request (
    customer_id VARCHAR(64) NOT NULL,
    request_id CHAR(36) NOT NULL,
    thread_id VARCHAR(80) NOT NULL,
    handoff_id CHAR(36) NOT NULL,
    PRIMARY KEY(customer_id,request_id),
    FOREIGN KEY(handoff_id) REFERENCES live_handoff(id)
) ENGINE=InnoDB;
