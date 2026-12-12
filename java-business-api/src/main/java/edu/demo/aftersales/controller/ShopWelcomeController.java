package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.ShopWelcome;
import java.util.Map;
import org.springframework.context.annotation.Profile;
import org.springframework.boot.autoconfigure.condition.ConditionalOnExpression;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/12
 * @Description 内部生成任务只提交候选编号，客户按本人订单读取已核验的店铺导览。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnExpression("'${after-sales.auth.mode:demo}' == 'sa-token' && ${after-sales.customer-orders.enabled:false}")
public class ShopWelcomeController {
    private final ShopWelcome welcome;
    private final Scheduler scheduler;

    public ShopWelcomeController(ShopWelcome welcome, Scheduler jdbcBlockingScheduler) {
        this.welcome = welcome;
        this.scheduler = jdbcBlockingScheduler;
    }

    @GetMapping("/api/customer/orders/{order}/welcome")
    public Mono<Map<String,Object>> customer(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                             @PathVariable String order) {
        return Mono.fromCallable(() -> welcome.customer(actor.customerId(), order)).subscribeOn(scheduler);
    }

    @GetMapping("/internal/storefront/welcome/{shop}")
    public Mono<ShopWelcome.Sources> sources(@PathVariable String shop) {
        return Mono.fromCallable(() -> welcome.sources(shop)).subscribeOn(scheduler);
    }

    @PostMapping("/internal/storefront/welcome/{shop}")
    public Mono<Void> publish(@PathVariable String shop, @RequestBody ShopWelcome.Selection selection) {
        return Mono.<Void>fromRunnable(() -> welcome.publish(shop, selection)).subscribeOn(scheduler);
    }
}
