package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.ShopProducts;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import java.util.List;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/09
 * @Description 提供本店商品与上下架操作，并将 JDBC 调度至工作线程。
 */
@RestController
@RequestMapping("/api/staff/products")
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class ShopProductController {
    private final ShopProducts products;
    private final Scheduler scheduler;

    public ShopProductController(ShopProducts products, Scheduler jdbcBlockingScheduler) {
        this.products = products;
        this.scheduler = jdbcBlockingScheduler;
    }

    /** 提交目标上架状态和坐席看到的商品版本。 */
    public record Listing(@NotNull Boolean listed, @NotNull @Positive Integer version) {}

    @GetMapping
    public Mono<List<Map<String,Object>>> list(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> products.list(actor.id())).subscribeOn(scheduler);
    }

    @PatchMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> setListing(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                 @PathVariable String id, @Valid @RequestBody Listing change) {
        return Mono.<Void>fromRunnable(() -> products.setListing(actor.id(),id,change.listed(),change.version()))
                .subscribeOn(scheduler);
    }
}
