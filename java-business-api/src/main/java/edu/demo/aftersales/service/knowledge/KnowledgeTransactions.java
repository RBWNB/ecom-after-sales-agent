package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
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
        var rows=jdbc.queryForList("SELECT v.*,d.deleted_at,d.scope_id,d.current_version_id,(SELECT safe_error_code FROM knowledge_task WHERE version_id=v.version_id AND kind=CASE WHEN v.state='RETIRED' THEN 'DELETE' WHEN v.confirmed_at IS NOT NULL THEN 'INDEX' ELSE 'PARSE' END) AS safe_error_code,(SELECT state FROM knowledge_task WHERE version_id=v.version_id AND kind='DELETE') AS cleanup_state FROM knowledge_version v JOIN knowledge_document d ON d.document_id=v.document_id WHERE v.version_id=? AND d.scope_id=?" + (current?" FOR UPDATE":""),id,settings.scope());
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
        return jdbc.queryForList("SELECT v.version_id,v.document_id,d.title,v.state,v.created_at,d.deleted_at,d.current_version_id,(SELECT state FROM knowledge_task WHERE version_id=v.version_id AND kind='DELETE') AS cleanup_state FROM knowledge_version v JOIN knowledge_document d ON d.document_id=v.document_id WHERE d.scope_id=? ORDER BY v.created_at DESC,v.version_id DESC LIMIT ? OFFSET ?",settings.scope(),limit,offset);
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
        jdbc.update("INSERT INTO knowledge_version(version_id,document_id,actor_id,request_id,request_hash,metadata_json,file_key,file_hash,file_bytes,file_format,state,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            version,document,actor,metadata.path("request_id").asText(),digest,content.encode(metadata),key,hash,bytes,format,"PARSE_PENDING",now);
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
        jdbc.update("UPDATE knowledge_task SET state='RUNNING',attempts=attempts+1,lease_token=?,lease_until=?,updated_at=? WHERE task_id=?",lease,now.plusSeconds(90),now,row.get("task_id"));
        jdbc.update("UPDATE knowledge_version SET state='PARSING' WHERE version_id=?",row.get("version_id"));
        var result=new java.util.HashMap<>(version((String)row.get("version_id"))); result.put("lease_token",lease); return result;
    }
    @Transactional
    public boolean parsed(String id,String lease,JsonNode result) {
        Map<String,Object> row=version(id); requireDocument((String)row.get("document_id"));
        var tasks=jdbc.queryForList("SELECT * FROM knowledge_task WHERE version_id=? AND kind='PARSE' AND state='RUNNING' AND lease_token=? FOR UPDATE",id,lease);
        if (tasks.isEmpty() || !"PARSING".equals(row.get("state"))) return false;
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
    @Transactional
    public Map<String,Object> confirm(String id,String hash,String actor) {
        var row=version(id);requireDocument((String)row.get("document_id"));
        row=version(id);
        if (!hash.equals(row.get("snapshot_hash"))) throw new IllegalStateException("快照已变化");
        if (row.get("confirmed_at")!=null) return row;
        if (!"AWAITING_CONFIRMATION".equals(row.get("state"))) throw new IllegalStateException("尚不可确认");
        jdbc.update("UPDATE knowledge_version SET state='INDEX_PENDING',confirmed_at=? WHERE version_id=?",now(),id);
        task(id,"INDEX",now());audit(id,actor,"CONFIRM_KNOWLEDGE",now());return version(id);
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
        jdbc.update("INSERT INTO sys_operation_log(id,customer_id,actor_id,operation_type,biz_type,biz_id,result,request_id,created_at) VALUES(?,NULL,?,?,'KNOWLEDGE_DOCUMENT',?,'SUCCESS',?,?)",UUID.randomUUID().toString(),actor,operation,id,UUID.randomUUID().toString(),now);
    }
    private static LocalDateTime now() { return LocalDateTime.now(ZoneOffset.UTC); }
}
