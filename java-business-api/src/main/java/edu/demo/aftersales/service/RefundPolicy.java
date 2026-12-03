package edu.demo.aftersales.service;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.LinkedHashMap;
import java.util.Map;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.entity.OrderLogistics;
import edu.demo.aftersales.entity.RefundApplication;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 统一两种业务模式的退款资格、短期凭据状态投影和安全业务结果。
 */
public final class RefundPolicy {
    public static final String RULE_VERSION = "STALLED-72H-2";
    public static final String RULE_SUMMARY = "待收货订单已付款且物流停滞满 72 小时，可按实付全额申请模拟退款";
    public static final Duration PREVIEW_TTL = Duration.ofMinutes(5);
    private static final Duration MINIMUM_STALL = Duration.ofHours(72);

    private RefundPolicy() {}

    /** 稳定判定码及可直接展示的安全说明。 */
    public enum Decision {
        ELIGIBLE("物流停滞满 72 小时，符合模拟退款预检条件"),
        ORDER_STATUS("仅待收货订单可使用当前模拟退款规则"),
        UNPAID("订单未产生正实付金额"),
        FACTS_UNAVAILABLE("订单或物流事实暂不可核验"),
        LOGISTICS_STATUS("当前物流状态不符合停滞退款规则"),
        STALLED_TOO_SHORT("从最后一次物流事件起尚未满 72 小时"),
        ALREADY_HAS_PENDING("此订单已有待处理模拟退款申请"),
        RULE_VERSION_CHANGED("退款规则已变化，请重新预检后确认"),
        AMOUNT_CHANGED("订单实付金额已变化，请重新预检后确认");

        private final String message;

        Decision(String message) { this.message = message; }

        public String message() { return message; }
    }

    public static Decision assess(SalesOrder order, OrderLogistics logistics, LocalDateTime now) {
        if (order == null || order.orderStatus == null || order.orderStatus.isBlank()) {
            return Decision.FACTS_UNAVAILABLE;
        }
        if (!"WAITING_FOR_DELIVERY".equals(order.orderStatus)) return Decision.ORDER_STATUS;
        if (order.paidAmount == null) return Decision.FACTS_UNAVAILABLE;
        if (order.paidAmount.signum() <= 0) return Decision.UNPAID;
        if (logistics == null || logistics.logisticsStatus == null || logistics.logisticsStatus.isBlank()
                || logistics.lastEventAt == null || logistics.lastEventAt.isAfter(now)) {
            return Decision.FACTS_UNAVAILABLE;
        }
        if (!"STALLED".equals(logistics.logisticsStatus)) return Decision.LOGISTICS_STATUS;
        return Duration.between(logistics.lastEventAt, now).compareTo(MINIMUM_STALL) >= 0
                ? Decision.ELIGIBLE : Decision.STALLED_TOO_SHORT;
    }

    public static Decision recheck(RefundPreview preview, SalesOrder order, OrderLogistics logistics,
                                   LocalDateTime now) {
        if (!hasCurrentFacts(preview)) return Decision.RULE_VERSION_CHANGED;
        Decision decision = assess(order, logistics, now);
        if (decision != Decision.ELIGIBLE) return decision;
        BigDecimal amount = order.paidAmount;
        return amount.compareTo(preview.amountSnapshot) == 0 ? Decision.ELIGIBLE : Decision.AMOUNT_CHANGED;
    }

    private static boolean hasCurrentFacts(RefundPreview preview) {
        return RULE_VERSION.equals(preview.ruleVersion) && preview.amountSnapshot != null
                && preview.decisionSnapshot != null;
    }

    public static boolean isDue(RefundPreview preview, LocalDateTime now) {
        return "ELIGIBLE".equals(preview.previewStatus) && preview.expiresAt != null
                && !preview.expiresAt.isAfter(now);
    }

