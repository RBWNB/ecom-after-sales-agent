package edu.demo.aftersales.config;

import edu.demo.aftersales.service.storage.ObjectStorage;
import edu.demo.aftersales.service.storage.OssObjectStorage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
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
    ObjectStorage objectStorage(
            @Value("${after-sales.chat-attachments.storage}") String driver,
            @Value("${after-sales.chat-attachments.bucket}") String bucket,
            @Value("${after-sales.chat-attachments.region}") String region,
            @Value("${after-sales.chat-attachments.local-root}") String root) {
        return switch (driver) {
            case "oss" -> new OssObjectStorage(bucket, region);
            case "local" -> new LocalObjectStorage(Path.of(root).toAbsolutePath().normalize());
            default -> throw new IllegalArgumentException("聊天附件存储方式无效");
        };
    }

    @Bean(destroyMethod = "dispose")
    Scheduler attachmentIoScheduler() {
        return Schedulers.newBoundedElastic(3, 24, "chat-attachment-io");
    }

    /** 离线验收使用独立目录，接口行为与私有 OSS 一致。 */
    private record LocalObjectStorage(Path root) implements ObjectStorage {
        private Path resolve(String key) throws IOException {
            Path path = root.resolve(key).normalize();
            if (!path.startsWith(root) || path.equals(root)) throw new IOException("对象路径无效");
            return path;
        }

        @Override
        public void put(String key, byte[] bytes, String type) throws IOException {
            Path file = resolve(key);
            Files.createDirectories(file.getParent());
            Path temp = Files.createTempFile(file.getParent(), ".upload-", ".part");
            try {
                Files.write(temp, bytes);
                Files.move(temp, file, java.nio.file.StandardCopyOption.ATOMIC_MOVE,
                        java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            } finally {
                Files.deleteIfExists(temp);
            }
        }

        @Override
        public byte[] read(String key, int limit) throws IOException {
            try (var stream = Files.newInputStream(resolve(key))) {
                byte[] result = stream.readNBytes(limit + 1);
                if (result.length > limit) throw new IOException("对象超过读取上限");
                return result;
            }
        }

        @Override
        public void delete(String key) throws IOException {
            Files.deleteIfExists(resolve(key));
        }
    }
}
