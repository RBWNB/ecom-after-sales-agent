package edu.demo.aftersales.service.business;

import static edu.demo.aftersales.dto.HandoffSuggestion.Action.*;
import static edu.demo.aftersales.dto.HandoffSuggestion.Intent.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import edu.demo.aftersales.entity.OrderLogistics;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/20
 * @Description 使用替身验证只读建议、冲突优先级及模型文本边界。
 */
class HandoffSuggestionTest {
    private final PortalAccount seat = new PortalAccount("s", "seat", "坐席", "AGENT", null, true, "1");
    private final JdbcTemplate jdbc = mock(JdbcTemplate.class);
    private final LiveHandoffs rooms = mock(LiveHandoffs.class);
    private final SalesOrderMapper orders = mock(SalesOrderMapper.class);
    private final OrderLogisticsMapper shipments = mock(OrderLogisticsMapper.class);
    private final StaffRefundForms forms = new StaffRefundForms(jdbc, rooms, null, null, null, orders, shipments);

    HandoffSuggestionTest() {
        when(rooms.requireOperator(seat, "h")).thenReturn(Map.of("last_seq", 5L, "customer_id", "c",
                "id", "h", "thread_id", "t"));
    }

    @Test
    void ignoresStaleOrUnclearRequests() {
        assertNull(forms.suggestion(seat, "h", 4, REFUND_REQUEST, false));
        assertNull(forms.suggestion(seat, "h", 5, WITHDRAW, false));
        assertEquals(CONFIRM_INTENT, forms.suggestion(seat, "h", 5, REFUND_QUERY, false).action());
        assertEquals(CHECK_ORDER, forms.suggestion(seat, "h", 5, REFUND_REQUEST, true).action());
        verifyNoInteractions(jdbc, orders, shipments);
        assertEquals(CHECK_ORDER, forms.suggestion(seat, "h", 5, REFUND_REQUEST, false).action());
    }

    @Test
    void actualStateControlsAction() {
        when(jdbc.queryForList(anyString(), eq(String.class), eq("h"), eq("c"))).thenReturn(List.of("o"));
        var order = new SalesOrder();
        order.paidAmount = BigDecimal.TEN;
        order.orderStatus = "WAITING_FOR_DELIVERY";
        when(orders.selectOwnedOrder("o", "c")).thenReturn(order);
        var shipment = new OrderLogistics();
        shipment.logisticsStatus = "STALLED";
        shipment.lastEventAt = LocalDateTime.now(ZoneOffset.UTC).minusHours(70);
        when(shipments.selectById("o")).thenReturn(shipment);
        assertEquals(CHECK_ORDER, forms.suggestion(seat, "h", 5, REFUND_REQUEST, false).action());
        shipment.lastEventAt = shipment.lastEventAt.minusHours(3);
        assertEquals(SEND_REFUND_FORM, forms.suggestion(seat, "h", 5, REFUND_REQUEST, false).action());
        assertEquals(CHECK_PROGRESS, forms.suggestion(seat, "h", 5, REFUND_PROGRESS, false).action());
        when(jdbc.queryForList(contains("refund_staff_form"), eq(String.class), eq("o"))).thenReturn(List.of("other"));
        assertTrue(forms.suggestion(seat, "h", 5, REFUND_REQUEST, false).message().contains("原会话"));
        when(jdbc.queryForList(contains("refund_application"), eq(String.class), eq("o"))).thenReturn(List.of("APPROVED"));
        var approved = forms.suggestion(seat, "h", 5, REFUND_REQUEST, false);
        assertEquals(CHECK_PROGRESS, approved.action());
        assertTrue(approved.message().contains("已通过"));
    }

    @Test
    void redactsBeforeTrimmingAndKeepsLatestCharacters() {
        assertEquals("[已隐藏] [已隐藏]", LiveHandoffs.mask("13800138000 a@example.org"));
        assertEquals("🙂".repeat(598) + "算了", LiveHandoffs.mask("🙂".repeat(650) + "算了"));
    }
}
