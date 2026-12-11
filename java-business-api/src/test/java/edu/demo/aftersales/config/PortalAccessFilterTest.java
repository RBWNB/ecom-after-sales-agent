package edu.demo.aftersales.config;

import java.net.URI;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.portal.PortalAccounts;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpCookie;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import reactor.core.scheduler.Schedulers;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 用本地身份替身验证 WebFlux 角色矩阵、业务主体注入和内部凭据要求。
 */
class PortalAccessFilterTest {
    private static final String INTERNAL = "a".repeat(32);
    private static final String COOKIE = "a".repeat(64);
    private final PortalAccounts accounts = mock(PortalAccounts.class);
    private final PortalAccessFilter filter = new PortalAccessFilter(accounts, Schedulers.immediate(), INTERNAL);

    @Test
    void onlyAdministratorMayReadCrossCustomerHistory() {
        String path = "/api/admin/customers/customer-a/sessions";
        for (String role : new String[]{PortalAccounts.CUSTOMER, PortalAccounts.AGENT}) {
            when(accounts.authenticate(COOKIE)).thenReturn(actor(role));
            assertEquals(HttpStatus.FORBIDDEN, run(request(HttpMethod.GET, path)).getResponse().getStatusCode());
        }
        when(accounts.authenticate(COOKIE)).thenReturn(actor(PortalAccounts.ADMIN));
        assertNull(run(request(HttpMethod.GET, path)).getResponse().getStatusCode());
    }

    @Test
    void customerProxyUsesOnlyTheVerifiedAccountAndOrder() {
        when(accounts.authenticate(COOKIE)).thenReturn(actor(PortalAccounts.CUSTOMER));
        when(accounts.firstOrder("customer-a")).thenReturn("OD-A");
        var exchange = run(request(HttpMethod.GET, "/api/agent/sessions?user_id=untrusted&order_id=untrusted"));
        assertEquals(new PortalAccessFilter.CustomerScope("customer-a", "OD-A"), PortalAccessFilter.customer(exchange));
        assertEquals(HttpStatus.FORBIDDEN,
                run(request(HttpMethod.POST, "/api/agent/resume")).getResponse().getStatusCode());
    }

    @Test
    void storePortalRequiresAnOwnedOrderForResume() {
        when(accounts.authenticate(COOKIE)).thenReturn(actor(PortalAccounts.CUSTOMER));
        when(accounts.customerOrdersEnabled()).thenReturn(true);
        when(accounts.ownedOrder("customer-a", "second")).thenReturn("second");
        assertEquals(HttpStatus.BAD_REQUEST, run(request(HttpMethod.GET, "/api/agent/sessions")).getResponse().getStatusCode());
        assertEquals(HttpStatus.NOT_FOUND, run(request(HttpMethod.GET, "/api/agent/sessions")
                .header(PortalAccessFilter.ORDER_HEADER, "foreign")).getResponse().getStatusCode());
        var accepted = run(request(HttpMethod.GET, "/api/agent/sessions").header(PortalAccessFilter.ORDER_HEADER, "second"));
        assertEquals(new PortalAccessFilter.CustomerScope("customer-a", "second"), PortalAccessFilter.customer(accepted));
        assertNull(run(request(HttpMethod.POST, "/api/agent/resume")
                .header("X-After-Sales-Request", "1").header(PortalAccessFilter.ORDER_HEADER, "second"))
                .getResponse().getStatusCode());
    }

    @Test
    void knowledgeImportIsAdministratorOnly() {
        for (String role : new String[]{PortalAccounts.CUSTOMER, PortalAccounts.AGENT}) {
            when(accounts.authenticate(COOKIE)).thenReturn(actor(role));
            assertEquals(HttpStatus.FORBIDDEN, run(request(HttpMethod.GET, "/api/admin/knowledge/documents")).getResponse().getStatusCode());
        }
        when(accounts.authenticate(COOKIE)).thenReturn(actor(PortalAccounts.ADMIN));
        assertNull(run(request(HttpMethod.GET, "/api/admin/knowledge/documents")).getResponse().getStatusCode());
    }

