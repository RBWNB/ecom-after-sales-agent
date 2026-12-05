package edu.demo.aftersales.service.knowledge;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import io.lettuce.core.RedisClient;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 仅在明确的C99或K5独立MySQL与Redis验证当前源核验、缓存故障和删除竞态，索引回执为合成替身。
 */
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "knowledge.enabled=true","knowledge.search.enabled=true","knowledge.index.enabled=false",
    "knowledge.scope-id=k3-search-tests","knowledge.poll-ms=3600000","knowledge.storage-path=${KNOWLEDGE_TEST_STORAGE_PATH:./work/knowledge/test-originals}",
    "knowledge.redis.enabled=true","knowledge.redis.port=${KNOWLEDGE_TEST_REDIS_PORT:6339}","knowledge.redis.timeout-ms=200",
    "after-sales.auth.mode=sa-token","after-sales.auth.internal-token=knowledge-offline-service-token-1234567890",
    "after-sales.auth.admin-password=KnowledgeOfflineTest123!","faq.index.sync-enabled=false"})
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named="RUN_MYSQL_KNOWLEDGE",matches="true")
class MysqlKnowledgeSearchTest {
    @Autowired KnowledgeService service;
    @Autowired KnowledgeTransactions sources;
    @Autowired KnowledgeIndexTransactions tx;
    @Autowired KnowledgeChunkManifest manifests;
    @Autowired KnowledgeSearchAuthority authority;
    @Autowired KnowledgeIndexSettings index;
    @Autowired ObjectMapper json;
    @Autowired JdbcTemplate jdbc;
    @MockitoSpyBean KnowledgeParentCache cache;
    private final List<String> documents=new ArrayList<>();
    private String actor() {return jdbc.queryForObject("SELECT account_id FROM portal_account WHERE role='ADMIN' LIMIT 1",String.class);}
    @BeforeEach void independentOnly() throws Exception {KnowledgeTestDatabase.assertIsolated(jdbc);}
    private String published() throws Exception {
        JsonNode fixture=json.readTree(getClass().getResourceAsStream("/knowledge-c104-fixture.json"));
        var meta=json.valueToTree(Map.of("request_id",UUID.randomUUID().toString(),"title","A17权威合成资料","category","材料", "product_refs",List.of("A17"),"material_refs",List.of("F03"),"aliases",List.of("春款"),"synthetic",false));
        var row=service.upload(null,actor(),meta,"a.txt","合成资料".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        String id=(String)row.get("version_id");documents.add((String)row.get("document_id"));
        var claim=sources.claim();assertThat(claim.get("version_id")).isEqualTo(id);
        sources.parsed(id,(String)claim.get("lease_token"),fixture.path("snapshot"));
        sources.confirm(id,(String)sources.version(id).get("snapshot_hash"),actor());
        var indexing=tx.claim();assertThat(indexing.get("version_id")).isEqualTo(id);
        var chunks=json.readTree(fixture.path("chunks").toString().replace(fixture.path("version_id").asText(),id));
        var preparation=json.createObjectNode().put("manifest_hash",manifests.hash(chunks));preparation.set("chunks",chunks);tx.stage(indexing,preparation);
        var receipt=json.createObjectNode().put("version_id",id).put("fingerprint",index.fingerprint).put("manifest_hash",manifests.hash(chunks)).put("snapshot_hash",(String)sources.version(id).get("snapshot_hash"));
        receipt.set("vector_sources",manifests.children(chunks));receipt.set("lexical_sources",manifests.children(chunks));assertThat(tx.acknowledge(indexing,receipt)).isTrue();return id;
    }
    private ObjectNode request(String id,boolean expand,String product) {
        var version=sources.version(id);var chunks=tx.chunks(id);var first=chunks.get(1);
        var ref=json.createObjectNode().put("document_id",(String)version.get("document_id")).put("version_id",id)
            .put("chunk_id",first.path("chunk_id").asText()).put("hash",first.path("text_hash").asText()).put("index_fingerprint",index.fingerprint);
        ref.put("manifest_hash",(String)tx.target(id,"INDEX").get("manifest_hash"));
        var body=json.createObjectNode().put("expand",expand);body.set("products",json.valueToTree(List.of(product)));body.set("materials",json.createArrayNode());body.set("candidates",json.createArrayNode().add(ref));return body;
    }
    private JsonNode items(ObjectNode request) {return json.valueToTree(authority.validate(request)).path("items");}
    private String key(String id) {var parent=tx.chunks(id).get(0);return "knowledge:k3-search-tests:"+id+":parent:"+parent.path("chunk_id").asText()+":"+parent.path("text_hash").asText();}
    @AfterEach void retireOnlyOwnFixtures() {
        reset(cache);
        for (String doc:documents) {
            service.delete(doc,actor());
            jdbc.update("UPDATE knowledge_task t JOIN knowledge_version v ON v.version_id=t.version_id SET t.state='FAILED',t.lease_token=NULL,t.lease_until=NULL WHERE v.document_id=?",doc);
        }
    }
    @Test void currentMetadataHashFingerprintAndWrongProductAreAuthoritative() throws Exception {
        String id=published();var request=request(id,true,"A17");
        JsonNode accepted=items(request);assertThat(accepted.size()).isEqualTo(1);assertThat(accepted.get(0).path("source_metadata").path("synthetic").booleanValue()).isFalse();
        assertThat(items(request(id,true,"B18"))).isEmpty();
        ((ObjectNode)request.path("candidates").get(0)).put("hash","0".repeat(64));assertThat(items(request)).isEmpty();
        request=request(id,true,"A17");((ObjectNode)request.path("candidates").get(0)).put("manifest_hash","0".repeat(64));assertThat(items(request)).isEmpty();
        assertThat(json.valueToTree(authority.catalog()).path("items").toString()).contains(id);
        service.delete((String)sources.version(id).get("document_id"),actor());assertThat(items(request(id,true,"A17"))).isEmpty();
    }
    @Test void catalogKeepsAnswerAndMultihopOffByDefaultAndProvidesConfiguredScope() {
        var catalog=json.valueToTree(authority.catalog());
        assertThat(catalog.path("capabilities").path("answer").booleanValue()).isFalse();
        assertThat(catalog.path("capabilities").path("multihop").booleanValue()).isFalse();
        assertThat(catalog.path("aspect_terms").path("drying").get(0).asText()).isEqualTo("烘干");
        assertThat(catalog.path("scope_description").asText()).isEqualTo("本店已发布资料与售后服务");
        assertThat(catalog.path("scope_subjects").isArray()).isTrue();
    }
    @Test void parentIsReadOncePerBatchAndCachePoisonMissAndTtlAreChecked() throws Exception {
        String id=published();var body=request(id,true,"A17");
        var second=((ObjectNode)body.path("candidates").get(0)).deepCopy();var child=tx.chunks(id).get(2);second.put("chunk_id",child.path("chunk_id").asText()).put("hash",child.path("text_hash").asText());
        ((com.fasterxml.jackson.databind.node.ArrayNode)body.path("candidates")).add(second);
        long before=((Number)cache.stats().get("parent_reads")).longValue();JsonNode cold=items(body);
        assertThat(((Number)cache.stats().get("parent_reads")).longValue()-before).isEqualTo(1);
        JsonNode warm=items(body);assertThat(warm).isEqualTo(cold);assertThat(((Number)cache.stats().get("hits")).longValue()).isPositive();
        RedisClient client=RedisClient.create("redis://127.0.0.1:"+KnowledgeTestDatabase.redisPort());
        try (var connection=client.connect()) {
            long ttl=connection.sync().ttl(key(id));assertThat(ttl).isBetween(1750L,1920L);
            var poison=cold.get(0).path("parent").deepCopy();((ObjectNode)poison).put("text","伪造正文");
            cache.put(key(id),poison);assertThat(items(body)).isEqualTo(cold);
            connection.sync().del(key(id));assertThat(items(body)).isEqualTo(cold);
        } finally {client.shutdown();}
    }
    @Test void stoppedAndRestartedRedisFallBackToSameMysqlSource() throws Exception {
        String id=published();var body=request(id,true,"A17");JsonNode expected=items(body);
        docker("stop");
        try {assertThat(items(body)).isEqualTo(expected);assertThat(((Number)cache.stats().get("errors")).longValue()).isPositive();}
        finally {docker("start");}
        awaitRedis();assertThat(items(body)).isEqualTo(expected);assertThat(items(body)).isEqualTo(expected);
    }
    @Test void actualRedisEvictionStillFallsBackAndRefillsSameVersion() throws Exception {
        String id=published();var body=request(id,true,"A17");JsonNode expected=items(body);
        RedisClient client=RedisClient.create("redis://127.0.0.1:"+KnowledgeTestDatabase.redisPort());
        try (var connection=client.connect()) {
            var redis=connection.sync();String limit=redis.configGet("maxmemory").get("maxmemory");
            String memory=redis.info("memory");long used=Long.parseLong(memory.lines().filter(l->l.startsWith("used_memory:")).findFirst().orElseThrow().split(":")[1].trim());
            try {
                redis.configSet("maxmemory",Long.toString(used+131072));
                for (int i=0;i<256;i++) {
                    try {redis.setex("k3-eviction-test:"+i,20,"x".repeat(65536));}
                    catch (io.lettuce.core.RedisCommandExecutionException pressure) {
                        if (!pressure.getMessage().startsWith("OOM")) throw pressure;
                        // Redis may exhaust evictable keys before satisfying the next allocation.
                        break;
                    }
                }
                assertThat(redis.exists(key(id))).isZero();
                assertThat(redis.info("stats")).containsPattern("evicted_keys:[1-9][0-9]*");
            } finally {redis.configSet("maxmemory",limit);}
            assertThat(items(body)).isEqualTo(expected);
        } finally {client.shutdown();}
    }
    @Test void deletionDuringCacheReadAndLateRefillCannotGrantSources() throws Exception {
        String id=published();var body=request(id,true,"A17");JsonNode parent=items(body).get(0).path("parent");
        var entered=new CountDownLatch(1);var release=new CountDownLatch(1);
        doAnswer(call->{Object value=call.callRealMethod();entered.countDown();assertThat(release.await(10,TimeUnit.SECONDS)).isTrue();return value;}).when(cache).get(key(id));
        var future=CompletableFuture.supplyAsync(()->items(body));assertThat(entered.await(10,TimeUnit.SECONDS)).isTrue();
        service.delete((String)sources.version(id).get("document_id"),actor());
        cache.put(key(id),parent);release.countDown();assertThat(future.get(10,TimeUnit.SECONDS)).isEmpty();
        reset(cache);assertThat(items(body)).isEmpty();
    }
    @Test void cacheCleanupFailureCannotMaskCommittedDeletion() throws Exception {
        String id=published();var body=request(id,true,"A17");items(body);
        doThrow(new IllegalStateException("simulated cache failure")).when(cache).evict("k3-search-tests",id);
        assertThatCode(()->service.delete((String)sources.version(id).get("document_id"),actor())).doesNotThrowAnyException();
        assertThat(items(body)).isEmpty();assertThat(service.detail(id).get("deleted")).isEqualTo(true);
    }
    private static void docker(String action) throws Exception {
        var process=new ProcessBuilder("docker",action,KnowledgeTestDatabase.redisContainer()).redirectErrorStream(true).start();
        assertThat(process.waitFor(20,TimeUnit.SECONDS)).isTrue();assertThat(process.exitValue()).isZero();
    }
    private static void awaitRedis() throws Exception {
        RedisClient client=RedisClient.create(io.lettuce.core.RedisURI.create("redis://127.0.0.1:"+KnowledgeTestDatabase.redisPort()));client.setDefaultTimeout(Duration.ofMillis(200));
        try {
            for (int i=0;i<50;i++) {try (var c=client.connect()) {if ("PONG".equals(c.sync().ping())) return;} catch (RuntimeException unavailable) {Thread.sleep(100);}}
            throw new AssertionError("Independent Redis did not restart");
        } finally {client.shutdown();}
    }
}
