package edu.demo.aftersales.controller;

import java.util.Map;

import edu.demo.aftersales.service.faq.FaqService;
import org.springframework.context.annotation.Profile;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 提供FAQ新增、查询、删除和同步重试接口，将同步业务操作调度到专用JDBC线程。
 */
@RestController
@Profile("business-mysql")
@RequestMapping("/api/faqs")
public class FaqController {
    private final FaqService service;
    private final Scheduler scheduler;

    public FaqController(FaqService service, Scheduler jdbcBlockingScheduler) {
        this.service = service;
        this.scheduler = jdbcBlockingScheduler;
    }

    @PostMapping
    public Mono<ResponseEntity<Map<String, Object>>> create(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> ResponseEntity.accepted().body(service.create(request, false))).subscribeOn(scheduler);
    }

    @GetMapping
    public Mono<Map<String, Object>> list(@RequestParam(defaultValue = "0") int offset,
                                          @RequestParam(defaultValue = "20") int limit,
                                          @RequestParam(name = "include_deleted", defaultValue = "false") boolean includeDeleted) {
        return Mono.fromCallable(() -> service.list(offset, limit, includeDeleted)).subscribeOn(scheduler);
    }

    @GetMapping("/{id}")
    public Mono<Map<String, Object>> get(@PathVariable String id) {
        return Mono.fromCallable(() -> service.get(id)).subscribeOn(scheduler);
    }

    @DeleteMapping("/{id}")
    public Mono<Map<String, Object>> delete(@PathVariable String id) {
        return Mono.fromCallable(() -> service.delete(id)).subscribeOn(scheduler);
    }

    @PostMapping("/{id}/sync-retry")
    public Mono<ResponseEntity<Map<String, Object>>> retry(@PathVariable String id) {
        return Mono.fromCallable(() -> ResponseEntity.accepted().body(service.retry(id))).subscribeOn(scheduler);
    }
}
