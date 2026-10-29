package edu.demo.aftersales.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import org.junit.jupiter.api.Test;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 内存预检元数据测试，验证有效期、归属和消费后的只读状态。
 */
class RefundPreviewMetadataTest {
    @Test
    void previewExposesAuthoritativeUtcExpiryAndStatusReadDoesNotConsumeIt() {
        DemoBusinessService service = new DemoBusinessService();
        Instant before = Instant.now();
        Map<String, Object> preview = service.previewRefund(context());
        @SuppressWarnings("unchecked")
        Map<String, Object> draft = (Map<String, Object>) preview.get("draft");
        Instant expires = Instant.parse((String) draft.get("expires_at"));
        Map<String, Object> request = new HashMap<>(context());
        request.put("preview_token", draft.get("preview_token"));

        RefundPreviewStatus first = service.previewRefundStatus(request);
        RefundPreviewStatus second = service.previewRefundStatus(request);

        assertThat(expires).isBetween(before.plusSeconds(300), Instant.now().plusSeconds(300));
        assertThat(first).isEqualTo(second);
        assertThat(first.ok() && first.exists() && first.valid()).isTrue();
        assertThat(first.expiresAt()).isEqualTo(expires);
        assertThat(first.previewStatus()).isEqualTo("ELIGIBLE");
        request.put("reason", "合成原因");
        request.put("idempotency_key", "metadata-" + UUID.randomUUID());
        assertThat(service.submitRefund(request).get("ok")).isEqualTo(true);
        assertThat(service.previewRefundStatus(request).valid()).isFalse();
    }

    @Test
    void missingCredentialDoesNotCreatePreviewAndWrongContextIsRejected() {
        DemoBusinessService service = new DemoBusinessService();
        Map<String, Object> request = new HashMap<>(context());
        request.put("preview_token", "unknown-credential");
        RefundPreviewStatus status = service.previewRefundStatus(request);
        assertThat(status).isEqualTo(new RefundPreviewStatus(true, false, false, null, "NOT_FOUND"));
        request.put("user_id", "other-user");
        assertThatThrownBy(() -> service.previewRefundStatus(request)).isInstanceOf(IllegalArgumentException.class);
    }

    private Map<String, Object> context() {
        return Map.of("user_id", "demo-user", "order_id", "OD20261015001");
    }
}
