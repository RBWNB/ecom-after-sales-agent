package edu.demo.aftersales.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 使用内存数据实现售后演示业务，模拟查询、退款确认和工单流转，不连接真实支付或物流。
 */
@Service
@Profile("!business-mysql")
public class DemoBusinessService implements BusinessService {
    public static final String USER_ID = "demo-user";
    public static final String ORDER_ID = "OD20261015001";
    private static final BigDecimal PAID_AMOUNT = new BigDecimal("199.00");
    private static final int LOGISTICS_STALLED_DAYS = 5;
    private final Map<String, Map<String, Object>> refundsByKey = new ConcurrentHashMap<>();
    private final Map<String, Ticket> ticketsByKey = new ConcurrentHashMap<>();
    private final Map<String, Ticket> ticketsById = new ConcurrentHashMap<>();
    private final Map<String, RefundPreview> refundPreviews = new ConcurrentHashMap<>();

    /** 内存中的演示预检归属与到期信息。 */
    private record RefundPreview(String userId, String orderId, Instant expiresAt) {}

    /** 内存工单快照，保留坐席跟进所需的目标、事实与处理进度。 */
    private static final class Ticket {
        private final String ticketId;
        private final String type;
        private final String priority;
        private final String userId;
        private final String orderId;
        private final String customerGoal;
        private final String facts;
        private final String completedActions;
        private final String unresolvedIssues;
        private final String nextAction;
        private final String createdAt;
        private volatile String status = "待处理";
        private volatile String updatedAt;

        private Ticket(String ticketId, String type, String priority, String userId, String orderId,
                       String customerGoal, String facts, String completedActions, String unresolvedIssues,
                       String nextAction, String createdAt) {
            this.ticketId = ticketId;
            this.type = type;
            this.priority = priority;
            this.userId = userId;
            this.orderId = orderId;
            this.customerGoal = customerGoal;
            this.facts = facts;
            this.completedActions = completedActions;
            this.unresolvedIssues = unresolvedIssues;
            this.nextAction = nextAction;
            this.createdAt = createdAt;
            this.updatedAt = createdAt;
        }

        private String createdAt() {
            return createdAt;
        }

        private Map<String, Object> toMap() {
            return Map.ofEntries(
                    Map.entry("ok", true),
                    Map.entry("ticket_id", ticketId),
                    Map.entry("type", type),
                    Map.entry("priority", priority),
                    Map.entry("status", status),
                    Map.entry("user_id", userId),
                    Map.entry("order_id", orderId),
                    Map.entry("customer_goal", customerGoal),
                    Map.entry("facts", facts),
                    Map.entry("completed_actions", completedActions),
                    Map.entry("unresolved_issues", unresolvedIssues),
                    Map.entry("next_action", nextAction),
                    Map.entry("created_at", createdAt),
                    Map.entry("updated_at", updatedAt)
            );
        }
    }

    public Map<String, Object> queryOrder(Map<String, Object> request) {
        assertOwnedOrder(request);
        return Map.of(
                "ok", true,
                "order_id", ORDER_ID,
                "item", "无线耳机",
                "paid_amount", PAID_AMOUNT,
                "status", "待收货",
                "paid_at", "2026-10-10T10:20:00+08:00"
        );
    }

    public Map<String, Object> queryLogistics(Map<String, Object> request) {
        assertOwnedOrder(request);
        return Map.of(
                "ok", true,
                "order_id", ORDER_ID,
                "status", "运输中断",
                "stalled_days", LOGISTICS_STALLED_DAYS,
                "summary", "包裹运输中断，物流轨迹已连续 5 天未更新"
        );
    }

    public Map<String, Object> previewRefund(Map<String, Object> request) {
        assertOwnedOrder(request);
        boolean eligible = LOGISTICS_STALLED_DAYS >= 3;
        if (!eligible) {
            return Map.of("ok", true, "eligible", false, "reason", "物流停滞未达到退款预检条件");
        }
        String reason = boundedText(request.get("reason"), "物流长时间未更新", 60);
        String notes = boundedText(request.get("notes"), "", 200);
        String previewToken = UUID.randomUUID().toString();
        Instant expiresAt = Instant.now().plusSeconds(300);
        refundPreviews.put(previewToken, new RefundPreview(USER_ID, ORDER_ID, expiresAt));
        return Map.of(
                "ok", true,
                "eligible", true,
                "reason", "物流连续停滞满 3 天，符合模拟退款申请条件",
                "draft", Map.of(
                        "order_id", ORDER_ID,
                        "item", "无线耳机",
                        "reason", reason,
                        "notes", notes,
                        "amount", PAID_AMOUNT,
                        "amount_read_only", true,
                        "preview_token", previewToken,
                        "expires_at", expiresAt.toString(),
                        "rule", "物流停滞满 3 天可申请，退款金额按已支付金额计算"
                )
        );
    }