    public static RefundPreviewStatus status(RefundPreview preview, LocalDateTime now) {
        if (preview == null) return new RefundPreviewStatus(true, false, false, null, "NOT_FOUND");
        String state = preview.previewStatus;
        String code = preview.terminalCode == null ? preview.decisionCode : preview.terminalCode;
        if (isDue(preview, now)) {
            state = "EXPIRED";
            code = "EXPIRED";
        } else if ("ELIGIBLE".equals(state) && !hasCurrentFacts(preview)) {
            state = "INVALIDATED";
            code = Decision.RULE_VERSION_CHANGED.name();
        }
        boolean valid = "ELIGIBLE".equals(state) && Boolean.TRUE.equals(preview.eligible)
                && preview.expiresAt != null;
        return new RefundPreviewStatus(true, true, valid,
                preview.expiresAt == null ? null : preview.expiresAt.toInstant(ZoneOffset.UTC), state, code);
    }

    /** 快照只保存核验所需字段。金额使用十进制字符串，时间统一为 UTC。 */
    public static Map<String, Object> snapshot(SalesOrder order, OrderLogistics logistics,
                                                LocalDateTime now, Decision decision) {
        Map<String, Object> snapshot = new LinkedHashMap<>();
        snapshot.put("schema_version", 1);
        snapshot.put("rule_version", RULE_VERSION);
        snapshot.put("checked_at", now.toInstant(ZoneOffset.UTC).toString());
        snapshot.put("order_status", order.orderStatus);
        snapshot.put("paid_amount", order.paidAmount == null ? null : order.paidAmount.toPlainString());
        snapshot.put("logistics_status", logistics == null ? null : logistics.logisticsStatus);
        snapshot.put("last_event_at", logistics == null || logistics.lastEventAt == null ? null
                : logistics.lastEventAt.toInstant(ZoneOffset.UTC).toString());
        snapshot.put("decision_code", decision.name());
        return snapshot;
    }

    public static Map<String, Object> previewResult(RefundPreview preview, SalesOrder order,
                                                    Decision decision, String token, RefundApplication existing) {
        Map<String, Object> result = new LinkedHashMap<>(Map.of("ok", true, "eligible", preview.eligible,
                "preview_id", preview.previewId, "decision_code", decision.name(), "reason",
                existing != null && "APPROVED".equals(existing.applicationStatus)
                        ? "此订单已有审核通过的全额模拟退款申请" : decision.message()));
        if (Boolean.TRUE.equals(preview.eligible)) {
            result.put("draft", Map.of("order_id", order.orderId, "item", order.itemName,
                    "reason", preview.reason, "notes", preview.notes, "amount", preview.amountSnapshot,
                    "amount_read_only", true, "preview_token", token,
                    "expires_at", preview.expiresAt.toInstant(ZoneOffset.UTC).toString(), "rule", RULE_SUMMARY));
        }
        if (existing != null) {
            result.put("existing_application", Map.of("refund_id", existing.refundId,
                    "status", applicationLabel(existing.applicationStatus), "amount", existing.amount,
                    "order_id", existing.orderId, "simulated", true));
        }
        return result;
    }

    public static Map<String, Object> refundResult(RefundApplication application, String kind) {
        return Map.ofEntries(Map.entry("ok", true), Map.entry("simulated", true),
                Map.entry("refund_id", application.refundId), Map.entry("user_id", application.customerId),
                Map.entry("order_id", application.orderId), Map.entry("reason", application.reason),
                Map.entry("notes", application.notes), Map.entry("amount", application.amount),
                Map.entry("status", applicationLabel(application.applicationStatus)),
                Map.entry("created_at", application.createdAt.toInstant(ZoneOffset.UTC).toString()),
                Map.entry("result_kind", kind));
    }

    private static String applicationLabel(String status) {
        return switch (status) {
            case "PENDING" -> "待处理";
            case "APPROVED" -> "审核通过";
            case "REJECTED" -> "审核驳回";
            default -> status;
        };
    }

    public static Map<String, Object> rejected(String status, String code, String message) {
        return Map.of("ok", false, "preview_status", status, "decision_code", code, "message", message);
    }

    public static Map<String, Object> cancellationResult(RefundPreview preview) {
        return Map.of("ok", true, "preview_id", preview.previewId, "preview_status", preview.previewStatus,
                "cancelled", "CANCELLED".equals(preview.previewStatus),
                "decision_code", preview.terminalCode == null ? preview.previewStatus : preview.terminalCode);
    }
}
