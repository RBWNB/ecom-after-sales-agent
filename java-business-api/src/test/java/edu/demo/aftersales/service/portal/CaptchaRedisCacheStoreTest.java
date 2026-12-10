package edu.demo.aftersales.service.portal;

import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import cloud.tianai.captcha.common.AnyMap;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 在显式提供 CAPTCHA_REDIS_TEST_PORT 时验证 Redis 往返、GETDEL 一次性、计数和 PING。
 */
@EnabledIfEnvironmentVariable(named = "CAPTCHA_REDIS_TEST_PORT", matches = "\\d+")
class CaptchaRedisCacheStoreTest {
    private final int port = Integer.parseInt(System.getenv("CAPTCHA_REDIS_TEST_PORT"));
    private final CaptchaRedisCacheStore store = new CaptchaRedisCacheStore(
            "127.0.0.1", port, 500, "after-sales:captcha-test:" + UUID.randomUUID(), new ObjectMapper());

    @AfterEach
    void close() {
        store.close();
    }

    @Test
    void roundTripsAndConsumesChallengeOnce() {
        String key = "challenge:" + UUID.randomUUID();
        AnyMap data = AnyMap.of(Map.of("type", "SLIDER", "percentage", 0.42f));

        assertTrue(store.setCache(key, data, 5L, TimeUnit.SECONDS));
        assertNotNull(store.getCache(key));
        assertEquals("SLIDER", store.getCache(key).getString("type"));
        assertEquals(0.42f, store.getCache(key).getFloat("percentage"), 0.0001f);
        assertNotNull(store.getAndRemoveCache(key));
        assertNull(store.getAndRemoveCache(key));
    }

    @Test
    void counterAndPingWork() {
        String key = "rate:" + UUID.randomUUID();

        assertEquals(1L, store.incr(key, 1, 5L, TimeUnit.SECONDS));
        assertEquals(3L, store.incr(key, 2, 5L, TimeUnit.SECONDS));
        assertEquals(3L, store.getLong(key));
        assertTrue(store.ping());
    }
}
