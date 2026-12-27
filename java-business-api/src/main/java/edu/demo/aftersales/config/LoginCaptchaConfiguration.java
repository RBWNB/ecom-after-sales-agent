package edu.demo.aftersales.config;

import java.util.Locale;

import cloud.tianai.captcha.application.ImageCaptchaApplication;
import cloud.tianai.captcha.application.ImageCaptchaProperties;
import cloud.tianai.captcha.application.TACBuilder;
import cloud.tianai.captcha.cache.CacheStore;
import cloud.tianai.captcha.cache.impl.LocalCacheStore;
import cloud.tianai.captcha.common.constant.CaptchaTypeConstant;
import cloud.tianai.captcha.common.constant.CommonConstant;
import cloud.tianai.captcha.resource.common.model.dto.Resource;
import cloud.tianai.captcha.resource.common.model.dto.ResourceMap;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.service.portal.CaptchaRedisCacheStore;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 仅在登录模式按开关装配滑块验证码；类型固定 SLIDER，缓存可选本地或 Redis。
 */
@Configuration
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class LoginCaptchaConfiguration {

    @Bean(destroyMethod = "close")
    @ConditionalOnProperty(name = "after-sales.auth.captcha.enabled", havingValue = "true", matchIfMissing = true)
    ImageCaptchaApplication loginImageCaptchaApplication(
            @Value("${after-sales.auth.captcha.type:SLIDER}") String type,
            @Value("${after-sales.auth.captcha.store:local}") String store,
            @Value("${after-sales.auth.captcha.ticket-ttl-seconds:120}") long ticketTtlSeconds,
            @Value("${after-sales.auth.captcha.redis.host:127.0.0.1}") String redisHost,
            @Value("${after-sales.auth.captcha.redis.port:6379}") int redisPort,
            @Value("${after-sales.auth.captcha.redis.timeout-ms:300}") int redisTimeoutMillis,
            @Value("${after-sales.auth.captcha.redis.key-prefix:after-sales:captcha}") String redisKeyPrefix,
            ObjectMapper json) {
        String captchaType = type == null ? "" : type.strip().toUpperCase(Locale.ROOT);
        if (!CaptchaTypeConstant.SLIDER.equals(captchaType)) {
            throw new IllegalArgumentException("登录验证码类型只允许 SLIDER");
        }
        if (ticketTtlSeconds < 30 || ticketTtlSeconds > 600) {
            throw new IllegalArgumentException("验证码 ticket 有效期须在 30 至 600 秒之间");
        }
        String storeType = store == null ? "" : store.strip().toLowerCase(Locale.ROOT);
        CacheStore cacheStore;
        if ("local".equals(storeType)) {
            cacheStore = new LocalCacheStore();
        } else if ("redis".equals(storeType)) {
            cacheStore = new CaptchaRedisCacheStore(redisHost, redisPort, redisTimeoutMillis, redisKeyPrefix, json);
        } else {
            throw new IllegalArgumentException("验证码缓存只允许 local 或 redis");
        }

        ImageCaptchaProperties properties = new ImageCaptchaProperties();
        properties.setPrefix("challenge");
        properties.getExpire().put(CaptchaTypeConstant.SLIDER, ticketTtlSeconds * 1000L);
        properties.getExpire().put("default", ticketTtlSeconds * 1000L);
        return TACBuilder.builder()
                .setCacheStore(cacheStore)
                .addTemplate(captchaType, puzzle(1))
                .addTemplate(captchaType, puzzle(2))
                .addResource(CaptchaTypeConstant.SLIDER, new Resource("classpath", "captcha/reading.jpg"))
                .setProp(properties)
                .build();
    }

    // 只替换图层，保留原图和模板尺寸，由 Tianai 随机定位、裁切并校验。
    private static ResourceMap puzzle(int variant) {
        ResourceMap images = new ResourceMap(CommonConstant.DEFAULT_TAG, 2);
        images.put("fixed.png", new Resource("classpath", "captcha/gap" + variant + ".png"));
        images.put("active.png", new Resource("classpath", "captcha/piece" + variant + ".png"));
        return images;
    }
}
