package edu.demo.aftersales.dto;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 定义FAQ创建与同步领取的内部数据结构，对外字段由边界层显式投影。
 */
public final class FaqModels {
    private FaqModels() {}

    /** 已校验并规范化的创建快照，包含幂等标识及正文摘要。 */
    public record Draft(String faqId, String requestId, String requestHash, String title, String category,
                        String questions, String answer, String tags, String sourceName,
                        String sourceLocation, String version, String contentHash) {}

    /** 同步领取的版本、目标指纹和私有租约快照，用于生成稳定操作标识及出站请求。 */
    public record Claim(String faqId, long revision, String contentHash, String indexFingerprint,
                        String leaseToken, String action, int attempts) {
        public String operationId() {
            return edu.demo.aftersales.service.faq.FaqContent.sha256(
                    faqId + ":" + revision + ":" + contentHash + ":" + indexFingerprint);
        }
        public Map<String, Object> request() {
            Map<String, Object> value = new LinkedHashMap<>();
            value.put("operation_id", operationId());
            value.put("faq_id", faqId);
            value.put("revision", revision);
            value.put("action", action);
            value.put("content_hash", contentHash);
            value.put("index_fingerprint", indexFingerprint);
            return value;
        }
    }
}
