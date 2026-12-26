package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 以文档锁和租约校验分块暂存、双清单发布及清理回执，事务内不执行外部索引工作。
 */
@Service
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
public class KnowledgeIndexTransactions {
    private final JdbcTemplate jdbc;
    private final ObjectMapper json;
    private final KnowledgeContent content;
    private final KnowledgeTransactions sources;
    private final KnowledgeChunkManifest manifests;
    private final KnowledgeIndexSettings settings;
    private final KnowledgeSettings library;
    public KnowledgeIndexTransactions(JdbcTemplate jdbc,ObjectMapper json,KnowledgeContent content,KnowledgeTransactions sources,
            KnowledgeChunkManifest manifests,KnowledgeIndexSettings settings,KnowledgeSettings library) {
        this.jdbc=jdbc;this.json=json;this.content=content;this.sources=sources;this.manifests=manifests;this.settings=settings;this.library=library;
    }
    @Transactional
    public Map<String,Object> claim() {
        var now=now();
        var rows=jdbc.queryForList("SELECT t.task_id,v.version_id,v.document_id FROM knowledge_task t JOIN knowledge_version v ON v.version_id=t.version_id JOIN knowledge_document d ON d.document_id=v.document_id WHERE d.scope_id=? AND t.kind IN ('INDEX','DELETE') AND (t.target_fingerprint IS NULL OR t.target_fingerprint=?) AND (t.state='PENDING' OR (t.state='RUNNING' AND t.lease_until<?)) ORDER BY CASE WHEN t.kind='DELETE' THEN 0 ELSE 1 END,t.updated_at,t.task_id LIMIT 1",library.scope(),settings.fingerprint,now);
        if (rows.isEmpty()) return null;
        var candidate=rows.getFirst();lock((String)candidate.get("document_id"));
        var task=jdbc.queryForMap("SELECT * FROM knowledge_task WHERE task_id=? FOR UPDATE",candidate.get("task_id"));
        if (!"PENDING".equals(task.get("state")) && !("RUNNING".equals(task.get("state")) && ((LocalDateTime)task.get("lease_until")).isBefore(now))) return null;
        String id=(String)candidate.get("version_id"),kind=(String)task.get("kind");var version=sources.currentVersion(id);
        if ("INDEX".equals(kind) && (version.get("deleted_at")!=null || "RETIRED".equals(version.get("state")) || version.get("confirmed_at")==null)) {
            jdbc.update("UPDATE knowledge_task SET state='FAILED',safe_error_code='SOURCE_RETIRED' WHERE task_id=?",task.get("task_id"));return null;
        }
        if (((Number)task.get("attempts")).intValue()>=3) {
            jdbc.update("UPDATE knowledge_task SET state='FAILED',safe_error_code='INDEX_CONFIRMATION_PENDING',lease_token=NULL,lease_until=NULL WHERE task_id=?",task.get("task_id"));
            if ("INDEX".equals(kind)) jdbc.update("UPDATE knowledge_version SET state='FAILED' WHERE version_id=? AND state<>'RETIRED'",id);
            return null;
        }
        String lease=UUID.randomUUID().toString();
        jdbc.update("UPDATE knowledge_task SET state='RUNNING',attempts=attempts+1,lease_token=?,lease_until=?,target_fingerprint=COALESCE(target_fingerprint,?),updated_at=? WHERE task_id=?",lease,now.plusSeconds(120),settings.fingerprint,now,task.get("task_id"));
        if ("INDEX".equals(kind)) jdbc.update("UPDATE knowledge_version SET state='INDEXING' WHERE version_id=?",id);
        return Map.of("version_id",id,"kind",kind,"lease_token",lease,"fingerprint",settings.fingerprint);
    }
    public Map<String,Object> target(String id,String kind) {
        if (!Set.of("INDEX","DELETE").contains(kind)) throw new IllegalArgumentException("任务类型无效");
        var version=sources.version(id);
        var task=jdbc.queryForMap("SELECT * FROM knowledge_task WHERE version_id=? AND kind=?",id,kind);
        var result=new LinkedHashMap<String,Object>();
        result.put("version_id",id);result.put("document_id",version.get("document_id"));result.put("state",version.get("state"));
        result.put("deleted",version.get("deleted_at")!=null);result.put("confirmed",version.get("confirmed_at")!=null);
        result.put("snapshot_hash",version.get("snapshot_hash"));result.put("snapshot",read(version.get("snapshot_json")));
        result.put("fingerprint",task.get("target_fingerprint"));result.put("lease_token",task.get("lease_token"));
        result.put("index_generation",version.get("index_generation"));
        result.put("task_state",task.get("state"));result.put("manifest_hash",task.get("manifest_hash"));result.put("chunks",chunks(id));return result;
    }
    @Transactional
    public void stage(Map<String,Object> claim,JsonNode response) {
        String id=(String)claim.get("version_id");var version=sources.version(id);lock((String)version.get("document_id"));
        if (!"INDEX".equals(claim.get("kind"))) throw new IllegalArgumentException("不是索引任务");
        active(claim);version=sources.currentVersion(id);
        if (version.get("deleted_at")!=null || !"INDEXING".equals(version.get("state"))) throw new IllegalStateException("源已退役");
        var rows=response.path("chunks");String hash=manifests.validate(id,read(version.get("snapshot_json")),rows);
        if (!hash.equals(response.path("manifest_hash").asText())) throw new IllegalArgumentException("整版摘要无效");
        JsonNode stored=chunks(id);
        if (!stored.isEmpty()) {
            if (!stored.equals(rows)) throw new IllegalStateException("块内容不可变");
        } else for (JsonNode row:rows) jdbc.update("INSERT INTO knowledge_chunk(chunk_id,version_id,ordinal,parent_id,text,text_hash,locator_json,metadata_json) VALUES(?,?,?,?,?,?,?,?)",
            row.path("chunk_id").asText(),id,row.path("ordinal").asInt(),row.path("parent_id").isNull()?null:row.path("parent_id").asText(),
            row.path("text").asText(),row.path("text_hash").asText(),content.encode(row.path("locator")),content.encode(row.path("metadata")));
        jdbc.update("UPDATE knowledge_task SET manifest_hash=? WHERE version_id=? AND kind='INDEX'",hash,id);
    }
    @Transactional
    public boolean acknowledge(Map<String,Object> claim,JsonNode receipt) {
        String id=(String)claim.get("version_id"),kind=(String)claim.get("kind");var version=sources.version(id);
        var document=lock((String)version.get("document_id"));
        var task=matching(claim);if (task==null) return false;
        version=sources.currentVersion(id);
        if (!id.equals(receipt.path("version_id").asText()) || !claim.get("fingerprint").equals(receipt.path("fingerprint").asText())) throw new IllegalArgumentException("目标回执不匹配");
        if ("DELETE".equals(kind)) {
            if (!receipt.path("deleted").isBoolean() || !receipt.path("deleted").booleanValue()
                    || !(document.get("deleted_at")!=null || "RETIRED".equals(version.get("state")))) throw new IllegalArgumentException("清理回执无效");
        } else {
            if (document.get("deleted_at")!=null || !"INDEXING".equals(version.get("state"))) return false;
            if (receipt.path("index_generation").asInt(0)!=((Number)version.get("index_generation")).intValue())
                throw new IllegalArgumentException("索引代次不匹配");
            var blocks=chunks(id);String hash=manifests.validate(id,read(version.get("snapshot_json")),blocks);
            JsonNode children=manifests.children(blocks);
            if (!hash.equals(task.get("manifest_hash")) || !hash.equals(receipt.path("manifest_hash").asText())
                    || !version.get("snapshot_hash").equals(receipt.path("snapshot_hash").asText())
                    || !children.equals(receipt.path("vector_sources")) || !children.equals(receipt.path("lexical_sources"))) throw new IllegalArgumentException("双清单不完整");
            String current=(String)document.get("current_version_id");
            if (current!=null && !id.equals(current)) {
                var previous=sources.currentVersion(current);
                int order=((LocalDateTime)previous.get("created_at")).compareTo((LocalDateTime)version.get("created_at"));
                if (order>0 || order==0 && current.compareTo(id)>0) {
                    jdbc.update("UPDATE knowledge_version SET state='RETIRED' WHERE version_id=?",id);
                    jdbc.update("UPDATE knowledge_task SET state='FAILED',safe_error_code='SOURCE_RETIRED',lease_token=NULL,lease_until=NULL WHERE task_id=?",task.get("task_id"));
                    cleanup(id,(String)task.get("target_fingerprint"));return false;
                }
                jdbc.update("UPDATE knowledge_version SET state='RETIRED' WHERE version_id=?",current);
                String oldTarget=jdbc.queryForObject("SELECT target_fingerprint FROM knowledge_task WHERE version_id=? AND kind='INDEX'",String.class,current);
                cleanup(current,oldTarget);
            }
            jdbc.update("UPDATE knowledge_version SET state='READY',published_at=COALESCE(published_at,?) WHERE version_id=?",now(),id);
            jdbc.update("UPDATE knowledge_document SET current_version_id=? WHERE document_id=?",id,version.get("document_id"));
        }
        jdbc.update("UPDATE knowledge_task SET state='READY',safe_error_code=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE task_id=?",now(),task.get("task_id"));
        return true;
    }
    @Transactional
    public void fail(Map<String,Object> claim,boolean permanent) {
        fail(claim,permanent,0);
    }
    @Transactional
    public void fail(Map<String,Object> claim,boolean permanent,int status) {
        var version=sources.version((String)claim.get("version_id"));lock((String)version.get("document_id"));
        var task=matching(claim);if (task==null) return;
        version=sources.currentVersion((String)claim.get("version_id"));
        boolean exhausted=permanent || ((Number)task.get("attempts")).intValue()>=3;
        String code=status==424?"INDEX_USAGE_UNKNOWN":status==429?"INDEX_BUDGET_EXHAUSTED":permanent?"INDEX_REJECTED":"INDEX_CONFIRMATION_PENDING";
        jdbc.update("UPDATE knowledge_task SET state=?,safe_error_code=?,lease_token=NULL,lease_until=NULL,updated_at=? WHERE task_id=?",exhausted?"FAILED":"PENDING",code,now(),task.get("task_id"));
        if ("INDEX".equals(claim.get("kind")) && version.get("deleted_at")==null && !"RETIRED".equals(version.get("state"))) jdbc.update("UPDATE knowledge_version SET state=? WHERE version_id=?",exhausted?"FAILED":"INDEX_PENDING",claim.get("version_id"));
    }
    private Map<String,Object> matching(Map<String,Object> claim) {
        var rows=jdbc.queryForList("SELECT * FROM knowledge_task WHERE version_id=? AND kind=? AND state='RUNNING' AND lease_token=? AND target_fingerprint=? AND lease_until>=? FOR UPDATE",claim.get("version_id"),claim.get("kind"),claim.get("lease_token"),claim.get("fingerprint"),now());
        return rows.isEmpty()?null:rows.getFirst();
    }
    private void active(Map<String,Object> claim) { if (matching(claim)==null) throw new IllegalStateException("索引租约已变化"); }
    private Map<String,Object> lock(String id) { return jdbc.queryForMap("SELECT * FROM knowledge_document WHERE document_id=? AND scope_id=? FOR UPDATE",id,library.scope()); }
    private void cleanup(String id,String target) {
        if (target!=null) jdbc.update("INSERT IGNORE INTO knowledge_task(task_id,version_id,kind,state,target_fingerprint,updated_at) VALUES(?,?,'DELETE','PENDING',?,?)",UUID.randomUUID().toString(),id,target,now());
    }
    public JsonNode chunks(String id) {
        var result=json.createArrayNode();
        for (var row:jdbc.queryForList("SELECT * FROM knowledge_chunk WHERE version_id=? ORDER BY ordinal",id)) {
            var item=json.createObjectNode();item.put("chunk_id",(String)row.get("chunk_id"));item.put("ordinal",((Number)row.get("ordinal")).intValue());
            if (row.get("parent_id")==null) item.putNull("parent_id");else item.put("parent_id",(String)row.get("parent_id"));
            item.put("text",(String)row.get("text"));item.put("text_hash",(String)row.get("text_hash"));
            item.set("locator",read(row.get("locator_json")));item.set("metadata",read(row.get("metadata_json")));result.add(item);
        }
        return result;
    }
    private JsonNode read(Object value) { try {return value==null?json.nullNode():json.readTree((String)value);} catch (Exception failure) {throw new IllegalStateException("源JSON无效");} }
    private static LocalDateTime now() { return LocalDateTime.now(ZoneOffset.UTC); }
}
