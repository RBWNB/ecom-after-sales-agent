package edu.demo.aftersales.controller;

import com.fasterxml.jackson.databind.JsonNode;
import edu.demo.aftersales.service.knowledge.KnowledgeSearchAuthority;
import edu.demo.aftersales.service.knowledge.KnowledgeParentCache;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 仅向认证Agent提供当前知识域、来源核验和缓存观测，数据库及Redis调用均调度至阻塞线程。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name={"knowledge.enabled","knowledge.search.enabled"},havingValue="true")
@RequestMapping("/internal/knowledge")
public class InternalKnowledgeSearchController {
    private final KnowledgeSearchAuthority authority;
    private final KnowledgeParentCache cache;
    @org.springframework.beans.factory.annotation.Autowired private edu.demo.aftersales.service.knowledge.KnowledgeScopes scopes;
    private final Scheduler scheduler;
    public InternalKnowledgeSearchController(KnowledgeSearchAuthority authority,KnowledgeParentCache cache,Scheduler jdbcBlockingScheduler) {this.authority=authority;this.cache=cache;this.scheduler=jdbcBlockingScheduler;}
    @GetMapping("/catalog") public Mono<Map<String,Object>> catalog(@RequestHeader(value="X-Knowledge-Owner",required=false) String owner,@RequestHeader(value="X-Knowledge-Order",required=false) String order) {return Mono.fromCallable(()->scopes.catalog(owner,order,authority::catalog)).subscribeOn(scheduler);}
    @PostMapping("/validate") public Mono<Map<String,Object>> validate(@RequestHeader(value="X-Knowledge-Owner",required=false) String owner,@RequestHeader(value="X-Knowledge-Order",required=false) String order,@RequestBody JsonNode request) {return Mono.fromCallable(()->scopes.search(owner,order,()->authority.validate(request))).subscribeOn(scheduler);}
    @GetMapping("/cache-stats") public Mono<Map<String,Object>> stats() {return Mono.fromCallable(cache::stats).subscribeOn(scheduler);}
}
