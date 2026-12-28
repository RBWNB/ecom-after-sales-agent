-- 售后服务数据库迁移（MySQL 8.4）
-- 业务与持久化演示执行 base 段。启用 Sa-Token 的业务模式还执行 portal 段。
-- Flyway 加载时使用 @migration 和 @end 划分 SQL 正文。段外注释仅供阅读。
-- 已发布段的正文参与 Flyway 校验。后续结构变更应追加新版本段。
-- 表数量：V1–V7 建立 13 张项目表。登录模式 V8–V10 追加 12 张，V11 再追加 2 张。
-- flyway_schema_history：由 Flyway 自动创建，记录迁移版本、脚本名、校验和和执行结果。
-- 登录模式完成 V11 后共有 27 张项目表，加上迁移历史表共 28 张。

-- V1 客户与订单基础
-- 创建客户、订单、退款预检、退款申请和操作审计五张基础表。
-- customer_account：业务客户档案，供订单归属、退款和工单关联。登录凭据由 portal_account 管理。
-- sales_order：订单主记录，保存归属客户、商品、实付金额、订单状态和付款时间。
-- refund_preview：退款预检草稿，保存资格、金额快照及到期和使用状态，供客户确认时复核。
-- refund_application：客户确认后提交的模拟退款申请，保存申请金额、处理状态和幂等依据。
-- sys_operation_log：审计业务操作及结果，关联业务对象、请求、对话和操作账号。
-- @migration base V1__create_persistence_smoke_schema.sql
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
-- @end

-- V2 演示订单种子
-- 建立合成客户和归属订单，供持久化与售后演示使用。
-- @migration base V2__seed_demo_order.sql
INSERT INTO customer_account (customer_id, display_name, status, created_at)
VALUES ('demo-user', '演示用户', 'ACTIVE', UTC_TIMESTAMP(6));

INSERT INTO sales_order (
    order_id, customer_id, item_name, paid_amount, order_status, paid_at, created_at, updated_at
)
VALUES (
    'OD20261015001', 'demo-user', '无线耳机', 199.00, 'WAITING_FOR_DELIVERY',
    '2026-10-10 02:20:00.000000', UTC_TIMESTAMP(6), UTC_TIMESTAMP(6)
);
-- @end

-- V3 物流、工单与模型日志
-- 分开保存当前物流快照、工单与状态历史，以及可按轮次关联的模型调用日志。
-- order_logistics：每笔订单的当前物流快照，包含运单、运输状态及最近一次物流事件。
-- service_ticket：售后工单主记录，保存诉求、优先级、当前状态及发起时的上下文。
-- ticket_status_history：逐次记录工单的状态变化、操作者、原因和时间。
-- ai_llm_call_log：逐次记录模型与向量调用，包含节点、Token 用量、耗时和成功或失败状态。
-- @migration base V3__create_after_sales_business_tables.sql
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
-- @end

-- V4 演示物流种子
-- 给演示订单建立运输中断快照，末次事件时间按迁移时刻的 UTC 回溯。
-- @migration base V4__seed_demo_logistics.sql
INSERT INTO order_logistics (
    order_id, carrier_name, tracking_no, logistics_status,
    last_event_at, last_event_summary, updated_at
)
VALUES (
    'OD20261015001', '演示快递', 'DEMO-LOGISTICS-001', 'STALLED',
    UTC_TIMESTAMP(6) - INTERVAL 5 DAY,
    '包裹运输中断，物流轨迹暂无后续更新', UTC_TIMESTAMP(6)
);
-- @end

