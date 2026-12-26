package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 用短事务持久化知识导入、解析租约、确认与墓碑，外部解析不进入事务。
 */
@Service
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
public class KnowledgeTransactions {
    private final JdbcTemplate jdbc;
    private final KnowledgeContent content;
    private final KnowledgeSettings settings;
    public KnowledgeTransactions(JdbcTemplate jdbc,KnowledgeContent content,KnowledgeSettings settings) {
        this.jdbc=jdbc;this.content=content;this.settings=settings;
    }
    public Map<String,Object> version(String id) { return readVersion(id,false); }
    /** 调用者先持有文档锁；当前读避免重复读旧快照覆盖已提交墓碑或退役状态。 */
    Map<String,Object> currentVersion(String id) { return readVersion(id,true); }
    private Map<String,Object> readVersion(String id,boolean current) {
        var rows=jdbc.queryForList("SELECT v.*,(SELECT target_fingerprint FROM knowledge_task WHERE version_id=v.version_id AND kind='INDEX') AS index_target,d.deleted_at,d.scope_id,d.current_version_id,(SELECT safe_error_code FROM knowledge_task WHERE version_id=v.version_id AND kind=CASE WHEN v.state='RETIRED' THEN 'DELETE' WHEN v.confirmed_at IS NOT NULL THEN 'INDEX' ELSE 'PARSE' END) AS safe_error_code,(SELECT state FROM knowledge_task WHERE version_id=v.version_id AND kind='DELETE') AS cleanup_state FROM knowledge_version v JOIN knowledge_document d ON d.document_id=v.document_id WHERE v.version_id=? AND d.scope_id=?" + (current?" FOR UPDATE":""),id,settings.scope());
        if (rows.isEmpty()) throw new NoSuchElementException(); return rows.getFirst();
    }
    public Map<String,Object> replay(String actor,String request,String digest) {
        var rows=jdbc.queryForList("SELECT version_id,request_hash FROM knowledge_version WHERE actor_id=? AND request_id=?",actor,request);
        if (rows.isEmpty()) return null;
        if (!digest.equals(rows.getFirst().get("request_hash"))) throw new IllegalStateException("请求内容冲突");
        return version((String)rows.getFirst().get("version_id"));
    }
    public List<Map<String,Object>> list(int offset,int limit) {
        if (offset<0 || limit<1 || limit>100) throw new IllegalArgumentException("分页无效");
        return jdbc.queryForList("""
                SELECT v.version_id,v.document_id,v.file_format,v.state,v.stopped,v.qa_enabled,v.created_at,d.deleted_at,d.current_version_id,
                       JSON_UNQUOTE(JSON_EXTRACT(v.metadata_json,'$.title')) AS title,
                       JSON_UNQUOTE(JSON_EXTRACT(v.metadata_json,'$.category')) AS category,
                       JSON_UNQUOTE(JSON_EXTRACT(v.metadata_json,'$.aliases')) AS aliases_json,
                       JSON_LENGTH(v.snapshot_json,'$.blocks') AS block_count,
                       GREATEST(COALESCE(v.controlled_at,v.created_at),(SELECT MAX(updated_at) FROM knowledge_task WHERE version_id=v.version_id)) AS updated_at,
                       v.published_at,
                       (SELECT a.display_name FROM log_operation o JOIN user_account a ON a.account_id=o.actor_id
                        WHERE o.biz_id=v.version_id AND o.biz_type='KNOWLEDGE_DOCUMENT' AND o.operation_type='CONFIRM_KNOWLEDGE'
                          AND o.result='SUCCESS' ORDER BY o.created_at DESC LIMIT 1) AS confirmed_by,
                       (SELECT state FROM knowledge_task WHERE version_id=v.version_id AND kind='DELETE') AS cleanup_state
                FROM knowledge_version v JOIN knowledge_document d ON d.document_id=v.document_id
                WHERE d.scope_id=? ORDER BY v.created_at DESC,v.version_id DESC LIMIT ? OFFSET ?
                """,settings.scope(),limit,offset);
    }
    @Transactional
    public Map<String,Object> create(String document,String actor,JsonNode metadata,String digest,String key,String hash,int bytes,String format) {
        Map<String,Object> old=replay(actor,metadata.path("request_id").asText(),digest); if (old!=null) return old;
        LocalDateTime now=now();
        if (document==null) {
            document=UUID.randomUUID().toString();
            jdbc.update("INSERT INTO knowledge_document(document_id,scope_id,title,created_at) VALUES(?,?,?,?)",document,settings.scope(),metadata.path("title").asText(),now);
        } else requireDocument(document);
        String version=UUID.randomUUID().toString();
        jdbc.update("INSERT INTO knowledge_version(version_id,document_id,actor_id,request_id,request_hash,metadata_json,file_key,file_hash,file_bytes,file_format,state,created_at,qa_enabled) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            version,document,actor,metadata.path("request_id").asText(),digest,content.encode(metadata),key,hash,bytes,format,"PARSE_PENDING",now,
            !(settings.scope().startsWith("shop:") && metadata.path("draft").asBoolean()));
        task(version,"PARSE",now); audit(version,actor,"UPLOAD_KNOWLEDGE",now);
        return version(version);
    }
    @Transactional
    public Map<String,Object> claim() {
        LocalDateTime now=now();
        // Document lock is always first, matching deletion/confirmation and preventing ACK races.
        var rows=jdbc.queryForList("SELECT t.task_id,t.version_id,v.document_id FROM knowledge_task t JOIN knowledge_version v ON v.version_id=t.version_id JOIN knowledge_document d ON d.document_id=v.document_id WHERE t.kind='PARSE' AND d.scope_id=? AND d.deleted_at IS NULL AND (t.state='PENDING' OR (t.state='RUNNING' AND t.lease_until<?)) ORDER BY t.updated_at LIMIT 1",settings.scope(),now);
        if (rows.isEmpty()) return null;
        var row=rows.getFirst(); requireDocument((String)row.get("document_id"));
        var task=jdbc.queryForMap("SELECT * FROM knowledge_task WHERE task_id=? FOR UPDATE",row.get("task_id"));
        if ("READY".equals(task.get("state")) || "FAILED".equals(task.get("state"))
                || "RUNNING".equals(task.get("state")) && ((LocalDateTime)task.get("lease_until")).isAfter(now)) return null;
        if (((Number)task.get("attempts")).intValue()>=3) {
            jdbc.update("UPDATE knowledge_task SET state='FAILED',safe_error_code='PARSE_CONFIRMATION_PENDING' WHERE task_id=?",row.get("task_id"));
            jdbc.update("UPDATE knowledge_version SET state='FAILED' WHERE version_id=?",row.get("version_id")); return null;
        }
        String lease=UUID.randomUUID().toString();
        jdbc.update("UPDATE knowledge_task SET state='RUNNING',attempts=attempts+1,lease_token=?,lease_until=?,updated_at=? WHERE task_id=?",lease,now.plusSeconds(180),now,row.get("task_id"));
        jdbc.update("UPDATE knowledge_version SET state='PARSING' WHERE version_id=?",row.get("version_id"));
        var result=new java.util.HashMap<>(version((String)row.get("version_id"))); result.put("lease_token",lease); return result;
    }
    @Transactional
    public boolean parsed(String id,String lease,JsonNode result) {
        Map<String,Object> row=version(id); requireDocument((String)row.get("document_id"));
        var tasks=jdbc.queryForList("SELECT * FROM knowledge_task WHERE version_id=? AND kind='PARSE' AND state='RUNNING' AND lease_token=? FOR UPDATE",id,lease);
        if (tasks.isEmpty() || !"PARSING".equals(row.get("state"))) return false;
        ObjectNode metadata=(ObjectNode)content.readMetadata(row.get("metadata_json"));
        if (metadata.path("draft").asBoolean()) {
            JsonNode parsed=result.path("snapshot");
            content.snapshot(parsed);
            var suggestions=metadata.putArray("suggestions");
            for (JsonNode item:result.path("suggestions")) {
                String field=item.path("field").asText(), value=item.path("value").asText(), quote=item.path("quote").asText();
                int ordinal=item.path("ordinal").asInt(-1);
                if (suggestions.size()>=64 || !List.of("title","category","product_refs","material_refs","aliases","synthetic").contains(field)
                        || value.isBlank() || value.length()>120 || quote.isBlank() || quote.length()>120
                        || !parsed.path("blocks").path(ordinal).path("text").asText().contains(quote)
                        || !List.of("category","synthetic").contains(field) && !quote.contains(value)) continue;
                boolean matched=!"product_refs".equals(field) || localProduct(value);
                suggestions.addObject().put("field",field).put("value",value).put("ordinal",ordinal)
                        .put("quote",quote).put("matched",matched);
            }
            var pages=metadata.putArray("image_pages");
            for (JsonNode page:result.path("image_pages"))
                if (page.isInt() && page.asInt()>0 && page.asInt()<=200 && pages.size()<200) pages.add(page.asInt());
            jdbc.update("UPDATE knowledge_version SET metadata_json=? WHERE version_id=?",content.encode(metadata),id);
            result=parsed;
        }
        String snapshot=content.snapshot(result);
        jdbc.update("UPDATE knowledge_version SET state='AWAITING_CONFIRMATION',snapshot_json=?,snapshot_hash=? WHERE version_id=? AND snapshot_json IS NULL",snapshot,KnowledgeContent.hash(snapshot),id);
        jdbc.update("UPDATE knowledge_task SET state='READY',safe_error_code=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE task_id=?",now(),tasks.getFirst().get("task_id"));
        return true;
    }
    @Transactional
    public void fail(String id,String lease,boolean permanent) {
        var row=version(id);
        if (row.get("deleted_at")!=null) return;
        requireDocument((String)row.get("document_id"));
        var tasks=jdbc.queryForList("SELECT * FROM knowledge_task WHERE version_id=? AND kind='PARSE' AND state='RUNNING' AND lease_token=? FOR UPDATE",id,lease);
        if (tasks.isEmpty()) return;
        boolean exhausted=permanent || ((Number)tasks.getFirst().get("attempts")).intValue()>=3;
        jdbc.update("UPDATE knowledge_task SET state=?,safe_error_code=?,lease_token=NULL,lease_until=NULL,updated_at=? WHERE task_id=?",exhausted?"FAILED":"PENDING",permanent?"PARSE_REJECTED":"PARSE_CONFIRMATION_PENDING",now(),tasks.getFirst().get("task_id"));
        jdbc.update("UPDATE knowledge_version SET state=? WHERE version_id=?",exhausted?"FAILED":"PARSE_PENDING",id);
    }
    private boolean localProduct(String product) {
        String scope=settings.scope();
        return scope.startsWith("shop:") && !jdbc.queryForList(
                "SELECT product_id FROM shop_product WHERE shop_id=? AND BINARY product_id=? FOR SHARE",
                String.class,scope.substring(5),product).isEmpty();
    }
    @Transactional
    public Map<String,Object> confirm(String id,String hash,String actor) {
        return confirm(id,hash,actor,null);
    }
    @Transactional
    public Map<String,Object> confirm(String id,String hash,String actor,JsonNode edits) {
        var row=version(id);requireDocument((String)row.get("document_id"));
        row=currentVersion(id);
        if (!hash.equals(row.get("snapshot_hash"))) throw new IllegalStateException("快照已变化");
        var stored=content.readMetadata(row.get("metadata_json"));
        if (row.get("confirmed_at")!=null) {
            if (edits!=null && !stored.equals(edits)) throw new IllegalStateException("该版本已由其他操作确认");
            return row;
        }
        if (stored.path("draft").asBoolean() != (edits!=null)) throw new IllegalArgumentException("须确认对应版本的资料");
        if (edits!=null) {
            if (!stored.path("request_id").equals(edits.path("request_id"))) throw new IllegalStateException("草稿已变化");
            if (settings.scope().startsWith("shop:")) {
                for (JsonNode product:edits.path("product_refs"))
                    if (!localProduct(product.asText())) throw new IllegalArgumentException("请核对本店商品编号");
            }
            if (edits.path("product_refs").size()>1 && !edits.path("aliases").isEmpty())
                throw new IllegalArgumentException("多商品资料不共用别名");
            jdbc.update("UPDATE knowledge_version SET metadata_json=? WHERE version_id=?",content.encode(edits),id);
        }
        if (!"AWAITING_CONFIRMATION".equals(row.get("state"))) throw new IllegalStateException("尚不可确认");
        jdbc.update("UPDATE knowledge_version SET state='INDEX_PENDING',confirmed_at=? WHERE version_id=?",now(),id);
        task(id,"INDEX",now());audit(id,actor,"CONFIRM_KNOWLEDGE",now());return currentVersion(id);
    }
    /** 只操作当前发布版。文档锁串行化发布、删除和控制，修订号防止重复提交触发二次重建。 */
    @Transactional
    public Map<String,Object> control(String id,String actor,String action,int revision,KnowledgeIndexSettings index) {
        requireDocument((String)version(id).get("document_id"));
        var row=currentVersion(id);
        if (!id.equals(row.get("current_version_id")) || !"READY".equals(row.get("state"))
                || row.get("confirmed_at")==null || ((Number)row.get("control_revision")).intValue()!=revision)
            throw new IllegalStateException("版本已变化，请刷新");
        boolean stopped=Boolean.TRUE.equals(row.get("stopped"));
        switch (action) {
            case "STOP","START" -> {
                boolean stop="STOP".equals(action);
                if (stopped==stop) throw new IllegalStateException("启停状态已变化");
                jdbc.update("UPDATE knowledge_version SET stopped=? WHERE version_id=?",stop,id);
            }
            case "QA_ON","QA_OFF" -> {
                boolean enable="QA_ON".equals(action);
                if (stopped || enable==Boolean.TRUE.equals(row.get("qa_enabled"))
                        || (enable && !index.fingerprint.equals(row.get("index_target"))))
                    throw new IllegalStateException("版本或索引目标已变化");
                jdbc.update("UPDATE knowledge_version SET qa_enabled=? WHERE version_id=?",enable,id);
            }
            case "REINDEX" -> {
                if (stopped || !index.enabled || jdbc.update("""
                        UPDATE knowledge_task SET state='PENDING',attempts=0,lease_token=NULL,lease_until=NULL,
                            safe_error_code=NULL,updated_at=?
                        WHERE version_id=? AND kind='INDEX' AND state='READY' AND target_fingerprint=? AND manifest_hash IS NOT NULL
                        """,now(),id,index.fingerprint)!=1) throw new IllegalStateException("当前无法重建索引");
                jdbc.update("UPDATE knowledge_version SET state='INDEX_PENDING',index_generation=index_generation+1 WHERE version_id=?",id);
            }
            default -> throw new IllegalArgumentException("未知版本操作");
        }
        jdbc.update("UPDATE knowledge_version SET control_revision=control_revision+1,controlled_at=? WHERE version_id=?",now(),id);
        audit(id,actor,action+"_KNOWLEDGE",now());
        return currentVersion(id);
    }
    @Transactional
    public Map<String,Object> retry(String id,String actor) {
        var row=version(id);
        var docs=jdbc.queryForList("SELECT * FROM knowledge_document WHERE document_id=? AND scope_id=? FOR UPDATE",row.get("document_id"),settings.scope());
        if (docs.isEmpty()) throw new NoSuchElementException();
        row=currentVersion(id);
        boolean cleanup=row.get("deleted_at")!=null || "RETIRED".equals(row.get("state"));
        String kind=cleanup?"DELETE":row.get("confirmed_at")!=null?"INDEX":"PARSE";
        var tasks=jdbc.queryForList("SELECT state FROM knowledge_task WHERE version_id=? AND kind=? FOR UPDATE",id,kind);
        if (tasks.isEmpty() || !"FAILED".equals(tasks.getFirst().get("state"))) throw new IllegalStateException("当前无需重试");
        // Keep target and staged manifest unchanged. Cleanup retry never revives a retired source.
        jdbc.update("UPDATE knowledge_task SET state='PENDING',attempts=0,lease_token=NULL,lease_until=NULL,safe_error_code=NULL,updated_at=? WHERE version_id=? AND kind=?",now(),id,kind);
        if (!cleanup) jdbc.update("UPDATE knowledge_version SET state=? WHERE version_id=?","INDEX".equals(kind)?"INDEX_PENDING":"PARSE_PENDING",id);
        audit(id,actor,"RETRY_KNOWLEDGE",now());return currentVersion(id);
    }
    @Transactional
    public void delete(String id,String actor) {
        var docs=jdbc.queryForList("SELECT * FROM knowledge_document WHERE document_id=? AND scope_id=? FOR UPDATE",id,settings.scope());
        if (docs.isEmpty()) throw new NoSuchElementException();
        if (docs.getFirst().get("deleted_at")!=null) return;
        jdbc.update("UPDATE knowledge_document SET deleted_at=?,current_version_id=NULL WHERE document_id=?",now(),id);
        jdbc.update("UPDATE knowledge_version SET state='RETIRED' WHERE document_id=?",id);
        jdbc.update("UPDATE knowledge_task t JOIN knowledge_version v ON v.version_id=t.version_id SET t.state='FAILED',t.lease_token=NULL,t.lease_until=NULL,t.safe_error_code='SOURCE_DELETED' WHERE v.document_id=? AND t.kind<>'DELETE'",id);
        // Already-finished cleanup stays finished; only new INDEX targets need cleanup tasks.
        for (var target:jdbc.queryForList("SELECT t.version_id,t.target_fingerprint FROM knowledge_task t JOIN knowledge_version v ON v.version_id=t.version_id WHERE v.document_id=? AND t.kind='INDEX' AND t.target_fingerprint IS NOT NULL",id)) {
            jdbc.update("INSERT INTO knowledge_task(task_id,version_id,kind,state,target_fingerprint,updated_at) VALUES(?,?, 'DELETE','PENDING',?,?) ON DUPLICATE KEY UPDATE state=IF(state='READY','READY','PENDING'),lease_token=NULL,lease_until=NULL,safe_error_code=NULL,updated_at=VALUES(updated_at)",UUID.randomUUID().toString(),target.get("version_id"),target.get("target_fingerprint"),now());
        }
        audit(id,actor,"DELETE_KNOWLEDGE",now());
    }
    public List<String> versionIds(String document) {
        return jdbc.queryForList("SELECT v.version_id FROM knowledge_version v JOIN knowledge_document d ON d.document_id=v.document_id WHERE d.document_id=? AND d.scope_id=?",String.class,document,settings.scope());
    }
    private void requireDocument(String id) {
        var docs=jdbc.queryForList("SELECT * FROM knowledge_document WHERE document_id=? AND scope_id=? FOR UPDATE",id,settings.scope());
        if (docs.isEmpty()) throw new NoSuchElementException();
        if (docs.getFirst().get("deleted_at")!=null) throw new IllegalStateException("文档已删除");
    }
    private void task(String id,String kind,LocalDateTime now) {
        jdbc.update("INSERT INTO knowledge_task(task_id,version_id,kind,state,updated_at) VALUES(?,?,?,'PENDING',?)",UUID.randomUUID().toString(),id,kind,now);
    }
    private void audit(String id,String actor,String operation,LocalDateTime now) {
        jdbc.update("INSERT INTO log_operation(id,customer_id,actor_id,operation_type,biz_type,biz_id,result,request_id,created_at) VALUES(?,NULL,?,?,'KNOWLEDGE_DOCUMENT',?,'SUCCESS',?,?)",UUID.randomUUID().toString(),actor,operation,id,UUID.randomUUID().toString(),now);
    }
    private static LocalDateTime now() { return LocalDateTime.now(ZoneOffset.UTC); }
}
