package edu.demo.aftersales.controller;

import java.util.Map;
import java.util.Optional;

import org.springframework.http.MediaType;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.http.server.reactive.ServerHttpResponse;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Flux;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 代理会话创建、目录和历史查询，始终携带 Java 控制的演示身份。
 */
@RestController
@RequestMapping("/api/agent/sessions")
public class AgentSessionController {
    private static final String DEMO_USER_ID = "demo-user";
    private static final String DEMO_ORDER_ID = "OD20261015001";
    private final WebClient agentClient;

    public AgentSessionController(WebClient agentWebClient) {
        this.agentClient = agentWebClient;
    }

    @PostMapping
    public Flux<DataBuffer> create(ServerHttpResponse response) {
        return proxy(agentClient.post().uri("/agent/sessions")
                .contentType(MediaType.APPLICATION_JSON)
                .bodyValue(Map.of("user_id", DEMO_USER_ID, "order_id", DEMO_ORDER_ID)), response);
    }

    @GetMapping
    public Flux<DataBuffer> list(
            @RequestParam(required = false) String cursor,
            @RequestParam(required = false) Integer limit,
            ServerHttpResponse response) {
        return proxy(agentClient.get().uri(uri -> uri.path("/agent/sessions")
                .queryParam("user_id", DEMO_USER_ID).queryParam("order_id", DEMO_ORDER_ID)
                .queryParamIfPresent("cursor", Optional.ofNullable(cursor))
                .queryParamIfPresent("limit", Optional.ofNullable(limit)).build()), response);
    }

    @GetMapping("/{threadId}")
    public Flux<DataBuffer> detail(
            @PathVariable String threadId,
            @RequestParam(name = "after_sequence", required = false) Long afterSequence,
            @RequestParam(required = false) Integer limit,
            ServerHttpResponse response) {
        return proxy(agentClient.get().uri(uri -> uri.path("/agent/sessions/{threadId}")
                .queryParam("user_id", DEMO_USER_ID).queryParam("order_id", DEMO_ORDER_ID)
                .queryParamIfPresent("after_sequence", Optional.ofNullable(afterSequence))
                .queryParamIfPresent("limit", Optional.ofNullable(limit)).build(threadId)), response);
    }

    private Flux<DataBuffer> proxy(WebClient.RequestHeadersSpec<?> request, ServerHttpResponse proxyResponse) {
        return request.accept(MediaType.APPLICATION_JSON).exchangeToFlux(response -> {
            proxyResponse.setStatusCode(response.statusCode());
            proxyResponse.getHeaders().setContentType(
                    response.headers().contentType().orElse(MediaType.APPLICATION_JSON));
            proxyResponse.getHeaders().setCacheControl("no-cache");
            return response.bodyToFlux(DataBuffer.class);
        });
    }
}
