package edu.demo.aftersales.service;

import java.util.List;
import java.util.Map;

import edu.demo.aftersales.dto.RefundPreviewStatus;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 定义内存演示和 MySQL 业务模式共用的订单、物流、退款与工单服务契约。
 */
public interface BusinessService {
    Map<String, Object> queryOrder(Map<String, Object> request);
    Map<String, Object> queryLogistics(Map<String, Object> request);
    Map<String, Object> previewRefund(Map<String, Object> request);
    RefundPreviewStatus previewRefundStatus(Map<String, Object> request);
    Map<String, Object> cancelRefund(Map<String, Object> request);
    Map<String, Object> submitRefund(Map<String, Object> request);
    Map<String, Object> createTicket(Map<String, Object> request);
    Map<String, Object> ticketContext(Map<String, Object> request);
    List<Map<String, Object>> listTickets();
    Map<String, Object> updateTicketStatus(String ticketId, String nextStatus);

    default List<Map<String, Object>> listSharedTickets(String operator) {
        return listTickets();
    }

    default Map<String, Object> updateSharedTicket(String ticketId, String nextStatus, String operatorId) {
        return updateTicketStatus(ticketId, nextStatus);
    }
    default Map<String, Object> updateSharedTicket(String ticketId, String nextStatus, String operatorId,
                                                   String conclusion, String note) {
        return updateSharedTicket(ticketId, nextStatus, operatorId);
    }
}
