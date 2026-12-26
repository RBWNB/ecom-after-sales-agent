package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import java.util.Set;
import java.util.function.Supplier;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import edu.demo.aftersales.service.business.FailedBusinessAudit;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 编排原件落盘和安全预览，删除提交后在事务外尽力清理父段缓存，失败审计不掩盖原始失败。
 */
@Service
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
public class KnowledgeService {
    private final KnowledgeTransactions tx;
    private final KnowledgeFiles files;
    private final KnowledgeContent content;
    private final ObjectMapper json;
    private final FailedBusinessAudit audit;
    private final KnowledgeParentCache cache;
    private final KnowledgeSettings settings;
    private final KnowledgeSearchSettings search;
    public KnowledgeService(KnowledgeTransactions tx,KnowledgeFiles files,KnowledgeContent content,ObjectMapper json,FailedBusinessAudit audit,KnowledgeParentCache cache,KnowledgeSettings settings,KnowledgeSearchSettings search) {
        this.search=search;
        this.tx=tx;this.files=files;this.content=content;this.json=json;this.audit=audit;this.cache=cache;this.settings=settings;
    }
    public Map<String,Object> upload(String doc,String actor,JsonNode input,String filename,byte[] bytes) {
        return mutation(actor,"UPLOAD_KNOWLEDGE",doc,()->{
            String format=content.format(filename,bytes); JsonNode metadata=content.uploadMetadata(input,format);
            String hash=KnowledgeContent.hash(bytes);
            String digest=KnowledgeContent.hash(content.encode(java.util.Arrays.asList(doc,metadata,hash,format)));
            Map<String,Object> previous=tx.replay(actor,metadata.path("request_id").asText(),digest);
            if (previous!=null) return project(previous);
            String key=files.save(bytes);
            try { return project(tx.create(doc,actor,metadata,digest,key,hash,bytes.length,format)); }
            catch (DuplicateKeyException race) {
                var replay=tx.replay(actor,metadata.path("request_id").asText(),digest);
                if (replay==null) throw race; return project(replay);
            }
        });
    }
    public Map<String,Object> detail(String id) { return project(tx.version(id)); }
    public Map<String,Object> list(int offset,int limit) {
        return Map.of("items",tx.list(offset,limit).stream().map(row->{
            var item=new java.util.LinkedHashMap<>(row);
            for (String key:java.util.List.of("created_at","deleted_at","updated_at","published_at")) item.put(key,utc(row.get(key)));
            return item;
        }).toList(),"enabled",true,"capabilities",Map.of("search",search.enabled,"answer",search.answerEnabled));
    }
    public Map<String,Object> confirm(String id,JsonNode input,String actor) {
        return mutation(actor,"CONFIRM_KNOWLEDGE",id,()->{
            if (input==null || input.size()!=(input.has("metadata")?3:2) || !input.path("confirmed").isBoolean() || !input.path("confirmed").booleanValue()
                    || !input.path("snapshot_hash").asText().matches("[a-f0-9]{64}")) throw new IllegalArgumentException("请核对解析结果并确认原快照");
            JsonNode edits=input.has("metadata")?content.metadata(input.path("metadata")):null;
            return project(tx.confirm(id,input.path("snapshot_hash").asText(),actor,edits));
        });
    }
    public Map<String,Object> retry(String id,String actor) { return mutation(actor,"RETRY_KNOWLEDGE",id,()->project(tx.retry(id,actor))); }
    public void delete(String id,String actor) { mutation(actor,"DELETE_KNOWLEDGE",id,()->{tx.delete(id,actor);
        try {tx.versionIds(id).forEach(version->cache.evict(settings.scope(),version));}
        catch (RuntimeException ignored) { /* Tombstone is committed; derived-cache cleanup cannot change its outcome. */ }
        return null;}); }
    public byte[] original(String id) {
        var row=tx.version(id);
        if (row.get("deleted_at")!=null) throw new IllegalStateException("文档已删除");
        byte[] bytes=files.read((String)row.get("file_key"));
        if (!KnowledgeContent.hash(bytes).equals(row.get("file_hash"))) throw new IllegalStateException("原件摘要不符");
        return bytes;
    }
    private Map<String,Object> project(Map<String,Object> row) {
        var result=new java.util.LinkedHashMap<String,Object>();
        for (String key:Set.of("version_id","document_id","file_hash","file_bytes","file_format","state","snapshot_hash","confirmed_at","created_at","safe_error_code","cleanup_state")) result.put(key,row.get(key));
        for (String key:java.util.List.of("confirmed_at","created_at")) result.put(key,utc(row.get(key)));
        result.put("deleted",row.get("deleted_at")!=null); result.put("scope_id",row.get("scope_id"));
        try {
            result.put("metadata",json.readTree((String)row.get("metadata_json")));
            result.put("snapshot",row.get("snapshot_json")==null ? null : json.readTree((String)row.get("snapshot_json")));
        } catch (java.io.IOException invalid) { throw new IllegalStateException("权威快照不可读",invalid); }
        // Task errors are safe codes; file keys and leases are never public projections.
        result.put("index_published","READY".equals(row.get("state")) && row.get("deleted_at")==null && row.get("version_id").equals(row.get("current_version_id")));
        result.put("effective",false); // READY仅描述索引；回答许可由独立开关与每轮来源/语义门禁决定。
        result.put("test_only",true);
        return result;
    }
    private static Object utc(Object value) {
        return value instanceof java.time.LocalDateTime time ? time.atOffset(java.time.ZoneOffset.UTC).toString() : value;
    }
    private <T> T mutation(String actor,String op,String id,Supplier<T> action) {
        try { return action.get(); }
        catch (RuntimeException failure) {
            try { audit.recordForPortalAccount(actor,null,op,"KNOWLEDGE_DOCUMENT",id,null,failure); }
            catch (RuntimeException ignored) { /* Audit failure never replaces the original rejection. */ }
            throw failure;
        }
    }
}
