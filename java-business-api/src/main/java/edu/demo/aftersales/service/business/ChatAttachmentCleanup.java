package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.storage.ObjectStorage;
import java.io.IOException;
import java.util.concurrent.atomic.AtomicBoolean;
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
 * @date 2026/12/10
 * @Description 有界清理保留期满的附件及写入中断的对象，出现失败时保留待清理记录。
 */
@Component
@ConditionalOnProperty(name = {"after-sales.chat-attachments.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class ChatAttachmentCleanup {
    private final JdbcTemplate jdbc;
    private final ObjectStorage storage;
    private final Scheduler io;
    private final AtomicBoolean running = new AtomicBoolean();

    public ChatAttachmentCleanup(JdbcTemplate jdbc, @Qualifier("chatObjectStorage") ObjectStorage storage, Scheduler attachmentIoScheduler) {
        this.jdbc = jdbc;
        this.storage = storage;
        this.io = attachmentIoScheduler;
    }

    @Scheduled(fixedDelayString = "${after-sales.chat-attachments.cleanup-ms:60000}")
    void schedule() {
        if (running.compareAndSet(false, true)) {
            Mono.fromRunnable(this::sweep).subscribeOn(io).doFinally(signal -> running.set(false))
                    .subscribe(ignored -> {}, error -> org.slf4j.LoggerFactory.getLogger(getClass())
                            .warn("聊天附件清理延后"));
        }
    }

    void sweep() {
        // 上传后未提交或遇到案件终态的暂存照片，宽限一天后复用对象清理队列。
        jdbc.update("""
            UPDATE media_chat_attachment a SET state='DELETE',retry_at=UTC_TIMESTAMP(6)
            WHERE state='READY' AND thread_id LIKE 'proof:%' AND published_at<UTC_TIMESTAMP(6)-INTERVAL 1 DAY
            AND NOT EXISTS(SELECT 1 FROM case_evidence e WHERE e.photo=a.attachment_id) LIMIT 20
            """);
        var rows = jdbc.queryForList("""
                select attachment_id,object_key from media_chat_attachment
                where retry_at<=utc_timestamp(6) and state in ('UPLOADING','FAILED','DELETE')
                order by retry_at limit 20
                """);
        for (var row : rows) {
            Object id = row.get("attachment_id");
            if (jdbc.update("""
                    update media_chat_attachment set state='DELETE',retry_at=utc_timestamp(6)+interval 10 minute
                    where attachment_id=? and retry_at<=utc_timestamp(6) and state in ('UPLOADING','FAILED','DELETE')
                    """, id) == 0) continue;
            try {
                storage.delete((String) row.get("object_key"));
                jdbc.update("delete from media_chat_attachment where attachment_id=? and state='DELETE'", id);
            } catch (IOException | RuntimeException failure) {
                // 保留到下一次重试，日志只记录稳定错误，不记录存储响应。
                org.slf4j.LoggerFactory.getLogger(getClass()).warn("聊天附件对象清理待重试");
            }
        }
    }
}
