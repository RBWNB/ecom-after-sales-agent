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
            case "PENDING_REVIEW" -> "待审核";
            case "NEEDS_INFO" -> "待补充资料";
            case "APPROVED" -> "已批准";
            case "REJECTED" -> "已驳回";
            default -> value;
        };
    }
}
