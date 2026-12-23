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
 * @Description 在专用阻塞线程领取持久解析任务并经认证调用本地Python，仅草稿按授权启用外部解析和字段建议。
 */
@Component
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
public class KnowledgeParseWorker {
    private final KnowledgeTransactions tx;
    private final WebClient agent;
    private final Scheduler scheduler;
    private final AtomicBoolean running=new AtomicBoolean();
    public KnowledgeParseWorker(KnowledgeTransactions tx,WebClient agentWebClient,Scheduler jdbcBlockingScheduler) {
        this.tx=tx;this.scheduler=jdbcBlockingScheduler;
        this.agent=agentWebClient.mutate().codecs(c->c.defaultCodecs().maxInMemorySize(8*1024*1024)).build();
    }
    @org.springframework.beans.factory.annotation.Autowired private KnowledgeScopes scopes;

    @Scheduled(fixedDelayString="${knowledge.poll-ms:1000}")
    public void poll() {
        if (!running.compareAndSet(false,true)) return;
        scheduler.schedule(()->{try { scopes.poll(false,this::runOnce); } finally { running.set(false); }});
    }
    public boolean runOnce() {
        Map<String,Object> source=tx.claim(); if (source==null) return false;
        String id=(String)source.get("version_id"),lease=(String)source.get("lease_token");
        try {
            JsonNode result=agent.post().uri("/internal/admin/knowledge/parse")
                .bodyValue(Map.of("version_id",id,"file_hash",source.get("file_hash")))
                .retrieve().bodyToMono(JsonNode.class).block(Duration.ofSeconds(155));
            tx.parsed(id,lease,result);
        } catch (WebClientResponseException failure) { tx.fail(id,lease,failure.getStatusCode().is4xxClientError()); }
        catch (IllegalArgumentException failure) { tx.fail(id,lease,true); }
        catch (RuntimeException failure) { tx.fail(id,lease,false); }
        return true;
    }
}
