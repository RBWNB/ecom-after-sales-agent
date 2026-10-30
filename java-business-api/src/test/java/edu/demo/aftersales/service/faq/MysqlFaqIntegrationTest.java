package edu.demo.aftersales.service.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import edu.demo.aftersales.dto.FaqModels.Claim;
import edu.demo.aftersales.mapper.FaqDocumentMapper;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.reactive.AutoConfigureWebTestClient;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.reactive.server.WebTestClient;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 在显式选择的S3独立测试库验证FAQ幂等、删除、同步恢复、事务及并发一致性，不调用模型。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "faq.index.sync-enabled=false")
@AutoConfigureWebTestClient
@ActiveProfiles("business-mysql")
@EnabledIfEnvironmentVariable(named = "RUN_MYSQL_BUSINESS", matches = "true")
class MysqlFaqIntegrationTest {
    @Autowired WebTestClient client;
    @Autowired JdbcTemplate jdbc;
    @Autowired FaqService service;
    @Autowired FaqTransaction transaction;
    @Autowired FaqDocumentMapper mapper;
    @Autowired FaqIndexSettings settings;
    private final List<String> ownIds = new ArrayList<>();

    @AfterEach
    void removeOnlyThisTestsRecords() {
        for (String id : ownIds) {
            jdbc.update("DELETE FROM sys_operation_log WHERE biz_type = 'FAQ_DOCUMENT' AND biz_id = ?", id);
            jdbc.update("DELETE FROM faq_document WHERE faq_id = ?", id);
        }
    }

