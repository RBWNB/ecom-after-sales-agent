package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.storage.ObjectStorage;
import java.io.IOException;
import java.util.concurrent.atomic.AtomicBoolean;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/11
 * @Description 领取到期的暂存或退役图片，收到对象删除回执后清除数据库记录。
 */
@Component
@ConditionalOnProperty(name = {"after-sales.portal-media.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class PortalMediaCleanup {
    private static final Logger LOG = LoggerFactory.getLogger(PortalMediaCleanup.class);
    private final AtomicBoolean running = new AtomicBoolean();
    private final JdbcTemplate jdbc;
    private final ObjectStorage storage;
    private final Scheduler io;

    public PortalMediaCleanup(JdbcTemplate jdbc, @Qualifier("portalMediaStorage") ObjectStorage storage,
                              @Qualifier("portalMediaScheduler") Scheduler io) {
        this.jdbc = jdbc;
        this.storage = storage;
        this.io = io;
    }

    @Scheduled(fixedDelayString = "${after-sales.portal-media.cleanup-ms:60000}")
    void schedule() {
        if (running.compareAndSet(false, true)) {
            Mono.fromRunnable(this::sweep).subscribeOn(io).doFinally(signal -> running.set(false))
                    .subscribe(ignored -> {}, failure -> LOG.warn("商品图与头像清理延后"));
        }
    }

    private void sweep() {
        var rows = jdbc.queryForList("""
                SELECT asset_id,object_key FROM portal_media
                WHERE state IN ('STAGED','DELETE') AND retry_at<=UTC_TIMESTAMP(6)
                ORDER BY retry_at LIMIT 20
                """);
        for (var row : rows) {
            Object id = row.get("asset_id");
            int claimed = jdbc.update("""
                    UPDATE portal_media SET state='DELETE',retry_at=UTC_TIMESTAMP(6)+INTERVAL 10 MINUTE
                    WHERE asset_id=? AND state IN ('STAGED','DELETE') AND retry_at<=UTC_TIMESTAMP(6)
                    """, id);
            if (claimed == 0) continue;
            try {
                storage.delete((String) row.get("object_key"));
                jdbc.update("DELETE FROM portal_media WHERE asset_id=? AND state='DELETE'", id);
            } catch (IOException | RuntimeException failure) {
                LOG.warn("商品图与头像对象删除待重试");
            }
        }
    }
}
