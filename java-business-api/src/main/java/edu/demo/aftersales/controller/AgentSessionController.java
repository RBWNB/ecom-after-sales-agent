package edu.demo.aftersales.controller;

import java.util.Map;
import java.util.Optional;

import edu.demo.aftersales.config.PortalAccessFilter;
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
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Flux;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 代理客户会话创建、目录和历史查询，使用 Java 核定的身份与所属订单。
 */
@RestController
@RequestMapping("/api/agent/sessions")
public class AgentSessionController {
    private final WebClient agentClient;

    public AgentSessionController(WebClient agentWebClient) {
        this.agentClient = agentWebClient;
    }

    @PostMapping
    public Flux<DataBuffer> create(ServerWebExchange exchange) {
        var customer = PortalAccessFilter.customer(exchange);
        // 刷新与普通进入继续复用本单会话，仅显式新对话使用既有创建接口。
        boolean fresh = "true".equals(exchange.getRequest().getQueryParams().getFirst("fresh"));
        String path = !fresh && Boolean.TRUE.equals(exchange.getAttribute(PortalAccessFilter.STOREFRONT))
                ? "/internal/storefront/open" : "/agent/sessions";
        return proxy(agentClient.post().uri(path)
                .contentType(MediaType.APPLICATION_JSON)
                .bodyValue(Map.of("user_id", customer.userId(), "order_id", customer.orderId())), exchange.getResponse());
    }

    @GetMapping
    public Flux<DataBuffer> list(
            @RequestParam(required = false) String cursor,
            @RequestParam(required = false) Integer limit,
            ServerWebExchange exchange) {
        var customer = PortalAccessFilter.customer(exchange);
        return proxy(agentClient.get().uri(uri -> uri.path("/agent/sessions")
                .queryParam("user_id", customer.userId()).queryParam("order_id", customer.orderId())
                .queryParamIfPresent("cursor", Optional.ofNullable(cursor))
                .queryParamIfPresent("limit", Optional.ofNullable(limit)).build()), exchange.getResponse());
    }

    @GetMapping("/{threadId}")
    public Flux<DataBuffer> detail(
            @PathVariable String threadId,
            @RequestParam(name = "after_sequence", required = false) Long afterSequence,
            @RequestParam(required = false) Integer limit,
            ServerWebExchange exchange) {
        var customer = PortalAccessFilter.customer(exchange);
        return proxy(agentClient.get().uri(uri -> uri.path("/agent/sessions/{threadId}")
                .queryParam("user_id", customer.userId()).queryParam("order_id", customer.orderId())
                .queryParamIfPresent("after_sequence", Optional.ofNullable(afterSequence))
                .queryParamIfPresent("limit", Optional.ofNullable(limit)).build(threadId)), exchange.getResponse());
    }

    private Flux<DataBuffer> proxy(WebClient.RequestHeadersSpec<?> request, ServerHttpResponse proxyResponse) {
        return request.accept(MediaType.APPLICATION_JSON).exchangeToFlux(response -> {
            proxyResponse.setStatusCode(response.statusCode());
            proxyResponse.getHeaders().setContentType(
                    response.headers().contentType().orElse(MediaType.APPLICATION_JSON));
            proxyResponse.getHeaders().setCacheControl("no-store");
            return response.bodyToFlux(DataBuffer.class);
        });
    }
}
