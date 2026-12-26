package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 为单轮检索核定当前发布版、实体与原文，父段缓存不承担资格判断且外部IO不进入事务。
 */
@Service
@Profile("business-mysql")
@ConditionalOnProperty(name={"knowledge.enabled","knowledge.search.enabled"},havingValue="true")
public class KnowledgeSearchAuthority {
    private final JdbcTemplate jdbc;
    private final ObjectMapper json;
    private final KnowledgeContent content;
    private final KnowledgeSettings library;
    private final KnowledgeIndexSettings index;
    private final KnowledgeSearchSettings search;
    private final KnowledgeParentCache cache;
    public KnowledgeSearchAuthority(JdbcTemplate jdbc,ObjectMapper json,KnowledgeContent content,KnowledgeSettings library,
            KnowledgeIndexSettings index,KnowledgeSearchSettings search,KnowledgeParentCache cache) {
        this.jdbc=jdbc;this.json=json;this.content=content;this.library=library;this.index=index;this.search=search;this.cache=cache;
    }
    private static final String CURRENT=" FROM knowledge_document d JOIN knowledge_version v ON v.version_id=d.current_version_id JOIN knowledge_task t ON t.version_id=v.version_id AND t.kind='INDEX' WHERE d.scope_id=? AND d.deleted_at IS NULL AND v.state='READY' AND NOT v.stopped AND v.qa_enabled AND v.confirmed_at IS NOT NULL AND t.state='READY' AND t.manifest_hash IS NOT NULL AND t.target_fingerprint=?";
    public Map<String,Object> catalog() {
        var rows=jdbc.queryForList("SELECT d.document_id,v.version_id,v.metadata_json,t.target_fingerprint,t.manifest_hash"+CURRENT+" ORDER BY d.document_id LIMIT 1001",library.scope(),index.fingerprint);
        if (rows.size()>1000) throw new IllegalStateException("知识目录超过本轮上限");
        var items=new ArrayList<Map<String,Object>>();
        for (var row:rows) items.add(Map.of("document_id",row.get("document_id"),"version_id",row.get("version_id"),"index_fingerprint",row.get("target_fingerprint"),"manifest_hash",row.get("manifest_hash"),"metadata",read(row.get("metadata_json"))));
        var faqs=library.scope().startsWith("shop:") ? jdbc.queryForList(
            "select faq_id,question,answer,revision from faq_shop where shop_id=? and not deleted order by faq_id",library.scope().substring(5)) : List.of();
        return Map.of("faqs",faqs,"scope_id",library.scope(),"items",items,"intent_terms",search.intents,"synonyms",search.synonyms,
            "scope_description",search.scopeDescription,"scope_subjects",search.scopeSubjects,"aspect_terms",search.aspectTerms,
            "capabilities",Map.of("answer",search.answerEnabled,"multihop",search.multihopEnabled));
    }
    public Map<String,Object> validate(JsonNode request) {
        if (request==null || request.size()!=4 || !request.has("candidates") || !request.has("products") || !request.has("materials") || !request.path("expand").isBoolean()
                || !request.path("candidates").isArray() || request.path("candidates").size()>60) throw new IllegalArgumentException("知识来源核验请求无效");
        Set<String> products=entities(request.path("products")),materials=entities(request.path("materials"));
        var items=json.createArrayNode();var seen=new HashSet<String>();var parents=new HashMap<String,JsonNode>();
        for (JsonNode ref:request.path("candidates")) {
            if (ref.size()!=6 || !ref.path("document_id").asText().matches("[a-f0-9-]{36}") || !ref.path("version_id").asText().matches("[a-f0-9-]{36}")
                    || !ref.path("chunk_id").asText().matches("[a-f0-9-]{36}:p:[0-9]+:c:[0-9]+") || !ref.path("hash").asText().matches("[a-f0-9]{64}")
                    || !ref.path("manifest_hash").asText().matches("[a-f0-9]{64}") || !ref.path("index_fingerprint").asText().equals(index.fingerprint)
                    || !seen.add(ref.path("chunk_id").asText())) throw new IllegalArgumentException("知识来源标识无效");
            var rows=jdbc.queryForList("SELECT d.document_id,v.version_id,v.metadata_json,t.manifest_hash,t.target_fingerprint"+CURRENT+" AND d.document_id=? AND v.version_id=?",library.scope(),index.fingerprint,ref.path("document_id").asText(),ref.path("version_id").asText());
            if (rows.isEmpty()) continue;
            var version=rows.getFirst();var meta=read(version.get("metadata_json"));
            if (!ref.path("manifest_hash").asText().equals(version.get("manifest_hash")) || !applicable(meta,products,materials)) continue;
            var chunks=jdbc.queryForList("SELECT * FROM knowledge_chunk WHERE chunk_id=? AND version_id=? AND parent_id IS NOT NULL",ref.path("chunk_id").asText(),version.get("version_id"));
            if (chunks.isEmpty()) continue;
            var row=chunks.getFirst();String text=(String)row.get("text");
            if (!ref.path("hash").asText().equals(row.get("text_hash")) || !KnowledgeContent.hash(text).equals(row.get("text_hash"))) continue;
            ObjectNode item=block(row,text);item.put("document_id",(String)version.get("document_id"));item.put("version_id",(String)version.get("version_id"));
            item.put("index_fingerprint",index.fingerprint);item.put("manifest_hash",(String)version.get("manifest_hash"));item.set("source_metadata",meta);
            if (request.path("expand").booleanValue()) {
                String parentId=(String)row.get("parent_id");
                if (!parents.containsKey(parentId)) parents.put(parentId,parent(parentId,(String)version.get("version_id")));
                JsonNode parent=parents.get(parentId);
                if (parent!=null) item.set("parent",parent);else item.put("parent_omitted",true);
            }
            // Redis fallback/refill may overlap deletion; only a final current MySQL read can admit the snapshot.
            if (current(ref.path("document_id").asText(),ref.path("version_id").asText())) items.add(item);
        }
        return Map.of("items",items);
    }
    private boolean current(String document,String version) {
        return !jdbc.queryForList("SELECT d.document_id"+CURRENT+" AND d.document_id=? AND v.version_id=?",library.scope(),index.fingerprint,document,version).isEmpty();
    }
    private JsonNode parent(String id,String version) {
        long start=System.nanoTime();boolean hit=false;
        try {
            var rows=jdbc.queryForList("SELECT chunk_id,version_id,text_hash,locator_json,metadata_json,CHAR_LENGTH(text) AS text_length FROM knowledge_chunk WHERE chunk_id=? AND version_id=? AND parent_id IS NULL",id,version);
            if (rows.isEmpty()) return null;var row=rows.getFirst();
            if (((Number)row.get("text_length")).intValue()>search.parentCharacters) return null;
            String key="knowledge:"+library.scope()+":"+version+":parent:"+id+":"+row.get("text_hash");
            JsonNode cached=cache.get(key);
            if (validCache(cached,row)) {hit=true;return cached;}
            String text=jdbc.queryForObject("SELECT text FROM knowledge_chunk WHERE chunk_id=? AND version_id=?",String.class,id,version);
            if (!KnowledgeContent.hash(text).equals(row.get("text_hash"))) throw new IllegalStateException("权威父段摘要不符");
            ObjectNode value=block(row,text);value.put("schema_version",1);value.put("version_id",version);cache.put(key,value);return value;
        } finally {cache.admitted(hit,System.nanoTime()-start);}
    }
    private boolean validCache(JsonNode value,Map<String,Object> row) {
        return value!=null && value.path("schema_version").asInt()==1 && value.path("chunk_id").asText().equals(row.get("chunk_id"))
            && value.path("version_id").asText().equals(row.get("version_id")) && value.path("hash").asText().equals(row.get("text_hash"))
            && value.path("text").isTextual() && KnowledgeContent.hash(value.path("text").asText()).equals(row.get("text_hash"))
            && value.path("locator").equals(read(row.get("locator_json"))) && value.path("metadata").equals(read(row.get("metadata_json")));
    }
    private ObjectNode block(Map<String,Object> row,String text) {
        var item=json.createObjectNode().put("chunk_id",(String)row.get("chunk_id")).put("hash",(String)row.get("text_hash")).put("text",text);
        if (row.get("parent_id")!=null) item.put("parent_id",(String)row.get("parent_id"));
        item.set("locator",read(row.get("locator_json")));item.set("metadata",read(row.get("metadata_json")));return item;
    }
    private static Set<String> entities(JsonNode values) {
        if (!values.isArray() || values.size()>20) throw new IllegalArgumentException("知识实体范围无效");
        var result=new HashSet<String>();for (var value:values) {
            if (!value.isTextual() || value.asText().isBlank() || value.asText().length()>200 || !result.add(value.asText())) throw new IllegalArgumentException("知识实体范围无效");
        }return result;
    }
    private static boolean applicable(JsonNode meta,Set<String> products,Set<String> materials) {
        Set<String> ownProducts=entities(meta.path("product_refs")),ownMaterials=entities(meta.path("material_refs"));
        if (!ownProducts.isEmpty()) return !Collections.disjoint(products,ownProducts) && (materials.isEmpty() || ownMaterials.isEmpty() || !Collections.disjoint(materials,ownMaterials));
        if (!ownMaterials.isEmpty()) return !Collections.disjoint(materials,ownMaterials);
        return true;
    }
    private JsonNode read(Object value) {try {return json.readTree((String)value);} catch (Exception invalid) {throw new IllegalStateException("权威知识JSON无效");}}
}
