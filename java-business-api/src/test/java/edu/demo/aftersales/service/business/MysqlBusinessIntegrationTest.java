package edu.demo.aftersales.service.business;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.mapper.ServiceTicketMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.reactive.AutoConfigureWebTestClient;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.reactive.server.WebTestClient;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description MySQL业务集成测试，验证退款幂等、工单事务、调用日志和预检查询。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = "refund.expiry.enabled=false")
@AutoConfigureWebTestClient
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named = "RUN_MYSQL_BUSINESS", matches = "true")
class MysqlBusinessIntegrationTest {
    @Autowired WebTestClient client;
    @Autowired JdbcTemplate jdbc;
    @Autowired ServiceTicketMapper ticketMapper;
    @Autowired MysqlTicketService ticketService;
    @Autowired ObjectMapper json;

    @Test
    void verifiesBusinessRulesTicketSnapshotAndCallLogDeduplication() throws Exception {
        String refundOrderId = newRefundOrder();
        Map<String, Object> context = Map.of(
                "user_id", "demo-user", "order_id", refundOrderId,
                "agent_thread_id", "it-" + UUID.randomUUID());
        Map<String, Object> order = post("/internal/tools/orders/query", context);
        assertThat(order.get("status")).isEqualTo("待收货");
        Map<String, Object> logistics = post("/internal/tools/logistics/query", context);
        assertThat(((Number) logistics.get("stalled_days")).longValue()).isGreaterThanOrEqualTo(3);

        Map<String, Object> preview = post("/internal/tools/refunds/preview", Map.of(
                "user_id", context.get("user_id"), "order_id", context.get("order_id"),
                "agent_thread_id", context.get("agent_thread_id"),
                "reason", "物流长时间未更新", "notes", "待确认"));
        assertThat(preview.get("eligible")).isEqualTo(true);
        @SuppressWarnings("unchecked")
        Map<String, Object> draft = (Map<String, Object>) preview.get("draft");
        String refundKey = "business-refund-" + UUID.randomUUID();
        Map<String, Object> refundRequest = Map.of(
                "user_id", "demo-user", "order_id", refundOrderId,
                "preview_token", draft.get("preview_token"), "reason", "物流长时间未更新",
                "notes", "待确认", "idempotency_key", refundKey,
                "agent_thread_id", context.get("agent_thread_id"));
        Map<String, Object> refund = post("/internal/tools/refunds/submit", refundRequest);
        assertThat(post("/internal/tools/refunds/submit", refundRequest).get("refund_id"))
                .isEqualTo(refund.get("refund_id"));
        assertThat(count("SELECT COUNT(*) FROM refund_application WHERE idempotency_key = ?", refundKey))
                .isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'SUBMIT_REFUND' "
                + "AND request_id = ?", refundKey)).isEqualTo(1);
        String otherOrderId = "IT-" + UUID.randomUUID();
        jdbc.update("INSERT INTO sales_order (order_id, customer_id, item_name, paid_amount, "
                + "order_status, paid_at, created_at, updated_at) VALUES (?, 'demo-user', "
                + "'另一个订单', 50.00, 'WAITING_FOR_DELIVERY', UTC_TIMESTAMP(6), "
                + "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))", otherOrderId);
        try {
            Map<String, Object> changedOrder = new HashMap<>(refundRequest);
            changedOrder.put("order_id", otherOrderId);
            client.post().uri("/internal/tools/refunds/submit").bodyValue(changedOrder)
                    .exchange().expectStatus().isEqualTo(409);
            assertThat(count("SELECT COUNT(*) FROM refund_application WHERE idempotency_key = ?", refundKey))
                    .isEqualTo(1);
        } finally {
            jdbc.update("DELETE FROM sys_operation_log WHERE operation_type = 'SUBMIT_REFUND' "
                    + "AND biz_type = 'SALES_ORDER' AND biz_id = ?", otherOrderId);
            jdbc.update("DELETE FROM sales_order WHERE order_id = ?", otherOrderId);
        }

        String ticketKey = "business-ticket-" + UUID.randomUUID();
        Map<String, Object> ticketRequest = Map.of(
                "user_id", "demo-user", "order_id", "OD20261015001",
                "agent_thread_id", context.get("agent_thread_id"),
                "idempotency_key", ticketKey, "issue_type", "人工协助",
                "customer_goal", "请人工核实包裹", "facts", "订单 OD20261015001 / 待收货；物流：停滞 5 天",
                "completed_actions", "已查询订单；已查询物流", "unresolved_issues", "待坐席核实包裹",
                "next_action", "联系物流核实并回复用户");
        Map<String, Object> ticket = post("/internal/tools/tickets", ticketRequest);
        String ticketId = String.valueOf(ticket.get("ticket_id"));
        assertThat(ticket.get("status")).isEqualTo("待处理");
        assertThat(post("/internal/tools/tickets", ticketRequest).get("ticket_id")).isEqualTo(ticketId);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'CREATE_TICKET' "
                + "AND result = 'FAILED' AND agent_thread_id = ?",
                String.valueOf(context.get("agent_thread_id")))).isZero();
        Map<String, Object> conflictingTicket = new HashMap<>(ticketRequest);
        conflictingTicket.put("customer_goal", "同一幂等键对应的新诉求");
        client.post().uri("/internal/tools/tickets").bodyValue(conflictingTicket)
                .exchange().expectStatus().isEqualTo(409);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'CREATE_TICKET' "
                + "AND result = 'FAILED' AND agent_thread_id = ?",
                String.valueOf(context.get("agent_thread_id")))).isEqualTo(1);
        assertThat(json.readTree(ticketMapper.selectById(ticketId).contextSnapshot)
                .path("schema_version").asInt()).isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM ticket_status_history WHERE ticket_id = ?", ticketId))
                .isEqualTo(1);
        client.patch().uri("/api/tickets/{ticketId}/status", ticketId)
                .bodyValue(Map.of("status", "已处理")).exchange().expectStatus().isBadRequest();
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                + "'UPDATE_TICKET_STATUS' AND result = 'FAILED' AND biz_id = ?", ticketId))
                .isEqualTo(1);
        patchStatus(ticketId, "处理中");
        patchStatus(ticketId, "已处理");
        patchStatus(ticketId, "已处理");
        assertThat(count("SELECT COUNT(*) FROM ticket_status_history WHERE ticket_id = ?", ticketId))
                .isEqualTo(3);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                + "'UPDATE_TICKET_STATUS' AND result = 'FAILED' AND biz_id = ?", ticketId))
                .isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                + "'UPDATE_TICKET_STATUS' AND result = 'SUCCESS' AND biz_id = ?", ticketId))
                .isEqualTo(2);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'CREATE_TICKET' "
                + "AND request_id = ?", ticketKey)).isEqualTo(1);

        String turnId = UUID.randomUUID().toString();
        String callId = UUID.randomUUID().toString();
        String startedAt = Instant.now().minusMillis(100).toString();
        String finishedAt = Instant.now().toString();
        Map<String, Object> call = Map.ofEntries(
                Map.entry("call_id", callId), Map.entry("agent_thread_id", context.get("agent_thread_id")),
                Map.entry("turn_id", turnId), Map.entry("node_name", "evidence_check"),
                Map.entry("provider", "alibaba_model_studio"), Map.entry("model_name", "qwen-plus"),
                Map.entry("call_type", "EVIDENCE_CHECK"), Map.entry("duration_ms", 100),
                Map.entry("status", "FAILED"), Map.entry("error_code", "TIMEOUT"),
                Map.entry("error_message", "fake-secret-and-prompt"),
                Map.entry("started_at", startedAt), Map.entry("finished_at", finishedAt));
        Map<String, Object> firstBatch = post("/internal/telemetry/llm-calls/batch", Map.of("calls", List.of(call)));
        Map<String, Object> replayBatch = post("/internal/telemetry/llm-calls/batch", Map.of("calls", List.of(call)));
        assertThat(firstBatch.get("accepted")).isEqualTo(1);
        assertThat(replayBatch.get("duplicates")).isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM ai_llm_call_log WHERE turn_id = ?", turnId)).isEqualTo(1);
        String storedError = jdbc.queryForObject(
                "SELECT error_message FROM ai_llm_call_log WHERE call_id = ?", String.class, callId);
        assertThat(storedError).doesNotContain("fake-secret-and-prompt");
    }

    @Test
    void rejectsRefundWhenLogisticsChangesAfterPreviewWithoutPartialWrites() {
        String orderId = "IT-" + UUID.randomUUID();
        String key = "changed-logistics-" + UUID.randomUUID();
        jdbc.update("INSERT INTO sales_order (order_id, customer_id, item_name, paid_amount, "
                        + "order_status, paid_at, created_at, updated_at) VALUES (?, 'demo-user', "
                        + "'集成测试商品', 50.00, 'WAITING_FOR_DELIVERY', UTC_TIMESTAMP(6), "
                        + "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))", orderId);
        jdbc.update("INSERT INTO order_logistics (order_id, logistics_status, last_event_at, "
                        + "updated_at) VALUES (?, 'STALLED', UTC_TIMESTAMP(6) - INTERVAL 5 DAY, "
                        + "UTC_TIMESTAMP(6))", orderId);
        try {
            Map<String, Object> preview = post("/internal/tools/refunds/preview", Map.of(
                    "user_id", "demo-user", "order_id", orderId,
                    "reason", "物流长时间未更新", "notes", ""));
            assertThat(preview.get("eligible")).isEqualTo(true);
            @SuppressWarnings("unchecked")
            Map<String, Object> draft = (Map<String, Object>) preview.get("draft");
            jdbc.update("UPDATE order_logistics SET logistics_status = 'IN_TRANSIT', "
                    + "updated_at = UTC_TIMESTAMP(6) WHERE order_id = ?", orderId);

            client.post().uri("/internal/tools/refunds/submit")
                    .bodyValue(Map.of("user_id", "demo-user", "order_id", orderId,
                            "preview_token", draft.get("preview_token"),
                            "reason", "物流长时间未更新", "notes", "",
                            "idempotency_key", key))
                    .exchange().expectStatus().isEqualTo(409);
            assertThat(count("SELECT COUNT(*) FROM refund_application WHERE idempotency_key = ?", key))
                    .isZero();
            assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                    + "'SUBMIT_REFUND' AND result = 'FAILED' AND biz_type = 'SALES_ORDER' "
                    + "AND biz_id = ?", orderId)).isEqualTo(1);
            assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                    + "'SUBMIT_REFUND' AND result = 'SUCCESS' AND request_id = ?", key)).isZero();
            assertThat(jdbc.queryForObject("SELECT preview_status FROM refund_preview "
                    + "WHERE order_id = ?", String.class, orderId)).isEqualTo("INVALIDATED");
            assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type='INVALIDATE_REFUND_PREVIEW' "
                    + "AND biz_id=?", String.valueOf(preview.get("preview_id")))).isEqualTo(1);
        } finally {
            jdbc.update("DELETE FROM sys_operation_log WHERE operation_type = 'SUBMIT_REFUND' "
                    + "AND biz_type = 'SALES_ORDER' AND biz_id = ?", orderId);
            jdbc.update("DELETE FROM sys_operation_log WHERE biz_type = 'REFUND_APPLICATION' "
                    + "AND biz_id IN (SELECT refund_id FROM refund_application WHERE order_id = ?)", orderId);
            jdbc.update("DELETE FROM refund_application WHERE order_id = ?", orderId);
            jdbc.update("DELETE FROM refund_preview WHERE order_id = ?", orderId);
            jdbc.update("DELETE FROM order_logistics WHERE order_id = ?", orderId);
            jdbc.update("DELETE FROM sales_order WHERE order_id = ?", orderId);
        }
    }

    @Test
    void concurrentSameTicketRequestReplaysOneCommittedTicket() throws Exception {
        String key = "concurrent-ticket-" + UUID.randomUUID();
        String threadId = "it-" + UUID.randomUUID();
        Map<String, Object> request = Map.of(
                "user_id", "demo-user", "order_id", "OD20261015001",
                "agent_thread_id", threadId, "idempotency_key", key,
                "issue_type", "人工协助", "customer_goal", "请人工核实包裹");
        ExecutorService workers = Executors.newFixedThreadPool(2);
        CountDownLatch start = new CountDownLatch(1);
        try {
            Future<Map<String, Object>> first = workers.submit(() -> {
                start.await();
                return ticketService.createTicket(request);
            });
            Future<Map<String, Object>> second = workers.submit(() -> {
                start.await();
                return ticketService.createTicket(request);
            });
            start.countDown();
            Map<String, Object> left = first.get(15, TimeUnit.SECONDS);
            Map<String, Object> right = second.get(15, TimeUnit.SECONDS);
            assertThat(left.get("ticket_id")).isEqualTo(right.get("ticket_id"));
            assertThat(count("SELECT COUNT(*) FROM service_ticket WHERE idempotency_key = ?", key))
                    .isEqualTo(1);
            assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                    + "'CREATE_TICKET' AND result = 'SUCCESS' AND request_id = ?", key))
                    .isEqualTo(1);
            assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = "
                    + "'CREATE_TICKET' AND result = 'FAILED' AND agent_thread_id = ?", threadId))
                    .isZero();
        } finally {
            workers.shutdownNow();
            jdbc.update("DELETE FROM sys_operation_log WHERE operation_type = 'CREATE_TICKET' "
                    + "AND agent_thread_id = ?", threadId);
            jdbc.update("DELETE FROM ticket_status_history WHERE ticket_id IN "
                    + "(SELECT ticket_id FROM service_ticket WHERE idempotency_key = ?)", key);
            jdbc.update("DELETE FROM service_ticket WHERE idempotency_key = ?", key);
        }
    }

    @Test
    void previewStatusIsReadOnlyAndDerivesExpiryWithoutChangingStoredLifecycle() {
        String threadId = "metadata-" + UUID.randomUUID();
        Map<String, Object> context = Map.of("user_id", "demo-user", "order_id", newRefundOrder(),
                "agent_thread_id", threadId);
        try {
            Map<String, Object> preview = post("/internal/tools/refunds/preview", context);
            @SuppressWarnings("unchecked")
            Map<String, Object> draft = (Map<String, Object>) preview.get("draft");
            Map<String, Object> statusRequest = new HashMap<>(context);
            statusRequest.put("preview_token", draft.get("preview_token"));
            Map<String, Object> available = post("/internal/tools/refunds/preview-status", statusRequest);
            assertThat(available.get("exists")).isEqualTo(true);
            assertThat(available.get("valid")).isEqualTo(true);
            assertThat(Instant.parse(String.valueOf(available.get("expires_at"))))
                    .isEqualTo(Instant.parse(String.valueOf(draft.get("expires_at"))));
            assertThat(available).doesNotContainKey("preview_token").doesNotContainKey("token_hash");

            jdbc.update("UPDATE refund_preview SET expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE "
                    + "WHERE agent_thread_id = ?", threadId);
            Map<String, Object> expired = post("/internal/tools/refunds/preview-status", statusRequest);
            assertThat(expired.get("exists")).isEqualTo(true);
            assertThat(expired.get("valid")).isEqualTo(false);
            assertThat(expired.get("preview_status")).isEqualTo("EXPIRED");
            assertThat(jdbc.queryForObject("SELECT preview_status FROM refund_preview "
                    + "WHERE agent_thread_id = ?", String.class, threadId)).isEqualTo("ELIGIBLE");
            assertThat(count("SELECT COUNT(*) FROM refund_preview WHERE agent_thread_id = ?", threadId)).isEqualTo(1);
            assertThat(count("SELECT COUNT(*) FROM refund_application WHERE agent_thread_id = ?", threadId)).isZero();
        } finally {
            jdbc.update("DELETE FROM refund_preview WHERE agent_thread_id = ?", threadId);
        }
    }

    private String newRefundOrder() {
        String orderId = "IT-" + UUID.randomUUID();
        jdbc.update("INSERT INTO sales_order(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at) "
                + "VALUES (?,'demo-user','独立退款测试订单',50.00,'WAITING_FOR_DELIVERY',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",
                orderId);
        jdbc.update("INSERT INTO order_logistics(order_id,logistics_status,last_event_at,updated_at) "
                + "VALUES (?,'STALLED',UTC_TIMESTAMP(6) - INTERVAL 5 DAY,UTC_TIMESTAMP(6))", orderId);
        return orderId;
    }

    private Map<String, Object> post(String path, Object body) {
        @SuppressWarnings("unchecked")
        Map<String, Object> result = client.post().uri(path).bodyValue(body)
                .exchange().expectStatus().isOk().expectBody(Map.class).returnResult().getResponseBody();
        assertThat(result).isNotNull();
        return result;
    }

    private void patchStatus(String ticketId, String status) {
        client.patch().uri("/api/tickets/{ticketId}/status", ticketId)
                .bodyValue(Map.of("status", status)).exchange().expectStatus().isOk();
    }

    private int count(String sql, String key) {
        return jdbc.queryForObject(sql, Integer.class, key);
    }
}
