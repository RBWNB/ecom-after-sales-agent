package edu.demo.aftersales.controller;

import java.util.Map;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.service.BusinessService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 向 Agent 提供订单、物流、退款和工单工具，并将同步业务任务调度到 JDBC 阻塞线程池。
 */
@RestController
@RequestMapping("/internal/tools")
public class BusinessToolController {
    private final BusinessService businessService;
    private final Scheduler jdbcBlockingScheduler;

    public BusinessToolController(BusinessService businessService, Scheduler jdbcBlockingScheduler) {
        this.businessService = businessService;
        this.jdbcBlockingScheduler = jdbcBlockingScheduler;
    }

    @PostMapping("/orders/query")
    public Mono<Map<String, Object>> queryOrder(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.queryOrder(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/logistics/query")
    public Mono<Map<String, Object>> queryLogistics(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.queryLogistics(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/refunds/preview")
    public Mono<Map<String, Object>> previewRefund(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.previewRefund(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/refunds/submit")
    public Mono<ResponseEntity<Map<String, Object>>> submitRefund(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.submitRefund(request)).subscribeOn(jdbcBlockingScheduler)
                .map(result -> Boolean.FALSE.equals(result.get("ok"))
                        ? ResponseEntity.status(HttpStatus.CONFLICT).body(result) : ResponseEntity.ok(result));
    }

    @PostMapping("/refunds/cancel")
    public Mono<Map<String, Object>> cancelRefund(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.cancelRefund(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/refunds/preview-status")
    public Mono<RefundPreviewStatus> previewRefundStatus(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.previewRefundStatus(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/tickets")
    public Mono<Map<String, Object>> createTicket(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.createTicket(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @PostMapping("/tickets/context")
    public Mono<Map<String, Object>> ticketContext(@RequestBody Map<String, Object> request) {
        return Mono.fromCallable(() -> businessService.ticketContext(request)).subscribeOn(jdbcBlockingScheduler);
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String, Object>> badRequest(IllegalArgumentException exception) {
        return ResponseEntity.badRequest().body(Map.of("ok", false, "message", exception.getMessage()));
    }

    @ExceptionHandler(IllegalStateException.class)
    public ResponseEntity<Map<String, Object>> conflict(IllegalStateException exception) {
        return ResponseEntity.status(HttpStatus.CONFLICT)
                .body(Map.of("ok", false, "message", exception.getMessage()));
    }
}
