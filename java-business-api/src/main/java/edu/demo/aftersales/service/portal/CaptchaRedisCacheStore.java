package edu.demo.aftersales.service.portal;

import cloud.tianai.captcha.cache.CacheStore;
import cloud.tianai.captcha.common.AnyMap;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.lettuce.core.ClientOptions;
import io.lettuce.core.RedisClient;
import io.lettuce.core.RedisURI;
import io.lettuce.core.SocketOptions;
import io.lettuce.core.TimeoutOptions;
import io.lettuce.core.api.StatefulRedisConnection;

import java.time.Duration;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 用现有 Lettuce 连接把 tianai 的验证码校验数据和一次性票据保存到 Redis；所有操作均阻塞，调用方须在阻塞线程执行。
 */
public class CaptchaRedisCacheStore implements CacheStore {
    private final RedisClient client;
    private final ObjectMapper json;
    private final String keyPrefix;
    private final long timeoutMillis;
    private StatefulRedisConnection<String, String> connection;

    public CaptchaRedisCacheStore(String host, int port, int timeoutMillis, String keyPrefix, ObjectMapper json) {
        if (host == null || host.isBlank() || port < 1 || port > 65535) {
            throw new IllegalArgumentException("验证码 Redis 地址无效");
        }
        if (timeoutMillis < 50 || timeoutMillis > 5000) {
            throw new IllegalArgumentException("验证码 Redis 超时须在 50 至 5000 毫秒之间");
        }
        String prefix = keyPrefix == null ? "" : keyPrefix.strip();
        while (prefix.endsWith(":")) {
            prefix = prefix.substring(0, prefix.length() - 1);
        }
        if (prefix.isBlank() || prefix.length() > 200) {
            throw new IllegalArgumentException("验证码 Redis key 前缀无效");
        }
        this.json = json;
        this.keyPrefix = prefix;
        this.timeoutMillis = timeoutMillis;
        this.client = RedisClient.create(RedisURI.builder()
                .withHost(host)
                .withPort(port)
                .withTimeout(Duration.ofMillis(timeoutMillis))
                .build());
        this.client.setOptions(ClientOptions.builder()
                .autoReconnect(false)
                .requestQueueSize(16)
                .socketOptions(SocketOptions.builder().connectTimeout(Duration.ofMillis(timeoutMillis)).build())
                .disconnectedBehavior(ClientOptions.DisconnectedBehavior.REJECT_COMMANDS)
                .timeoutOptions(TimeoutOptions.enabled(Duration.ofMillis(timeoutMillis)))
                .build());
    }

    @Override
    public AnyMap getCache(String key) {
        try {
            return decode(connection().sync().get(redisKey(key)));
        } catch (Exception failure) {
            failed();
            throw unavailable("读取", failure);
        }
    }

    @Override
    public AnyMap getAndRemoveCache(String key) {
        try {
            return decode(connection().sync().getdel(redisKey(key)));
        } catch (Exception failure) {
            failed();
            throw unavailable("消费", failure);
        }
    }

    @Override
    public boolean setCache(String key, AnyMap data, Long expire, TimeUnit timeUnit) {
        try {
            long millis = timeUnit.toMillis(expire == null ? 1L : expire);
            connection().sync().psetex(redisKey(key), Math.max(1L, millis), encode(data));
            return true;
        } catch (Exception failure) {
            failed();
            throw unavailable("写入", failure);
        }
    }

    @Override
    public Long incr(String key, long delta, Long expire, TimeUnit timeUnit) {
        try {
            Long value = connection().sync().incrby(redisKey(key), delta);
            if (expire != null && expire > 0) {
                connection().sync().pexpire(redisKey(key), timeUnit.toMillis(expire));
            }
            return value;
        } catch (Exception failure) {
            failed();
            throw unavailable("计数", failure);
        }
    }

    @Override
    public Long getLong(String key) {
        try {
            String value = connection().sync().get(redisKey(key));
            return value == null ? null : Long.valueOf(value);
        } catch (Exception failure) {
            failed();
            throw unavailable("计数读取", failure);
        }
    }

    /** 供内部就绪探测使用；连接失败时关闭缓存连接，避免复用失效连接。 */
    public boolean ping() {
        try {
            return "PONG".equalsIgnoreCase(connection().sync().ping());
        } catch (RuntimeException failure) {
            failed();
            return false;
        }
    }

    private String redisKey(String key) {
        if (key == null || key.isBlank()) {
            throw new IllegalArgumentException("验证码缓存 key 无效");
        }
        return keyPrefix + ":" + key;
    }

    private String encode(AnyMap data) throws Exception {
        return json.writeValueAsString(data);
    }

    private AnyMap decode(String value) throws Exception {
        if (value == null) {
            return null;
        }
        Map<String, Object> values = json.readValue(value, new TypeReference<Map<String, Object>>() {
        });
        return new AnyMap(values);
    }

    private synchronized StatefulRedisConnection<String, String> connection() {
        if (connection == null || !connection.isOpen()) {
            connection = client.connect();
        }
        return connection;
    }

    private synchronized void failed() {
        if (connection != null) {
            try {
                connection.close();
            } catch (RuntimeException ignored) {
                // 连接已经失效时关闭失败不覆盖原始错误。
            }
            connection = null;
        }
    }

    private IllegalStateException unavailable(String action, Exception failure) {
        return new IllegalStateException("验证码缓存" + action + "失败", failure);
    }

    @Override
    public void close() {
        failed();
        client.shutdown(Duration.ZERO, Duration.ofMillis(Math.min(timeoutMillis, 500)));
    }
}
