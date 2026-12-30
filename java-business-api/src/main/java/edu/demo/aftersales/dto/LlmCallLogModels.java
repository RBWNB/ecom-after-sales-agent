package edu.demo.aftersales.dto;

import java.time.Instant;
import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 定义 AI 调用元数据批量上报与对账接口使用的请求和响应模型。
 */
public final class LlmCallLogModels {
    private LlmCallLogModels() {}

    /** 调用日志批量请求，仅包含调用元数据列表。 */
    public record BatchRequest(List<CallInput> calls) {}

    /** 单次适配器调用的元数据，不保存提示词、答复或密钥。 */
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

    /** 批次中新增记录数与已存在的重复记录数。 */
    public record BatchResult(int accepted, int duplicates) {}

    /** 指定请求轮次已入库的调用日志数量。 */
    public record CountResult(@JsonProperty("turn_id") String turnId, long count) {}

    /** 仅返回逐笔对账所需的非敏感字段。 */
    public record Receipt(
            @JsonProperty("call_id") String callId,
            @JsonProperty("turn_id") String turnId,
            @JsonProperty("node_name") String nodeName,
            String provider,
            @JsonProperty("model_name") String modelName,
            @JsonProperty("call_type") String callType,
            @JsonProperty("input_tokens") Long inputTokens,
            @JsonProperty("output_tokens") Long outputTokens,
            String status) {}
}
