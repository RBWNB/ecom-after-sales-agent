package edu.demo.aftersales.controller;

import java.util.Map;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 为前端提供当前身份模式，配置错误时拒绝服务启动。
 */
@RestController
public class PortalModeController {
    private final String mode;
    private final boolean captchaEnabled;

    public PortalModeController(@Value("${after-sales.auth.mode:demo}") String mode,
                                @Value("${after-sales.auth.captcha.enabled:true}") boolean captchaEnabled) {
        if (!"demo".equals(mode) && !"sa-token".equals(mode)) {
            throw new IllegalArgumentException("身份模式须为 demo 或 sa-token");
        }
        this.mode = mode;
        this.captchaEnabled = captchaEnabled;
    }

    @GetMapping("/api/auth/mode")
    public Map<String, Object> mode() {
        return Map.of("mode", mode, "captcha_enabled", captchaEnabled && "sa-token".equals(mode));
    }
}
