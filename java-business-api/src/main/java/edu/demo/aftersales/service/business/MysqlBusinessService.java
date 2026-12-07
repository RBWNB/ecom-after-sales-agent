package edu.demo.aftersales.service.business;

import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.entity.OrderLogistics;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.entity.SysOperationLog;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import edu.demo.aftersales.service.BusinessService;
import edu.demo.aftersales.service.RefundCommand;
import edu.demo.aftersales.service.RefundPolicy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 实现 MySQL 模式的业务查询，协调退款与工单事务以及独立失败审计。
 */
@Service
@Profile("business-mysql")
public class MysqlBusinessService implements BusinessService {
    private static final Logger LOGGER = LoggerFactory.getLogger(MysqlBusinessService.class);
    private static final String CUSTOMER_ID = "demo-user";
    private static final ZoneId DISPLAY_ZONE = ZoneId.of("Asia/Shanghai");

    private final SalesOrderMapper orderMapper;
    private final OrderLogisticsMapper logisticsMapper;
    private final RefundPreviewMapper previewMapper;
    private final SysOperationLogMapper auditMapper;
    private final FailedBusinessAudit failedAudit;
    private final MysqlRefundTransaction refundTransaction;
    private final MysqlTicketService ticketService;
    @Value("${after-sales.auth.mode:demo}")
    private String authMode = "demo";

    public MysqlBusinessService(SalesOrderMapper orderMapper, OrderLogisticsMapper logisticsMapper,
                                RefundPreviewMapper previewMapper, SysOperationLogMapper auditMapper,
                                FailedBusinessAudit failedAudit, MysqlRefundTransaction refundTransaction,
                                MysqlTicketService ticketService) {
        this.orderMapper = orderMapper;
        this.logisticsMapper = logisticsMapper;
        this.previewMapper = previewMapper;
        this.auditMapper = auditMapper;
        this.failedAudit = failedAudit;
        this.refundTransaction = refundTransaction;
        this.ticketService = ticketService;
    }

    @Override
    public Map<String, Object> queryOrder(Map<String, Object> request) {
        try {
            SalesOrder order = ownedOrder(request);
            String status = "WAITING_FOR_DELIVERY".equals(order.orderStatus) ? "待收货" : order.orderStatus;
            Map<String, Object> result = Map.of("ok", true, "order_id", order.orderId, "item", order.itemName,
                    "paid_amount", order.paidAmount, "status", status,
                    "paid_at", order.paidAt.atOffset(ZoneOffset.UTC)
                            .atZoneSameInstant(DISPLAY_ZONE).toOffsetDateTime().toString());
            auditQuery("QUERY_ORDER", order, threadId(request));
            return result;
        } catch (RuntimeException failure) {
            recordFailure("QUERY_ORDER", request, failure);
            throw failure;
        }
    }

    @Override
    public Map<String, Object> queryLogistics(Map<String, Object> request) {
        try {
            SalesOrder order = ownedOrder(request);
            OrderLogistics logistics = logisticsMapper.selectById(order.orderId);
            if (logistics == null) throw new IllegalStateException("暂无该订单的物流记录");
            LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
            long stalledDays = logistics.lastEventAt == null ? 0
                    : Math.max(0, ChronoUnit.DAYS.between(logistics.lastEventAt, now));
            String status = "STALLED".equals(logistics.logisticsStatus) ? "运输中断"
                    : "DELIVERED".equals(logistics.logisticsStatus) ? "已签收" : "运输中";
            String summary = "STALLED".equals(logistics.logisticsStatus)
                    ? "包裹运输中断，物流轨迹已连续 " + stalledDays + " 天未更新"
                    : logistics.lastEventSummary == null ? "暂无物流详情" : logistics.lastEventSummary;
            Map<String, Object> result = Map.of("ok", true, "order_id", order.orderId, "status", status,
                    "stalled_days", stalledDays, "summary", summary);
            auditQuery("QUERY_LOGISTICS", order, threadId(request));
            return result;
        } catch (RuntimeException failure) {
            recordFailure("QUERY_LOGISTICS", request, failure);
            throw failure;
        }
    }

    @Override
    public Map<String, Object> previewRefund(Map<String, Object> request) {
        try {
            String customer = customer(request);
            Map<String, Object> result = refundTransaction.preview(customer, RefundCommand.orderId(request),
                    RefundCommand.bounded(request.get("reason"), "物流长时间未更新", 60),
                    RefundCommand.bounded(request.get("notes"), "", 200), threadId(request),
                    RefundCommand.optional(request.get("operation_id"), 128));
            auditRejection("PREVIEW_REFUND", request, result);
            return result;
        } catch (RuntimeException failure) {
            recordFailure("PREVIEW_REFUND", request, failure);
            throw failure;
        }
    }

    @Override
    public RefundPreviewStatus previewRefundStatus(Map<String, Object> request) {
        SalesOrder order = ownedOrder(request);
        RefundPreview preview = previewMapper.selectByTokenHash(RefundCommand.tokenHash(request));
        if (preview != null && (!customer(request).equals(preview.customerId) || !order.orderId.equals(preview.orderId))) {
            preview = null;
        }
        return RefundPolicy.status(preview, LocalDateTime.now(ZoneOffset.UTC));
    }

