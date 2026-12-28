package edu.demo.aftersales.service.business;

import edu.demo.aftersales.entity.PortalAccount;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/28
 * @Description 使用同一店铺和受理人范围投影审核统计及游标分页，不返回私人地址。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class ReviewQueue {
    private final JdbcTemplate jdbc;
    private final boolean scoped;

    public ReviewQueue(JdbcTemplate jdbc, @Value("${after-sales.customer-orders.enabled:false}") boolean scoped) {
        this.jdbc = jdbc;
        this.scoped = scoped;
    }

    private static final String ADDRESS = """
        SELECT r.id,r.id cursor_id,r.status,r.review_version version,r.reviewer IS NOT NULL assigned,
               r.created_at,r.previous_stop,r.requested_stop,r.order_id,d.item_name,d.photo_key,d.variant,c.display_name name,
               CASE WHEN r.status='APPROVED' THEN 'approved' WHEN r.status='REJECTED' THEN 'rejected'
                    WHEN r.reviewer IS NULL THEN 'waiting' ELSE 'active' END bucket,
               CASE WHEN l.logistics_status IN ('IN_TRANSIT','STALLED') THEN '运输中 · 核对费用'
                    WHEN l.logistics_status IN ('OUT_FOR_DELIVERY','DELIVERED') THEN '配送阶段受限'
                    ELSE '核对配送状态' END rule_tag,
               EXISTS(SELECT 1 FROM order_destination n WHERE n.order_id=r.order_id AND n.request_id=r.id) custom
        FROM order_address_request r JOIN order_main d USING(order_id)
        JOIN user_customer c ON c.customer_id=d.customer_id
        JOIN user_account a ON a.shop_id=d.shop_id AND a.enabled
        LEFT JOIN order_logistics l ON l.order_id=d.order_id
        WHERE a.account_id=? AND (r.reviewer=? OR (r.reviewer IS NULL AND r.status='PENDING'))
        """;
    private static final String REFUND = """
        SELECT r.refund_id,r.refund_id cursor_id,r.review_source source,r.review_status status,
               r.review_version version,r.reviewer_id IS NOT NULL assigned,r.review_created_at created_at,
               r.order_id,d.item_name,d.photo_key,d.variant,c.display_name name,v.amount,
               CASE WHEN r.review_status='APPROVED' THEN 'approved' WHEN r.review_status='REJECTED' THEN 'rejected'
                    WHEN r.review_status='CANCELLED' THEN 'cancelled' WHEN r.review_status='NEEDS_INFO' THEN 'info'
                    WHEN r.reviewer_id IS NULL THEN 'waiting' ELSE 'active' END bucket,
               CASE WHEN r.review_status='NEEDS_INFO' THEN '等待顾客补证'
                    WHEN v.confirmed AND d.paid_amount=v.amount THEN '确认齐全 · 待复验'
                    ELSE '核对确认与金额' END rule_tag
        FROM refund_application r JOIN order_main d USING(order_id)
        JOIN user_customer c ON c.customer_id=d.customer_id
        JOIN refund_revision v ON v.refund_id=r.refund_id AND v.revision=r.revision
        JOIN user_account a ON a.account_id=? AND a.enabled
        WHERE (r.reviewer_id=? OR (r.reviewer_id IS NULL AND r.review_status IN ('PENDING_REVIEW','NEEDS_INFO')))
        """;

    private String scope(PortalAccount actor, boolean address) {
        if (!"AGENT".equals(actor.role())) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        return address ? ADDRESS : REFUND + (scoped ? " AND d.shop_id=a.shop_id" : "");
    }

    public Map<String,Object> summary(PortalAccount actor, boolean address) {
        return jdbc.queryForMap("""
            SELECT COUNT(IF(bucket='waiting',1,NULL)) waiting, COUNT(IF(bucket='active',1,NULL)) active,
                   COUNT(IF(bucket='info',1,NULL)) info, COUNT(IF(bucket IN ('approved','rejected','cancelled'),1,NULL)) history,
                   COUNT(IF(bucket IN ('waiting','active','info'),1,NULL)) open_count FROM (
            """ + scope(actor,address) + ") q", actor.id(),actor.id());
    }

    public List<Map<String,Object>> page(PortalAccount actor, boolean address, String before, String status) {
        String query = "WITH visible AS (" + scope(actor,address) + ") SELECT * FROM visible WHERE " + switch(status) {
            case "all" -> "TRUE";
            case "open" -> "bucket IN ('waiting','active','info')";
            case "history" -> "bucket IN ('approved','rejected','cancelled')";
            case "waiting","active","info","approved","rejected" -> "bucket='" + status + "'";
            default -> throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        };
        var args = new ArrayList<Object>(List.of(actor.id(),actor.id()));
        if (before!=null) {
            query += " AND (created_at,cursor_id)<(SELECT created_at,cursor_id FROM visible WHERE cursor_id=?)";
            args.add(before);
        }
        return jdbc.queryForList(query + " ORDER BY created_at DESC,cursor_id DESC LIMIT 50",args.toArray());
    }
}
