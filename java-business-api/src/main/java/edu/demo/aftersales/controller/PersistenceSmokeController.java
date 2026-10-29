package edu.demo.aftersales.controller;

import static edu.demo.aftersales.dto.PersistenceSmokeModels.*;

import edu.demo.aftersales.service.smoke.PersistenceSmokeService;
import jakarta.validation.Valid;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.util.StringUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 提供独立持久化验证接口，用于检查连接、事务回滚和退款幂等，不代表完整业务规则。
 */
@RestController
@RequestMapping("/internal/persistence-smoke")
@Profile("persistence-smoke")
public class PersistenceSmokeController {
    private final PersistenceSmokeService service;
    private final Scheduler jdbcBlockingScheduler;

    public PersistenceSmokeController(PersistenceSmokeService service, Scheduler jdbcBlockingScheduler) {
        this.service = service;
        this.jdbcBlockingScheduler = jdbcBlockingScheduler;
    }

    @GetMapping("/orders/{orderId}")
    public Mono<OrderView> getOrder(@PathVariable String orderId) {
        return Mono.fromCallable(() -> service.getDemoOrder(orderId)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/refund-previews")
    public Mono<PreviewView> createPreview(@Valid @RequestBody PreviewRequest request) {
        return Mono.fromCallable(() -> service.createPreview(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/refunds/submit")
    public Mono<RefundView> submitRefund(@RequestHeader("Idempotency-Key") String idempotencyKey,
                                         @Valid @RequestBody SubmitRequest request) {
        if (!StringUtils.hasText(idempotencyKey) || idempotencyKey.length() > 128) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Idempotency-Key 必须为 1 到 128 个字符");
        }
        return Mono.fromCallable(() -> service.submit(idempotencyKey, request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/transaction/rollback-check")
    public Mono<RollbackView> verifyRollback(@Valid @RequestBody RollbackRequest request) {
        return Mono.fromCallable(() -> service.verifyRollback(request.orderId())).subscribeOn(jdbcBlockingScheduler);
    }
}
