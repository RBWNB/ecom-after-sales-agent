package edu.demo.aftersales.service.business;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.UUID;

import edu.demo.aftersales.entity.OrderLogisticsEntity;
import edu.demo.aftersales.entity.RefundApplicationEntity;
import edu.demo.aftersales.entity.RefundPreviewEntity;
import edu.demo.aftersales.entity.SalesOrderEntity;
import edu.demo.aftersales.entity.SysOperationLogEntity;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.RefundApplicationMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@Profile("business-mysql")
public class MysqlRefundTransaction {
    private final RefundPreviewMapper previewMapper;
    private final RefundApplicationMapper applicationMapper;
    private final SalesOrderMapper orderMapper;
    private final OrderLogisticsMapper logisticsMapper;
    private final SysOperationLogMapper auditMapper;

    public MysqlRefundTransaction(RefundPreviewMapper previewMapper, RefundApplicationMapper applicationMapper,
                                  SalesOrderMapper orderMapper, OrderLogisticsMapper logisticsMapper,
                                  SysOperationLogMapper auditMapper) {
        this.previewMapper = previewMapper;
        this.applicationMapper = applicationMapper;
        this.orderMapper = orderMapper;
        this.logisticsMapper = logisticsMapper;
        this.auditMapper = auditMapper;
    }

    @Transactional
    public RefundApplicationEntity submit(String customerId, String orderId, String tokenHash, String reason, String notes,
                                          String idempotencyKey, String requestHash) {
        RefundPreviewEntity preview = previewMapper.selectByTokenHashForUpdate(tokenHash);
        RefundApplicationEntity prior = applicationMapper.selectByIdempotencyKeyForUpdate(idempotencyKey);
        if (prior != null) {
            if (!prior.requestHash.equals(requestHash) || !prior.orderId.equals(orderId)) {
                throw new IllegalStateException("同一幂等键不能用于不同的退款内容");
            }
            return prior;
        }
        if (preview == null || !customerId.equals(preview.customerId) || !orderId.equals(preview.orderId)) {
            throw new IllegalArgumentException("退款预检凭据无效");
        }
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        if (!Boolean.TRUE.equals(preview.eligible) || !"ELIGIBLE".equals(preview.previewStatus)
                || !preview.expiresAt.isAfter(now)) {
            throw new IllegalStateException("退款预检已失效，请重新校验后确认");
        }
        SalesOrderEntity order = orderMapper.selectOwnedOrderForUpdate(preview.orderId, customerId);
        OrderLogisticsEntity logistics = logisticsMapper.selectByOrderIdForUpdate(preview.orderId);
        if (order == null || order.paidAmount == null || order.paidAmount.signum() <= 0
                || order.paidAmount.compareTo(preview.amountSnapshot) != 0) {
            throw new IllegalStateException("订单事实已变化，不能提交此预检");
        }
        if (!MysqlBusinessService.refundRuleEligible(logistics, now)) {
            throw new IllegalStateException("物流状态已变化，不再符合模拟退款申请条件");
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
            throw new IllegalStateException("退款预检已被其他请求处理");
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
        auditMapper.insert(audit);
        return application;
    }
}
