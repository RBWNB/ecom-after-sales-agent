package edu.demo.aftersales.controller;

import java.util.Map;

import cloud.tianai.captcha.application.vo.ImageCaptchaVO;
import cloud.tianai.captcha.common.response.ApiResponse;
import cloud.tianai.captcha.validator.common.model.dto.ImageCaptchaTrack;
import edu.demo.aftersales.service.portal.LoginCaptcha;
import edu.demo.aftersales.service.portal.PortalAccounts;
import reactor.core.scheduler.Scheduler;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.reactive.WebFluxTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.reactive.server.WebTestClient;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.when;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 用 WebFlux 测试客户端验证两个匿名验证码端点的路由、JSON 契约和 ticket 透传。
 */
@WebFluxTest(controllers = LoginCaptchaController.class)
@TestPropertySource(properties = {
        "after-sales.auth.mode=sa-token",
        "after-sales.auth.captcha.enabled=true",
        "after-sales.auth.internal-token=0123456789abcdef0123456789abcdef",
})
class LoginCaptchaControllerTest {
    @Autowired
    private WebTestClient client;

    @MockBean
    private LoginCaptcha captcha;

    @MockBean
    private PortalAccounts accounts;

    @MockBean
    private Scheduler scheduler;

    @Test
    void generatesSliderPayload() {
        ImageCaptchaVO value = new ImageCaptchaVO();
        value.setId("challenge");
        value.setType("SLIDER");
        when(captcha.generate()).thenReturn(ApiResponse.ofSuccess(value));

        client.post().uri("/api/auth/captcha/generate")
                .header("X-After-Sales-Request", "1")
                .exchange()
                .expectStatus().isOk()
                .expectBody()
                .jsonPath("$.code").isEqualTo(200)
                .jsonPath("$.data.type").isEqualTo("SLIDER")
                .jsonPath("$.data.id").isEqualTo("challenge");
    }

    @Test
    void returnsOneTimeTicketFromCheck() {
        doReturn(ApiResponse.ofSuccess(Map.of("token", "123e4567-e89b-12d3-a456-426614174000")))
                .when(captcha).check(eq("challenge"), any(ImageCaptchaTrack.class));

        client.post().uri("/api/auth/captcha/check")
                .header("X-After-Sales-Request", "1")
                .bodyValue(Map.of("id", "challenge", "data", Map.of()))
                .exchange()
                .expectStatus().isOk()
                .expectBody()
                .jsonPath("$.code").isEqualTo(200)
                .jsonPath("$.data.token").isEqualTo("123e4567-e89b-12d3-a456-426614174000");
    }
}
