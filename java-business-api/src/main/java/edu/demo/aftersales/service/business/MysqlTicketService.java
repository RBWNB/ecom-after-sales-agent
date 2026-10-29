package edu.demo.aftersales.service.business;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import edu.demo.aftersales.mapper.ServiceTicketMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 处理 MySQL 工单请求、并发重试及上下文投影，保持与内存演示一致的响应格式。
 */
@Service
@Profile("business-mysql")
public class MysqlTicketService {
    private static final Logger LOGGER = LoggerFactory.getLogger(MysqlTicketService.class);
    private static final int MAX_CREATE_ATTEMPTS = 5;
    static final String DEMO_CUSTOMER_ID = "demo-user";

    private final ServiceTicketMapper ticketMapper;
    private final MysqlTicketTransaction transaction;
    private final FailedBusinessAudit failedAudit;
    private final ObjectMapper objectMapper;

    public MysqlTicketService(ServiceTicketMapper ticketMapper, MysqlTicketTransaction transaction,
                              FailedBusinessAudit failedAudit, ObjectMapper objectMapper) {
        this.ticketMapper = ticketMapper;
        this.transaction = transaction;
        this.failedAudit = failedAudit;
        this.objectMapper = objectMapper;
    }

    public Map<String, Object> createTicket(Map<String, Object> request) {
        ServiceTicket ticket;
        try {
            ticket = createWithRetry(toDraft(request));
        } catch (RuntimeException failure) {
            recordCreateFailure(request, failure);
            throw failure;
        }
        return toResponse(ticket);
    }

    private ServiceTicket createWithRetry(TicketDraft draft) {
        RuntimeException lastConflict = null;
        for (int attempt = 0; attempt < MAX_CREATE_ATTEMPTS; attempt++) {
            try {
                return transaction.create(draft);
            } catch (DuplicateKeyException | PessimisticLockingFailureException race) {
                // The transaction proxy has completed its rollback before control
                // reaches here, so the lookup and the next attempt use fresh reads.
                lastConflict = race;
                ServiceTicket existing = ticketMapper.selectOne(new QueryWrapper<ServiceTicket>()
                        .eq("customer_id", draft.customerId())
                        .eq("idempotency_key", draft.idempotencyKey()));
                if (existing != null) {
                    ensureSameRequest(existing, draft.requestHash());
                    return existing;
                }
                if (attempt + 1 < MAX_CREATE_ATTEMPTS) {
                    java.util.concurrent.locks.LockSupport.parkNanos((attempt + 1L) * 20_000_000L);
                }
            }
        }
        throw new IllegalStateException("工单创建发生并发冲突，请稍后重试", lastConflict);
    }

