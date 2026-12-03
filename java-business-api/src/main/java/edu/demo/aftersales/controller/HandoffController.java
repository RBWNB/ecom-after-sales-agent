package edu.demo.aftersales.controller;

import com.fasterxml.jackson.databind.JsonNode;
import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.BusinessService;
import edu.demo.aftersales.service.business.LiveHandoffs;
import edu.demo.aftersales.service.business.MysqlTicketService;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/02
 * @Description 处理登录客户与坐席的接待请求，并在内部接口核对可信会话和保留期限。
 */
@RestController
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class HandoffController {
    private final LiveHandoffs store;
    private final BusinessService business;
    private final MysqlTicketService tickets;
    private final WebClient agent;
    private final Scheduler scheduler;
    private final edu.demo.aftersales.service.business.RefundReviews reviews;
    public HandoffController(LiveHandoffs store, BusinessService business, MysqlTicketService tickets,
            WebClient agentWebClient, Scheduler jdbcBlockingScheduler,
            edu.demo.aftersales.service.business.RefundReviews reviews) {
        this.reviews = reviews;
        this.store = store;
        this.tickets = tickets;
        this.business = business;
        this.agent = agentWebClient;
        this.scheduler = jdbcBlockingScheduler;
    }
    private <T> Mono<T> db(Callable<T> call) {
        return Mono.fromCallable(call).subscribeOn(scheduler);
    }

    /** 按钮与 Python 聊天入口共用线程锁。会话所有者与进行中的任务在申请落库前复核。 */
    @PostMapping("/api/handoffs")
    public Mono<JsonNode> request(@RequestBody Request request, ServerWebExchange exchange) {
        var scope = PortalAccessFilter.customer(exchange);
        if (request.request_id() == null || request.thread_id() == null)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        return agent.post()
                .uri("/agent/handoffs")
                .bodyValue(Map.of("thread_id", request.thread_id(), "request_id", request.request_id(), "user_id",
                        scope.userId(), "order_id", scope.orderId()))
                .retrieve()
                .onStatus(s -> s.isError(), r -> Mono.just(new ResponseStatusException(r.statusCode())))
                .bodyToMono(JsonNode.class);
    }
    /** 客户申请携带会话与稳定操作编号。 */
    public record Request(String thread_id, UUID request_id) {}
    @GetMapping("/api/handoffs/current")
    public Mono<Map<String, Object>> current(@RequestParam String thread_id, ServerWebExchange exchange) {
        return db(() -> store.current(PortalAccessFilter.customer(exchange).userId(), thread_id));
    }
    @GetMapping("/api/handoffs/queue")
    public Mono<List<Map<String, Object>>> queue(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return db(() -> store.queue(actor));
    }
    @GetMapping("/api/handoffs/{id}/events")
    public Mono<Map<String, Object>> events(@PathVariable UUID id, @RequestParam(defaultValue = "0") long after_seq,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return db(() -> store.page(actor, id.toString(), after_seq));
    }
    @GetMapping("/api/handoffs/{id}/context")
    public Mono<List<Map<String, Object>>> context(
            @PathVariable UUID id, @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return db(() -> store.context(actor, id.toString(), tickets))
                .flatMapMany(Flux::fromIterable)
                .concatMap(ticket
                        -> agent.get()
                                .uri(uri
                                        -> uri.path("/internal/portal/ticket-messages")
                                                .queryParam("thread", ticket.get("agent_thread_id"))
                                                .queryParam("customer", ticket.get("user_id"))
                                                .queryParam("ticket", ticket.get("ticket_id"))
                                                .build())
                                .retrieve()
                                .bodyToFlux(JsonNode.class)
                                .collectList()
                                .map(messages -> {
                                    Map<String, Object> details = new LinkedHashMap<>(ticket);
                                    details.remove("agent_thread_id");
                                    details.put("conversation", messages);
                                    return details;
                                }))
                .collectList()
                .flatMap(details -> db(() -> {
                    store.requireOperator(actor, id.toString());
                    return details;
                }));
    }
    @PostMapping("/api/handoffs/{id}/{action}")
    public Mono<Map<String, Object>> transition(@PathVariable UUID id, @PathVariable String action,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return db(() -> store.transition(actor, id.toString(), action, business));
    }
    @PostMapping("/internal/handoffs/button")
    public Mono<Map<String, Object>> button(@RequestParam String customer, @RequestParam String thread,
            @RequestParam String orderId, @RequestParam UUID requestId) {
        return db(() -> store.button(customer, orderId, thread, requestId, business));
    }
    @GetMapping("/internal/handoffs/current")
    public Mono<Map<String, Object>> internalCurrent(@RequestParam String customer, @RequestParam String thread) {
        return db(() -> store.current(customer, thread));
    }
    @GetMapping("/internal/handoffs/history")
    public Mono<List<Map<String, Object>>> history(
            @RequestParam String customer, @RequestParam String thread, @RequestParam long after) {
        return db(() -> store.history(customer, thread, after));
    }
    @GetMapping("/internal/handoffs/protected")
    public Mono<Boolean> retained(@RequestParam String customer, @RequestParam String thread) {
        return db(() -> store.protectedThread(customer, thread) || reviews.protects(customer, thread));
    }
    @GetMapping("/internal/handoffs/refund-history")
    public Mono<List<Map<String, Object>>> refundHistory(@RequestParam String customer, @RequestParam String thread,
                                                         @RequestParam long after) {
        return db(() -> reviews.publicHistory(customer, thread, after));
    }
    @DeleteMapping("/internal/handoffs/history")
    public Mono<Void> purge(@RequestParam String customer, @RequestParam String thread) {
        return db(() -> {
            if (reviews.protects(customer, thread)) throw new ResponseStatusException(HttpStatus.CONFLICT);
            store.purge(customer, thread);
            return true;
        }).then();
    }
}
