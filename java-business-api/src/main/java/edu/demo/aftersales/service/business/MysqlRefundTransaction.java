package edu.demo.aftersales.service.business;

import java.time.Clock;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Map;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.OrderLogistics;
import edu.demo.aftersales.entity.RefundApplication;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.entity.SysOperationLog;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.RefundApplicationMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import edu.demo.aftersales.service.RefundCommand;
import edu.demo.aftersales.service.RefundPolicy;
import edu.demo.aftersales.service.RefundPolicy.Decision;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 在短事务中锁定并复验退款事实，原子保存预检终态、申请、确定回执及业务审计。
 */
@Service
@Profile("business-mysql")
public class MysqlRefundTransaction {
    static final String SUBMIT = "SUBMIT_REFUND";
    static final String CANCEL = "CANCEL_REFUND_PREVIEW";
    private static final String EXPIRE = "EXPIRE_REFUND_PREVIEW";
    private static final String INVALIDATE = "INVALIDATE_REFUND_PREVIEW";
    private final RefundPreviewMapper previewMapper;
    private final RefundApplicationMapper applicationMapper;
    private final SalesOrderMapper orderMapper;
    private final OrderLogisticsMapper logisticsMapper;
    private final SysOperationLogMapper auditMapper;
    private final OperationReceipts receipts;
    private final ObjectMapper json;
    private final Clock clock;

    @Autowired
    public MysqlRefundTransaction(RefundPreviewMapper previewMapper, RefundApplicationMapper applicationMapper,
                                  SalesOrderMapper orderMapper, OrderLogisticsMapper logisticsMapper,
                                  SysOperationLogMapper auditMapper, OperationReceipts receipts, ObjectMapper json) {
        this(previewMapper, applicationMapper, orderMapper, logisticsMapper, auditMapper, receipts, json,
                Clock.systemUTC());
    }

    MysqlRefundTransaction(RefundPreviewMapper previewMapper, RefundApplicationMapper applicationMapper,
                           SalesOrderMapper orderMapper, OrderLogisticsMapper logisticsMapper,
                           SysOperationLogMapper auditMapper, OperationReceipts receipts, ObjectMapper json,
                           Clock clock) {
        this.previewMapper = previewMapper;
        this.applicationMapper = applicationMapper;
        this.orderMapper = orderMapper;
        this.logisticsMapper = logisticsMapper;
        this.auditMapper = auditMapper;
        this.receipts = receipts;
        this.json = json;
        this.clock = clock;
    }

    @Transactional
    public Map<String, Object> preview(String customer, String orderId, String reason, String notes,
                                       String threadId, String operationId) {
        SalesOrder order = lockOrder(customer, orderId);
        OrderLogistics logistics = logisticsMapper.selectByOrderIdForUpdate(orderId);
        LocalDateTime now = now();
        Decision decision = RefundPolicy.assess(order, logistics, now);
        if (decision == Decision.FACTS_UNAVAILABLE) {
            return RefundPolicy.rejected("UNAVAILABLE", decision.name(), decision.message());
        }
        RefundApplication existing = decision == Decision.ELIGIBLE
                ? applicationMapper.selectPendingOrderForUpdate(orderId) : null;
        if (existing != null) decision = Decision.ALREADY_HAS_PENDING;

        RefundPreview preview = new RefundPreview();
        preview.previewId = UUID.randomUUID().toString();
        preview.customerId = customer;
        preview.orderId = orderId;
        preview.eligible = decision == Decision.ELIGIBLE;
        preview.amountSnapshot = order.paidAmount;
        preview.ruleVersion = RefundPolicy.RULE_VERSION;
        preview.reason = reason;
        preview.notes = notes;
        preview.previewStatus = preview.eligible ? "ELIGIBLE" : "INELIGIBLE";
        preview.decisionCode = decision.name();
        preview.decisionSnapshot = snapshot(order, logistics, now, decision);
        preview.createdAt = now;
        preview.agentThreadId = threadId;
        String token = null;
        if (preview.eligible) {
            token = RefundCommand.createToken();
            preview.tokenHash = RefundCommand.sha256(token);
            preview.expiresAt = now.plus(RefundPolicy.PREVIEW_TTL);
        } else {
            preview.endedAt = now;
        }
        previewMapper.insert(preview);
        audit(preview, "PREVIEW_REFUND", "REFUND_PREVIEW", preview.previewId,
                operationId == null ? preview.previewId : operationId,
                preview.eligible ? "SUCCESS" : "INELIGIBLE", decision.name(), now);
        return RefundPolicy.previewResult(preview, order, decision, token, existing);
    }

