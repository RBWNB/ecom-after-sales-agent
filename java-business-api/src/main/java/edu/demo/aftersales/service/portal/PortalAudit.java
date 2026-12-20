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
        String agent = exchange.getRequest().getHeaders().getFirst("User-Agent");
        String family = browser(agent);
        jdbc.update("""
                INSERT INTO log_login
                (id, account_id, username, role, action, result, fail_code, ip_address, browser, user_agent, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, UTC_TIMESTAMP(6))
                """, UUID.randomUUID().toString(), account == null ? null : account.id(), username,
                account == null ? null : account.role(), action, failure == null ? "SUCCESS" : "FAILED",
                failure, address, family, clientSummary(agent, family));
    }

    // 请求头可伪造，禁止截取原文、版本号或设备型号作为日志字段。
    private static String clientSummary(String agent, String family) {
        if (agent == null || agent.isBlank()) return null;
        String ua = agent.toLowerCase(Locale.ROOT);
        String os = ua.contains("android") ? "Android"
                : ua.contains("iphone") || ua.contains("ipad") ? "iOS"
                : ua.contains("windows") ? "Windows" : ua.contains("macintosh") ? "macOS"
                : ua.contains("linux") ? "Linux" : "未知系统";
        String device = ua.contains("mobile") || os.equals("iOS") || os.equals("Android")
                ? "移动端" : os.equals("未知系统") ? "未知设备" : "桌面端";
        return family + " · " + os + " · " + device;
    }

    private static String browser(String agent) {
        if (agent == null) return null;
        String value = agent.toLowerCase(Locale.ROOT);
        if (value.contains("edg/")) return "Edge";
        if (value.contains("firefox/")) return "Firefox";
        if (value.contains("chrome/") || value.contains("crios/")) return "Chrome";
        if (value.contains("safari/")) return "Safari";
        return "Other";
    }

    public static void operation(JdbcTemplate jdbc, String actor, String customer, String action, String module,
                                 String target, String thread, String failure) {
        jdbc.update("""
                INSERT INTO log_operation
                (id, actor_id, customer_id, operation_type, biz_type, biz_id, result, agent_thread_id, fail_code, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, UTC_TIMESTAMP(6))
                """, UUID.randomUUID().toString(), actor, customer, action, module, target,
                failure == null ? "SUCCESS" : "FAILED", thread, failure);
    }
}