    @Override
    public Map<String, Object> submitRefund(Map<String, Object> request) {
        return changeRefund(request, true);
    }

    @Override
    public Map<String, Object> cancelRefund(Map<String, Object> request) {
        return changeRefund(request, false);
    }

    private Map<String, Object> changeRefund(Map<String, Object> request, boolean submit) {
        String operation = submit ? MysqlRefundTransaction.SUBMIT : MysqlRefundTransaction.CANCEL;
        try {
            String customer = customer(request);
            ownedOrder(request);
            RefundCommand command = RefundCommand.parse(request, submit);
            Map<String, Object> prior = refundTransaction.replay(customer, operation, command);
            if (prior != null) return prior;
            Map<String, Object> result = executeChange(customer, operation, command, submit);
            auditRejection(operation, request, result);
            return result;
        } catch (RuntimeException failure) {
            recordFailure(operation, request, failure);
            throw failure;
        }
    }

    private Map<String, Object> executeChange(String customer, String operation, RefundCommand command, boolean submit) {
        for (int attempt = 0; ; attempt++) {
            try {
                return submit ? refundTransaction.submit(customer, command)
                        : refundTransaction.cancel(customer, command);
            } catch (DuplicateKeyException | PessimisticLockingFailureException conflict) {
                // 事务代理退出后才重读。仅对已回滚的冲突沿原键有限重试。
                Map<String, Object> prior = refundTransaction.replay(customer, operation, command);
                if (prior != null) return prior;
                if (attempt >= 2) throw conflict;
            }
        }
    }

    private void auditRejection(String operation, Map<String, Object> request, Map<String, Object> result) {
        if (Boolean.FALSE.equals(result.get("ok"))) {
            recordFailure(operation, request, new IllegalStateException("退款业务判定未通过"));
        }
    }

    private void recordFailure(String operation, Map<String, Object> request, RuntimeException failure) {
        try {
            if ("sa-token".equals(authMode)) {
                failedAudit.recordForActor(requestField(request, "user_id"), operation, "SALES_ORDER",
                        requestField(request, "order_id"), requestField(request, "agent_thread_id"), failure);
            } else {
                failedAudit.record(operation, "SALES_ORDER", requestField(request, "order_id"),
                        requestField(request, "agent_thread_id"), failure);
            }
        } catch (RuntimeException auditFailure) {
            LOGGER.warn("业务失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    private String requestField(Map<String, Object> request, String field) {
        Object value = request == null ? null : request.get(field);
        return value instanceof String text ? text : null;
    }

    @Override
    public Map<String, Object> createTicket(Map<String, Object> request) {
        return "sa-token".equals(authMode) ? ticketService.createTicket(request, customer(request))
                : ticketService.createTicket(request);
    }

    @Override
    public Map<String, Object> ticketContext(Map<String, Object> request) {
        return "sa-token".equals(authMode) ? ticketService.ticketContext(request, customer(request))
                : ticketService.ticketContext(request);
    }

    @Override
    public List<Map<String, Object>> listTickets() {
        return ticketService.listTickets();
    }

    @Override
    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        return ticketService.updateTicketStatus(ticketId, nextStatus);
    }

    @Override
    public List<Map<String, Object>> listSharedTickets(String operator) {
        return ticketService.listSharedTickets(operator);
    }

    @Override
    public Map<String, Object> updateSharedTicket(String ticketId, String nextStatus, String operatorId) {
        return ticketService.updateTicketStatus(ticketId, nextStatus, operatorId);
    }

    @Override
    public Map<String, Object> updateSharedTicket(String ticketId, String nextStatus, String operatorId,
                                                   String conclusion, String note) {
        return ticketService.updateTicketStatus(ticketId, nextStatus, operatorId, conclusion, note);
    }

    private String customer(Map<String, Object> request) {
        String identity = requestField(request, "user_id");
        if (CUSTOMER_ID.equals(identity) || ("sa-token".equals(authMode) && identity != null
                && identity.matches("[A-Za-z0-9_.:/-]{1,64}"))) {
            return identity;
        }
        throw new IllegalArgumentException("用户无权访问该订单");
    }

    private SalesOrder ownedOrder(Map<String, Object> request) {
        SalesOrder order = orderMapper.selectOwnedOrder(RefundCommand.orderId(request), customer(request));
        if (order == null) throw new IllegalArgumentException("用户无权访问该订单");
        return order;
    }

    private void auditQuery(String action, SalesOrder order, String threadId) {
        SysOperationLog audit = new SysOperationLog();
        audit.id = UUID.randomUUID().toString();
        audit.customerId = order.customerId;
        audit.operationType = action;
        audit.bizType = "SALES_ORDER";
        audit.bizId = order.orderId;
        audit.result = "SUCCESS";
        audit.agentThreadId = threadId;
        audit.createdAt = LocalDateTime.now(ZoneOffset.UTC);
        auditMapper.insert(audit);
    }

    private String threadId(Map<String, Object> request) {
        return RefundCommand.optional(request.get("agent_thread_id"), 80);
    }
}
