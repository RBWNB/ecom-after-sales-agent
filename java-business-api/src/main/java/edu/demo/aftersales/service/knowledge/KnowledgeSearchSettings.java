package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Arrays;
import java.util.List;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 固定单店知识查询开关与可配置语言提示，不将行业或相似度当作实体授权。
 */
@Component
public class KnowledgeSearchSettings {
    public final boolean enabled;
    public final List<String> intents;
    public final JsonNode synonyms;
    public final int parentCharacters;
    public KnowledgeSearchSettings(KnowledgeSettings library,ObjectMapper json,
            @Value("${knowledge.search.enabled:false}") boolean enabled,
            @Value("${knowledge.search.intent-terms:资料,说明,材料,规格,参数,政策,保养}") String intents,
            @Value("${knowledge.search.synonyms-json:{}}") String synonyms,
            @Value("${knowledge.search.max-parent-characters:24000}") int parentCharacters) {
        if (enabled && !library.enabled || parentCharacters<1 || parentCharacters>500000) throw new IllegalArgumentException("知识查询配置无效");
        this.enabled=enabled;this.parentCharacters=parentCharacters;
        this.intents=Arrays.stream(intents.split(",")).map(String::trim).filter(s->!s.isEmpty()).toList();
        try { this.synonyms=json.readTree(synonyms); } catch (Exception invalid) {throw new IllegalArgumentException("知识查询同义词配置无效");}
        if (!this.synonyms.isObject() || this.synonyms.size()>100) throw new IllegalArgumentException("知识查询同义词配置无效");
        this.synonyms.fields().forEachRemaining(entry->{
            if (entry.getKey().isBlank() || entry.getKey().length()>100 || !entry.getValue().isArray() || entry.getValue().size()>20)
                throw new IllegalArgumentException("知识查询同义词配置无效");
            entry.getValue().forEach(value->{if (!value.isTextual() || value.asText().isBlank() || value.asText().length()>100) throw new IllegalArgumentException("知识查询同义词配置无效");});
        });
    }
}
