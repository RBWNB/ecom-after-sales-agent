package edu.demo.aftersales.service.business;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import edu.demo.aftersales.entity.OrderLogisticsEntity;
import edu.demo.aftersales.entity.RefundApplicationEntity;
import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.entity.RefundPreviewEntity;
import edu.demo.aftersales.entity.SalesOrderEntity;
import edu.demo.aftersales.entity.SysOperationLogEntity;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.RefundApplicationMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import edu.demo.aftersales.service.BusinessService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;

@Service
@Profile("business-mysql")
public class MysqlBusinessService implements BusinessService {
    private static final Logger LOGGER = LoggerFactory.getLogger(MysqlBusinessService.class);
    private static final String CUSTOMER_ID = "demo-user";
    private static final String REFUND_RULE_VERSION = "STALLED-3D-1";
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final ZoneId DISPLAY_ZONE = ZoneId.of("Asia/Shanghai");

    private final SalesOrderMapper orderMapper;
    private final OrderLogisticsMapper logisticsMapper;
    private final RefundPreviewMapper previewMapper;
    private final RefundApplicationMapper applicationMapper;
    private final SysOperationLogMapper auditMapper;
    private final FailedBusinessAudit failedAudit;
    private final MysqlRefundTransaction refundTransaction;
    private final MysqlTicketService ticketService;

    public MysqlBusinessService(SalesOrderMapper orderMapper, OrderLogisticsMapper logisticsMapper,
                                RefundPreviewMapper previewMapper, RefundApplicationMapper applicationMapper,
                                SysOperationLogMapper auditMapper, FailedBusinessAudit failedAudit,
                                MysqlRefundTransaction refundTransaction,
                                MysqlTicketService ticketService) {
        this.orderMapper = orderMapper;
        this.logisticsMapper = logisticsMapper;
        this.previewMapper = previewMapper;
        this.applicationMapper = applicationMapper;
        this.auditMapper = auditMapper;
        this.failedAudit = failedAudit;
        this.refundTransaction = refundTransaction;
        this.ticketService = ticketService;
    }

    @Override
    public Map<String, Object> queryOrder(Map<String, Object> request) {
        SalesOrderEntity order = ownedOrder(request);
        auditOrderQuery(order.orderId, optionalThreadId(request));
        String status = "WAITING_FOR_DELIVERY".equals(order.orderStatus) ? "待收货" : order.orderStatus;
        return Map.of("ok", true, "order_id", order.orderId, "item", order.itemName,
                "paid_amount", order.paidAmount, "status", status,
                "paid_at", order.paidAt.atOffset(ZoneOffset.UTC)
                        .atZoneSameInstant(DISPLAY_ZONE).toOffsetDateTime().toString());
    }

    @Override
    public Map<String, Object> queryLogistics(Map<String, Object> request) {
        SalesOrderEntity order = ownedOrder(request);
        OrderLogisticsEntity logistics = logisticsMapper.selectById(order.orderId);
        if (logistics == null) {
            throw new IllegalStateException("暂无该订单的物流记录");
        }
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        long stalledDays = logistics.lastEventAt == null ? 0
                : Math.max(0, ChronoUnit.DAYS.between(logistics.lastEventAt, now));
        String status = "STALLED".equals(logistics.logisticsStatus) ? "运输中断"
                : "DELIVERED".equals(logistics.logisticsStatus) ? "已签收" : "运输中";
        String summary = "STALLED".equals(logistics.logisticsStatus)
                ? "包裹运输中断，物流轨迹已连续 " + stalledDays + " 天未更新"
                : logistics.lastEventSummary == null ? "暂无物流详情" : logistics.lastEventSummary;
        return Map.of("ok", true, "order_id", order.orderId, "status", status,
                "stalled_days", stalledDays, "summary", summary);
    }

