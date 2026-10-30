package edu.demo.aftersales.controller;

import java.util.Map;

import edu.demo.aftersales.service.faq.FaqService;
import org.springframework.context.annotation.Profile;
import org.springframework.http.ResponseEntity;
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
 * @Description 提供服务间FAQ权威源查询、候选核验和演示源初始化接口，不作为模型工具。
 */
@RestController
@Profile("business-mysql")
@RequestMapping("/internal/faqs")
public class InternalFaqController {
    private final FaqService service;
    private final Scheduler scheduler;

    public InternalFaqController(FaqService service, Scheduler jdbcBlockingScheduler) {
        this.service = service;
        this.scheduler = jdbcBlockingScheduler;
    }

    @GetMapping
    public Mono<Map<String, Object>> list(@RequestParam(defaultValue = "0") int offset,
                                          @RequestParam(defaultValue = "100") int limit) {
        return Mono.fromCallable(() -> service.list(offset, limit, true)).subscribeOn(scheduler);
    }

    @GetMapping("/{id}/source")
    public Mono<Map<String, Object>> source(@PathVariable String id) {
        return Mono.fromCallable(() -> service.get(id)).subscribeOn(scheduler);
    }

    @PostMapping("/validate")
    public Mono<Map<String, Object>> validate(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> service.validate(request)).subscribeOn(scheduler);
    }

    @PostMapping("/seed")
    public Mono<ResponseEntity<Map<String, Object>>> seed(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> ResponseEntity.accepted().body(service.create(request, true))).subscribeOn(scheduler);
    }
}
