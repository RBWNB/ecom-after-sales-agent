package edu.demo.aftersales.service.business;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.Map;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.ObjectReader;
import edu.demo.aftersales.entity.BusinessOperationReceipt;
import edu.demo.aftersales.mapper.BusinessOperationReceiptMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 在业务事务中写入确定回执，重放时按原键及请求摘要返回安全结果。
 */
@Service
@Profile("business-mysql")
public class OperationReceipts {
    private final BusinessOperationReceiptMapper mapper;
    private final ObjectMapper json;
    private final ObjectReader reader;

    public OperationReceipts(BusinessOperationReceiptMapper mapper, ObjectMapper json) {
        this.mapper = mapper;
        this.json = json;
        this.reader = json.readerFor(new TypeReference<Map<String, Object>>() {})
                .with(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS);
    }

    public Map<String, Object> find(String customer, String operation, String key, String hash) {
        BusinessOperationReceipt receipt = mapper.find(customer, operation, key);
        if (receipt == null) return null;
        if (!receipt.requestHash.equals(hash)) {
            throw new IllegalStateException("同一幂等键不能用于不同的业务内容");
        }
        try {
            return reader.readValue(receipt.resultJson);
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("业务回执读取失败");
        }
    }

    /** 调用方负责仅传业务记录引用及可公开投影，不保存原始请求凭据。 */
    @Transactional(propagation = Propagation.MANDATORY)
    public void save(String customer, String operation, String key, String hash, Map<String, Object> result) {
        BusinessOperationReceipt receipt = new BusinessOperationReceipt();
        receipt.receiptId = UUID.randomUUID().toString();
        receipt.customerId = customer;
        receipt.operationType = operation;
        receipt.idempotencyKey = key;
        receipt.requestHash = hash;
        receipt.createdAt = LocalDateTime.now(ZoneOffset.UTC);
        try {
            receipt.resultJson = json.writeValueAsString(result);
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("业务回执无法保存");
        }
        mapper.insert(receipt);
    }
}
