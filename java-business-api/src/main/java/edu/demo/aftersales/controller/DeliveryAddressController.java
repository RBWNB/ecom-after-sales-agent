package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.DeliveryAddresses;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/08
 * @Description 将买家改址与本店坐席审核调度至 JDBC 工作线程。
 */
@RestController
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class DeliveryAddressController {
    private final DeliveryAddresses addresses;
    private final Scheduler scheduler;

    public DeliveryAddressController(DeliveryAddresses addresses, Scheduler jdbcBlockingScheduler) {
        this.addresses = addresses;
        this.scheduler = jdbcBlockingScheduler;
    }


    public record Apply(@NotNull Integer stop) {}
    public record Review(@NotNull Boolean approve, @NotNull @Size(max=300) String reason) {}

    @GetMapping("/api/customer/orders/{order}/address")
    public Mono<Map<String,Object>> detail(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String order) {
        return Mono.fromCallable(() -> addresses.customer(actor.customerId(),order)).subscribeOn(scheduler);
    }

    @PostMapping("/api/customer/orders/{order}/address")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> apply(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String order,
                            @Valid @RequestBody Apply input) {
        return Mono.<Void>fromRunnable(() -> addresses.apply(actor.customerId(),order,input.stop())).subscribeOn(scheduler);
    }

    @GetMapping("/api/staff/address-requests")
    public Mono<List<Map<String,Object>>> queue(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> addresses.queue(actor.id())).subscribeOn(scheduler);
    }

    @PostMapping("/api/staff/address-requests/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> review(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable long id,
                             @Valid @RequestBody Review input) {
        return Mono.<Void>fromRunnable(() -> addresses.review(actor.id(),id,input.approve(),input.reason())).subscribeOn(scheduler);
    }
}
