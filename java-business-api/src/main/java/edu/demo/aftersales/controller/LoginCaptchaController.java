package edu.demo.aftersales.controller;

import cloud.tianai.captcha.application.vo.ImageCaptchaVO;
import cloud.tianai.captcha.common.response.ApiResponse;
import cloud.tianai.captcha.validator.common.model.dto.ImageCaptchaTrack;
import edu.demo.aftersales.service.portal.LoginCaptcha;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import org.springframework.boot.autoconfigure.condition.ConditionalOnExpression;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 提供登录前的滑块生成与校验接口；只返回公开验证码数据，不暴露校验答案。
 */
@RestController
@ConditionalOnExpression("'${after-sales.auth.mode:demo}' == 'sa-token' and ${after-sales.auth.captcha.enabled:true}")
public class LoginCaptchaController {
    private final LoginCaptcha captcha;

    public LoginCaptchaController(LoginCaptcha captcha) {
        this.captcha = captcha;
    }

    @PostMapping("/api/auth/captcha/generate")
    public Mono<ApiResponse<ImageCaptchaVO>> generate() {
        return Mono.fromCallable(captcha::generate).subscribeOn(Schedulers.boundedElastic());
    }

    @PostMapping("/api/auth/captcha/check")
    public Mono<ApiResponse<?>> check(@Valid @RequestBody CaptchaCheck request) {
        return Mono.<ApiResponse<?>>fromCallable(() -> captcha.check(request.id(), request.data()))
                .subscribeOn(Schedulers.boundedElastic());
    }

    /** 前端 SDK 的校验请求体；data 为 tianai 的滑动轨迹。 */
    public record CaptchaCheck(@NotBlank @Size(max = 64) String id, @NotNull ImageCaptchaTrack data) {
    }
}
