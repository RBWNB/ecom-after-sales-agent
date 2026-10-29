package edu.demo.aftersales.service.smoke;

import static edu.demo.aftersales.dto.PersistenceSmokeModels.*;
import static org.assertj.core.api.Assertions.assertThat;

import edu.demo.aftersales.mapper.RefundApplicationMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.reactive.AutoConfigureWebTestClient;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.reactive.server.WebTestClient;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description MySQL最小持久化集成测试，验证事务、回滚、幂等及阻塞线程调度。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@AutoConfigureWebTestClient
@ActiveProfiles("persistence-smoke")
@EnabledIfEnvironmentVariable(named = "RUN_MYSQL_PERSISTENCE_SMOKE", matches = "true")
class PersistenceSmokeIntegrationTest {
    @Autowired
    WebTestClient client;

    @Autowired
    RefundApplicationMapper applicationMapper;

    @Autowired
    SysOperationLogMapper operationLogMapper;

    @Test
    void verifiesConnectionBlockingDispatchTransactionAndIdempotency() {
        String orderId = "OD20261015001";
        OrderView order = client.get().uri("/internal/persistence-smoke/orders/{orderId}", orderId)
                .exchange().expectStatus().isOk().expectBody(OrderView.class).returnResult().getResponseBody();
        assertThat(order).isNotNull();
        assertThat(order.executedOnThread()).startsWith("jdbc-blocking-");

        PreviewView preview = client.post().uri("/internal/persistence-smoke/refund-previews")
                .bodyValue(new PreviewRequest(orderId, "not as described", "persistence smoke"))
                .exchange().expectStatus().isOk().expectBody(PreviewView.class).returnResult().getResponseBody();
        assertThat(preview).isNotNull();

        String key = "smoke-" + java.util.UUID.randomUUID();
        SubmitRequest request = new SubmitRequest(preview.previewToken(), "not as described", "persistence smoke");
        RefundView first = client.post().uri("/internal/persistence-smoke/refunds/submit")
                .header("Idempotency-Key", key).bodyValue(request)
                .exchange().expectStatus().isOk().expectBody(RefundView.class).returnResult().getResponseBody();
        RefundView replay = client.post().uri("/internal/persistence-smoke/refunds/submit")
                .header("Idempotency-Key", key).bodyValue(request)
                .exchange().expectStatus().isOk().expectBody(RefundView.class).returnResult().getResponseBody();
        assertThat(first).isNotNull();
        assertThat(replay).isNotNull();
        assertThat(first.refundId()).isEqualTo(replay.refundId());
        assertThat(replay.replayed()).isTrue();
        assertThat(first.executedOnThread()).startsWith("jdbc-blocking-");
        assertThat(applicationMapper.countByIdempotencyKey(key)).isEqualTo(1);
        assertThat(operationLogMapper.countSuccessfulRefundAuditByRequestId(key)).isEqualTo(1);

        client.post().uri("/internal/persistence-smoke/refunds/submit")
                .header("Idempotency-Key", key)
                .bodyValue(new SubmitRequest(preview.previewToken(), "changed reason", "persistence smoke"))
                .exchange().expectStatus().isEqualTo(409);

        RollbackView rollback = client.post().uri("/internal/persistence-smoke/transaction/rollback-check")
                .bodyValue(new RollbackRequest(orderId))
                .exchange().expectStatus().isOk().expectBody(RollbackView.class).returnResult().getResponseBody();
        assertThat(rollback).isNotNull();
        assertThat(rollback.executedOnThread()).startsWith("jdbc-blocking-");
        assertThat(rollback.refundRowsAfterRollback()).isZero();
        assertThat(rollback.auditRowsAfterRollback()).isZero();
        assertThat(rollback.previewStatusAfterRollback()).isEqualTo("ELIGIBLE");
    }
}
