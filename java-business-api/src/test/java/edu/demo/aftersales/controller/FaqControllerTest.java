package edu.demo.aftersales.controller;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import edu.demo.aftersales.service.faq.FaqService;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.reactive.server.WebTestClient;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description FAQ接口契约测试，验证内存模式禁用提示及专用JDBC线程调度。
 */
class FaqControllerTest {
    @Test
    void maintenanceUnavailableIsExplicitInMemoryMode() {
        WebTestClient client = WebTestClient.bindToController(new FaqUnavailableController()).build();
        client.get().uri("/api/faqs").exchange().expectStatus().isEqualTo(503)
                .expectBody().jsonPath("$.code").isEqualTo("FAQ_MAINTENANCE_UNAVAILABLE");
        client.post().uri("/internal/faqs/validate").bodyValue(Map.of("candidates", List.of())).exchange()
                .expectStatus().isEqualTo(503);
    }

    @Test
    void faqReadsRunOnDedicatedJdbcScheduler() {
        FaqService service = mock(FaqService.class);
        AtomicReference<String> thread = new AtomicReference<>();
        when(service.list(anyInt(), anyInt(), anyBoolean())).thenAnswer(call -> {
            thread.set(Thread.currentThread().getName());
            return Map.of("items", List.of(), "total", 0, "sync_enabled", false);
        });
        var scheduler = Schedulers.newBoundedElastic(1, 10, "jdbc-faq-test");
        try {
            WebTestClient client = WebTestClient.bindToController(new FaqController(service, scheduler)).build();
            client.get().uri("/api/faqs?include_deleted=true").exchange().expectStatus().isOk();
            assertThat(thread.get()).startsWith("jdbc-faq-test-");
        } finally { scheduler.dispose(); }
    }
}
