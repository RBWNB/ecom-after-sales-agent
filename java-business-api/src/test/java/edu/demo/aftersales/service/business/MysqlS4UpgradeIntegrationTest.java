package edu.demo.aftersales.service.business;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import edu.demo.aftersales.config.DatabaseMigrations;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import java.util.regex.Pattern;

import org.flywaydb.core.Flyway;
import org.flywaydb.core.api.MigrationVersion;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 在全新独立库合成V5业务历史后迁至V7，检查原始记录、迁移校验和与新增约束。
 */
@EnabledIfEnvironmentVariable(named = "RUN_MYSQL_S4_UPGRADE", matches = "true")
class MysqlS4UpgradeIntegrationTest {
    private static final Pattern LOCAL_TARGET = Pattern.compile(
            "jdbc:mysql://(?:127\\.0\\.0\\.1|localhost):([0-9]{1,5})/(after_sales_s4_verify_[a-zA-Z0-9_]{1,40})(?:\\?([^\\s]*))?");
    private static final Set<String> JDBC_OPTIONS = Set.of("useUnicode=true", "characterEncoding=utf8",
            "serverTimezone=UTC", "connectionTimeZone=UTC", "sslMode=DISABLED", "allowPublicKeyRetrieval=true");
    private static final String OLD_CHECKSUMS = """
            SELECT version, script, checksum, success FROM flyway_schema_history
            WHERE version IN ('1', '2', '3', '4', '5') ORDER BY installed_rank
            """;
    private static final String OLD_PREVIEWS = """
            SELECT preview_id, customer_id, order_id, eligible, amount_snapshot, rule_version, reason, notes,
                   token_hash, preview_status, created_at, expires_at, consumed_at, agent_thread_id
            FROM refund_preview ORDER BY preview_id
            """;
    private static final String OLD_APPLICATION = """
            SELECT refund_id, preview_id, customer_id, order_id, reason, notes, amount, application_status,
                   idempotency_key, request_hash, agent_thread_id, created_at, updated_at
            FROM refund_application
            """;
    private static final String OLD_TICKET = """
            SELECT ticket_id, customer_id, order_id, issue_type, priority, status, customer_goal,
                   context_snapshot, idempotency_key, request_hash, agent_thread_id, created_at, updated_at
            FROM service_ticket
            """;
    private static final String SECOND_PENDING = """
            INSERT INTO refund_application (refund_id, preview_id, customer_id, order_id, reason, notes,
                                            amount, application_status, idempotency_key, request_hash, created_at, updated_at)
            VALUES ('20000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002',
                    'demo-user', 'OD20261015001', '验证不同预检的约束', '', 199.00, 'PENDING',
                    'upgrade-duplicate-pending', REPEAT('d', 64), UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """;

    @Test
    void upgradesFromV5WithLegacyDataAndKeepsOldBindingsConservative() throws SQLException {
        String url = Objects.requireNonNull(System.getenv("MYSQL_JDBC_URL"), "要求显式 MYSQL_JDBC_URL");
        String schema = requireLocalS4Target(url);
        String user = Objects.requireNonNull(System.getenv("MYSQL_USER"), "要求显式 MYSQL_USER");
        String password = Objects.requireNonNull(System.getenv("MYSQL_PASSWORD"), "要求显式 MYSQL_PASSWORD");
        try (var connection = DriverManager.getConnection(url, user, password);
             var statement = connection.createStatement()) {
            assertThat(rows(statement, "SELECT DATABASE()")).containsExactly(List.of(schema));
            assertThat(rows(statement, "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"))
                    .as("仅允许全新、未迁移的S4升级验收库")
                    .containsExactly(List.of("0"));

            assertThat(migrate(url, user, password, schema, "5")).isEqualTo(5);
            insertLegacyFixtures(statement);
            var checksums = rows(statement, OLD_CHECKSUMS);
            var previews = rows(statement, OLD_PREVIEWS);
            var application = rows(statement, OLD_APPLICATION);
            var ticket = rows(statement, OLD_TICKET);
            var history = rows(statement, "SELECT * FROM ticket_status_history");
            assertThat(checksums).hasSize(5);
            assertThat(previews).hasSize(2);
            assertThat(application).hasSize(1);
            assertThat(ticket).hasSize(1);
            assertThat(history).hasSize(1);

            assertThat(migrate(url, user, password, schema, "7")).isEqualTo(2);
            assertThat(rows(statement, OLD_CHECKSUMS)).isEqualTo(checksums);
            assertThat(rows(statement, OLD_PREVIEWS)).isEqualTo(previews);
            assertThat(rows(statement, OLD_APPLICATION)).isEqualTo(application);
            assertThat(rows(statement, OLD_TICKET)).isEqualTo(ticket);
            assertThat(rows(statement, "SELECT * FROM ticket_status_history")).isEqualTo(history);
            assertThat(rows(statement, "SELECT COUNT(*) FROM service_ticket WHERE matter_id IS NULL AND previous_ticket_id IS NULL"))
                    .containsExactly(List.of("1"));
            assertThat(rows(statement, "SELECT COUNT(*) FROM refund_preview WHERE decision_snapshot IS NULL AND confirmation_snapshot IS NULL"))
                    .containsExactly(List.of("2"));
            for (String table : List.of("ticket_matter", "ticket_supplement", "business_operation_receipt")) {
                assertThat(rows(statement, "SELECT COUNT(*) FROM " + table)).containsExactly(List.of("0"));
            }
            assertThat(rows(statement, "SELECT pending_order_id FROM refund_application"))
                    .containsExactly(List.of("OD20261015001"));
            assertThatThrownBy(() -> statement.executeUpdate(SECOND_PENDING))
                    .isInstanceOfSatisfying(SQLException.class, failure -> {
                        assertThat(failure.getErrorCode()).isEqualTo(1062);
                        assertThat(failure.getMessage()).contains("uk_refund_application_pending_order");
                    });
            assertThat(rows(statement, OLD_APPLICATION)).isEqualTo(application);
            assertThat(rows(statement, """
                    SELECT COUNT(*) FROM information_schema.STATISTICS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'service_ticket'
                    AND INDEX_NAME = 'uk_service_ticket_open_matter' AND NON_UNIQUE = 0
                    """)).containsExactly(List.of("1"));
        }
    }