    @Test
    void createsPersistsReplaysAndDeletesWithoutLosingSourceOrChangingContentVersion() {
        Map<String, Object> request = request();
        Map<String, Object> created = create(request);
        String id = (String) created.get("faq_id");
        assertThat(created.get("sync_state")).isEqualTo("PENDING");
        assertThat(created.get("effective")).isEqualTo(false);
        assertThat(created.get("synthetic")).isEqualTo(true);
        Map<String, Object> replay = post202("/api/faqs", request);
        assertThat(replay.get("faq_id")).isEqualTo(id);
        assertThat(count("SELECT COUNT(*) FROM faq_document WHERE create_request_id = ?", request.get("request_id"))).isEqualTo(1);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'CREATE_FAQ' AND biz_id = ?", id)).isEqualTo(1);
        Map<String, Object> conflict = new HashMap<>(request);
        conflict.put("answer", "不同正文");
        int priorFailures = jdbc.queryForObject("SELECT COUNT(*) FROM sys_operation_log WHERE customer_id = 'demo-maintainer' "
                + "AND biz_type = 'FAQ_DOCUMENT' AND operation_type = 'CREATE_FAQ' AND result = 'FAILED'", Integer.class);
        client.post().uri("/api/faqs").bodyValue(conflict).exchange().expectStatus().isEqualTo(409);
        Map<String, Object> forged = new HashMap<>(request);
        forged.put("sync_state", "READY");
        client.post().uri("/api/faqs").bodyValue(forged).exchange().expectStatus().isBadRequest();
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM sys_operation_log WHERE customer_id = 'demo-maintainer' "
                + "AND biz_type = 'FAQ_DOCUMENT' AND operation_type = 'CREATE_FAQ' AND result = 'FAILED'", Integer.class))
                .isEqualTo(priorFailures + 2);
        Map<String, Object> read = get("/internal/faqs/" + id + "/source");
        assertThat(read.get("answer")).isEqualTo(created.get("answer"));
        assertThat(read).doesNotContainKeys("lease_token", "create_request_id", "request_hash");
        assertThat(count("SELECT attempts FROM faq_document WHERE faq_id = ?", id)).isZero();

        Map<String, Object> deleted = delete(id);
        assertThat(deleted.get("deleted")).isEqualTo(true);
        assertThat(((Number) deleted.get("desired_revision")).longValue()).isEqualTo(2);
        assertThat(deleted.get("answer")).isEqualTo(created.get("answer"));
        assertThat(((Number) delete(id).get("desired_revision")).longValue()).isEqualTo(2);
        assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'DELETE_FAQ' AND biz_id = ?", id)).isEqualTo(1);
        assertThat(((Number) deleted.get("content_version")).intValue()).isEqualTo(1);
    }

    @Test
    void acknowledgementGatesEligibilityAndOldAcknowledgementCannotUndoDelete() {
        Map<String, Object> created = create(request());
        String id = (String) created.get("faq_id");
        assertThat(validated(created)).isEmpty();
        Claim old = claim(id, now());
        assertThat(transaction.acknowledge(old, receipt(old), now())).isTrue();
        Map<String, Object> ready = service.get(id);
        assertThat(ready.get("effective")).isEqualTo(true);
        assertThat(validated(ready)).hasSize(1);
        Map<String, Object> wrong = new HashMap<>(ready);
        wrong.put("content_hash", "f".repeat(64));
        assertThat(validated(wrong)).isEmpty();

        delete(id);
        assertThat(transaction.acknowledge(old, receipt(old), now())).isFalse();
        assertThat(validated(ready)).isEmpty();
        Claim cleanup = claim(id, now());
        assertThat(cleanup.action()).isEqualTo("DELETE");
        transaction.fail(cleanup, "SYNC_CONFIRMATION_PENDING", false, now());
        assertThat(validated(ready)).isEmpty();
        assertThat(service.get(id).get("deleted")).isEqualTo(true);
        service.retry(id);
        Claim retry = claim(id, now());
        assertThat(retry.revision()).isEqualTo(cleanup.revision());
        assertThat(retry.operationId()).isEqualTo(cleanup.operationId());
        assertThat(transaction.acknowledge(retry, receipt(retry), now())).isTrue();
        assertThat(service.get(id).get("sync_state")).isEqualTo("READY");
        assertThat(service.get(id).get("effective")).isEqualTo(false);
    }

    @Test
    void expiredClaimsRecoverWithoutResettingAttemptsAndUnknownResultRemainsUnknown() {
        String id = (String) create(request()).get("faq_id");
        LocalDateTime start = now();
        Claim first = claim(id, start);
        Claim second = claim(id, start.plusSeconds(91));
        assertThat(second.attempts()).isEqualTo(2);
        assertThat(second.operationId()).isEqualTo(first.operationId());
        assertThat(second.leaseToken()).isNotEqualTo(first.leaseToken());
        assertThat(transaction.acknowledge(first, receipt(first), start.plusSeconds(92))).isFalse();
        Claim third = claim(id, start.plusSeconds(182));
        assertThat(third.attempts()).isEqualTo(3);
        assertThat(transaction.claim(start.plusSeconds(273))).isNull();
        Map<String, Object> exhausted = service.get(id);
        assertThat(exhausted.get("sync_state")).isEqualTo("FAILED");
        assertThat(exhausted.get("safe_error_code")).isEqualTo("SYNC_CONFIRMATION_PENDING");
        assertThat(((Number) exhausted.get("attempts")).intValue()).isEqualTo(3);
        service.retry(id);
        Claim manual = claim(id, now());
        assertThat(manual.attempts()).isEqualTo(1);
        assertThat(manual.operationId()).isEqualTo(first.operationId());
    }

    @Test
    void invalidReceiptNeverMarksReadyAndManualRecheckOfReadyKeepsSameRevision() {
        String id = (String) create(request()).get("faq_id");
        Claim claim = claim(id, now());
        Map<String, Object> wrong = receipt(claim);
        wrong.put("content_hash", "b".repeat(64));
        assertThat(transaction.acknowledge(claim, wrong, now())).isFalse();
        assertThat(service.get(id).get("safe_error_code")).isEqualTo("INDEX_RECEIPT_MISMATCH");
        service.retry(id);
        Claim retried = claim(id, now());
        assertThat(transaction.acknowledge(retried, receipt(retried), now())).isTrue();
        service.retry(id); // Explicit recovery may verify a physically lost READY vector.
        Claim recheck = claim(id, now());
        assertThat(recheck.revision()).isEqualTo(retried.revision());
        assertThat(recheck.operationId()).isEqualTo(retried.operationId());
    }

    @Test
    void failedAuditInsertRollsBackTheWholeSourceCreation() {
        Map<String, Object> value = request();
        var draft = new FaqContent(new com.fasterxml.jackson.databind.ObjectMapper()).draft(value, false);
        String auditKey = "faq-create:" + draft.faqId();
        jdbc.update("INSERT INTO sys_operation_log (id, customer_id, operation_type, biz_type, result, request_id, created_at) "
                + "VALUES (?, 'demo-maintainer', 'CREATE_FAQ', 'FAQ_DOCUMENT', 'SUCCESS', ?, UTC_TIMESTAMP(6))", UUID.randomUUID().toString(), auditKey);
        try {
            assertThatThrownBy(() -> transaction.create(draft, false)).isInstanceOf(org.springframework.dao.DuplicateKeyException.class);
            assertThat(mapper.selectById(draft.faqId())).isNull();
        } finally { jdbc.update("DELETE FROM sys_operation_log WHERE operation_type = 'CREATE_FAQ' AND request_id = ?", auditKey); }
    }

    @Test
    void concurrentCreateCommitsOneSourceAndOneSuccessAudit() throws Exception {
        Map<String, Object> value = request();
        var workers = Executors.newFixedThreadPool(2);
        var start = new CountDownLatch(1);
        try {
            var first = workers.submit(() -> { start.await(); return service.create(value, false); });
            var second = workers.submit(() -> { start.await(); return service.create(value, false); });
            start.countDown();
            Map<String, Object> left = first.get(15, TimeUnit.SECONDS);
            Map<String, Object> right = second.get(15, TimeUnit.SECONDS);
            String id = (String) left.get("faq_id"); ownIds.add(id);
            assertThat(right.get("faq_id")).isEqualTo(id);
            assertThat(count("SELECT COUNT(*) FROM faq_document WHERE create_request_id = ?", value.get("request_id"))).isEqualTo(1);
            assertThat(count("SELECT COUNT(*) FROM sys_operation_log WHERE operation_type = 'CREATE_FAQ' AND result = 'SUCCESS' AND biz_id = ?", id)).isEqualTo(1);
        } finally { workers.shutdownNow(); }
    }

    @Test
    void fingerprintChangeRetargetsButDoesNotResurrectDeletedContent() {
        String id = (String) create(request()).get("faq_id");
        delete(id);
        jdbc.update("UPDATE faq_document SET index_fingerprint = 'obsolete', synced_revision = desired_revision, sync_state = 'READY' WHERE faq_id = ?", id);
        assertThat(transaction.claim(now())).isNull();
        assertThat(mapper.selectById(id).indexFingerprint).isEqualTo("obsolete");
        service.retry(id); // Only an explicit recovery operation authorizes retargeting.
        Claim retargeted = claim(id, now());
        assertThat(retargeted.action()).isEqualTo("DELETE");
        assertThat(retargeted.indexFingerprint()).isEqualTo(settings.fingerprint());
        assertThat(retargeted.revision()).isEqualTo(3);
        assertThat(mapper.selectById(id).syncedRevision).isZero();
        transaction.acknowledge(retargeted, receipt(retargeted), now());
        assertThat(service.get(id).get("effective")).isEqualTo(false);
    }

    private Map<String, Object> request() { return FaqContentTest.request("java-faq-it-" + UUID.randomUUID()); }

    private Map<String, Object> create(Map<String, Object> request) {
        Map<String, Object> value = post202("/api/faqs", request);
        ownIds.add((String) value.get("faq_id"));
        return value;
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> post202(String path, Map<String, Object> body) {
        return client.post().uri(path).bodyValue(body).exchange().expectStatus().isAccepted().expectBody(Map.class).returnResult().getResponseBody();
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> get(String path) {
        return client.get().uri(path).exchange().expectStatus().isOk().expectBody(Map.class).returnResult().getResponseBody();
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> delete(String id) {
        return client.delete().uri("/api/faqs/" + id).exchange().expectStatus().isOk().expectBody(Map.class).returnResult().getResponseBody();
    }

    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> validated(Map<String, Object> source) {
        Map<String, Object> candidate = new HashMap<>();
        for (String key : List.of("faq_id", "version", "content_version", "content_hash", "index_fingerprint")) candidate.put(key, source.get(key));
        return (List<Map<String, Object>>) service.validate(Map.of("candidates", List.of(candidate))).get("items");
    }

    private Claim claim(String id, LocalDateTime now) {
        Claim value = transaction.claim(now);
        assertThat(value).isNotNull();
        assertThat(value.faqId()).isEqualTo(id);
        return value;
    }

    private static Map<String, Object> receipt(Claim claim) {
        Map<String, Object> value = new HashMap<>(claim.request()); value.put("ok", true); return value;
    }
    private int count(String sql, Object key) { return jdbc.queryForObject(sql, Integer.class, key); }
    private static LocalDateTime now() { return LocalDateTime.now(ZoneOffset.UTC); }
}
