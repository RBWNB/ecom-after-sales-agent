package edu.demo.aftersales.controller;

import edu.demo.aftersales.service.business.DomainReads;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/21
 * @Description 登录模式的内部只读工具入口，整次事务调度到 JDBC 线程。
 */
@RestController
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class DomainReadController {
    private final DomainReads reads;
    private final Scheduler scheduler;

    public DomainReadController(DomainReads reads, Scheduler jdbcBlockingScheduler) {
        this.reads = reads;
        scheduler = jdbcBlockingScheduler;
    }

    @PostMapping("/internal/tools/read/{name}")
    public Mono<Map<String,Object>> read(@PathVariable String name, @RequestBody Map<String,String> input) {
        return Mono.fromCallable(() -> reads.query(name, input.get("user_id"), input.get("order_id"),
                input.get("agent_thread_id"), input.get("cursor"), input.get("scope"), input.get("ref"))).subscribeOn(scheduler);
    }
}
