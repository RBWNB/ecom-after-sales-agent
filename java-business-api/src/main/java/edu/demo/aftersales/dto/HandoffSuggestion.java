package edu.demo.aftersales.dto;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/20
 * @Description 坐席私有建议。模型只分类，动作、说明与订单均由 Java 生成。
 */
public record HandoffSuggestion(Action action, String message, String order_id) {
    public enum Intent { REFUND_REQUEST, REFUND_QUERY, REFUND_PROGRESS, WITHDRAW, OTHER, UNCERTAIN }
    public enum Action { SEND_REFUND_FORM, CHECK_ORDER, CHECK_PROGRESS, CONFIRM_INTENT, CONTINUE_FORM }
}
