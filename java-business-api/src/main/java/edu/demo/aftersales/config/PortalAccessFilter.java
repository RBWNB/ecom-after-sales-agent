package edu.demo.aftersales.config;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.stream.Collectors;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.portal.PortalAccounts;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpCookie;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.server.PathContainer.PathSegment;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import org.springframework.web.server.WebFilter;
import org.springframework.web.server.WebFilterChain;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 校验 WebFlux 请求的会话、角色和服务凭据，并在 JDBC 线程读取可信业务身份。
 */
@Component
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class PortalAccessFilter implements WebFilter {
    public static final String INTERNAL_HEADER = "X-After-Sales-Internal";
    public static final String ORDER_HEADER = "X-After-Sales-Order";
    public static final String STOREFRONT = "portal.storefront";
    public static final String COOKIE = "after_sales_session";
    public static final String ACTOR = "portal.actor";
    public static final String CUSTOMER_SCOPE = "portal.customerScope";
    private static final CustomerScope DEMO = new CustomerScope("demo-user", "OD20261015001");
    private final PortalAccounts accounts;
    private final Scheduler scheduler;
    private final byte[] internalToken;

    public PortalAccessFilter(PortalAccounts accounts, Scheduler jdbcBlockingScheduler,
                              @Value("${after-sales.auth.internal-token}") String internalToken) {
        if (!internalToken.matches("[A-Za-z0-9._~-]{32,128}")) {
            throw new IllegalStateException("Sa-Token 模式须配置 32 至 128 位服务凭据");
        }
        this.accounts = accounts;
        this.scheduler = jdbcBlockingScheduler;
        this.internalToken = internalToken.getBytes(StandardCharsets.UTF_8);
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, WebFilterChain chain) {
        String path = exchange.getRequest().getPath().pathWithinApplication().elements().stream()
                .map(part -> part instanceof PathSegment segment ? segment.valueToMatch() : part.value())
                .collect(Collectors.joining());
        HttpMethod method = exchange.getRequest().getMethod();
        if (under(path, "/internal")) {
            String provided = exchange.getRequest().getHeaders().getFirst(INTERNAL_HEADER);
            return provided != null && MessageDigest.isEqual(internalToken, provided.getBytes(StandardCharsets.UTF_8))
                    ? chain.filter(exchange) : deny(exchange, HttpStatus.FORBIDDEN);
        }
        if (under(path, "/v3/api-docs") || under(path, "/swagger-ui") || path.equals("/swagger-ui.html")
                || under(path, "/webjars/swagger-ui")) {
            // OpenAPI 文档暴露全部路由结构，登录模式须校验会话后才放行，避免匿名枚举管理接口；演示模式无此过滤器。
            String docsToken = token(exchange);
            if (docsToken == null) {
                return deny(exchange, HttpStatus.UNAUTHORIZED);
            }
            return Mono.fromCallable(() -> accounts.authenticate(docsToken) != null ? HttpStatus.OK : HttpStatus.UNAUTHORIZED)
                    .subscribeOn(scheduler)
                    .flatMap(status -> status == HttpStatus.OK ? chain.filter(exchange) : deny(exchange, status));
        }
        if (!under(path, "/api")) {
            return chain.filter(exchange);
        }
        exchange.getResponse().getHeaders().set("X-Request-Id", exchange.getRequest().getId());
        exchange.getResponse().getHeaders().setCacheControl("no-store");
        if (HttpMethod.GET.equals(method) && "/api/auth/mode".equals(path)) {
            return chain.filter(exchange);
        }
        if (!HttpMethod.GET.equals(method) && !HttpMethod.HEAD.equals(method)
                && !"1".equals(exchange.getRequest().getHeaders().getFirst("X-After-Sales-Request"))) {
            return deny(exchange, HttpStatus.FORBIDDEN);
        }
        if (HttpMethod.POST.equals(method) && ("/api/auth/login".equals(path) || "/api/auth/logout".equals(path)
                || "/api/auth/captcha/generate".equals(path) || "/api/auth/captcha/check".equals(path))) {
            return chain.filter(exchange);
        }
        String token = token(exchange);
        if (token == null) {
            return deny(exchange, HttpStatus.UNAUTHORIZED);
        }
        return Mono.fromCallable(() -> {
            PortalAccount account = accounts.authenticate(token);
            if (account == null) {
                return HttpStatus.UNAUTHORIZED;
            }
            boolean shopMode = accounts.customerOrdersEnabled();
            if (shopMode && (under(path, "/api/faqs") || under(path, "/api/admin/knowledge"))) return HttpStatus.FORBIDDEN;
            if (!shopMode && (under(path, "/api/staff/shop-faqs") || under(path, "/api/staff/address-requests") || under(path, "/api/staff/products") || under(path, "/api/staff/knowledge"))) return HttpStatus.NOT_FOUND;
            if (!permitted(path, account.role())) {
                return HttpStatus.FORBIDDEN;
            }
            boolean catalog = PortalAccounts.CUSTOMER.equals(account.role()) && accounts.customerOrdersEnabled();
            if (under(path, "/api/customer") && !catalog) return HttpStatus.NOT_FOUND;
            if (catalog && under(path, "/api/agent") && !(under(path, "/api/agent/sessions")
                    || path.equals("/api/agent/chat") || path.equals("/api/agent/resume"))) {
                return HttpStatus.FORBIDDEN;
            }
            if (PortalAccounts.CUSTOMER.equals(account.role()) && (under(path, "/api/agent")
                    || under(path, "/api/handoffs") || under(path, "/api/refund-forms"))) {
                String order;
                if (catalog) {
                    String selected = exchange.getRequest().getHeaders().getFirst(ORDER_HEADER);
                    if (under(path, "/api/handoffs") && !"/api/handoffs".equals(path)) {
                        exchange.getAttributes().put(ACTOR, account);
                        exchange.getAttributes().put(CUSTOMER_SCOPE, new CustomerScope(account.customerId(), null));
                        return HttpStatus.OK;
                    }
                    if (selected == null || selected.isBlank() || selected.length() > 40) return HttpStatus.BAD_REQUEST;
                    order = accounts.ownedOrder(account.customerId(), selected);
                    exchange.getAttributes().put(STOREFRONT, true);
                } else {
                    order = accounts.firstOrder(account.customerId());
                }
                if (order == null) {
                    return HttpStatus.NOT_FOUND;
                }
                exchange.getAttributes().put(CUSTOMER_SCOPE, new CustomerScope(account.customerId(), order));
            }
            exchange.getAttributes().put(ACTOR, account);
            return HttpStatus.OK;
        }).subscribeOn(scheduler).flatMap(status ->
                status == HttpStatus.OK ? chain.filter(exchange) : deny(exchange, status));
    }

    public static String token(ServerWebExchange exchange) {
        HttpCookie cookie = exchange.getRequest().getCookies().getFirst(COOKIE);
        return cookie != null && cookie.getValue().matches("[A-Za-z0-9]{64}") ? cookie.getValue() : null;
    }

    public static CustomerScope customer(ServerWebExchange exchange) {
        return exchange.getAttributeOrDefault(CUSTOMER_SCOPE, DEMO);
    }

    private static boolean permitted(String path, String role) {
        if ("/api/auth/me".equals(path) || "/api/auth/me/avatar".equals(path)) {
            return true;
        }
        return switch (role) {
            case PortalAccounts.CUSTOMER -> under(path, "/api/customer") || under(path, "/api/agent") || under(path, "/api/handoffs")
                    || under(path, "/api/refund-forms");
            case PortalAccounts.AGENT -> under(path, "/api/tickets") || under(path, "/api/staff/refund-reviews")
                    || under(path, "/api/staff/knowledge") || under(path, "/api/staff/shop-faqs") || under(path, "/api/staff/address-requests") || under(path, "/api/staff/products") || under(path, "/api/staff/refund-forms")
                    || (under(path, "/api/handoffs") && !path.equals("/api/handoffs") && !path.equals("/api/handoffs/current"));
            case PortalAccounts.ADMIN -> under(path, "/api/admin") || under(path, "/api/faqs");
            default -> false;
        };
    }

    private static boolean under(String path, String prefix) {
        return path.equals(prefix) || path.startsWith(prefix + "/");
    }

    private static Mono<Void> deny(ServerWebExchange exchange, HttpStatus status) {
        exchange.getResponse().setStatusCode(status);
        return exchange.getResponse().setComplete();
    }

    /** 身份和订单均由 Java 选定，独立于请求体字段。 */
    public record CustomerScope(String userId, String orderId) {
    }
}
