package edu.demo.aftersales.dto;

import java.math.BigDecimal;

import jakarta.validation.constraints.NotBlank;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 定义独立持久化验证使用的订单、预检、退款及回滚请求和响应模型。
 */
public final class PersistenceSmokeModels {
    private PersistenceSmokeModels() {}

    /** 验证订单快照及执行该查询的线程名称。 */
    public record OrderView(String orderId, String customerId, String itemName, BigDecimal paidAmount,
                            String orderStatus, String executedOnThread) {}

    /** 创建验证预检所需的订单与原因说明。 */
    public record PreviewRequest(@NotBlank String orderId, @NotBlank String reason, String notes) {}

    /** 验证预检结果；短期凭据仅供后续受控提交使用。 */
    public record PreviewView(String previewId, String orderId, BigDecimal amount, String ruleVersion,
                              String previewToken, String expiresAt) {}

    /** 使用原预检凭据提交验证退款，不接收客户端金额。 */
    public record SubmitRequest(@NotBlank String previewToken, @NotBlank String reason, String notes) {}

    /** 验证退款结果，并标明是否为幂等重放。 */
    public record RefundView(String refundId, String orderId, BigDecimal amount, String status,
                             boolean replayed, String executedOnThread) {}

    /** 指定强制回滚检查使用的演示订单。 */
    public record RollbackRequest(@NotBlank String orderId) {}

    /** 事务回滚后的申请、审计及预检状态对账结果。 */
    public record RollbackView(String idempotencyKey, long refundRowsAfterRollback,
                               long auditRowsAfterRollback, String previewStatusAfterRollback,
                               String executedOnThread) {}
}
