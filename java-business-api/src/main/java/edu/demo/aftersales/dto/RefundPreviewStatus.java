package edu.demo.aftersales.dto;

import java.time.Instant;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 退款预检凭据的只读有效性投影，返回状态、到期时间及安全原因码。
 */
public record RefundPreviewStatus(
        boolean ok,
        boolean exists,
        boolean valid,
        @JsonProperty("expires_at") Instant expiresAt,
        @JsonProperty("preview_status") String previewStatus,
        @JsonProperty("decision_code") String decisionCode
) {
    public RefundPreviewStatus(boolean ok, boolean exists, boolean valid, Instant expiresAt, String previewStatus) {
        this(ok, exists, valid, expiresAt, previewStatus, null);
    }
}
