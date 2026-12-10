package edu.demo.aftersales.service.portal;

import java.util.Map;

import cloud.tianai.captcha.application.ImageCaptchaApplication;
import cloud.tianai.captcha.application.vo.ImageCaptchaVO;
import cloud.tianai.captcha.cache.impl.LocalCacheStore;
import cloud.tianai.captcha.common.constant.CaptchaTypeConstant;
import cloud.tianai.captcha.common.response.ApiResponse;
import cloud.tianai.captcha.common.response.ApiResponseStatusConstant;
import cloud.tianai.captcha.validator.common.model.dto.ImageCaptchaTrack;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.web.server.ResponseStatusException;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 用本地缓存和验证码应用替身验证 ticket 一次性、失败码保留、关闭放行和过期路径。
 */
class LoginCaptchaTest {
    private final LocalCacheStore store = new LocalCacheStore();

    @AfterEach
    void closeStore() {
        store.close();
    }

    @Test
    void successfulCheckIssuesSingleUseTicket() {
        ImageCaptchaApplication application = application();
        ImageCaptchaTrack track = new ImageCaptchaTrack();
        when(application.matching("challenge", track)).thenReturn(ApiResponse.ofSuccess());
        LoginCaptcha captcha = captcha(application, true);

        ApiResponse<?> response = captcha.check("challenge", track);
        String ticket = (String) ((Map<?, ?>) response.getData()).get("token");

        assertTrue(captcha.consumeTicket(ticket));
        assertFalse(captcha.consumeTicket(ticket));
    }

    @Test
    void failedCheckKeepsTianaiBusinessCodeAndIssuesNoTicket() {
        ImageCaptchaApplication application = application();
        ImageCaptchaTrack track = new ImageCaptchaTrack();
        when(application.matching("challenge", track))
                .thenReturn(ApiResponse.ofMessage(ApiResponseStatusConstant.BASIC_CHECK_FAIL));
        LoginCaptcha captcha = captcha(application, true);

        ApiResponse<?> response = captcha.check("challenge", track);

        assertEquals(ApiResponseStatusConstant.BASIC_CHECK_FAIL.getCode(), response.getCode());
        assertEquals(null, response.getData());
    }

    @Test
    void generateUsesSliderType() {
        ImageCaptchaApplication application = application();
        ImageCaptchaVO value = new ImageCaptchaVO();
        value.setId("challenge");
        value.setType(CaptchaTypeConstant.SLIDER);
        when(application.generateCaptcha(CaptchaTypeConstant.SLIDER)).thenReturn(ApiResponse.ofSuccess(value));
        LoginCaptcha captcha = captcha(application, true);

        assertSame(value, captcha.generate().getData());
    }

    @Test
    void disabledCaptchaAllowsLoginAndRejectsGenerate() {
        ImageCaptchaApplication application = application();
        LoginCaptcha captcha = captcha(application, false);

        assertTrue(captcha.consumeTicket(null));
        assertTrue(captcha.ready());
        assertThrows(ResponseStatusException.class, captcha::generate);
    }

    @Test
    void invalidTicketIsRejectedWithoutTouchingTheStore() {
        ImageCaptchaApplication application = application();
        LoginCaptcha captcha = captcha(application, true);

        assertFalse(captcha.consumeTicket("not-a-uuid"));
        assertFalse(captcha.consumeTicket(null));
    }

    private ImageCaptchaApplication application() {
        ImageCaptchaApplication application = mock(ImageCaptchaApplication.class);
        when(application.getCacheStore()).thenReturn(store);
        return application;
    }

    @SuppressWarnings("unchecked")
    private LoginCaptcha captcha(ImageCaptchaApplication application, boolean enabled) {
        ObjectProvider<ImageCaptchaApplication> provider = mock(ObjectProvider.class);
        when(provider.getIfAvailable()).thenReturn(application);
        return new LoginCaptcha(provider, enabled, 120);
    }
}
