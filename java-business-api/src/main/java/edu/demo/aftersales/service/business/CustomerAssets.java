package edu.demo.aftersales.service.business;

import java.util.Map;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/27
 * @Description 以登录顾客为边界汇总公开售后进度，签发模拟凭证，不改变余额或履约状态。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerAssets {
    private final JdbcTemplate jdbc;

    public CustomerAssets(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    // 退款审核期间暂停新签发，批准后原凭证只供查阅。
    static final String STATE = """
        CASE WHEN o.wallet_returned_at IS NOT NULL OR EXISTS (
            SELECT 1 FROM refund_application r WHERE r.order_id=o.order_id AND r.application_status='APPROVED'
        ) THEN 'refunded'
        WHEN o.order_status <> 'DELIVERED' THEN 'waiting'
        WHEN EXISTS (SELECT 1 FROM refund_application r WHERE r.order_id=o.order_id AND r.application_status='PENDING')
        THEN 'review' ELSE 'ready' END
        """;

    @Transactional(readOnly=true)
    public Map<String,Object> list(String customer) {
        var orders = jdbc.queryForList("SELECT " + STATE + """
             AS state,o.order_id,o.item_name,o.route_key,o.delivery_stop,o.wallet_debit IS NOT NULL AS simulated,
             CAST(o.paid_amount AS CHAR) AS amount,a.status AS address_status,a.requested_stop,
             DATE_FORMAT(l.last_event_at + INTERVAL 1 YEAR,'%Y-%m-%d') AS warranty_end,
             IF(o.order_status='DELIVERED' AND l.logistics_status='DELIVERED'
                AND l.last_event_at + INTERVAL 1 YEAR > UTC_TIMESTAMP(6),1,0) AS covered,
             i.serial AS invoice,DATE_FORMAT(i.issued_at,'%Y-%m-%d') AS invoice_date,
             c.serial AS coupon,DATE_FORMAT(c.expires_at,'%Y-%m-%d %H:%i') AS coupon_end,
             c.redeemed_at IS NOT NULL AS used_coupon,
             IF(c.redeemed_at IS NULL AND c.expires_at > UTC_TIMESTAMP(6),1,0) AS valid_coupon
            FROM order_main o LEFT JOIN order_logistics l USING(order_id)
            LEFT JOIN customer_service_asset i ON i.order_id=o.order_id AND i.kind='invoice'
            LEFT JOIN customer_service_asset c ON c.order_id=o.order_id AND c.kind='coupon'
            LEFT JOIN order_address_request a ON a.id=(
                SELECT MAX(id) FROM order_address_request WHERE order_id=o.order_id)
            WHERE o.customer_id=? AND o.shop_id IS NOT NULL ORDER BY o.paid_at DESC,o.order_id
            """, customer);
        var cases = jdbc.queryForList("""
            SELECT ticket_id AS id,order_id,'工单' AS kind,status,service_kind,customer_goal AS description,conclusion,NULL AS version,NULL AS review,
                DATE_FORMAT(updated_at,'%Y-%m-%d %H:%i') AS updated
            FROM ticket_main WHERE customer_id=?
            UNION ALL
            SELECT refund_id,order_id,'退款',application_status,NULL,reason,customer_message,review_version,review_status,DATE_FORMAT(updated_at,'%Y-%m-%d %H:%i')
            FROM refund_application WHERE customer_id=?
            ORDER BY updated DESC,id
            """, customer,customer);
        var addresses = jdbc.queryForList("""
            SELECT id,route_key,delivery_stop FROM customer_delivery_point WHERE customer_id=? AND recipient IS NULL ORDER BY id DESC
            """, customer);
        return Map.of("orders",orders,"cases",cases,"addresses",addresses,"book",AddressBook.entries(jdbc,customer));
    }

    @Transactional
    public void savePoint(String customer, String route, int stop) {
        if (!DeliveryAddresses.supported(route,stop)) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        jdbc.update("""
            INSERT INTO customer_delivery_point(customer_id,route_key,delivery_stop) VALUES(?,?,?)
            ON DUPLICATE KEY UPDATE id=id
            """, customer,route,stop);
    }

    @Transactional
    public void issue(String customer,String order,String kind) {
        // 锁定本人的订单后读取资格。同一订单的重复点击或响应丢失重试复用原凭证。
        var states = jdbc.queryForList("SELECT " + STATE + """
            FROM order_main o WHERE o.order_id=? AND o.customer_id=? AND o.shop_id IS NOT NULL FOR UPDATE
            """,String.class,order,customer);
        if (states.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        if (!states.getFirst().equals("ready")) throw new ResponseStatusException(HttpStatus.CONFLICT);
        jdbc.update("""
            INSERT INTO customer_service_asset(order_id,kind,serial,issued_at,expires_at)
            VALUES(?,?,?,UTC_TIMESTAMP(6),IF(?='coupon',UTC_TIMESTAMP(6)+INTERVAL 30 DAY,NULL))
            ON DUPLICATE KEY UPDATE serial=serial
            """,order,kind,UUID.randomUUID().toString(),kind);
    }
}
