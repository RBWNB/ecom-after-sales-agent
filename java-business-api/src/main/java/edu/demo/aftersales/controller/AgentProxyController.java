package edu.demo.aftersales.controller;

import java.util.LinkedHashMap;
import java.util.Map;

import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.http.MediaType;
import org.springframework.http.server.reactive.ServerHttpResponse;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Flux;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 代理聊天与退款确认的 SSE 请求，并注入 Java 控制的演示用户和订单上下文。
 */
@RestController
@RequestMapping("/api/agent")
public class AgentProxyController {
    private static final String DEMO_USER_ID = "demo-user";
    private static final String DEMO_ORDER_ID = "OD20261015001";
    private final WebClient agentClient;

    public AgentProxyController(WebClient agentWebClient) {
        this.agentClient = agentWebClient;
    }

    @PostMapping(value = "/chat", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<DataBuffer> chat(@RequestBody Map<String, Object> request, ServerHttpResponse response) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("message", String.valueOf(request.getOrDefault("message", "")));
        payload.put("user_id", DEMO_USER_ID);
        payload.put("order_id", DEMO_ORDER_ID);
        if (request.get("thread_id") instanceof String threadId && !threadId.isBlank()) {
            payload.put("thread_id", threadId);
        }
        copyFields(request, payload, "question_id", "state_version");
        return stream("/agent/chat/stream", payload, response);
    }

    @PostMapping(value = "/resume", consumes = MediaType.APPLICATION_JSON_VALUE,
            produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<DataBuffer> resume(@RequestBody Map<String, Object> request, ServerHttpResponse response) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("thread_id", request.get("thread_id"));
        payload.put("action", request.get("action"));
        payload.put("user_id", DEMO_USER_ID);
        payload.put("order_id", DEMO_ORDER_ID);
        copyFields(request, payload, "approval_id", "state_version", "question_id");
        if (request.get("reason") instanceof String reason) payload.put("reason", reason);
        if (request.get("notes") instanceof String notes) payload.put("notes", notes);
        // The client cannot pass an amount or alter identity/order context.
        return stream("/agent/resume", payload, response);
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
                    proxyResponse.getHeaders().setCacheControl("no-cache");
                    return response.bodyToFlux(DataBuffer.class);
                });
    }
}
