package edu.demo.aftersales.service.business;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import edu.demo.aftersales.service.RefundPolicy;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.reactive.AutoConfigureWebTestClient;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.reactive.server.WebTestClient;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 在专用 S4 MySQL 实例核对退款快照、并发终态、回执和审计原子性。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = "refund.expiry.enabled=false")
@AutoConfigureWebTestClient
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named = "RUN_MYSQL_S4", matches = "true")
class S4RefundIntegrationTest {
    @Autowired MysqlBusinessService business;
    @Autowired MysqlRefundTransaction transactions;
    @Autowired JdbcTemplate jdbc;
    @Autowired WebTestClient client;

    @DynamicPropertySource
    static void requireIndependentDatabase(DynamicPropertyRegistry properties) {
        String url = System.getenv("MYSQL_JDBC_URL");
        if (url == null || !url.matches("jdbc:mysql://127\\.0\\.0\\.1:[0-9]+/after_sales_s4_verify_[a-z0-9_]+(?:\\?[^\\r\\n]*)?")) {
            throw new IllegalStateException("S4集成测试需要明确的本地独立验证库");
        }
        properties.add("spring.datasource.url", () -> url);
    }

    @Test
    void persistsBusinessIneligibilityWithoutIssuingACredential() {
        Map<String, Object> closed = order("DELIVERED", false);
        Map<String, Object> rejected = business.previewRefund(closed);
        assertThat(rejected).containsEntry("ok", true).containsEntry("eligible", false)
                .containsEntry("decision_code", "ORDER_STATUS").doesNotContainKey("draft");
        assertThat(count("SELECT COUNT(*) FROM refund_preview WHERE order_id=? AND preview_status='INELIGIBLE' "
                + "AND token_hash IS NULL AND expires_at IS NULL AND decision_snapshot IS NOT NULL", closed.get("order_id")))
                .isEqualTo(1);
        assertThat(audits("PREVIEW_REFUND", rejected.get("preview_id"))).isEqualTo(1);

        Map<String, Object> missingFacts = order("WAITING_FOR_DELIVERY", false);
        assertThat(business.previewRefund(missingFacts)).containsEntry("ok", false)
                .containsEntry("decision_code", "FACTS_UNAVAILABLE").doesNotContainKey("draft");
        assertThat(count("SELECT COUNT(*) FROM refund_preview WHERE order_id=?", missingFacts.get("order_id"))).isZero();
    }

    @Test
    void readOnlyExpiryAndCancelReplayRecordExactlyOneTransition() {
        Map<String, Object> context = order("WAITING_FOR_DELIVERY", true);
        Map<String, Object> due = business.previewRefund(context);
        Map<String, Object> dueRequest = confirm(context, due);
        jdbc.update("UPDATE refund_preview SET expires_at=UTC_TIMESTAMP(6) WHERE preview_id=?", due.get("preview_id"));
        assertThat(business.previewRefundStatus(dueRequest).previewStatus()).isEqualTo("EXPIRED");
        assertThat(previewState(due)).isEqualTo("ELIGIBLE");
        assertThat(transactions.expireBatch(32)).isGreaterThanOrEqualTo(1);
        assertThat(previewState(due)).isEqualTo("EXPIRED");
        assertThat(business.cancelRefund(dueRequest)).containsEntry("cancelled", false)
                .containsEntry("preview_status", "EXPIRED");
        assertThat(audits("EXPIRE_REFUND_PREVIEW", due.get("preview_id"))).isEqualTo(1);

        Map<String, Object> next = business.previewRefund(context);
        Map<String, Object> nextRequest = confirm(context, next);
        Map<String, Object> cancelled = business.cancelRefund(nextRequest);
        assertThat(cancelled).containsEntry("cancelled", true);
        assertThat(business.cancelRefund(nextRequest)).isEqualTo(cancelled);
        assertThat(business.submitRefund(nextRequest)).containsEntry("decision_code", "CANCELLED");
        assertThat(audits("CANCEL_REFUND_PREVIEW", next.get("preview_id"))).isEqualTo(1);
    }

