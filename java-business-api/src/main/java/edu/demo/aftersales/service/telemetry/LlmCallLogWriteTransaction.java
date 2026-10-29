package edu.demo.aftersales.service.telemetry;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;

import edu.demo.aftersales.dto.LlmCallLogModels.BatchResult;
import edu.demo.aftersales.entity.AiLlmCallLog;
import edu.demo.aftersales.mapper.AiLlmCallLogMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 在单个事务内批量写入 AI 调用日志，按 call_id 去重并拒绝内容冲突。
 */
@Service
@Profile("business-mysql")
class LlmCallLogWriteTransaction {
    private final AiLlmCallLogMapper mapper;

    LlmCallLogWriteTransaction(AiLlmCallLogMapper mapper) {
        this.mapper = mapper;
    }

    @Transactional
    public BatchResult writeBatch(List<AiLlmCallLog> calls) {
        int accepted = 0;
        int duplicates = 0;
        for (AiLlmCallLog call : calls) {
            AiLlmCallLog existing = mapper.selectByCallId(call.callId);
            if (existing != null) {
                if (!call.sameCall(existing)) {
                    throw new ResponseStatusException(HttpStatus.CONFLICT, "call_id 已用于不同调用内容");
                }
                duplicates++;
                continue;
            }
            call.id = UUID.randomUUID().toString();
            call.createdAt = LocalDateTime.now(ZoneOffset.UTC);
            // A concurrent insert may race this lookup. Let DuplicateKeyException leave
            // the transaction so Spring rolls the entire batch back before retrying.
            mapper.insert(call);
            accepted++;
        }
        return new BatchResult(accepted, duplicates);
    }
}
