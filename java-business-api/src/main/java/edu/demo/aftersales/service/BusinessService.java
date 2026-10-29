package edu.demo.aftersales.service;

import java.util.List;
import java.util.Map;

import edu.demo.aftersales.dto.RefundPreviewStatus;

/** The stable business contract shared by the in-memory and MySQL demo modes. */
public interface BusinessService {
    Map<String, Object> queryOrder(Map<String, Object> request);
    Map<String, Object> queryLogistics(Map<String, Object> request);
    Map<String, Object> previewRefund(Map<String, Object> request);
    RefundPreviewStatus previewRefundStatus(Map<String, Object> request);
    Map<String, Object> submitRefund(Map<String, Object> request);
    Map<String, Object> createTicket(Map<String, Object> request);
    List<Map<String, Object>> listTickets();
    Map<String, Object> updateTicketStatus(String ticketId, String nextStatus);
}
