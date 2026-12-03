package edu.demo.aftersales.service.portal;

import java.util.Locale;
import java.util.UUID;

import edu.demo.aftersales.entity.PortalAccount;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ServerWebExchange;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 写入登录及明确列入审计的操作，只保留白名单元数据，由调用方控制事务。
 */
public final class PortalAudit {
    private PortalAudit() {}

    public static void login(JdbcTemplate jdbc, PortalAccount account, String attempted, String action,
                             String failure, ServerWebExchange exchange) {
        var remote = exchange.getRequest().getRemoteAddress();
        String address = remote == null || remote.getAddress() == null
                ? null : remote.getAddress().getHostAddress().split("%", 2)[0];
        String username = account == null ? attempted : account.username();
        jdbc.update("""
                INSERT INTO sys_login_log
                (id, account_id, username, role, action, result, fail_code, ip_address, browser, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, UTC_TIMESTAMP(6))
                """, UUID.randomUUID().toString(), account == null ? null : account.id(), username,
                account == null ? null : account.role(), action, failure == null ? "SUCCESS" : "FAILED",
                failure, address, browser(exchange.getRequest().getHeaders().getFirst("User-Agent")));
    }

    private static String browser(String agent) {
        if (agent == null) return null;
        String value = agent.toLowerCase(Locale.ROOT);
        if (value.contains("edg/")) return "Edge";
        if (value.contains("firefox/")) return "Firefox";
        if (value.contains("chrome/")) return "Chrome";
        if (value.contains("safari/")) return "Safari";
        return "Other";
    }

    public static void operation(JdbcTemplate jdbc, String actor, String customer, String action, String module,
                                 String target, String thread, String failure) {
        jdbc.update("""
                INSERT INTO sys_operation_log
                (id, actor_id, customer_id, operation_type, biz_type, biz_id, result, agent_thread_id, fail_code, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, UTC_TIMESTAMP(6))
                """, UUID.randomUUID().toString(), actor, customer, action, module, target,
                failure == null ? "SUCCESS" : "FAILED", thread, failure);
    }
}
