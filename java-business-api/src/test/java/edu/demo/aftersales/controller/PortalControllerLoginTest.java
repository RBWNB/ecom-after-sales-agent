package edu.demo.aftersales.controller;

import edu.demo.aftersales.service.portal.LoginCaptcha;
import edu.demo.aftersales.service.portal.PortalAccounts;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.scheduler.Schedulers;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 验证登录接口在验证码 ticket 缺失或无效时于密码校验之前拒绝请求。
 */
class PortalControllerLoginTest {
    private final PortalAccounts accounts = mock(PortalAccounts.class);
    private final LoginCaptcha captcha = mock(LoginCaptcha.class);
    private final PortalController controller = new PortalController(accounts, captcha, mock(WebClient.class),
            Schedulers.immediate(), false, 28800);

    @Test
    void rejectsLoginBeforeCredentialsWhenTicketIsMissing() {
        when(captcha.consumeTicket(null)).thenReturn(false);
        var exchange = MockServerWebExchange.from(MockServerHttpRequest.post("/api/auth/login").build());

        ResponseStatusException failure = assertThrows(ResponseStatusException.class,
                () -> controller.login(new PortalController.Login("actor", "secret", null), exchange).block());

        assertEquals(HttpStatus.PRECONDITION_REQUIRED, failure.getStatusCode());
        verify(captcha).consumeTicket(null);
        verifyNoInteractions(accounts);
    }
}
