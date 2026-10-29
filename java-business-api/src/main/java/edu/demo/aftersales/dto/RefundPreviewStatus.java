package edu.demo.aftersales.dto;

import java.time.Instant;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 退款预检凭据的只读有效性投影，只返回状态与到期时间，不暴露凭据内容。
 */
public record RefundPreviewStatus(
        boolean ok,
        boolean exists,
        boolean valid,
        @JsonProperty("expires_at") Instant expiresAt,
        @JsonProperty("preview_status") String previewStatus
) {}
