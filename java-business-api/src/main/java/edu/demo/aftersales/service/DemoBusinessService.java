package edu.demo.aftersales.service;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 使用内存数据实现售后演示业务，模拟查询、退款确认和工单流转，不连接真实支付或物流。
 */
@Service
@Profile("!business-mysql")
public class DemoBusinessService implements BusinessService {
    public static final String USER_ID = "demo-user";
    public static final String ORDER_ID = "OD20261015001";
    private static final BigDecimal PAID_AMOUNT = new BigDecimal("199.00");
    private static final int LOGISTICS_STALLED_DAYS = 5;
    private final DemoRefunds refunds = new DemoRefunds();
    private final DemoTickets tickets = new DemoTickets();

    @Override
    public Map<String, Object> queryOrder(Map<String, Object> request) {
        assertOwnedOrder(request);
        return Map.of(
                "ok", true,
                "order_id", ORDER_ID,
                "item", "无线耳机",
                "paid_amount", PAID_AMOUNT,
                "status", "待收货",
                "paid_at", "2026-10-10T10:20:00+08:00"
        );
    }

    @Override
    public Map<String, Object> queryLogistics(Map<String, Object> request) {
        assertOwnedOrder(request);
        return Map.of(
                "ok", true,
                "order_id", ORDER_ID,
                "status", "运输中断",
                "stalled_days", LOGISTICS_STALLED_DAYS,
                "summary", "包裹运输中断，物流轨迹已连续 5 天未更新"
        );
    }

    @Override
    public Map<String, Object> previewRefund(Map<String, Object> request) {
        return refunds.preview(request);
    }

    @Override
    public RefundPreviewStatus previewRefundStatus(Map<String, Object> request) {
        return refunds.status(request);
    }

    @Override
    public Map<String, Object> cancelRefund(Map<String, Object> request) {
        return refunds.cancel(request);
    }

    @Override
    public Map<String, Object> submitRefund(Map<String, Object> request) {
        return refunds.submit(request);
    }

    @Override
    public Map<String, Object> createTicket(Map<String, Object> request) {
        return tickets.createTicket(request);
    }

    @Override
    public Map<String, Object> ticketContext(Map<String, Object> request) {
        return tickets.ticketContext(request);
    }

    @Override
    public List<Map<String, Object>> listTickets() {
        return tickets.listTickets();
    }

    @Override
    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        return tickets.updateTicketStatus(ticketId, nextStatus);
    }

    private void assertOwnedOrder(Map<String, Object> request) {
        String userId = String.valueOf(request.getOrDefault("user_id", ""));
        String orderId = String.valueOf(request.getOrDefault("order_id", ""));
        if (!USER_ID.equals(userId) || !ORDER_ID.equals(orderId)) {
            throw new IllegalArgumentException("演示用户无权访问该订单");
        }
    }

}
