package edu.demo.aftersales.service.telemetry;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

import edu.demo.aftersales.dto.LlmCallLogModels.BatchResult;
import edu.demo.aftersales.dto.LlmCallLogModels.CallInput;
import edu.demo.aftersales.dto.LlmCallLogModels.CountResult;
import edu.demo.aftersales.dto.LlmCallLogModels.Receipt;
import edu.demo.aftersales.entity.AiLlmCallLog;
import edu.demo.aftersales.mapper.AiLlmCallLogMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 校验 AI 调用元数据，协调批量去重写入与并发冲突重试，并提供轮次计数。
 */
@Service
@Profile("business-mysql")
public class LlmCallLogService {
    private static final int MAX_BATCH_SIZE = 50;
    private static final int MAX_RACE_RETRIES = 3;
    private static final long MAX_UNSIGNED_INT = 4_294_967_295L;
    private static final Pattern UUID_PATTERN = Pattern.compile(
            "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}");
    private static final Pattern CODE_PATTERN = Pattern.compile("[A-Z][A-Z0-9_]{0,63}");
    private static final Pattern IDENTIFIER_PATTERN = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.:/-]*");
    private static final Set<String> CALL_TYPES = Set.of(
            "AGENT_CHAT", "DOCUMENT_METADATA", "EVIDENCE_CHECK", "QUERY_EMBEDDING", "INDEX_EMBEDDING");
    private static final Set<String> STATUSES = Set.of("SUCCESS", "FAILED");

    private final AiLlmCallLogMapper mapper;
    private final LlmCallLogWriteTransaction writeTransaction;

    LlmCallLogService(AiLlmCallLogMapper mapper, LlmCallLogWriteTransaction writeTransaction) {
        this.mapper = mapper;
        this.writeTransaction = writeTransaction;
    }

    public BatchResult insertBatch(List<CallInput> input) {
        if (input == null || input.isEmpty() || input.size() > MAX_BATCH_SIZE) {
            throw badRequest("calls 必须包含 1 到 50 条调用记录");
        }
        List<AiLlmCallLog> calls = input.stream().map(this::validate).toList();
        for (int attempt = 0; attempt <= MAX_RACE_RETRIES; attempt++) {
            try {
                return writeTransaction.writeBatch(calls);
            } catch (DuplicateKeyException race) {
                // Spring has rolled this transaction back before this catch block runs.
                for (AiLlmCallLog call : calls) {
                    AiLlmCallLog existing = mapper.selectByCallId(call.callId);
                    if (existing != null && !call.sameCall(existing)) {
                        throw new ResponseStatusException(HttpStatus.CONFLICT,
                                "call_id 已用于不同调用内容");
                    }
                }
                if (attempt == MAX_RACE_RETRIES) {
                    throw race;
                }
            }
        }
        throw new IllegalStateException("AI 调用日志重试次数已用尽");
    }

    public CountResult countByTurn(String turnId) {
        String normalizedTurnId = requireUuid(turnId, "turn_id");
        return new CountResult(normalizedTurnId, mapper.countByTurnId(normalizedTurnId));
    }

    private AiLlmCallLog validate(CallInput input) {
        if (input == null) {
            throw badRequest("calls 不能包含空记录");
        }
        AiLlmCallLog call = new AiLlmCallLog();
        call.callId = requireUuid(input.callId(), "call_id");
        call.agentThreadId = optionalText(input.agentThreadId(), 80, "agent_thread_id");
        call.turnId = input.turnId() == null ? null : requireUuid(input.turnId(), "turn_id");
        call.nodeName = optionalText(input.nodeName(), 64, "node_name");
        call.provider = requireIdentifier(input.provider(), 48, "provider");
        call.modelName = requireIdentifier(input.modelName(), 100, "model_name");
        call.callType = requireMember(input.callType(), CALL_TYPES, "call_type");
        call.inputTokens = nonNegative(input.inputTokens(), "input_tokens");
        call.outputTokens = nonNegative(input.outputTokens(), "output_tokens");
        if (input.durationMs() == null || input.durationMs() < 0 || input.durationMs() > MAX_UNSIGNED_INT) {
            throw badRequest("duration_ms 必须在 0 到 4294967295 之间");
        }
        call.durationMs = input.durationMs();
        call.status = requireMember(input.status(), STATUSES, "status");
        call.errorCode = optionalCode(input.errorCode());
        if ("SUCCESS".equals(call.status) && call.errorCode != null) {
            throw badRequest("成功调用不能包含 error_code");
        }
        if (input.startedAt() == null || input.finishedAt() == null) {
            throw badRequest("started_at 和 finished_at 不能为空");
        }
        Instant startedAt = input.startedAt().truncatedTo(ChronoUnit.MICROS);
        Instant finishedAt = input.finishedAt().truncatedTo(ChronoUnit.MICROS);
        if (finishedAt.isBefore(startedAt)) {
            throw badRequest("finished_at 不能早于 started_at");
        }
        // Raw error_message can contain prompts or API keys; derive a fixed safe summary.
        call.errorMessage = "FAILED".equals(call.status) ? safeErrorMessage(call.errorCode) : null;
        call.startedAt = toUtc(startedAt);
        call.finishedAt = toUtc(finishedAt);
        return call;
    }

    private String requireUuid(String value, String field) {
        if (value == null || !UUID_PATTERN.matcher(value).matches()) {
            throw badRequest(field + " 必须是标准 UUID");
        }
        return UUID.fromString(value).toString();
    }

    private String requireIdentifier(String value, int maxLength, String field) {
        if (value == null || value.length() > maxLength || !IDENTIFIER_PATTERN.matcher(value).matches()) {
            throw badRequest(field + " 格式或长度不正确");
        }
        return value;
    }

    private String optionalText(String value, int maxLength, String field) {
        if (value == null) {
            return null;
        }
        if (value.isBlank() || value.length() > maxLength || value.chars().anyMatch(Character::isISOControl)) {
            throw badRequest(field + " 格式或长度不正确");
        }
        return value;
    }

    private String requireMember(String value, Set<String> allowed, String field) {
        if (value == null || !allowed.contains(value)) {
            throw badRequest(field + " 不在允许值内");
        }
        return value;
    }

    private Long nonNegative(Long value, String field) {
        if (value != null && value < 0) {
            throw badRequest(field + " 不能为负数");
        }
        return value;
    }

    private String optionalCode(String value) {
        if (value == null) {
            return null;
        }
        if (!CODE_PATTERN.matcher(value).matches()) {
            throw badRequest("error_code 必须是长度不超过 64 的稳定大写代码");
        }
        return value;
    }

    private String safeErrorMessage(String errorCode) {
        String safe = switch (errorCode == null ? "UNKNOWN" : errorCode) {
            case "TIMEOUT" -> "模型调用超时";
            case "RATE_LIMITED" -> "模型服务限流";
            case "AUTH_FAILED" -> "模型服务鉴权失败";
            case "TLS_ERROR" -> "模型服务安全连接失败";
            case "DNS_ERROR" -> "模型服务域名解析失败";
            case "NETWORK_ERROR" -> "模型服务连接失败";
            case "BAD_RESPONSE" -> "模型返回内容无效";
            case "CANCELLED" -> "模型调用已取消";
            default -> "模型调用失败";
        };
        return safe.substring(0, Math.min(safe.length(), 500));
    }

    private LocalDateTime toUtc(Instant instant) {
        return LocalDateTime.ofInstant(instant, ZoneOffset.UTC);
    }

    private ResponseStatusException badRequest(String reason) {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, reason);
    }

    public List<Receipt> receipts(String turnId) {
        return mapper.receipts(requireUuid(turnId, "turn_id")).stream()
                .map(row -> new Receipt(row.callId, row.turnId, row.nodeName, row.provider,
                        row.modelName, row.callType, row.inputTokens, row.outputTokens, row.status))
                .toList();
    }
}
