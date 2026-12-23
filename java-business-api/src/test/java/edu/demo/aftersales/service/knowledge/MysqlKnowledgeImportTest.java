package edu.demo.aftersales.service.knowledge;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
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
 * @Description 仅在显式知识库独立库验证导入事务、解析租约、确认和删除；解析回执为本地合成替身。
 */
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "knowledge.enabled=true","knowledge.poll-ms=3600000","knowledge.storage-path=${KNOWLEDGE_TEST_STORAGE_PATH:./work/knowledge/test-originals}",
    "after-sales.auth.mode=sa-token","after-sales.auth.internal-token=knowledge-offline-service-token-1234567890",
    "after-sales.auth.admin-password=KnowledgeOfflineTest123!","faq.index.sync-enabled=false"})
@org.springframework.boot.test.autoconfigure.web.reactive.AutoConfigureWebTestClient
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named="RUN_MYSQL_KNOWLEDGE",matches="true")
class MysqlKnowledgeImportTest {
    @Autowired KnowledgeService service;
    @Autowired KnowledgeTransactions tx;
    @Autowired ObjectMapper json;
    @Autowired JdbcTemplate jdbc;
    @Autowired org.springframework.test.web.reactive.server.WebTestClient client;
    @BeforeEach void independentDatabaseOnly() throws Exception {KnowledgeTestDatabase.assertIsolated(jdbc);}
    private final List<String> documents=new ArrayList<>();
    private String actor() { return jdbc.queryForObject("SELECT account_id FROM user_account WHERE role='ADMIN' LIMIT 1",String.class); }
    private JsonNode metadata(String request) {
        return json.valueToTree(Map.of("request_id",request,"title","A17 合成说明","category","商品资料","product_refs",List.of("A17"),"material_refs",List.of("F03"),"aliases",List.of(),"synthetic",true));
    }
    private JsonNode snapshot() throws Exception {
        return json.readTree("{\"schema_version\":1,\"parser_version\":\"parser-v1\",\"blocks\":[{\"ordinal\":0,\"kind\":\"paragraph\",\"heading_path\":[],\"text\":\"A17 使用 F03。\",\"locator\":{\"paragraph\":1}}]}");
    }
    private Map<String,Object> upload() {
        var row=service.upload(null,actor(),metadata(UUID.randomUUID().toString()),"a.txt","A17 使用 F03。".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        documents.add((String)row.get("document_id"));return row;
    }
    @AfterEach void retireOnlyOwnDocuments() { documents.forEach(id->service.delete(id,actor())); }
    @Test void uploadsReplayOrConflictAndNeverExposeStorageKeys() {
        String request=UUID.randomUUID().toString();var meta=metadata(request);
        var row=service.upload(null,actor(),meta,"../../a.txt","A17".getBytes());documents.add((String)row.get("document_id"));
        var again=service.upload(null,actor(),meta,"a.txt","A17".getBytes());
        assertThat(again.get("version_id")).isEqualTo(row.get("version_id"));
        assertThat(row).doesNotContainKeys("file_key","actor_id","lease_token");
        assertThat(row.get("effective")).isEqualTo(false);
        assertThat((String)row.get("created_at")).endsWith("Z");
        assertThat(service.original((String)row.get("version_id"))).isEqualTo("A17".getBytes());
        assertThatThrownBy(()->service.upload(null,actor(),meta,"a.txt","different".getBytes())).isInstanceOf(IllegalStateException.class);
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM log_operation WHERE biz_id=? AND operation_type='UPLOAD_KNOWLEDGE' AND result='SUCCESS'",Integer.class,row.get("version_id"))).isEqualTo(1);
    }
    @Test void parsingConfirmAndReplayAreAtomicButNeverPublishBeforeIndex() throws Exception {
        var row=upload();String id=(String)row.get("version_id");
        var claim=tx.claim();assertThat(claim.get("version_id")).isEqualTo(id);
        assertThat(tx.parsed(id,(String)claim.get("lease_token"),snapshot())).isTrue();
        var preview=service.detail(id);assertThat(preview.get("state")).isEqualTo("AWAITING_CONFIRMATION");
        assertThatThrownBy(()->service.confirm(id,json.valueToTree(Map.of("confirmed",true,"snapshot_hash","a".repeat(64))),actor())).isInstanceOf(IllegalStateException.class);
        var confirmation=json.valueToTree(Map.of("confirmed",true,"snapshot_hash",preview.get("snapshot_hash")));
        assertThat(service.confirm(id,confirmation,actor()).get("state")).isEqualTo("INDEX_PENDING");
        assertThat(service.confirm(id,confirmation,actor()).get("state")).isEqualTo("INDEX_PENDING");
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM knowledge_task WHERE version_id=? AND kind='INDEX'",Integer.class,id)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT current_version_id FROM knowledge_document WHERE document_id=?",String.class,row.get("document_id"))).isNull();
        assertThat(tx.parsed(id,(String)claim.get("lease_token"),snapshot())).isFalse();
    }
    @Test void expiredLeaseRejectsOldAckAndRetriesHaveFiniteAttempts() throws Exception {
        String id=(String)upload().get("version_id");var old=tx.claim();
        jdbc.update("UPDATE knowledge_task SET lease_until='2000-01-01' WHERE version_id=?",id);
        var fresh=tx.claim();assertThat(fresh.get("lease_token")).isNotEqualTo(old.get("lease_token"));
        assertThat(tx.parsed(id,(String)old.get("lease_token"),snapshot())).isFalse();
        tx.fail(id,(String)fresh.get("lease_token"),false);
        var third=tx.claim();tx.fail(id,(String)third.get("lease_token"),false);
        assertThat(service.detail(id).get("state")).isEqualTo("FAILED");
        assertThat(service.detail(id).get("safe_error_code")).isEqualTo("PARSE_CONFIRMATION_PENDING");
        assertThat(tx.claim()).isNull();
        assertThat(service.retry(id,actor()).get("state")).isEqualTo("PARSE_PENDING");
        assertThat(jdbc.queryForObject("SELECT attempts FROM knowledge_task WHERE version_id=?",Integer.class,id)).isZero();
    }
    @Test void deletionBlocksOldParsingAckNewVersionsAndOriginalReads() throws Exception {
        var row=upload();String id=(String)row.get("version_id"),doc=(String)row.get("document_id");var claim=tx.claim();
        service.delete(doc,actor());service.delete(doc,actor());
        assertThat(service.detail(id).get("deleted")).isEqualTo(true);
        assertThatThrownBy(()->service.original(id)).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(()->tx.parsed(id,(String)claim.get("lease_token"),snapshot())).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(()->service.upload(doc,actor(),metadata(UUID.randomUUID().toString()),"a.txt","new".getBytes())).isInstanceOf(IllegalStateException.class);
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM log_operation WHERE biz_id=? AND operation_type='DELETE_KNOWLEDGE' AND result='SUCCESS'",Integer.class,doc)).isEqualTo(1);
    }
    @Test void multipartHttpBindsAuthenticatedActorAndProtectsOriginalRoute() {
        client.get().uri("/api/admin/knowledge/documents").exchange().expectStatus().isUnauthorized();
        client.get().uri("/internal/knowledge/versions/unknown/file").exchange().expectStatus().isForbidden();
        var login=client.post().uri("/api/auth/login").header("X-After-Sales-Request","1")
            .bodyValue(Map.of("username","admin","password","KnowledgeOfflineTest123!"))
            .exchange().expectStatus().isNoContent().returnResult(String.class);
        String token=login.getResponseCookies().getFirst("after_sales_session").getValue();
        var multipart=new org.springframework.http.client.MultipartBodyBuilder();
        multipart.part("metadata",metadata(UUID.randomUUID().toString())).contentType(org.springframework.http.MediaType.APPLICATION_JSON);
        multipart.part("file",new org.springframework.core.io.ByteArrayResource("A17".getBytes())).filename("a.txt");
        var body=client.post().uri("/api/admin/knowledge/documents").cookie("after_sales_session",token)
            .header("X-After-Sales-Request","1")
            .body(org.springframework.web.reactive.function.BodyInserters.fromMultipartData(multipart.build()))
            .exchange().expectStatus().isAccepted().expectBody(JsonNode.class).returnResult().getResponseBody();
        documents.add(body.path("document_id").asText());
        var empty=new org.springframework.http.client.MultipartBodyBuilder();
        empty.part("metadata",metadata(UUID.randomUUID().toString())).contentType(org.springframework.http.MediaType.APPLICATION_JSON);
        empty.part("file",new org.springframework.core.io.ByteArrayResource(new byte[0])).filename("empty.txt");
        client.post().uri("/api/admin/knowledge/documents").cookie("after_sales_session",token)
            .header("X-After-Sales-Request","1")
            .body(org.springframework.web.reactive.function.BodyInserters.fromMultipartData(empty.build()))
            .exchange().expectStatus().isBadRequest();
        assertThat(body.path("state").asText()).isEqualTo("PARSE_PENDING");
        assertThat(body.has("file_key")).isFalse();
        client.get().uri("/api/admin/knowledge/versions/"+body.path("version_id").asText())
            .cookie("after_sales_session",token).exchange().expectStatus().isOk();
    }
    @Test void invalidSnapshotRollsBackAndPreservesRecoverableClaim() {
        String id=(String)upload().get("version_id");var claim=tx.claim();
        assertThatThrownBy(()->tx.parsed(id,(String)claim.get("lease_token"),json.valueToTree(Map.of("wrong","data")))).isInstanceOf(IllegalArgumentException.class);
        assertThat(service.detail(id).get("state")).isEqualTo("PARSING");
        assertThat(service.detail(id).get("snapshot")).isNull();
        tx.fail(id,(String)claim.get("lease_token"),true);
    }
    @Test void draftRequiresExplicitReviewedFieldsAndOnlyQueuesOnce() throws Exception {
        String request=UUID.randomUUID().toString();
        JsonNode draft=json.valueToTree(Map.of("request_id",request,"draft",true,"title","a.txt","assist",true,"mineru",false));
        var row=service.upload(null,actor(),draft,"a.txt","A17".getBytes());
        documents.add((String)row.get("document_id"));
        String id=(String)row.get("version_id");
        var claim=tx.claim();
        var hint=Map.of("ordinal",0,"quote","A17","field","title","value","A17");
        assertThat(tx.parsed(id,(String)claim.get("lease_token"),json.valueToTree(Map.of(
                "snapshot",snapshot(),"suggestions",List.of(hint),"image_pages",List.of())))).isTrue();
        var preview=service.detail(id);
        assertThat(((JsonNode)preview.get("metadata")).path("suggestions")).hasSize(1);
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM knowledge_chunk WHERE version_id=?",Integer.class,id)).isZero();
        var confirm=json.createObjectNode().put("confirmed",true).put("snapshot_hash",(String)preview.get("snapshot_hash"));
        assertThatThrownBy(()->service.confirm(id,confirm,actor())).isInstanceOf(IllegalArgumentException.class);
        confirm.set("metadata",metadata(request));
        assertThat(service.confirm(id,confirm,actor()).get("state")).isEqualTo("INDEX_PENDING");
        assertThat(service.confirm(id,confirm,actor()).get("metadata")).isEqualTo(metadata(request));
        confirm.withObject("/metadata").put("title","不同内容");
        assertThatThrownBy(()->service.confirm(id,confirm,actor())).isInstanceOf(IllegalStateException.class);
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM knowledge_task WHERE version_id=? AND kind='INDEX'",Integer.class,id)).isOne();
    }

    @Autowired KnowledgeSettings settings;

    @Test @org.springframework.transaction.annotation.Transactional
    void foreignProductIsNotPrefilledAndCannotBeConfirmed() {
        jdbc.update("INSERT INTO shop_info(shop_id,display_name) VALUES('review-shop','模拟店铺')");
        jdbc.update("INSERT INTO shop_product(product_id,shop_id,name,variant,description,photo_key,price,updated_at) VALUES('LOCAL17','review-shop','台灯','','资料','fixture',1,UTC_TIMESTAMP())");
        settings.withScope("shop:review-shop",()->{
            String request=UUID.randomUUID().toString();
            JsonNode draft=json.valueToTree(Map.of("request_id",request,"draft",true,"title","a.pdf","assist",true,"mineru",true));
            var row=service.upload(null,actor(),draft,"a.pdf","%PDF-1".getBytes());
            String id=(String)row.get("version_id");
            var claim=tx.claim();
            var hints=List.of("LOCAL17","FOREIGN17").stream().map(value->Map.of(
                "ordinal",0,"field","product_refs","value",value,"quote",value)).toList();
            var block=Map.of("text","LOCAL17 FOREIGN17","ordinal",0,"kind","paragraph","heading_path",List.of(),"locator",Map.of("page",1));
            var snapshot=Map.of("schema_version",1,"parser_version","parser-v1","blocks",List.of(block));
            tx.parsed(id,(String)claim.get("lease_token"),json.valueToTree(Map.of("snapshot",snapshot,"suggestions",hints)));
            var preview=service.detail(id);
            var suggestions=((JsonNode)preview.get("metadata")).path("suggestions");
            assertThat(suggestions.get(0).path("matched").booleanValue()).isTrue();
            assertThat(suggestions.get(1).path("matched").booleanValue()).isFalse();
            var confirm=json.createObjectNode().put("confirmed",true).put("snapshot_hash",(String)preview.get("snapshot_hash"));
            confirm.set("metadata",metadata(request));
            confirm.withObject("/metadata").putArray("product_refs").add("FOREIGN17");
            assertThatThrownBy(()->service.confirm(id,confirm,actor())).isInstanceOf(IllegalArgumentException.class);
            return null;
        });
    }
}
