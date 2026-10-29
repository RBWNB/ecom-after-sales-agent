package edu.demo.aftersales.dto;

import java.math.BigDecimal;

import jakarta.validation.constraints.NotBlank;

public final class PersistenceSmokeModels {
    private PersistenceSmokeModels() {}

    public record OrderView(String orderId, String customerId, String itemName, BigDecimal paidAmount,
                            String orderStatus, String executedOnThread) {}

    public record PreviewRequest(@NotBlank String orderId, @NotBlank String reason, String notes) {}

    public record PreviewView(String previewId, String orderId, BigDecimal amount, String ruleVersion,
                              String previewToken, String expiresAt) {}

    public record SubmitRequest(@NotBlank String previewToken, @NotBlank String reason, String notes) {}

    public record RefundView(String refundId, String orderId, BigDecimal amount, String status,
                             boolean replayed, String executedOnThread) {}

    public record RollbackRequest(@NotBlank String orderId) {}

    public record RollbackView(String idempotencyKey, long refundRowsAfterRollback,
                               long auditRowsAfterRollback, String previewStatusAfterRollback,
                               String executedOnThread) {}
}
