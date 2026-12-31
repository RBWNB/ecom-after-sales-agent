package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.BusinessNumber;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import edu.demo.aftersales.entity.TicketMatter;
import edu.demo.aftersales.entity.TicketSupplement;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 统一两种运行模式的工单请求规范化、快照版本兼容和安全回执投影。
 */
public final class TicketPayloads {
    public static final String CUSTOMER_ID = "demo-user";
    static final String OPERATION = "CREATE_TICKET";
    private static final Set<String> FACT_SOURCES = Set.of(
            "query_order", "query_logistics", "refund_preview", "submit_refund", "cancel_refund");
    private final ObjectMapper json;

    public TicketPayloads(ObjectMapper json) {
        this.json = json;
    }

    /** 固定本次工单操作的归属、快照及幂等摘要，入事务后不再从请求取值。 */
    public record Draft(String customerId, String orderId, String issueType, String priority,
                        String customerGoal, String contextSnapshot, String idempotencyKey,
                        String requestHash, String agentThreadId, String matterId,
                        String matterAction, String turnId, String refundId, String reception, String expectedTicketId) {}

    /** 个人中心明确提交的独立事项，无聊天会话，不进入实时接待队列。 */
    Draft warranty(String customer,String order,String key,String service,String note) {
        String goal="申请"+service+" · "+note;
        String snapshot=encode(Map.of("schema_version",2,
                "facts",List.of(Map.of("source","query_order","summary","订单 "+order+" 已签收，处于演示保修期",
                        "obtained_at",Instant.now().toString(),"turn_id",key)),
                "completed_actions",List.of("顾客已提交"+service+"申请"),
                "unresolved_issues",List.of(note),"next_action","核实"+service+"条件并告知顾客处理方案"));
        return new Draft(customer,order,"HUMAN_ASSISTANCE","NORMAL",goal,snapshot,key,
                digest(customer,order,goal,key),null,null,null,null,null,null,null);
    }

    public Draft draft(Map<String, Object> request) {
        requireCustomer(request);
        return draft(request, CUSTOMER_ID);
    }

    Draft draft(Map<String, Object> request, String customerId) {
        String key = required(request.get("idempotency_key"), 128, "幂等键");
        String orderId = optional(request.get("order_id"), 40, "订单号");
        String threadId = optional(request.get("agent_thread_id"), 80, "会话 ID");
        String type = switch (text(request.get("issue_type"), "投诉", 32)) {
            case "投诉", "COMPLAINT" -> "COMPLAINT";
            case "人工协助", "HUMAN_ASSISTANCE" -> "HUMAN_ASSISTANCE";
            default -> throw new IllegalArgumentException("工单类型只能为投诉或人工协助");
        };
        String goal = text(request.get("customer_goal"), "售后问题需要跟进", 500);
        String priority = "COMPLAINT".equals(type) || goal.contains("投诉") ? "HIGH" : "NORMAL";
        boolean matterRequest = request.containsKey("expected_ticket_id") || request.get("matter_id") != null || request.get("matter_action") != null
                || request.get("context_snapshot") != null;
        // 旧请求保留原摘要。新版必须明确接待策略，不能再用目标文本推断。
        String reception = null;
        if (request.containsKey("intent_version") || request.containsKey("reception")) {
            reception = required(request.get("reception"), 16, "接待方式");
            if (!Integer.valueOf(2).equals(request.get("intent_version")) || !matterRequest || orderId == null
                    || !("QUEUE".equals(reception) || "REGISTER_ONLY".equals(reception) && "COMPLAINT".equals(type))) {
                throw new IllegalArgumentException("接待方式无效");
            }
        }
        if (!matterRequest) {
            String snapshot = encode(legacySnapshot(request));
            return new Draft(customerId, orderId, type, priority, goal, snapshot, key,
                    digest(customerId, orderId, type, priority, goal, snapshot, threadId),
                    threadId, null, null, null, null, null, null);
        }
        threadId = required(threadId, 80, "会话 ID");
        String matterId = matterId(request.get("matter_id"));
        String action = required(request.get("matter_action"), 12, "事项动作");
        if (!"create".equals(action) && !"continue".equals(action)) {
            throw new IllegalArgumentException("工单事项动作无效");
        }
        String turnId = required(request.get("turn_id"), 80, "轮次 ID");
        String snapshot = encode(structuredSnapshot(request.get("context_snapshot")));
        String refundId = optional(request.get("refund_id"), 36, "退款申请号");
        String requestHash = refundId == null
                ? digest(customerId, orderId, type, priority, goal, snapshot, threadId, matterId, action, turnId)
                : digest(customerId, orderId, type, priority, goal, snapshot, threadId, matterId, action, turnId, refundId);
        String expected = optional(request.get("expected_ticket_id"), 40, "指定工单编号");
        if (request.containsKey("expected_ticket_id")) {
            if (expected == null || !"continue".equals(action))
                throw new IllegalArgumentException("指定工单只能补充已有事项");
            requestHash = digest(requestHash, "selected", expected);
        }
        if (reception != null) requestHash = digest(requestHash, "v2", reception);
        return new Draft(customerId, orderId, type, priority, goal, snapshot, key,
                requestHash, threadId, matterId, action, turnId, refundId, reception, expected);
    }

