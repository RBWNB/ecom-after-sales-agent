ALTER TABLE refund_application
    DROP INDEX uk_refund_application_pending_order,
    MODIFY pending_order_id VARCHAR(40) GENERATED ALWAYS AS
        (CASE WHEN application_status IN ('PENDING','APPROVED') THEN order_id ELSE NULL END) STORED,
    ADD UNIQUE KEY uk_refund_application_pending_order (pending_order_id),
    ADD KEY idx_refund_order_status_time (order_id,application_status,updated_at);

CREATE TABLE refund_review (
    refund_id CHAR(36) PRIMARY KEY,
    source ENUM('LEGACY','AI','STAFF') NOT NULL,
    status ENUM('PENDING_REVIEW','NEEDS_INFO','APPROVED','REJECTED') NOT NULL,
    reviewer_id CHAR(36) NULL,
    version BIGINT NOT NULL DEFAULT 1,
    revision BIGINT NOT NULL DEFAULT 1,
    latest_preview_id CHAR(36) NULL,
    customer_message VARCHAR(500) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY (refund_id) REFERENCES refund_application(refund_id),
    FOREIGN KEY (reviewer_id) REFERENCES portal_account(account_id),
    KEY idx_refund_review_queue (status,created_at,refund_id)
) ENGINE=InnoDB;

CREATE TABLE refund_review_revision (
    refund_id CHAR(36) NOT NULL,
    revision BIGINT NOT NULL,
    preview_id CHAR(36) NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    reason VARCHAR(60) NOT NULL,
    notes VARCHAR(200) NOT NULL,
    confirmed BOOLEAN NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (refund_id,revision),
    FOREIGN KEY (refund_id) REFERENCES refund_review(refund_id),
    FOREIGN KEY (preview_id) REFERENCES refund_preview(preview_id)
) ENGINE=InnoDB;

INSERT INTO refund_review (refund_id,source,status,customer_message,created_at)
SELECT a.refund_id,'LEGACY',
    IF(p.preview_status='CONSUMED' AND p.confirmation_snapshot IS NOT NULL,'PENDING_REVIEW','NEEDS_INFO'),
    IF(p.preview_status='CONSUMED' AND p.confirmation_snapshot IS NOT NULL,NULL,'请重新确认这笔历史模拟退款申请。'),
    a.created_at
FROM refund_application a JOIN refund_preview p ON p.preview_id=a.preview_id
WHERE a.application_status='PENDING';

INSERT INTO refund_review_revision
SELECT a.refund_id,1,a.preview_id,a.amount,a.reason,COALESCE(a.notes,''),r.status='PENDING_REVIEW',a.created_at
FROM refund_application a JOIN refund_review r ON r.refund_id=a.refund_id;

CREATE TABLE staff_refund_form (
    form_id CHAR(36) PRIMARY KEY,
    handoff_id CHAR(36) NOT NULL,
    customer_id VARCHAR(64) NOT NULL,
    order_id VARCHAR(40) NOT NULL,
    thread_id VARCHAR(80) NOT NULL,
    sender_id CHAR(36) NOT NULL,
    status ENUM('OPEN','SUBMITTED','CANCELLED') NOT NULL DEFAULT 'OPEN',
    version BIGINT NOT NULL DEFAULT 1,
    latest_preview_id CHAR(36) NULL,
    refund_id CHAR(36) NULL,
    active_order_id VARCHAR(40) GENERATED ALWAYS AS (IF(status='OPEN',order_id,NULL)) STORED,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uk_staff_form_active (active_order_id),
    KEY idx_staff_form_thread (customer_id,thread_id,status),
    FOREIGN KEY (order_id) REFERENCES sales_order(order_id),
    FOREIGN KEY (refund_id) REFERENCES refund_application(refund_id)
) ENGINE=InnoDB;

CREATE TABLE refund_review_preview (
    preview_id CHAR(36) PRIMARY KEY,
    form_id CHAR(36) NULL,
    refund_id CHAR(36) NULL,
    version BIGINT NOT NULL,
    FOREIGN KEY (preview_id) REFERENCES refund_preview(preview_id),
    FOREIGN KEY (form_id) REFERENCES staff_refund_form(form_id),
    FOREIGN KEY (refund_id) REFERENCES refund_review(refund_id),
    CHECK ((form_id IS NULL) <> (refund_id IS NULL))
) ENGINE=InnoDB;

CREATE TABLE refund_review_history (
    event_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    refund_id CHAR(36) NOT NULL,
    revision BIGINT NOT NULL,
    actor_id CHAR(36) NULL,
    action VARCHAR(24) NOT NULL,
    from_status VARCHAR(24) NULL,
    to_status VARCHAR(24) NOT NULL,
    opinion VARCHAR(500) NULL,
    check_snapshot JSON NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY idx_refund_history (refund_id,event_id),
    FOREIGN KEY (refund_id) REFERENCES refund_review(refund_id)
) ENGINE=InnoDB;

CREATE TABLE refund_review_ticket (
    refund_id CHAR(36) NOT NULL,
    ticket_id VARCHAR(40) NOT NULL,
    PRIMARY KEY (refund_id,ticket_id),
    KEY idx_review_ticket (ticket_id,refund_id),
    FOREIGN KEY (refund_id) REFERENCES refund_review(refund_id),
    FOREIGN KEY (ticket_id) REFERENCES service_ticket(ticket_id)
) ENGINE=InnoDB;

CREATE TABLE ticket_resolution (
    ticket_id VARCHAR(40) PRIMARY KEY,
    actor_id CHAR(36) NOT NULL,
    conclusion VARCHAR(500) NOT NULL,
    internal_note VARCHAR(500) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY (ticket_id) REFERENCES service_ticket(ticket_id)
) ENGINE=InnoDB;

ALTER TABLE live_handoff_event
    ADD COLUMN event_type VARCHAR(24) NOT NULL DEFAULT 'MESSAGE',
    ADD COLUMN resource_id CHAR(36) NULL;
