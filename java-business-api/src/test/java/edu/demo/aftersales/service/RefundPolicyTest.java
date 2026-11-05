package edu.demo.aftersales.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.HashMap;
import java.util.Map;

import edu.demo.aftersales.entity.OrderLogistics;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.service.RefundPolicy.Decision;
import org.junit.jupiter.api.Test;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 验证退款规则在精确时间阈值、事实缺失和内存预检终态下的行为。
 */
class RefundPolicyTest {
    @Test
    void requiresExactly72ElapsedHoursAndRejectsUnverifiableFacts() {
        LocalDateTime now = LocalDateTime.parse("2026-11-05T00:00:00");
        SalesOrder order = new SalesOrder();
        order.orderStatus = "WAITING_FOR_DELIVERY";
        order.paidAmount = new BigDecimal("199.00");
        OrderLogistics logistics = new OrderLogistics();
        logistics.logisticsStatus = "STALLED";
        logistics.lastEventAt = now.minusHours(72).plusNanos(1_000);
        assertThat(RefundPolicy.assess(order, logistics, now)).isEqualTo(Decision.STALLED_TOO_SHORT);
        logistics.lastEventAt = now.minusHours(72);
        assertThat(RefundPolicy.assess(order, logistics, now)).isEqualTo(Decision.ELIGIBLE);
        logistics.lastEventAt = now.plusNanos(1_000);
        assertThat(RefundPolicy.assess(order, logistics, now)).isEqualTo(Decision.FACTS_UNAVAILABLE);
        logistics.lastEventAt = null;
        assertThat(RefundPolicy.assess(order, logistics, now)).isEqualTo(Decision.FACTS_UNAVAILABLE);
        order.orderStatus = "DELIVERED";
        assertThat(RefundPolicy.assess(order, logistics, now)).isEqualTo(Decision.ORDER_STATUS);
        order.orderStatus = "WAITING_FOR_DELIVERY";
        order.paidAmount = BigDecimal.ZERO;
        assertThat(RefundPolicy.assess(order, logistics, now)).isEqualTo(Decision.UNPAID);
    }

    @Test
    void incompatibleRuleIsReadOnlyInvalidationAndExpiryIsInclusive() {
        LocalDateTime now = LocalDateTime.parse("2026-11-05T00:00:00");
        RefundPreview preview = new RefundPreview();
        preview.eligible = true;
        preview.previewStatus = "ELIGIBLE";
        preview.ruleVersion = "STALLED-3D-1";
        preview.expiresAt = now.plusMinutes(1);
        assertThat(RefundPolicy.status(preview, now).valid()).isFalse();
        assertThat(RefundPolicy.status(preview, now).decisionCode()).isEqualTo("RULE_VERSION_CHANGED");
        assertThat(preview.previewStatus).isEqualTo("ELIGIBLE");
        assertThat(RefundPolicy.status(preview, preview.expiresAt).previewStatus()).isEqualTo("EXPIRED");
    }

    @Test
    void demoReturnsOriginalRequestAndDoesNotConsumeASecondPreview() {
        DemoRefunds demo = new DemoRefunds();
        Map<String, Object> first = draft(demo, "same-order-first");
        Map<String, Object> second = draft(demo, "same-order-second");
        Map<String, Object> created = demo.submit(first);
        assertThat(created).containsEntry("result_kind", "created").containsEntry("amount", new BigDecimal("199.00"));
        assertThat(demo.submit(second)).containsEntry("result_kind", "already_exists")
                .containsEntry("refund_id", created.get("refund_id"));
        assertThat(demo.status(second).previewStatus()).isEqualTo("ELIGIBLE");
        assertThat(demo.submit(first)).isEqualTo(created);
        first.put("notes", "改动后不再是同一个请求");
        assertThatThrownBy(() -> demo.submit(first)).isInstanceOf(IllegalStateException.class);
        assertThat(demo.preview(context())).containsEntry("decision_code", "ALREADY_HAS_PENDING")
                .doesNotContainKey("draft");
    }

    @Test
    void demoCancelReplayReturnsTheOriginalTerminalOutcome() {
        MutableClock clock = new MutableClock(Instant.parse("2026-11-05T00:00:00Z"));
        DemoRefunds demo = new DemoRefunds(clock);
        Map<String, Object> cancel = draft(demo, "cancel-before-expiry");
        Map<String, Object> expire = draft(demo, "cancel-at-expiry");
        Map<String, Object> cancelled = demo.cancel(cancel);
        clock.instant = clock.instant.plusSeconds(300);
        assertThat(demo.cancel(cancel)).isEqualTo(cancelled).containsEntry("cancelled", true);
        assertThat(demo.submit(cancel)).containsEntry("decision_code", "CANCELLED");
        assertThat(demo.cancel(expire)).containsEntry("preview_status", "EXPIRED")
                .containsEntry("cancelled", false);
        assertThat(demo.preview(context())).containsEntry("eligible", true);
    }

    private Map<String, Object> draft(DemoRefunds demo, String key) {
        Map<String, Object> request = new HashMap<>(context());
        Map<?, ?> draft = (Map<?, ?>) demo.preview(request).get("draft");
        request.put("preview_token", draft.get("preview_token"));
        request.put("reason", "合成确认原因");
        request.put("idempotency_key", key);
        return request;
    }

    private Map<String, Object> context() {
        return Map.of("user_id", DemoBusinessService.USER_ID, "order_id", DemoBusinessService.ORDER_ID);
    }

    /** 仅供测试推进时间，不依赖真实等待。 */
    private static final class MutableClock extends Clock {
        private Instant instant;

        private MutableClock(Instant instant) { this.instant = instant; }

        @Override
        public ZoneId getZone() { return ZoneOffset.UTC; }

        @Override
        public Clock withZone(ZoneId zone) { return Clock.fixed(instant, zone); }

        @Override
        public Instant instant() { return instant; }
    }
}
