package edu.demo.aftersales.service.business;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.Map;

import edu.demo.aftersales.dto.RefundPreviewStatus;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import edu.demo.aftersales.service.RefundPolicy;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description MySQL预检只读逻辑测试，验证归属、到期与消费状态判断。
 */
class MysqlPreviewMetadataTest {
    @Test
    void readsUseHashedCredentialAndDoNotConsumeOrUpdatePreview() {
        Fixture fixture = new Fixture();
        RefundPreviewStatus status = fixture.service.previewRefundStatus(fixture.request);

        assertThat(status.ok() && status.exists() && status.valid()).isTrue();
        assertThat(status.expiresAt()).isEqualTo(fixture.preview.expiresAt.toInstant(ZoneOffset.UTC));
        ArgumentCaptor<String> tokenHash = ArgumentCaptor.forClass(String.class);
        verify(fixture.previewMapper).selectByTokenHash(tokenHash.capture());
        assertThat(tokenHash.getValue()).matches("[a-f0-9]{64}").isNotEqualTo("synthetic-credential");
        verifyNoMoreInteractions(fixture.previewMapper);
    }

    @Test
    void expiryIsDerivedWithoutMutatingDatabaseStatusAndConsumedPreviewRemainsInvalid() {
        Fixture fixture = new Fixture();
        fixture.preview.expiresAt = LocalDateTime.now(ZoneOffset.UTC).minusMinutes(1);
        RefundPreviewStatus expired = fixture.service.previewRefundStatus(fixture.request);
        assertThat(expired.exists()).isTrue();
        assertThat(expired.valid()).isFalse();
        assertThat(expired.previewStatus()).isEqualTo("EXPIRED");
        assertThat(fixture.preview.previewStatus).isEqualTo("ELIGIBLE");

        fixture.preview.previewStatus = "CONSUMED";
        fixture.preview.expiresAt = LocalDateTime.now(ZoneOffset.UTC).plusMinutes(5);
        RefundPreviewStatus consumed = fixture.service.previewRefundStatus(fixture.request);
        assertThat(consumed.valid()).isFalse();
        assertThat(consumed.previewStatus()).isEqualTo("CONSUMED");
        verify(fixture.previewMapper, times(2)).selectByTokenHash(anyString());
        verifyNoMoreInteractions(fixture.previewMapper);
    }

    @Test
    void foreignPreviewDoesNotRevealExistenceExpiryOrStoredStatus() {
        Fixture fixture = new Fixture();
        fixture.preview.orderId = "another-order";
        assertThat(fixture.service.previewRefundStatus(fixture.request))
                .isEqualTo(new RefundPreviewStatus(true, false, false, null, "NOT_FOUND"));
        fixture.preview.orderId = "OD20261015001";
        fixture.preview.customerId = "another-customer";
        assertThat(fixture.service.previewRefundStatus(fixture.request))
                .isEqualTo(new RefundPreviewStatus(true, false, false, null, "NOT_FOUND"));
    }

    private static final class Fixture {
        private final RefundPreviewMapper previewMapper = mock(RefundPreviewMapper.class);
        private final SalesOrderMapper orderMapper = mock(SalesOrderMapper.class);
        private final RefundPreview preview = new RefundPreview();
        private final Map<String, Object> request = Map.of("user_id", "demo-user", "order_id", "OD20261015001",
                "preview_token", "synthetic-credential");
        private final MysqlBusinessService service = new MysqlBusinessService(orderMapper,
                mock(OrderLogisticsMapper.class), previewMapper,
                mock(SysOperationLogMapper.class), mock(FailedBusinessAudit.class), mock(MysqlRefundTransaction.class),
                mock(MysqlTicketService.class));

        private Fixture() {
            SalesOrder order = new SalesOrder();
            order.orderId = "OD20261015001";
            order.customerId = "demo-user";
            when(orderMapper.selectOwnedOrder("OD20261015001", "demo-user")).thenReturn(order);
            preview.orderId = order.orderId;
            preview.customerId = order.customerId;
            preview.eligible = true;
            preview.ruleVersion = RefundPolicy.RULE_VERSION;
            preview.amountSnapshot = new java.math.BigDecimal("199.00");
            preview.decisionSnapshot = "{}";
            preview.previewStatus = "ELIGIBLE";
            preview.expiresAt = LocalDateTime.now(ZoneOffset.UTC).plusMinutes(5);
            when(previewMapper.selectByTokenHash(anyString())).thenReturn(preview);
        }
    }
}
