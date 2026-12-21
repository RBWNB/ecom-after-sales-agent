package edu.demo.aftersales.service.business;

import java.util.List;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/21
 * @Description 核对本人订单并返回当前会话允许查看的售后事实，不返回内部备注。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class DomainReads {
    private final JdbcTemplate jdbc;
    private final DeliveryAddresses addresses;

    public DomainReads(JdbcTemplate jdbc, DeliveryAddresses addresses) {
        this.jdbc = jdbc;
        this.addresses = addresses;
    }

    @Transactional(readOnly=true)
    public Map<String,Object> query(String name, String owner, String order, String thread) {
        if (thread == null || thread.isBlank() || !Boolean.TRUE.equals(jdbc.queryForObject(
                "select exists(select 1 from order_main where customer_id=? and order_id=? and shop_id is not null)",
                Boolean.class, owner, order))) {
            return Map.of("ok", false, "message", "当前无法查看该订单");
        }
        return switch (name) {
            case "query_refund_status" -> result("模拟退款（批准不代表真实到账）", jdbc.queryForList("""
                    select refund_id,application_status,review_status,review_version,amount,updated_at
                    from refund_application where customer_id=? and order_id=? and
                    (agent_thread_id=? or (agent_thread_id is null and review_source='LEGACY'))
                    order by updated_at desc,refund_id limit 10
                    """, owner, order, thread));
            case "query_ticket_status" -> result("工单进度", jdbc.queryForList("""
                    select ticket_id,status,updated_at from ticket_main
                    where customer_id=? and order_id=? and agent_thread_id=? order by updated_at desc,ticket_id limit 10
                    """, owner, order, thread));
            case "query_address_change_status" -> result("改址申请", jdbc.queryForList("""
                    select id,status,created_at,reviewed_at from order_address_request
                    where order_id=? and thread_id=? order by id desc limit 10
                    """, order, thread));
            case "query_logistics_history" -> {
                var events = jdbc.queryForList("""
                        select event_at,status,summary from order_logistics_event
                        where order_id=? order by event_at desc,id desc limit 10
                        """, order);
                yield events.isEmpty() ? result("仅有最新物流快照，历史不完整", jdbc.queryForList("""
                        select last_event_at,logistics_status,last_event_summary from order_logistics where order_id=?
                        """, order)) : result("最近物流轨迹（仅含启用记录后的最多十条）", events);
            }
            case "query_order_items" -> result("下单商品、规格、数量和实付金额", jdbc.queryForList("""
                    select item_name,variant,quantity,paid_amount from order_main where order_id=? and customer_id=?
                    """, order, owner));
            case "query_product_info" -> result("当前在售商品、规格和价格", jdbc.queryForList("""
                    select p.name,p.variant,p.price from order_main o join shop_product p
                    on o.product_id=p.product_id and o.shop_id=p.shop_id
                    where o.order_id=? and o.customer_id=? and p.listed=true
                    """, order, owner));
            case "query_handoff_status" -> result("当前会话的活动接待", jdbc.queryForList("""
                    select status,updated_at from handoff_session where customer_id=? and active_thread=?
                    """, owner, thread));
            case "check_address_change_eligibility" -> {
                var view = addresses.customer(owner, order, thread);
                boolean pending = Boolean.TRUE.equals(view.get("pending"));
                boolean eligible = !pending && Boolean.TRUE.equals(view.get("eligible"));
                yield Map.of("ok", true, "eligible", eligible, "summary", pending ? "已有改址申请等待审核"
                        : eligible ? "目前可申请改址，提交时还需核对目标站点" : "当前配送路线或订单状态不支持改址");
            }
            case "query_after_sales_history" -> result("本会话最近十项售后记录（按更新时间，UTC）", jdbc.queryForList("""
                    select * from (
                      select '退款' kind,refund_id ref,coalesce(review_status,application_status) status,updated_at stamp
                        from refund_application where customer_id=? and order_id=? and agent_thread_id=?
                      union all select '工单',h.history_id,h.to_status,h.created_at from ticket_status_history h
                        join ticket_main t using(ticket_id) where t.customer_id=? and t.order_id=? and t.agent_thread_id=?
                      union all select '改址',cast(id as char),status,coalesce(reviewed_at,created_at)
                        from order_address_request where order_id=? and thread_id=?
                      union all select '接待',s.id,s.status,s.updated_at from handoff_session s
                        where s.customer_id=? and s.thread_id=? and exists(select 1 from handoff_ticket ht
                        join ticket_main t using(ticket_id) where ht.handoff_id=s.id and t.order_id=? and t.customer_id=?)
                    ) events order by stamp desc,kind,ref limit 10
                    """, owner, order, thread, owner, order, thread, order, thread, owner, thread, order, owner));
            default -> Map.of("ok", false, "message", "当前不支持该查询");
        };
    }

    private Map<String,Object> result(String title, List<Map<String,Object>> rows) {
        StringBuilder text = new StringBuilder(title);
        if (rows.isEmpty()) text.append("，暂无可见记录");
        for (var row : rows) {
            text.append("\n");
            for (var value : row.values()) {
                if (value != null) text.append(display(value.toString())).append(" ");
            }
        }
        return Map.of("ok", true, "summary", text.toString().strip(), "records", rows);
    }

    private String display(String value) {
        return switch (value) {
            case "WAITING" -> "排队中";
            case "ACTIVE" -> "接待中";
            case "ENDED" -> "已结束";
            case "CANCELLED" -> "已取消";
            case "PENDING" -> "待处理";
            case "PROCESSING" -> "处理中";
            case "RESOLVED" -> "已解决";
            case "PENDING_REVIEW" -> "待审核";
            case "NEEDS_INFO" -> "待补充资料";
            case "APPROVED" -> "已批准";
            case "REJECTED" -> "已驳回";
            default -> value;
        };
    }
}
