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
 * @Description 管理单店检索、回答及多跳开关和可信范围词表，不将行业提示或相似度当作实体授权。
 */
@Component
public class KnowledgeSearchSettings {
    public final boolean enabled;
    public final List<String> intents;
    public final JsonNode synonyms;
    public final int parentCharacters;
    public final boolean answerEnabled,multihopEnabled;
    public final String scopeDescription;
    public final List<String> scopeSubjects;
    public final JsonNode aspectTerms;
    public KnowledgeSearchSettings(KnowledgeSettings library,ObjectMapper json,
            @Value("${knowledge.search.enabled:false}") boolean enabled,
            @Value("${knowledge.search.intent-terms:资料,说明,材料,规格,参数,政策,保养}") String intents,
            @Value("${knowledge.search.synonyms-json:{}}") String synonyms,
            @Value("${knowledge.search.max-parent-characters:24000}") int parentCharacters,
            @Value("${knowledge.answer.enabled:false}") boolean answerEnabled,
            @Value("${knowledge.multihop.enabled:false}") boolean multihopEnabled,
            @Value("${knowledge.search.scope-description:本店已发布资料与售后服务}") String scopeDescription,
            @Value("${knowledge.search.scope-subjects:}") String scopeSubjects,
            @Value("${knowledge.search.aspect-terms-json:{\"material\":[\"材料\",\"材质\",\"成分\"],\"care\":[\"洗护\",\"怎么洗\"],\"drying\":[\"烘干\"],\"size\":[\"尺寸\",\"长度\"],\"policy\":[\"政策\",\"运费\"]}}") String aspectTerms) {
        if (enabled && !library.enabled || parentCharacters<1 || parentCharacters>500000) throw new IllegalArgumentException("知识查询配置无效");
        this.enabled=enabled;this.parentCharacters=parentCharacters;
        if (answerEnabled && !enabled || multihopEnabled && !answerEnabled || scopeDescription.isBlank() || scopeDescription.length()>500)
            throw new IllegalArgumentException("知识回答配置无效");
        this.answerEnabled=answerEnabled;this.multihopEnabled=multihopEnabled;this.scopeDescription=scopeDescription;
        this.scopeSubjects=Arrays.stream(scopeSubjects.split(",")).map(String::trim).filter(s->!s.isEmpty()).toList();
        if (this.scopeSubjects.size()>100 || this.scopeSubjects.stream().anyMatch(s->s.length()>100)) throw new IllegalArgumentException("知识范围配置无效");
        try {this.aspectTerms=json.readTree(aspectTerms);} catch (Exception invalid) {throw new IllegalArgumentException("知识问题方面配置无效");}
        if (!this.aspectTerms.isObject() || this.aspectTerms.isEmpty() || this.aspectTerms.size()>20) throw new IllegalArgumentException("知识问题方面配置无效");
        this.aspectTerms.fields().forEachRemaining(entry->{
            if (!entry.getKey().matches("[a-z][a-z0-9_]{0,63}") || !entry.getValue().isArray() || entry.getValue().isEmpty() || entry.getValue().size()>20)
                throw new IllegalArgumentException("知识问题方面配置无效");
            entry.getValue().forEach(value->{if (!value.isTextual() || value.asText().isBlank() || value.asText().length()>100)
                throw new IllegalArgumentException("知识问题方面配置无效");});
        });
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
