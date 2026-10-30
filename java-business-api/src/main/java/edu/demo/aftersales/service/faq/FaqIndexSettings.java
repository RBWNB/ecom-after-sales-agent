package edu.demo.aftersales.service.faq;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 校验FAQ索引配置，提供同步开关及模型、维度和集合共同确定的索引指纹。
 */
@Component
@Profile("business-mysql")
public class FaqIndexSettings {
    private final boolean enabled;
    private final String fingerprint;

    public FaqIndexSettings(@Value("${faq.index.sync-enabled:false}") boolean enabled,
                            @Value("${faq.index.model:text-embedding-v4}") String model,
                            @Value("${faq.index.dimension:1024}") int dimension,
                            @Value("${faq.index.collection:after_sales_faq_managed_v1}") String collection) {
        if (!model.matches("[A-Za-z0-9_.-]{1,80}") || dimension < 1 || dimension > 8192
                || !collection.matches("[A-Za-z0-9_.-]{3,100}")) {
            throw new IllegalArgumentException("FAQ索引配置无效");
        }
        this.enabled = enabled;
        this.fingerprint = model + "|" + dimension + "|cosine|faq-v1|" + collection;
    }

    public boolean enabled() { return enabled; }
    public String fingerprint() { return fingerprint; }
}
