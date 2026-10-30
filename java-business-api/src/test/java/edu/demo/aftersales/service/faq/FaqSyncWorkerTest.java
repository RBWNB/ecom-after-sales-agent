package edu.demo.aftersales.service.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.HashMap;
import java.util.Map;

import edu.demo.aftersales.dto.FaqModels.Claim;
import org.junit.jupiter.api.Test;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 同步扫描器测试，验证禁用保护、领取顺序、回执匹配和结果未知处理。
 */
class FaqSyncWorkerTest {
    private final FaqTransaction transaction = mock(FaqTransaction.class);
    private final FaqSyncClient client = mock(FaqSyncClient.class);
    private final Clock clock = Clock.fixed(Instant.parse("2026-10-30T00:00:00Z"), ZoneOffset.UTC);
    private final LocalDateTime now = LocalDateTime.now(clock);

    private FaqSyncWorker worker(boolean enabled) {
        return new FaqSyncWorker(transaction, client,
                new FaqIndexSettings(enabled, "text-embedding-v4", 1024, "after_sales_faq_managed_v1"),
                Schedulers.immediate(), clock);
    }

    @Test
    void disabledConfigurationMakesNoClaimOrExternalRequest() {
        assertThat(worker(false).runOnce()).isFalse();
        verifyNoInteractions(transaction, client);
    }

    @Test
    void successfulExternalReceiptIsConfirmedOnlyAfterClaim() {
        Claim claim = claim(1);
        when(transaction.claim(now)).thenReturn(claim);
        Map<String, Object> receipt = new HashMap<>(claim.request());
        receipt.put("ok", true);
        when(client.synchronize(claim)).thenReturn(receipt);
        assertThat(worker(true).runOnce()).isTrue();
        verify(transaction).acknowledge(claim, receipt, now);
        verify(transaction, never()).fail(any(), any(), eq(true), any());
    }

    @Test
    void lostReceiptRetainsUnknownResultCodeEvenOnLastAttempt() {
        Claim claim = claim(3);
        when(transaction.claim(now)).thenReturn(claim);
        when(client.synchronize(claim)).thenThrow(new FaqSyncClient.SyncFailure("SYNC_CONFIRMATION_PENDING", false));
        assertThat(worker(true).runOnce()).isTrue();
        verify(transaction).fail(claim, "SYNC_CONFIRMATION_PENDING", false, now);
        verify(transaction, never()).acknowledge(any(), any(), any());
    }

    @Test
    void receiptMustMatchEveryPartOfTheOriginalTuple() {
        Claim claim = claim(1);
        Map<String, Object> receipt = new HashMap<>(claim.request());
        receipt.put("ok", true);
        assertThat(FaqTransaction.matchesReceipt(claim, receipt)).isTrue();
        for (String key : new String[]{"operation_id", "faq_id", "revision", "action", "content_hash", "index_fingerprint"}) {
            Map<String, Object> wrong = new HashMap<>(receipt);
            wrong.put(key, "different");
            assertThat(FaqTransaction.matchesReceipt(claim, wrong)).as(key).isFalse();
        }
        receipt.put("revision", 1.0);
        assertThat(FaqTransaction.matchesReceipt(claim, receipt)).isFalse();
    }

    private Claim claim(int attempts) {
        return new Claim("FAQ-example", 1, "a".repeat(64), "fingerprint", "lease", "UPSERT", attempts);
    }
}