    private static String requireLocalS4Target(String url) {
        var target = LOCAL_TARGET.matcher(url);
        if (!target.matches() || Integer.parseInt(target.group(1)) < 1 || Integer.parseInt(target.group(1)) > 65535) {
            throw new IllegalStateException("升级测试要求本地 after_sales_s4_verify_ 独立库");
        }
        String options = target.group(3);
        if (options != null) {
            for (String option : options.split("&", -1)) {
                if (!JDBC_OPTIONS.contains(option)) throw new IllegalStateException("升级测试的JDBC参数未通过白名单");
            }
        }
        return target.group(2);
    }

    private static int migrate(String url, String user, String password, String schema, String version) {
        return Flyway.configure().dataSource(url, user, password).locations("classpath:db")
                .resourceProvider(DatabaseMigrations.resources(false))
                .schemas(schema).defaultSchema(schema).createSchemas(false).cleanDisabled(true)
                .target(MigrationVersion.fromVersion(version)).load().migrate().migrationsExecuted;
    }

    private static void insertLegacyFixtures(Statement statement) throws SQLException {
        statement.executeUpdate("""
                INSERT INTO refund_preview (preview_id, customer_id, order_id, eligible, amount_snapshot, rule_version,
                                            reason, notes, token_hash, preview_status, created_at, expires_at,
                                            consumed_at, agent_thread_id)
                VALUES ('10000000-0000-4000-8000-000000000001', 'demo-user', 'OD20261015001', TRUE, 199.00,
                        'legacy-v1', '合成历史预检', '', REPEAT('a', 64), 'CONSUMED',
                        '2026-11-05 01:00:00.123456', '2026-11-05 01:05:00.123456',
                        '2026-11-05 01:01:00.123456', 'upgrade-legacy'),
                       ('10000000-0000-4000-8000-000000000002', 'demo-user', 'OD20261015001', TRUE, 199.00,
                        'legacy-v1', '合成未消费预检', '', REPEAT('b', 64), 'ELIGIBLE',
                        '2026-11-05 01:00:00.123456', '2026-11-05 01:05:00.123456', NULL, 'upgrade-legacy')
                """);
        statement.executeUpdate("""
                INSERT INTO refund_application (refund_id, preview_id, customer_id, order_id, reason, notes, amount,
                                                application_status, idempotency_key, request_hash, agent_thread_id,
                                                created_at, updated_at)
                VALUES ('20000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001',
                        'demo-user', 'OD20261015001', '合成历史申请', '', 199.00, 'PENDING', 'upgrade-legacy-refund',
                        REPEAT('c', 64), 'upgrade-legacy', '2026-11-05 01:01:00.123456', '2026-11-05 01:01:00.123456')
                """);
        statement.executeUpdate("""
                INSERT INTO service_ticket (ticket_id, customer_id, order_id, issue_type, priority, status,
                                            customer_goal, context_snapshot, idempotency_key, request_hash,
                                            agent_thread_id, created_at, updated_at)
                VALUES ('TK-upgrade-v1', 'demo-user', 'OD20261015001', 'HUMAN_ASSISTANCE', 'NORMAL', 'PENDING',
                        '合成历史工单', '{"schema_version":1,"facts":[{"kind":"note","source":"agent_summary","summary":"原始事实"}],"completed_actions":[],"unresolved_issues":["待核实"],"next_action":"联系客户"}',
                        'upgrade-legacy-ticket', REPEAT('e', 64), 'upgrade-legacy',
                        '2026-11-05 01:02:00.123456', '2026-11-05 01:02:00.123456')
                """);
        statement.executeUpdate("""
                INSERT INTO ticket_status_history (history_id, ticket_id, from_status, to_status, actor_type, remark, created_at)
                VALUES ('30000000-0000-4000-8000-000000000001', 'TK-upgrade-v1', NULL, 'PENDING', 'SYSTEM',
                        '合成历史状态记录', '2026-11-05 01:02:00.123456')
                """);
    }

    private static List<List<String>> rows(Statement statement, String sql) throws SQLException {
        try (var result = statement.executeQuery(sql)) {
            int columns = result.getMetaData().getColumnCount();
            List<List<String>> values = new ArrayList<>();
            while (result.next()) {
                List<String> row = new ArrayList<>(columns);
                for (int i = 1; i <= columns; i++) row.add(result.getString(i));
                values.add(row);
            }
            return values;
        }
    }
}