    public static String contextThread(Map<String, Object> request) {
        requireCustomer(request);
        return threadId(request);
    }

    static String threadId(Map<String, Object> request) {
        return required(request.get("agent_thread_id"), 80, "会话 ID");
    }

    private static void requireCustomer(Map<String, Object> request) {
        if (request == null || !CUSTOMER_ID.equals(request.get("user_id"))) {
            throw new IllegalArgumentException("演示用户无权操作工单");
        }
    }

    /** MySQL 在锁内校验，防止精确补充转为新建或误写后继工单。 */
    public static void requireSupplementTarget(ServiceTicket current, Draft draft) {
        if (draft.expectedTicketId() != null && (!draft.expectedTicketId().equals(current.ticketId)
                || !("PENDING".equals(current.status) || "PROCESSING".equals(current.status)))) {
            throw new IllegalArgumentException("指定工单已变化，请重新查询");
        }
    }

    public static void requireSameMatter(TicketMatter matter, Draft draft) {
        if (!Objects.equals(matter.customerId, draft.customerId())
                || !Objects.equals(matter.agentThreadId, draft.agentThreadId())
                || !Objects.equals(matter.orderId, draft.orderId())) {
            throw new IllegalArgumentException("工单事项与客户、会话或订单不匹配");
        }
    }

    void requireSameRequest(ServiceTicket previous, Draft draft) {
        if (draft.requestHash().equals(previous.requestHash)) return;
        // v1曾用无序Map编码事实字段。历史JSON按内容比较，保留其已确认的请求语义。
        if (draft.matterId() == null && previous.matterId == null
                && Objects.equals(previous.customerId, draft.customerId())
                && Objects.equals(previous.orderId, draft.orderId())
                && Objects.equals(previous.issueType, draft.issueType())
                && Objects.equals(previous.priority, draft.priority())
                && Objects.equals(previous.customerGoal, draft.customerGoal())
                && Objects.equals(previous.agentThreadId, draft.agentThreadId())
                && snapshot(previous.contextSnapshot).equals(snapshot(draft.contextSnapshot()))) {
            return;
        }
        throw new IllegalStateException("同一幂等键不能用于不同的工单内容");
    }

    public static ServiceTicket newTicket(Draft draft, String previousId, LocalDateTime now) {
        ServiceTicket ticket = new ServiceTicket();
        ticket.ticketId = BusinessNumber.next("TK");
        ticket.customerId = draft.customerId();
        ticket.orderId = draft.orderId();
        ticket.issueType = draft.issueType();
        ticket.priority = draft.priority();
        ticket.status = "PENDING";
        ticket.customerGoal = draft.customerGoal();
        ticket.contextSnapshot = draft.contextSnapshot();
        ticket.idempotencyKey = draft.idempotencyKey();
        ticket.requestHash = draft.requestHash();
        ticket.agentThreadId = draft.agentThreadId();
        ticket.matterId = draft.matterId();
        ticket.previousTicketId = previousId;
        ticket.createdAt = now;
        ticket.updatedAt = now;
        return ticket;
    }

    public static TicketMatter newMatter(Draft draft, LocalDateTime now) {
        TicketMatter matter = new TicketMatter();
        matter.matterId = draft.matterId();
        matter.customerId = draft.customerId();
        matter.orderId = draft.orderId();
        matter.agentThreadId = draft.agentThreadId();
        matter.originalGoal = draft.customerGoal();
        matter.createdAt = now;
        return matter;
    }

