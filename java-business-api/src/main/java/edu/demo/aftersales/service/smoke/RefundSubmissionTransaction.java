package edu.demo.aftersales.service.smoke;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.UUID;

import edu.demo.aftersales.entity.RefundApplicationEntity;
import edu.demo.aftersales.entity.RefundPreviewEntity;
import edu.demo.aftersales.entity.SalesOrderEntity;
import edu.demo.aftersales.entity.SysOperationLogEntity;
import edu.demo.aftersales.mapper.RefundApplicationMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

@Service
public class RefundSubmissionTransaction {
    public record SubmissionResult(RefundApplicationEntity application, boolean replayed) {}

    private final SalesOrderMapper orderMapper;
    private final RefundPreviewMapper previewMapper;
    private final RefundApplicationMapper applicationMapper;
    private final SysOperationLogMapper operationLogMapper;

    public RefundSubmissionTransaction(SalesOrderMapper orderMapper, RefundPreviewMapper previewMapper,
                                       RefundApplicationMapper applicationMapper, SysOperationLogMapper operationLogMapper) {
        this.orderMapper = orderMapper;
        this.previewMapper = previewMapper;
        this.applicationMapper = applicationMapper;
        this.operationLogMapper = operationLogMapper;
    }

    @Transactional
    public SubmissionResult submit(String customerId, String tokenHash, String reason, String notes,
                                   String idempotencyKey, String requestHash, boolean forceRollback) {
        RefundPreviewEntity preview = previewMapper.selectByTokenHashForUpdate(tokenHash);
        RefundApplicationEntity previous = applicationMapper.selectByIdempotencyKeyForUpdate(idempotencyKey);
        if (previous != null) {
            if (!previous.requestHash.equals(requestHash)) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "同一幂等键不能用于不同的退款内容");
            }
            return new SubmissionResult(previous, true);
        }

        if (preview == null || !preview.customerId.equals(customerId)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "退款预检凭据无效");
        }
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        if (!Boolean.TRUE.equals(preview.eligible) || !"ELIGIBLE".equals(preview.previewStatus)
                || !preview.expiresAt.isAfter(now)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "退款预检已失效或已使用");
        }

        SalesOrderEntity order = orderMapper.selectOwnedOrder(preview.orderId, customerId);
        if (order == null || order.paidAmount == null || order.paidAmount.signum() <= 0
                || order.paidAmount.compareTo(preview.amountSnapshot) != 0) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "订单事实已变化，不能提交此预检");
        }

        RefundApplicationEntity application = new RefundApplicationEntity();
        application.refundId = UUID.randomUUID().toString();
        application.previewId = preview.previewId;
        application.customerId = customerId;
        application.orderId = preview.orderId;
        application.reason = reason;
        application.notes = notes;
        application.amount = order.paidAmount;
        application.applicationStatus = "PENDING";
        application.idempotencyKey = idempotencyKey;
        application.requestHash = requestHash;
        application.agentThreadId = preview.agentThreadId;
        application.createdAt = now;
        application.updatedAt = now;
        applicationMapper.insert(application);

        int consumed = previewMapper.consumeEligiblePreview(preview.previewId, now, reason, notes);
        if (consumed != 1) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "退款预检已被其他请求处理");
        }

        SysOperationLogEntity audit = new SysOperationLogEntity();
        audit.id = UUID.randomUUID().toString();
        audit.customerId = customerId;
        audit.operationType = "SUBMIT_REFUND";
        audit.bizType = "REFUND_APPLICATION";
        audit.bizId = application.refundId;
        audit.result = "SUCCESS";
        audit.requestId = idempotencyKey;
        audit.agentThreadId = preview.agentThreadId;
        audit.createdAt = now;
        operationLogMapper.insert(audit);

        if (forceRollback) {
            throw new RollbackProbeException();
        }
        return new SubmissionResult(application, false);
    }

    static final class RollbackProbeException extends RuntimeException {}
}
