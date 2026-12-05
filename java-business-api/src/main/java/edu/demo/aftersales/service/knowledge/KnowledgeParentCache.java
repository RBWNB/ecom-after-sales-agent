package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.lettuce.core.*;
import io.lettuce.core.api.StatefulRedisConnection;
import jakarta.annotation.PreDestroy;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 仅缓存可重建父正文，短超时故障降级；调用方须在缓存读前核验MySQL资格及命中内容摘要。
 */
@Component
public class KnowledgeParentCache {
    private final boolean enabled;
    private final int ttl,jitter;
    private final ObjectMapper json;
    private final RedisClient client;
    private StatefulRedisConnection<String,String> connection;
    private final AtomicLong hits=new AtomicLong(),misses=new AtomicLong(),errors=new AtomicLong(),readNanos=new AtomicLong(),reads=new AtomicLong();
    public KnowledgeParentCache(ObjectMapper json,@Value("${knowledge.redis.enabled:false}") boolean enabled,
            @Value("${knowledge.redis.host:127.0.0.1}") String host,@Value("${knowledge.redis.port:6379}") int port,
            @Value("${knowledge.redis.ttl-seconds:1800}") int ttl,@Value("${knowledge.redis.jitter-seconds:120}") int jitter,
            @Value("${knowledge.redis.timeout-ms:200}") int timeout) {
        if (ttl<1 || ttl>86400 || jitter<0 || jitter>3600 || timeout<1 || timeout>2000) throw new IllegalArgumentException("父段缓存配置无效");
        this.json=json;this.enabled=enabled;this.ttl=ttl;this.jitter=jitter;
        this.client=enabled?RedisClient.create(RedisURI.builder().withHost(host).withPort(port).withTimeout(Duration.ofMillis(timeout)).build()):null;
        if (client!=null) client.setOptions(ClientOptions.builder().autoReconnect(false).requestQueueSize(16)
            .socketOptions(SocketOptions.builder().connectTimeout(Duration.ofMillis(timeout)).build())
            .disconnectedBehavior(ClientOptions.DisconnectedBehavior.REJECT_COMMANDS).timeoutOptions(TimeoutOptions.enabled(Duration.ofMillis(timeout))).build());
    }
    private synchronized StatefulRedisConnection<String,String> connection() {
        if (connection==null || !connection.isOpen()) connection=client.connect();return connection;
    }
    private synchronized void failed() { errors.incrementAndGet();if (connection!=null) {connection.close();connection=null;} }
    public JsonNode get(String key) {
        if (!enabled) return null;
        try {
            String value=connection().sync().get(key);
            if (value==null || value.length()>2000000) return null;
            return json.readTree(value);
        } catch (Exception failure) {failed();return null;}
    }
    public void admitted(boolean hit,long nanos) {if (hit) hits.incrementAndGet();else misses.incrementAndGet();reads.incrementAndGet();readNanos.addAndGet(nanos);}
    public void put(String key,JsonNode value) {
        if (!enabled) return;
        try {connection().sync().setex(key,ttl+ThreadLocalRandom.current().nextInt(jitter+1),json.writeValueAsString(value));}
        catch (Exception failure) {failed();}
    }
    public void evict(String scope,String version) {
        if (!enabled) return;
        try {
            ScanCursor cursor=ScanCursor.INITIAL;
            int seen=0;
            do {
                var page=connection().sync().scan(cursor,ScanArgs.Builder.matches("knowledge:"+scope+":"+version+":parent:*").limit(100));
                if (!page.getKeys().isEmpty()) connection().sync().del(page.getKeys().toArray(String[]::new));
                seen+=page.getKeys().size();cursor=page;
            } while (!cursor.isFinished() && seen<=1000);
        } catch (Exception failure) {failed();}
    }
    public Map<String,Object> stats() {return Map.of("hits",hits.get(),"misses",misses.get(),"errors",errors.get(),"parent_reads",reads.get(),"parent_read_nanos",readNanos.get());}
    @PreDestroy public void close() {if (connection!=null) connection.close();if (client!=null) client.shutdown(Duration.ZERO,Duration.ofMillis(300));}
}