    /** 快速重放在新事务之外读取。事务内取得预检锁后再读，以处理同时到达的请求。 */
    public Map<String, Object> replay(String customer, String operation, RefundCommand command) {
        Map<String, Object> prior = receipts.find(customer, operation, command.key(), command.receiptHash());
        if (!SUBMIT.equals(operation)) return prior;
        if (prior != null) {
            RefundApplication application = applicationMapper.selectById((String) prior.get("refund_id"));
            if (application == null || !customer.equals(application.customerId)
                    || !command.orderId().equals(application.orderId)) {
                throw new IllegalStateException("退款回执关联不可核验");
            }
            return RefundPolicy.refundResult(application, (String) prior.get("result_kind"));
        }
        RefundApplication legacy = applicationMapper.selectByIdempotencyKey(command.key());
        if (legacy == null) return null;
        if (!customer.equals(legacy.customerId) || !command.orderId().equals(legacy.orderId)
                || !command.legacyHash().equals(legacy.requestHash)) {
            throw new IllegalStateException("同一幂等键不能用于不同的退款内容");
        }
        return RefundPolicy.refundResult(legacy, "created");
    }

    @Transactional
    public Map<String, Object> submit(String customer, RefundCommand command) {
        RefundPreview preview = lockPreview(customer, command);
        Map<String, Object> prior = replay(customer, SUBMIT, command);
        if (prior != null) return prior;
        LocalDateTime now = now();
        Map<String, Object> unavailable = checkPreview(preview, now);
        if (unavailable != null) return unavailable;

        SalesOrder order = lockOrder(customer, preview.orderId);
        OrderLogistics logistics = logisticsMapper.selectByOrderIdForUpdate(preview.orderId);
        now = now();
        // 等待其他事务释放订单锁也计入短期凭据的有效期。
        unavailable = checkPreview(preview, now);
        if (unavailable != null) return unavailable;
        Decision decision = RefundPolicy.recheck(preview, order, logistics, now);
        if (decision == Decision.FACTS_UNAVAILABLE) {
            return RefundPolicy.rejected("ELIGIBLE", decision.name(), decision.message());
        }
        String confirmation = snapshot(order, logistics, now, decision);
        if (decision != Decision.ELIGIBLE) {
            terminate(preview, "INVALIDATED", decision.name(), INVALIDATE, preview.previewId, now, confirmation);
            // 返回领域拒绝让事务先提交，控制器在事务结束后映射 HTTP 409。
            return RefundPolicy.rejected(preview.previewStatus, decision.name(), decision.message());
        }

        RefundApplication pending = applicationMapper.selectPendingOrderForUpdate(preview.orderId);
        if (pending != null) {
            // 已有申请分支保留本次复验事实，预检仍未消费。事实不写入公开回执。
            receipts.save(customer, SUBMIT, command.key(), command.receiptHash(),
                    Map.of("refund_id", pending.refundId, "result_kind", "already_exists",
                            "confirmation_snapshot", RefundPolicy.snapshot(order, logistics, now, decision)));
            audit(preview, "REFUND_ALREADY_EXISTS", "REFUND_APPLICATION", pending.refundId,
                    command.key(), "SUCCESS", "ALREADY_HAS_PENDING", now);
            return RefundPolicy.refundResult(pending, "already_exists");
        }

        RefundApplication application = new RefundApplication();
        application.refundId = UUID.randomUUID().toString();
        application.previewId = preview.previewId;
        application.customerId = customer;
        application.orderId = order.orderId;
        application.reason = command.reason();
        application.notes = command.notes();
        application.amount = order.paidAmount;
        application.applicationStatus = "PENDING";
        application.idempotencyKey = command.key();
        application.requestHash = command.legacyHash();
        application.agentThreadId = preview.agentThreadId;
        application.createdAt = now;
        application.updatedAt = now;
        applicationMapper.insert(application);
        if (previewMapper.consumeCheckedPreview(preview.previewId, now, confirmation) != 1) {
            throw new IllegalStateException("退款预检已被其他请求处理");
        }
        saveSubmitReceipt(customer, command, application, "created");
        audit(preview, SUBMIT, "REFUND_APPLICATION", application.refundId, command.key(), "SUCCESS", null, now);
        return RefundPolicy.refundResult(application, "created");
    }

