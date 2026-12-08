package edu.demo.aftersales.controller;

import edu.demo.aftersales.service.knowledge.KnowledgeService;
import edu.demo.aftersales.service.knowledge.KnowledgeIndexTransactions;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 仅经服务认证按版本返回原件与解析目标，不开放文件目录或用户路径。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
@RequestMapping("/internal/knowledge")
public class InternalKnowledgeController {
    private final KnowledgeService service;
    @org.springframework.beans.factory.annotation.Autowired private edu.demo.aftersales.service.knowledge.KnowledgeScopes scopes;
    private final Scheduler scheduler;
    private final KnowledgeIndexTransactions indexes;
    public InternalKnowledgeController(KnowledgeService service,KnowledgeIndexTransactions indexes,Scheduler jdbcBlockingScheduler) { this.service=service;this.indexes=indexes;this.scheduler=jdbcBlockingScheduler; }
    @GetMapping("/versions/{id}/source")
    public Mono<Map<String,Object>> source(@PathVariable String id) { return Mono.fromCallable(()->scopes.version(id,()->service.detail(id))).subscribeOn(scheduler); }
    @GetMapping("/versions/{id}/index-target")
    public Mono<Map<String,Object>> indexTarget(@PathVariable String id,@RequestParam String kind) { return Mono.fromCallable(()->scopes.version(id,()->indexes.target(id,kind))).subscribeOn(scheduler); }
    @GetMapping(value="/versions/{id}/file",produces=MediaType.APPLICATION_OCTET_STREAM_VALUE)
    public Mono<byte[]> file(@PathVariable String id) { return Mono.fromCallable(()->scopes.version(id,()->service.original(id))).subscribeOn(scheduler); }
}
