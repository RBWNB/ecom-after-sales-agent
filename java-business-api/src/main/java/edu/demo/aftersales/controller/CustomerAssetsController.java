package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.CustomerAssets;
import edu.demo.aftersales.service.business.AddressBook;
import edu.demo.aftersales.service.business.CustomerCases;
import jakarta.validation.Valid;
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

@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerAssetsController {
    private final CustomerAssets assets;
    private final CustomerCases cases;
    private final AddressBook book;
    private final Scheduler scheduler;

    public CustomerAssetsController(CustomerAssets assets, AddressBook book, CustomerCases cases, Scheduler jdbcBlockingScheduler) {
        this.assets = assets;
        this.book = book;
        this.cases = cases;
        this.scheduler = jdbcBlockingScheduler;
    }

    @PostMapping("/api/customer/assets/cases/{id}")
    public Mono<java.util.Map<String,Object>> submit(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String id,@Valid @RequestBody CustomerCases.Action input) {
        return Mono.fromCallable(() -> cases.submit(actor,id,input)).subscribeOn(scheduler);
    }

    @GetMapping({"/api/customer/assets/evidence/{kind:ticket|refund}/{id}","/api/tickets/evidence/{kind:ticket|refund}/{id}"})
    public Mono<java.util.List<java.util.Map<String,Object>>> evidence(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String kind,@PathVariable String id) {
        return Mono.fromCallable(() -> cases.evidence(actor,kind,id)).subscribeOn(scheduler);
    }

    @GetMapping("/api/customer/assets")
    public Mono<java.util.Map<String,Object>> list(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> assets.list(actor.customerId())).subscribeOn(scheduler);
    }

    @PostMapping("/api/customer/assets/addresses")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> save(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                           @Valid @RequestBody AddressBook.Entry entry) {
        return Mono.<Void>fromRunnable(() -> book.save(actor.customerId(),entry)).subscribeOn(scheduler);
    }

    @PostMapping("/api/customer/assets/addresses/{id}/{revision}/{action:default|delete}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> change(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                             @PathVariable long id, @PathVariable int revision, @PathVariable String action) {
        return Mono.<Void>fromRunnable(() -> book.change(actor.customerId(),id,revision,action.equals("delete")))
                .subscribeOn(scheduler);
    }

    @PostMapping("/api/customer/assets/addresses/{route}/{stop}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> savePoint(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                @PathVariable String route, @PathVariable int stop) {
        return Mono.<Void>fromRunnable(() -> assets.savePoint(actor.customerId(),route,stop)).subscribeOn(scheduler);
    }

    @PostMapping("/api/customer/assets/{order}/{kind:invoice|coupon}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> issue(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                            @PathVariable String order, @PathVariable String kind) {
        return Mono.<Void>fromRunnable(() -> assets.issue(actor.customerId(),order,kind)).subscribeOn(scheduler);
    }
}
