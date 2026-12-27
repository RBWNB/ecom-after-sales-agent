package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.CustomerCart;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/13
 * @Description 仅使用登录顾客身份访问商城、购物车和模拟结算，数据库工作在 JDBC 调度器执行。
 */
@RestController
@RequestMapping("/api/customer/cart")
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerCartController {
    private final CustomerCart cart;
    private final Scheduler scheduler;

    public CustomerCartController(CustomerCart cart, Scheduler jdbcBlockingScheduler) {
        this.cart = cart;
        this.scheduler = jdbcBlockingScheduler;
    }

    @GetMapping
    public Mono<Map<String, Object>> read(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> cart.read(actor.customerId())).subscribeOn(scheduler);
    }

    public record Change(@NotNull Long revision, @NotBlank @Size(max=36) String product,
                         @NotNull @Min(0) @Max(99) Integer quantity) {}

    @PostMapping
    public Mono<Map<String, Object>> change(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                             @Valid @RequestBody Change body) {
        return Mono.fromCallable(() -> cart.change(actor.customerId(), body.revision(), body.product(),
                body.quantity())).subscribeOn(scheduler);
    }

    public record Checkout(@NotNull Long revision,
                           @NotEmpty Map<@NotBlank @Size(max=36) String, @NotNull Integer> versions,
                           @Positive Long addressId, @Positive Integer addressRevision, @Size(min=36,max=36) String coupon) {}

    @PostMapping("/checkout")
    public Mono<Map<String, Object>> checkout(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                               @Valid @RequestBody Checkout body) {
        return Mono.fromCallable(() -> cart.checkout(actor.customerId(), body.revision(), body.versions(),
                body.addressId(),body.addressRevision(),body.coupon()))
                .subscribeOn(scheduler);
    }
}
