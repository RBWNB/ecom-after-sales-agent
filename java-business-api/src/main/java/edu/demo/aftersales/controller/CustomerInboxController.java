package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.CustomerInbox;
import edu.demo.aftersales.service.business.CustomerInbox.*;
import jakarta.validation.Valid;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/27
 * @Description 按登录身份读取智能客服摘要，远程请求完成后再调度整段收件箱事务。
 */
@RestController
@RequestMapping("/api/customer/inbox")
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerInboxController {
    private final CustomerInbox inbox;
    private final WebClient agent;
    private final Scheduler scheduler;

    public CustomerInboxController(CustomerInbox inbox, WebClient agentWebClient, Scheduler jdbcBlockingScheduler) {
        this.inbox = inbox;
        this.agent = agentWebClient;
        this.scheduler = jdbcBlockingScheduler;
    }

    @GetMapping
    public Mono<Inbox> list(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return load(actor.customerId(), null);
    }

    @PostMapping("/read")
    public Mono<Inbox> read(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                            @Valid @RequestBody Receipt receipt) {
        return load(actor.customerId(), receipt);
    }

    private Mono<Inbox> load(String customer, Receipt receipt) {
        return agent.get().uri(uri -> uri.path("/internal/storefront/inbox").queryParam("user_id", customer).build())
                .retrieve().bodyToFlux(Conversation.class).collectList()
                .flatMap(rows -> Mono.fromCallable(() -> inbox.load(customer, rows, receipt)).subscribeOn(scheduler));
    }
}
