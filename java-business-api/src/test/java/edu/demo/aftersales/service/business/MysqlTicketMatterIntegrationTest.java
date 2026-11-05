package edu.demo.aftersales.service.business;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 在显式S4独立库验证同事项并发、工单审计和失败事务的原子性。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named = "RUN_MYSQL_S4", matches = "true")
class MysqlTicketMatterIntegrationTest {
    @Autowired MysqlTicketService tickets;
    @Autowired JdbcTemplate jdbc;

    @DynamicPropertySource
    static void requireS4Database(DynamicPropertyRegistry registry) {
        String target = System.getenv("MYSQL_JDBC_URL");
        if (target == null || !target.matches("jdbc:mysql://(?:127\\.0\\.0\\.1|localhost):[0-9]+/after_sales_s4_[a-zA-Z0-9_]+(?:\\?[^\\s]*)?")) {
            throw new IllegalStateException("工单事项测试要求显式S4本地独立数据库");
        }
        registry.add("spring.datasource.url", () -> target);
    }

    @Test
    void serializesConcurrentFollowUpsAndReusesTheOneActiveTicket() throws Exception {
        String thread = "s4-" + UUID.randomUUID();
        String matter = UUID.randomUUID().toString();
        Map<String, Object> start = TicketMatterContractTest.request(thread, matter, "create", "初次联系人工");
        Map<String, Object> opened = tickets.createTicket(start);
        String original = (String) opened.get("ticket_id");
        tickets.updateTicketStatus(original, "PROCESSING");
        tickets.updateTicketStatus(original, "RESOLVED");

        Map<String, Object> first = TicketMatterContractTest.request(thread, matter, "continue", "后续情况一");
        Map<String, Object> second = TicketMatterContractTest.request(thread, matter, "continue", "后续情况二");
        CountDownLatch release = new CountDownLatch(1);
        try (var workers = Executors.newFixedThreadPool(2)) {
            var left = workers.submit(() -> {
                release.await();
                return tickets.createTicket(first);
            });
            var right = workers.submit(() -> {
                release.await();
                return tickets.createTicket(second);
            });
            release.countDown();
            Map<String, Object> leftResult = left.get(15, TimeUnit.SECONDS);
            Map<String, Object> rightResult = right.get(15, TimeUnit.SECONDS);
            assertThat(List.of(leftResult.get("result_kind"), rightResult.get("result_kind")))
                    .containsExactlyInAnyOrder("follow_up", "reused");
            assertThat(leftResult.get("ticket_id")).isEqualTo(rightResult.get("ticket_id"));
            assertThat(leftResult).containsEntry("previous_ticket_id", original);
            assertThat(rightResult).containsEntry("previous_ticket_id", original);
            assertThat(tickets.createTicket(first)).isEqualTo(leftResult);
            assertThat(tickets.createTicket(second)).isEqualTo(rightResult);
            assertThat(count("SELECT COUNT(*) FROM ticket_supplement WHERE ticket_id = ?", leftResult.get("ticket_id")))
                    .isEqualTo(1);
            assertThat(count("SELECT COUNT(*) FROM ticket_status_history WHERE ticket_id = ?", leftResult.get("ticket_id")))
                    .isEqualTo(1);
        }
        assertThat(count("SELECT COUNT(*) FROM service_ticket WHERE matter_id = ?", matter)).isEqualTo(2);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE agent_thread_id = ? AND operation_type = 'REUSE_TICKET'",
                thread)).isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE agent_thread_id = ? AND operation_type = 'CREATE_FOLLOW_UP_TICKET'",
                thread)).isEqualTo(1);
    }

    @Test
    void auditConflictRollsBackSupplementAndReceipt() {
        String thread = "s4-" + UUID.randomUUID();
        String matter = UUID.randomUUID().toString();
        Map<String, Object> opened = tickets.createTicket(TicketMatterContractTest.request(thread, matter, "create", "原诉求"));
        Map<String, Object> continuation = TicketMatterContractTest.request(thread, matter, "continue", "不能半写的补充");
        Object key = continuation.get("idempotency_key");
        jdbc.update("""
                INSERT INTO sys_operation_log (id, customer_id, operation_type, biz_type, result, request_id, created_at)
                VALUES (?, 'demo-user', 'REUSE_TICKET', 'SERVICE_TICKET', 'SUCCESS', ?, UTC_TIMESTAMP(6))
                """, UUID.randomUUID().toString(), key);
        assertThatThrownBy(() -> tickets.createTicket(continuation)).isInstanceOf(IllegalStateException.class);
        assertThat(count("SELECT COUNT(*) FROM ticket_supplement WHERE ticket_id = ?", opened.get("ticket_id"))).isZero();
        assertThat(count("SELECT COUNT(*) FROM business_operation_receipt WHERE idempotency_key = ?", key)).isZero();
        assertThat(count("SELECT COUNT(*) FROM ticket_status_history WHERE ticket_id = ?", opened.get("ticket_id")))
                .isEqualTo(1);
    }

    private long count(String sql, Object value) {
        return jdbc.queryForObject(sql, Long.class, value);
    }
}
