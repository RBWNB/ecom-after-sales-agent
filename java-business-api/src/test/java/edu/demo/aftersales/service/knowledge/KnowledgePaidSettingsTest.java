package edu.demo.aftersales.service.knowledge;

import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.*;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/06
 * @Description 仅离线核验C112真实与Fake指纹隔离，不创建索引或调用供应商。
 */
class KnowledgePaidSettingsTest {
    @Test void explicitC112TargetDoesNotReinterpretFakeOrOtherCollections() {
        var real=new KnowledgeIndexSettings(true,"c112","knowledge_k5_live_c112");
        assertThat(real.fingerprint).contains("|text-embedding-v4|").doesNotContain("fake-knowledge");
        var fake=new KnowledgeIndexSettings(true,"fake","knowledge_k2_verify_test");
        assertThat(fake.fingerprint).contains("|fake-knowledge-v1|");
        assertThatThrownBy(()->new KnowledgeIndexSettings(true,"c112","knowledge_k2_verify_test")).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->new KnowledgeIndexSettings(true,"fake","knowledge_k5_live_c112")).isInstanceOf(IllegalArgumentException.class);
    }
}