-- V5 FAQ 权威来源与同步状态
-- 保存已确认的合成政策正文、内容版本、同步租约与删除标记，向量索引可由权威来源校验。
-- faq_document：FAQ 的权威正文和版本，记录向量同步、重试和删除状态。向量存放在 Chroma。
-- @migration base V5__create_faq_document.sql
CREATE TABLE faq_document (
    faq_id VARCHAR(64) COLLATE utf8mb4_0900_bin NOT NULL,
    maintainer_id VARCHAR(64) NOT NULL,
    create_request_id VARCHAR(128) COLLATE utf8mb4_0900_bin NOT NULL,
    request_hash CHAR(64) COLLATE utf8mb4_0900_bin NOT NULL,
    title VARCHAR(200) NOT NULL,
    category VARCHAR(120) NOT NULL,
    questions TEXT NOT NULL,
    answer TEXT NOT NULL,
    tags VARCHAR(500) NOT NULL,
    source_name VARCHAR(255) NOT NULL,
    source_location VARCHAR(500) NOT NULL,
    source_version VARCHAR(80) NOT NULL,
    content_version INT UNSIGNED NOT NULL,
    content_hash CHAR(64) COLLATE utf8mb4_0900_bin NOT NULL,
    synthetic BOOLEAN NOT NULL,
    confirmed BOOLEAN NOT NULL,
    desired_revision BIGINT UNSIGNED NOT NULL,
    synced_revision BIGINT UNSIGNED NOT NULL,
    index_fingerprint VARCHAR(255) COLLATE utf8mb4_0900_bin NOT NULL,
    sync_state VARCHAR(24) NOT NULL,
    attempts INT UNSIGNED NOT NULL,
    safe_error_code VARCHAR(64) NULL,
    next_retry_at DATETIME(6) NULL,
    lease_token CHAR(36) COLLATE utf8mb4_0900_bin NULL,
    lease_until DATETIME(6) NULL,
    deleted_at DATETIME(6) NULL,
    deleted_by VARCHAR(64) NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (faq_id),
    UNIQUE KEY uk_faq_document_create (maintainer_id, create_request_id),
    KEY idx_faq_document_sync (sync_state, next_retry_at, lease_until),
    KEY idx_faq_document_created (created_at, faq_id),
    CONSTRAINT ck_faq_document_demo CHECK (synthetic = TRUE AND confirmed = TRUE),
    CONSTRAINT ck_faq_document_revision CHECK (desired_revision >= 1 AND synced_revision <= desired_revision),
    CONSTRAINT ck_faq_document_content_version CHECK (content_version = 1),
    CONSTRAINT ck_faq_document_state CHECK (sync_state IN ('PENDING', 'RUNNING', 'RETRY_WAIT', 'READY', 'FAILED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
-- @end

-- V6 退款生命周期与操作回执
-- 限制每订单最多一笔待处理申请，保存预检决策和确认快照，增加幂等业务回执。
-- business_operation_receipt：按客户、操作类型和幂等键保存业务执行结果，供相同请求重试时返回原回执。
-- @migration base V6__refund_lifecycle_and_operation_receipts.sql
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
-- @end

-- V7 工单事项与补充记录
-- 将同一事项、后续工单和原工单补充关联起来，通过数据库约束防止重复未结工单。
-- ticket_matter：归档同一次售后事项的原始诉求和当前工单，供同事项补充或后续开单时关联。
-- ticket_supplement：为已有工单追加一轮补充内容和上下文，保留原始工单记录。
-- @migration base V7__add_ticket_matters_and_supplements.sql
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
-- @end

-- V8 登录账号与操作审计
-- 增加 Sa-Token 客户、坐席、管理员账号，并记录执行操作的登录账号。
-- portal_account：客户、坐席和管理员的登录账号，保存密码散列、角色和启用状态。客户账号可关联业务客户档案。
-- @migration portal V8__add_portal_accounts.sql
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
-- @end

-- V9 人工排队与实时接待
-- 保存接待状态、关联工单、聊天事件和请求幂等号。
-- live_handoff：人工接待主记录，保存关联对话、排队或接待状态、接手坐席及最新事件序号。
-- live_handoff_ticket：建立人工接待与售后工单的关联，一次接待可关联多张工单。
-- live_handoff_event：按接待内序号保存实时消息与业务事件，支持重连补读。
-- live_handoff_request：保存客户发起人工接待的请求号及对应接待，重试时可定位原接待。
-- @migration portal V9__live_handoff.sql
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
-- @end

-- V10 客服退款审核
-- 增加审核及版本、坐席发给顾客的退款表单、审核历史与工单办结记录。把历史申请迁入审核视图。
-- refund_review：退款审核主记录，保存申请来源、当前审核状态、负责坐席和当前版本。
-- refund_review_revision：保留每版退款申请的金额、原因、补充说明及客户确认状态。
-- staff_refund_form：记录坐席发给客户的退款表单及处理状态，跟踪该表单对应的预检或申请。
-- refund_review_preview：把一条预检绑定到退款表单或已有审核记录及其版本，供客户确认时校验归属。
-- refund_review_history：逐次记录退款审核动作、状态变化、审核意见及复核时的事实快照。
-- refund_review_ticket：建立退款审核与相关工单的关联，供查询和工单办结校验。
-- ticket_resolution：保存工单办结时的结论、内部备注、处理人和时间。
-- @migration portal V10__staff_refund_review.sql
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
-- @end

-- V11 管理员日志中心
-- 保存登录审计与 Agent 运行终态、调用关联和代理耗时，并为日志查询追加索引。
-- sys_login_log：记录账号登录和登出审计、操作结果及失败码，供管理员查询。
-- agent_run_log：记录每段 Agent 请求的身份、对话轮次、终态和代理耗时，可关联该轮的模型调用。
-- @migration portal V11__admin_log_center.sql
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
-- @end

-- V12（登录模式）：知识原件、不可变解析版本、派生块和持久任务。旧迁移正文保持原样。
-- 原件只保存服务生成存储键；当前发布指针由 Java 在双索引清单对账后切换。
-- @migration portal V12__create_knowledge_library.sql
CREATE TABLE knowledge_document (
    document_id CHAR(36) PRIMARY KEY,
    scope_id VARCHAR(80) NOT NULL,
    title VARCHAR(200) NOT NULL,
    current_version_id CHAR(36) NULL,
    deleted_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE knowledge_version (
    version_id CHAR(36) PRIMARY KEY,
    document_id CHAR(36) NOT NULL,
    actor_id CHAR(36) NOT NULL,
    request_id VARCHAR(128) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    metadata_json JSON NOT NULL,
    file_key VARCHAR(80) NOT NULL,
    file_hash CHAR(64) NOT NULL,
    file_bytes INT NOT NULL,
    file_format VARCHAR(8) NOT NULL,
    state VARCHAR(32) NOT NULL,
    snapshot_json JSON NULL,
    snapshot_hash CHAR(64) NULL,
    confirmed_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uk_knowledge_request (actor_id,request_id),
    KEY idx_knowledge_document (document_id,created_at,version_id),
    CONSTRAINT fk_knowledge_version_document FOREIGN KEY (document_id) REFERENCES knowledge_document(document_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE knowledge_chunk (
    chunk_id VARCHAR(100) PRIMARY KEY,
    version_id CHAR(36) NOT NULL,
    ordinal INT NOT NULL,
    parent_id VARCHAR(100) NULL,
    text MEDIUMTEXT NOT NULL,
    text_hash CHAR(64) NOT NULL,
    locator_json JSON NOT NULL,
    metadata_json JSON NOT NULL,
    UNIQUE KEY uk_knowledge_chunk_ordinal (version_id,ordinal),
    CONSTRAINT fk_knowledge_chunk_version FOREIGN KEY (version_id) REFERENCES knowledge_version(version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE knowledge_task (
    task_id CHAR(36) PRIMARY KEY,
    version_id CHAR(36) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    state VARCHAR(16) NOT NULL,
    attempts INT NOT NULL DEFAULT 0,
    lease_token CHAR(36) NULL,
    lease_until DATETIME(6) NULL,
    safe_error_code VARCHAR(64) NULL,
    target_fingerprint VARCHAR(512) NULL,
    manifest_hash CHAR(64) NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uk_knowledge_task (version_id,kind),
    KEY idx_knowledge_task_state (kind,state,lease_until),
    CONSTRAINT fk_knowledge_task_version FOREIGN KEY (version_id) REFERENCES knowledge_version(version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
-- @end

-- V13 登录顾客订单目录。归属不明的旧订单保留原记录，店铺和图片仅按明确映射展示。
-- @migration portal V13__store_order_catalog.sql
CREATE TABLE service_shop (
    shop_id VARCHAR(40) NOT NULL PRIMARY KEY,
    display_name VARCHAR(120) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE store_order_detail (
    order_id VARCHAR(40) NOT NULL PRIMARY KEY,
    shop_id VARCHAR(40) NOT NULL,
    variant VARCHAR(120) NOT NULL DEFAULT '',
    photo_key VARCHAR(40) NULL,
    CONSTRAINT fk_store_detail_order FOREIGN KEY (order_id) REFERENCES sales_order(order_id),
    CONSTRAINT fk_store_detail_shop FOREIGN KEY (shop_id) REFERENCES service_shop(shop_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
-- @end

-- @migration portal V14__shop_reception.sql
ALTER TABLE portal_account ADD COLUMN shop_id VARCHAR(40) NULL,
    ADD FOREIGN KEY (shop_id) REFERENCES service_shop(shop_id);
ALTER TABLE live_handoff ADD COLUMN shop_id VARCHAR(40) NULL,
    ADD INDEX idx_shop_waiting(shop_id,status,created_at),
    ADD FOREIGN KEY (shop_id) REFERENCES service_shop(shop_id);
UPDATE live_handoff h JOIN (
    SELECT l.handoff_id, MIN(d.shop_id) shop_id FROM live_handoff_ticket l
    JOIN service_ticket t ON t.ticket_id=l.ticket_id
    LEFT JOIN store_order_detail d ON d.order_id=t.order_id
    GROUP BY l.handoff_id HAVING COUNT(*)=COUNT(d.shop_id) AND COUNT(DISTINCT d.shop_id)=1
) s ON s.handoff_id=h.id SET h.shop_id=s.shop_id;
-- @end

-- @migration portal V15__shop_faq.sql
CREATE TABLE shop_faq (
    faq_id CHAR(36) PRIMARY KEY,
    shop_id VARCHAR(40) NOT NULL,
    question VARCHAR(200) NOT NULL,
    answer TEXT NOT NULL,
    revision INT NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    deleted BOOLEAN NOT NULL DEFAULT false,
    INDEX idx_shop_faq_list(shop_id,updated_at),
    FOREIGN KEY (shop_id) REFERENCES service_shop(shop_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
-- @end

-- @migration portal V16__delivery_address_review.sql
ALTER TABLE store_order_detail ADD COLUMN delivery_stop INT NOT NULL DEFAULT 100;
CREATE TABLE delivery_address_request (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_id VARCHAR(40) NOT NULL,
    previous_stop INT NOT NULL,
    requested_stop INT NOT NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'PENDING',
    reviewer VARCHAR(80),
    reason VARCHAR(300) NOT NULL DEFAULT '',
    created_at DATETIME(6) NOT NULL,
    reviewed_at DATETIME(6),
    FOREIGN KEY (order_id) REFERENCES store_order_detail(order_id),
    INDEX idx_address_order(order_id,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- @end

-- @migration portal V17__storefront_delivery_history.sql
ALTER TABLE delivery_address_request ADD COLUMN thread_id VARCHAR(80) NULL,
    ADD INDEX idx_address_thread(order_id,thread_id,id);

CREATE TABLE storefront_shipment_card (
    order_id VARCHAR(40) NOT NULL,
    thread_id VARCHAR(80) NOT NULL,
    shown_at DATETIME(6) NOT NULL,
    PRIMARY KEY (order_id,thread_id),
    FOREIGN KEY (order_id) REFERENCES store_order_detail(order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- @end

-- @migration portal V18__shop_products.sql
CREATE TABLE shop_product (
    product_id VARCHAR(36) PRIMARY KEY,
    shop_id VARCHAR(40) NOT NULL,
    name VARCHAR(160) NOT NULL,
    variant VARCHAR(120) NOT NULL,
    description VARCHAR(500) NOT NULL,
    photo_key VARCHAR(40),
    price DECIMAL(12,2) NOT NULL,
    listed BOOLEAN NOT NULL DEFAULT true,
    version INT NOT NULL DEFAULT 1,
    updated_at DATETIME(6) NOT NULL,
    CONSTRAINT fk_shop_product_shop FOREIGN KEY (shop_id) REFERENCES service_shop(shop_id),
    INDEX idx_shop_product(shop_id,name,product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

INSERT INTO shop_product(product_id,shop_id,name,variant,description,photo_key,price,updated_at)
SELECT concat('P',date_format(utc_timestamp()+interval 8 hour,'%Y%m%d'),'-',upper(left(replace(uuid(),'-',''),16))),
       s.shop_id,p.name,p.variant,p.description,p.photo,p.price,utc_timestamp(6)
FROM service_shop s JOIN (
    SELECT 'qinghe' AS shop_id, '云听 Air 无线降噪耳机' AS name, '云雾白 · 标准版' AS variant,
           '无线降噪耳机，配充电盒。' AS description, 'earbuds' AS photo, 329.00 AS price
    UNION ALL SELECT 'qinghe','原野 68 无线机械键盘','燕麦色 · 线性轴','68 键紧凑布局，支持无线连接。','keyboard',459.00
    UNION ALL SELECT 'muchuan','林间 LED 阅读台灯','鼠尾草绿 · 可调光','桌面阅读灯，支持亮度调节。','lamp',219.00
) p ON p.shop_id=s.shop_id;
-- @end

-- @migration portal V19__chat_attachments.sql
CREATE TABLE chat_attachment (
    attachment_id VARCHAR(36) PRIMARY KEY,
    customer_id VARCHAR(64) NOT NULL,
    order_id VARCHAR(40) NOT NULL,
    thread_id VARCHAR(80) NOT NULL,
    request_id CHAR(36) NOT NULL,
    request_hash CHAR(64) NOT NULL,
    object_key VARCHAR(100) NOT NULL,
    content_type VARCHAR(32) NOT NULL,
    byte_size INT NOT NULL,
    state VARCHAR(16) NOT NULL,
    retry_at DATETIME(6),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    published_at DATETIME(6),
    UNIQUE KEY uk_attachment_request(customer_id,thread_id,request_id),
    UNIQUE KEY uk_attachment_object(object_key),
    KEY idx_attachment_history(customer_id,thread_id,state,published_at),
    KEY idx_attachment_cleanup(retry_at,state),
    FOREIGN KEY (order_id) REFERENCES sales_order(order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
-- @end

-- V20 商品主图与本人头像。绑定发布和旧图退役由同一事务提交。
-- @migration portal V20__portal_media.sql
CREATE TABLE portal_media (
    asset_id CHAR(36) PRIMARY KEY,
    object_key VARCHAR(160) NOT NULL UNIQUE,
    content_type VARCHAR(32) NOT NULL,
    byte_size INT NOT NULL,
    state ENUM('STAGED','READY','DELETE') NOT NULL,
    retry_at DATETIME(6),
    INDEX idx_portal_media_cleanup(state,retry_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE shop_product ADD COLUMN image_asset_id CHAR(36),
    ADD CONSTRAINT fk_shop_product_image FOREIGN KEY (image_asset_id) REFERENCES portal_media(asset_id);
ALTER TABLE portal_account ADD COLUMN avatar_asset_id CHAR(36),
    ADD CONSTRAINT fk_portal_account_avatar FOREIGN KEY (avatar_asset_id) REFERENCES portal_media(asset_id);
ALTER TABLE store_order_detail ADD COLUMN product_id VARCHAR(36),
    ADD CONSTRAINT fk_store_detail_product FOREIGN KEY (product_id) REFERENCES shop_product(product_id);

-- 逐笔限定已知演示订单，并排除同店同名同规格出现多个候选的情况。
UPDATE store_order_detail d
JOIN sales_order o ON o.order_id=d.order_id
JOIN shop_product p ON p.shop_id=d.shop_id AND p.photo_key=d.photo_key
    AND p.name=o.item_name AND p.variant=d.variant
LEFT JOIN shop_product other ON other.shop_id=p.shop_id AND other.photo_key=p.photo_key
    AND other.name=p.name AND other.variant=p.variant AND other.product_id<>p.product_id
SET d.product_id=p.product_id
WHERE other.product_id IS NULL
    AND ((d.shop_id='qinghe' AND o.customer_id='store-customer-a' AND
           ((d.order_id='QH12050318' AND d.photo_key='earbuds') OR (d.order_id='QH12020826' AND d.photo_key='keyboard')))
         OR (d.shop_id='muchuan' AND d.photo_key='lamp' AND
           ((d.order_id='MC12010462' AND o.customer_id='store-customer-a') OR
            (d.order_id='MC12010999' AND o.customer_id='store-customer-b'))));
-- @end

-- @migration portal V21__customer_cart.sql
ALTER TABLE customer_account
    ADD COLUMN simulated_balance DECIMAL(12,2) NOT NULL DEFAULT 5000.00 CHECK (simulated_balance >= 0),
    ADD COLUMN cart_version BIGINT NOT NULL DEFAULT 0;
ALTER TABLE store_order_detail ADD COLUMN quantity INT NOT NULL DEFAULT 1;
CREATE TABLE customer_cart_item (
    customer_id VARCHAR(64) NOT NULL,
    product_id VARCHAR(36) NOT NULL,
    quantity INT NOT NULL CHECK (quantity BETWEEN 1 AND 99),
    PRIMARY KEY (customer_id, product_id),
    FOREIGN KEY (customer_id) REFERENCES customer_account(customer_id),
    FOREIGN KEY (product_id) REFERENCES shop_product(product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
-- @end

-- 登录模式停写并备份后升级。保留原审核时间和版本，生成键让子表仍然只能引用商城订单或已有审核的申请。
-- @migration portal V22__merge_order_ticket_and_refund_details.sql
ALTER TABLE sales_order
    ADD shop_id VARCHAR(40),
    ADD product_id VARCHAR(36),
    ADD variant VARCHAR(120),
    ADD photo_key VARCHAR(40),
    ADD delivery_stop INT,
    ADD quantity INT,
    ADD store_order_id VARCHAR(40) GENERATED ALWAYS AS (IF(shop_id IS NULL,NULL,order_id)) STORED,
    ADD UNIQUE KEY uk_store_order (store_order_id),
    ADD FOREIGN KEY (shop_id) REFERENCES service_shop(shop_id),
    ADD FOREIGN KEY (product_id) REFERENCES shop_product(product_id),
    ADD CHECK ((shop_id IS NULL AND product_id IS NULL AND variant IS NULL AND photo_key IS NULL
                AND delivery_stop IS NULL AND quantity IS NULL)
            OR (shop_id IS NOT NULL AND variant IS NOT NULL AND delivery_stop IS NOT NULL AND quantity IS NOT NULL));
UPDATE sales_order o JOIN store_order_detail d USING(order_id)
SET o.shop_id=d.shop_id,o.product_id=d.product_id,o.variant=d.variant,o.photo_key=d.photo_key,
    o.delivery_stop=d.delivery_stop,o.quantity=d.quantity;
ALTER TABLE delivery_address_request
    DROP FOREIGN KEY delivery_address_request_ibfk_1,
    ADD FOREIGN KEY (order_id) REFERENCES sales_order(store_order_id);
ALTER TABLE storefront_shipment_card
    DROP FOREIGN KEY storefront_shipment_card_ibfk_1,
    ADD FOREIGN KEY (order_id) REFERENCES sales_order(store_order_id);

ALTER TABLE service_ticket
    ADD resolved_by CHAR(36),
    ADD conclusion VARCHAR(500),
    ADD internal_note VARCHAR(500),
    ADD resolved_at DATETIME(6),
    ADD CHECK ((resolved_at IS NULL AND resolved_by IS NULL AND conclusion IS NULL AND internal_note IS NULL)
            OR (resolved_at IS NOT NULL AND resolved_by IS NOT NULL AND conclusion IS NOT NULL));
UPDATE service_ticket t JOIN ticket_resolution x USING(ticket_id)
SET t.resolved_by=x.actor_id,t.conclusion=x.conclusion,t.internal_note=x.internal_note,t.resolved_at=x.created_at;

ALTER TABLE refund_application
    ADD review_source ENUM('LEGACY','AI','STAFF'),
    ADD review_status ENUM('PENDING_REVIEW','NEEDS_INFO','APPROVED','REJECTED'),
    ADD reviewer_id CHAR(36),
    ADD review_version BIGINT,
    ADD revision BIGINT,
    ADD latest_preview_id CHAR(36),
    ADD customer_message VARCHAR(500),
    ADD review_created_at DATETIME(6),
    ADD review_id CHAR(36) GENERATED ALWAYS AS (IF(review_status IS NULL,NULL,refund_id)) STORED,
    ADD UNIQUE KEY uk_review_id (review_id),
    ADD KEY idx_refund_review_queue (review_status,review_created_at,refund_id),
    ADD FOREIGN KEY (reviewer_id) REFERENCES portal_account(account_id),
    ADD CHECK ((review_status IS NULL AND review_source IS NULL AND review_version IS NULL AND revision IS NULL
                AND review_created_at IS NULL AND reviewer_id IS NULL AND latest_preview_id IS NULL AND customer_message IS NULL)
            OR (review_status IS NOT NULL AND review_source IS NOT NULL AND review_version IS NOT NULL
                AND revision IS NOT NULL AND review_created_at IS NOT NULL));
UPDATE refund_application a JOIN refund_review r USING(refund_id)
SET a.review_source=r.source,a.review_status=r.status,a.reviewer_id=r.reviewer_id,a.review_version=r.version,
    a.revision=r.revision,a.latest_preview_id=r.latest_preview_id,a.customer_message=r.customer_message,
    a.review_created_at=r.created_at;
ALTER TABLE refund_review_revision DROP FOREIGN KEY refund_review_revision_ibfk_1,
    ADD FOREIGN KEY (refund_id) REFERENCES refund_application(review_id);
ALTER TABLE refund_review_history DROP FOREIGN KEY refund_review_history_ibfk_1,
    ADD FOREIGN KEY (refund_id) REFERENCES refund_application(review_id);
ALTER TABLE refund_review_ticket DROP FOREIGN KEY refund_review_ticket_ibfk_1,
    ADD FOREIGN KEY (refund_id) REFERENCES refund_application(review_id);

ALTER TABLE refund_preview
    ADD form_id CHAR(36),
    ADD review_id CHAR(36),
    ADD binding_version BIGINT,
    ADD FOREIGN KEY (form_id) REFERENCES staff_refund_form(form_id),
    ADD FOREIGN KEY (review_id) REFERENCES refund_application(review_id),
    ADD CHECK ((binding_version IS NULL AND form_id IS NULL AND review_id IS NULL)
            OR (binding_version IS NOT NULL AND ((form_id IS NULL) <> (review_id IS NULL))));
UPDATE refund_preview p JOIN refund_review_preview b USING(preview_id)
SET p.form_id=b.form_id,p.review_id=b.refund_id,p.binding_version=b.version;

DROP TABLE refund_review_preview;
DROP TABLE refund_review, ticket_resolution, store_order_detail;
-- @end

-- V23 登录模式统一业务表名及中文表注释。保留 Flyway 管理的历史表和原有索引、约束名称。
-- @migration portal V23__standardize_portal_table_names.sql
RENAME TABLE
    customer_account TO user_customer,
    portal_account TO user_account,
    service_shop TO shop_info,
    customer_cart_item TO shop_cart_item,
    sales_order TO order_main,
    delivery_address_request TO order_address_request,
    storefront_shipment_card TO order_shipment_card,
    staff_refund_form TO refund_staff_form,
    refund_review_revision TO refund_revision,
    refund_review_ticket TO refund_ticket,
    service_ticket TO ticket_main,
    business_operation_receipt TO sys_operation_receipt,
    live_handoff TO handoff_session,
    live_handoff_event TO handoff_event,
    live_handoff_request TO handoff_request,
    live_handoff_ticket TO handoff_ticket,
    faq_document TO faq_global,
    shop_faq TO faq_shop,
    chat_attachment TO media_chat_attachment,
    portal_media TO media_asset,
    sys_login_log TO log_login,
    sys_operation_log TO log_operation,
    agent_run_log TO log_agent_run,
    ai_llm_call_log TO log_llm_call;

ALTER TABLE user_customer COMMENT = '客户业务信息、模拟余额及购物车版本';
ALTER TABLE user_account COMMENT = '登录账号、角色、店铺归属及会话状态';
ALTER TABLE shop_info COMMENT = '店铺基础信息';
ALTER TABLE shop_product COMMENT = '店铺商品、规格及上下架状态';
ALTER TABLE shop_cart_item COMMENT = '客户购物车商品及数量';
ALTER TABLE order_main COMMENT = '订单主体、实付金额及商城商品快照';
ALTER TABLE order_logistics COMMENT = '订单物流状态和最近一次物流事件';
ALTER TABLE order_address_request COMMENT = '订单收货地址变更申请及审核结果';
ALTER TABLE order_shipment_card COMMENT = '订单物流卡片在会话中的展示记录';
ALTER TABLE refund_application COMMENT = '模拟退款申请及当前审核信息';
ALTER TABLE refund_preview COMMENT = '模拟退款资格预检、金额快照及确认状态';
ALTER TABLE refund_staff_form COMMENT = '人工客服发出的模拟退款表单';
ALTER TABLE refund_revision COMMENT = '模拟退款申请历次修订及确认信息';
ALTER TABLE refund_review_history COMMENT = '模拟退款审核操作历史';
ALTER TABLE refund_ticket COMMENT = '模拟退款申请与工单的关联';
ALTER TABLE ticket_main COMMENT = '售后工单主体及办结信息';
ALTER TABLE ticket_matter COMMENT = '工单事项及当前工单关联';
ALTER TABLE ticket_status_history COMMENT = '工单状态变更历史';
ALTER TABLE ticket_supplement COMMENT = '工单补充信息';
ALTER TABLE sys_operation_receipt COMMENT = '业务写入操作回执及幂等校验信息';
ALTER TABLE handoff_session COMMENT = '人工接管会话及坐席分配状态';
ALTER TABLE handoff_event COMMENT = '人工接管会话消息及事件';
ALTER TABLE handoff_request COMMENT = '人工接管请求与会话的幂等映射';
ALTER TABLE handoff_ticket COMMENT = '人工接管会话与工单的关联';
ALTER TABLE faq_global COMMENT = '平台通用常见问题及政策文档';
ALTER TABLE faq_shop COMMENT = '店铺专属常见问题与解答';
ALTER TABLE knowledge_document COMMENT = '知识库文档主体';
ALTER TABLE knowledge_version COMMENT = '知识库文档版本及发布状态';
ALTER TABLE knowledge_chunk COMMENT = '知识文档分块及来源定位';
ALTER TABLE knowledge_task COMMENT = '知识文档解析及索引处理任务';
ALTER TABLE media_chat_attachment COMMENT = '客户聊天附件及发布和清理状态';
ALTER TABLE media_asset COMMENT = '商品图片及用户头像等媒体资源';
ALTER TABLE log_login COMMENT = '账号登录审计日志';
ALTER TABLE log_operation COMMENT = '业务操作及结果审计日志';
ALTER TABLE log_agent_run COMMENT = '智能体工作流运行摘要及耗时';
ALTER TABLE log_llm_call COMMENT = '模型调用及用量日志';
-- @end

-- 只标记本版起实际扣过模拟余额的订单。历史订单缺乏可靠扣款记录，不能按编号推断。
-- @migration portal V24__simulated_fulfillment.sql
ALTER TABLE order_main
    ADD wallet_debit DECIMAL(12,2) NULL COMMENT '结算时扣除的模拟余额',
    ADD wallet_returned_at DATETIME(6) NULL COMMENT '模拟余额退回时间 UTC',
    ADD shipment_due_at DATETIME(6) NULL COMMENT '下一次模拟物流推进时间 UTC',
    ADD INDEX idx_shipment_due (shipment_due_at,order_id),
    ADD CHECK (wallet_debit IS NULL OR wallet_debit > 0),
    ADD CHECK (wallet_returned_at IS NULL OR wallet_debit IS NOT NULL);
-- @end

-- @migration portal V25__login_agent_summary.sql
ALTER TABLE log_login ADD user_agent VARCHAR(96) NULL COMMENT '脱敏客户端摘要，仅浏览器族、平台和设备类别';
-- @end

-- @migration portal V26__logistics_events.sql
CREATE TABLE order_logistics_event (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    order_id VARCHAR(40) NOT NULL,
    event_at DATETIME(6) NOT NULL,
    status VARCHAR(32) NOT NULL,
    summary VARCHAR(500),
    UNIQUE KEY uk_logistics_source(order_id,event_at,status),
    FOREIGN KEY(order_id) REFERENCES order_main(order_id)
) ENGINE=InnoDB;
-- @end
-- @migration portal V27__knowledge_version_controls.sql
ALTER TABLE knowledge_version
    ADD COLUMN stopped BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN qa_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN control_revision INT NOT NULL DEFAULT 0,
    ADD COLUMN index_generation INT NOT NULL DEFAULT 0,
    ADD COLUMN published_at DATETIME(6),
    ADD COLUMN controlled_at DATETIME(6);
UPDATE knowledge_version v JOIN knowledge_task t ON t.version_id=v.version_id
    SET v.published_at=t.updated_at WHERE t.kind='INDEX' AND t.state='READY';
-- @end

-- @migration portal V28__customer_message_read.sql
CREATE TABLE customer_message_read (
    customer_id VARCHAR(64) NOT NULL,
    shop_id VARCHAR(64) NOT NULL,
    source_type ENUM('AI','AGENT') NOT NULL,
    source_id VARCHAR(128) COLLATE utf8mb4_bin NOT NULL,
    read_sequence BIGINT NOT NULL,
    read_at DATETIME(6) NOT NULL,
    PRIMARY KEY(customer_id,source_type,source_id),
    CHECK (read_sequence > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='顾客按消息来源确认的已读进度，不保存消息正文';

-- 首次部署前的人工回复默认已读。之后收到的消息不能在顾客首次登录时被追溯清除。
INSERT INTO customer_message_read(customer_id,shop_id,source_type,source_id,read_sequence,read_at)
SELECT h.customer_id,COALESCE(h.shop_id,''),'AGENT',h.id,MAX(e.seq),UTC_TIMESTAMP(6)
FROM handoff_session h JOIN handoff_event e ON h.id=e.handoff_id
WHERE e.sender_role='AGENT' AND e.event_type='MESSAGE'
GROUP BY h.customer_id,h.shop_id,h.id;
-- @end

-- @migration portal V29__customer_service_assets.sql
CREATE TABLE customer_service_asset (
    order_id VARCHAR(40) NOT NULL,
    kind ENUM('invoice','coupon') NOT NULL,
    serial CHAR(36) NOT NULL UNIQUE,
    issued_at DATETIME(6) NOT NULL,
    expires_at DATETIME(6),
    PRIMARY KEY(order_id,kind),
    FOREIGN KEY(order_id) REFERENCES order_main(order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟个人发票与售后寄件券，按订单和类型幂等';
-- @end

-- @migration portal V30__checkout_assets.sql
CREATE TABLE customer_delivery_point (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    customer_id VARCHAR(64) NOT NULL,
    route_key VARCHAR(40) NOT NULL,
    delivery_stop INT NOT NULL,
    UNIQUE KEY one_point(customer_id,route_key,delivery_stop),
    CHECK (delivery_stop IN (82,91,100)),
    FOREIGN KEY(customer_id) REFERENCES user_customer(customer_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='顾客保存的模拟站点';

-- 按原商城订单尾码的四城映射保留已用站点。
INSERT IGNORE INTO customer_delivery_point(customer_id,route_key,delivery_stop)
SELECT DISTINCT customer_id, IF(wallet_debit IS NULL,order_id,
    ELT(1+MOD(CONV(RIGHT(order_id,1),16,10),4),'QH12050318','QH12020826','MC12010462','MC12010999')),delivery_stop
FROM order_main WHERE shop_id IS NOT NULL AND delivery_stop IN (82,91,100)
AND (wallet_debit IS NOT NULL OR order_id IN ('QH12050318','QH12020826','MC12010462','MC12010999'));

ALTER TABLE customer_service_asset ADD COLUMN redeemed_at DATETIME(6);
ALTER TABLE order_main ADD COLUMN route_key VARCHAR(40),
    ADD COLUMN coupon_serial CHAR(36), ADD COLUMN coupon_discount DECIMAL(12,2) NOT NULL DEFAULT 0;
-- @end

-- @migration portal V31__address_book.sql
ALTER TABLE customer_delivery_point
    MODIFY route_key VARCHAR(40) NULL,
    ADD recipient VARCHAR(40), ADD phone CHAR(11),
    ADD street VARCHAR(160), ADD detail VARCHAR(120),
    ADD lng DECIMAL(10,6), ADD lat DECIMAL(9,6),
    ADD revision INT NOT NULL DEFAULT 1,
    ADD is_default BOOLEAN NOT NULL DEFAULT FALSE,
    ADD default_owner VARCHAR(64) GENERATED ALWAYS AS (IF(is_default,customer_id,NULL)) STORED UNIQUE,
    ADD CHECK ((lng IS NULL) = (lat IS NULL));

-- 将私人地址隔离在履约专表，避免订单、Agent 和审计通用投影携带个人信息。
CREATE TABLE order_destination (
    order_id VARCHAR(40) NOT NULL,
    request_id BIGINT NOT NULL,
    recipient VARCHAR(40) NOT NULL, phone CHAR(11) NOT NULL,
    street VARCHAR(160) NOT NULL, detail VARCHAR(120) NOT NULL,
    lng DECIMAL(10,6), lat DECIMAL(9,6),
    PRIMARY KEY(order_id,request_id),
    FOREIGN KEY(order_id) REFERENCES order_main(order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模拟配送地址快照，零号为当前地址，其他为改址申请';
-- @end

-- @migration portal V32__review_workbench.sql
ALTER TABLE order_address_request ADD review_version BIGINT NOT NULL DEFAULT 1,
    ADD INDEX idx_address_queue(status,reviewer,id);
-- 负申请号保存受理前的履约快照，仅回填仍在等待的申请。
INSERT INTO order_destination(order_id,request_id,recipient,phone,street,detail,lng,lat)
SELECT d.order_id,-r.id,d.recipient,d.phone,d.street,d.detail,d.lng,d.lat
FROM order_destination d JOIN order_address_request r USING(order_id)
WHERE d.request_id=0 AND r.status='PENDING';

CREATE TABLE address_review_history (
    event_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    request_id BIGINT NOT NULL, revision BIGINT NOT NULL,
    action VARCHAR(24) NOT NULL, actor_id VARCHAR(80), opinion VARCHAR(300),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY(request_id) REFERENCES order_address_request(id),
    UNIQUE KEY uk_address_event(request_id,revision)
) ENGINE=InnoDB COMMENT='改址申请领取、释放与处理时间线';
INSERT INTO address_review_history(request_id,revision,action,created_at)
SELECT id,0,'SUBMIT',created_at FROM order_address_request;
INSERT INTO address_review_history(request_id,revision,action,actor_id,opinion,created_at)
SELECT id,1,IF(status='APPROVED','APPROVE','REJECT'),reviewer,reason,reviewed_at
FROM order_address_request WHERE reviewed_at IS NOT NULL;

CREATE TABLE review_notice (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    order_id VARCHAR(40) NOT NULL, thread_id VARCHAR(80) NOT NULL,
    event_key VARCHAR(100) NOT NULL UNIQUE, body VARCHAR(600) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY idx_notice_thread(order_id,thread_id,id)
) ENGINE=InnoDB COMMENT='顾客会话内的审核结果通知';
ALTER TABLE customer_message_read MODIFY source_type ENUM('AI','AGENT','REVIEW') NOT NULL;
-- @end

-- @migration portal V33__customer_case_actions.sql
ALTER TABLE refund_application MODIFY review_status ENUM('PENDING_REVIEW','NEEDS_INFO','APPROVED','REJECTED','CANCELLED');
ALTER TABLE ticket_main ADD service_kind ENUM('repair','exchange'),
    ADD active_service VARCHAR(60) GENERATED ALWAYS AS
      (IF(status IN ('PENDING','PROCESSING'),CONCAT(order_id,':',service_kind),NULL)) STORED,
    ADD UNIQUE KEY uk_active_service(active_service);

CREATE TABLE case_evidence (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    kind ENUM('ticket','refund') NOT NULL,
    case_id VARCHAR(40) NOT NULL,
    note VARCHAR(400) NOT NULL,
    photo VARCHAR(36) UNIQUE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY idx_case_evidence(kind,case_id,id)
) ENGINE=InnoDB COMMENT='顾客追加的售后凭证，保留原申请和确认版本';
-- @end
