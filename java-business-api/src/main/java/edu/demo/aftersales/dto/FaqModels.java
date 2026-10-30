package edu.demo.aftersales.dto;

import java.util.LinkedHashMap;
import java.util.Map;

/** Internal typed boundaries; public wire fields are explicitly projected snake_case. */
public final class FaqModels {
    private FaqModels() {}

    public record Draft(String faqId, String requestId, String requestHash, String title, String category,
                        String questions, String answer, String tags, String sourceName,
                        String sourceLocation, String version, String contentHash) {}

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
