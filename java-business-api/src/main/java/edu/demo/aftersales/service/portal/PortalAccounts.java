package edu.demo.aftersales.service.portal;

import edu.demo.aftersales.service.business.LiveHandoffs;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;

import cn.dev33.satoken.stp.StpUtil;
import edu.demo.aftersales.entity.PortalAccount;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.server.ServerWebExchange;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 管理持久账号与 Sa-Token 会话绑定，调用方将数据库和口令工作调度到 JDBC 线程。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class PortalAccounts {
    private static final Logger LOG = LoggerFactory.getLogger(PortalAccounts.class);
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
                "SELECT COUNT(*) FROM user_account WHERE role = ?", Integer.class, ADMIN)) != 0) {
            return;
        }
        if (password == null || password.length() < 12 || password.length() > 128 || password.isBlank()) {
            throw new IllegalStateException("首次 Sa-Token 启动须设置管理员口令");
        }
        insert(username, "系统管理员", password, ADMIN, null);
    }

    public String login(String username, String password, ServerWebExchange exchange) {
        String normalized = username.strip().toLowerCase(Locale.ROOT);
        LoginRow row = jdbc.query("SELECT " + COLUMNS + ", password_hash FROM user_account WHERE username = ?",
                (rs, number) -> new LoginRow(account(rs), rs.getString("password_hash")),
                normalized).stream().findFirst().orElse(null);
        boolean valid = PortalPasswords.matches(password, row == null ? dummyHash : row.passwordHash());
        if (!valid || row == null || !row.account().enabled()) {
            try {
                PortalAudit.login(jdbc, row == null ? null : row.account(),
                        normalized.matches(VALID_USERNAME) ? normalized : null, "LOGIN", "INVALID_CREDENTIALS", exchange);
            } catch (RuntimeException failure) {
                LOG.warn("登录失败事件未入库: {}", failure.getClass().getSimpleName());
            }
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "账号或口令无效");
        }
        String token = StpUtil.getStpLogic().createLoginSession(row.account().loginId());
        try {
            PortalAudit.login(jdbc, row.account(), null, "LOGIN", null, exchange);
            return token;
        } catch (RuntimeException failure) {
            StpUtil.getStpLogic().logoutByTokenValue(token);
            LOG.warn("登录审计不可用: {}", failure.getClass().getSimpleName());
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "暂时无法登记登录，请稍后重试");
        }
    }

    public PortalAccount authenticate(String token) {
        Object identifier = StpUtil.getStpLogic().getLoginIdByToken(token);
        if (!(identifier instanceof String loginId) || loginId.length() != 73 || loginId.charAt(36) != '/') {
            return null;
        }
        return jdbc.query("SELECT " + COLUMNS + " FROM user_account "
                        + "WHERE account_id = ? AND session_generation = ? AND enabled = TRUE",
                (rs, number) -> account(rs), loginId.substring(0, 36), loginId.substring(37))
                .stream().findFirst().orElse(null);
    }

    public void logout(String token, ServerWebExchange exchange) {
        if (token == null) return;
        PortalAccount account = null;
        try {
            account = authenticate(token);
        } catch (RuntimeException failure) {
            LOG.warn("无法读取退出账号: {}", failure.getClass().getSimpleName());
        } finally {
            StpUtil.getStpLogic().logoutByTokenValue(token);
        }
        if (account != null) {
            try {
                PortalAudit.login(jdbc, account, null, "LOGOUT", null, exchange);
            } catch (RuntimeException failure) {
                LOG.warn("退出事件未入库: {}", failure.getClass().getSimpleName());
            }
        }
    }

    // 同一登录代次允许多个标签页。连接关闭时只撤回自己的在线标记。
    private final java.util.Set<AtomicReference<String>> connections = java.util.concurrent.ConcurrentHashMap.newKeySet();

    public void connected(AtomicReference<String> socket) {
        connections.add(socket);
    }

    public void disconnected(AtomicReference<String> socket) {
        connections.remove(socket);
    }

    public Map<String, Object> activity(String id) {
        var rows = jdbc.query("SELECT " + COLUMNS + " FROM user_account WHERE account_id=? AND role IN ('AGENT','CUSTOMER')",
                (rs, n) -> account(rs), id);
        if (rows.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var target = rows.getFirst();
        if (CUSTOMER.equals(target.role())) {
            return jdbc.queryForMap("""
                SELECT (SELECT COUNT(*) FROM ticket_main WHERE customer_id=?) +
                       (SELECT COUNT(*) FROM refund_application WHERE customer_id=?) AS cases
                """, target.customerId(), target.customerId());
        }
        // 工单为店铺共享。退款沿用审核队列的未完结口径，排除其他坐席已领取的申请。
        var data = jdbc.queryForMap("""
            SELECT a.shop_id,
              (SELECT COUNT(*) FROM handoff_session h WHERE h.operator_id=a.account_id
                AND h.status='ACTIVE' AND (?=false OR h.shop_id=a.shop_id)) AS serving,
              (SELECT COUNT(*) FROM ticket_main t LEFT JOIN order_main o ON o.order_id=t.order_id
                WHERE t.status IN ('PENDING','PROCESSING') AND (?=false OR o.shop_id=a.shop_id)) AS tickets,
              (SELECT COUNT(*) FROM refund_application r JOIN order_main o ON o.order_id=r.order_id
                JOIN refund_revision v ON v.refund_id=r.refund_id AND v.revision=r.revision
                WHERE (r.reviewer_id IS NULL OR r.reviewer_id=a.account_id)
                AND r.review_status IN ('PENDING_REVIEW','NEEDS_INFO')
                AND (?=false OR o.shop_id=a.shop_id)) AS refunds
            FROM user_account a WHERE a.account_id=?
            """, customerOrdersEnabled, customerOrdersEnabled, customerOrdersEnabled, id);
        data.put("online", target.enabled() && connections.stream().anyMatch(socket -> target.loginId().equals(socket.get())));
        return data;
    }

    public List<PortalAccount> list(int offset, int limit) {
        return jdbc.query("SELECT " + COLUMNS + " FROM user_account WHERE role IN (?, ?) "
                        + "ORDER BY username LIMIT ? OFFSET ?", (rs, number) -> account(rs),
                CUSTOMER, AGENT, limit, offset);
    }

    public List<Map<String, Object>> unboundCustomers() {
        return jdbc.query("SELECT c.customer_id, c.display_name FROM user_customer c "
                        + "LEFT JOIN user_account p ON p.customer_id = c.customer_id "
                        + "WHERE p.account_id IS NULL ORDER BY c.customer_id LIMIT 100",
                (rs, number) -> Map.of("customer_id", rs.getString("customer_id"),
                        "display_name", rs.getString("display_name")));
    }

    @Transactional
    public PortalAccount create(String username, String name, String password, String role, String customerId, String shopId, PortalAccount actor) {
        if (CUSTOMER.equals(role)) {
            if (customerId == null) {
                customerId = "customer-" + UUID.randomUUID();
                jdbc.update("INSERT INTO user_customer (customer_id, display_name, status, created_at) "
                            + "VALUES (?, ?, 'ACTIVE', UTC_TIMESTAMP(6))", customerId, name.strip());
            } else {
                requireCustomer(customerId);
            }
        } else if (!AGENT.equals(role) || customerId != null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择客户或坐席及对应账号资料");
        }
        PortalAccount account = insert(username, name, password, role, customerId);
        if (AGENT.equals(role) && customerOrdersEnabled) {
            if (shopId == null) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择负责店铺");
            assignShop(account.id(), shopId, actor);
        }
        PortalAudit.operation(jdbc, actor.id(), account.customerId(), "CREATE_ACCOUNT", "ACCOUNT",
                account.id(), null, null);
        return account;
    }

    @Transactional
    public void setEnabled(String id, boolean enabled, PortalAccount actor) {
        // A fresh generation prevents an old token waking up after re-enablement.
        int changed = jdbc.update("UPDATE user_account SET enabled = ?, session_generation = ? "
                        + "WHERE account_id = ? AND role IN (?, ?) AND enabled <> ?",
                enabled, UUID.randomUUID().toString(), id, CUSTOMER, AGENT, enabled);
        if (changed > 0 && !enabled) {
            handoffs.requeueDisabled(id);
            reviews.releaseDisabled(id);
        }
        if (changed > 0) {
            String customer = jdbc.queryForObject("SELECT customer_id FROM user_account WHERE account_id = ?", String.class, id);
            PortalAudit.operation(jdbc, actor.id(), customer, enabled ? "ENABLE_ACCOUNT" : "DISABLE_ACCOUNT",
                    "ACCOUNT", id, null, null);
        }
        if (changed == 0 && jdbc.queryForList(
                "SELECT account_id FROM user_account WHERE account_id = ? AND role IN (?, ?)",
                String.class, id, CUSTOMER, AGENT).isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "账号不存在");
        }
    }

    @Value("${after-sales.customer-orders.enabled:false}")
    private boolean customerOrdersEnabled;

    @Value("${after-sales.portal-media.enabled:false}")
    private boolean portalMediaEnabled;

    public boolean customerOrdersEnabled() {
        return customerOrdersEnabled;
    }

    public boolean portalMediaEnabled() {
        return portalMediaEnabled;
    }

    public String avatar(String id) {
        return jdbc.queryForObject("SELECT avatar_asset_id FROM user_account WHERE account_id=?", String.class, id);
    }

    public List<Map<String, Object>> customerOrders(String customerId) {
        return jdbc.queryForList("""
                SELECT o.order_id, o.item_name, CAST(o.paid_amount AS CHAR) AS amount, o.order_status,
                       DATE_FORMAT(o.paid_at, '%Y-%m-%d') AS paid_date,
                       s.shop_id, s.display_name AS shop_name, o.variant, o.photo_key, o.quantity,
                       p.image_asset_id AS image_id, o.wallet_debit IS NOT NULL AS simulated,
                       o.wallet_returned_at IS NOT NULL AS returned,
                       EXISTS(SELECT 1 FROM refund_application r WHERE r.order_id=o.order_id
                           AND r.application_status='PENDING') AS refund_pending,
                       l.logistics_status, l.last_event_summary,
                       DATE_FORMAT(l.last_event_at, '%Y-%m-%dT%H:%i:%sZ') AS last_event_at
                  FROM order_main o
                  LEFT JOIN shop_info s ON s.shop_id=o.shop_id
                  LEFT JOIN shop_product p ON p.product_id=o.product_id AND p.shop_id=o.shop_id
                  LEFT JOIN order_logistics l ON l.order_id=o.order_id
                 WHERE o.customer_id=? ORDER BY o.paid_at DESC, o.order_id DESC
                """, customerId);
    }

    public List<Map<String, Object>> shops() {
        return jdbc.queryForList("select shop_id,display_name from shop_info order by display_name");
    }

    public String assignedShop(String id) {
        return jdbc.queryForObject("select shop_id from user_account where account_id=?", String.class, id);
    }

    @Transactional
    public void assignShop(String id, String shop, PortalAccount admin) {
        if (!customerOrdersEnabled || !ADMIN.equals(admin.role())) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        var old = jdbc.queryForList("select shop_id from user_account where account_id=? and role='AGENT' for update", id);
        if (old.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        if (jdbc.queryForObject("select count(*) from shop_info where shop_id=?", Integer.class, shop) != 1)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        if (shop.equals(old.getFirst().get("shop_id"))) return;
        handoffs.requeueDisabled(id);
        reviews.releaseDisabled(id);
        jdbc.update("update user_account set shop_id=? where account_id=?", shop, id);
        PortalAudit.operation(jdbc, admin.id(), null, "ASSIGN_AGENT_SHOP", "ACCOUNT", id, null, null);
    }

    public String ownedOrder(String customerId, String orderId) {
        return jdbc.queryForList("SELECT order_id FROM order_main WHERE customer_id=? AND order_id=?",
                String.class, customerId, orderId).stream().findFirst().orElse(null);
    }

    public String firstOrder(String customerId) {
        return jdbc.queryForList("SELECT order_id FROM order_main WHERE customer_id = ? ORDER BY order_id LIMIT 1",
                String.class, customerId).stream().findFirst().orElse(null);
    }

    public void requireCustomer(String customerId) {
        if (customerId == null || jdbc.queryForList("SELECT customer_id FROM user_customer WHERE customer_id = ?",
                String.class, customerId).stream().noneMatch(customerId::equals)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "客户不存在");
        }
    }

    public void recordHistoryRead(String actorId, String customerId, String threadId) {
        jdbc.update("INSERT INTO log_operation "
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
            jdbc.update("INSERT INTO user_account (" + COLUMNS + ", password_hash, created_at) "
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
