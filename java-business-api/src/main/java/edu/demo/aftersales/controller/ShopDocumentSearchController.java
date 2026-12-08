package edu.demo.aftersales.controller;

import com.fasterxml.jackson.databind.JsonNode;
import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.knowledge.KnowledgeScopes;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/07
 * @Description 核验当前买家的订单后转发只读文档检索，由内部服务复核来源归属。
 */
@RestController
@ConditionalOnProperty(name={"knowledge.enabled","knowledge.search.enabled","after-sales.customer-orders.enabled"},havingValue="true")
public class ShopDocumentSearchController {
    private final KnowledgeScopes scopes;
    private final WebClient agent;
    private final Scheduler scheduler;

    public ShopDocumentSearchController(KnowledgeScopes scopes, WebClient agentWebClient, Scheduler jdbcBlockingScheduler) {
        this.scopes=scopes; this.agent=agentWebClient; this.scheduler=jdbcBlockingScheduler;
    }
    public record Query(@NotBlank @Size(max=2000) String message) {}

    @PostMapping("/api/customer/orders/{order}/documents/search")
    public Mono<JsonNode> search(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                 @PathVariable String order,@Valid @RequestBody Query query) {
        return Mono.fromCallable(()->scopes.orderScope(actor.customerId(),order)).subscribeOn(scheduler)
                .flatMap(scope->agent.post().uri("/internal/storefront/documents/search")
                        .bodyValue(Map.of("user_id",actor.customerId(),"order_id",order,"message",query.message()))
                        .retrieve().bodyToMono(JsonNode.class));
    }
}
