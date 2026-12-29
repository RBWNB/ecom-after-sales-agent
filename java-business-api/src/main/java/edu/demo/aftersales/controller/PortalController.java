package edu.demo.aftersales.controller;

import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.databind.JsonNode;
import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.portal.LoginCaptcha;
import edu.demo.aftersales.service.portal.PortalAccounts;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.ResponseCookie;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 提供账号登录、管理和跨用户会话只读接口；成功读取须先入库审计。
 */
@RestController
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class PortalController {
    private final PortalAccounts accounts;
    private final LoginCaptcha captcha;
    private final WebClient agent;
    private final Scheduler scheduler;
    @Value("${knowledge.enabled:false}")
    private boolean documentsEnabled;
    private final boolean secureCookie;
    private final long cookieTimeout;

    public PortalController(PortalAccounts accounts, LoginCaptcha captcha, WebClient agentWebClient, Scheduler jdbcBlockingScheduler,
                            @Value("${after-sales.auth.secure-cookie}") boolean secureCookie,
                            @Value("${sa-token.timeout}") long cookieTimeout) {
        this.accounts = accounts;
        this.captcha = captcha;
        this.agent = agentWebClient;
        this.scheduler = jdbcBlockingScheduler;
        this.secureCookie = secureCookie;
        this.cookieTimeout = cookieTimeout;
    }

    @PostMapping("/api/auth/login")
    public Mono<ResponseEntity<Void>> login(@Valid @RequestBody Login request, ServerWebExchange exchange) {
        return Mono.fromCallable(() -> {
            if (!captcha.consumeTicket(request.captchaTicket())) {
                throw new ResponseStatusException(HttpStatus.PRECONDITION_REQUIRED, "请先完成安全验证");
            }
            exchange.getResponse().addCookie(cookie(accounts.login(request.username(), request.password(), exchange), cookieTimeout));
            return ResponseEntity.noContent().<Void>build();
        }).subscribeOn(scheduler);
    }

    @PostMapping("/api/auth/logout")
    public Mono<ResponseEntity<Void>> logout(ServerWebExchange exchange) {
        return Mono.fromCallable(() -> {
            accounts.logout(PortalAccessFilter.token(exchange), exchange);
            exchange.getResponse().addCookie(cookie("", 0));
            return ResponseEntity.noContent().<Void>build();
        }).subscribeOn(scheduler);
    }

    @GetMapping("/api/auth/me")
    public Mono<Map<String, Object>> me(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> {
            Map<String, Object> profile = publicAccount(actor);
            if (PortalAccounts.AGENT.equals(actor.role())) profile.put("documents_enabled", documentsEnabled);
            if (accounts.customerOrdersEnabled() && accounts.portalMediaEnabled()) {
                profile.put("media_enabled", true);
                profile.put("avatar_id", accounts.avatar(actor.id()));
            }
            if (actor.customerId() != null) {
                profile.put("customer_orders_enabled", accounts.customerOrdersEnabled());
                profile.put("order_id", accounts.firstOrder(actor.customerId()));
            }
            return profile;
        }).subscribeOn(scheduler);
    }

    @GetMapping("/api/customer/orders")
    public Mono<List<Map<String, Object>>> orders(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> accounts.customerOrders(actor.customerId())).subscribeOn(scheduler);
    }

    @GetMapping("/api/customer/recent")
    public Mono<List<JsonNode>> recentOrders(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        var owned = Mono.fromCallable(() -> accounts.customerOrders(actor.customerId()).stream()
                .map(row -> row.get("order_id").toString()).collect(java.util.stream.Collectors.toSet()))
                .subscribeOn(scheduler);
        return owned.flatMap(ids -> agent.get().uri(uri -> uri.path("/internal/storefront/recent")
                .queryParam("user_id", actor.customerId()).build()).retrieve().bodyToFlux(JsonNode.class)
                .filter(item -> ids.contains(item.path("order_id").asText())).collectList());
    }

    @GetMapping("/api/admin/accounts")
    public Mono<Map<String, Object>> list(@RequestParam(defaultValue = "0") int offset) {
        if (offset < 0) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "分页位置无效");
        }
        return Mono.<Map<String, Object>>fromCallable(() -> {
            List<PortalAccount> rows = accounts.list(offset, 21);
            return Map.of("items", rows.stream().limit(20).map(this::publicAccount).toList(),
                    "has_more", rows.size() > 20);
        }).subscribeOn(scheduler);
    }

    @GetMapping("/api/admin/accounts/{id}/activity")
    public Mono<Map<String, Object>> activity(@PathVariable String id) {
        return Mono.fromCallable(() -> accounts.activity(id)).subscribeOn(scheduler);
    }

    @GetMapping("/api/admin/shops")
    public Mono<List<Map<String,Object>>> shops() {
        return Mono.fromCallable(accounts::shops).subscribeOn(scheduler);
    }

    @org.springframework.web.bind.annotation.ResponseStatus(HttpStatus.NO_CONTENT)
    @PatchMapping("/api/admin/accounts/{id}/shop")
    public Mono<Void> shop(@PathVariable String id, @Valid @RequestBody ShopAssignment request,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromRunnable(() -> accounts.assignShop(id, request.shop_id(), actor)).subscribeOn(scheduler).then();
    }

    /** 管理员选择一个已登记的店铺。 */
    public record ShopAssignment(@NotBlank @Size(max=40) String shop_id) {}

    @GetMapping("/api/admin/customers/unbound")
    public Mono<List<Map<String, Object>>> unboundCustomers() {
        return Mono.fromCallable(accounts::unboundCustomers).subscribeOn(scheduler);
    }

    @PostMapping("/api/admin/accounts")
    public Mono<ResponseEntity<Map<String, Object>>> create(@Valid @RequestBody AccountCreate request,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> ResponseEntity.status(HttpStatus.CREATED).body(publicAccount(accounts.create(
                request.username(), request.displayName(), request.password(), request.role(), request.customerId(), request.shop_id(), actor))))
                .subscribeOn(scheduler);
    }

    @PatchMapping("/api/admin/accounts/{id}")
    public Mono<ResponseEntity<Void>> setEnabled(@PathVariable String id, @Valid @RequestBody AccountStatus request,
            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> {
            accounts.setEnabled(id, request.enabled(), actor);
            return ResponseEntity.noContent().<Void>build();
        }).subscribeOn(scheduler);
    }

    @GetMapping("/api/admin/customers/{customerId}/sessions")
    public Mono<JsonNode> sessions(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                  @PathVariable String customerId, @RequestParam(required = false) String cursor) {
        var request = agent.get().uri(uri -> uri.path("/internal/admin/sessions").queryParam("user_id", customerId)
                .queryParamIfPresent("cursor", Optional.ofNullable(cursor)).build());
        return auditedHistory(actor, customerId, null, request);
    }

    @GetMapping("/api/admin/customers/{customerId}/sessions/{threadId}")
    public Mono<JsonNode> messages(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                  @PathVariable String customerId, @PathVariable String threadId,
                                  @RequestParam(name = "after_sequence", defaultValue = "0") long afterSequence) {
        var request = agent.get().uri(uri -> uri.path("/internal/admin/sessions/{threadId}")
                .queryParam("user_id", customerId).queryParam("after_sequence", afterSequence).build(threadId));
        return auditedHistory(actor, customerId, threadId, request);
    }

    private Mono<JsonNode> auditedHistory(PortalAccount actor, String customerId, String threadId,
                                          WebClient.RequestHeadersSpec<?> request) {
        return Mono.fromRunnable(() -> accounts.requireCustomer(customerId)).subscribeOn(scheduler)
                .then(request.retrieve().onStatus(HttpStatusCode::isError, response -> {
                    HttpStatusCode status = response.statusCode();
                    HttpStatus mapped = status.value() == 404 ? HttpStatus.NOT_FOUND
                            : status.value() == 400 || status.value() == 422 ? HttpStatus.BAD_REQUEST : HttpStatus.BAD_GATEWAY;
                    return Mono.just(new ResponseStatusException(mapped, "会话记录读取失败"));
                }).bodyToMono(JsonNode.class))
                .flatMap(result -> Mono.fromCallable(() -> {
                    accounts.recordHistoryRead(actor.id(), customerId, threadId);
                    return result;
                }).subscribeOn(scheduler));
    }

    private ResponseCookie cookie(String token, long seconds) {
        return ResponseCookie.from(PortalAccessFilter.COOKIE, token)
                .path("/api").httpOnly(true).sameSite("Strict").secure(secureCookie)
                .maxAge(Duration.ofSeconds(seconds)).build();
    }

    private Map<String, Object> publicAccount(PortalAccount account) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("id", account.id());
        result.put("username", account.username());
        result.put("display_name", account.displayName());
        result.put("role", account.role());
        result.put("customer_id", account.customerId());
        result.put("enabled", account.enabled());
        result.put("shop_mode", accounts.customerOrdersEnabled());
        if (accounts.customerOrdersEnabled() && "AGENT".equals(account.role()))
            result.put("shop_id", accounts.assignedShop(account.id()));
        return result;
    }

    public record Login(@NotBlank @Size(max = 64) String username, @NotBlank @Size(max = 128) String password,
                        @JsonProperty("captcha_ticket") @Size(max = 64) String captchaTicket) {
    }

    public record AccountCreate(@NotBlank @Size(max = 64) String username,
                                @JsonProperty("display_name") @NotBlank @Size(max = 120) String displayName,
                                @NotBlank @Size(min = 12, max = 128) String password,
                                @NotBlank @Size(max = 24) String role,
                                @JsonProperty("customer_id") @Size(max = 64) String customerId, @Size(max=40) String shop_id) {
    }

    public record AccountStatus(@NotNull Boolean enabled) {
    }
}