    public static TicketSupplement supplement(ServiceTicket ticket, Draft draft, LocalDateTime now) {
        TicketSupplement supplement = new TicketSupplement();
        supplement.supplementId = UUID.randomUUID().toString();
        supplement.ticketId = ticket.ticketId;
        supplement.turnId = draft.turnId();
        supplement.idempotencyKey = draft.idempotencyKey();
        supplement.customerGoal = draft.customerGoal();
        supplement.issueType = draft.issueType();
        supplement.contextSnapshot = draft.contextSnapshot();
        supplement.createdAt = now;
        return supplement;
    }

    public static Map<String, Object> receipt(ServiceTicket ticket, String resultKind, TicketSupplement supplement) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("ok", true);
        result.put("result_kind", resultKind);
        result.put("ticket_id", ticket.ticketId);
        result.put("status", displayStatus(ticket.status));
        result.put("matter_id", ticket.matterId);
        result.put("previous_ticket_id", ticket.previousTicketId);
        if (supplement != null) result.put("supplement_id", supplement.supplementId);
        return result;
    }

    public static Map<String, Object> matterSummary(ServiceTicket ticket, String originalGoal) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("matter_id", ticket.matterId);
        result.put("ticket_id", ticket.ticketId);
        result.put("status", displayStatus(ticket.status));
        result.put("order_id", ticket.orderId);
        result.put("customer_goal", originalGoal);
        return result;
    }

    public Map<String, Object> view(ServiceTicket ticket, List<TicketSupplement> supplements) {
        JsonNode snapshot = snapshot(ticket.contextSnapshot);
        List<String> facts = new ArrayList<>();
        for (JsonNode fact : snapshot.path("facts")) {
            String summary = fact.path("summary").asText("").trim();
            if (!summary.isEmpty()) facts.add(summary);
        }
        Map<String, Object> response = new LinkedHashMap<>();
        response.put("ok", true);
        response.put("ticket_id", ticket.ticketId);
        response.put("type", displayType(ticket.issueType));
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
        response.put("matter_id", ticket.matterId);
        response.put("previous_ticket_id", ticket.previousTicketId);
        response.put("supplements", supplements.stream().map(this::supplementView).toList());
        return response;
    }

    private Map<String, Object> supplementView(TicketSupplement item) {
        JsonNode value = snapshot(item.contextSnapshot);
        return Map.of("supplement_id", item.supplementId, "turn_id", item.turnId,
                "created_at", item.createdAt.atOffset(ZoneOffset.UTC).toString(),
                "customer_goal", item.customerGoal, "type", displayType(item.issueType),
                "facts", value.path("facts"), "completed_actions", value.path("completed_actions"),
                "unresolved_issues", value.path("unresolved_issues"), "next_action", value.path("next_action").asText(""));
    }

    public static String statusCode(String status) {
        if (status == null) throw new IllegalArgumentException("无效的工单状态");
        return switch (status) {
            case "待处理", "PENDING" -> "PENDING";
            case "处理中", "PROCESSING" -> "PROCESSING";
            case "已处理", "RESOLVED" -> "RESOLVED";
            default -> throw new IllegalArgumentException("无效的工单状态");
        };
    }

    public static void requireTransition(String previous, String next) {
        if (!("PENDING".equals(previous) && "PROCESSING".equals(next))
                && !("PROCESSING".equals(previous) && "RESOLVED".equals(next))) {
            throw new IllegalArgumentException("工单状态只能按“待处理 → 处理中 → 已处理”推进");
        }
    }

    static String displayStatus(String code) {
        return switch (code) {
            case "PENDING" -> "待处理";
            case "PROCESSING" -> "处理中";
            case "RESOLVED" -> "已处理";
            default -> throw new IllegalStateException("未知工单状态");
        };
    }

    private static String displayType(String type) {
        return "COMPLAINT".equals(type) ? "投诉" : "人工协助";
    }

    private Map<String, Object> legacySnapshot(Map<String, Object> request) {
        Map<String, Object> snapshot = new LinkedHashMap<>();
        snapshot.put("schema_version", 1);
        List<Map<String, String>> facts = new ArrayList<>();
        for (String summary : split(text(request.get("facts"), "尚无业务查询事实", 1000))) {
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
            Map<String, String> entry = new LinkedHashMap<>();
            entry.put("kind", kind);
            entry.put("source", source);
            entry.put("summary", summary);
            facts.add(entry);
        }
        snapshot.put("facts", facts);
        snapshot.put("completed_actions", split(text(request.get("completed_actions"), "Agent 已创建待处理事项", 500)));
        snapshot.put("unresolved_issues", split(text(request.get("unresolved_issues"), "待坐席继续核实", 500)));
        snapshot.put("next_action", text(request.get("next_action"), "联系用户核实并继续处理", 300));
        return snapshot;
    }

    private Map<String, Object> structuredSnapshot(Object raw) {
        if (!(raw instanceof Map<?, ?> value) || !Integer.valueOf(2).equals(value.get("schema_version"))) {
            throw new IllegalArgumentException("工单需要版本2的上下文快照");
        }
        List<Map<String, String>> facts = new ArrayList<>();
        for (Object item : boundedList(value.get("facts"), 8, "事实")) {
            if (!(item instanceof Map<?, ?> fact)) throw new IllegalArgumentException("工单事实格式无效");
            String source = required(fact.get("source"), 32, "事实来源");
            if (!FACT_SOURCES.contains(source)) throw new IllegalArgumentException("工单事实来源无效");
            String time = required(fact.get("obtained_at"), 40, "事实取得时间");
            try {
                time = Instant.parse(time).toString();
            } catch (DateTimeParseException invalid) {
                throw new IllegalArgumentException("工单事实取得时间无效");
            }
            Map<String, String> entry = new LinkedHashMap<>();
            entry.put("source", source);
            entry.put("summary", required(fact.get("summary"), 500, "事实摘要"));
            entry.put("obtained_at", time);
            entry.put("turn_id", required(fact.get("turn_id"), 80, "事实轮次"));
            facts.add(entry);
        }
        Map<String, Object> normalized = new LinkedHashMap<>();
        normalized.put("schema_version", 2);
        normalized.put("facts", facts);
        normalized.put("completed_actions", textList(value.get("completed_actions"), "完成动作"));
        normalized.put("unresolved_issues", textList(value.get("unresolved_issues"), "未解事项"));
        normalized.put("next_action", required(value.get("next_action"), 300, "下一步"));
        return normalized;
    }

    private static List<String> textList(Object value, String label) {
        return boundedList(value, 8, label).stream().map(item -> required(item, 300, label)).toList();
    }

    private static List<?> boundedList(Object value, int limit, String label) {
        if (!(value instanceof List<?> items) || items.size() > limit) {
            throw new IllegalArgumentException("工单" + label + "格式或数量无效");
        }
        return items;
    }

    private JsonNode snapshot(String value) {
        try {
            JsonNode result = json.readTree(value);
            int version = result == null ? 0 : result.path("schema_version").asInt();
            if (version != 1 && version != 2) throw new IllegalStateException("不支持的工单上下文版本");
            return result;
        } catch (JsonProcessingException malformed) {
            throw new IllegalStateException("工单上下文无法读取", malformed);
        }
    }

    private String encode(Map<String, Object> snapshot) {
        try {
            return json.writeValueAsString(snapshot);
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("无法构造工单上下文", failure);
        }
    }

    private static List<String> split(String text) {
        return Arrays.stream(text.split("；")).map(String::trim).filter(part -> !part.isEmpty()).toList();
    }

    private static String joined(JsonNode items) {
        List<String> values = new ArrayList<>();
        for (JsonNode item : items) {
            String text = item.asText("").trim();
            if (!text.isEmpty()) values.add(text);
        }
        return String.join("；", values);
    }

    private static String matterId(Object raw) {
        String value = required(raw, 36, "事项 ID");
        try {
            String normalized = UUID.fromString(value).toString();
            if (normalized.equalsIgnoreCase(value)) return normalized;
        } catch (IllegalArgumentException invalid) {
            // 统一返回稳定错误，不透传UUID解析内容。
        }
        throw new IllegalArgumentException("事项 ID 格式无效");
    }

    private static String optional(Object value, int limit, String label) {
        if (value == null) return null;
        if (!(value instanceof String raw)) throw new IllegalArgumentException(label + "格式无效");
        String text = raw.trim();
        if (text.isEmpty()) return null;
        if (text.length() > limit) throw new IllegalArgumentException(label + "过长");
        return text;
    }

    private static String required(Object value, int limit, String label) {
        String text = optional(value, limit, label);
        if (text == null) throw new IllegalArgumentException("缺少" + label);
        return text;
    }

    private static String text(Object value, String fallback, int limit) {
        String text = value == null ? fallback : String.valueOf(value).trim();
        if (text.isEmpty()) text = fallback;
        return text.length() <= limit ? text : text.substring(0, limit);
    }

    private static String digest(String... values) {
        StringBuilder framed = new StringBuilder();
        for (String value : values) {
            String safe = value == null ? "" : value;
            framed.append(safe.length()).append(':').append(safe);
        }
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(framed.toString().getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 不可用", impossible);
        }
    }
}
