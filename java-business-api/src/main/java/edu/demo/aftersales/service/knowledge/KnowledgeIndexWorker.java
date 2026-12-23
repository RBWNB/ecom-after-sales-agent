package edu.demo.aftersales.service.knowledge;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.client.WebClientResponseException;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 在专用阻塞调度器编排暂存、双索引构建及清理，耗时HTTP不进入JDBC事务。
 */
@Component
@Profile("business-mysql")
@ConditionalOnProperty(name={"knowledge.enabled","knowledge.index.enabled"},havingValue="true")
public class KnowledgeIndexWorker {
    private final KnowledgeIndexTransactions tx;
    private final WebClient agent;
    private final Scheduler scheduler;
    private final AtomicBoolean running=new AtomicBoolean();
    public KnowledgeIndexWorker(KnowledgeIndexTransactions tx,WebClient agentWebClient,Scheduler jdbcBlockingScheduler) {
        this.tx=tx;this.scheduler=jdbcBlockingScheduler;
        this.agent=agentWebClient.mutate().codecs(c->c.defaultCodecs().maxInMemorySize(8*1024*1024)).build();
    }
    @org.springframework.beans.factory.annotation.Autowired private KnowledgeScopes scopes;

    @Scheduled(fixedDelayString="${knowledge.index.poll-ms:1000}")
    public void poll() {
        if (!running.compareAndSet(false,true)) return;
        scheduler.schedule(()->{try {scopes.poll(true,this::runOnce);} finally {running.set(false);}});
    }
    public boolean runOnce() {
        var claim=tx.claim();if (claim==null) return false;
        try {
            if ("INDEX".equals(claim.get("kind"))) {
                tx.stage(claim,call(claim,"PREPARE"));
                tx.acknowledge(claim,call(claim,"BUILD"));
            } else tx.acknowledge(claim,call(claim,"DELETE"));
        } catch (WebClientResponseException failure) { tx.fail(claim,failure.getStatusCode().is4xxClientError(),failure.getStatusCode().value()); }
        catch (IllegalArgumentException failure) { tx.fail(claim,true); }
        catch (RuntimeException failure) { tx.fail(claim,false); }
        return true;
    }
    private JsonNode call(Map<String,Object> claim,String action) {
        return agent.post().uri("/internal/admin/knowledge/index")
            .bodyValue(Map.of("version_id",claim.get("version_id"),"lease_token",claim.get("lease_token"),"fingerprint",claim.get("fingerprint"),"action",action))
            .retrieve().bodyToMono(JsonNode.class).block(Duration.ofSeconds(50));
    }
}
