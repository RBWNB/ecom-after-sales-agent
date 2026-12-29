package edu.demo.aftersales.service.business;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/29
 * @Description 用测试替身核对跨会话回访的归属检查与只读查询参数，不连接业务库。
 */
class DomainFollowupTest {
    private final JdbcTemplate db = mock(JdbcTemplate.class);
    private final DomainReads reads = new DomainReads(db, null);

    @Test
    void rejectsUnownedOrUnscopedOrderBeforeReadingCases() {
        assertEquals(false, reads.query("query_order_followup", "u", "o", "new", null).get("ok"));
        verify(db).queryForObject(contains("shop_id is not null"), eq(Boolean.class), eq("u"), eq("o"));
        verifyNoMoreInteractions(db);
    }

    @Test
    void readsOnlyCustomersOrderAcrossThreads() {
        when(db.queryForObject(anyString(), eq(Boolean.class), eq("u"), eq("o"))).thenReturn(true);
        List<Map<String,Object>> ticket = List.of(Map.of("ref", "TK1", "status", "RESOLVED"));
        when(db.queryForList(contains("ticket_main"), eq("u"), eq("o"))).thenReturn(ticket);
        var result = reads.query("query_order_followup", "u", "o", "new", null);
        assertEquals(ticket, result.get("tickets"));
        assertEquals(List.of(), result.get("refunds"));
        verify(db, times(2)).queryForList(contains("where customer_id=? and order_id=?"), eq("u"), eq("o"));
    }

    @Test
    void skipsExcludedTablesAndRejectsUnknownScopes() {
        when(db.queryForObject(anyString(), eq(Boolean.class), eq("u"), eq("o"))).thenReturn(true);
        for (String scope : List.of("tickets", "refunds", "unknown")) {
            var result = reads.query("query_order_followup", "u", "o", "new", null, scope, null);
            assertEquals(!scope.equals("unknown"), result.get("ok"));
            verify(db, times(scope.equals("tickets") ? 1 : 0)).queryForList(contains("ticket_main"), eq("u"), eq("o"));
            verify(db, times(scope.equals("refunds") ? 1 : 0)).queryForList(contains("refund_application"), eq("u"), eq("o"));
            clearInvocations(db);
        }
    }

    @Test
    void exactReferenceRequiresMatchingCategoryOwnerAndOrder() {
        when(db.queryForObject(anyString(), eq(Boolean.class), eq("u"), eq("o"))).thenReturn(true);
        String ticket = "TK20261229-0000000000000003";
        String refund = "RF20261229-0000000000000005";
        assertEquals(false, reads.query("query_order_followup", "u", "o", "new", null, "refunds", ticket).get("ok"));
        assertEquals(false, reads.query("query_order_followup", "u", "o", "new", null, null, refund).get("ok"));
        reads.query("query_order_followup", "u", "o", "new", null, "tickets", ticket);
        reads.query("query_order_followup", "u", "o", "new", null, "refunds", refund);
        verify(db).queryForList(contains("customer_id=? and order_id=? and ticket_id=?"), eq("u"), eq("o"), eq(ticket));
        verify(db).queryForList(contains("customer_id=? and order_id=? and refund_id=?"), eq("u"), eq("o"), eq(refund));
        verify(db, times(4)).queryForObject(anyString(), eq(Boolean.class), eq("u"), eq("o"));
        verifyNoMoreInteractions(db);
    }
}
