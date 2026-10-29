package edu.demo.aftersales.dto;

import java.time.Instant;
import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;

public final class LlmCallLogModels {
    private LlmCallLogModels() {}

    public record BatchRequest(List<CallInput> calls) {}

    public record CallInput(
            @JsonProperty("call_id") String callId,
            @JsonProperty("agent_thread_id") String agentThreadId,
            @JsonProperty("turn_id") String turnId,
            @JsonProperty("node_name") String nodeName,
            String provider,
            @JsonProperty("model_name") String modelName,
            @JsonProperty("call_type") String callType,
            @JsonProperty("input_tokens") Long inputTokens,
            @JsonProperty("output_tokens") Long outputTokens,
            @JsonProperty("duration_ms") Long durationMs,
            String status,
            @JsonProperty("error_code") String errorCode,
            @JsonProperty("error_message") String errorMessage,
            @JsonProperty("started_at") Instant startedAt,
            @JsonProperty("finished_at") Instant finishedAt
    ) {}

    public record BatchResult(int accepted, int duplicates) {}

    public record CountResult(@JsonProperty("turn_id") String turnId, long count) {}
}