    @Test
    void captchaEndpointsArePublicButRequireRequestHeader() {
        assertEquals(HttpStatus.FORBIDDEN,
                run(request(HttpMethod.POST, "/api/auth/captcha/generate")).getResponse().getStatusCode());
        assertNull(run(request(HttpMethod.POST, "/api/auth/captcha/generate")
                .header("X-After-Sales-Request", "1")).getResponse().getStatusCode());
        assertEquals(HttpStatus.FORBIDDEN,
                run(request(HttpMethod.POST, "/api/auth/captcha/check")).getResponse().getStatusCode());
        assertNull(run(request(HttpMethod.POST, "/api/auth/captcha/check")
                .header("X-After-Sales-Request", "1")).getResponse().getStatusCode());
    }

    @Test
    void ownAvatarNeedsLoginAndWriteHeader() {
        String path = "/api/auth/me/avatar";
        assertEquals(HttpStatus.UNAUTHORIZED, run(MockServerHttpRequest.get(path)).getResponse().getStatusCode());
        for (String role : new String[]{PortalAccounts.CUSTOMER, PortalAccounts.AGENT}) {
            when(accounts.authenticate(COOKIE)).thenReturn(actor(role));
            assertEquals(HttpStatus.FORBIDDEN, run(request(HttpMethod.PUT, path)).getResponse().getStatusCode());
            var exchange = run(request(HttpMethod.PUT, path).header("X-After-Sales-Request", "1"));
            assertNull(exchange.getResponse().getStatusCode());
            assertEquals(actor(role), exchange.getAttribute(PortalAccessFilter.ACTOR));
            assertEquals(HttpStatus.FORBIDDEN, run(request(HttpMethod.GET, path + "/other")).getResponse().getStatusCode());
        }
    }

    @Test
    void openApiDocsRequireASessionInPortalMode() {
        for (String path : new String[]{"/v3/api-docs", "/v3/api-docs/swagger-config", "/swagger-ui.html",
                "/swagger-ui/index.html", "/webjars/swagger-ui/index.html"}) {
            assertEquals(HttpStatus.UNAUTHORIZED, run(MockServerHttpRequest.get(path)).getResponse().getStatusCode());
        }
        when(accounts.authenticate(COOKIE)).thenReturn(actor(PortalAccounts.CUSTOMER));
        for (String path : new String[]{"/v3/api-docs", "/swagger-ui.html", "/swagger-ui/index.html"}) {
            assertNull(run(request(HttpMethod.GET, path)).getResponse().getStatusCode());
        }
    }

    @Test
    void businessToolsRequireAServerCredential() {
        var unauthorized = MockServerHttpRequest.get("/internal/tools/fixture");
        assertEquals(HttpStatus.FORBIDDEN, run(unauthorized).getResponse().getStatusCode());
        var authorized = MockServerHttpRequest.get("/internal/tools/fixture")
                .header(PortalAccessFilter.INTERNAL_HEADER, INTERNAL);
        assertNull(run(authorized).getResponse().getStatusCode());
    }

    private static PortalAccount actor(String role) {
        return new PortalAccount("account-a", "actor", "测试账号", role, "customer-a", true, "generation-a");
    }

    private static MockServerHttpRequest.BaseBuilder<?> request(HttpMethod method, String path) {
        return MockServerHttpRequest.method(method, URI.create(path))
                .cookie(new HttpCookie(PortalAccessFilter.COOKIE, COOKIE));
    }

    private MockServerWebExchange run(MockServerHttpRequest.BaseBuilder<?> request) {
        MockServerWebExchange exchange = MockServerWebExchange.from(request);
        filter.filter(exchange, forwarded -> forwarded.getResponse().setComplete()).block();
        return exchange;
    }
}
