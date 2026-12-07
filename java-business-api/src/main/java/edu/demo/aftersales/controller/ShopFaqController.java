package edu.demo.aftersales.controller;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.ShopFaqs;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/07
 * @Description 将分店问答维护和买家订单查询调度至 JDBC 工作线程。
 */
@RestController
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class ShopFaqController {
    private final ShopFaqs faqs;
    private final Scheduler scheduler;

    public ShopFaqController(ShopFaqs faqs, Scheduler jdbcBlockingScheduler) {
        this.faqs = faqs;
        this.scheduler = jdbcBlockingScheduler;
    }

    public record Edit(@NotNull @Min(0) Integer revision, @NotBlank @Size(max=200) String question,
                       @NotBlank @Size(max=6000) String answer) {}

    @GetMapping("/api/staff/shop-faqs/{shop}")
    public Mono<List<Map<String,Object>>> list(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                               @PathVariable String shop) {
        return Mono.fromCallable(() -> faqs.staff(actor.id(), shop)).subscribeOn(scheduler);
    }

    @PutMapping("/api/staff/shop-faqs/{shop}/{id}")
    @ResponseStatus(org.springframework.http.HttpStatus.NO_CONTENT)
    public Mono<Void> save(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String shop,
                           @PathVariable UUID id, @Valid @RequestBody Edit edit) {
        return Mono.<Void>fromRunnable(() -> faqs.save(actor.id(), shop, id, edit.revision(), edit.question(), edit.answer()))
                .subscribeOn(scheduler);
    }

    @DeleteMapping("/api/staff/shop-faqs/{shop}/{id}")
    @ResponseStatus(org.springframework.http.HttpStatus.NO_CONTENT)
    public Mono<Void> remove(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String shop,
                             @PathVariable UUID id, @RequestParam int revision) {
        return Mono.<Void>fromRunnable(() -> faqs.remove(actor.id(), shop, id, revision)).subscribeOn(scheduler);
    }

    @GetMapping("/api/customer/orders/{order}/faqs")
    public Mono<List<Map<String,Object>>> customer(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                                    @PathVariable String order) {
        return Mono.fromCallable(() -> faqs.customer(actor.customerId(), order)).subscribeOn(scheduler);
    }
}
