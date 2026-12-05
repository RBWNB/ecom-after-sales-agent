package edu.demo.aftersales.service.knowledge;

import static org.assertj.core.api.Assertions.assertThat;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 仅准许C99或K5明确独立验证库和对应Redis，防止测试或故障注入碰到演示资源。
 */
final class KnowledgeTestDatabase {
    private KnowledgeTestDatabase() {}
    static boolean k5() {return "true".equals(System.getenv("RUN_MYSQL_KNOWLEDGE_K5"));}
    static int redisPort() {return k5()?6349:6339;}
    static String redisContainer() {return k5()?"after-sales-knowledge-k5-verify-redis-1":"after-sales-knowledge-c99-redis-1";}
    static void assertIsolated(JdbcTemplate jdbc) throws Exception {
        try (var connection=jdbc.getDataSource().getConnection()) {
            assertThat(connection.getMetaData().getURL()).contains(k5()?"127.0.0.1:3349/after_sales_knowledge_k5_verify":"127.0.0.1:3339/after_sales_knowledge_c99");
        }
    }
}
