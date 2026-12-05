package edu.demo.aftersales.service.knowledge;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 限制K2仅在显式Fake目标构建派生索引，配置变化不自动重定向已有任务。
 */
@Component
public class KnowledgeIndexSettings {
    public final boolean enabled;
    public final String fingerprint;
    public KnowledgeIndexSettings(@Value("${knowledge.index.enabled:false}") boolean enabled,
            @Value("${knowledge.index.mode:disabled}") String mode,
            @Value("${knowledge.index.collection:knowledge_k2_verify_c104}") String collection) {
        if (enabled && (!"fake".equals(mode) || !collection.matches("knowledge_k2_verify_[A-Za-z0-9_]+")))
            throw new IllegalArgumentException("K2只支持显式独立Fake目标");
        this.enabled=enabled;
        this.fingerprint="knowledge-v1|parser-v1|split-c104-v1|fake-knowledge-v1|1024|cosine|"+collection+"|lexical-v1";
    }
}
