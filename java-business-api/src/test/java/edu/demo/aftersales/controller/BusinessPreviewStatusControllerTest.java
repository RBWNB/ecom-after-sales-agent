package edu.demo.aftersales.controller;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.service.DemoBusinessService;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.reactive.server.WebTestClient;
import reactor.core.scheduler.Scheduler;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 预检状态接口测试，验证同步业务读取在专用JDBC线程执行。
 */
class BusinessPreviewStatusControllerTest {
    @Test
    void statusLookupRunsOnDedicatedBlockingSchedulerAndReturnsOnlyMetadata() {
        AtomicReference<String> threadName = new AtomicReference<>();
        DemoBusinessService service = new DemoBusinessService() {
            @Override
            public RefundPreviewStatus previewRefundStatus(Map<String, Object> request) {
                threadName.set(Thread.currentThread().getName());
                return new RefundPreviewStatus(true, false, false, null, "NOT_FOUND");
            }
        };
        Scheduler scheduler = Schedulers.newBoundedElastic(1, 10, "jdbc-metadata-test");
        try {
            WebTestClient client = WebTestClient.bindToController(new BusinessToolController(service, scheduler)).build();
            client.post().uri("/internal/tools/refunds/preview-status").bodyValue(Map.of(
                            "user_id", "demo-user", "order_id", "OD20261015001", "preview_token", "synthetic-credential"))
                    .exchange().expectStatus().isOk().expectBody()
                    .json("{\"ok\":true,\"exists\":false,\"valid\":false,\"expires_at\":null,\"preview_status\":\"NOT_FOUND\"}");
            assertThat(threadName.get()).startsWith("jdbc-metadata-test-");
        } finally {
            scheduler.dispose();
        }
    }
}
