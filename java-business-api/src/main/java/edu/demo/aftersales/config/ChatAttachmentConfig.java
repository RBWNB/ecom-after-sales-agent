package edu.demo.aftersales.config;

import edu.demo.aftersales.service.storage.ObjectStorage;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.scheduling.annotation.EnableScheduling;
import reactor.core.scheduler.Scheduler;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 接线聊天附件存储及有限的图片解码、读写线程。本地存储用于离线验收。
 */
@Configuration(proxyBeanMethods = false)
@EnableScheduling
@ConditionalOnProperty(name = {"after-sales.chat-attachments.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class ChatAttachmentConfig {
    @Bean
    ObjectStorage chatObjectStorage(
            @Value("${after-sales.chat-attachments.storage}") String driver,
            @Value("${after-sales.chat-attachments.bucket}") String bucket,
            @Value("${after-sales.chat-attachments.region}") String region,
            @Value("${after-sales.chat-attachments.local-root}") String root,
            Environment environment) {
        return ObjectStorage.open(driver, bucket, region, root, environment);
    }

    @Bean(destroyMethod = "dispose")
    Scheduler attachmentIoScheduler() {
        return Schedulers.newBoundedElastic(3, 24, "chat-attachment-io");
    }
}
