package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.dto.HandoffSuggestion;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.LiveHandoffs;
import edu.demo.aftersales.service.business.HandoffAdvisor;
import edu.demo.aftersales.dto.HandoffSuggestion.Intent;
import java.util.List;
import java.util.EnumMap;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/20
 * @Description 在两次独立的权限与事件检查之间异步分类，结果只返回当前坐席。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class HandoffSuggestionController {
    private final LiveHandoffs rooms;
    private final Map<Intent, HandoffAdvisor> advisors = new EnumMap<>(Intent.class);
    private final WebClient agent;
    private final Scheduler jdbc;
    private final Map<Key, Mono<Classification>> pending = new HashMap<>();

    public HandoffSuggestionController(LiveHandoffs rooms, List<HandoffAdvisor> handlers,
            WebClient agentWebClient, Scheduler jdbcBlockingScheduler) {
        this.rooms = rooms;
        for (var handler : handlers) {
            for (var intent : handler.intents()) {
                if (advisors.putIfAbsent(intent, handler) != null)
                    throw new IllegalStateException("Duplicate handoff advisor: " + intent);
            }
        }
        agent = agentWebClient;
        jdbc = jdbcBlockingScheduler;
    }

    public record Source(long seq, boolean refresh) {}
    private record Key(String room, String operator, long seq) {}
    private record Classification(String provider, Intent intent, Boolean unclear) {}
    public record Result(long seq, boolean mock, HandoffSuggestion suggestion) {}

    @PostMapping("/api/handoffs/{id}/suggestions")
    public Mono<ResponseEntity<Result>> suggest(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                @PathVariable String id, @RequestBody Source source) {
        if (!"AGENT".equals(actor.role())) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        var key = new Key(id, actor.id(), source.seq());
        return Mono.fromCallable(() -> rooms.assistText(actor, id, source.seq())).subscribeOn(jdbc)
                .flatMap(text -> classify(key, text, source.refresh()))
                .filter(c -> advisors.containsKey(c.intent()) && c.unclear() != null && c.provider() != null)
                .flatMap(c -> Mono.fromCallable(() -> advisors.get(c.intent())
                        .suggestion(actor, id, source.seq(), c.intent(), c.unclear()))
                        .subscribeOn(jdbc).map(card -> new Result(source.seq(), "mock".equals(c.provider()), card)))
                .map(ResponseEntity::ok).defaultIfEmpty(ResponseEntity.noContent().build());
    }

    // 单实例合并多标签请求。只缓存分类，不缓存权限和业务事实。刷新只能读取已有分类。
    private synchronized Mono<Classification> classify(Key key, Map<String, String> text, boolean refresh) {
        var existing = pending.get(key);
        if (existing != null) return existing;
        if (refresh || pending.size() >= 256) return Mono.empty();
        var call = agent.post().uri("/internal/handoffs/intent").bodyValue(text)
                .retrieve().bodyToMono(Classification.class).timeout(Duration.ofSeconds(8))
                .onErrorResume(error -> Mono.empty()).cache();
        pending.put(key, call);
        Mono.delay(Duration.ofSeconds(45)).subscribe(tick -> expire(key));
        return call;
    }

    private synchronized void expire(Key key) {
        pending.remove(key);
    }
}
