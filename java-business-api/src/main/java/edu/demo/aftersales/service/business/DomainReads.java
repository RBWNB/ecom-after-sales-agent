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