    @Override
    public Map<String, Object> previewRefund(Map<String, Object> request) {
        SalesOrderEntity order = ownedOrder(request);
        OrderLogisticsEntity logistics = logisticsMapper.selectById(order.orderId);
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        if (order.paidAmount == null || order.paidAmount.signum() <= 0
                || !refundRuleEligible(logistics, now)) {
            return Map.of("ok", true, "eligible", false,
                    "reason", "当前物流停滞未达到模拟退款预检条件");
        }
        String reason = bounded(request.get("reason"), "物流长时间未更新", 60);
        String notes = bounded(request.get("notes"), "", 200);
        byte[] tokenBytes = new byte[32];
        RANDOM.nextBytes(tokenBytes);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(tokenBytes);

        RefundPreviewEntity preview = new RefundPreviewEntity();
        preview.previewId = UUID.randomUUID().toString();
        preview.customerId = CUSTOMER_ID;
        preview.orderId = order.orderId;
        preview.eligible = true;
        preview.amountSnapshot = order.paidAmount;
        preview.ruleVersion = REFUND_RULE_VERSION;
        preview.reason = reason;
        preview.notes = notes;
        preview.tokenHash = sha256(token);
        preview.previewStatus = "ELIGIBLE";
        preview.createdAt = now;
        preview.expiresAt = now.plusMinutes(5);
        preview.agentThreadId = optionalThreadId(request);
        previewMapper.insert(preview);

        return Map.of("ok", true, "eligible", true,
                "reason", "物流连续停滞满 3 天，符合模拟退款申请条件",
                "draft", Map.of("order_id", order.orderId, "item", order.itemName,
                        "reason", reason, "notes", notes, "amount", order.paidAmount,
                        "amount_read_only", true, "preview_token", token,
                        "expires_at", preview.expiresAt.toInstant(ZoneOffset.UTC).toString(),
                        "rule", "物流停滞满 3 天可申请，退款金额按已支付金额计算"));
    }

    @Override
    public RefundPreviewStatus previewRefundStatus(Map<String, Object> request) {
        SalesOrderEntity order = ownedOrder(request);
        String token = bounded(request.get("preview_token"), "", 64);
        if (token.isBlank()) throw new IllegalArgumentException("缺少退款预检凭据");
        RefundPreviewEntity preview = previewMapper.selectByTokenHash(sha256(token));
        if (preview == null || !CUSTOMER_ID.equals(preview.customerId) || !order.orderId.equals(preview.orderId)) {
            return new RefundPreviewStatus(true, false, false, null, "NOT_FOUND");
        }
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        boolean expired = preview.expiresAt != null && !preview.expiresAt.isAfter(now);
        boolean valid = Boolean.TRUE.equals(preview.eligible) && "ELIGIBLE".equals(preview.previewStatus)
                && preview.expiresAt != null && !expired;
        String status = "ELIGIBLE".equals(preview.previewStatus) && expired ? "EXPIRED" : preview.previewStatus;
        return new RefundPreviewStatus(true, true, valid,
                preview.expiresAt == null ? null : preview.expiresAt.toInstant(ZoneOffset.UTC), status);
    }

    @Override
    public Map<String, Object> submitRefund(Map<String, Object> request) {
        RefundApplicationEntity application;
        try {
            SalesOrderEntity order = ownedOrder(request);
            String key = bounded(request.get("idempotency_key"), "", 128);
            String token = bounded(request.get("preview_token"), "", 64);
            String reason = bounded(request.get("reason"), "", 60);
            String notes = bounded(request.get("notes"), "", 200);
            if (key.isBlank() || token.isBlank() || reason.isBlank()) {
                throw new IllegalArgumentException("退款提交缺少幂等键、预检凭据或原因");
            }
            String tokenHash = sha256(token);
            String requestHash = sha256(frame(tokenHash, reason, notes));
            RefundApplicationEntity existing = applicationMapper.selectByIdempotencyKey(key);
            if (existing != null) {
                ensureSameRequest(existing, requestHash, order.orderId);
                application = existing;
            } else {
                try {
                    application = refundTransaction.submit(CUSTOMER_ID, order.orderId, tokenHash,
                            reason, notes, key, requestHash);
                } catch (DuplicateKeyException race) {
                    RefundApplicationEntity raced = applicationMapper.selectByIdempotencyKey(key);
                    if (raced == null) throw race;
                    ensureSameRequest(raced, requestHash, order.orderId);
                    application = raced;
                }
            }
        } catch (RuntimeException failure) {
            recordRefundFailure(request, failure);
            throw failure;
        }
        return refundView(application);
    }