    @Transactional
    public Map<String, Object> cancel(String customer, RefundCommand command) {
        RefundPreview preview = lockPreview(customer, command);
        Map<String, Object> prior = replay(customer, CANCEL, command);
        if (prior != null) return prior;
        LocalDateTime now = now();
        if (RefundPolicy.isDue(preview, now)) {
            expire(preview, now);
        } else if ("ELIGIBLE".equals(preview.previewStatus)) {
            terminate(preview, "CANCELLED", "CANCELLED", CANCEL, command.key(), now, null);
        }
        Map<String, Object> result = RefundPolicy.cancellationResult(preview);
        receipts.save(customer, CANCEL, command.key(), command.receiptHash(), result);
        return result;
    }

    @Transactional
    public int expireBatch(int limit) {
        LocalDateTime now = now();
        var due = previewMapper.selectDueForUpdate(now, limit);
        for (RefundPreview preview : due) expire(preview, now);
        return due.size();
    }

    private Map<String, Object> checkPreview(RefundPreview preview, LocalDateTime now) {
        if (RefundPolicy.isDue(preview, now)) expire(preview, now);
        if ("ELIGIBLE".equals(preview.previewStatus) && Boolean.TRUE.equals(preview.eligible)
                && preview.expiresAt != null) return null;
        String code = preview.terminalCode == null ? preview.previewStatus : preview.terminalCode;
        String message = switch (preview.previewStatus) {
            case "EXPIRED" -> "退款预检已过期，请重新预检后确认";
            case "CANCELLED" -> "退款预检已取消，请重新预检后确认";
            case "CONSUMED" -> "退款预检已消费，不可更换操作键再次提交";
            default -> "退款预检不可使用，请重新预检后确认";
        };
        return RefundPolicy.rejected(preview.previewStatus, code, message);
    }

    private SalesOrder lockOrder(String customer, String orderId) {
        SalesOrder order = orderMapper.selectOwnedOrderForUpdate(orderId, customer);
        if (order == null) throw new IllegalArgumentException("演示用户无权访问该订单");
        return order;
    }

    private RefundPreview lockPreview(String customer, RefundCommand command) {
        RefundPreview preview = previewMapper.selectByTokenHashForUpdate(command.tokenHash());
        if (preview == null || !customer.equals(preview.customerId) || !command.orderId().equals(preview.orderId)) {
            throw new IllegalArgumentException("退款预检凭据无效");
        }
        return preview;
    }

    private void expire(RefundPreview preview, LocalDateTime now) {
        terminate(preview, "EXPIRED", "EXPIRED", EXPIRE, preview.previewId, now, null);
    }

    private void terminate(RefundPreview preview, String status, String code, String action, String requestId,
                           LocalDateTime now, String confirmation) {
        if (previewMapper.terminateEligiblePreview(preview.previewId, status, code, now, confirmation) != 1) {
            throw new IllegalStateException("退款预检已被其他请求处理");
        }
        preview.previewStatus = status;
        preview.terminalCode = code;
        audit(preview, action, "REFUND_PREVIEW", preview.previewId, requestId, "SUCCESS", code, now);
    }

    private void saveSubmitReceipt(String customer, RefundCommand command, RefundApplication application, String kind) {
        receipts.save(customer, SUBMIT, command.key(), command.receiptHash(),
                Map.of("refund_id", application.refundId, "result_kind", kind));
    }

    private String snapshot(SalesOrder order, OrderLogistics logistics, LocalDateTime now, Decision decision) {
        try {
            return json.writeValueAsString(RefundPolicy.snapshot(order, logistics, now, decision));
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("退款事实快照无法保存");
        }
    }

    private LocalDateTime now() {
        return LocalDateTime.ofInstant(clock.instant(), ZoneOffset.UTC).truncatedTo(ChronoUnit.MICROS);
    }

    private void audit(RefundPreview preview, String action, String type, String id, String requestId,
                       String result, String code, LocalDateTime now) {
        SysOperationLog audit = new SysOperationLog();
        audit.id = UUID.randomUUID().toString();
        audit.customerId = preview.customerId;
        audit.operationType = action;
        audit.bizType = type;
        audit.bizId = id;
        audit.requestId = requestId;
        audit.agentThreadId = preview.agentThreadId;
        audit.result = result;
        audit.failCode = code;
        audit.createdAt = now;
        auditMapper.insert(audit);
    }
}
