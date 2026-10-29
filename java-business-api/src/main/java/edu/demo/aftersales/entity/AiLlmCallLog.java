package edu.demo.aftersales.entity;

import java.time.LocalDateTime;
import java.util.Objects;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 模型调用日志实体，保存调用关联、Token用量和耗时等观测元数据。
 */
@TableName("ai_llm_call_log")
public class AiLlmCallLog {
    @TableId(value = "id", type = IdType.INPUT)
    public String id;
    public String callId;
    public String agentThreadId;
    public String turnId;
    public String nodeName;
    public String provider;
    public String modelName;
    public String callType;
    public Long inputTokens;
    public Long outputTokens;
    public Long durationMs;
    public String status;
    public String errorCode;
    public String errorMessage;
    public LocalDateTime startedAt;
    public LocalDateTime finishedAt;
    public LocalDateTime createdAt;

    /** 比较调用内容，入库主键和创建时间不参与同一call_id的幂等内容校验。 */
    public boolean sameCall(AiLlmCallLog other) {
        return other != null
                && Objects.equals(callId, other.callId)
                && Objects.equals(agentThreadId, other.agentThreadId)
                && Objects.equals(turnId, other.turnId)
                && Objects.equals(nodeName, other.nodeName)
                && Objects.equals(provider, other.provider)
                && Objects.equals(modelName, other.modelName)
                && Objects.equals(callType, other.callType)
                && Objects.equals(inputTokens, other.inputTokens)
                && Objects.equals(outputTokens, other.outputTokens)
                && Objects.equals(durationMs, other.durationMs)
                && Objects.equals(status, other.status)
                && Objects.equals(errorCode, other.errorCode)
                && Objects.equals(errorMessage, other.errorMessage)
                && Objects.equals(startedAt, other.startedAt)
                && Objects.equals(finishedAt, other.finishedAt);
    }
}