    @Override
    public RefundPreviewStatus previewRefundStatus(Map<String, Object> request) {
        assertOwnedOrder(request);
        String token = boundedText(request.get("preview_token"), "", 64);
        if (token.isBlank()) throw new IllegalArgumentException("缺少退款预检凭据");
        RefundPreview preview = refundPreviews.get(token);
        if (preview == null || !USER_ID.equals(preview.userId()) || !ORDER_ID.equals(preview.orderId())) {
            return new RefundPreviewStatus(true, false, false, null, "NOT_FOUND");
        }
        boolean valid = preview.expiresAt().isAfter(Instant.now());
        return new RefundPreviewStatus(true, true, valid, preview.expiresAt(), valid ? "ELIGIBLE" : "EXPIRED");
    }

    public Map<String, Object> submitRefund(Map<String, Object> request) {
        assertOwnedOrder(request);
        String key = boundedText(request.get("idempotency_key"), "", 128);
        if (key.isBlank()) throw new IllegalArgumentException("缺少幂等键");
        Map<String, Object> existing = refundsByKey.get(key);
        if (existing != null) return existing;
        String reason = boundedText(request.get("reason"), "", 60);
        String notes = boundedText(request.get("notes"), "", 200);
        if (reason.isBlank()) throw new IllegalArgumentException("退款原因不能为空");
        String previewToken = boundedText(request.get("preview_token"), "", 64);
        RefundPreview preview = refundPreviews.get(previewToken);
        if (preview == null || preview.expiresAt().isBefore(Instant.now())) {
            throw new IllegalStateException("退款预检已失效，请重新校验后确认");
        }
        if (!USER_ID.equals(preview.userId()) || !ORDER_ID.equals(preview.orderId())) {
            throw new IllegalArgumentException("退款确认与预检的用户或订单不匹配");
        }
        if (LOGISTICS_STALLED_DAYS < 3) throw new IllegalStateException("当前物流状态不符合模拟退款规则");
        Map<String, Object> result = refundsByKey.computeIfAbsent(key, ignored -> Map.of(
                "ok", true,
                "simulated", true,
                "refund_id", "RF-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase(),
                "user_id", USER_ID,
                "order_id", ORDER_ID,
                "reason", reason,
                "notes", notes,
                "amount", PAID_AMOUNT,
                "status", "待处理",
                "created_at", Instant.now().toString()
        ));
        refundPreviews.remove(previewToken);
        return result;
    }

    public Map<String, Object> createTicket(Map<String, Object> request) {
        assertOwnedOrder(request);
        String key = boundedText(request.get("idempotency_key"), "", 128);
        if (key.isBlank()) throw new IllegalArgumentException("缺少幂等键");
        String issueType = boundedText(request.get("issue_type"), "投诉", 20);
        String customerGoal = boundedText(request.get("customer_goal"), "售后问题需要跟进", 500);
        String facts = boundedText(request.get("facts"), "尚无业务查询事实", 1000);
        String actions = boundedText(request.get("completed_actions"), "Agent 已创建待处理事项", 500);
        String unresolved = boundedText(request.get("unresolved_issues"), "待坐席继续核实", 500);
        String nextAction = boundedText(request.get("next_action"), "联系物流核实并继续处理", 300);
        Ticket ticket = ticketsByKey.computeIfAbsent(key, ignored -> {
            String createdAt = Instant.now().toString();
            String priority = issueType.contains("投诉") || customerGoal.contains("投诉") ? "高" : "普通";
            Ticket created = new Ticket(
                    "TK-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase(),
                    issueType, priority, USER_ID, ORDER_ID, customerGoal, facts, actions, unresolved, nextAction, createdAt
            );
            ticketsById.put(created.ticketId, created);
            return created;
        });
        return ticket.toMap();
    }

    public List<Map<String, Object>> listTickets() {
        return ticketsByKey.values().stream()
                .sorted(Comparator.comparing(Ticket::createdAt).reversed())
                .map(Ticket::toMap)
                .toList();
    }

    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        Ticket ticket = ticketsById.get(ticketId);
        if (ticket == null) throw new NoSuchElementException("找不到工单 " + ticketId);
        synchronized (ticket) {
            if (ticket.status.equals(nextStatus)) return ticket.toMap();
            boolean validTransition = ("待处理".equals(ticket.status) && "处理中".equals(nextStatus))
                    || ("处理中".equals(ticket.status) && "已处理".equals(nextStatus));
            if (!validTransition) throw new IllegalArgumentException("工单状态只能按“待处理 → 处理中 → 已处理”推进");
            ticket.status = nextStatus;
            ticket.updatedAt = Instant.now().toString();
            return ticket.toMap();
        }
    }

    private void assertOwnedOrder(Map<String, Object> request) {
        String userId = String.valueOf(request.getOrDefault("user_id", ""));
        String orderId = String.valueOf(request.getOrDefault("order_id", ""));
        if (!USER_ID.equals(userId) || !ORDER_ID.equals(orderId)) {
            throw new IllegalArgumentException("演示用户无权访问该订单");
        }
    }

    private String boundedText(Object value, String fallback, int maxLength) {
        if (value == null) return fallback;
        String normalized = String.valueOf(value).trim();
        return normalized.length() <= maxLength ? normalized : normalized.substring(0, maxLength);
    }
}
