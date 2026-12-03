package edu.demo.aftersales.service.business;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.NoSuchElementException;
import java.util.UUID;
import java.util.regex.Pattern;

import edu.demo.aftersales.entity.SysOperationLog;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DataAccessException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 在业务事务回滚后，通过独立事务追加经过脱敏的失败审计。
 */
@Service
@Profile("business-mysql")
public class FailedBusinessAudit {
    private static final Pattern IDENTIFIER = Pattern.compile("[A-Za-z0-9_.:/-]{1,80}");

    private final SysOperationLogMapper auditMapper;

    public FailedBusinessAudit(SysOperationLogMapper auditMapper) {
        this.auditMapper = auditMapper;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void record(String operationType, String bizType, String bizId,
                       String agentThreadId, RuntimeException failure) {
        recordForActor(MysqlTicketService.DEMO_CUSTOMER_ID, operationType, bizType, bizId, agentThreadId, failure);
    }

    /** 调用方提供可信服务认证后的客户或维护者标识。 */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void recordForActor(String actorId, String operationType, String bizType, String bizId,
                               String agentThreadId, RuntimeException failure) {
        write(actorId, null, operationType, bizType, bizId, agentThreadId, failure);
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void recordForPortalAccount(String accountId, String customerId, String operationType, String bizType,
                                       String bizId, String agentThreadId, RuntimeException failure) {
        write(customerId, UUID.fromString(accountId).toString(), operationType, bizType, bizId, agentThreadId, failure);
    }

    private void write(String actorId, String accountId, String operationType, String bizType, String bizId,
                       String agentThreadId, RuntimeException failure) {
        if (accountId == null && (actorId == null || actorId.length() > 64 || !IDENTIFIER.matcher(actorId).matches())) {
            throw new IllegalArgumentException("Unknown audit actor");
        }
        String code = failureCode(failure);
        SysOperationLog audit = new SysOperationLog();
        audit.id = UUID.randomUUID().toString();
        audit.customerId = actorId;
        audit.operationType = operationType;
        audit.bizType = bizType;
        audit.bizId = safeIdentifier(bizId);
        audit.result = "FAILED";
        // A failed attempt must not reserve the business idempotency key. A later
        // successful retry still needs to insert its SUCCESS row under that key.
        audit.requestId = "failure-" + UUID.randomUUID();
        audit.agentThreadId = safeIdentifier(agentThreadId);
        audit.failCode = code;
        audit.failReason = switch (code) {
            case "VALIDATION_REJECTED" -> "业务请求未通过校验";
            case "NOT_FOUND" -> "业务记录不存在";
            case "BUSINESS_CONFLICT" -> "业务状态或请求内容冲突";
            case "PERSISTENCE_ERROR" -> "业务数据写入失败";
            default -> "业务操作未完成";
        };
        audit.createdAt = LocalDateTime.now(ZoneOffset.UTC);
        auditMapper.insert(audit);
        if (accountId != null) auditMapper.assignPortalActor(audit.id, accountId);
    }

    private String failureCode(RuntimeException failure) {
        if (failure instanceof org.springframework.web.server.ResponseStatusException status) {
            return switch (status.getStatusCode().value()) {
                case 400 -> "VALIDATION_REJECTED";
                case 403 -> "FORBIDDEN";
                case 404 -> "NOT_FOUND";
                case 409 -> "BUSINESS_CONFLICT";
                default -> "OPERATION_ERROR";
            };
        }
        if (failure instanceof NoSuchElementException) return "NOT_FOUND";
        if (failure instanceof IllegalArgumentException) return "VALIDATION_REJECTED";
        if (failure instanceof IllegalStateException) return "BUSINESS_CONFLICT";
        if (failure instanceof DataAccessException) return "PERSISTENCE_ERROR";
        return "OPERATION_ERROR";
    }

    private String safeIdentifier(String value) {
        return value != null && IDENTIFIER.matcher(value).matches() ? value : null;
    }
}
