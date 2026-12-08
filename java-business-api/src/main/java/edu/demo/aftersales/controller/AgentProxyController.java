package edu.demo.aftersales.controller;

import org.springframework.beans.factory.annotation.Autowired;
import edu.demo.aftersales.service.business.LiveHandoffs;
import edu.demo.aftersales.service.telemetry.AgentRunLogs;
import reactor.core.scheduler.Scheduler;
import reactor.core.publisher.Mono;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;
import java.util.LinkedHashMap;
import java.util.Map;

import edu.demo.aftersales.config.PortalAccessFilter;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.http.MediaType;
import org.springframework.http.server.reactive.ServerHttpResponse;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Flux;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 代理聊天与退款确认的 SSE 请求，并注入 Java 核定的客户和订单上下文。
 */
@RestController
@RequestMapping("/api/agent")
public class AgentProxyController {
    private final WebClient agentClient;

    private LiveHandoffs handoffs;
    private AgentRunLogs runs;
    private Scheduler jdbcBlockingScheduler;

    @Autowired(required = false)
    void enableHandoffs(LiveHandoffs handoffs, Scheduler jdbcBlockingScheduler, AgentRunLogs runs) {
        this.handoffs = handoffs;
        this.runs = runs;
        this.jdbcBlockingScheduler = jdbcBlockingScheduler;
    }

    public AgentProxyController(WebClient agentWebClient) {
        this.agentClient = agentWebClient;
    }

    @PostMapping(value = "/chat", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<DataBuffer> chat(@RequestBody Map<String, Object> request, ServerWebExchange exchange) {
        var customer = PortalAccessFilter.customer(exchange);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("message", String.valueOf(request.getOrDefault("message", "")));
        payload.put("user_id", customer.userId());
        payload.put("order_id", customer.orderId());
        if (request.get("thread_id") instanceof String threadId && !threadId.isBlank()) {
            payload.put("thread_id", threadId);
        }
        if (Boolean.TRUE.equals(exchange.getAttribute(PortalAccessFilter.STOREFRONT))) {
            if (!payload.containsKey("thread_id")) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
            payload.put("storefront_chat", true);
        }
        copyFields(request, payload, "question_id", "state_version");
        if (handoffs != null && payload.get("thread_id") instanceof String thread) {
            return Mono.fromCallable(() -> handoffs.current(customer.userId(), thread))
                    .subscribeOn(jdbcBlockingScheduler).flatMapMany(active -> {
                        if (!active.isEmpty()) throw new ResponseStatusException(
                                HttpStatus.CONFLICT, "当前会话正在人工接待");
                        return tracked("/agent/chat/stream", payload, exchange, request.get("question_id") == null ? "CHAT" : "FOLLOW_UP");
                    });
        }
        return tracked("/agent/chat/stream", payload, exchange, request.get("question_id") == null ? "CHAT" : "FOLLOW_UP");
    }

    @PostMapping(value = "/resume", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<DataBuffer> resume(@RequestBody Map<String, Object> request, ServerWebExchange exchange) {
        var customer = PortalAccessFilter.customer(exchange);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("thread_id", request.get("thread_id"));
        payload.put("action", request.get("action"));
        payload.put("user_id", customer.userId());
        payload.put("order_id", customer.orderId());
        if (Boolean.TRUE.equals(exchange.getAttribute(PortalAccessFilter.STOREFRONT))) payload.put("storefront_resume", true);
        copyFields(request, payload, "approval_id", "state_version", "question_id");
        if (request.get("reason") instanceof String reason) payload.put("reason", reason);
        if (request.get("notes") instanceof String notes) payload.put("notes", notes);
        // The client cannot pass an amount or alter identity/order context.
        return tracked("/agent/resume", payload, exchange,
                "cancel".equals(request.get("action")) ? "CANCEL" : "CONFIRM");
    }

    private Flux<DataBuffer> tracked(String path, Map<String, Object> payload, ServerWebExchange exchange, String kind) {
        if (runs == null) return stream(path, payload, exchange.getResponse());
        return runs.track(exchange, payload, kind, () -> stream(path, payload, exchange.getResponse()));
    }

    private static void copyFields(Map<String, Object> request, Map<String, Object> payload, String... names) {
        for (String name : names) {
            if (request.containsKey(name)) payload.put(name, request.get(name));
        }
    }

    private Flux<DataBuffer> stream(String path, Map<String, Object> payload, ServerHttpResponse proxyResponse) {
        return agentClient.post()
                .uri(path)
                .contentType(MediaType.APPLICATION_JSON)
                .accept(MediaType.TEXT_EVENT_STREAM)
                .bodyValue(payload)
                .exchangeToFlux(response -> {
                    proxyResponse.setStatusCode(response.statusCode());
                    response.headers().contentType().ifPresent(proxyResponse.getHeaders()::setContentType);
                    proxyResponse.getHeaders().setCacheControl("no-store");
                    return response.bodyToFlux(DataBuffer.class);
                });
    }
}
