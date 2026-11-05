package edu.demo.aftersales.service.business;

import java.util.concurrent.atomic.AtomicBoolean;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 在 JDBC 阻塞池有界推进到期预检，状态转换和审计交给同一个短事务。
 */
@Component
@Profile("business-mysql")
public class RefundExpiryWorker {
    private static final Logger LOG = LoggerFactory.getLogger(RefundExpiryWorker.class);
    private static final int BATCH_SIZE = 32;
    private final MysqlRefundTransaction transaction;
    private final Scheduler scheduler;
    private final boolean enabled;
    private final AtomicBoolean running = new AtomicBoolean();

    public RefundExpiryWorker(MysqlRefundTransaction transaction, Scheduler jdbcBlockingScheduler,
                              @Value("${refund.expiry.enabled:true}") boolean enabled) {
        this.transaction = transaction;
        this.scheduler = jdbcBlockingScheduler;
        this.enabled = enabled;
    }

    @Scheduled(fixedDelayString = "${refund.expiry.poll-ms:30000}", initialDelayString = "${refund.expiry.poll-ms:30000}")
    public void poll() {
        if (!enabled || !running.compareAndSet(false, true)) return;
        try {
            scheduler.schedule(this::runScheduledBatch);
        } catch (RuntimeException failure) {
            running.set(false);
            LOG.warn("退款预检到期任务调度失败：{}", failure.getClass().getSimpleName());
        }
    }

    private void runScheduledBatch() {
        try {
            transaction.expireBatch(BATCH_SIZE);
        } catch (RuntimeException failure) {
            LOG.warn("退款预检到期扫描未完成：{}", failure.getClass().getSimpleName());
        } finally {
            running.set(false);
        }
    }
}
