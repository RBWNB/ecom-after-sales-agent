package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.DeliveryAddresses;
import edu.demo.aftersales.service.business.SimulatedShipping;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.List;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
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
    private final SimulatedShipping shipping;
    private final WebClient agent;

    public DeliveryAddressController(DeliveryAddresses addresses, Scheduler jdbcBlockingScheduler, WebClient agentWebClient, SimulatedShipping shipping) {
        this.shipping = shipping;
        this.addresses = addresses;
        this.scheduler = jdbcBlockingScheduler;
        this.agent = agentWebClient;
    }


    @PostMapping("/api/customer/orders/{order}/shipping/{action:receive|stall|resume}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> shipping(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                               @PathVariable String order, @PathVariable String action) {
        return Mono.<Void>fromRunnable(() -> shipping.act(actor.customerId(), order, action)).subscribeOn(scheduler);
    }

    /** 收货点申请绑定到已核验的订单会话。 */
    public record Apply(Integer stop, @Positive Long addressId, @Positive Integer addressRevision, @NotBlank @Size(max=80) String threadId) {}
    public record Review(@NotNull Boolean approve, @NotNull @Size(max=300) String reason) {}

    private Mono<Void> verifyThread(PortalAccount actor, String order, String thread) {
        if (thread == null || !thread.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}"))
            return Mono.error(new ResponseStatusException(HttpStatus.BAD_REQUEST));
        return agent.get().uri(uri -> uri.path("/internal/storefront/sessions/{thread}/scope")
                .queryParam("user_id", actor.customerId()).queryParam("order_id", order).build(thread))
                .retrieve().onStatus(status -> status.is4xxClientError(),
                        response -> Mono.just(new ResponseStatusException(HttpStatus.NOT_FOUND)))
                .toBodilessEntity().then();
    }

    @PostMapping("/api/customer/orders/{order}/shipment-card")
    public Mono<Map<String,Object>> showShipment(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                                 @PathVariable String order, @RequestParam String thread_id) {
        return verifyThread(actor,order,thread_id).then(Mono.fromCallable(
                () -> addresses.showShipment(actor.customerId(),order,thread_id)).subscribeOn(scheduler));
    }

    @GetMapping("/api/customer/orders/{order}/address")
    public Mono<Map<String,Object>> detail(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String order, @RequestParam(required=false) String thread_id) {
        var result = Mono.fromCallable(() -> addresses.customer(actor.customerId(),order,thread_id)).subscribeOn(scheduler);
        return thread_id == null ? result : verifyThread(actor,order,thread_id).then(result);
    }

    @PostMapping("/api/customer/orders/{order}/address")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> apply(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String order,
                            @Valid @RequestBody Apply input) {
        return verifyThread(actor,order,input.threadId()).then(Mono.<Void>fromRunnable(
                () -> addresses.apply(actor.customerId(),order,input.stop(),input.addressId(),input.addressRevision(),input.threadId())).subscribeOn(scheduler));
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
