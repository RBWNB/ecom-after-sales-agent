package edu.demo.aftersales.config;

import com.aliyun.sdk.service.oss2.credentials.StaticCredentialsProvider;
import edu.demo.aftersales.service.storage.ObjectStorage;
import edu.demo.aftersales.service.storage.OssObjectStorage;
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
 * @date 2026/12/11
 * @Description 为商品和头像单独配置私有存储与阻塞图片处理线程。
 */
@Configuration(proxyBeanMethods = false)
@EnableScheduling
@ConditionalOnProperty(name = {"after-sales.portal-media.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class PortalMediaConfig {
    @Bean
    ObjectStorage portalMediaStorage(
            @Value("${after-sales.portal-media.storage}") String driver,
            @Value("${after-sales.portal-media.bucket}") String bucket,
            @Value("${after-sales.portal-media.region}") String region,
            @Value("${after-sales.portal-media.local-root}") String root,
            Environment environment) {
        if ("oss".equals(driver)) {
            // Spring also resolves credentials supplied by the Java startup environment.
            var credentials = new StaticCredentialsProvider(
                    environment.getRequiredProperty("OSS_ACCESS_KEY_ID"),
                    environment.getRequiredProperty("OSS_ACCESS_KEY_SECRET"),
                    environment.getProperty("OSS_SESSION_TOKEN"));
            return new OssObjectStorage(bucket, region, credentials);
        }
        return ObjectStorage.open(driver, bucket, region, root);
    }

    @Bean(destroyMethod = "dispose")
    Scheduler portalMediaScheduler() {
        return Schedulers.newBoundedElastic(3, 16, "portal-media-io");
    }
}
