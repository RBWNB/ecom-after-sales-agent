package edu.demo.aftersales.controller;

import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.BusinessService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 提供演示工单及经鉴权的共享坐席队列，保留 Java 工单流转约束。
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
    public Mono<List<Map<String, Object>>> listTickets(
            @RequestAttribute(name = PortalAccessFilter.ACTOR, required = false) PortalAccount actor) {
        return Mono.fromCallable(() -> actor == null ? businessService.listTickets() : businessService.listSharedTickets(actor.id()))
                .subscribeOn(jdbcBlockingScheduler);
    }

    @PatchMapping("/{ticketId}/status")
    public Mono<Map<String, Object>> updateStatus(
            @PathVariable String ticketId,
            @RequestBody Map<String, Object> request,
            @RequestAttribute(name = PortalAccessFilter.ACTOR, required = false) PortalAccount actor
    ) {
        String status = String.valueOf(request.getOrDefault("status", ""));
        return Mono.fromCallable(() -> actor == null ? businessService.updateTicketStatus(ticketId, status)
                : businessService.updateSharedTicket(ticketId, status, actor.id(),
                    request.get("conclusion") instanceof String conclusion ? conclusion : null,
                    request.get("internal_note") instanceof String note ? note : null))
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
