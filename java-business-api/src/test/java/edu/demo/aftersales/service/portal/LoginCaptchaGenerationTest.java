package edu.demo.aftersales.service.portal;

import cloud.tianai.captcha.application.ImageCaptchaApplication;
import cloud.tianai.captcha.application.ImageCaptchaProperties;
import cloud.tianai.captcha.application.TACBuilder;
import cloud.tianai.captcha.application.vo.ImageCaptchaVO;
import cloud.tianai.captcha.cache.impl.LocalCacheStore;
import cloud.tianai.captcha.common.constant.CaptchaTypeConstant;
import cloud.tianai.captcha.resource.common.model.dto.Resource;
import cloud.tianai.captcha.common.response.ApiResponse;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 直接使用 tianai core 生成一次真实滑块图，验证默认资源、AWT 和响应结构可用。
 */
class LoginCaptchaGenerationTest {

    @Test
    void generatesSliderWithDefaultResources() throws Exception {
        ImageCaptchaProperties properties = new ImageCaptchaProperties();
        properties.setPrefix("challenge");
        properties.getExpire().put(CaptchaTypeConstant.SLIDER, 120000L);
        try (ImageCaptchaApplication application = TACBuilder.builder()
                     .setCacheStore(new LocalCacheStore())
                     .addDefaultTemplate()
                     .addResource(CaptchaTypeConstant.SLIDER, new Resource("classpath", "META-INF/cut-image/resource/1.jpg"))
                     .setProp(properties)
                     .build()) {
            ApiResponse<ImageCaptchaVO> response = application.generateCaptcha(CaptchaTypeConstant.SLIDER);

            assertEquals(200, response.getCode());
            assertEquals(CaptchaTypeConstant.SLIDER, response.getData().getType());
            assertTrue(response.getData().getBackgroundImage().startsWith("data:image"));
            assertTrue(response.getData().getId() != null && !response.getData().getId().isBlank());
        }
    }
}
