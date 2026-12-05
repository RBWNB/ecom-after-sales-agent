package edu.demo.aftersales.service.knowledge;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.*;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 在独立MySQL验证整版发布与租约故障矩阵；索引回执为合成替身，不证明真实语义效果。
 */
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "knowledge.enabled=true","knowledge.index.enabled=false","knowledge.scope=k2-index-tests",
    "knowledge.scope-id=k2-index-tests","knowledge.poll-ms=3600000","knowledge.storage-path=${KNOWLEDGE_TEST_STORAGE_PATH:./work/knowledge/test-originals}",
    "after-sales.auth.mode=sa-token","after-sales.auth.internal-token=knowledge-offline-service-token-1234567890",
    "after-sales.auth.admin-password=KnowledgeOfflineTest123!","faq.index.sync-enabled=false"})
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named="RUN_MYSQL_KNOWLEDGE",matches="true")
class MysqlKnowledgeIndexTest {
    @Autowired KnowledgeService service;
    @Autowired KnowledgeTransactions sources;
    @Autowired KnowledgeIndexTransactions tx;
    @Autowired KnowledgeChunkManifest manifests;
    @Autowired ObjectMapper json;
    @Autowired JdbcTemplate jdbc;
    @Autowired KnowledgeIndexSettings settings;
    @Autowired org.springframework.transaction.support.TransactionTemplate transaction;
    @BeforeEach void independentDatabaseOnly() throws Exception {KnowledgeTestDatabase.assertIsolated(jdbc);}
    private final List<String> documents=new ArrayList<>();
    private String actor() {return jdbc.queryForObject("SELECT account_id FROM portal_account WHERE role='ADMIN' LIMIT 1",String.class);}
    private JsonNode fixture() throws Exception {return json.readTree(getClass().getResourceAsStream("/knowledge-c104-fixture.json"));}
    private String prepare(String document) throws Exception {
        var metadata=json.valueToTree(Map.of("request_id",UUID.randomUUID().toString(),"title","K2 合成说明","category","任意类别",
            "product_refs",List.of("A17"),"material_refs",List.of("F03"),"aliases",List.of(),"synthetic",true));
        var row=service.upload(document,actor(),metadata,"a.txt","合成文档".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        String id=(String)row.get("version_id");documents.add((String)row.get("document_id"));
        var parse=sources.claim();assertThat(parse.get("version_id")).isEqualTo(id);
        sources.parsed(id,(String)parse.get("lease_token"),fixture().path("snapshot"));
        sources.confirm(id,(String)sources.version(id).get("snapshot_hash"),actor());return id;
    }
    private ObjectNode prepared(String id) throws Exception {
        JsonNode rows=json.readTree(fixture().path("chunks").toString().replace(fixture().path("version_id").asText(),id));
        var result=json.createObjectNode();result.set("chunks",rows);result.put("manifest_hash",manifests.hash(rows));return result;
    }
    private ObjectNode receipt(String id) throws Exception {
        var result=json.createObjectNode().put("version_id",id).put("fingerprint",settings.fingerprint)
            .put("snapshot_hash",(String)sources.version(id).get("snapshot_hash"));
        var rows=tx.chunks(id);result.put("manifest_hash",manifests.hash(rows));
        result.set("vector_sources",manifests.children(rows));result.set("lexical_sources",manifests.children(rows));return result;
    }
    private void publish(String id) throws Exception {
        var claim=tx.claim();assertThat(claim.get("version_id")).isEqualTo(id);
        tx.stage(claim,prepared(id));assertThat(tx.acknowledge(claim,receipt(id))).isTrue();
    }
    private String current(String id) {return jdbc.queryForObject("SELECT current_version_id FROM knowledge_document WHERE document_id=(SELECT document_id FROM knowledge_version WHERE version_id=?)",String.class,id);}
    private void expire(String id) {jdbc.update("UPDATE knowledge_task SET lease_until='2000-01-01' WHERE version_id=? AND kind='INDEX'",id);}
    @AfterEach void retireOnlyOwnFixtures() {
        for (String doc:new HashSet<>(documents)) {
            service.delete(doc,actor());
            // These tests check authority transactions, not physical cleanup; prevent fixtures leaking into later claims.
            jdbc.update("UPDATE knowledge_task t JOIN knowledge_version v ON v.version_id=t.version_id SET t.state='FAILED',t.lease_token=NULL,t.lease_until=NULL WHERE v.document_id=?",doc);
        }
    }
    @Test void crossLanguageHashUnicodeSpansAndImmutableRows() throws Exception {
        var fixture=fixture();assertThat(manifests.validate(fixture.path("version_id").asText(),fixture.path("snapshot"),fixture.path("chunks"))).isEqualTo(fixture.path("manifest_hash").asText());
        String id=prepare(null);var claim=tx.claim();var rows=prepared(id);tx.stage(claim,rows);tx.stage(claim,rows);
        assertThat(tx.chunks(id)).isEqualTo(rows.path("chunks"));
        var altered=prepared(id);((ObjectNode)altered.path("chunks").get(1).path("metadata")).put("start",1);
        assertThatThrownBy(()->tx.stage(claim,altered)).isInstanceOf(IllegalArgumentException.class);
        assertThat(tx.chunks(id)).isEqualTo(rows.path("chunks"));
        assertThat(current(id)).isNull();
    }
    @Test void fullDualManifestIsRequiredAndPublicationIsNotQuestionAnswering() throws Exception {
        String id=prepare(null);var claim=tx.claim();tx.stage(claim,prepared(id));
        for (String field:List.of("vector_sources","lexical_sources")) {
            var invalid=receipt(id);invalid.set(field,json.createArrayNode());
            assertThatThrownBy(()->tx.acknowledge(claim,invalid)).isInstanceOf(IllegalArgumentException.class);
            assertThat(current(id)).isNull();assertThat(service.detail(id).get("state")).isEqualTo("INDEXING");
        }
        var bad=receipt(id).put("snapshot_hash","0".repeat(64));
        assertThatThrownBy(()->tx.acknowledge(claim,bad)).isInstanceOf(IllegalArgumentException.class);
        assertThat(tx.acknowledge(claim,receipt(id))).isTrue();
        assertThat(current(id)).isEqualTo(id);
        assertThat(service.detail(id)).containsEntry("index_published",true).containsEntry("effective",false).containsEntry("test_only",true);
        assertThat(tx.acknowledge(claim,receipt(id))).isFalse();
    }
    @Test void expiredAndOldAcknowledgementsCannotPublishAfterRecovery() throws Exception {
        String id=prepare(null);var old=tx.claim();tx.stage(old,prepared(id));expire(id);
        assertThat(tx.acknowledge(old,receipt(id))).isFalse();
        var fresh=tx.claim();assertThat(fresh.get("lease_token")).isNotEqualTo(old.get("lease_token"));
        assertThat(tx.acknowledge(old,receipt(id))).isFalse();
        tx.stage(fresh,prepared(id));assertThat(tx.acknowledge(fresh,receipt(id))).isTrue();
    }
    @Test void finiteRetryPreservesStagedChunksAndTarget() throws Exception {
        String id=prepare(null);var first=tx.claim();tx.stage(first,prepared(id));
        tx.fail(first,false);var second=tx.claim();tx.fail(second,false);var third=tx.claim();tx.fail(third,false);
        assertThat(tx.claim()).isNull();assertThat(service.detail(id)).containsEntry("state","FAILED").containsEntry("safe_error_code","INDEX_CONFIRMATION_PENDING");
        service.retry(id,actor());var retry=tx.claim();assertThat(retry.get("fingerprint")).isEqualTo(first.get("fingerprint"));
        tx.stage(retry,prepared(id));assertThat(tx.acknowledge(retry,receipt(id))).isTrue();
    }
    @Test void failedNewVersionKeepsOldPublishedThenReplacementRetiresOld() throws Exception {
        String old=prepare(null);publish(old);String doc=(String)sources.version(old).get("document_id");
        String next=prepare(doc);var failed=tx.claim();tx.stage(failed,prepared(next));tx.fail(failed,true);
        assertThat(current(next)).isEqualTo(old);assertThat(service.detail(old).get("index_published")).isEqualTo(true);
        service.retry(next,actor());publish(next);
        assertThat(current(next)).isEqualTo(next);assertThat(service.detail(old).get("state")).isEqualTo("RETIRED");
        assertThatThrownBy(()->service.retry(old,actor())).isInstanceOf(IllegalStateException.class);
        var cleanup=tx.claim();assertThat(cleanup).containsEntry("kind","DELETE").containsEntry("version_id",old);
        tx.fail(cleanup,true);service.retry(old,actor());cleanup=tx.claim();
        assertThat(tx.acknowledge(cleanup,json.createObjectNode().put("version_id",old).put("fingerprint",settings.fingerprint).put("deleted",true))).isTrue();
        assertThat(current(next)).isEqualTo(next);
    }
    @Test void delayedOlderVersionCannotReplaceNewerVersion() throws Exception {
        String old=prepare(null);String doc=(String)sources.version(old).get("document_id");var pending=tx.claim();tx.stage(pending,prepared(old));
        String next=prepare(doc);publish(next);
        // Complete old cleanup tasks first only if they exist; this case old was never current.
        assertThat(tx.acknowledge(pending,receipt(old))).isFalse();
        assertThat(current(next)).isEqualTo(next);assertThat(service.detail(old).get("state")).isEqualTo("RETIRED");
    }
    @Test void deleteImmediatelyRevokesAndOldIndexAckCannotResurrect() throws Exception {
        String id=prepare(null);var claim=tx.claim();tx.stage(claim,prepared(id));
        service.delete((String)sources.version(id).get("document_id"),actor());
        assertThat(current(id)).isNull();assertThat(tx.acknowledge(claim,receipt(id))).isFalse();
        var cleanup=tx.claim();assertThat(cleanup).containsEntry("kind","DELETE");
        tx.fail(cleanup,true);assertThat(service.retry(id,actor()).get("state")).isEqualTo("RETIRED");
        cleanup=tx.claim();assertThat(tx.acknowledge(cleanup,json.createObjectNode().put("version_id",id).put("fingerprint",settings.fingerprint).put("deleted",true))).isTrue();
        assertThat(service.detail(id)).containsEntry("cleanup_state","READY").containsEntry("index_published",false);
        assertThat(current(id)).isNull();
    }
    @Test void concurrentDeletionAfterRepeatableReadCannotBeUndoneByRetry() throws Exception {
        String id=prepare(null);var claim=tx.claim();tx.stage(claim,prepared(id));tx.fail(claim,true);
        String doc=(String)sources.version(id).get("document_id");
        assertThatThrownBy(()->transaction.executeWithoutResult(status->{
            assertThat(sources.version(id).get("state")).isEqualTo("FAILED");
            java.util.concurrent.CompletableFuture.runAsync(()->service.delete(doc,actor())).join();
            // This transaction has an older repeatable-read view. Mutations must use current locked rows.
            service.retry(id,actor());
        })).isInstanceOf(IllegalStateException.class);
        assertThat(service.detail(id)).containsEntry("state","RETIRED").containsEntry("deleted",true);
        assertThat(current(id)).isNull();
        assertThat(jdbc.queryForObject("SELECT state FROM knowledge_task WHERE version_id=? AND kind='INDEX'",String.class,id)).isEqualTo("FAILED");
    }
    @Test void configDriftDoesNotAutomaticallyRetargetOrRebuild() throws Exception {
        String id=prepare(null);var claim=tx.claim();tx.stage(claim,prepared(id));tx.fail(claim,false);
        jdbc.update("UPDATE knowledge_task SET target_fingerprint='other-target' WHERE version_id=? AND kind='INDEX'",id);
        assertThat(tx.claim()).isNull();assertThat(current(id)).isNull();
        assertThat(jdbc.queryForObject("SELECT attempts FROM knowledge_task WHERE version_id=? AND kind='INDEX'",Integer.class,id)).isEqualTo(1);
    }
}
