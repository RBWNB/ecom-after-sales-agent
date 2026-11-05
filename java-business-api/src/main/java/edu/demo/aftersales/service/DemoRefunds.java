package edu.demo.aftersales.service;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.entity.OrderLogistics;
import edu.demo.aftersales.entity.RefundApplication;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.service.RefundPolicy.Decision;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 在进程内以同一锁模拟退款事务及幂等回执，复用正式 Java 资格规则。
 */
public class DemoRefunds {
    private final Clock clock;
    private final ObjectMapper json = new ObjectMapper();
    private final SalesOrder order = new SalesOrder();
    private final OrderLogistics logistics = new OrderLogistics();
    private final Map<String, RefundPreview> previews = new HashMap<>();
    private final Map<String, Receipt> submissions = new HashMap<>();
    private final Map<String, Receipt> cancellations = new HashMap<>();
    private RefundApplication pending;

    /** 同键重放的不可变安全结果及对应请求摘要。 */
    private record Receipt(String requestHash, Map<String, Object> result) {}

    public DemoRefunds() { this(Clock.systemUTC()); }

    DemoRefunds(Clock clock) {
        this.clock = clock;
        order.orderId = DemoBusinessService.ORDER_ID;
        order.customerId = DemoBusinessService.USER_ID;
        order.itemName = "无线耳机";
        order.paidAmount = new BigDecimal("199.00");
        order.orderStatus = "WAITING_FOR_DELIVERY";
        logistics.orderId = order.orderId;
        logistics.logisticsStatus = "STALLED";
        logistics.lastEventAt = now().minusDays(5);
    }

    public synchronized Map<String, Object> preview(Map<String, Object> request) {
        assertOwned(request);
        LocalDateTime now = now();
        Decision decision = RefundPolicy.assess(order, logistics, now);
        if (decision == Decision.ELIGIBLE && pending != null) decision = Decision.ALREADY_HAS_PENDING;
        RefundPreview preview = new RefundPreview();
        preview.previewId = UUID.randomUUID().toString();
        preview.customerId = order.customerId;
        preview.orderId = order.orderId;
        preview.eligible = decision == Decision.ELIGIBLE;
        preview.ruleVersion = RefundPolicy.RULE_VERSION;
        preview.amountSnapshot = order.paidAmount;
        preview.decisionCode = decision.name();
        preview.decisionSnapshot = snapshot(now, decision);
        preview.createdAt = now;
        preview.agentThreadId = RefundCommand.optional(request.get("agent_thread_id"), 80);
        preview.reason = RefundCommand.bounded(request.get("reason"), "物流长时间未更新", 60);
        preview.notes = RefundCommand.bounded(request.get("notes"), "", 200);
        if (!preview.eligible) {
            preview.previewStatus = "INELIGIBLE";
            preview.endedAt = now;
            previews.put(preview.previewId, preview);
            return RefundPolicy.previewResult(preview, order, decision, null,
                    decision == Decision.ALREADY_HAS_PENDING ? pending : null);
        }
        String token = RefundCommand.createToken();
        preview.tokenHash = RefundCommand.sha256(token);
        preview.expiresAt = now.plus(RefundPolicy.PREVIEW_TTL);
        preview.previewStatus = "ELIGIBLE";
        previews.put(preview.tokenHash, preview);
        return RefundPolicy.previewResult(preview, order, decision, token, null);
    }

    public synchronized RefundPreviewStatus status(Map<String, Object> request) {
        assertOwned(request);
        return RefundPolicy.status(previews.get(RefundCommand.tokenHash(request)), now());
    }

    public synchronized Map<String, Object> submit(Map<String, Object> request) {
        assertOwned(request);
        RefundCommand command = RefundCommand.parse(request, true);
        Map<String, Object> previous = replay(submissions, command);
        if (previous != null) return previous;
        RefundPreview preview = requirePreview(command);
        LocalDateTime now = now();
        if (RefundPolicy.isDue(preview, now)) end(preview, "EXPIRED", "EXPIRED", now);
        if (!"ELIGIBLE".equals(preview.previewStatus)) {
            return RefundPolicy.rejected(preview.previewStatus, preview.terminalCode,
                    "退款预检不可使用，请重新预检后确认");
        }
        Decision decision = RefundPolicy.recheck(preview, order, logistics, now);
        if (decision == Decision.FACTS_UNAVAILABLE) {
            return RefundPolicy.rejected("ELIGIBLE", decision.name(), decision.message());
        }
        if (decision != Decision.ELIGIBLE) {
            preview.confirmationSnapshot = snapshot(now, decision);
            end(preview, "INVALIDATED", decision.name(), now);
            return RefundPolicy.rejected("INVALIDATED", decision.name(), decision.message());
        }
        String kind = "already_exists";
        if (pending == null) {
            preview.confirmationSnapshot = snapshot(now, decision);
            preview.consumedAt = now;
            end(preview, "CONSUMED", "CONSUMED", now);
            RefundApplication application = new RefundApplication();
            application.refundId = "RF-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase();
            application.previewId = preview.previewId;
            application.customerId = order.customerId;
            application.orderId = order.orderId;
            application.amount = order.paidAmount;
            application.reason = command.reason();
            application.notes = command.notes();
            application.createdAt = now;
            application.applicationStatus = "PENDING";
            pending = application;
            kind = "created";
        }
        Map<String, Object> result = RefundPolicy.refundResult(pending, kind);
        submissions.put(command.key(), new Receipt(command.receiptHash(), result));
        return result;
    }

    public synchronized Map<String, Object> cancel(Map<String, Object> request) {
        assertOwned(request);
        RefundCommand command = RefundCommand.parse(request, false);
        Map<String, Object> previous = replay(cancellations, command);
        if (previous != null) return previous;
        RefundPreview preview = requirePreview(command);
        LocalDateTime now = now();
        if (RefundPolicy.isDue(preview, now)) {
            end(preview, "EXPIRED", "EXPIRED", now);
        } else if ("ELIGIBLE".equals(preview.previewStatus)) {
            end(preview, "CANCELLED", "CANCELLED", now);
        }
        Map<String, Object> result = RefundPolicy.cancellationResult(preview);
        cancellations.put(command.key(), new Receipt(command.receiptHash(), result));
        return result;
    }

    private void assertOwned(Map<String, Object> request) {
        if (!order.customerId.equals(request.get("user_id")) || !order.orderId.equals(RefundCommand.orderId(request))) {
            throw new IllegalArgumentException("演示用户无权访问该订单");
        }
    }

    private RefundPreview requirePreview(RefundCommand command) {
        RefundPreview preview = previews.get(command.tokenHash());
        if (preview == null) throw new IllegalArgumentException("退款预检凭据无效");
        return preview;
    }

    private Map<String, Object> replay(Map<String, Receipt> receipts, RefundCommand command) {
        Receipt receipt = receipts.get(command.key());
        if (receipt == null) return null;
        if (!receipt.requestHash().equals(command.receiptHash())) {
            throw new IllegalStateException("同一幂等键不能用于不同的退款内容");
        }
        return receipt.result();
    }

    private void end(RefundPreview preview, String status, String code, LocalDateTime now) {
        preview.previewStatus = status;
        preview.terminalCode = code;
        preview.endedAt = now;
    }

    private String snapshot(LocalDateTime now, Decision decision) {
        try {
            return json.writeValueAsString(RefundPolicy.snapshot(order, logistics, now, decision));
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("退款事实快照无法保存");
        }
    }

    private LocalDateTime now() {
        return LocalDateTime.ofInstant(clock.instant(), ZoneOffset.UTC).truncatedTo(ChronoUnit.MICROS);
    }
}
