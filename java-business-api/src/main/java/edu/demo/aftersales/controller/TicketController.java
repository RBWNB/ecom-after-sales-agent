package edu.demo.aftersales.controller;

import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;

import edu.demo.aftersales.service.BusinessService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 提供演示用户的工单列表与坐席状态推进接口。
 */
@RestController
@RequestMapping("/api/tickets")
public class TicketController {
    private final BusinessService businessService;
    private final Scheduler jdbcBlockingScheduler;

    public TicketController(BusinessService businessService, Scheduler jdbcBlockingScheduler) {
        this.businessService = businessService;
        this.jdbcBlockingScheduler = jdbcBlockingScheduler;
    }

    @GetMapping
    public Mono<List<Map<String, Object>>> listTickets() {
        return Mono.fromCallable(businessService::listTickets).subscribeOn(jdbcBlockingScheduler);
    }

    @PatchMapping("/{ticketId}/status")
    public Mono<Map<String, Object>> updateStatus(
            @PathVariable String ticketId,
            @RequestBody Map<String, Object> request
    ) {
        String status = String.valueOf(request.getOrDefault("status", ""));
        return Mono.fromCallable(() -> businessService.updateTicketStatus(ticketId, status))
                .subscribeOn(jdbcBlockingScheduler);
    }

    @ExceptionHandler(NoSuchElementException.class)
    public ResponseEntity<Map<String, Object>> notFound(NoSuchElementException exception) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND)
                .body(Map.of("ok", false, "message", exception.getMessage()));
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
