package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.CustomerAssets;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/27
 * @Description 从会话取得顾客身份，将个人中心的完整数据库操作调度至 JDBC 线程。
 */
@RestController
@RequestMapping("/api/customer/assets")
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerAssetsController {
    private final CustomerAssets assets;
    private final Scheduler scheduler;

    public CustomerAssetsController(CustomerAssets assets, Scheduler jdbcBlockingScheduler) {
        this.assets = assets;
        this.scheduler = jdbcBlockingScheduler;
    }

    @GetMapping
    public Mono<java.util.Map<String,Object>> list(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> assets.list(actor.customerId())).subscribeOn(scheduler);
    }

    @PostMapping("/addresses/{route}/{stop}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> savePoint(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                @PathVariable String route, @PathVariable int stop) {
        return Mono.<Void>fromRunnable(() -> assets.savePoint(actor.customerId(),route,stop)).subscribeOn(scheduler);
    }

    @PostMapping("/{order}/{kind:invoice|coupon}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> issue(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                            @PathVariable String order, @PathVariable String kind) {
        return Mono.<Void>fromRunnable(() -> assets.issue(actor.customerId(),order,kind)).subscribeOn(scheduler);
    }
}