    private void recordRefundFailure(Map<String, Object> request, RuntimeException failure) {
        try {
            failedAudit.record("SUBMIT_REFUND", "SALES_ORDER", requestField(request, "order_id"),
                    requestField(request, "agent_thread_id"), failure);
        } catch (RuntimeException auditFailure) {
            LOGGER.warn("退款失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    private String requestField(Map<String, Object> request, String field) {
        Object value = request == null ? null : request.get(field);
        return value instanceof String text ? text : null;
    }

    @Override
    public Map<String, Object> createTicket(Map<String, Object> request) {
        return ticketService.createTicket(request);
    }

    @Override
    public List<Map<String, Object>> listTickets() {
        return ticketService.listTickets();
    }

    @Override
    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        return ticketService.updateTicketStatus(ticketId, nextStatus);
    }

    static boolean refundRuleEligible(OrderLogisticsEntity logistics, LocalDateTime now) {
        return logistics != null && "STALLED".equals(logistics.logisticsStatus)
                && logistics.lastEventAt != null && !logistics.lastEventAt.isAfter(now)
                && ChronoUnit.DAYS.between(logistics.lastEventAt, now) >= 3;
    }

    private SalesOrderEntity ownedOrder(Map<String, Object> request) {
        String customerId = String.valueOf(request.getOrDefault("user_id", ""));
        String orderId = String.valueOf(request.getOrDefault("order_id", ""));
        if (!CUSTOMER_ID.equals(customerId)) {
            throw new IllegalArgumentException("演示用户无权访问该订单");
        }
        SalesOrderEntity order = orderMapper.selectOwnedOrder(orderId, customerId);
        if (order == null) throw new IllegalArgumentException("演示用户无权访问该订单");
        return order;
    }

    private void auditOrderQuery(String orderId, String threadId) {
        SysOperationLogEntity audit = new SysOperationLogEntity();
        audit.id = UUID.randomUUID().toString();
        audit.customerId = CUSTOMER_ID;
        audit.operationType = "QUERY_ORDER";
        audit.bizType = "SALES_ORDER";
        audit.bizId = orderId;
        audit.result = "SUCCESS";
        audit.agentThreadId = threadId;
        audit.createdAt = LocalDateTime.now(ZoneOffset.UTC);
        auditMapper.insert(audit);
    }

    private String optionalThreadId(Map<String, Object> request) {
        String value = bounded(request.get("agent_thread_id"), "", 80);
        return value.isBlank() ? null : value;
    }

    private void ensureSameRequest(RefundApplicationEntity existing, String requestHash, String orderId) {
        if (!existing.requestHash.equals(requestHash) || !existing.orderId.equals(orderId)) {
            throw new IllegalStateException("同一幂等键不能用于不同的退款内容");
        }
    }

    private Map<String, Object> refundView(RefundApplicationEntity application) {
        return Map.of("ok", true, "simulated", true, "refund_id", application.refundId,
                "user_id", application.customerId, "order_id", application.orderId,
                "reason", application.reason, "notes", application.notes,
                "amount", application.amount, "status", "待处理",
                "created_at", application.createdAt.atOffset(ZoneOffset.UTC).toString());
    }

    private String bounded(Object raw, String fallback, int maxLength) {
        if (raw == null) return fallback;
        String text = String.valueOf(raw).trim();
        if (text.length() > maxLength) throw new IllegalArgumentException("输入字段过长");
        return text;
    }

    private String frame(String... values) {
        StringBuilder result = new StringBuilder();
        for (String value : values) result.append(value.length()).append(':').append(value);
        return result.toString();
    }

    private String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 不可用", impossible);
        }
    }
}