    @Test
    void amountAndRuleChangesCommitInvalidationAndBothSnapshots() {
        Map<String, Object> context = order("WAITING_FOR_DELIVERY", true);
        Map<String, Object> preview = business.previewRefund(context);
        jdbc.update("UPDATE sales_order SET paid_amount=65.00 WHERE order_id=?", context.get("order_id"));
        client.post().uri("/internal/tools/refunds/submit").bodyValue(confirm(context, preview))
                .exchange().expectStatus().isEqualTo(409)
                .expectBody().jsonPath("$.decision_code").isEqualTo("AMOUNT_CHANGED");
        assertThat(previewState(preview)).isEqualTo("INVALIDATED");
        assertThat(audits("INVALIDATE_REFUND_PREVIEW", preview.get("preview_id"))).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT JSON_UNQUOTE(JSON_EXTRACT(decision_snapshot,'$.paid_amount')) "
                + "FROM refund_preview WHERE preview_id=?", String.class, preview.get("preview_id"))).isEqualTo("50.00");
        assertThat(jdbc.queryForObject("SELECT JSON_UNQUOTE(JSON_EXTRACT(confirmation_snapshot,'$.paid_amount')) "
                + "FROM refund_preview WHERE preview_id=?", String.class, preview.get("preview_id"))).isEqualTo("65.00");

        Map<String, Object> legacy = business.previewRefund(context);
        jdbc.update("UPDATE refund_preview SET rule_version='STALLED-3D-1' WHERE preview_id=?", legacy.get("preview_id"));
        Map<String, Object> request = confirm(context, legacy);
        assertThat(business.previewRefundStatus(request).valid()).isFalse();
        assertThat(business.submitRefund(request)).containsEntry("decision_code", "RULE_VERSION_CHANGED");
        assertThat(previewState(legacy)).isEqualTo("INVALIDATED");
    }

    @Test
    void racingDifferentPreviewsCreateExactlyOnePendingApplicationAndReplay() throws Exception {
        Map<String, Object> context = order("WAITING_FOR_DELIVERY", true);
        Map<String, Object> first = confirm(context, business.previewRefund(context));
        Map<String, Object> second = confirm(context, business.previewRefund(context));
        List<Map<String, Object>> outcomes = race(() -> business.submitRefund(first), () -> business.submitRefund(second));
        assertThat(outcomes).extracting(result -> result.get("result_kind"))
                .containsExactlyInAnyOrder("created", "already_exists");
        Object refundId = outcomes.getFirst().get("refund_id");
        assertThat(outcomes).extracting(result -> result.get("refund_id")).containsOnly(refundId);
        assertThat(count("SELECT COUNT(*) FROM refund_application WHERE order_id=? AND application_status='PENDING'",
                context.get("order_id"))).isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM refund_preview WHERE order_id=? AND preview_status='CONSUMED'",
                context.get("order_id"))).isEqualTo(1);
        String unusedPreviewId = jdbc.queryForObject("SELECT preview_id FROM refund_preview "
                + "WHERE order_id=? AND preview_status='ELIGIBLE'", String.class, context.get("order_id"));
        assertThatThrownBy(() -> jdbc.update("INSERT INTO refund_application(refund_id,preview_id,customer_id,"
                        + "order_id,reason,notes,amount,application_status,idempotency_key,request_hash,created_at,updated_at) "
                        + "SELECT ?,?,customer_id,order_id,reason,notes,amount,'PENDING',?,request_hash,created_at,updated_at "
                        + "FROM refund_application WHERE refund_id=?",
                UUID.randomUUID().toString(), unusedPreviewId, UUID.randomUUID().toString(), refundId))
                .isInstanceOf(DuplicateKeyException.class);
        assertThat(business.previewRefund(context)).containsEntry("decision_code", "ALREADY_HAS_PENDING")
                .doesNotContainKey("draft");

        jdbc.update("UPDATE sales_order SET paid_amount=75.00 WHERE order_id=?", context.get("order_id"));
        assertThat(business.submitRefund(first)).isEqualTo(outcomes.getFirst());
        assertThat(business.submitRefund(second)).isEqualTo(outcomes.getLast());
        assertThat(audits("SUBMIT_REFUND", refundId)).isEqualTo(1);
        assertThat(audits("REFUND_ALREADY_EXISTS", refundId)).isEqualTo(1);
        Map<String, Object> changed = new HashMap<>(second);
        changed.put("notes", "不同请求");
        assertThatThrownBy(() -> business.submitRefund(changed)).isInstanceOf(IllegalStateException.class);
    }

    @Test
    void racingCancelAndConfirmHaveOneTerminalOutcome() throws Exception {
        Map<String, Object> context = order("WAITING_FOR_DELIVERY", true);
        Map<String, Object> preview = business.previewRefund(context);
        Map<String, Object> request = confirm(context, preview);
        List<Map<String, Object>> results = race(() -> business.cancelRefund(request), () -> business.submitRefund(request));
        if (Boolean.TRUE.equals(results.getFirst().get("cancelled"))) {
            assertThat(results.getLast()).containsEntry("decision_code", "CANCELLED");
            assertThat(previewState(preview)).isEqualTo("CANCELLED");
            assertThat(count("SELECT COUNT(*) FROM refund_application WHERE order_id=?", context.get("order_id"))).isZero();
        } else {
            assertThat(results.getFirst()).containsEntry("preview_status", "CONSUMED");
            assertThat(results.getLast()).containsEntry("result_kind", "created");
            assertThat(previewState(preview)).isEqualTo("CONSUMED");
            assertThat(count("SELECT COUNT(*) FROM refund_application WHERE order_id=?", context.get("order_id"))).isEqualTo(1);
        }
    }

    @Test
    void failingAuditRollsBackApplicationConsumptionAndReceipt() {
        Map<String, Object> context = order("WAITING_FOR_DELIVERY", true);
        Map<String, Object> preview = business.previewRefund(context);
        Map<String, Object> request = confirm(context, preview);
        Object key = request.get("idempotency_key");
        jdbc.update("INSERT INTO sys_operation_log(id,customer_id,operation_type,biz_type,result,request_id,created_at) "
                + "VALUES (?,'demo-user','SUBMIT_REFUND','SALES_ORDER','FAILED',?,UTC_TIMESTAMP(6))",
                UUID.randomUUID().toString(), key);
        assertThatThrownBy(() -> business.submitRefund(request)).isInstanceOf(DuplicateKeyException.class);
        assertThat(previewState(preview)).isEqualTo("ELIGIBLE");
        assertThat(count("SELECT COUNT(*) FROM refund_application WHERE order_id=?", context.get("order_id"))).isZero();
        assertThat(count("SELECT COUNT(*) FROM business_operation_receipt WHERE idempotency_key=?", key)).isZero();
    }

    private Map<String, Object> order(String status, boolean logistics) {
        String orderId = "S4-" + UUID.randomUUID();
        jdbc.update("INSERT INTO sales_order(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at) "
                + "VALUES (?,'demo-user','S4验证订单',50.00,?,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))", orderId, status);
        if (logistics) {
            jdbc.update("INSERT INTO order_logistics(order_id,logistics_status,last_event_at,updated_at) "
                    + "VALUES (?,'STALLED',UTC_TIMESTAMP(6) - INTERVAL 4 DAY,UTC_TIMESTAMP(6))", orderId);
        }
        return Map.of("user_id", "demo-user", "order_id", orderId, "agent_thread_id", "s4-" + UUID.randomUUID());
    }

    private Map<String, Object> confirm(Map<String, Object> context, Map<String, Object> preview) {
        assertThat(preview.get("eligible")).isEqualTo(true);
        Map<?, ?> draft = (Map<?, ?>) preview.get("draft");
        assertThat(draft.get("rule")).isEqualTo(RefundPolicy.RULE_SUMMARY);
        Map<String, Object> request = new HashMap<>(context);
        request.put("preview_token", draft.get("preview_token"));
        request.put("reason", "S4合成确认");
        request.put("idempotency_key", "s4-" + UUID.randomUUID());
        return request;
    }

    private List<Map<String, Object>> race(Callable<Map<String, Object>> first,
                                           Callable<Map<String, Object>> second) throws Exception {
        ExecutorService workers = Executors.newFixedThreadPool(2);
        CountDownLatch start = new CountDownLatch(1);
        try {
            Future<Map<String, Object>> left = workers.submit(() -> { start.await(); return first.call(); });
            Future<Map<String, Object>> right = workers.submit(() -> { start.await(); return second.call(); });
            start.countDown();
            return List.of(left.get(15, TimeUnit.SECONDS), right.get(15, TimeUnit.SECONDS));
        } finally {
            workers.shutdownNow();
        }
    }

    private String previewState(Map<String, Object> preview) {
        return jdbc.queryForObject("SELECT preview_status FROM refund_preview WHERE preview_id=?",
                String.class, preview.get("preview_id"));
    }

    private int audits(String operation, Object id) {
        return jdbc.queryForObject("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type=? AND biz_id=?",
                Integer.class, operation, id);
    }

    private int count(String sql, Object value) {
        return jdbc.queryForObject(sql, Integer.class, value);
    }
}
