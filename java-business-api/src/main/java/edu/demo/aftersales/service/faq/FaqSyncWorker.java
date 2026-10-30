package edu.demo.aftersales.service.faq;

import java.time.Clock;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

import edu.demo.aftersales.dto.FaqModels.Claim;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 在专用阻塞线程有界扫描源表同步任务，驱动索引同步及结果确认。
 */
@Component
@Profile("business-mysql")
@EnableScheduling
public class FaqSyncWorker {
    private static final Logger LOG = LoggerFactory.getLogger(FaqSyncWorker.class);
    private final FaqTransaction transaction;
    private final FaqSyncClient client;
    private final FaqIndexSettings settings;
    private final Scheduler scheduler;
    private final Clock clock;
    private final AtomicBoolean running = new AtomicBoolean();
    private volatile boolean closed;

    @Autowired
    public FaqSyncWorker(FaqTransaction transaction, FaqSyncClient client, FaqIndexSettings settings,
                         Scheduler jdbcBlockingScheduler) {
        this(transaction, client, settings, jdbcBlockingScheduler, Clock.systemUTC());
    }

    FaqSyncWorker(FaqTransaction transaction, FaqSyncClient client, FaqIndexSettings settings,
                  Scheduler scheduler, Clock clock) {
        this.transaction = transaction;
        this.client = client;
        this.settings = settings;
        this.scheduler = scheduler;
        this.clock = clock;
    }

    @Scheduled(fixedDelayString = "${faq.index.poll-ms:1000}", initialDelayString = "${faq.index.poll-ms:1000}")
    public void poll() {
        if (!settings.enabled() || closed || !running.compareAndSet(false, true)) return;
        scheduler.schedule(() -> {
            try {
                for (int i = 0; i < 5 && !closed; i++) if (!runOnce()) break;
            } catch (RuntimeException failure) {
                LOG.warn("FAQ索引扫描未完成：{}", failure.getClass().getSimpleName());
            } finally { running.set(false); }
        });
    }

    public boolean runOnce() {
        if (!settings.enabled() || closed) return false;
        Claim claim = transaction.claim(now());
        if (claim == null) return false;
        try {
            Map<String, Object> receipt = client.synchronize(claim);
            transaction.acknowledge(claim, receipt, now());
        } catch (FaqSyncClient.SyncFailure failure) {
            transaction.fail(claim, failure.code(), failure.permanent(), now());
        } catch (RuntimeException failure) {
            // If ACK persistence failed, leave the original claim recoverable;
            // do not claim a known failure for an external write already sent.
            transaction.fail(claim, "SYNC_CONFIRMATION_PENDING", false, now());
        }
        return true;
    }

    private LocalDateTime now() { return LocalDateTime.ofInstant(clock.instant(), ZoneOffset.UTC); }

    @PreDestroy
    public void close() { closed = true; }
}
