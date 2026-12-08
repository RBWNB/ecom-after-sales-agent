package edu.demo.aftersales.service.knowledge;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 隔离Fake与C112显式授权的真实索引目标，配置变化不自动重定向已有任务。
 */
@Component
public class KnowledgeIndexSettings {
    public final boolean enabled;
    public final String fingerprint;
    public KnowledgeIndexSettings(@Value("${knowledge.index.enabled:false}") boolean enabled,
            @Value("${knowledge.index.mode:disabled}") String mode,
            @Value("${knowledge.index.collection:knowledge_k2_verify_c104}") String collection) {
        boolean paid="store-live".equals(mode) && "shop_rag_live_v1".equals(collection) || "c112".equals(mode) && "knowledge_k5_live_c112".equals(collection);
        if (enabled && !paid && (!"fake".equals(mode) || !collection.matches("knowledge_k2_verify_[A-Za-z0-9_]+")))
            throw new IllegalArgumentException("知识索引需要隔离Fake或C112目标");
        this.enabled=enabled;
        this.fingerprint="knowledge-v1|parser-v1|split-c104-v1|"+(paid?"text-embedding-v4":"fake-knowledge-v1")+"|1024|cosine|"+collection+"|lexical-v1";
    }
}
