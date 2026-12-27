package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.BusinessNumber;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/13
 * @Description 以顾客行为锁边界，原子完成购物车修改、模拟余额扣减和按商品建单。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerCart {
    private final JdbcTemplate jdbc;

    public CustomerCart(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @Transactional(readOnly = true)
    public Map<String, Object> read(String customer) {
        var result = jdbc.queryForMap("""
                SELECT CAST(simulated_balance AS CHAR) balance, cart_version revision
                FROM user_customer WHERE customer_id=?
                """, customer);
        result.put("products", jdbc.queryForList("""
                SELECT p.product_id,p.shop_id,s.display_name shop_name,p.name,p.variant,p.photo_key,
                       CAST(p.price AS CHAR) price,p.listed,p.version,p.image_asset_id image_id,
                       COALESCE(c.quantity,0) quantity
                FROM shop_product p JOIN shop_info s ON s.shop_id=p.shop_id
                LEFT JOIN shop_cart_item c ON c.product_id=p.product_id AND c.customer_id=?
                WHERE p.listed OR c.quantity IS NOT NULL ORDER BY p.shop_id,p.name,p.product_id
                """, customer));
        return result;
    }

    // 每次写入消费一个版本。并发标签页或重复提交只能有一次成功，失败时随事务回滚。
    private void advance(String customer, long revision) {
        if (jdbc.update("""
                UPDATE user_customer SET cart_version=cart_version+1
                WHERE customer_id=? AND cart_version=?
                """, customer, revision) != 1) throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    @Transactional
    public Map<String, Object> change(String customer, long revision, String product, int quantity) {
        advance(customer, revision);
        if (quantity == 0) {
            remove(customer, product);
        } else {
            if (jdbc.queryForList("SELECT product_id FROM shop_product WHERE product_id=? AND listed FOR SHARE",
                    String.class, product).isEmpty()) throw new ResponseStatusException(HttpStatus.CONFLICT);
            jdbc.update("""
                    INSERT INTO shop_cart_item(customer_id,product_id,quantity) VALUES(?,?,?)
                    ON DUPLICATE KEY UPDATE quantity=?
                    """, customer, product, quantity, quantity);
        }
        return read(customer);
    }

    private void remove(String customer, String product) {
        if (jdbc.update("DELETE FROM shop_cart_item WHERE customer_id=? AND product_id=?", customer, product) != 1)
            throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    @Transactional
    public Map<String, Object> checkout(String customer, long revision, Map<String, Integer> versions,
                                        Long addressId, Integer addressRevision, String coupon) {
        advance(customer, revision);
        String route = null;
        int stop = 100;
        if (addressId != null) {
            var points = jdbc.queryForList("""
                    SELECT route_key,delivery_stop FROM customer_delivery_point WHERE id=? AND customer_id=? FOR SHARE
                    """,addressId,customer);
            if (points.isEmpty()) throw new ResponseStatusException(HttpStatus.CONFLICT);
            route = (String) points.getFirst().get("route_key");
            stop = (int) points.getFirst().get("delivery_stop");
        }
        var items = new ArrayList<Map<String,Object>>();
        BigDecimal total = BigDecimal.ZERO;
        for (String id : versions.keySet().stream().sorted().toList()) {
            var lines = jdbc.queryForList("""
                    SELECT p.*, c.quantity FROM shop_cart_item c JOIN shop_product p USING(product_id)
                    WHERE c.customer_id=? AND p.product_id=? AND p.listed AND p.version=? FOR UPDATE
                    """, customer, id, versions.get(id));
            if (lines.isEmpty()) throw new ResponseStatusException(HttpStatus.CONFLICT);
            var line = lines.getFirst();
            int quantity = (Integer) line.get("quantity");
            BigDecimal amount = ((BigDecimal) line.get("price")).multiply(BigDecimal.valueOf(quantity));
            if (amount.signum() <= 0 || amount.precision() > 12)
                throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY);
            total = total.add(amount);
            line.put("subtotal",amount);
            items.add(line);
        }
        BigDecimal discount = BigDecimal.ZERO;
        if (coupon != null) {
            if (total.compareTo(new BigDecimal("100.00")) < 0)
                throw new ResponseStatusException(HttpStatus.CONFLICT);
            redeem(customer,coupon);
            discount = new BigDecimal("10.00");
        }
        // 按剩余金额分摊，保留每单至少一分，尾单自动吸收舍入差额。
        BigDecimal remaining = total;
        total = total.subtract(discount);
        for (var line : items) {
            BigDecimal amount = (BigDecimal) line.get("subtotal");
            BigDecimal share = discount.multiply(amount).divide(remaining,2,RoundingMode.HALF_UP)
                    .min(amount.subtract(new BigDecimal("0.01")));
            remaining = remaining.subtract(amount);
            discount = discount.subtract(share);
            String order = createOrder(customer,line,amount.subtract(share),route,stop,coupon,share);
            if (addressId != null && route == null)
                AddressBook.snapshot(jdbc,customer,order,0,addressId,addressRevision);
            remove(customer,(String) line.get("product_id"));
        }
        if (discount.signum() != 0) throw new ResponseStatusException(HttpStatus.CONFLICT);
        if (jdbc.update("""
                UPDATE user_customer SET simulated_balance=simulated_balance-?
                WHERE customer_id=? AND simulated_balance>=?
                """, total, customer, total) != 1) throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY);
        return read(customer);
    }

    // 来源订单、券、余额和购物车版本在同一事务中校验及写入。失败不消耗券。
    private void redeem(String customer, String coupon) {
        var states = jdbc.queryForList("SELECT " + CustomerAssets.STATE + """
                FROM customer_service_asset c JOIN order_main o USING(order_id)
                WHERE c.serial=? AND c.kind='coupon' AND o.customer_id=? AND o.shop_id IS NOT NULL FOR UPDATE
                """,String.class,coupon,customer);
        if (states.isEmpty() || !"ready".equals(states.getFirst()) || jdbc.update("""
                UPDATE customer_service_asset SET redeemed_at=UTC_TIMESTAMP(6)
                WHERE serial=? AND kind='coupon' AND redeemed_at IS NULL AND expires_at>UTC_TIMESTAMP(6)
                """,coupon) != 1) throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    private String createOrder(String customer, Map<String, Object> line, BigDecimal amount,
                             String route, int stop, String coupon, BigDecimal share) {
        String order = BusinessNumber.next("O");
        jdbc.update("""
                INSERT INTO order_main(order_id,customer_id,item_name,paid_amount,order_status,paid_at,created_at,updated_at,
                                        shop_id,product_id,variant,photo_key,quantity,delivery_stop,wallet_debit,route_key,coupon_serial,coupon_discount,shipment_due_at)
                VALUES(?,?,?,?,'WAITING_FOR_SHIPMENT',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),UTC_TIMESTAMP(6),?,?,?,?,?,?,?,?,?,?,utc_timestamp(6)+interval 20 second)
                """, order, customer, line.get("name"), amount,
                line.get("shop_id"), line.get("product_id"), line.get("variant"),
                line.get("photo_key"), line.get("quantity"), stop,amount,route,coupon,share);
        jdbc.update("""
                INSERT INTO order_logistics(order_id,logistics_status,last_event_at,last_event_summary,updated_at)
                VALUES(?,'NOT_SHIPPED',UTC_TIMESTAMP(6),'模拟支付完成，等待仓库发货',UTC_TIMESTAMP(6))
                """, order);
        SimulatedShipping.recordEvent(jdbc, order);
        return order;
    }
}