    public List<Map<String, Object>> listTickets() {
        return ticketMapper.selectList(new QueryWrapper<ServiceTicket>()
                        .eq("customer_id", DEMO_CUSTOMER_ID)
                        .orderByDesc("created_at", "ticket_id"))
                .stream().map(this::toResponse).toList();
    }

    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        ServiceTicket ticket;
        try {
            if (ticketId == null || ticketId.isBlank()) {
                throw new IllegalArgumentException("缺少工单编号");
            }
            if (nextStatus == null) {
                throw new IllegalArgumentException("无效的工单状态");
            }
            String code = switch (nextStatus) {
                case "待处理", "PENDING" -> "PENDING";
                case "处理中", "PROCESSING" -> "PROCESSING";
                case "已处理", "RESOLVED" -> "RESOLVED";
                default -> throw new IllegalArgumentException("无效的工单状态");
            };
            ticket = transaction.advanceStatus(ticketId, code);
        } catch (RuntimeException failure) {
            recordStatusFailure(ticketId, failure);
            throw failure;
        }
        return toResponse(ticket);
    }

    private void recordCreateFailure(Map<String, Object> request, RuntimeException failure) {
        String orderId = requestField(request, "order_id");
        try {
            failedAudit.record("CREATE_TICKET", orderId == null ? "SERVICE_TICKET" : "SALES_ORDER",
                    orderId, requestField(request, "agent_thread_id"), failure);
        } catch (RuntimeException auditFailure) {
            LOGGER.warn("建单失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    private void recordStatusFailure(String ticketId, RuntimeException failure) {
        try {
            failedAudit.record("UPDATE_TICKET_STATUS", "SERVICE_TICKET", ticketId, null, failure);
        } catch (RuntimeException auditFailure) {
            LOGGER.warn("工单状态失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    private String requestField(Map<String, Object> request, String name) {
        Object value = request == null ? null : request.get(name);
        return value instanceof String text ? text : null;
    }

    static void ensureSameRequest(ServiceTicket existing, String requestHash) {
        if (!requestHash.equals(existing.requestHash)) {
            throw new IllegalStateException("同一幂等键不能用于不同的工单内容");
        }
    }

    private TicketDraft toDraft(Map<String, Object> request) {
        if (request == null || !DEMO_CUSTOMER_ID.equals(String.valueOf(request.get("user_id")))) {
            throw new IllegalArgumentException("演示用户无权创建该工单");
        }
        String key = optionalBounded(request.get("idempotency_key"), 128, "幂等键");
        if (key == null) throw new IllegalArgumentException("缺少幂等键");
        String orderId = optionalBounded(request.get("order_id"), 40, "订单号");
        String threadId = optionalBounded(request.get("agent_thread_id"), 80, "会话 ID");
        String rawIssueType = text(request.get("issue_type"), "投诉", 32);
        String issueType = switch (rawIssueType) {
            case "投诉", "COMPLAINT" -> "COMPLAINT";
            case "人工协助", "HUMAN_ASSISTANCE" -> "HUMAN_ASSISTANCE";
            default -> throw new IllegalArgumentException("工单类型只能为投诉或人工协助");
        };
        String goal = text(request.get("customer_goal"), "售后问题需要跟进", 500);
        String facts = text(request.get("facts"), "尚无业务查询事实", 1000);
        String completed = text(request.get("completed_actions"), "Agent 已创建待处理事项", 500);
        String unresolved = text(request.get("unresolved_issues"), "待坐席继续核实", 500);
        String nextAction = text(request.get("next_action"), "联系用户核实并继续处理", 300);
        String priority = "COMPLAINT".equals(issueType) || goal.contains("投诉") ? "HIGH" : "NORMAL";

        Map<String, Object> snapshot = new LinkedHashMap<>();
        snapshot.put("schema_version", 1);
        snapshot.put("facts", factEntries(facts));
        snapshot.put("completed_actions", splitSummary(completed));
        snapshot.put("unresolved_issues", splitSummary(unresolved));
        snapshot.put("next_action", nextAction);
        String snapshotJson;
        try {
            snapshotJson = objectMapper.writeValueAsString(snapshot);
        } catch (JsonProcessingException impossible) {
            throw new IllegalStateException("无法构造工单上下文", impossible);
        }
        String requestHash = sha256(frame(DEMO_CUSTOMER_ID, orderId, issueType, priority,
                goal, snapshotJson, threadId));
        return new TicketDraft(DEMO_CUSTOMER_ID, orderId, issueType, priority, goal,
                snapshotJson, key, requestHash, threadId);
    }

    private List<Map<String, String>> factEntries(String facts) {
        List<Map<String, String>> entries = new ArrayList<>();
        for (String summary : splitSummary(facts)) {
            String kind = "note";
            String source = "agent_summary";
            if (summary.startsWith("订单 ")) {
                kind = "order";
                source = "query_order";
            } else if (summary.startsWith("物流：")) {
                kind = "logistics";
                source = "query_logistics";
            } else if (summary.startsWith("退款预检：")) {
                kind = "refund_preview";
                source = "refund_preview";
            }
            entries.add(Map.of("kind", kind, "source", source, "summary", summary));
        }
        return entries;
    }

    private List<String> splitSummary(String text) {
        return java.util.Arrays.stream(text.split("；"))
                .map(String::trim).filter(part -> !part.isEmpty()).toList();
    }

    private Map<String, Object> toResponse(ServiceTicket ticket) {
        JsonNode snapshot;
        try {
            snapshot = objectMapper.readTree(ticket.contextSnapshot);
        } catch (JsonProcessingException malformed) {
            throw new IllegalStateException("工单上下文无法读取", malformed);
        }
        if (snapshot == null || snapshot.path("schema_version").asInt() != 1) {
            throw new IllegalStateException("不支持的工单上下文版本");
        }
        List<String> facts = new ArrayList<>();
        for (JsonNode fact : snapshot.path("facts")) {
            String summary = fact.path("summary").asText("").trim();
            if (!summary.isEmpty()) facts.add(summary);
        }
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("ok", true);
        response.put("ticket_id", ticket.ticketId);
        response.put("type", "COMPLAINT".equals(ticket.issueType) ? "投诉" : "人工协助");
        response.put("priority", "HIGH".equals(ticket.priority) ? "高" : "普通");
        response.put("status", displayStatus(ticket.status));
        response.put("user_id", ticket.customerId);
        response.put("order_id", ticket.orderId);
        response.put("customer_goal", ticket.customerGoal);
        response.put("facts", String.join("；", facts));
        response.put("completed_actions", joined(snapshot.path("completed_actions")));
        response.put("unresolved_issues", joined(snapshot.path("unresolved_issues")));
        response.put("next_action", snapshot.path("next_action").asText(""));
        response.put("created_at", ticket.createdAt.atOffset(ZoneOffset.UTC).toString());
        response.put("updated_at", ticket.updatedAt.atOffset(ZoneOffset.UTC).toString());
        return response;
    }

    private String joined(JsonNode values) {
        List<String> parts = new ArrayList<>();
        for (JsonNode value : values) {
            String text = value.asText("").trim();
            if (!text.isEmpty()) parts.add(text);
        }
        return String.join("；", parts);
    }

    private String displayStatus(String code) {
        return switch (code) {
            case "PENDING" -> "待处理";
            case "PROCESSING" -> "处理中";
            case "RESOLVED" -> "已处理";
            default -> throw new IllegalStateException("未知工单状态：" + code);
        };
    }

    private String optionalBounded(Object value, int maxLength, String label) {
        if (value == null) return null;
        String normalized = String.valueOf(value).trim();
        if (normalized.isEmpty()) return null;
        if (normalized.length() > maxLength) {
            throw new IllegalArgumentException(label + "超过 " + maxLength + " 个字符");
        }
        return normalized;
    }

    private String text(Object value, String fallback, int maxLength) {
        String normalized = value == null ? fallback : String.valueOf(value).trim();
        if (normalized.isEmpty()) normalized = fallback;
        return normalized.length() <= maxLength ? normalized : normalized.substring(0, maxLength);
    }

    private String frame(String... values) {
        StringBuilder framed = new StringBuilder();
        for (String value : values) {
            String safe = value == null ? "" : value;
            framed.append(safe.length()).append(':').append(safe);
        }
        return framed.toString();
    }

    private String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    /** 经过规范化并计算请求摘要的工单事务输入。 */
    record TicketDraft(String customerId, String orderId, String issueType, String priority,
                       String customerGoal, String contextSnapshot, String idempotencyKey,
                       String requestHash, String agentThreadId) {}
}
