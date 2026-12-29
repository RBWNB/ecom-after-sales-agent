package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.BusinessNumber;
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
    public Map<String,Object> query(String name, String owner, String order, String thread, String cursor) {
        return query(name, owner, order, thread, cursor, null, null);
    }

    @Transactional(readOnly=true)
    public Map<String,Object> query(String name, String owner, String order, String thread, String cursor, String scope, String ref) {
        if (thread == null || thread.isBlank() || !Boolean.TRUE.equals(jdbc.queryForObject(
                "select exists(select 1 from order_main where customer_id=? and order_id=? and shop_id is not null)",
                Boolean.class, owner, order))) {
            return Map.of("ok", false, "message", "当前无法查看该订单");
        }
        // 游标只控制已过滤结果的窗口，身份和订单每页重新检查。
        if (cursor != null && !cursor.matches("[0-9]{20}[0-9A-Za-z:-]{1,64}")) {
            return Map.of("ok", false, "message", "请重新查询第一页");
        }
        return switch (name) {
            // 只在明确回访时跨会话查本单。每类多读一条判定截断，不暴露历史会话、用户原文和内部备注。
            case "query_order_followup" -> {
                if (scope != null && !List.of("tickets", "refunds").contains(scope)) {
                    yield Map.of("ok", false, "message", "请核对查询范围");
                }
                // 编号精确查询不能受最近十条窗口影响，仍同时校验归属和类别。
                if (ref != null) {
                    if ("tickets".equals(scope) && BusinessNumber.matches(ref, "TK")) {
                        var rows = jdbc.queryForList("""
                            select ticket_id as ref,status,case when issue_type='投诉' then 'complaint' else 'assistance' end as category
                            from ticket_main where customer_id=? and order_id=? and ticket_id=?
                            """, owner, order, ref);
                        yield Map.of("ok", true, "tickets", rows, "refunds", List.of());
                    }
                    if ("refunds".equals(scope) && BusinessNumber.matches(ref, "RF")) {
                        var rows = jdbc.queryForList("""
                            select refund_id as ref,coalesce(review_status,application_status) as status
                            from refund_application where customer_id=? and order_id=? and refund_id=?
                            """, owner, order, ref);
                        yield Map.of("ok", true, "tickets", List.of(), "refunds", rows);
                    }
                    yield Map.of("ok", false, "message", "请核对售后编号");
                }
                var refunds = "tickets".equals(scope) ? List.of() : jdbc.queryForList("""
                    select refund_id as ref,coalesce(review_status,application_status) as status
                    from refund_application where customer_id=? and order_id=?
                    order by updated_at desc,refund_id limit 11
                    """, owner, order);
                var tickets = "refunds".equals(scope) ? List.of() : jdbc.queryForList("""
                    select ticket_id as ref,status,case when issue_type='投诉' then 'complaint' else 'assistance' end as category
                    from ticket_main where customer_id=? and order_id=?
                    order by updated_at desc,ticket_id limit 11
                    """, owner, order);
                yield Map.of("ok", true, "refunds", refunds, "tickets", tickets);
            }
            case "query_refund_status" -> result("模拟退款（批准不代表真实到账）", jdbc.queryForList("""
                    select refund_id,application_status,review_status,review_version,amount,updated_at
                    from refund_application where customer_id=? and order_id=? and
                    (agent_thread_id=? or (agent_thread_id is null and review_source='LEGACY'))
                    order by updated_at desc,refund_id limit 10
                    """, owner, order, thread));
            case "query_ticket_status" -> {
                var rows = jdbc.queryForList("""
                    select ticket_id,status,updated_at,
                           case when issue_type='投诉' then '投诉' else '人工协助' end as public_label
                    from ticket_main
                    where customer_id=? and order_id=? and agent_thread_id=? order by updated_at desc,ticket_id limit 11
                    """, owner, order, thread);
                var page = new java.util.LinkedHashMap<>(result("工单进度", rows.stream().limit(10).toList()));
                page.put("truncated", rows.size() > 10);
                yield page;
            }
            case "query_address_change_status" -> result("改址申请", jdbc.queryForList("""
                    select id,status,created_at,reviewed_at from order_address_request
                    where order_id=? and thread_id=? order by id desc limit 10
                    """, order, thread));
            case "query_logistics_history" -> {
                var events = jdbc.queryForList("""
                        select event_at,status,summary,
                        concat(date_format(event_at,'%Y%m%d%H%i%s%f'),lpad(id,20,'0')) page_key
                        from order_logistics_event where order_id=?
                        having (? is null or page_key < ?) order by page_key desc limit 11
                        """, order, cursor, cursor);
                yield events.isEmpty() && cursor == null ? result("仅有最新物流快照，历史不完整", jdbc.queryForList("""
                        select last_event_at,logistics_status,last_event_summary from order_logistics where order_id=?
                        """, order)) : page("物流轨迹（仅含启用记录后的事件）", events);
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
            case "query_after_sales_history" -> page("本会话售后记录（按更新时间，UTC）", jdbc.queryForList("""
                    select kind,ref,status,stamp,concat(date_format(stamp,'%Y%m%d%H%i%s%f'),cat,seq) page_key from (
                      select '1' cat,refund_id seq,'退款' kind,refund_id ref,coalesce(review_status,application_status) status,updated_at stamp
                        from refund_application where customer_id=? and order_id=? and agent_thread_id=?
                      union all select '2',h.history_id,'工单',t.ticket_id,h.to_status,h.created_at from ticket_status_history h
                        join ticket_main t using(ticket_id) where t.customer_id=? and t.order_id=? and t.agent_thread_id=?
                      union all select '3',lpad(id,20,'0'),'改址',cast(id as char),status,coalesce(reviewed_at,created_at)
                        from order_address_request where order_id=? and thread_id=?
                      union all select '4',s.id,'接待',s.id,s.status,s.updated_at from handoff_session s
                        where s.customer_id=? and s.thread_id=? and exists(select 1 from handoff_ticket ht
                        join ticket_main t using(ticket_id) where ht.handoff_id=s.id and t.order_id=? and t.customer_id=?)
                    ) events having (? is null or page_key < ?) order by page_key desc limit 11
                    """, owner, order, thread, owner, order, thread, order, thread, owner, thread, order, owner, cursor, cursor));
            default -> Map.of("ok", false, "message", "当前不支持该查询");
        };
    }

    private Map<String,Object> page(String title, List<Map<String,Object>> rows) {
        var visible = rows.subList(0, Math.min(10, rows.size()));
        Object cursor = null;
        for (var row : visible) cursor = row.remove("page_key");
        var answer = new java.util.LinkedHashMap<>(result(title, visible));
        if (rows.size() > 10) {
            answer.put("next_cursor", cursor);
            answer.put("summary", answer.get("summary") + "。可继续查询下一页。");
        }
        return answer;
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
            case "NOT_SHIPPED" -> "未发货";
            case "IN_TRANSIT" -> "运输中";
            case "OUT_FOR_DELIVERY" -> "派送中";
            case "ARRIVED" -> "已送达";
            case "DELIVERED" -> "已签收";
            case "STALLED" -> "运输停滞";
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
