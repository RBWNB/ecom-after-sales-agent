package edu.demo.aftersales.dto;

import java.time.Instant;

import com.fasterxml.jackson.annotation.JsonProperty;

/** A read-only view of a preview credential; no credential material is returned. */
public record RefundPreviewStatus(
        boolean ok,
        boolean exists,
        boolean valid,
        @JsonProperty("expires_at") Instant expiresAt,
        @JsonProperty("preview_status") String previewStatus
) {}
