package edu.demo.aftersales.service.portal;

import edu.demo.aftersales.service.business.LiveHandoffs;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;

import cn.dev33.satoken.stp.StpUtil;
import edu.demo.aftersales.entity.PortalAccount;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 管理持久账号与 Sa-Token 会话绑定，调用方将数据库和口令工作调度到 JDBC 线程。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class PortalAccounts {
    public static final String CUSTOMER = "CUSTOMER";
    public static final String AGENT = "AGENT";
    public static final String ADMIN = "ADMIN";
    private static final String COLUMNS =
            "account_id, username, display_name, role, customer_id, enabled, session_generation";
    private static final String VALID_USERNAME = "[a-z0-9][a-z0-9._-]{2,63}";
    private final JdbcTemplate jdbc;
    private final String dummyHash = PortalPasswords.encode(UUID.randomUUID().toString());

    private final LiveHandoffs handoffs;
    private final edu.demo.aftersales.service.business.RefundReviews reviews;

    public PortalAccounts(JdbcTemplate jdbc, LiveHandoffs handoffs,
                          edu.demo.aftersales.service.business.RefundReviews reviews) {
        this.reviews = reviews;
        this.handoffs = handoffs;
        this.jdbc = jdbc;
    }

    public void bootstrapAdmin(String username, String password) {
        if (Objects.requireNonNull(jdbc.queryForObject(
                "SELECT COUNT(*) FROM portal_account WHERE role = ?", Integer.class, ADMIN)) != 0) {
            return;
        }
        if (password == null || password.length() < 12 || password.length() > 128 || password.isBlank()) {
            throw new IllegalStateException("首次 Sa-Token 启动须设置管理员口令");
        }
        insert(username, "系统管理员", password, ADMIN, null);
    }

    public String login(String username, String password) {
        LoginRow row = jdbc.query("SELECT " + COLUMNS + ", password_hash FROM portal_account WHERE username = ?",
                (rs, number) -> new LoginRow(account(rs), rs.getString("password_hash")),
                username.strip().toLowerCase(Locale.ROOT)).stream().findFirst().orElse(null);
        boolean valid = PortalPasswords.matches(password, row == null ? dummyHash : row.passwordHash());
        if (!valid || row == null || !row.account().enabled()) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "账号或口令无效");
        }
        return StpUtil.getStpLogic().createLoginSession(row.account().loginId());
    }

    public PortalAccount authenticate(String token) {
        Object identifier = StpUtil.getStpLogic().getLoginIdByToken(token);
        if (!(identifier instanceof String loginId) || loginId.length() != 73 || loginId.charAt(36) != '/') {
            return null;
        }
        return jdbc.query("SELECT " + COLUMNS + " FROM portal_account "
                        + "WHERE account_id = ? AND session_generation = ? AND enabled = TRUE",
                (rs, number) -> account(rs), loginId.substring(0, 36), loginId.substring(37))
                .stream().findFirst().orElse(null);
    }

    public void logout(String token) {
        if (token != null) {
            StpUtil.getStpLogic().logoutByTokenValue(token);
        }
    }

    public List<PortalAccount> list(int offset, int limit) {
        return jdbc.query("SELECT " + COLUMNS + " FROM portal_account WHERE role IN (?, ?) "
                        + "ORDER BY username LIMIT ? OFFSET ?", (rs, number) -> account(rs),
                CUSTOMER, AGENT, limit, offset);
    }

    public List<Map<String, Object>> unboundCustomers() {
        return jdbc.query("SELECT c.customer_id, c.display_name FROM customer_account c "
                        + "LEFT JOIN portal_account p ON p.customer_id = c.customer_id "
                        + "WHERE p.account_id IS NULL ORDER BY c.customer_id LIMIT 100",
                (rs, number) -> Map.of("customer_id", rs.getString("customer_id"),
                        "display_name", rs.getString("display_name")));
    }

    @Transactional
    public PortalAccount create(String username, String name, String password, String role, String customerId) {
        if (CUSTOMER.equals(role)) {
            if (customerId == null) {
                customerId = "customer-" + UUID.randomUUID();
                jdbc.update("INSERT INTO customer_account (customer_id, display_name, status, created_at) "
                            + "VALUES (?, ?, 'ACTIVE', UTC_TIMESTAMP(6))", customerId, name.strip());
            } else {
                requireCustomer(customerId);
            }
        } else if (!AGENT.equals(role) || customerId != null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择客户或坐席及对应账号资料");
        }
        return insert(username, name, password, role, customerId);
    }

    @Transactional
    public void setEnabled(String id, boolean enabled) {
        // A fresh generation prevents an old token waking up after re-enablement.
        int changed = jdbc.update("UPDATE portal_account SET enabled = ?, session_generation = ? "
                        + "WHERE account_id = ? AND role IN (?, ?) AND enabled <> ?",
                enabled, UUID.randomUUID().toString(), id, CUSTOMER, AGENT, enabled);
        if (changed > 0 && !enabled) {
            handoffs.requeueDisabled(id);
            reviews.releaseDisabled(id);
        }
        if (changed == 0 && jdbc.queryForList(
                "SELECT account_id FROM portal_account WHERE account_id = ? AND role IN (?, ?)",
                String.class, id, CUSTOMER, AGENT).isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "账号不存在");
        }
    }

    public String firstOrder(String customerId) {
        return jdbc.queryForList("SELECT order_id FROM sales_order WHERE customer_id = ? ORDER BY order_id LIMIT 1",
                String.class, customerId).stream().findFirst().orElse(null);
    }

    public void requireCustomer(String customerId) {
        if (customerId == null || jdbc.queryForList("SELECT customer_id FROM customer_account WHERE customer_id = ?",
                String.class, customerId).stream().noneMatch(customerId::equals)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "客户不存在");
        }
    }

    public void recordHistoryRead(String actorId, String customerId, String threadId) {
        jdbc.update("INSERT INTO sys_operation_log "
                        + "(id, actor_id, customer_id, operation_type, biz_type, biz_id, result, agent_thread_id, created_at) "
                        + "VALUES (?, ?, ?, 'PORTAL_HISTORY_READ', 'CONVERSATION', ?, 'SUCCESS', ?, UTC_TIMESTAMP(6))",
                UUID.randomUUID().toString(), actorId, customerId, threadId == null ? customerId : threadId, threadId);
    }

    private PortalAccount insert(String username, String name, String password, String role, String customerId) {
        String normalized = username.strip().toLowerCase(Locale.ROOT);
        if (!normalized.matches(VALID_USERNAME)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "账号名须由字母、数字、点、横线或下划线组成");
        }
        PortalAccount account = new PortalAccount(UUID.randomUUID().toString(), normalized, name.strip(), role,
                customerId, true, UUID.randomUUID().toString());
        try {
            jdbc.update("INSERT INTO portal_account (" + COLUMNS + ", password_hash, created_at) "
                            + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, UTC_TIMESTAMP(6))",
                    account.id(), account.username(), account.displayName(), account.role(), account.customerId(),
                    account.enabled(), account.sessionGeneration(), PortalPasswords.encode(password));
        } catch (DuplicateKeyException exception) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "账号名或客户绑定已存在");
        }
        return account;
    }

    private static PortalAccount account(ResultSet rs) throws SQLException {
        return new PortalAccount(rs.getString("account_id"), rs.getString("username"), rs.getString("display_name"),
                rs.getString("role"), rs.getString("customer_id"), rs.getBoolean("enabled"),
                rs.getString("session_generation"));
    }

    private record LoginRow(PortalAccount account, String passwordHash) {
    }
}
