package edu.demo.aftersales.controller;

import java.util.Map;

import org.springframework.context.annotation.Profile;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@Profile("!business-mysql")
public class FaqUnavailableController {
    @RequestMapping({"/api/faqs", "/api/faqs/**", "/internal/faqs", "/internal/faqs/**"})
    public ResponseEntity<Map<String, Object>> unavailable() {
        return ResponseEntity.status(503).body(Map.of("ok", false, "code", "FAQ_MAINTENANCE_UNAVAILABLE",
                "message", "FAQ维护需要MySQL业务模式，当前不可用"));
    }
}
